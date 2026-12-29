"""Organiser workspace and Admin management & SDG 4 analytics routes."""

import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from app.ai_engine import serialize_opportunity_brief
from app.auth import hash_password, require_role
from app.database import get_db
from app.models import Notification, Opportunity, Registration, User
from app.routers.auth_router import delete_user_and_content
from app.schemas import AdminOppPatch, AdminUserPatch, RowId, serialize_user

router = APIRouter(prefix="/api", tags=["Organiser & Admin"])


def _reg_counts(db: Session) -> dict[int, int]:
    return dict(
        db.query(Registration.opportunity_id, func.count(Registration.id))
        .filter(Registration.status != "cancelled")
        .group_by(Registration.opportunity_id)
        .all()
    )


@router.get("/organiser/overview")
def organiser_overview(
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    query = db.query(Opportunity)
    if user.role != "admin":
        query = query.filter(Opportunity.organiser_id == user.id)
    opps = query.order_by(Opportunity.created_at.desc()).limit(500).all()
    reg_counts = _reg_counts(db)

    items = []
    for o in opps:
        item = serialize_opportunity_brief(o, reg_count=reg_counts.get(o.id, 0))
        item["max_participants"] = o.max_participants
        items.append(item)
    return {
        "club_name": user.club_name or user.name,
        "is_approved": bool(user.is_approved),
        "opportunities": items,
        "metrics": {
            "total_opportunities": len(items),
            "published_count": sum(1 for i in items if i["status"] == "published"),
            "total_registrations": sum(i["registrations_count"] for i in items),
        },
    }


@router.get("/admin/overview")
def admin_overview(
    q: Optional[str] = Query(default=None, max_length=120),
    role: Optional[str] = Query(default=None, pattern="^(student|organiser|admin)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    opps = db.query(Opportunity).order_by(Opportunity.created_at.desc()).limit(500).all()
    reg_counts = _reg_counts(db)
    total_regs = sum(reg_counts.values())

    count_role = lambda r: db.query(User).filter(User.role == r).count()  # noqa: E731
    people = db.query(User).filter(User.role != "system")  # the internal importer account is not a person
    pending_organisers = (
        db.query(User).filter(User.role == "organiser", User.is_approved == False).count()  # noqa: E712
    )
    first_year_students = db.query(User).filter(User.role == "student", User.year_of_study == 1).count()
    total_opps = db.query(Opportunity).count()
    beginner_opps = db.query(Opportunity).filter(Opportunity.beginner_friendly == True).count()  # noqa: E712

    users_q = people
    if role:
        users_q = users_q.filter(User.role == role)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        users_q = users_q.filter(
            or_(func.lower(User.name).like(like), func.lower(User.email).like(like), func.lower(User.club_name).like(like))
        )
    users_total = users_q.count()
    # Clubs awaiting approval first, then newest.
    pending_first = case((User.role == "organiser", case((User.is_approved == False, 0), else_=1)), else_=1)  # noqa: E712
    users = users_q.order_by(pending_first, User.created_at.desc()).offset(offset).limit(limit).all()

    return {
        "kpis": {
            "total_users": people.count(),
            "students_count": count_role("student"),
            "organisers_count": count_role("organiser"),
            "pending_organisers": pending_organisers,
            "total_opportunities": total_opps,
            "published_opportunities": db.query(Opportunity).filter(Opportunity.status == "published").count(),
            "total_registrations": total_regs,
            "sdg4_beginner_ratio_pct": round((beginner_opps / total_opps) * 100) if total_opps else 0,
            "first_year_students": first_year_students,
        },
        "users": [serialize_user(u) for u in users],
        "users_total": users_total,
        "users_limit": limit,
        "users_offset": offset,
        "opportunities": [_admin_opp(o, reg_counts.get(o.id, 0)) for o in opps],
    }


def _admin_opp(opp: Opportunity, reg_count: int) -> dict:
    """The public fields plus where an item came from. Admin only: who shared a link is private."""
    data = serialize_opportunity_brief(opp, reg_count=reg_count)
    data["source_name"] = opp.source.name if opp.source else ("Imported" if opp.is_external else "")
    data["submitted_by"] = (
        {"name": opp.submitted_by.name, "email": opp.submitted_by.email} if opp.submitted_by else None
    )
    data["link"] = opp.external_url or opp.registration_link or ""
    return data


def _active_admin_count(db: Session) -> int:
    return db.query(User).filter(User.role == "admin", User.is_active == True).count()  # noqa: E712


@router.patch("/admin/users/{target_id}")
def admin_update_user(
    target_id: RowId,
    payload: AdminUserPatch,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == target_id, User.role != "system").first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.is_approved is not None and target.role == "organiser" and payload.is_approved != target.is_approved:
        target.is_approved = payload.is_approved
        db.add(
            Notification(
                user_id=target.id,
                title="Club approved" if payload.is_approved else "Club approval revoked",
                message=(
                    "Your club is verified. You can now publish opportunities."
                    if payload.is_approved
                    else "An admin revoked your club's approval. Your events are hidden until it is restored."
                ),
                type="moderation",
            )
        )
    if payload.is_active is not None:
        if target.id == admin.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="Cannot deactivate your own admin account.")
        if target.role == "admin" and not payload.is_active and target.is_active and _active_admin_count(db) <= 1:
            raise HTTPException(status_code=400, detail="At least one active admin is required.")
        target.is_active = payload.is_active
    db.commit()
    db.refresh(target)
    return serialize_user(target)


@router.post("/admin/users/{target_id}/reset-password")
def admin_reset_password(
    target_id: RowId,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Set a one-off temporary password (shown once) and sign the user out everywhere."""
    target = db.query(User).filter(User.id == target_id, User.role != "system").first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="Use Change Password for your own account.")
    temp = "Od-" + secrets.token_urlsafe(9) + "7"
    target.password_hash = hash_password(temp)
    target.password_changed_at = datetime.now(timezone.utc)
    db.add(
        Notification(
            user_id=target.id,
            title="Password reset by an admin",
            message="Sign in with the temporary password you were given, then change it from your dashboard.",
            type="security",
        )
    )
    db.commit()
    return {"temporary_password": temp, "email": target.email}


@router.delete("/admin/users/{target_id}")
def admin_delete_user(
    target_id: RowId,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == target_id, User.role != "system").first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account.")
    if target.role == "admin" and target.is_active and _active_admin_count(db) <= 1:
        raise HTTPException(status_code=400, detail="At least one active admin is required.")
    delete_user_and_content(db, target)
    return {"deleted": True, "id": target_id}


@router.patch("/admin/opportunities/{opp_id}")
def admin_update_opportunity(
    opp_id: RowId,
    payload: AdminOppPatch,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if payload.status is not None and payload.status != opp.status:
        previous = opp.status
        opp.status = payload.status
        if payload.status == "published" and previous == "pending" and opp.submitted_by_id:
            db.add(
                Notification(
                    user_id=opp.submitted_by_id,
                    title=f"Now listed: {opp.title}",
                    message="Thanks for sharing it. Other students can now find it on Open Doors.",
                    type="update",
                    opportunity_id=opp.id,
                )
            )
        if payload.status == "removed" and opp.organiser_id != admin.id and not opp.is_external:
            db.add(
                Notification(
                    user_id=opp.organiser_id,
                    title=f"Removed by admin: {opp.title}",
                    message="An admin took this opportunity down. Contact the platform admin for details.",
                    type="moderation",
                    opportunity_id=opp.id,
                )
            )
        if previous == "published" and payload.status in ("removed", "archived"):
            for reg in db.query(Registration).filter(
                Registration.opportunity_id == opp.id, Registration.status != "cancelled"
            ):
                db.add(
                    Notification(
                        user_id=reg.student_id,
                        title=f"No longer available: {opp.title}",
                        message="This opportunity has been withdrawn from Open Doors.",
                        type="update",
                    )
                )
    if payload.featured is not None:
        opp.featured = payload.featured
    db.commit()
    db.refresh(opp)
    return _admin_opp(opp, 0)
