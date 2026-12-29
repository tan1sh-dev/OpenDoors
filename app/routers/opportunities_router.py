"""Opportunity discovery, details, registration, bookmarking, ICS calendar, teammates,
feedback and discussion routes."""

import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.access import (
    can_manage,
    get_public_opportunity,
    get_visible_opportunity,
    public_opportunities,
)
from app.ai_engine import (
    days_until,
    generate_prep_roadmap,
    score_opportunity_for_user,
    serialize_opportunity_brief,
    summarize_event_discussion,
)
from app.auth import get_current_user, get_current_user_optional, require_role
from app.database import get_db
from app.models import (
    EventDiscussion,
    EventFeedback,
    Notification,
    Opportunity,
    Registration,
    SavedOpportunity,
    TeammatePost,
    User,
)
from app.schemas import (
    EventDiscussionRequest,
    EventFeedbackRequest,
    OpportunityCreateRequest,
    OpportunityUpdateRequest,
    RegistrationRequest,
    RowId,
    TeammatePostRequest,
)
from app.security import limiter, rate_limit

router = APIRouter(prefix="/api/opportunities", tags=["Opportunities"])

# Changes to these fields affect people who already signed up, so they get a notification.
_NOTIFY_FIELDS = {"deadline": "deadline", "event_date": "event date", "venue": "venue", "mode": "mode"}


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return _utc(dt).isoformat() if dt else None


def _reg_counts_map(db: Session) -> dict[int, int]:
    rows = (
        db.query(Registration.opportunity_id, func.count(Registration.id))
        .filter(Registration.status != "cancelled")
        .group_by(Registration.opportunity_id)
        .all()
    )
    return {opp_id: count for opp_id, count in rows}


def _active_reg_count(db: Session, opp_id: int) -> int:
    return (
        db.query(func.count(Registration.id))
        .filter(Registration.opportunity_id == opp_id, Registration.status != "cancelled")
        .scalar()
        or 0
    )


def _feedback_stats_map(db: Session) -> dict[int, tuple[float, int]]:
    rows = (
        db.query(
            EventFeedback.opportunity_id,
            func.avg(EventFeedback.rating),
            func.count(EventFeedback.id),
        )
        .group_by(EventFeedback.opportunity_id)
        .all()
    )
    return {opp_id: (round(float(avg), 1), int(cnt)) for opp_id, avg, cnt in rows}


def _user_sets(db: Session, user: Optional[User]) -> tuple[set[int], set[int]]:
    if not user:
        return set(), set()
    registered = {
        r.opportunity_id
        for r in db.query(Registration.opportunity_id)
        .filter(Registration.student_id == user.id, Registration.status != "cancelled")
        .all()
    }
    saved = {
        s.opportunity_id
        for s in db.query(SavedOpportunity.opportunity_id).filter(SavedOpportunity.student_id == user.id).all()
    }
    return registered, saved


def _event_started(opp: Opportunity) -> bool:
    return _utc(opp.event_date) <= datetime.now(timezone.utc)


def _lock_opportunity(db: Session, opp_id: int) -> None:
    """Hold this event's row until the transaction ends, so seats are counted and taken one
    request at a time. A no-op UPDATE takes the lock on both PostgreSQL and SQLite (which
    ignores SELECT ... FOR UPDATE). Call it before loading the event."""
    db.query(Opportunity).filter(Opportunity.id == opp_id).update(
        {Opportunity.status: Opportunity.status}, synchronize_session=False
    )


def _enrich_opportunity(
    opp: Opportunity,
    user: Optional[User],
    reg_count: int,
    registered_ids: set[int],
    saved_ids: set[int],
    fb_stats: Optional[tuple[float, int]] = None,
) -> dict:
    data = serialize_opportunity_brief(opp, reg_count=reg_count)
    data.update(score_opportunity_for_user(opp, user))
    data["is_registered"] = opp.id in registered_ids
    data["is_saved"] = opp.id in saved_ids
    data["avg_rating"] = fb_stats[0] if fb_stats else None
    data["feedback_count"] = fb_stats[1] if fb_stats else 0
    data["is_full"] = bool(opp.max_participants and reg_count >= opp.max_participants)
    data["event_started"] = _event_started(opp)
    return data


def _notify_registrants(db: Session, opp: Opportunity, title: str, message: str) -> None:
    for reg in db.query(Registration).filter(
        Registration.opportunity_id == opp.id, Registration.status != "cancelled"
    ):
        db.add(Notification(user_id=reg.student_id, title=title, message=message, type="update", opportunity_id=opp.id))


# --------------------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------------------


@router.get("/stats")
def get_platform_stats(db: Session = Depends(get_db)):
    active_opps = public_opportunities(db).all()
    clubs_count = (
        db.query(User)
        .filter(User.role == "organiser", User.is_approved == True, User.is_active == True)  # noqa: E712
        .count()
    )
    students_count = db.query(User).filter(User.role == "student", User.is_active == True).count()  # noqa: E712
    regs_count = db.query(Registration).filter(Registration.status != "cancelled").count()
    open_opps = [o for o in active_opps if _utc(o.deadline) > datetime.now(timezone.utc)]

    categories: dict[str, int] = {}
    for o in open_opps:
        categories[o.category] = categories.get(o.category, 0) + 1

    return {
        "active_opportunities": len(open_opps),
        "verified_clubs": clubs_count,
        "students_registered": students_count,
        "total_registrations": regs_count,
        "urgent_deadlines": sum(1 for o in open_opps if days_until(o.deadline) <= 5),
        "beginner_friendly_count": sum(1 for o in open_opps if o.beginner_friendly),
        "categories": categories,
    }


@router.get("")
def list_opportunities(
    q: Optional[str] = Query(default=None, max_length=120),
    category: Optional[str] = Query(default=None, max_length=40),
    difficulty: Optional[str] = Query(default=None, max_length=40),
    mode: Optional[str] = Query(default=None, max_length=40),
    year: Optional[int] = Query(default=None, ge=1, le=4),
    department: Optional[str] = Query(default=None, max_length=64),
    beginner_only: bool = Query(default=False),
    urgent_only: bool = Query(default=False),
    featured_only: bool = Query(default=False),
    include_closed: bool = Query(default=False),
    sort: str = Query(default="recommended", pattern="^(recommended|deadline|popular|newest)$"),
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opps = public_opportunities(db).all()
    counts = _reg_counts_map(db)
    fb_map = _feedback_stats_map(db)
    registered_ids, saved_ids = _user_sets(db, user)
    now = datetime.now(timezone.utc)

    filtered = []
    q_lower = (q or "").strip().lower()
    for opp in opps:
        # Events whose deadline has passed drop out of discovery unless asked for.
        if not include_closed and _utc(opp.deadline) <= now:
            continue
        if category and category.lower() != "all" and opp.category.lower() != category.lower():
            continue
        if difficulty and difficulty.lower() != "all" and opp.difficulty.lower() != difficulty.lower():
            continue
        if mode and mode.lower() != "all" and opp.mode.lower() != mode.lower():
            continue
        if beginner_only and not opp.beginner_friendly:
            continue
        if urgent_only and days_until(opp.deadline) > 5:
            continue
        if featured_only and not opp.featured:
            continue
        if year and year not in (opp.eligible_years or [1, 2, 3, 4]):
            continue
        if department and department.upper() != "ALL":
            depts = [d.upper() for d in (opp.eligible_departments or ["ALL"])]
            if "ALL" not in depts and department.upper() not in depts:
                continue
        if q_lower:
            haystack = " ".join(
                [opp.title, opp.description, opp.club_name, opp.category, opp.venue, opp.eligibility]
                + (opp.required_skills or [])
                + (opp.tags or [])
            ).lower()
            if not all(term in haystack for term in q_lower.split()):
                continue

        filtered.append(
            _enrich_opportunity(opp, user, counts.get(opp.id, 0), registered_ids, saved_ids, fb_map.get(opp.id))
        )

    if sort == "deadline":
        filtered.sort(key=lambda x: x["days_left"])
    elif sort == "popular":
        filtered.sort(key=lambda x: x["registrations_count"], reverse=True)
    elif sort == "newest":
        filtered.sort(key=lambda x: x["id"], reverse=True)
    else:
        filtered.sort(key=lambda x: (x["match_percent"], -x["days_left"]), reverse=True)

    return {"items": filtered[offset: offset + limit], "total": len(filtered), "limit": limit, "offset": offset}


@router.get("/{opp_id}")
def get_opportunity_detail(
    opp_id: RowId,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opp = get_visible_opportunity(db, opp_id, user)
    manager = can_manage(user, opp)

    counts = _reg_counts_map(db)
    fb_map = _feedback_stats_map(db)
    registered_ids, saved_ids = _user_sets(db, user)

    data = _enrich_opportunity(opp, user, counts.get(opp.id, 0), registered_ids, saved_ids, fb_map.get(opp.id))
    data["prep_roadmap"] = generate_prep_roadmap(opp, user)
    data["can_manage"] = manager

    posts = (
        db.query(TeammatePost)
        .filter(TeammatePost.opportunity_id == opp.id)
        .order_by(TeammatePost.created_at.desc())
        .limit(100)
        .all()
    )
    data["teammate_posts"] = [
        {
            "id": p.id,
            "student_name": p.user.name,
            "department": p.user.department,
            "year_of_study": p.user.year_of_study,
            "skills": p.user.skills or [],
            "looking_for_skills": p.looking_for_skills or [],
            "message": p.message,
            "created_at": _iso(p.created_at),
            "is_mine": bool(user and p.user_id == user.id),
            "can_delete": bool(user and (p.user_id == user.id or manager)),
        }
        for p in posts
        if p.user and p.user.is_active
    ]

    feedbacks = (
        db.query(EventFeedback)
        .filter(EventFeedback.opportunity_id == opp.id)
        .order_by(EventFeedback.created_at.desc())
        .all()
    )
    data["feedbacks"] = [
        {
            "id": f.id,
            "user_name": f.user.name,
            "department": f.user.department,
            "year_of_study": f.user.year_of_study,
            "rating": f.rating,
            "comment": f.comment,
            "created_at": _iso(f.created_at),
            "is_mine": bool(user and f.user_id == user.id),
            "can_delete": bool(user and (f.user_id == user.id or (user.role == "admin"))),
        }
        for f in feedbacks[:100]
        if f.user
    ]

    discussions = (
        db.query(EventDiscussion)
        .filter(EventDiscussion.opportunity_id == opp.id)
        .order_by(EventDiscussion.created_at.asc())
        .all()
    )
    data["discussions"] = [
        {
            "id": d.id,
            "parent_id": d.parent_id,
            "user_name": d.user.club_name if d.user.role == "organiser" and d.user.club_name else d.user.name,
            "user_role": d.user.role,
            "department": d.user.department,
            "year_of_study": d.user.year_of_study,
            "message": d.message,
            "created_at": _iso(d.created_at),
            "is_mine": bool(user and d.user_id == user.id),
            "can_delete": bool(user and (d.user_id == user.id or manager)),
        }
        for d in discussions[-200:]
        if d.user
    ]
    data["discussion_ai_summary"] = summarize_event_discussion(opp, discussions, feedbacks)
    return data


def _ics_escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _ics_fold(line: str) -> str:
    """Fold lines longer than 75 octets as RFC 5545 requires."""
    out, current = [], b""
    for ch in line:
        enc = ch.encode("utf-8")
        if len(current) + len(enc) > 73:
            out.append(current.decode("utf-8"))
            current = b" " + enc
        else:
            current += enc
    out.append(current.decode("utf-8"))
    return "\r\n".join(out)


@router.get("/{opp_id}/ics")
def download_ics(opp_id: RowId, db: Session = Depends(get_db)):
    opp = get_public_opportunity(db, opp_id)
    fmt = "%Y%m%dT%H%M%SZ"
    stamp = datetime.now(timezone.utc).strftime(fmt)
    event_start = _utc(opp.event_date)
    deadline = _utc(opp.deadline)
    desc = _ics_escape(f"{opp.description[:800]}\n\nEligibility: {opp.eligibility}\nRegister: {opp.registration_link or 'via Open Doors'}")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Open Doors RVCE//SDG4 Platform//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:open-doors-opp-{opp.id}-event@open-doors",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{event_start.strftime(fmt)}",
        f"DTEND:{(event_start + timedelta(hours=3)).strftime(fmt)}",
        f"SUMMARY:{_ics_escape(f'{opp.title} ({opp.club_name})')}",
        f"LOCATION:{_ics_escape(opp.venue)}",
        f"DESCRIPTION:{desc}",
        "END:VEVENT",
        "BEGIN:VEVENT",
        f"UID:open-doors-opp-{opp.id}-deadline@open-doors",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{deadline.strftime(fmt)}",
        f"DTEND:{(deadline + timedelta(minutes=30)).strftime(fmt)}",
        f"SUMMARY:{_ics_escape(f'[Registration deadline] {opp.title}')}",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_ics_escape(f'Registration for {opp.title} closes soon')}",
        "TRIGGER:-PT24H",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return Response(
        content="\r\n".join(_ics_fold(line) for line in lines) + "\r\n",
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="open-doors-event-{opp.id}.ics"'},
    )


# --------------------------------------------------------------------------------------
# Organiser management
# --------------------------------------------------------------------------------------


@router.post("", status_code=201, dependencies=[Depends(rate_limit("create-opp", 30, 3600))])
def create_opportunity(
    payload: OpportunityCreateRequest,
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    if user.role == "organiser" and not user.is_approved:
        raise HTTPException(
            status_code=403,
            detail="Your organiser account is awaiting Admin approval before publishing events.",
        )
    if payload.deadline <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="The registration deadline must be in the future.")

    opp = Opportunity(
        title=payload.title,
        category=payload.category,
        organiser_id=user.id,
        club_name=user.club_name or user.name,
        description=payload.description,
        eligibility=payload.eligibility,
        eligible_years=payload.eligible_years,
        eligible_departments=payload.eligible_departments or ["ALL"],
        beginner_friendly=payload.beginner_friendly,
        difficulty=payload.difficulty,
        required_skills=payload.required_skills,
        tags=payload.tags,
        venue=payload.venue,
        mode=payload.mode,
        deadline=payload.deadline,
        event_date=payload.event_date,
        registration_link=payload.registration_link,
        fee=payload.fee,
        activity_points=payload.activity_points,
        max_participants=payload.max_participants,
        status="published",
        featured=payload.featured if user.role == "admin" else False,
    )
    db.add(opp)
    db.commit()
    db.refresh(opp)
    return serialize_opportunity_brief(opp)


@router.patch("/{opp_id}")
def update_opportunity(
    opp_id: RowId,
    payload: OpportunityUpdateRequest,
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    if payload.max_participants is not None:
        _lock_opportunity(db, opp_id)  # capacity is checked against the seats already taken
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if not can_manage(user, opp):
        raise HTTPException(status_code=403, detail="You can only edit your own club opportunities.")
    if user.role != "admin":
        if not user.is_approved:
            raise HTTPException(status_code=403, detail="Your organiser account is not approved.")
        if opp.status == "removed":
            raise HTTPException(status_code=403, detail="This opportunity was removed by an admin and cannot be edited.")
        if opp.status == "pending" and "status" in payload.model_fields_set:
            raise HTTPException(status_code=403, detail="This opportunity is awaiting admin review.")

    changes = payload.model_dump(exclude_unset=True)
    # Form date pickers have minute precision; a re-sent time within the same minute is not a change.
    for field in ("deadline", "event_date"):
        if field in changes and abs((changes[field] - _utc(getattr(opp, field))).total_seconds()) < 60:
            del changes[field]
    new_deadline = changes.get("deadline", _utc(opp.deadline))
    new_event = changes.get("event_date", _utc(opp.event_date))
    if new_event < new_deadline:
        raise HTTPException(status_code=400, detail="Event date cannot be before the registration deadline.")
    if "max_participants" in changes and changes["max_participants"] < _active_reg_count(db, opp.id):
        raise HTTPException(status_code=400, detail="Capacity cannot be lower than the number of students already registered.")

    changed_labels = [
        label for field, label in _NOTIFY_FIELDS.items()
        if field in changes and changes[field] != (_utc(getattr(opp, field)) if field in ("deadline", "event_date") else getattr(opp, field))
    ]
    was_published = opp.status == "published"
    for field, value in changes.items():
        setattr(opp, field, value)

    if changed_labels and opp.status == "published":
        _notify_registrants(
            db, opp, f"Updated: {opp.title}",
            f"The organiser changed the {', '.join(changed_labels)}. Please check the event details.",
        )
    if was_published and opp.status == "archived":
        _notify_registrants(db, opp, f"Closed: {opp.title}", f"{opp.club_name} has closed this opportunity.")
    db.commit()
    db.refresh(opp)
    return serialize_opportunity_brief(opp)


@router.delete("/{opp_id}")
def delete_opportunity(
    opp_id: RowId,
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if not can_manage(user, opp):
        raise HTTPException(status_code=403, detail="You can only delete your own club opportunities.")

    title, club = opp.title, opp.club_name
    student_ids = [
        r.student_id for r in db.query(Registration).filter(
            Registration.opportunity_id == opp.id, Registration.status != "cancelled"
        )
    ]
    db.query(Notification).filter(Notification.opportunity_id == opp.id).update(
        {"opportunity_id": None}, synchronize_session=False
    )
    db.delete(opp)  # cascades registrations, saves, teammate posts, feedback, discussions
    for sid in student_ids:
        db.add(Notification(user_id=sid, title=f"Cancelled: {title}", message=f"{club} has cancelled this opportunity.", type="update"))
    db.commit()
    return {"deleted": True, "id": opp_id}


@router.get("/{opp_id}/registrations")
def get_opportunity_registrations(
    opp_id: RowId,
    format: str = Query(default="json", pattern="^(json|csv)$"),
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if not can_manage(user, opp):
        raise HTTPException(status_code=403, detail="Access denied")

    regs = (
        db.query(Registration)
        .filter(Registration.opportunity_id == opp_id, Registration.status != "cancelled")
        .order_by(Registration.created_at.asc())
        .all()
    )
    items = [
        {
            "id": r.id,
            "student_name": r.student.name,
            "email": r.student.email,
            "usn": r.student.usn or "",
            "department": r.student.department,
            "year_of_study": r.student.year_of_study,
            "team_name": r.team_name,
            "notes": r.notes,
            "status": r.status,
            "created_at": _iso(r.created_at),
        }
        for r in regs
        if r.student
    ]
    if format == "csv":
        buf = io.StringIO()
        cols = ["student_name", "email", "usn", "department", "year_of_study", "team_name", "notes", "status", "created_at"]
        writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in items:
            # Neutralise spreadsheet formulas in user-supplied text (CSV injection).
            writer.writerow({k: (("'" + v) if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v) for k, v in row.items()})
        return Response(
            content="﻿" + buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="participants-{opp.id}.csv"'},
        )
    return {
        "opportunity_title": opp.title,
        "capacity": opp.max_participants,
        "items": items,
    }


# --------------------------------------------------------------------------------------
# Student actions
# --------------------------------------------------------------------------------------


@router.post("/{opp_id}/register")
def register_for_opportunity(
    opp_id: RowId,
    payload: RegistrationRequest,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    _lock_opportunity(db, opp_id)
    opp = get_public_opportunity(db, opp_id)
    if opp.is_external:
        raise HTTPException(status_code=400, detail="Register for this one on the organiser's website.")

    existing = (
        db.query(Registration)
        .filter(Registration.student_id == user.id, Registration.opportunity_id == opp_id)
        .first()
    )
    if existing and existing.status != "cancelled":
        return {"already_registered": True, "registration_id": existing.id}

    if _utc(opp.deadline) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Registration for this opportunity has closed.")
    if user.year_of_study and opp.eligible_years and user.year_of_study not in opp.eligible_years:
        years = ", ".join(str(y) for y in opp.eligible_years)
        raise HTTPException(status_code=400, detail=f"This opportunity is only open to year {years} students.")
    if opp.max_participants and _active_reg_count(db, opp.id) >= opp.max_participants:
        raise HTTPException(status_code=409, detail="This opportunity is full.")

    if existing:
        existing.status = "registered"
        existing.team_name = payload.team_name
        existing.notes = payload.notes
        existing.created_at = datetime.now(timezone.utc)
        reg = existing
    else:
        reg = Registration(
            student_id=user.id,
            opportunity_id=opp_id,
            team_name=payload.team_name,
            notes=payload.notes,
            status="registered",
        )
        db.add(reg)

    db.add(
        Notification(
            user_id=user.id,
            title=f"Registered: {opp.title}",
            message=f"Confirmed for {opp.club_name} at {opp.venue}.",
            type="registration",
            opportunity_id=opp.id,
        )
    )
    db.commit()
    db.refresh(reg)
    return {"registered": True, "registration_id": reg.id}


@router.delete("/{opp_id}/register")
def cancel_registration(
    opp_id: RowId,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    reg = (
        db.query(Registration)
        .filter(
            Registration.student_id == user.id,
            Registration.opportunity_id == opp_id,
            Registration.status != "cancelled",
        )
        .first()
    )
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")
    reg.status = "cancelled"
    db.commit()
    return {"cancelled": True}


@router.post("/{opp_id}/save")
def save_opportunity(
    opp_id: RowId,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    get_public_opportunity(db, opp_id)
    existing = (
        db.query(SavedOpportunity)
        .filter(SavedOpportunity.student_id == user.id, SavedOpportunity.opportunity_id == opp_id)
        .first()
    )
    if not existing:
        db.add(SavedOpportunity(student_id=user.id, opportunity_id=opp_id))
        db.commit()
    return {"saved": True}


@router.delete("/{opp_id}/save")
def unsave_opportunity(
    opp_id: RowId,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    saved = (
        db.query(SavedOpportunity)
        .filter(SavedOpportunity.student_id == user.id, SavedOpportunity.opportunity_id == opp_id)
        .first()
    )
    if saved:
        db.delete(saved)
        db.commit()
    return {"saved": False}


@router.post("/{opp_id}/teammates", status_code=201)
def create_teammate_post(
    opp_id: RowId,
    payload: TeammatePostRequest,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    limiter.check(f"teammate:{user.id}", 10, 3600)
    get_public_opportunity(db, opp_id)
    # One teammate post per student per event: posting again replaces the old one.
    post = (
        db.query(TeammatePost)
        .filter(TeammatePost.opportunity_id == opp_id, TeammatePost.user_id == user.id)
        .first()
    )
    if post:
        post.looking_for_skills = payload.looking_for_skills
        post.message = payload.message
        post.created_at = datetime.now(timezone.utc)
    else:
        post = TeammatePost(
            opportunity_id=opp_id,
            user_id=user.id,
            looking_for_skills=payload.looking_for_skills,
            message=payload.message,
        )
        db.add(post)
    db.commit()
    db.refresh(post)
    return {
        "id": post.id,
        "student_name": user.name,
        "department": user.department,
        "year_of_study": user.year_of_study,
        "skills": user.skills or [],
        "looking_for_skills": post.looking_for_skills,
        "message": post.message,
        "created_at": _iso(post.created_at),
        "is_mine": True,
        "can_delete": True,
    }


@router.delete("/{opp_id}/teammates/{post_id}")
def delete_teammate_post(
    opp_id: RowId,
    post_id: RowId,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    post = (
        db.query(TeammatePost)
        .filter(TeammatePost.id == post_id, TeammatePost.opportunity_id == opp_id)
        .first()
    )
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.user_id != user.id and not can_manage(user, post.opportunity):
        raise HTTPException(status_code=403, detail="Access denied")
    db.delete(post)
    db.commit()
    return {"deleted": True}


@router.post("/{opp_id}/feedback", status_code=201)
def submit_event_feedback(
    opp_id: RowId,
    payload: EventFeedbackRequest,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp or opp.status == "removed":
        raise HTTPException(status_code=404, detail="Opportunity not found")

    registered = (
        db.query(Registration.id)
        .filter(
            Registration.opportunity_id == opp_id,
            Registration.student_id == user.id,
            Registration.status != "cancelled",
        )
        .first()
    )
    if not registered:
        raise HTTPException(status_code=403, detail="Only students who registered for this event can rate it.")
    if not _event_started(opp):
        raise HTTPException(status_code=400, detail="You can review this event once it has started.")

    existing = (
        db.query(EventFeedback)
        .filter(EventFeedback.opportunity_id == opp_id, EventFeedback.user_id == user.id)
        .first()
    )
    if existing:
        existing.rating = payload.rating
        existing.comment = payload.comment
        fb = existing
    else:
        fb = EventFeedback(opportunity_id=opp_id, user_id=user.id, rating=payload.rating, comment=payload.comment)
        db.add(fb)

    db.commit()
    db.refresh(fb)
    return {
        "id": fb.id,
        "user_name": user.name,
        "department": user.department,
        "year_of_study": user.year_of_study,
        "rating": fb.rating,
        "comment": fb.comment,
        "created_at": _iso(fb.created_at),
        "is_mine": True,
        "can_delete": True,
    }


@router.delete("/{opp_id}/feedback/{feedback_id}")
def delete_event_feedback(
    opp_id: RowId,
    feedback_id: RowId,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fb = (
        db.query(EventFeedback)
        .filter(EventFeedback.id == feedback_id, EventFeedback.opportunity_id == opp_id)
        .first()
    )
    if not fb:
        raise HTTPException(status_code=404, detail="Feedback not found")
    # Organisers cannot delete reviews of their own events; only the author or an admin can.
    if user.role != "admin" and fb.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    db.delete(fb)
    db.commit()
    return {"deleted": True}


@router.post("/{opp_id}/discussions", status_code=201)
def post_event_discussion(
    opp_id: RowId,
    payload: EventDiscussionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    limiter.check(f"discuss:{user.id}", 20, 600)
    opp = get_visible_opportunity(db, opp_id, user)
    if opp.status != "published" and not can_manage(user, opp):
        raise HTTPException(status_code=404, detail="Opportunity not found")

    parent = None
    if payload.parent_id is not None:
        parent = (
            db.query(EventDiscussion)
            .filter(EventDiscussion.id == payload.parent_id, EventDiscussion.opportunity_id == opp_id)
            .first()
        )
        if not parent:
            raise HTTPException(status_code=400, detail="The message you are replying to does not exist.")

    disc = EventDiscussion(
        opportunity_id=opp_id,
        user_id=user.id,
        parent_id=parent.id if parent else None,
        message=payload.message,
    )
    db.add(disc)

    # Let the club know about new questions, and the parent's author about replies.
    notify_ids = set()
    if opp.organiser_id != user.id and not opp.is_external:
        notify_ids.add(opp.organiser_id)
    if parent and parent.user_id != user.id:
        notify_ids.add(parent.user_id)
    for uid in notify_ids:
        db.add(
            Notification(
                user_id=uid,
                title=f"New message: {opp.title}",
                message=f"{user.name}: {payload.message[:140]}",
                type="discussion",
                opportunity_id=opp.id,
            )
        )
    db.commit()
    db.refresh(disc)
    return {
        "id": disc.id,
        "parent_id": disc.parent_id,
        "user_name": user.club_name if user.role == "organiser" and user.club_name else user.name,
        "user_role": user.role,
        "department": user.department,
        "year_of_study": user.year_of_study,
        "message": disc.message,
        "created_at": _iso(disc.created_at),
        "is_mine": True,
        "can_delete": True,
    }


@router.delete("/{opp_id}/discussions/{discussion_id}")
def delete_event_discussion(
    opp_id: RowId,
    discussion_id: RowId,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    disc = (
        db.query(EventDiscussion)
        .filter(EventDiscussion.id == discussion_id, EventDiscussion.opportunity_id == opp_id)
        .first()
    )
    if not disc:
        raise HTTPException(status_code=404, detail="Message not found")
    if disc.user_id != user.id and not can_manage(user, disc.opportunity):
        raise HTTPException(status_code=403, detail="Access denied")

    # Remove the whole reply subtree so no reply is left pointing at a deleted message.
    to_delete, frontier = {disc.id}, [disc.id]
    while frontier:
        children = [
            row.id for row in db.query(EventDiscussion.id).filter(EventDiscussion.parent_id.in_(frontier)).all()
        ]
        frontier = [c for c in children if c not in to_delete]
        to_delete.update(frontier)
    db.query(EventDiscussion).filter(EventDiscussion.id.in_(to_delete)).delete(synchronize_session=False)
    db.commit()
    return {"deleted": True, "count": len(to_delete)}


@router.get(
    "/{opp_id}/discussions/summary",
    dependencies=[Depends(rate_limit("disc-summary", 30, 300))],
)
def get_event_discussion_summary(
    opp_id: RowId,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opp = get_visible_opportunity(db, opp_id, user)
    discussions = (
        db.query(EventDiscussion)
        .filter(EventDiscussion.opportunity_id == opp_id)
        .order_by(EventDiscussion.created_at.asc())
        .all()
    )
    feedbacks = (
        db.query(EventFeedback)
        .filter(EventFeedback.opportunity_id == opp_id)
        .order_by(EventFeedback.created_at.desc())
        .all()
    )
    return summarize_event_discussion(opp, discussions, feedbacks)
