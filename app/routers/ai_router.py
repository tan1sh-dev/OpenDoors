"""AI Assistant, Recommendations, Notice/PDF Parser, and Gemini API status routes."""

import re
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.access import public_opportunities
from app.security import client_ip, limiter, rate_limit

from app.ai_engine import (
    answer_assistant_query,
    extract_conversation_signals,
    is_open,
    merge_conversational_signals,
    parse_notice_text,
    score_opportunity_for_user,
    serialize_opportunity_brief,
    test_gemini_connection,
)
from app.auth import get_current_user, get_current_user_optional, require_role
from app.config import get_settings
from app.database import get_db
from app.models import ChatMessage, Opportunity, User
from app.schemas import ChatRequest, GeminiKeyTestRequest, ParseNoticeRequest

try:
    import pymupdf as fitz
except Exception:
    fitz = None

router = APIRouter(prefix="/api/ai", tags=["AI Services"])

# A guest's chat history is keyed only by the session id the browser sends, so it must be an
# unguessable random value (the frontend uses crypto.randomUUID()). Short or predictable ids
# such as "default" get no stored history at all, so guests can never read each other's chats.
_GUEST_SESSION_RE = re.compile(r"^[A-Za-z0-9_\-]{24,80}$")
_HISTORY_LIMIT = 100


def _session_key(user: Optional[User], session_id: str) -> Optional[str]:
    if user:
        return f"user-{user.id}-{session_id}"
    if _GUEST_SESSION_RE.match(session_id or ""):
        return f"guest-{session_id}"
    return None


@router.get("/status")
def get_ai_status():
    settings = get_settings()
    has_key = bool(settings.GEMINI_API_KEY)
    return {
        "gemini_configured": has_key,
        "model": settings.GEMINI_MODEL if has_key else "grounded-local-rag",
        "mode": "gemini + grounded-rag" if has_key else "grounded-local-rag (add GEMINI_API_KEY in .env for Gemini)",
    }


@router.post("/test-key", dependencies=[Depends(rate_limit("test-key", 5, 300))])
def verify_gemini_key(
    payload: GeminiKeyTestRequest,
    admin: User = Depends(require_role("admin")),
):
    return test_gemini_connection(payload.api_key)


@router.post("/chat")
def chat_with_assistant(
    payload: ChatRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    # Each message may call Gemini, so limit per account and per IP.
    limiter.check(f"chat-ip:{client_ip(request)}", 30, 300)
    if user:
        limiter.check(f"chat-user:{user.id}", 40, 600)
    opportunities = public_opportunities(db).all()
    visible_ids = {o.id for o in opportunities}
    focused_id = payload.opportunity_id if payload.opportunity_id in visible_ids else None

    # Determine explicit consent for using student profile
    if user and user.role == "student":
        use_profile = (
            payload.use_profile if payload.use_profile is not None else bool(user.ai_profile_consent)
        )
    else:
        use_profile = False

    session_key = _session_key(user, payload.session_id)

    # Load the most recent turns (newest 20, back in chronological order) for context.
    history: list[dict] = []
    if session_key:
        history_rows = (
            db.query(ChatMessage)
            .filter(ChatMessage.session_id == session_key)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(20)
            .all()
        )
        history = [{"role": m.role, "content": m.content} for m in reversed(history_rows)]
        db.add(
            ChatMessage(
                session_id=session_key,
                user_id=user.id if user else None,
                role="user",
                content=payload.message.strip(),
            )
        )

    result = answer_assistant_query(
        query=payload.message.strip(),
        opportunities=opportunities,
        user=user,
        use_profile=use_profile,
        focused_opp_id=focused_id,
        chat_history=history,
    )

    ref_ids = [o["id"] for o in result.get("opportunities", [])]
    if session_key:
        db.add(
            ChatMessage(
                session_id=session_key,
                user_id=user.id if user else None,
                role="assistant",
                content=result["reply"],
                referenced_opportunity_ids=ref_ids,
            )
        )

    # Privacy-respecting conversational personalisation: learn only when consented
    can_learn = bool(
        user
        and user.role == "student"
        and use_profile
        and user.ai_profile_consent
        and getattr(user, "ai_conversation_consent", True)
        and result.get("engine") != "platform-knowledge-rag"
    )
    learned_updated = False
    if can_learn:
        new_signals = extract_conversation_signals(
            payload.message.strip(),
            model_topics=result.get("learned_topics"),
        )
        if new_signals["topics"] or new_signals["categories"]:
            user.conversational_signals = merge_conversational_signals(
                getattr(user, "conversational_signals", None),
                new_signals,
            )
            learned_updated = True

    db.commit()

    result["recommendations_updated"] = learned_updated
    result["conversational_signals"] = (
        user.conversational_signals
        if can_learn
        else {"topics": [], "categories": []}
    )
    return result


@router.delete("/signals")
def clear_learned_signals(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Privacy control: wipe all AI-learned conversational topics for the current user."""
    user.conversational_signals = {"topics": [], "categories": []}
    db.commit()
    return {"cleared": True, "conversational_signals": user.conversational_signals}


@router.get("/history")
def get_chat_history(
    session_id: str = Query(default="default", max_length=80),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    session_key = _session_key(user, session_id)
    if not session_key:
        return {"messages": []}
    rows = list(
        reversed(
            db.query(ChatMessage)
            .filter(ChatMessage.session_id == session_key)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(_HISTORY_LIMIT)
            .all()
        )
    )
    opp_map = {o.id: serialize_opportunity_brief(o) for o in public_opportunities(db).all()}
    return {
        "messages": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "opportunities": [
                    opp_map[oid] for oid in (r.referenced_opportunity_ids or []) if oid in opp_map
                ],
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.delete("/history")
def clear_chat_history(
    session_id: str = Query(default="default", max_length=80),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    session_key = _session_key(user, session_id)
    if not session_key:
        return {"cleared": True}
    db.query(ChatMessage).filter(ChatMessage.session_id == session_key).delete()
    db.commit()
    return {"cleared": True}


@router.get("/recommendations")
def get_ai_recommendations(
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opps = [o for o in public_opportunities(db).all() if is_open(o)]
    recs = []
    for o in opps:
        item = serialize_opportunity_brief(o)
        item.update(score_opportunity_for_user(o, user))
        recs.append(item)
    recs.sort(key=lambda x: (x["match_percent"], -x["days_left"]), reverse=True)
    return {"items": recs[:50]}


_CATEGORIES = {"Hackathon", "Workshop", "Bootcamp", "Competition", "Internship", "Research", "Volunteering", "Seminar"}


def _clean_parsed_notice(data: dict) -> dict:
    """The parser (possibly an LLM) only pre-fills a form; keep its output in the shapes the
    form and the create endpoint accept, and never pass through a non-http(s) link."""
    out = dict(data or {})
    if out.get("category") not in _CATEGORIES:
        out["category"] = "Workshop"
    if out.get("mode") not in {"Offline", "Online", "Hybrid"}:
        out["mode"] = "Offline"
    if out.get("difficulty") not in {"Beginner", "Intermediate", "Advanced"}:
        out["difficulty"] = "Beginner"
    link = str(out.get("registration_link") or "").strip()
    out["registration_link"] = link if re.match(r"^https?://\S+$", link, re.I) else ""
    try:
        out["activity_points"] = max(0, min(100, int(out.get("activity_points") or 10)))
    except (TypeError, ValueError):
        out["activity_points"] = 10
    for key in ("required_skills", "tags"):
        vals = out.get(key) if isinstance(out.get(key), list) else []
        out[key] = [str(v).strip()[:60] for v in vals if str(v).strip()][:20]
    for key, n in (("title", 200), ("description", 5000), ("eligibility", 1000), ("venue", 180), ("fee", 64)):
        out[key] = str(out.get(key) or "").strip()[:n]
    out["beginner_friendly"] = bool(out.get("beginner_friendly"))
    return out


@router.post("/parse-notice", dependencies=[Depends(rate_limit("parse", 20, 600))])
def parse_raw_notice(
    payload: ParseNoticeRequest,
    user: User = Depends(require_role("organiser", "admin")),
):
    return _clean_parsed_notice(parse_notice_text(payload.raw_text))


_MAX_PDF_PAGES = 20


@router.post("/parse-pdf", dependencies=[Depends(rate_limit("parse", 20, 600))])
def parse_pdf_notice(
    file: UploadFile = File(...),
    user: User = Depends(require_role("organiser", "admin")),
):
    max_bytes = get_settings().MAX_UPLOAD_MB * 1024 * 1024
    raw_bytes = file.file.read(max_bytes + 1)
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File is too large (max {get_settings().MAX_UPLOAD_MB} MB).")

    is_pdf = raw_bytes[:5] == b"%PDF-"
    if is_pdf:
        if fitz is None:
            raise HTTPException(status_code=501, detail="PDF parsing is not available on this server.")
        try:
            with fitz.open(stream=raw_bytes, filetype="pdf") as doc:
                text = "\n".join(doc[i].get_text() for i in range(min(len(doc), _MAX_PDF_PAGES)))
        except Exception:
            raise HTTPException(status_code=400, detail="That PDF could not be read.")
    elif (file.filename or "").lower().endswith((".txt", ".md")) or (file.content_type or "").startswith("text/"):
        text = raw_bytes.decode("utf-8", errors="ignore")
    else:
        raise HTTPException(status_code=415, detail="Upload a PDF or a plain-text file.")

    text = text.strip()[:8000]
    if len(text) < 10:
        raise HTTPException(status_code=400, detail="Could not extract readable text from uploaded file.")
    return _clean_parsed_notice(parse_notice_text(text))
