"""Student dashboard, saved items, deadline tracker, and notifications routes."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai_engine import score_opportunity_for_user, serialize_opportunity_brief
from app.auth import require_role
from app.database import get_db
from app.models import Notification, Opportunity, Registration, SavedOpportunity, User

router = APIRouter(prefix="/api/student", tags=["Student Dashboard"])


@router.get("/dashboard")
def get_student_dashboard(
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    published_opps = db.query(Opportunity).filter(Opportunity.status == "published").all()

    reg_counts = dict(
        db.query(Registration.opportunity_id, func.count(Registration.id))
        .filter(Registration.status != "cancelled")
        .group_by(Registration.opportunity_id)
        .all()
    )

    my_regs = (
        db.query(Registration)
        .filter(Registration.student_id == user.id, Registration.status != "cancelled")
        .order_by(Registration.created_at.desc())
        .all()
    )
    reg_opp_ids = {r.opportunity_id for r in my_regs}

    my_saves = (
        db.query(SavedOpportunity)
        .filter(SavedOpportunity.student_id == user.id)
        .order_by(SavedOpportunity.created_at.desc())
        .all()
    )
    saved_opp_ids = {s.opportunity_id for s in my_saves}

    recommendations = []
    for opp in published_opps:
        enriched = serialize_opportunity_brief(opp, reg_count=reg_counts.get(opp.id, 0))
        enriched.update(score_opportunity_for_user(opp, user))
        enriched["is_registered"] = opp.id in reg_opp_ids
        enriched["is_saved"] = opp.id in saved_opp_ids
        recommendations.append(enriched)

    recommendations.sort(key=lambda x: (x["match_percent"], -x["days_left"]), reverse=True)

    registered_items = []
    total_activity_points = 0
    for r in my_regs:
        if r.opportunity:
            item = serialize_opportunity_brief(r.opportunity, reg_count=reg_counts.get(r.opportunity.id, 0))
            item["registration_status"] = r.status
            item["team_name"] = r.team_name
            item["registered_at"] = r.created_at.isoformat() if r.created_at else None
            registered_items.append(item)
            total_activity_points += r.opportunity.activity_points or 0

    saved_items = []
    for s in my_saves:
        if s.opportunity:
            item = serialize_opportunity_brief(s.opportunity, reg_count=reg_counts.get(s.opportunity.id, 0))
            item.update(score_opportunity_for_user(s.opportunity, user))
            item["is_registered"] = s.opportunity.id in reg_opp_ids
            item["is_saved"] = True
            saved_items.append(item)

    # Deadline tracker: saved or registered or top urgent events sorted soonest first
    tracked_ids = reg_opp_ids | saved_opp_ids
    deadline_tracker = sorted(
        [
            rec
            for rec in recommendations
            if rec["id"] in tracked_ids or rec["days_left"] <= 7
        ],
        key=lambda x: x["days_left"],
    )[:10]

    notifications = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )

    return {
        "recommendations": recommendations[:8],
        "registrations": registered_items,
        "saved": saved_items,
        "deadline_tracker": deadline_tracker,
        "notifications": [
            {
                "id": n.id,
                "title": n.title,
                "message": n.message,
                "type": n.type,
                "opportunity_id": n.opportunity_id,
                "is_read": bool(n.is_read),
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in notifications
        ],
        "summary": {
            "registered_count": len(registered_items),
            "saved_count": len(saved_items),
            "unread_notifications": sum(1 for n in notifications if not n.is_read),
            "potential_activity_points": total_activity_points,
        },
    }


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(
    notif_id: int,
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    notif = (
        db.query(Notification)
        .filter(Notification.id == notif_id, Notification.user_id == user.id)
        .first()
    )
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    notif.is_read = True
    db.commit()
    return {"ok": True}


@router.post("/notifications/read-all")
def mark_all_notifications_read(
    user: User = Depends(require_role("student")),
    db: Session = Depends(get_db),
):
    db.query(Notification).filter(Notification.user_id == user.id).update({"is_read": True})
    db.commit()
    return {"ok": True}
