"""Shared visibility and permission rules for opportunities.

An opportunity is public only when it is published AND its club account is active and
approved (or it was created by an admin). Every public read path goes through
`public_opportunities()` or `get_visible_opportunity()` so the rule is applied everywhere.
"""

from typing import Optional

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Query, Session, aliased

from app.models import Opportunity, User


def public_opportunities(db: Session) -> Query:
    organiser = aliased(User)
    return (
        db.query(Opportunity)
        .join(organiser, Opportunity.organiser_id == organiser.id)
        .filter(
            Opportunity.status == "published",
            organiser.is_active == True,  # noqa: E712
            or_(organiser.is_approved == True, organiser.role == "admin"),  # noqa: E712
        )
    )


def is_publicly_visible(opp: Opportunity) -> bool:
    org = opp.organiser
    return bool(
        opp.status == "published"
        and org is not None
        and org.is_active
        and (org.is_approved or org.role == "admin")
    )


def can_manage(user: Optional[User], opp: Opportunity) -> bool:
    return bool(user and (user.role == "admin" or (user.role == "organiser" and opp.organiser_id == user.id)))


def get_visible_opportunity(db: Session, opp_id: int, user: Optional[User]) -> Opportunity:
    """404 unless the opportunity is public, or the caller is its organiser or an admin."""
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp or not (is_publicly_visible(opp) or can_manage(user, opp)):
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return opp


def get_public_opportunity(db: Session, opp_id: int) -> Opportunity:
    """For student actions (register, save, post): the event must be live."""
    opp = db.query(Opportunity).filter(Opportunity.id == opp_id).first()
    if not opp or not is_publicly_visible(opp):
        raise HTTPException(status_code=404, detail="Opportunity not found or no longer available.")
    return opp
