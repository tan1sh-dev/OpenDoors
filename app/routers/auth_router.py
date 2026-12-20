"""Authentication, registration, profile and account management routes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
    verify_password_timing_safe,
)
from app.config import get_settings
from app.database import get_db
from app.models import (
    ChatMessage,
    EventDiscussion,
    EventFeedback,
    Notification,
    Opportunity,
    TeammatePost,
    User,
)
from app.schemas import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    LoginRequest,
    RegisterOrganiserRequest,
    RegisterStudentRequest,
    TokenResponse,
    UpdateProfileRequest,
    serialize_user,
)
from app.security import client_ip, limiter, rate_limit
from app.seed import DEMO_LOGINS

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

STUDENT_PROFILE_FIELDS = {
    "name", "usn", "department", "year_of_study", "experience_level", "interests", "skills",
    "preferred_categories", "ai_profile_consent", "ai_conversation_consent", "bio",
}
ORGANISER_PROFILE_FIELDS = {"name", "department", "bio", "club_name", "club_description"}
ADMIN_PROFILE_FIELDS = {"name", "department", "bio"}


def _email_taken(db: Session, email: str) -> bool:
    return db.query(User.id).filter(User.email == email).first() is not None


def _commit_new_user(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:  # two sign-ups with the same email at the same moment
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists.")


@router.post(
    "/register/student",
    response_model=TokenResponse,
    status_code=201,
    dependencies=[Depends(rate_limit("register", 5, 600))],
)
def register_student(payload: RegisterStudentRequest, db: Session = Depends(get_db)):
    if _email_taken(db, payload.email):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = User(
        name=payload.name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="student",
        usn=(payload.usn or "").upper(),
        department=payload.department,
        year_of_study=payload.year_of_study,
        experience_level=payload.experience_level,
        interests=payload.interests,
        skills=payload.skills,
        preferred_categories=payload.preferred_categories,
        ai_profile_consent=payload.ai_profile_consent,
        ai_conversation_consent=payload.ai_conversation_consent,
        conversational_signals={"topics": [], "categories": []},
        is_approved=True,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        Notification(
            user_id=user.id,
            title="Welcome to Open Doors (RVCE)!",
            message="Your personalised AI recommendations and deadline tracker are ready.",
            type="system",
        )
    )
    _commit_new_user(db)
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user), user=serialize_user(user))


@router.post(
    "/register/organiser",
    response_model=TokenResponse,
    status_code=201,
    dependencies=[Depends(rate_limit("register", 5, 600))],
)
def register_organiser(payload: RegisterOrganiserRequest, db: Session = Depends(get_db)):
    if _email_taken(db, payload.email):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = User(
        name=payload.name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="organiser",
        department=payload.department,
        club_name=payload.club_name,
        club_description=payload.club_description,
        is_approved=False,  # Requires Admin approval
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        Notification(
            user_id=user.id,
            title="Organiser Registration Received",
            message="Your club account is pending Admin verification. You can preview your dashboard meanwhile.",
            type="system",
        )
    )
    # Let every active admin know there is a club waiting for review.
    for admin in db.query(User).filter(User.role == "admin", User.is_active == True).all():  # noqa: E712
        db.add(
            Notification(
                user_id=admin.id,
                title="New club awaiting approval",
                message=f"{user.club_name} ({user.email}) registered as an organiser.",
                type="moderation",
            )
        )
    _commit_new_user(db)
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user), user=serialize_user(user))


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    ip = client_ip(request)
    # Per-IP and per-account limits slow down password guessing.
    limiter.check(f"login-ip:{ip}", 20, 300)
    limiter.check(f"login-acct:{email}", 10, 900)

    user = db.query(User).filter(User.email == email).first()
    if user and user.role == "system":
        user = None  # the internal importer account can never sign in
    if not verify_password_timing_safe(payload.password, user.password_hash if user else None):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated by an administrator.",
        )
    return TokenResponse(access_token=create_access_token(user), user=serialize_user(user))


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return serialize_user(user)


@router.patch("/profile")
def update_profile(
    payload: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    allowed = {
        "student": STUDENT_PROFILE_FIELDS,
        "organiser": ORGANISER_PROFILE_FIELDS,
        "admin": ADMIN_PROFILE_FIELDS,
    }.get(user.role, set())
    changes = payload.model_dump(exclude_unset=True)
    rejected = sorted(set(changes) - allowed)
    if rejected:
        raise HTTPException(status_code=400, detail=f"These fields cannot be changed for your role: {', '.join(rejected)}")

    if "usn" in changes:
        changes["usn"] = changes["usn"].upper()
    for field, value in changes.items():
        setattr(user, field, value)

    # Opportunities keep a copy of the club name for display; keep them in step.
    if "club_name" in changes:
        db.query(Opportunity).filter(Opportunity.organiser_id == user.id).update(
            {"club_name": changes["club_name"]}, synchronize_session=False
        )
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    limiter.check(f"pwchange:{user.id}", 5, 900)
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Your current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=400, detail="Choose a password different from your current one.")
    user.password_hash = hash_password(payload.new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    # All older sessions are now revoked; hand back a fresh token for this one.
    return {"ok": True, "access_token": create_access_token(user), "user": serialize_user(user)}


def delete_user_and_content(db: Session, user: User) -> None:
    """Remove a user and everything that hangs off them, without leaving orphans."""
    own_posts = select(EventDiscussion.id).where(EventDiscussion.user_id == user.id)
    # Replies by other people to this user's posts stay, detached from the deleted parent.
    db.query(EventDiscussion).filter(EventDiscussion.parent_id.in_(own_posts)).filter(
        EventDiscussion.user_id != user.id
    ).update({"parent_id": None}, synchronize_session=False)
    db.query(EventDiscussion).filter(EventDiscussion.user_id == user.id).delete(synchronize_session=False)
    db.query(EventFeedback).filter(EventFeedback.user_id == user.id).delete(synchronize_session=False)
    db.query(TeammatePost).filter(TeammatePost.user_id == user.id).delete(synchronize_session=False)
    db.query(ChatMessage).filter(ChatMessage.user_id == user.id).delete(synchronize_session=False)

    # Links this user shared stay listed, without saying who shared them.
    db.query(Opportunity).filter(Opportunity.submitted_by_id == user.id).update(
        {"submitted_by_id": None}, synchronize_session=False
    )
    # An organiser's events go too; clear notification links that point at them.
    opp_ids = [o.id for o in user.opportunities]
    if opp_ids:
        db.query(Notification).filter(Notification.opportunity_id.in_(opp_ids)).update(
            {"opportunity_id": None}, synchronize_session=False
        )
        db.query(EventDiscussion).filter(EventDiscussion.opportunity_id.in_(opp_ids)).delete(synchronize_session=False)
    db.delete(user)  # ORM cascades: opportunities (+their registrations etc.), registrations, saves, notifications
    db.commit()


@router.delete("/account")
def delete_account(
    payload: DeleteAccountRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "admin":
        raise HTTPException(status_code=400, detail="Admin accounts must be removed by another admin.")
    limiter.check(f"delete-acct:{user.id}", 5, 900)
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Password is incorrect.")
    delete_user_and_content(db, user)
    return {"deleted": True}


@router.get("/demo-accounts")
def get_demo_accounts():
    """1-click demo logins. Only exposed when DEMO_MODE is on (never in production)."""
    if not get_settings().DEMO_MODE:
        return {"students": [], "organisers": [], "admin": [], "demo_mode": False}
    return {**DEMO_LOGINS, "demo_mode": True}
