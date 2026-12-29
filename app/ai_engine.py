"""AI Engine for Open Doors: Grounded RAG Assistant, Recommendation Engine, Notice Parser, and Prep Roadmap.

Uses Google Gemini (google-genai) when GEMINI_API_KEY is configured, with a zero-fail
deterministic hybrid NLP/scoring fallback grounded strictly in real database records.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.config import get_settings
from app.models import Opportunity, User

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None

log = logging.getLogger("open_doors.ai")

# Upper bound for one Gemini call, so a slow upstream cannot hold a request open.
GEMINI_TIMEOUT_MS = 15_000


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


_STOPWORDS = {
    "in", "on", "at", "to", "for", "of", "the", "and", "or", "is", "are", "am",
    "an", "as", "by", "be", "can", "what", "which", "this", "that", "some",
    "find", "with", "from", "have", "has", "my", "me", "you", "your", "who",
    "should", "explain", "suggest", "into", "about", "someone", "interested",
    "explore", "improve", "opportunities", "opportunity", "events", "event",
    "participate", "suitable", "there", "here", "open", "doors", "platform",
    "feature", "features", "saying", "tell", "does", "work", "how",
}


def _tokenize(text: str) -> set[str]:
    normalized = (text or "").lower().replace("open source", "opensource").replace("open-source", "opensource")
    cleaned = re.sub(r"[^a-z0-9+#.\s]", " ", normalized)
    tokens = {t for t in cleaned.split() if len(t) > 1 and t not in _STOPWORDS}
    # Normalize common aliases
    alias_map = {
        "ai": {"ai", "artificial", "intelligence", "ml", "genai", "llm", "rag"},
        "ml": {"ml", "machine", "learning", "ai", "pytorch"},
        "coding": {"coding", "programming", "dsa", "algorithms", "cp", "competitive"},
        "web": {"web", "html", "css", "javascript", "react", "frontend"},
        "first": {"first", "1st", "freshman", "fresher", "beginner"},
        "beginner": {"beginner", "beginners", "intro", "introductory", "launchpad", "newcomer"},
        "deadline": {"deadline", "deadlines", "urgent", "soon", "closing", "approaching"},
        "workshop": {"workshop", "workshops", "bootcamp", "hands-on", "session"},
        "hackathon": {"hackathon", "hackathons", "hackx", "buildathon"},
        "robotics": {"robotics", "rover", "ros2", "embedded", "arduino", "iot"},
    }
    expanded = set(tokens)
    for key, group in alias_map.items():
        if tokens & group:
            expanded |= group | {key}
    return expanded


# Students are at RVCE, so "today" and "tomorrow" follow India time (no daylight saving).
IST = timezone(timedelta(hours=5, minutes=30))


def days_until(dt: datetime) -> int:
    """Calendar days until a deadline in India time: 0 = closes today, 1 = tomorrow.
    Counting whole days of hours instead would call something closing tomorrow "2 days left"."""
    now = datetime.now(IST)
    days = (_ensure_utc(dt).astimezone(IST).date() - now.date()).days
    # A deadline that has passed is always negative, even when it passed earlier today.
    return max(0, days) if _ensure_utc(dt) > now else min(-1, days)


def is_open(opp: Opportunity) -> bool:
    """Registration is still possible: the deadline has not passed."""
    return _ensure_utc(opp.deadline) > datetime.now(timezone.utc)


# Sources that give a real start time. Other imports often carry only a date, stored with a
# placeholder time that must not be shown as if it were the start.
_TIMED_SOURCE_KINDS = {"codeforces", "clist"}


def time_known(opp: Opportunity) -> bool:
    if not opp.is_external:
        return True
    return bool(opp.source and opp.source.kind in _TIMED_SOURCE_KINDS)


def format_ist(dt: datetime, with_time: bool = False) -> str:
    local = _ensure_utc(dt).astimezone(IST)
    return local.strftime("%d %b %Y, %I:%M %p IST" if with_time else "%d %b %Y")


def urgency_badge(dt: datetime) -> str:
    d = days_until(dt)
    if d < 0:
        return "Registration closed"
    if d == 0:
        return "Closes today"
    if d == 1:
        return "Closes tomorrow"
    if d <= 5:
        return f"Closes in {d} days"
    if d <= 14:
        return f"{d} days left"
    return f"{d} days remaining"


def serialize_opportunity_brief(opp: Opportunity, reg_count: int = 0) -> dict:
    return {
        "id": opp.id,
        "title": opp.title,
        "category": opp.category,
        "club_name": opp.club_name,
        "description": opp.description,
        "eligibility": opp.eligibility,
        "eligible_years": opp.eligible_years or [1, 2, 3, 4],
        "eligible_departments": opp.eligible_departments or ["ALL"],
        "beginner_friendly": bool(opp.beginner_friendly),
        "difficulty": opp.difficulty,
        "required_skills": opp.required_skills or [],
        "tags": opp.tags or [],
        "venue": opp.venue,
        "mode": opp.mode,
        "deadline": _ensure_utc(opp.deadline).isoformat(),
        "event_date": _ensure_utc(opp.event_date).isoformat(),
        "days_left": days_until(opp.deadline),
        "urgency_label": urgency_badge(opp.deadline),
        "registration_open": is_open(opp),
        "time_known": time_known(opp),
        "registration_link": opp.registration_link,
        "fee": opp.fee,
        "activity_points": opp.activity_points,
        "max_participants": opp.max_participants,
        "registrations_count": reg_count,
        "status": opp.status,
        "featured": bool(opp.featured),
        # Imported listings: students register on the organiser's own site.
        "is_external": bool(opp.is_external),
        "external_url": opp.external_url if opp.is_external and _is_http(opp.external_url) else "",
    }


def _is_http(url: Optional[str]) -> bool:
    return bool(url) and bool(re.match(r"^https?://\S+$", url, re.I))


def score_opportunity_for_user(opp: Opportunity, user: Optional[User]) -> dict:
    """Compute a transparent multi-factor Match % and explanation for an opportunity."""
    if not user or user.role != "student":
        reasons = []
        if opp.featured:
            reasons.append("Featured by the Open Doors team")
        if opp.beginner_friendly:
            reasons.append("Beginner friendly")
        return {
            "match_percent": 82 if opp.featured else 74,
            "match_reasons": reasons + [urgency_badge(opp.deadline)],
            "skill_gaps": (opp.required_skills or [])[:2],
            "prep_tip": "Sign in as a student to unlock personalised skill-gap and match insights.",
            "urgency_label": urgency_badge(opp.deadline),
        }

    score = 0.0
    reasons: List[str] = []

    user_skills = {s.lower().strip() for s in (user.skills or [])}
    req_skills = [s for s in (opp.required_skills or [])]
    req_skills_lower = {s.lower().strip() for s in req_skills}

    # 1. Skill overlap (32 pts)
    matched_skills = [s for s in req_skills if s.lower().strip() in user_skills]
    missing_skills = [s for s in req_skills if s.lower().strip() not in user_skills]
    if req_skills_lower:
        skill_ratio = len(matched_skills) / len(req_skills_lower)
        score += 32.0 * skill_ratio
        if matched_skills:
            reasons.append(f"Matches your skills: {', '.join(matched_skills[:3])}")
    else:
        score += 20.0

    # 2. Interests & description/tags semantic overlap (26 pts)
    user_interests_text = " ".join((user.interests or []) + (user.skills or []))
    opp_text = " ".join([opp.title, opp.description, opp.category] + (opp.tags or []))
    u_tok = _tokenize(user_interests_text)
    o_tok = _tokenize(opp_text)
    overlap = u_tok & o_tok
    if overlap:
        interest_score = min(26.0, 9.0 + len(overlap) * 3.5)
        score += interest_score
        top_terms = [t.upper() if len(t) <= 3 else t.title() for t in sorted(overlap)[:3]]
        reasons.append(f"Aligns with your interests ({', '.join(top_terms)})")
    else:
        score += 6.0

    # 3. Year of study & department eligibility (20 pts)
    elig_years = opp.eligible_years or [1, 2, 3, 4]
    elig_depts = [d.upper() for d in (opp.eligible_departments or ["ALL"])]
    year_ok = user.year_of_study in elig_years
    dept_ok = "ALL" in elig_depts or (user.department or "").upper() in elig_depts

    if year_ok and dept_ok:
        score += 20.0
        reasons.append(f"Open to Year {user.year_of_study} {user.department} students")
    elif year_ok or dept_ok:
        score += 10.0
    else:
        score += 2.0
        reasons.append("Check branch/year eligibility before applying")

    # 4. Experience level & beginner friendliness (12 pts)
    exp = (user.experience_level or "Beginner").lower()
    diff = (opp.difficulty or "Beginner").lower()
    if exp == "beginner" and (opp.beginner_friendly or diff == "beginner"):
        score += 12.0
        reasons.append("Beginner-friendly onboarding")
    elif exp == diff:
        score += 12.0
    elif exp == "advanced" and diff in {"intermediate", "advanced"}:
        score += 10.0
    else:
        score += 5.0

    # 5. Preferred category + deadline urgency boost (10 pts)
    pref_cats = {c.lower() for c in (user.preferred_categories or [])}
    if opp.category.lower() in pref_cats:
        score += 7.0
        reasons.append(f"Matches preferred category: {opp.category}")
    else:
        score += 2.0

    d_left = days_until(opp.deadline)
    if 1 <= d_left <= 5:
        score += 3.0
        reasons.append(f"Deadline approaching ({d_left}d left)")

    # 6. Conversational Personalisation Boost (privacy-respecting: only when consented)
    conv_consent = bool(user.ai_profile_consent) and bool(getattr(user, "ai_conversation_consent", True))
    conv_signals = getattr(user, "conversational_signals", None) or {}
    if conv_consent and conv_signals:
        learned_topics = conv_signals.get("topics") or []
        learned_cats = {c.lower() for c in (conv_signals.get("categories") or [])}
        opp_tok = _tokenize(
            " ".join([opp.title, opp.description, opp.category] + (opp.required_skills or []) + (opp.tags or []))
        )
        matched_topics = [t for t in learned_topics if _tokenize(t) & opp_tok]
        cat_match = opp.category.lower() in learned_cats
        if matched_topics or cat_match:
            conv_boost = min(14.0, len(matched_topics) * 5.0 + (4.0 if cat_match else 0.0))
            score += conv_boost
            label_parts = matched_topics[:2] + ([opp.category] if cat_match and opp.category not in matched_topics else [])
            reasons.insert(0, f"Updated from your AI chats: {', '.join(label_parts)}")

    final_pct = int(max(35, min(99, round(score))))
    prep_tip = (
        f"Brush up on {', '.join(missing_skills[:2])} before the deadline."
        if missing_skills
        else "You already meet the listed skills — ready to register!"
    )

    return {
        "match_percent": final_pct,
        "match_reasons": reasons[:4],
        "skill_gaps": missing_skills,
        "prep_tip": prep_tip,
        "urgency_label": urgency_badge(opp.deadline),
    }


def _get_gemini_client(override_key: Optional[str] = None):
    settings = get_settings()
    api_key = (override_key or settings.GEMINI_API_KEY or "").strip()
    if not api_key or genai is None:
        return None, settings.GEMINI_MODEL
    try:
        http_options = None
        if genai_types is not None and hasattr(genai_types, "HttpOptions"):
            http_options = genai_types.HttpOptions(timeout=GEMINI_TIMEOUT_MS)
        return genai.Client(api_key=api_key, http_options=http_options), settings.GEMINI_MODEL
    except Exception:
        log.exception("Could not create Gemini client")
        return None, settings.GEMINI_MODEL


def _gemini_generate_json(
    client: Any,
    primary_model: str,
    contents: str,
    system_instruction: Optional[str] = None,
    temperature: float = 0.25,
) -> Tuple[Optional[dict], str]:
    """Call Google Gemini with automatic model fallback and robust JSON parsing."""
    candidates = []
    for m in [primary_model, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"]:
        if m and m not in candidates:
            candidates.append(m)

    last_err = None
    for model_name in candidates:
        try:
            cfg_kwargs: Dict[str, Any] = {
                "temperature": temperature,
                "response_mime_type": "application/json",
            }
            if system_instruction:
                cfg_kwargs["system_instruction"] = system_instruction
            resp = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=genai_types.GenerateContentConfig(**cfg_kwargs),
            )
            raw = (resp.text or "").strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
            return json.loads(raw), model_name
        except Exception as exc:
            last_err = exc
            continue
    if last_err:
        log.warning("Gemini call fell back to local RAG: %s", type(last_err).__name__)
    return None, primary_model


def test_gemini_connection(api_key: Optional[str] = None) -> dict:
    client, model = _get_gemini_client(api_key)
    if not client:
        return {
            "connected": False,
            "mode": "local_hybrid_rag",
            "message": "No GEMINI_API_KEY configured. Running grounded local RAG & recommendation fallback.",
        }
    parsed, used_model = _gemini_generate_json(
        client, model, 'Reply with exact JSON: {"status": "ok"}', temperature=0.0
    )
    if parsed:
        return {
            "connected": True,
            "mode": "gemini",
            "model": used_model,
            "sample": json.dumps(parsed),
        }
    return {
        "connected": False,
        "mode": "local_hybrid_rag",
        "message": "Gemini API check fell back to local RAG (see server logs).",
    }


def _is_platform_info_query(query: str) -> bool:
    q = (query or "").lower().strip()
    platform_triggers = [
        "features of this platform",
        "features of open doors",
        "features of opendoors",
        "what are the features",
        "what is open doors",
        "about open doors",
        "about this platform",
        "how does this platform",
        "how does open doors",
        "what can this platform",
        "what can you do",
        "who built open doors",
    ]
    if any(t in q for t in platform_triggers):
        return True
    if ("platform" in q or "open doors" in q) and any(w in q for w in ["feature", "capability", "capabilities", "overview", "help", "purpose", "sdg"]):
        return True
    return False


def _retrieve_relevant_opportunities(
    query: str,
    opportunities: List[Opportunity],
    user: Optional[User],
    use_profile: bool,
    focused_opp_id: Optional[int] = None,
) -> Tuple[List[Opportunity], str]:
    """Filter and rank active opportunities from DB for grounded RAG context."""
    q_lower = query.lower()
    q_tokens = _tokenize(query)

    wants_first_year = any(k in q_lower for k in ["first-year", "first year", "1st year", "fresher"])
    wants_beginner = any(k in q_lower for k in ["beginner", "starter", "newbie", "zero experience"])
    wants_deadlines = any(k in q_lower for k in ["deadline", "approaching", "closing", "urgent", "soon"])
    wants_workshop = any(k in q_lower for k in ["workshop", "bootcamp", "improve", "learn", "technical skills"])
    wants_comp = any(k in q_lower for k in ["competition", "contest", "coding competition", "cp"])
    wants_ai = any(k in q_lower for k in ["ai", "artificial intelligence", "ml", "machine learning", "genai", "rag"])
    wants_python = "python" in q_lower

    # Prioritize focused opportunity ONLY when the user explicitly asks about an event/hackathon
    event_ref_phrases = [
        "this hackathon", "this event", "this workshop", "this bootcamp",
        "this competition", "this opportunity", "this seminar", "this internship",
        "its eligibility", "eligibility requirement", "eligibility criteria",
        "when is it", "where is it",
    ]
    if focused_opp_id and not _is_platform_info_query(query) and any(p in q_lower for p in event_ref_phrases):
        focused = [o for o in opportunities if o.id == focused_opp_id]
        if focused:
            return focused, "focused"

    scored: List[Tuple[float, Opportunity]] = []
    for opp in opportunities:
        if opp.status != "published" or not is_open(opp):
            continue
        opp_text = " ".join(
            [opp.title, opp.category, opp.club_name, opp.description, opp.eligibility]
            + (opp.required_skills or [])
            + (opp.tags or [])
        )
        opp_tokens = _tokenize(opp_text)
        rel = float(len(q_tokens & opp_tokens) * 5)

        if wants_first_year:
            if 1 in (opp.eligible_years or []):
                rel += 18
            else:
                rel -= 20
        if wants_beginner:
            if opp.beginner_friendly or (opp.difficulty or "").lower() == "beginner":
                rel += 16
            else:
                rel -= 12
        if wants_deadlines:
            d_left = days_until(opp.deadline)
            if d_left <= 7:
                rel += (10 - d_left) * 3
        if wants_workshop and opp.category.lower() in {"workshop", "bootcamp", "seminar"}:
            rel += 15
        if wants_comp and opp.category.lower() in {"competition", "hackathon"}:
            rel += 14
        if wants_ai and ({"ai", "genai", "rag", "ml", "pytorch"} & opp_tokens):
            rel += 16
        if wants_python and "python" in opp_tokens:
            rel += 15

        if rel > 0 and use_profile and user and user.role == "student":
            profile_score = score_opportunity_for_user(opp, user)["match_percent"]
            rel += profile_score * 0.18

        scored.append((rel, opp))

    scored.sort(key=lambda item: (item[0], -days_until(item[1].deadline)), reverse=True)
    positive = [opp for s, opp in scored if s > 0]
    if wants_deadlines:
        urgent = sorted(
            [o for o in opportunities if o.status == "published" and is_open(o) and days_until(o.deadline) <= 7],
            key=lambda o: days_until(o.deadline),
        )
        if urgent:
            return urgent[:5], "deadlines"

    return (positive[:5] if positive else []), "search"


_PLATFORM_OVERVIEW = {
    "name": "OPEN DOORS",
    "institution": "R.V. College of Engineering (RVCE)",
    "sdg_alignment": "UN SDG 4 – Quality Education",
    "features": [
        "Centralised RVCE Opportunity Discovery (hackathons, workshops, bootcamps, competitions, internships, research, volunteering) with search & filters",
        "AI Recommendation Engine scoring opportunities with Match %, match reasons, skill gaps, and a 3-step SDG 4 prep plan",
        "Grounded Campus AI Assistant powered by Google Gemini with explicit student profile privacy consent",
        "Event Feedback & 1-5 Star Reviews for every campus event",
        "Event Discussions & Q&A with live AI-generated Discussion Summaries",
        "Teammate Finder board, Deadline Tracker, .ics Calendar export, and AICTE Activity Points tracking",
        "Organiser Studio with AI WhatsApp/PDF Notice Auto-Parser and participant management",
        "Admin Console with club verification, opportunity moderation, and SDG 4 participation analytics",
    ],
}


_TOPIC_LEXICON = {
    "ai": "AI",
    "artificial": "AI",
    "genai": "Generative AI",
    "rag": "RAG",
    "llm": "LLM",
    "ml": "Machine Learning",
    "pytorch": "PyTorch",
    "python": "Python",
    "robotics": "Robotics",
    "ros2": "ROS2",
    "arduino": "Arduino",
    "iot": "IoT",
    "embedded": "Embedded Systems",
    "web": "Web Development",
    "react": "React",
    "html": "HTML",
    "css": "CSS",
    "javascript": "JavaScript",
    "figma": "UI/UX",
    "git": "Git",
    "opensource": "Open Source",
    "dsa": "DSA",
    "cp": "Competitive Programming",
    "startup": "Entrepreneurship",
    "pitch": "Pitching",
    "sdg": "SDG 4",
    "vision": "Computer Vision",
    "beginner": "Beginner-Friendly",
}

_CATEGORY_KEYWORDS = {
    "hackathon": "Hackathon",
    "workshop": "Workshop",
    "bootcamp": "Bootcamp",
    "competition": "Competition",
    "contest": "Competition",
    "internship": "Internship",
    "research": "Research",
    "volunteering": "Volunteering",
    "seminar": "Seminar",
}


def extract_conversation_signals(query: str, model_topics: Optional[List[str]] = None) -> dict:
    """Extract sanitized short interest/category tags from a student's query (no PII or raw text)."""
    q_tokens = _tokenize(query)
    topics: List[str] = []
    categories: List[str] = []

    for tok in q_tokens:
        if tok in _TOPIC_LEXICON and _TOPIC_LEXICON[tok] not in topics:
            topics.append(_TOPIC_LEXICON[tok])
        if tok in _CATEGORY_KEYWORDS and _CATEGORY_KEYWORDS[tok] not in categories:
            categories.append(_CATEGORY_KEYWORDS[tok])

    for mt in (model_topics or []):
        clean = re.sub(r"[^a-zA-Z0-9+#/&.\-\s]", "", str(mt)).strip()
        if 2 <= len(clean) <= 28 and clean not in topics:
            topics.append(clean)

    return {"topics": topics[:6], "categories": categories[:3]}


def merge_conversational_signals(existing: Optional[dict], new_signals: dict) -> dict:
    """Merge newly learned topics/categories into user's bounded conversational profile."""
    curr_topics = list((existing or {}).get("topics") or [])
    curr_cats = list((existing or {}).get("categories") or [])

    for t in reversed(new_signals.get("topics") or []):
        curr_topics = [x for x in curr_topics if x.lower() != t.lower()]
        curr_topics.insert(0, t)

    for c in reversed(new_signals.get("categories") or []):
        curr_cats = [x for x in curr_cats if x.lower() != c.lower()]
        curr_cats.insert(0, c)

    return {
        "topics": curr_topics[:12],
        "categories": curr_cats[:5],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _assistant_record(opp: Opportunity) -> dict:
    """What the model sees: dates written out in India time, so it never quotes UTC."""
    record = serialize_opportunity_brief(opp)
    timed = record.pop("time_known")
    record["deadline"] = format_ist(opp.deadline, timed)
    record["event_date"] = format_ist(opp.event_date, timed)
    return record


def answer_assistant_query(
    query: str,
    opportunities: List[Opportunity],
    user: Optional[User],
    use_profile: bool,
    focused_opp_id: Optional[int] = None,
    chat_history: Optional[List[dict]] = None,
) -> dict:
    """Answer student questions using Google Gemini grounded in DB records, with local RAG fallback."""
    # Closed events are never suggested. The one the student is looking at stays, so questions
    # about it can still be answered.
    active_opps = [o for o in opportunities if o.status == "published" and (is_open(o) or o.id == focused_opp_id)]
    is_platform_q = _is_platform_info_query(query)

    matched_opps, intent_mode = (
        ([], "platform")
        if is_platform_q
        else _retrieve_relevant_opportunities(
            query=query,
            opportunities=active_opps,
            user=user,
            use_profile=use_profile,
            focused_opp_id=focused_opp_id,
        )
    )

    opp_lookup = {o.id: o for o in active_opps}
    # Give Gemini full visibility across active opportunities (prioritizing top retrieved matches)
    ordered_pool = matched_opps + [o for o in active_opps if o not in matched_opps]
    context_records = [_assistant_record(o) for o in ordered_pool[:15]]

    profile_summary = None
    if use_profile and user and user.role == "student":
        profile_summary = {
            "name": user.name,
            "department": user.department,
            "year_of_study": user.year_of_study,
            "experience_level": user.experience_level,
            "skills": user.skills or [],
            "interests": user.interests or [],
            "preferred_categories": user.preferred_categories or [],
        }

    client, model = _get_gemini_client()
    if client:
        system_instruction = (
            "You are the Open Doors AI Assistant for RVCE (R.V. College of Engineering), aligned with UN SDG 4.\n"
            "STRICT GROUNDING RULES:\n"
            "1. If the user asks about the OPEN DOORS platform itself (features, how it works, roles, AI capabilities), answer clearly using PLATFORM_INFO and set opportunity_ids to [].\n"
            "2. For opportunity questions, ONLY recommend or mention opportunities present in DATABASE_OPPORTUNITIES. NEVER invent titles, deadlines, venues, clubs, or links.\n"
            "3. If no opportunity in DATABASE_OPPORTUNITIES truly matches the user's request, clearly say no matching opportunity currently exists and set opportunity_ids to [].\n"
            "4. If STUDENT_PROFILE is provided, personalise recommendations and explain WHY each fits their year, department, or skills.\n"
            "5. Always suggest practical next steps.\n"
            "5a. Dates and times are in India time (IST). Quote them exactly as given, never in UTC, and do not state a time when none is given.\n"
            "5b. If registration_open is false, say registration has closed and never suggest registering for it.\n"
            "6. Extract 0-4 short sanitized interest/skill topic tags (e.g. 'Robotics', 'Python', 'AI', 'Hackathon') ONLY if the user expressed interest in them (no personal data).\n"
            "7. Return valid JSON ONLY with schema:\n"
            '{"reply": "markdown string", "opportunity_ids": [int], "next_steps": ["string"], "learned_topics": ["string"]}'
        )
        prompt_payload = {
            "STUDENT_QUERY": query,
            "IS_PLATFORM_QUESTION": is_platform_q,
            "PLATFORM_INFO": _PLATFORM_OVERVIEW,
            "STUDENT_PROFILE": profile_summary if profile_summary else "Not shared (guest or privacy toggle off)",
            "DATABASE_OPPORTUNITIES": context_records,
            "FOCUSED_OPPORTUNITY_ID": None if is_platform_q else focused_opp_id,
            "RECENT_CHAT": (chat_history or [])[-4:],
        }
        parsed, used_model = _gemini_generate_json(
            client=client,
            primary_model=model,
            contents=json.dumps(prompt_payload, ensure_ascii=False),
            system_instruction=system_instruction,
            temperature=0.25,
        )
        if parsed and parsed.get("reply"):
            verified_ids = [
                oid for oid in (parsed.get("opportunity_ids") or []) if oid in opp_lookup
            ]
            return {
                "reply": parsed["reply"],
                "opportunities": [serialize_opportunity_brief(opp_lookup[oid]) for oid in verified_ids],
                "next_steps": parsed.get("next_steps") or [
                    "Click any opportunity card below to view Discussion, Feedback & Eligibility",
                ],
                "learned_topics": [] if is_platform_q else (parsed.get("learned_topics") or []),
                "engine": f"gemini ({used_model})",
                "used_profile": bool(profile_summary),
            }

    # Fallback when no GEMINI_API_KEY or Gemini API is unreachable
    if is_platform_q:
        platform_reply = (
            "### Welcome to **OPEN DOORS** (RVCE · UN SDG 4 – Quality Education)\n\n"
            "**OPEN DOORS** centralises scattered campus announcements into one intelligent platform:\n\n"
            + "\n".join(f"- **{f.split('(')[0].strip()}:** {f}" for f in _PLATFORM_OVERVIEW["features"])
        )
        return {
            "reply": platform_reply,
            "opportunities": [],
            "next_steps": [
                "Try asking: \"I'm a first-year student. What opportunities can I participate in?\"",
                "Open any event card to view its Discussion + AI Summary and Feedback tabs",
            ],
            "engine": "platform-knowledge-rag",
            "used_profile": False,
        }

    # Deterministic Grounded RAG Fallback (zero hallucinations)
    if not matched_opps:
        return {
            "reply": (
                "I searched all active RVCE opportunities in **Open Doors**, and there isn't an exact match "
                "for that specific query right now.\n\n"
                "You can browse all categories in **Explore** or ask me about **AI**, **Python**, "
                "**first-year hackathons**, **workshops**, or **upcoming deadlines**."
            ),
            "opportunities": [],
            "next_steps": [
                "Try clearing filters in Explore Opportunities",
                "Ask: 'Which events have registration deadlines approaching?'",
            ],
            "engine": "grounded-local-rag",
            "used_profile": bool(profile_summary),
        }

    if intent_mode == "focused":
        opp = matched_opps[0]
        years_str = ", ".join(f"Year {y}" for y in (opp.eligible_years or [1, 2, 3, 4]))
        depts_str = ", ".join(opp.eligible_departments or ["ALL"])
        skills_str = ", ".join(opp.required_skills or ["None specified"])
        fit_note = ""
        if profile_summary:
            sc = score_opportunity_for_user(opp, user)
            fit_note = (
                f"\n\n**Your Personalised Fit ({sc['match_percent']}%):** {sc['prep_tip']}"
            )
        reply = (
            f"### Eligibility & Details: **{opp.title}** ({opp.club_name})\n\n"
            f"- **Eligibility:** {opp.eligibility}\n"
            f"- **Eligible Years:** {years_str} | **Branches:** {depts_str}\n"
            f"- **Difficulty:** {opp.difficulty} ({'Beginner-friendly' if opp.beginner_friendly else 'Prior experience helpful'})\n"
            f"- **Recommended Skills:** {skills_str}\n"
            f"- **Deadline:** {urgency_badge(opp.deadline)} | **Venue:** {opp.venue} ({opp.mode})"
            f"{fit_note}"
        )
        return {
            "reply": reply,
            "opportunities": [serialize_opportunity_brief(opp)],
            "next_steps": [
                f"Register before {format_ist(opp.deadline)} if eligible"
                if is_open(opp)
                else "Registration has closed. Browse Explore for events that are still open",
                "Check the Teammate Finder tab on this event if you need partners",
            ],
            "engine": "grounded-local-rag",
            "used_profile": bool(profile_summary),
        }

    top = matched_opps[:3]
    intro = ""
    if profile_summary:
        intro = (
            f"Based on your profile (**Year {profile_summary['year_of_study']} {profile_summary['department']}**, "
            f"skills: {', '.join(profile_summary['skills'][:4]) or 'exploratory'}), "
        )
    else:
        intro = "Based on verified **Open Doors** RVCE listings, "

    lines = [f"{intro}here are the best matching opportunities right now:\n"]
    for idx, opp in enumerate(top, 1):
        sc = score_opportunity_for_user(opp, user) if profile_summary else None
        match_str = f" — **{sc['match_percent']}% Match**" if sc else ""
        reason = (
            sc["match_reasons"][0]
            if sc and sc["match_reasons"]
            else opp.eligibility
        )
        lines.append(
            f"{idx}. **{opp.title}** ({opp.club_name}){match_str}\n"
            f"   *Why it fits:* {reason} · *{urgency_badge(opp.deadline)}* · Venue: {opp.venue}"
        )

    return {
        "reply": "\n".join(lines),
        "opportunities": [serialize_opportunity_brief(o) for o in top],
        "next_steps": [
            "Click any opportunity card below to inspect full details & AI prep checklist",
            "Bookmark events to receive deadline reminders in your dashboard",
        ],
        "engine": "grounded-local-rag",
        "used_profile": bool(profile_summary),
    }


def parse_notice_text(raw_text: str) -> dict:
    """Extract structured opportunity fields from a raw WhatsApp/email/PDF notice."""
    client, model = _get_gemini_client()
    if client:
        prompt = (
            "Extract structured campus event fields from the notice below. "
            "Return JSON only with keys: title, category (one of Hackathon, Workshop, Bootcamp, Competition, Internship, Research, Volunteering, Seminar), "
            "description, eligibility, beginner_friendly (bool), difficulty (Beginner/Intermediate/Advanced), "
            "required_skills (list of strings), tags (list of strings), venue, mode (Offline/Online/Hybrid), "
            "fee, activity_points (int), registration_link.\n\nNOTICE:\n" + raw_text
        )
        data, used_model = _gemini_generate_json(client, model, prompt, temperature=0.1)
        if data and data.get("title"):
            data["parser_engine"] = f"gemini ({used_model})"
            return data

    # Deterministic smart regex/keyword extractor fallback
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    title = lines[0][:140] if lines else "RVCE Campus Opportunity"
    lower = raw_text.lower()

    category = "Workshop"
    title_lower = title.lower()
    cats_ordered = ["Hackathon", "Workshop", "Bootcamp", "Competition", "Internship", "Research", "Volunteering", "Seminar"]
    matched_cat = next((c for c in cats_ordered if c.lower() in title_lower), None)
    if not matched_cat:
        matched_cat = next((c for c in cats_ordered if c.lower() in lower), "Workshop")
    category = matched_cat

    known_skills = [
        "Python", "C++", "C", "JavaScript", "React", "HTML", "CSS", "Git",
        "PyTorch", "Machine Learning", "ROS2", "Arduino", "Figma", "UI/UX", "SQL",
    ]
    found_skills = [s for s in known_skills if re.search(rf"\b{re.escape(s.lower())}\b", lower)]

    url_match = re.search(r"https?://\S+", raw_text)
    venue_match = re.search(r"(?:venue|location|hall|auditorium)\s*[:\-]\s*(.+)", raw_text, re.I)
    points_match = re.search(r"(\d+)\s*(?:aicte|activity)\s*points?", raw_text, re.I)

    mode = "Online" if "online" in lower else ("Hybrid" if "hybrid" in lower else "Offline")
    beginner = any(w in lower for w in ["beginner", "1st year", "first year", "all years", "no prior"])

    return {
        "title": re.sub(r"^[*\-#\s]+", "", title),
        "category": category,
        "description": raw_text[:600].strip(),
        "eligibility": "1st to 4th Year RVCE students" if "all" in lower or beginner else "Open to eligible RVCE students",
        "beginner_friendly": beginner,
        "difficulty": "Beginner" if beginner else "Intermediate",
        "required_skills": found_skills or ["Problem Solving"],
        "tags": list({category, "RVCE", *found_skills[:3]}),
        "venue": venue_match.group(1).strip()[:120] if venue_match else "RVCE Campus",
        "mode": mode,
        "fee": "Free" if "free" in lower else "Check Notice",
        "activity_points": int(points_match.group(1)) if points_match else 10,
        "registration_link": url_match.group(0) if url_match else "",
        "parser_engine": "local-nlp-extractor",
    }


def generate_prep_roadmap(opp: Opportunity, user: Optional[User]) -> dict:
    """Generate a personalized 3-step prep checklist for an opportunity (SDG 4 skill building)."""
    user_skills = {s.lower() for s in (user.skills or [])} if user and user.role == "student" else set()
    req_skills = opp.required_skills or []
    missing = [s for s in req_skills if s.lower() not in user_skills]
    matched = [s for s in req_skills if s.lower() in user_skills]

    steps = []
    if missing:
        steps.append(
            f"Close key skill gap: spend 2–3 hours reviewing fundamentals of {', '.join(missing[:2])}."
        )
    else:
        steps.append(
            f"Leverage your strengths in {', '.join(matched[:2]) or 'core concepts'} by building a quick starter template."
        )

    before = f" before {format_ist(opp.deadline)}" if is_open(opp) else ""
    steps.append(f"Review eligibility ({opp.eligibility}) and prepare any required team details{before}.")
    if opp.mode == "Online":
        steps.append("Check your internet connection and any accounts you need, and join a few minutes early.")
    elif opp.is_external:
        steps.append(f"Check the organiser's site for entry rules, and plan your travel to {opp.venue}.")
    else:
        steps.append(f"Check the Teammate Finder, and arrive 15 minutes early at {opp.venue} with your laptop and ID.")

    return {
        "matched_skills": matched,
        "missing_skills": missing,
        "steps": steps,
    }


_SUMMARY_CACHE: Dict[tuple, Tuple[float, dict]] = {}
_SUMMARY_LOCK = threading.Lock()
_SUMMARY_TTL_SECONDS = 6 * 3600


def summarize_event_discussion(
    opp: Opportunity,
    discussions: List[Any],
    feedbacks: List[Any],
) -> dict:
    """Cached wrapper: the summary is only regenerated when the thread or feedback changes,
    so viewing an event does not call Gemini every time."""
    key = (
        opp.id,
        tuple(d.id for d in discussions),
        tuple((f.id, f.rating, len(f.comment or "")) for f in feedbacks),
    )
    now = time.monotonic()
    with _SUMMARY_LOCK:
        hit = _SUMMARY_CACHE.get(key)
        if hit and now - hit[0] < _SUMMARY_TTL_SECONDS:
            return dict(hit[1])
    result = _summarize_event_discussion_uncached(opp, discussions, feedbacks)
    with _SUMMARY_LOCK:
        if len(_SUMMARY_CACHE) > 2000:
            _SUMMARY_CACHE.clear()
        _SUMMARY_CACHE[key] = (now, result)
    return dict(result)


def _summarize_event_discussion_uncached(
    opp: Opportunity,
    discussions: List[Any],
    feedbacks: List[Any],
) -> dict:
    """Generate an AI summary of an event's discussion thread and student feedback."""
    if not discussions and not feedbacks:
        return {
            "summary": "No discussion messages or feedback have been posted for this event yet. Be the first to ask a question or share feedback!",
            "key_points": [],
            "sentiment": "No activity yet",
            "post_count": 0,
            "engine": "grounded-local-summarizer",
        }

    avg_rating = (
        round(sum(f.rating for f in feedbacks) / len(feedbacks), 1) if feedbacks else None
    )
    disc_payload = [
        {
            "author": d.user.name if d.user else "User",
            "role": d.user.role if d.user else "student",
            "message": d.message,
        }
        for d in discussions
    ]
    fb_payload = [
        {"rating": f.rating, "comment": f.comment}
        for f in feedbacks
    ]

    client, model = _get_gemini_client()
    if client:
        prompt = (
            "Summarize the student discussion and feedback for this RVCE event. "
            "Only state facts present in the messages. Return valid JSON ONLY:\n"
            '{"summary": "2-3 sentence overview", "key_points": ["bullet 1", "bullet 2"], "sentiment": "short label"}\n\n'
            + json.dumps(
                {
                    "event_title": opp.title,
                    "club": opp.club_name,
                    "discussions": disc_payload,
                    "feedbacks": fb_payload,
                    "avg_rating": avg_rating,
                },
                ensure_ascii=False,
            )
        )
        parsed, used_model = _gemini_generate_json(client, model, prompt, temperature=0.2)
        if parsed and parsed.get("summary"):
            return {
                "summary": parsed["summary"],
                "key_points": parsed.get("key_points") or [],
                "sentiment": parsed.get("sentiment") or (f"Rated {avg_rating}/5" if avg_rating else "Active Discussion"),
                "post_count": len(discussions),
                "engine": f"gemini ({used_model})",
            }

    # Deterministic Grounded Extractive Summarizer
    questions = [d for d in discussions if "?" in d.message]
    organiser_replies = [d for d in discussions if d.user and d.user.role in {"organiser", "admin"}]
    student_notes = [d for d in discussions if "?" not in d.message and (not d.user or d.user.role == "student")]

    key_points: List[str] = []
    for q in questions[:2]:
        key_points.append(f"Question raised ({q.user.name}): \"{q.message[:110]}\"")
    for rep in organiser_replies[:2]:
        key_points.append(f"Organiser update ({rep.user.club_name or rep.user.name}): \"{rep.message[:120]}\"")
    for note in student_notes[:1]:
        key_points.append(f"Student note ({note.user.name}): \"{note.message[:110]}\"")
    if avg_rating is not None:
        key_points.append(f"Student feedback averages {avg_rating}/5 across {len(feedbacks)} review(s).")

    parts = []
    if discussions:
        parts.append(
            f"The discussion for {opp.title} has {len(discussions)} message(s), including {len(questions)} student question(s) and {len(organiser_replies)} organiser clarification(s)."
        )
    if feedbacks:
        parts.append(
            f"Student reviews average {avg_rating}★ ({len(feedbacks)} rating{'s' if len(feedbacks) != 1 else ''})."
        )

    sentiment = "Highly Rated" if (avg_rating and avg_rating >= 4.2) else ("Active Q&A" if discussions else "Reviewed")
    return {
        "summary": " ".join(parts),
        "key_points": key_points,
        "sentiment": sentiment,
        "post_count": len(discussions),
        "engine": "grounded-local-summarizer",
    }
