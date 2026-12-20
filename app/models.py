"""SQLAlchemy ORM models for Open Doors."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(180), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(32), default="student", nullable=False)  # student | organiser | admin

    # Student profile fields
    usn = Column(String(32), nullable=True)
    department = Column(String(64), default="CSE")
    year_of_study = Column(Integer, default=1)
    experience_level = Column(String(32), default="Beginner")  # Beginner | Intermediate | Advanced
    interests = Column(JSON, default=list)
    skills = Column(JSON, default=list)
    preferred_categories = Column(JSON, default=list)
    ai_profile_consent = Column(Boolean, default=True, nullable=False)
    ai_conversation_consent = Column(Boolean, default=True, nullable=False)
    conversational_signals = Column(JSON, default=dict)
    bio = Column(Text, default="")

    # Organiser fields
    club_name = Column(String(120), nullable=True)
    club_description = Column(Text, nullable=True)
    is_approved = Column(Boolean, default=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    # Tokens issued before this moment are rejected (password change / admin reset).
    password_changed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    opportunities = relationship(
        "Opportunity", back_populates="organiser", cascade="all, delete-orphan", foreign_keys="Opportunity.organiser_id"
    )
    registrations = relationship("Registration", back_populates="student", cascade="all, delete-orphan")
    saved_opportunities = relationship("SavedOpportunity", back_populates="student", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")


class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (UniqueConstraint("source_id", "external_id", name="uq_opp_source_external_c"),)

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, index=True)
    category = Column(String(64), nullable=False, index=True)
    organiser_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    club_name = Column(String(120), nullable=False)
    description = Column(Text, nullable=False)
    eligibility = Column(Text, nullable=False)
    eligible_years = Column(JSON, default=lambda: [1, 2, 3, 4])
    eligible_departments = Column(JSON, default=lambda: ["ALL"])
    beginner_friendly = Column(Boolean, default=True, nullable=False)
    difficulty = Column(String(32), default="Beginner", nullable=False)
    required_skills = Column(JSON, default=list)
    tags = Column(JSON, default=list)
    venue = Column(String(180), nullable=False)
    mode = Column(String(32), default="Offline", nullable=False)  # Offline | Online | Hybrid
    deadline = Column(DateTime(timezone=True), nullable=False, index=True)
    event_date = Column(DateTime(timezone=True), nullable=False)
    registration_link = Column(String(400), default="")
    fee = Column(String(64), default="Free")
    activity_points = Column(Integer, default=10)
    max_participants = Column(Integer, default=150)
    # published | pending | archived (closed by its club) | removed (taken down by an admin)
    status = Column(String(32), default="published", nullable=False)
    featured = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    # Imported listings: where the item came from. RVCE club listings leave these empty.
    source_id = Column(Integer, ForeignKey("sources.id", ondelete="SET NULL"), nullable=True, index=True)
    external_id = Column(String(255), nullable=True)  # the source's own id, unique per source
    external_url = Column(String(500), nullable=True)  # where students register (the organiser's page)
    is_external = Column(Boolean, default=False, nullable=False)
    # Who shared a link (student submissions). Private: shown to admins only, never in public responses.
    submitted_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=True)

    organiser = relationship("User", back_populates="opportunities", foreign_keys=[organiser_id])
    submitted_by = relationship("User", foreign_keys=[submitted_by_id])
    source = relationship("Source", back_populates="opportunities")
    registrations = relationship("Registration", back_populates="opportunity", cascade="all, delete-orphan")
    saved_by = relationship("SavedOpportunity", back_populates="opportunity", cascade="all, delete-orphan")
    teammate_posts = relationship("TeammatePost", back_populates="opportunity", cascade="all, delete-orphan")
    feedbacks = relationship("EventFeedback", back_populates="opportunity", cascade="all, delete-orphan")
    discussions = relationship("EventDiscussion", back_populates="opportunity", cascade="all, delete-orphan")


class Registration(Base):
    __tablename__ = "registrations"
    __table_args__ = (UniqueConstraint("student_id", "opportunity_id", name="uq_student_opportunity_reg"),)

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False)
    team_name = Column(String(120), default="")
    notes = Column(Text, default="")
    status = Column(String(32), default="registered", nullable=False)  # registered | attended | cancelled
    created_at = Column(DateTime(timezone=True), default=utc_now)

    student = relationship("User", back_populates="registrations")
    opportunity = relationship("Opportunity", back_populates="registrations")


class SavedOpportunity(Base):
    __tablename__ = "saved_opportunities"
    __table_args__ = (UniqueConstraint("student_id", "opportunity_id", name="uq_student_opportunity_save"),)

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    student = relationship("User", back_populates="saved_opportunities")
    opportunity = relationship("Opportunity", back_populates="saved_by")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    message = Column(Text, nullable=False)
    type = Column(String(32), default="system", nullable=False)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id", ondelete="SET NULL"), nullable=True)
    is_read = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    user = relationship("User", back_populates="notifications")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(120), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    role = Column(String(32), nullable=False)  # user | assistant
    content = Column(Text, nullable=False)
    referenced_opportunity_ids = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), default=utc_now)


class TeammatePost(Base):
    __tablename__ = "teammate_posts"

    id = Column(Integer, primary_key=True, index=True)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    looking_for_skills = Column(JSON, default=list)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    opportunity = relationship("Opportunity", back_populates="teammate_posts")
    user = relationship("User")


class EventFeedback(Base):
    __tablename__ = "event_feedbacks"
    __table_args__ = (UniqueConstraint("opportunity_id", "user_id", name="uq_opp_user_feedback"),)

    id = Column(Integer, primary_key=True, index=True)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    rating = Column(Integer, nullable=False)  # 1 to 5
    comment = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    opportunity = relationship("Opportunity", back_populates="feedbacks")
    user = relationship("User")


class EventDiscussion(Base):
    __tablename__ = "event_discussions"

    id = Column(Integer, primary_key=True, index=True)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    parent_id = Column(Integer, ForeignKey("event_discussions.id"), nullable=True)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    opportunity = relationship("Opportunity", back_populates="discussions")
    user = relationship("User")



class Source(Base):
    """A place listings are imported from: an API, a calendar or news feed, a web page, a
    mailbox, or student link submissions. Credentials live in environment variables, never here."""

    __tablename__ = "sources"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    # codeforces | clist | kaggle | ical | rss | webpage | mailbox | submissions
    kind = Column(String(32), nullable=False)
    url = Column(String(500), default="", nullable=False)
    category = Column(String(64), default="", nullable=False)  # default category for items without one
    enabled = Column(Boolean, default=True, nullable=False)
    # Trusted sources publish straight away; everything else waits in the admin review queue.
    auto_publish = Column(Boolean, default=False, nullable=False)
    interval_hours = Column(Integer, default=6, nullable=False)
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    last_status = Column(String(32), default="never", nullable=False)  # never | ok | error | running
    last_message = Column(Text, default="", nullable=False)
    lease_until = Column(DateTime(timezone=True), nullable=True)  # prevents two workers running it at once
    created_at = Column(DateTime(timezone=True), default=utc_now)

    opportunities = relationship("Opportunity", back_populates="source")
