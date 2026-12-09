"""SQLAlchemy database engine and session management."""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

settings = get_settings()

connect_args = (
    {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
)
engine = create_engine(settings.DATABASE_URL, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


class Base(DeclarativeBase):
    pass


def ensure_sqlite_migrations() -> None:
    """Safely add newly introduced columns on existing SQLite databases."""
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
        if "ai_conversation_consent" not in cols:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN ai_conversation_consent BOOLEAN NOT NULL DEFAULT 1")
            )
        if "conversational_signals" not in cols:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN conversational_signals JSON DEFAULT '{}'")
            )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
