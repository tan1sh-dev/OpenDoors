"""Running sources and storing what they return.

Every imported listing is owned by one internal "system" account (it cannot sign in and is
hidden from the admin user list), so all existing visibility, search and moderation rules apply
to imported items unchanged. Items from trusted sources publish straight away; the rest wait
in the admin review queue with status "pending".
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.config import get_settings
from app.database import SessionLocal
from app.ingest.adapters import ADAPTERS, SourceError, items_from_page
from app.ingest.fetch import FetchError, check_public_url
from app.ingest.parsing import CATEGORIES, Item, guess_category
from app.models import Notification, Opportunity, SavedOpportunity, Source, User

log = logging.getLogger("open_doors.ingest")

SYSTEM_EMAIL = "importer@open-doors.invalid"
SUBMISSIONS_KIND = "submissions"
LEASE = timedelta(minutes=10)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- setup

def system_account(db: Session) -> User:
    user = db.query(User).filter(User.email == SYSTEM_EMAIL).first()
    if user:
        return user
    user = User(
        name="Open Doors importer",
        email=SYSTEM_EMAIL,
        # Nobody knows this password, and sign-in refuses the "system" role regardless.
        password_hash=hash_password(secrets.token_urlsafe(32)),
        role="system",
        club_name="Imported listings",
        is_approved=True,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


DEFAULT_SOURCES = [
    dict(name="Links shared by students", kind=SUBMISSIONS_KIND, enabled=True, auto_publish=False, interval_hours=24),
    dict(name="Codeforces contests", kind="codeforces", enabled=True, auto_publish=True, interval_hours=6),
    dict(name="Coding contests from CLIST", kind="clist", enabled=False, auto_publish=True, interval_hours=6),
    dict(name="Kaggle competitions", kind="kaggle", enabled=False, auto_publish=True, interval_hours=12),
    dict(name="Newsletter inbox", kind="mailbox", enabled=False, auto_publish=False, interval_hours=2),
]


def ensure_defaults(db: Session) -> None:
    system_account(db)
    if db.query(Source).count() == 0:
        for spec in DEFAULT_SOURCES:
            db.add(Source(**spec))
        db.commit()


def submissions_source(db: Session) -> Source:
    src = db.query(Source).filter(Source.kind == SUBMISSIONS_KIND).first()
    if not src:
        src = Source(**DEFAULT_SOURCES[0])
        db.add(src)
        db.commit()
        db.refresh(src)
    return src


# --------------------------------------------------------------------------- matching

def normalise_url(url: str) -> str:
    try:
        p = urlsplit((url or "").strip())
    except ValueError:
        return ""
    if not p.netloc:
        return ""
    host = p.netloc.lower().removeprefix("www.")
    return f"{host}{p.path.rstrip('/')}".lower()


def _title_key(title: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (title or "").lower()))


def find_duplicate(db: Session, item: Item, exclude_source: Optional[int] = None) -> Optional[Opportunity]:
    """The same opportunity already listed (from another source, or by a club): same link, or
    the same title on the same day."""
    now = _now()
    candidates = db.query(Opportunity).filter(
        Opportunity.deadline >= now - timedelta(days=1),
        Opportunity.status != "removed",
    )
    if exclude_source is not None:
        candidates = candidates.filter(or_(Opportunity.source_id.is_(None), Opportunity.source_id != exclude_source))
    url_key = normalise_url(item.url)
    title_key = _title_key(item.title)
    when = _utc(item.event_date or item.deadline)
    for opp in candidates:
        if url_key and url_key in (normalise_url(opp.external_url or ""), normalise_url(opp.registration_link or "")):
            return opp
        if title_key and _title_key(opp.title) == title_key and when and abs((_utc(opp.event_date) - when).total_seconds()) < 86400:
            return opp
    return None


# --------------------------------------------------------------------------- storing

def _fields(item: Item, source: Source) -> dict:
    category = item.category if item.category in CATEGORIES else guess_category(
        f"{item.title} {item.description}", source.category if source.category in CATEGORIES else "Seminar"
    )
    online = item.mode == "Online"
    organiser = (item.organiser or source.name or "Outside source")[:120]
    return dict(
        title=item.title[:200],
        category=category,
        club_name=organiser,
        description=(item.description or item.title)[:5000],
        eligibility=item.eligibility or "Check the organiser's page for who can take part.",
        beginner_friendly=bool(item.beginner_friendly) if item.beginner_friendly is not None else False,
        difficulty=item.difficulty if item.difficulty in ("Beginner", "Intermediate", "Advanced") else "Intermediate",
        required_skills=item.skills[:10],
        tags=list(dict.fromkeys([category, *item.tags]))[:10],
        venue=(item.venue or ("Online" if online else "See the organiser's page"))[:180],
        mode=item.mode if item.mode in ("Online", "Offline", "Hybrid") else "Online",
        deadline=item.deadline,
        event_date=item.event_date or item.deadline,
        registration_link=item.url[:400],
        external_url=item.url[:500],
        fee=(item.fee or "See the organiser's page")[:64],
        activity_points=0,
        max_participants=None,
        is_external=True,
        eligible_years=[1, 2, 3, 4],
        eligible_departments=["ALL"],
    )


def _notify_savers(db: Session, opp: Opportunity, what: str) -> None:
    for (sid,) in db.query(SavedOpportunity.student_id).filter(SavedOpportunity.opportunity_id == opp.id):
        db.add(Notification(
            user_id=sid, title=f"Updated: {opp.title}",
            message=f"The organiser changed the {what}. Please check the event details.",
            type="update", opportunity_id=opp.id,
        ))


def store_items(db: Session, source: Source, items: list[Item], *, submitted_by: Optional[User] = None) -> dict:
    """Insert new items, update changed ones, skip duplicates. Returns counts."""
    owner = system_account(db)
    stats = {"new": 0, "updated": 0, "duplicates": 0, "pending": 0, "created_ids": []}
    seen: set[str] = set()
    for item in items:
        if not item.title or not item.deadline or not item.external_id:
            continue
        ext_id = item.external_id[:255]
        if ext_id in seen:
            continue
        seen.add(ext_id)
        fields = _fields(item, source)
        existing = db.query(Opportunity).filter(Opportunity.source_id == source.id, Opportunity.external_id == ext_id).first()
        if existing:
            changed = []
            if abs((_utc(existing.deadline) - fields["deadline"]).total_seconds()) >= 3600:
                changed.append("deadline")
            if abs((_utc(existing.event_date) - fields["event_date"]).total_seconds()) >= 3600:
                changed.append("event date")
            if existing.venue != fields["venue"]:
                changed.append("venue")
            if changed or existing.title != fields["title"] or existing.external_url != fields["external_url"] or existing.club_name != fields["club_name"]:
                for key in ("title", "club_name", "description", "deadline", "event_date", "venue", "mode", "external_url", "registration_link"):
                    setattr(existing, key, fields[key])
                existing.updated_at = _now()
                if changed and existing.status == "published":
                    _notify_savers(db, existing, ", ".join(changed))
                stats["updated"] += 1
            continue
        if find_duplicate(db, item, exclude_source=source.id):
            stats["duplicates"] += 1
            continue
        publish = source.auto_publish and not item.dates_guessed and submitted_by is None
        opp = Opportunity(
            **fields,
            organiser_id=owner.id,
            source_id=source.id,
            external_id=ext_id,
            submitted_by_id=submitted_by.id if submitted_by else None,
            status="published" if publish else "pending",
        )
        db.add(opp)
        try:
            db.commit()  # one item at a time, so a clash rolls back only that item
        except IntegrityError:  # another worker stored the same item first
            db.rollback()
            continue
        stats["new"] += 1
        stats["created_ids"].append(opp.id)
        if not publish:
            stats["pending"] += 1
    db.commit()
    return stats


def close_stale_pending(db: Session) -> int:
    """Imported items nobody reviewed before their deadline leave the review queue."""
    n = (
        db.query(Opportunity)
        .filter(Opportunity.is_external == True, Opportunity.status == "pending", Opportunity.deadline < _now())  # noqa: E712
        .update({"status": "archived"}, synchronize_session=False)
    )
    db.commit()
    return n


# --------------------------------------------------------------------------- running

def _acquire(db: Session, source_id: int) -> bool:
    """Take a short lease so two server processes never run the same source at once."""
    now = _now()
    res = db.execute(
        update(Source)
        .where(Source.id == source_id, or_(Source.lease_until.is_(None), Source.lease_until < now))
        .values(lease_until=now + LEASE, last_status="running")
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return res.rowcount == 1


def run_source(source_id: int) -> dict:
    """Fetch one source and store its items. Never raises; the outcome is saved on the source."""
    db = SessionLocal()
    try:
        source = db.get(Source, source_id)
        if not source or source.kind not in ADAPTERS:
            return {"ok": False, "message": "This source cannot be run."}
        if not _acquire(db, source_id):
            return {"ok": False, "message": "This source is already running."}
        adapter = ADAPTERS[source.kind]
        db.refresh(source)
        try:
            items = adapter(source)  # network I/O happens here, before any rows are read for writing
            stats = store_items(db, source, items)
            parts = [f"{len(items)} found", f"{stats['new']} new"]
            if stats["pending"]:
                parts.append(f"{stats['pending']} waiting for review")
            if stats["updated"]:
                parts.append(f"{stats['updated']} updated")
            if stats["duplicates"]:
                parts.append(f"{stats['duplicates']} already listed")
            status, message, ok = "ok", ", ".join(parts) + ".", True
        except (FetchError, SourceError) as exc:
            db.rollback()
            status, message, ok, stats = "error", str(exc), False, {}
        except Exception:
            db.rollback()
            log.exception("Source %s failed", source_id)
            status, message, ok, stats = "error", "Something went wrong reading this source. Check the server log.", False, {}
        source = db.get(Source, source_id)
        source.last_run_at = _now()
        source.last_status = status
        source.last_message = message[:1000]
        source.lease_until = None
        db.commit()
        return {"ok": ok, "message": message, **{k: v for k, v in stats.items() if k != "created_ids"}}
    finally:
        db.close()


def due_source_ids(db: Session) -> list[int]:
    now = _now()
    out = []
    for src in db.query(Source).filter(Source.enabled == True, Source.kind.in_(list(ADAPTERS))):  # noqa: E712
        last = _utc(src.last_run_at)
        if last is None or now - last >= timedelta(hours=max(1, src.interval_hours or 6)):
            out.append(src.id)
    return out


def run_due_sources() -> None:
    db = SessionLocal()
    try:
        ids = due_source_ids(db)
        close_stale_pending(db)
    finally:
        db.close()
    for sid in ids:
        result = run_source(sid)
        log.info("Source %s: %s", sid, result.get("message"))


class Scheduler:
    """A background thread that checks for due sources every INGEST_CHECK_MINUTES."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread or not get_settings().INGEST_ENABLED:
            return
        self._thread = threading.Thread(target=self._loop, name="open-doors-ingest", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        if self._stop.wait(20):  # let the server finish starting first
            return
        while not self._stop.is_set():
            try:
                run_due_sources()
            except Exception:
                log.exception("Import check failed")
            self._stop.wait(get_settings().INGEST_CHECK_MINUTES * 60)


scheduler = Scheduler()


# --------------------------------------------------------------------------- student submissions

class SubmissionError(Exception):
    pass


def submit_link(db: Session, user: User, url: str) -> dict:
    """A signed-in user shares a link. It is read now and queued for admin review."""
    try:
        url = check_public_url(url)
    except FetchError as exc:
        raise SubmissionError(str(exc))
    probe = Item(external_id=url, title="", url=url)
    existing = find_duplicate(db, probe)
    if existing and existing.status in ("published", "pending"):
        return {"status": "already_listed" if existing.status == "published" else "already_submitted",
                "id": existing.id if existing.status == "published" else None, "title": existing.title}
    try:
        items = items_from_page(url, allow_text_fallback=True)
    except FetchError as exc:
        raise SubmissionError(str(exc))
    items = [i for i in items if i.title][:5]
    if not items:
        raise SubmissionError("No opportunity could be read from that page. Try the event's own page.")
    for i in items:
        i.url = i.url or url
        i.external_id = f"{i.external_id}|by-{user.id}"
    source = submissions_source(db)
    stats = store_items(db, source, items, submitted_by=user)
    if not stats["new"]:
        return {"status": "already_listed", "id": None, "title": items[0].title}
    return {"status": "submitted", "count": stats["new"], "title": items[0].title}
