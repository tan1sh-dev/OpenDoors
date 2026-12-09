"""Organiser workspace and Admin management & SDG 4 analytics routes."""

from pydantic import BaseModel
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai_engine import serialize_opportunity_brief
from app.auth import require_role
from app.database import get_db
from app.models import Opportunity, Registration, User
from app.schemas import serialize_user

router = APIRouter(prefix="/api", tags=["Organiser & Admin"])


class AdminUserPatch(BaseModel):
    is_approved: Optional[bool] = None
    is_active: Optional[bool] = None


class AdminOppPatch(BaseModel):
    status: Optional[str] = None
    featured: Optional[bool] = None


@router.get("/organiser/overview")
def organiser_overview(
    user: User = Depends(require_role("organiser", "admin")),
    db: Session = Depends(get_db),
):
    query = db.query(Opportunity)
    if user.role != "admin":
        query = query.filter(Opportunity.organiser_id == user.id)
    opps = query.order_by(Opportunity.created_at.desc()).all()

    reg_counts = dict(
        db.query(Registration.opportunity_id, func.count(Registration.id))
        .filter(Registration.status != "cancelled")
        .group_by(Registration.opportunity_id)
        .all()
    )

    items = [serialize_opportunity_brief(o, reg_count=reg_counts.get(o.id, 0)) for o in opps]
    total_regs = sum(i["registrations_count"] for i in items)
    return {
        "club_name": user.club_name or user.name,
        "is_approved": bool(user.is_approved),
        "opportunities": items,
        "metrics": {
            "total_opportunities": len(items),
            "published_count": sum(1 for i in items if i["status"] == "published"),
            "total_registrations": total_regs,
        },
    }


@router.get("/admin/overview")
def admin_overview(
    user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.desc()).all()
    opps = db.query(Opportunity).order_by(Opportunity.created_at.desc()).all()
    regs = db.query(Registration).filter(Registration.status != "cancelled").all()

    reg_counts: dict[int, int] = {}
    for r in regs:
        reg_counts[r.opportunity_id] = reg_counts.get(r.opportunity_id, 0) + 1

    students = [u for u in users if u.role == "student"]
    organisers = [u for u in users if u.role == "organiser"]
    first_year_students = sum(1 for s in students if s.year_of_study == 1)
    beginner_opps = sum(1 for o in opps if o.beginner_friendly)

    return {
        "kpis": {
            "total_users": len(users),
            "students_count": len(students),
            "organisers_count": len(organisers),
            "pending_organisers": sum(1 for o in organisers if not o.is_approved),
            "total_opportunities": len(opps),
            "published_opportunities": sum(1 for o in opps if o.status == "published"),
            "total_registrations": len(regs),
            "sdg4_beginner_ratio_pct": round((beginner_opps / len(opps)) * 100) if opps else 0,
            "first_year_students": first_year_students,
        },
        "users": [serialize_user(u) for u in users],
        "opportunities": [
            serialize_opportunity_brief(o, reg_count=reg_counts.get(o.id, 0)) for o in opps
        ],
    }


@router.patch("/admin/users/{target_id}")
def admin_update_user(
    target_id: int,
    payload: AdminUserPatch,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == target_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.is_approved is not None:
        target.is_approved = payload.is_approved
    if payload.is_active is not None:
        if target.id == admin.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="Cannot deactivate your own admin account.")
        target.is_active = payload.is_active
    db.commit()
    db.refresh(target)
    return serialize_user(target)


@router.patch("/admin/opportunities/{opp_id}")
def admin_update_opportunity(
    opp_id: int,
    payload: AdminOppPatch,
    admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    if payload.status is not None:
        opp.status = payload.status
    if payload.featured is not None:
        opp.featured = payload.featured
    db.commit()
    db.refresh(opp)
    return serialize_opportunity_brief(opp)
