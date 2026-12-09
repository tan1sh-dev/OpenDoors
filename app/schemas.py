"""Pydantic request/response schemas for Open Doors API."""

from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, Field


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class RegisterStudentRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=4, max_length=180)
    password: str = Field(..., min_length=6)
    usn: Optional[str] = ""
    department: str = "CSE"
    year_of_study: int = Field(default=1, ge=1, le=4)
    experience_level: str = "Beginner"
    interests: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    preferred_categories: List[str] = Field(default_factory=list)
    ai_profile_consent: bool = True
    ai_conversation_consent: bool = True


class RegisterOrganiserRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=4, max_length=180)
    password: str = Field(..., min_length=6)
    club_name: str = Field(..., min_length=2, max_length=120)
    club_description: str = ""
    department: str = "General"


class LoginRequest(BaseModel):
    email: str
    password: str


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = None
    usn: Optional[str] = None
    department: Optional[str] = None
    year_of_study: Optional[int] = Field(default=None, ge=1, le=4)
    experience_level: Optional[str] = None
    interests: Optional[List[str]] = None
    skills: Optional[List[str]] = None
    preferred_categories: Optional[List[str]] = None
    ai_profile_consent: Optional[bool] = None
    ai_conversation_consent: Optional[bool] = None
    bio: Optional[str] = None
    club_name: Optional[str] = None
    club_description: Optional[str] = None


class OpportunityCreateRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    category: str
    description: str = Field(..., min_length=10)
    eligibility: str = "Open to all RVCE students"
    eligible_years: List[int] = Field(default_factory=lambda: [1, 2, 3, 4])
    eligible_departments: List[str] = Field(default_factory=lambda: ["ALL"])
    beginner_friendly: bool = True
    difficulty: str = "Beginner"
    required_skills: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    venue: str = "RVCE Campus"
    mode: str = "Offline"
    deadline: datetime
    event_date: datetime
    registration_link: str = ""
    fee: str = "Free"
    activity_points: int = Field(default=10, ge=0, le=100)
    max_participants: int = Field(default=150, ge=1)
    featured: bool = False


class OpportunityUpdateRequest(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    eligibility: Optional[str] = None
    eligible_years: Optional[List[int]] = None
    eligible_departments: Optional[List[str]] = None
    beginner_friendly: Optional[bool] = None
    difficulty: Optional[str] = None
    required_skills: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    venue: Optional[str] = None
    mode: Optional[str] = None
    deadline: Optional[datetime] = None
    event_date: Optional[datetime] = None
    registration_link: Optional[str] = None
    fee: Optional[str] = None
    activity_points: Optional[int] = None
    max_participants: Optional[int] = None
    status: Optional[str] = None
    featured: Optional[bool] = None


class RegistrationRequest(BaseModel):
    team_name: str = ""
    notes: str = ""


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1500)
    session_id: str = "default"
    opportunity_id: Optional[int] = None
    use_profile: Optional[bool] = None


class ParseNoticeRequest(BaseModel):
    raw_text: str = Field(..., min_length=10, max_length=8000)


class TeammatePostRequest(BaseModel):
    looking_for_skills: List[str] = Field(default_factory=list)
    message: str = Field(..., min_length=5, max_length=500)


class EventFeedbackRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(..., min_length=3, max_length=1000)


class EventDiscussionRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=1000)
    parent_id: Optional[int] = None


class GeminiKeyTestRequest(BaseModel):
    api_key: Optional[str] = None


def serialize_user(user: Any) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "usn": user.usn or "",
        "department": user.department or "CSE",
        "year_of_study": user.year_of_study or 1,
        "experience_level": user.experience_level or "Beginner",
        "interests": user.interests or [],
        "skills": user.skills or [],
        "preferred_categories": user.preferred_categories or [],
        "ai_profile_consent": bool(user.ai_profile_consent),
        "ai_conversation_consent": bool(getattr(user, "ai_conversation_consent", True)),
        "conversational_signals": getattr(user, "conversational_signals", None) or {"topics": [], "categories": []},
        "bio": user.bio or "",
        "club_name": user.club_name or "",
        "club_description": user.club_description or "",
        "is_approved": bool(user.is_approved),
        "is_active": bool(user.is_active),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }
