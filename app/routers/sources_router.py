"""Admin management of import sources, and links shared by signed-in users."""

from datetime import timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_role
from app.database import get_db
from app.ingest.adapters import KIND_LABELS, NEEDS_URL
from app.ingest.fetch import FetchError, check_public_url
from app.ingest.runner import SUBMISSIONS_KIND, SubmissionError, run_source, submit_link
from app.models import Opportunity, Source, User
from app.schemas import LinkSubmission, RowId, SourceCreate, SourcePatch
from app.security import limiter, rate_limit

router = APIRouter(prefix="/api", tags=["Imported listings"])


def _iso_utc(dt) -> Optional[str]:
    """SQLite hands datetimes back without a zone; they are stored in UTC."""
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def _serialize_source(src: Source, counts: dict) -> dict:
    return {
        "id": src.id,
        "name": src.name,
        "kind": src.kind,
        "kind_label": KIND_LABELS.get(src.kind, src.kind),
        "url": src.url,
        "category": src.category,
        "enabled": bool(src.enabled),
        "auto_publish": bool(src.auto_publish),
        "interval_hours": src.interval_hours,
        "needs_url": src.kind in NEEDS_URL,
        "can_run": src.kind != SUBMISSIONS_KIND,
        "last_run_at": _iso_utc(src.last_run_at),
        "last_status": src.last_status,
        "last_message": src.last_message,
        "published_count": counts.get((src.id, "published"), 0),
        "pending_count": counts.get((src.id, "pending"), 0),
    }


def _counts(db: Session) -> dict:
    rows = (
        db.query(Opportunity.source_id, Opportunity.status, func.count(Opportunity.id))
        .filter(Opportunity.source_id.isnot(None))
        .group_by(Opportunity.source_id, Opportunity.status)
        .all()
    )
    return {(sid, st): n for sid, st, n in rows}


def _get_source(db: Session, source_id: int) -> Source:
    src = db.get(Source, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    return src


def _check_url(kind: str, url: str) -> str:
    url = (url or "").strip()
    if kind == "clist":
        # For CLIST the field holds the contest sites to include, comma separated.
        return ",".join(h.strip().lower() for h in url.split(",") if h.strip())[:500]
    if kind not in NEEDS_URL:
        return ""
    if not url:
        raise HTTPException(status_code=400, detail="url: Add the feed or page link for this source.")
    try:
        return check_public_url(url)
    except FetchError as exc:
        raise HTTPException(status_code=400, detail=f"url: {exc}")


@router.get("/admin/sources")
def list_sources(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    counts = _counts(db)
    sources = db.query(Source).order_by(Source.created_at.asc(), Source.id.asc()).all()
    return {"items": [_serialize_source(s, counts) for s in sources], "kinds": KIND_LABELS}


@router.post("/admin/sources", status_code=201)
def create_source(payload: SourceCreate, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    src = Source(
        name=payload.name,
        kind=payload.kind,
        url=_check_url(payload.kind, payload.url),
        category=payload.category,
        auto_publish=payload.auto_publish,
        interval_hours=payload.interval_hours,
        enabled=True,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return _serialize_source(src, {})


@router.patch("/admin/sources/{source_id}")
def update_source(
    source_id: RowId, payload: SourcePatch, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)
):
    src = _get_source(db, source_id)
    if payload.name is not None:
        src.name = payload.name
    if payload.url is not None:
        src.url = _check_url(src.kind, payload.url)
    if payload.enabled is not None:
        src.enabled = payload.enabled
    if payload.auto_publish is not None and src.kind != SUBMISSIONS_KIND:
        src.auto_publish = payload.auto_publish
    if payload.interval_hours is not None:
        src.interval_hours = payload.interval_hours
    db.commit()
    db.refresh(src)
    return _serialize_source(src, _counts(db))


@router.delete("/admin/sources/{source_id}")
def delete_source(
    source_id: RowId,
    remove_listings: bool = Query(default=False),
    user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Delete a source. Items still waiting for review leave the queue. Live listings stay
    (detached from the source) unless remove_listings is set, which takes them down too."""
    src = _get_source(db, source_id)
    if src.kind == SUBMISSIONS_KIND:
        raise HTTPException(status_code=400, detail="Student submissions cannot be deleted; turn them off instead.")
    q = db.query(Opportunity).filter(Opportunity.source_id == src.id)
    statuses = ["pending", "published"] if remove_listings else ["pending"]
    removed = q.filter(Opportunity.status.in_(statuses)).update({"status": "removed"}, synchronize_session=False)
    q.update({"source_id": None}, synchronize_session=False)
    db.delete(src)
    db.commit()
    return {"deleted": True, "listings_removed": removed}


@router.post("/admin/sources/{source_id}/run")
def run_source_now(source_id: RowId, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    src = _get_source(db, source_id)
    if src.kind == SUBMISSIONS_KIND:
        raise HTTPException(status_code=400, detail="Student submissions arrive on their own; there is nothing to run.")
    limiter.check(f"source-run:{source_id}", 6, 600)
    db.close()  # the run opens its own session; don't hold this one across network I/O
    result = run_source(source_id)
    return result


@router.post(
    "/opportunities/submit-link",
    status_code=201,
    dependencies=[Depends(rate_limit("submit-link", 10, 3600))],
)
def share_link(payload: LinkSubmission, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Any signed-in user can share an outside opportunity. An admin reviews it before it shows."""
    limiter.check(f"submit-link-user:{user.id}", 10, 3600)
    src = db.query(Source).filter(Source.kind == SUBMISSIONS_KIND).first()
    if src is not None and not src.enabled:
        raise HTTPException(status_code=403, detail="Sharing links is turned off right now.")
    try:
        return submit_link(db, user, payload.url)
    except SubmissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
