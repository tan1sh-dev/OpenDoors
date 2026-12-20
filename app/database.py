"""SQLAlchemy database engine and session management."""

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

settings = get_settings()

IS_SQLITE = settings.DATABASE_URL.startswith("sqlite")

connect_args = {"check_same_thread": False, "timeout": 15} if IS_SQLITE else {}
engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=not IS_SQLITE,
    future=True,
)

if IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - exercised implicitly
        cur = dbapi_conn.cursor()
        # WAL lets readers proceed while a write is in progress; busy_timeout waits for locks
        # instead of failing immediately under concurrent requests.
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=15000")
        cur.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


class Base(DeclarativeBase):
    pass


# (table, column, DDL) for columns added after the first release. create_all() never alters
# existing tables, so older SQLite databases are upgraded in place here.
_SQLITE_ADDED_COLUMNS = [
    ("users", "ai_conversation_consent", "BOOLEAN NOT NULL DEFAULT 1"),
    ("users", "conversational_signals", "JSON DEFAULT '{}'"),
    ("users", "password_changed_at", "DATETIME"),
    ("opportunities", "source_id", "INTEGER REFERENCES sources(id)"),
    ("opportunities", "external_id", "VARCHAR(255)"),
    ("opportunities", "external_url", "VARCHAR(500)"),
    ("opportunities", "is_external", "BOOLEAN NOT NULL DEFAULT 0"),
    ("opportunities", "submitted_by_id", "INTEGER REFERENCES users(id)"),
    ("opportunities", "updated_at", "DATETIME"),
]

# One imported item per source id; also created on fresh databases.
_SQLITE_INDEXES = [
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_opp_source_external ON opportunities (source_id, external_id)",
]


def ensure_sqlite_migrations() -> None:
    """Safely add newly introduced columns on existing SQLite databases."""
    if not IS_SQLITE:
        return
    with engine.begin() as conn:
        for table, column, ddl in _SQLITE_ADDED_COLUMNS:
            cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
            if cols and column not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        for ddl in _SQLITE_INDEXES:
            conn.execute(text(ddl))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
