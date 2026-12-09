"""Authentication, registration, and profile management routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.database import get_db
from app.models import Notification, User
from app.schemas import (
    LoginRequest,
    RegisterOrganiserRequest,
    RegisterStudentRequest,
    TokenResponse,
    UpdateProfileRequest,
    serialize_user,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/register/student", response_model=TokenResponse, status_code=201)
def register_student(payload: RegisterStudentRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    user = User(
        name=payload.name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        role="student",
        usn=(payload.usn or "").strip().upper(),
        department=payload.department.strip(),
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
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    return TokenResponse(access_token=token, user=serialize_user(user))


@router.post("/register/organiser", response_model=TokenResponse, status_code=201)
def register_organiser(payload: RegisterOrganiserRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    user = User(
        name=payload.name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        role="organiser",
        department=payload.department.strip(),
        club_name=payload.club_name.strip(),
        club_description=payload.club_description.strip(),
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
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    return TokenResponse(access_token=token, user=serialize_user(user))


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated by an administrator.",
        )
    token = create_access_token(user)
    return TokenResponse(access_token=token, user=serialize_user(user))


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return serialize_user(user)


@router.patch("/profile")
def update_profile(
    payload: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.get("/demo-accounts")
def get_demo_accounts():
    """Return non-sensitive demo account hints for RVCE evaluator testing."""
    return {
        "students": [
            {
                "label": "Aarav Sharma (1st Yr CSE · Beginner)",
                "email": "aarav.cs26@rvce.edu.in",
                "password": "Student@123",
                "role": "student",
            },
            {
                "label": "Diya Nair (2nd Yr AI&ML · Intermediate)",
                "email": "diya.ai25@rvce.edu.in",
                "password": "Student@123",
                "role": "student",
            },
            {
                "label": "Rohan Kulkarni (3rd Yr ECE · Robotics)",
                "email": "rohan.ec24@rvce.edu.in",
                "password": "Student@123",
                "role": "student",
            },
        ],
        "organisers": [
            {
                "label": "Coding Club RVCE",
                "email": "codingclub@rvce.edu.in",
                "password": "Club@123",
                "role": "organiser",
            },
            {
                "label": "ACM RVCE Student Chapter",
                "email": "acm@rvce.edu.in",
                "password": "Club@123",
                "role": "organiser",
            },
        ],
        "admin": [
            {
                "label": "RVCE Platform Admin",
                "email": "admin@rvce.edu.in",
                "password": "Admin@123",
                "role": "admin",
            }
        ],
    }
