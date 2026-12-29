"""Pydantic request/response schemas for Open Doors API.

Every request body is validated for type, length and allowed values so malformed input is
rejected with 422 instead of reaching the database.
"""

import re
from datetime import datetime, timezone
from typing import Annotated, Any, List, Literal, Optional

from fastapi import Path
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.config import get_settings

CATEGORIES = (
    "Hackathon", "Workshop", "Bootcamp", "Competition",
    "Internship", "Research", "Volunteering", "Seminar",
)
Category = Literal[
    "Hackathon", "Workshop", "Bootcamp", "Competition",
    "Internship", "Research", "Volunteering", "Seminar",
]
Mode = Literal["Offline", "Online", "Hybrid"]
Level = Literal["Beginner", "Intermediate", "Advanced"]
OppStatus = Literal["published", "pending", "archived", "removed"]
OrganiserOppStatus = Literal["published", "archived"]

# Ids are 32-bit integers in the database; anything larger cannot exist and must not reach it.
MAX_ID = 2**31 - 1
RowId = Annotated[int, Path(ge=1, le=MAX_ID)]
BodyId = Annotated[int, Field(ge=1, le=MAX_ID)]

ShortText = Annotated[str, Field(min_length=1, max_length=60)]

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_PASSWORD_MIN = 8


def _clean_list(values: Optional[List[str]], max_items: int = 20) -> Optional[List[str]]:
    if values is None:
        return None
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        v = (v or "").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    if len(out) > max_items:
        raise ValueError(f"At most {max_items} items allowed.")
    return out


def normalise_email(value: str) -> str:
    email = (value or "").strip().lower()
    if len(email) > 180 or not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    allowed = get_settings().ALLOWED_EMAIL_DOMAINS
    if allowed:
        domain = email.rsplit("@", 1)[1]
        if not any(domain == d or domain.endswith("." + d) for d in allowed):
            raise ValueError(f"Use your institutional email ({', '.join('@' + d for d in allowed)}).")
    return email


def validate_password(value: str) -> str:
    if len(value) < _PASSWORD_MIN:
        raise ValueError(f"Password must be at least {_PASSWORD_MIN} characters.")
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes.")  # bcrypt limit
    if value.lower() == value or not any(ch.isdigit() for ch in value):
        raise ValueError("Password needs at least one digit and one uppercase letter.")
    return value


def validate_http_url(value: Optional[str]) -> Optional[str]:
    """Only http(s) links are allowed, so a stored link can never run script (javascript:, data:)."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return ""
    if len(value) > 400:
        raise ValueError("Link is too long (max 400 characters).")
    if not re.match(r"^https?://[^\s/$.?#].[^\s]*$", value, re.IGNORECASE):
        raise ValueError("Link must start with http:// or https://")
    return value


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class RegisterStudentRequest(StrictModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str
    password: str
    usn: Optional[str] = Field(default="", max_length=32)
    department: str = Field(default="CSE", min_length=1, max_length=64)
    year_of_study: int = Field(default=1, ge=1, le=4)
    experience_level: Level = "Beginner"
    interests: List[ShortText] = Field(default_factory=list)
    skills: List[ShortText] = Field(default_factory=list)
    preferred_categories: List[ShortText] = Field(default_factory=list)
    ai_profile_consent: bool = True
    ai_conversation_consent: bool = True

    check_email = field_validator("email")(lambda cls, v: normalise_email(v))
    check_password = field_validator("password")(lambda cls, v: validate_password(v))
    check_lists = field_validator("interests", "skills", "preferred_categories")(lambda cls, v: _clean_list(v))


class RegisterOrganiserRequest(StrictModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str
    password: str
    club_name: str = Field(..., min_length=2, max_length=120)
    club_description: str = Field(default="", max_length=2000)
    department: str = Field(default="General", min_length=1, max_length=64)

    check_email = field_validator("email")(lambda cls, v: normalise_email(v))
    check_password = field_validator("password")(lambda cls, v: validate_password(v))


class LoginRequest(StrictModel):
    email: str = Field(..., min_length=3, max_length=180)
    password: str = Field(..., min_length=1, max_length=200)


class ChangePasswordRequest(StrictModel):
    current_password: str = Field(..., min_length=1, max_length=200)
    new_password: str

    check_password = field_validator("new_password")(lambda cls, v: validate_password(v))


class DeleteAccountRequest(StrictModel):
    password: str = Field(..., min_length=1, max_length=200)


class UpdateProfileRequest(StrictModel):
    """Every field is optional, but a field that is sent may not be null."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    usn: Optional[str] = Field(default=None, max_length=32)
    department: Optional[str] = Field(default=None, min_length=1, max_length=64)
    year_of_study: Optional[int] = Field(default=None, ge=1, le=4)
    experience_level: Optional[Level] = None
    interests: Optional[List[ShortText]] = None
    skills: Optional[List[ShortText]] = None
    preferred_categories: Optional[List[ShortText]] = None
    ai_profile_consent: Optional[bool] = None
    ai_conversation_consent: Optional[bool] = None
    bio: Optional[str] = Field(default=None, max_length=1000)
    club_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    club_description: Optional[str] = Field(default=None, max_length=2000)

    check_lists = field_validator("interests", "skills", "preferred_categories")(lambda cls, v: _clean_list(v))

    @model_validator(mode="before")
    @classmethod
    def _no_nulls(cls, data: Any) -> Any:
        if isinstance(data, dict):
            nulls = [k for k, v in data.items() if v is None]
            if nulls:
                raise ValueError(f"These fields cannot be null: {', '.join(sorted(nulls))}")
        return data


class _OpportunityFields(StrictModel):
    eligible_years: Optional[List[int]] = None
    eligible_departments: Optional[List[ShortText]] = None
    required_skills: Optional[List[ShortText]] = None
    tags: Optional[List[ShortText]] = None
    registration_link: Optional[str] = None
    deadline: Optional[datetime] = None
    event_date: Optional[datetime] = None

    check_link = field_validator("registration_link")(lambda cls, v: validate_http_url(v))
    check_lists = field_validator("eligible_departments", "required_skills", "tags")(lambda cls, v: _clean_list(v))
    check_dates = field_validator("deadline", "event_date")(lambda cls, v: _as_utc(v))

    @field_validator("eligible_years")
    @classmethod
    def _years(cls, v: Optional[List[int]]) -> Optional[List[int]]:
        if v is None:
            return None
        years = sorted(set(v))
        if not years or any(y not in (1, 2, 3, 4) for y in years):
            raise ValueError("eligible_years must be a non-empty list of 1-4.")
        return years


class OpportunityCreateRequest(_OpportunityFields):
    title: str = Field(..., min_length=3, max_length=200)
    category: Category
    description: str = Field(..., min_length=10, max_length=5000)
    eligibility: str = Field(default="Open to all RVCE students", min_length=1, max_length=1000)
    eligible_years: List[int] = Field(default_factory=lambda: [1, 2, 3, 4])
    eligible_departments: List[ShortText] = Field(default_factory=lambda: ["ALL"])
    beginner_friendly: bool = True
    difficulty: Level = "Beginner"
    required_skills: List[ShortText] = Field(default_factory=list)
    tags: List[ShortText] = Field(default_factory=list)
    venue: str = Field(default="RVCE Campus", min_length=1, max_length=180)
    mode: Mode = "Offline"
    deadline: datetime
    event_date: datetime
    registration_link: str = ""
    fee: str = Field(default="Free", min_length=1, max_length=64)
    activity_points: int = Field(default=10, ge=0, le=100)
    max_participants: int = Field(default=150, ge=1, le=100000)
    featured: bool = False

    @model_validator(mode="after")
    def _dates_order(self):
        if self.event_date < self.deadline:
            raise ValueError("Event date cannot be before the registration deadline.")
        return self


class OpportunityUpdateRequest(_OpportunityFields):
    title: Optional[str] = Field(default=None, min_length=3, max_length=200)
    category: Optional[Category] = None
    description: Optional[str] = Field(default=None, min_length=10, max_length=5000)
    eligibility: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    beginner_friendly: Optional[bool] = None
    difficulty: Optional[Level] = None
    venue: Optional[str] = Field(default=None, min_length=1, max_length=180)
    mode: Optional[Mode] = None
    fee: Optional[str] = Field(default=None, min_length=1, max_length=64)
    activity_points: Optional[int] = Field(default=None, ge=0, le=100)
    max_participants: Optional[int] = Field(default=None, ge=1, le=100000)
    # Organisers may only open/close their own events; admin-only fields live in AdminOppPatch.
    status: Optional[OrganiserOppStatus] = None

    @model_validator(mode="before")
    @classmethod
    def _no_nulls(cls, data: Any) -> Any:
        if isinstance(data, dict):
            nulls = [k for k, v in data.items() if v is None]
            if nulls:
                raise ValueError(f"These fields cannot be null: {', '.join(sorted(nulls))}")
        return data


class AdminUserPatch(StrictModel):
    is_approved: Optional[bool] = None
    is_active: Optional[bool] = None


class AdminOppPatch(StrictModel):
    status: Optional[OppStatus] = None
    featured: Optional[bool] = None


class RegistrationRequest(StrictModel):
    team_name: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)


class ChatRequest(StrictModel):
    message: str = Field(..., min_length=1, max_length=1500)
    session_id: str = Field(default="default", min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_\-]+$")
    opportunity_id: Optional[BodyId] = None
    use_profile: Optional[bool] = None


class ParseNoticeRequest(StrictModel):
    raw_text: str = Field(..., min_length=10, max_length=8000)


class TeammatePostRequest(StrictModel):
    looking_for_skills: List[ShortText] = Field(default_factory=list)
    message: str = Field(..., min_length=5, max_length=500)

    check_lists = field_validator("looking_for_skills")(lambda cls, v: _clean_list(v))


class EventFeedbackRequest(StrictModel):
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(..., min_length=3, max_length=1000)


class EventDiscussionRequest(StrictModel):
    message: str = Field(..., min_length=2, max_length=1000)
    parent_id: Optional[BodyId] = None


class GeminiKeyTestRequest(StrictModel):
    api_key: Optional[str] = Field(default=None, max_length=200)


def serialize_user(user: Any) -> dict:
    """The user's own profile (and the admin view). Never includes the password hash."""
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


# --------------------------------------------------------------------------- imported listings

SourceKind = Literal["codeforces", "clist", "kaggle", "ical", "rss", "webpage", "mailbox"]


class SourceCreate(StrictModel):
    name: str = Field(min_length=2, max_length=120)
    kind: SourceKind
    url: str = Field(default="", max_length=500)
    category: Literal["", "Hackathon", "Workshop", "Bootcamp", "Competition", "Internship", "Research", "Volunteering", "Seminar"] = ""
    auto_publish: bool = False
    interval_hours: int = Field(default=6, ge=1, le=168)


class SourcePatch(StrictModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    url: Optional[str] = Field(default=None, max_length=500)
    enabled: Optional[bool] = None
    auto_publish: Optional[bool] = None
    interval_hours: Optional[int] = Field(default=None, ge=1, le=168)


class LinkSubmission(StrictModel):
    url: str = Field(min_length=8, max_length=500)
