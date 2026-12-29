"""FastAPI entry point for Open Doors (RVCE SDG 4 Opportunity Platform)."""

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import get_settings
from app.database import Base, SessionLocal, engine, ensure_sqlite_migrations
from app.models import ChatMessage
from app.ingest.runner import ensure_defaults, scheduler
from app.routers import admin_router, ai_router, auth_router, opportunities_router, sources_router, student_router
from app.security import apply_security_headers
from app.seed import bootstrap_admin, disable_demo_accounts, seed_database

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("open_doors")
settings = get_settings()


def _startup_tasks() -> None:
    Base.metadata.create_all(bind=engine)
    ensure_sqlite_migrations()
    db = SessionLocal()
    try:
        if settings.DEMO_MODE:
            seed_database(db)
            log.warning("DEMO_MODE is on: demo accounts with public passwords are active. Never use this in production.")
        else:
            disabled = disable_demo_accounts(db)
            if disabled:
                log.warning("Disabled %d seeded demo accounts because DEMO_MODE is off.", disabled)
        if bootstrap_admin(db, settings.ADMIN_EMAIL, settings.ADMIN_PASSWORD, settings.ADMIN_NAME):
            log.info("Created admin account %s from ADMIN_EMAIL.", settings.ADMIN_EMAIL)
        ensure_defaults(db)  # the importer account and the built-in sources

        # Guest chat transcripts are not tied to an account; keep them only for a short time.
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.GUEST_CHAT_RETENTION_DAYS)
        purged = (
            db.query(ChatMessage)
            .filter(ChatMessage.user_id.is_(None), ChatMessage.created_at < cutoff)
            .delete(synchronize_session=False)
        )
        db.commit()
        if purged:
            log.info("Purged %d expired guest chat messages.", purged)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _startup_tasks()
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(
    title="Open Doors – RVCE Student Opportunity Discovery & AI Platform",
    description="UN SDG 4 Quality Education platform with grounded Gemini AI Assistant & Recommendation Engine.",
    version="1.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.ENABLE_API_DOCS else None,
    redoc_url="/redoc" if settings.ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if settings.ENABLE_API_DOCS else None,
)

# The frontend is served from the same origin, so cross-origin access is off unless
# CORS_ORIGINS lists trusted origins. Auth uses bearer tokens, never cookies.
if settings.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    apply_security_headers(request, response)
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """Return one readable message (plus the raw errors) for malformed input."""
    errors = exc.errors()
    if any((e.get("loc") or ("",))[0] == "path" for e in errors):
        # An id that is not a possible id is an address that does not exist.
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    messages = []
    for err in errors[:5]:
        loc = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
        msg = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        messages.append(f"{loc}: {msg}" if loc else msg)
    safe_errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in errors]
    return JSONResponse(status_code=422, content={"detail": "; ".join(messages) or "Invalid request.", "errors": safe_errors})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on our side. Please try again."})


app.include_router(auth_router.router)
app.include_router(sources_router.router)  # before /api/opportunities/{id}
app.include_router(opportunities_router.router)
app.include_router(student_router.router)
app.include_router(student_router.notifications_router)
app.include_router(ai_router.router)
app.include_router(admin_router.router)

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health")
def health_check():
    """Liveness + database check for load balancers and Docker HEALTHCHECK."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    body = {"status": "ok" if db_ok else "degraded", "app": settings.APP_NAME, "database": db_ok}
    return JSONResponse(status_code=200 if db_ok else 503, content=body)


@app.get("/")
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file), headers={"Cache-Control": "no-cache"})
    return {"message": "Open Doors API is running. Frontend index.html not found yet."}
