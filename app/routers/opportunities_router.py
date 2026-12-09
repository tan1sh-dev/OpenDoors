"""Opportunity discovery, details, registration, bookmarking, ICS calendar, and teammate finder routes."""

from datetime import timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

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
    TeammatePostRequest,
)

router = APIRouter(prefix="/api/opportunities", tags=["Opportunities"])


def _reg_counts_map(db: Session) -> dict[int, int]:
    rows = (
        db.query(Registration.opportunity_id, func.count(Registration.id))
        .filter(Registration.status != "cancelled")
        .group_by(Registration.opportunity_id)
        .all()
    )
    return {opp_id: count for opp_id, count in rows}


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


def _enrich_opportunity(
    opp: Opportunity,
    user: Optional[User],
    reg_count: int,
    registered_ids: set[int],
    saved_ids: set[int],
    fb_stats: Optional[tuple[float, int]] = None,
) -> dict:
    data = serialize_opportunity_brief(opp, reg_count=reg_count)
    ai_score = score_opportunity_for_user(opp, user)
    data.update(ai_score)
    data["is_registered"] = opp.id in registered_ids
    data["is_saved"] = opp.id in saved_ids
    data["avg_rating"] = fb_stats[0] if fb_stats else None
    data["feedback_count"] = fb_stats[1] if fb_stats else 0
    return data


@router.get("/stats")
def get_platform_stats(db: Session = Depends(get_db)):
    active_opps = db.query(Opportunity).filter(Opportunity.status == "published").all()
    clubs_count = (
        db.query(User)
        .filter(User.role == "organiser", User.is_approved == True)  # noqa: E712
        .count()
    )
    students_count = db.query(User).filter(User.role == "student").count()
    regs_count = db.query(Registration).filter(Registration.status != "cancelled").count()
    urgent_count = sum(1 for o in active_opps if days_until(o.deadline) <= 5)
    beginner_count = sum(1 for o in active_opps if o.beginner_friendly)

    categories: dict[str, int] = {}
    for o in active_opps:
        categories[o.category] = categories.get(o.category, 0) + 1

    return {
        "active_opportunities": len(active_opps),
        "verified_clubs": clubs_count,
        "students_registered": students_count,
        "total_registrations": regs_count,
        "urgent_deadlines": urgent_count,
        "beginner_friendly_count": beginner_count,
        "categories": categories,
    }


@router.get("")
def list_opportunities(
    q: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    difficulty: Optional[str] = Query(default=None),
    mode: Optional[str] = Query(default=None),
    year: Optional[int] = Query(default=None),
    department: Optional[str] = Query(default=None),
    beginner_only: bool = Query(default=False),
    urgent_only: bool = Query(default=False),
    featured_only: bool = Query(default=False),
    sort: str = Query(default="recommended"),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opps = db.query(Opportunity).filter(Opportunity.status == "published").all()
    counts = _reg_counts_map(db)
    fb_map = _feedback_stats_map(db)

    registered_ids: set[int] = set()
    saved_ids: set[int] = set()
    if user:
        registered_ids = {
            r.opportunity_id
            for r in db.query(Registration)
            .filter(Registration.student_id == user.id, Registration.status != "cancelled")
            .all()
        }
        saved_ids = {
            s.opportunity_id
            for s in db.query(SavedOpportunity)
            .filter(SavedOpportunity.student_id == user.id)
            .all()
        }

    filtered = []
    q_lower = (q or "").strip().lower()
    for opp in opps:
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
                [
                    opp.title,
                    opp.description,
                    opp.club_name,
                    opp.category,
                    opp.venue,
                    opp.eligibility,
                ]
                + (opp.required_skills or [])
                + (opp.tags or [])
            ).lower()
            if q_lower not in haystack:
                continue

        enriched = _enrich_opportunity(
            opp, user, counts.get(opp.id, 0), registered_ids, saved_ids, fb_map.get(opp.id)
        )
        filtered.append(enriched)

    if sort == "deadline":
        filtered.sort(key=lambda x: x["days_left"])
    elif sort == "popular":
        filtered.sort(key=lambda x: x["registrations_count"], reverse=True)
    elif sort == "newest":
        filtered.sort(key=lambda x: x["id"], reverse=True)
    else:  # recommended
        filtered.sort(key=lambda x: (x["match_percent"], -x["days_left"]), reverse=True)

    return {"items": filtered, "total": len(filtered)}


@router.get("/{opp_id}")
def get_opportunity_detail(
    opp_id: int,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    counts = _reg_counts_map(db)
    fb_map = _feedback_stats_map(db)
    registered_ids: set[int] = set()
    saved_ids: set[int] = set()
    if user:
        registered_ids = {
            r.opportunity_id
            for r in db.query(Registration)
            .filter(Registration.student_id == user.id, Registration.status != "cancelled")
            .all()
        }
        saved_ids = {
            s.opportunity_id
            for s in db.query(SavedOpportunity)
            .filter(SavedOpportunity.student_id == user.id)
            .all()
        }

    data = _enrich_opportunity(opp, user, counts.get(opp.id, 0), registered_ids, saved_ids, fb_map.get(opp.id))
    data["prep_roadmap"] = generate_prep_roadmap(opp, user)

    posts = (
        db.query(TeammatePost)
        .filter(TeammatePost.opportunity_id == opp.id)
        .order_by(TeammatePost.created_at.desc())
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
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in posts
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
            "user_id": f.user_id,
            "user_name": f.user.name,
            "department": f.user.department,
            "year_of_study": f.user.year_of_study,
            "rating": f.rating,
            "comment": f.comment,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        }
        for f in feedbacks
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
            "user_id": d.user_id,
            "user_name": d.user.club_name if d.user.role == "organiser" and d.user.club_name else d.user.name,
            "user_role": d.user.role,
            "department": d.user.department,
            "year_of_study": d.user.year_of_study,
            "message": d.message,
            "created_at": d.created_at.isoformat() if d.created_at else None,
        }
        for d in discussions
    ]
    data["discussion_ai_summary"] = summarize_event_discussion(opp, discussions, feedbacks)
    return data


@router.get("/{opp_id}/ics")
def download_ics(opp_id: int, db: Session = Depends(get_db)):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    dl = opp.deadline
    if dl.tzinfo is None:
        dl = dl.replace(tzinfo=timezone.utc)
    start_str = dl.strftime("%Y%m%dT%H%M%SZ")
    end_str = (dl + timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ")

    ics_content = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Open Doors RVCE//SDG4 Platform//EN",
            "BEGIN:VEVENT",
            f"UID:open-doors-opp-{opp.id}@rvce.edu.in",
            f"DTSTART:{start_str}",
            f"DTEND:{end_str}",
            f"SUMMARY:[Deadline] {opp.title} ({opp.club_name})",
            f"LOCATION:{opp.venue}",
            f"DESCRIPTION:{opp.eligibility} | {opp.registration_link}",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )
    return Response(
        content=ics_content,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="open-doors-event-{opp.id}.ics"'},
    )


@router.post("", status_code=201)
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

    opp = Opportunity(
        title=payload.title.strip(),
        category=payload.category.strip(),
        organiser_id=user.id,
        club_name=user.club_name or user.name,
        description=payload.description.strip(),
        eligibility=payload.eligibility.strip(),
        eligible_years=payload.eligible_years,
        eligible_departments=payload.eligible_departments,
        beginner_friendly=payload.beginner_friendly,
        difficulty=payload.difficulty,
        required_skills=payload.required_skills,
        tags=payload.tags,
        venue=payload.venue.strip(),
        mode=payload.mode,
        deadline=payload.deadline,
        event_date=payload.event_date,
        registration_link=payload.registration_link.strip(),
        fee=payload.fee.strip(),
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
    opp_id: int,
    payload: OpportunityUpdateRequest,
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if user.role != "admin" and opp.organiser_id != user.id:
        raise HTTPException(status_code=403, detail="You can only edit your own club opportunities.")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(opp, field, value)
    db.commit()
    db.refresh(opp)
    return serialize_opportunity_brief(opp)


@router.delete("/{opp_id}")
def delete_opportunity(
    opp_id: int,
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if user.role != "admin" and opp.organiser_id != user.id:
        raise HTTPException(status_code=403, detail="You can only delete your own club opportunities.")

    db.delete(opp)
    db.commit()
    return {"deleted": True, "id": opp_id}


@router.post("/{opp_id}/register")
def register_for_opportunity(
    opp_id: int,
    payload: RegistrationRequest,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id, Opportunity.status == "published").first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found or unavailable.")

    existing = (
        db.query(Registration)
        .filter(Registration.student_id == user.id, Registration.opportunity_id == opp_id)
        .first()
    )
    if existing and existing.status != "cancelled":
        return {"already_registered": True, "registration_id": existing.id}

    if existing:
        existing.status = "registered"
        existing.team_name = payload.team_name
        existing.notes = payload.notes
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
    opp_id: int,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    reg = (
        db.query(Registration)
        .filter(Registration.student_id == user.id, Registration.opportunity_id == opp_id)
        .first()
    )
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")
    reg.status = "cancelled"
    db.commit()
    return {"cancelled": True}


@router.post("/{opp_id}/save")
def save_opportunity(
    opp_id: int,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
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
    opp_id: int,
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


@router.get("/{opp_id}/registrations")
def get_opportunity_registrations(
    opp_id: int,
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if user.role != "admin" and opp.organiser_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    regs = (
        db.query(Registration)
        .filter(Registration.opportunity_id == opp_id, Registration.status != "cancelled")
        .all()
    )
    return {
        "opportunity_title": opp.title,
        "items": [
            {
                "id": r.id,
                "student_name": r.student.name,
                "email": r.student.email,
                "usn": r.student.usn,
                "department": r.student.department,
                "year_of_study": r.student.year_of_study,
                "team_name": r.team_name,
                "notes": r.notes,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in regs
        ],
    }


@router.post("/{opp_id}/teammates", status_code=201)
def create_teammate_post(
    opp_id: int,
    payload: TeammatePostRequest,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    post = TeammatePost(
        opportunity_id=opp_id,
        user_id=user.id,
        looking_for_skills=payload.looking_for_skills,
        message=payload.message.strip(),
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
        "created_at": post.created_at.isoformat() if post.created_at else None,
    }


@router.post("/{opp_id}/feedback", status_code=201)
def submit_event_feedback(
    opp_id: int,
    payload: EventFeedbackRequest,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    existing = (
        db.query(EventFeedback)
        .filter(EventFeedback.opportunity_id == opp_id, EventFeedback.user_id == user.id)
        .first()
    )
    if existing:
        existing.rating = payload.rating
        existing.comment = payload.comment.strip()
        fb = existing
    else:
        fb = EventFeedback(
            opportunity_id=opp_id,
            user_id=user.id,
            rating=payload.rating,
            comment=payload.comment.strip(),
        )
        db.add(fb)

    db.commit()
    db.refresh(fb)
    return {
        "id": fb.id,
        "user_id": user.id,
        "user_name": user.name,
        "department": user.department,
        "year_of_study": user.year_of_study,
        "rating": fb.rating,
        "comment": fb.comment,
        "created_at": fb.created_at.isoformat() if fb.created_at else None,
    }


@router.delete("/{opp_id}/feedback/{feedback_id}")
def delete_event_feedback(
    opp_id: int,
    feedback_id: int,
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
    if user.role != "admin" and fb.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    db.delete(fb)
    db.commit()
    return {"deleted": True}


@router.post("/{opp_id}/discussions", status_code=201)
def post_event_discussion(
    opp_id: int,
    payload: EventDiscussionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    disc = EventDiscussion(
        opportunity_id=opp_id,
        user_id=user.id,
        parent_id=payload.parent_id,
        message=payload.message.strip(),
    )
    db.add(disc)
    db.commit()
    db.refresh(disc)
    return {
        "id": disc.id,
        "parent_id": disc.parent_id,
        "user_id": user.id,
        "user_name": user.club_name if user.role == "organiser" and user.club_name else user.name,
        "user_role": user.role,
        "department": user.department,
        "year_of_study": user.year_of_study,
        "message": disc.message,
        "created_at": disc.created_at.isoformat() if disc.created_at else None,
    }


@router.get("/{opp_id}/discussions/summary")
def get_event_discussion_summary(
    opp_id: int,
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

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
