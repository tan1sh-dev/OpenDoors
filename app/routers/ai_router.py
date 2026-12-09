"""AI Assistant, Recommendations, Notice/PDF Parser, and Gemini API status routes."""

from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.ai_engine import (
    answer_assistant_query,
    extract_conversation_signals,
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


@router.get("/status")
def get_ai_status():
    settings = get_settings()
    has_key = bool(settings.GEMINI_API_KEY)
    return {
        "gemini_configured": has_key,
        "model": settings.GEMINI_MODEL if has_key else "grounded-local-rag",
        "mode": "gemini + grounded-rag" if has_key else "grounded-local-rag (add GEMINI_API_KEY in .env for Gemini)",
    }


@router.post("/test-key")
def verify_gemini_key(payload: GeminiKeyTestRequest):
    return test_gemini_connection(payload.api_key)


@router.post("/chat")
def chat_with_assistant(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opportunities = db.query(Opportunity).filter(Opportunity.status == "published").all()

    # Determine explicit consent for using student profile
    if user and user.role == "student":
        use_profile = (
            payload.use_profile if payload.use_profile is not None else bool(user.ai_profile_consent)
        )
    else:
        use_profile = False

    session_key = f"user-{user.id}-{payload.session_id}" if user else f"guest-{payload.session_id}"

    # Load recent conversation history for context
    history_rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_key)
        .order_by(ChatMessage.created_at.asc())
        .limit(20)
        .all()
    )
    history = [{"role": m.role, "content": m.content} for m in history_rows]

    # Store user message
    user_msg = ChatMessage(
        session_id=session_key,
        user_id=user.id if user else None,
        role="user",
        content=payload.message.strip(),
    )
    db.add(user_msg)

    result = answer_assistant_query(
        query=payload.message.strip(),
        opportunities=opportunities,
        user=user,
        use_profile=use_profile,
        focused_opp_id=payload.opportunity_id,
        chat_history=history,
    )

    ref_ids = [o["id"] for o in result.get("opportunities", [])]
    bot_msg = ChatMessage(
        session_id=session_key,
        user_id=user.id if user else None,
        role="assistant",
        content=result["reply"],
        referenced_opportunity_ids=ref_ids,
    )
    db.add(bot_msg)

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
    session_id: str = Query(default="default"),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    session_key = f"user-{user.id}-{session_id}" if user else f"guest-{session_id}"
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_key)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    opp_map = {
        o.id: serialize_opportunity_brief(o)
        for o in db.query(Opportunity).filter(Opportunity.status == "published").all()
    }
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
    session_id: str = Query(default="default"),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    session_key = f"user-{user.id}-{session_id}" if user else f"guest-{session_id}"
    db.query(ChatMessage).filter(ChatMessage.session_id == session_key).delete()
    db.commit()
    return {"cleared": True}


@router.get("/recommendations")
def get_ai_recommendations(
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    opps = db.query(Opportunity).filter(Opportunity.status == "published").all()
    recs = []
    for o in opps:
        item = serialize_opportunity_brief(o)
        item.update(score_opportunity_for_user(o, user))
        recs.append(item)
    recs.sort(key=lambda x: (x["match_percent"], -x["days_left"]), reverse=True)
    return {"items": recs}


@router.post("/parse-notice")
def parse_raw_notice(
    payload: ParseNoticeRequest,
    user: User = Depends(require_role("organiser", "admin")),
):
    return parse_notice_text(payload.raw_text)


@router.post("/parse-pdf")
async def parse_pdf_notice(
    file: UploadFile = File(...),
    user: User = Depends(require_role("organiser", "admin")),
):
    raw_bytes = await file.read()
    text = ""
    if file.filename and file.filename.lower().endswith(".pdf"):
        if fitz is None:
            raise HTTPException(status_code=501, detail="PyMuPDF is not available in this environment.")
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        text = "\n".join(page.get_text() for page in doc)
    else:
        text = raw_bytes.decode("utf-8", errors="ignore")

    if len(text.strip()) < 10:
        raise HTTPException(status_code=400, detail="Could not extract readable text from uploaded file.")
    return parse_notice_text(text)
