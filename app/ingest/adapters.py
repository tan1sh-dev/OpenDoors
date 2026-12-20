"""One adapter per kind of source. Each returns a list of `Item`s and raises `FetchError`
(or `SourceError`) with a message an admin can act on."""

from __future__ import annotations

import email
import imaplib
import logging
import re
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr
from typing import Callable

from app.config import get_settings
from app.ingest.fetch import FetchError, fetch, fetch_json, robots_allows
from app.ingest.parsing import (
    CATEGORIES,
    Item,
    clean_text,
    extract_dates,
    guess_category,
    guess_mode,
    html_to_text,
    parse_feed,
    parse_ical,
    parse_iso,
    parse_jsonld_events,
)
from app.models import Source

log = logging.getLogger("open_doors.ingest")

LOOKAHEAD_DAYS = 120
MAX_ITEMS_PER_RUN = 60


class SourceError(Exception):
    """A source is misconfigured (for example a missing API key)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _upcoming(items: list[Item]) -> list[Item]:
    now, horizon = _now(), _now() + timedelta(days=LOOKAHEAD_DAYS)
    keep = [i for i in items if i.deadline and now < i.deadline and (i.event_date or i.deadline) <= horizon]
    return keep[:MAX_ITEMS_PER_RUN]


# --------------------------------------------------------------------------- text (AI or rules)

def items_from_text(text: str, *, url: str = "", title_hint: str = "", external_id: str = "",
                    organiser: str = "", allow_many: bool = False) -> list[Item]:
    """Read one or more opportunities out of free text: an email, a notice or a web page.

    With a Gemini key the model extracts the fields (several per newsletter when allow_many);
    otherwise the rule-based notice parser is used. Dates always come from the text itself;
    when none is written, a date is assumed and the item is flagged for an admin to check."""
    from app.ai_engine import _gemini_generate_json, _get_gemini_client, parse_notice_text

    text = (text or "").strip()[:20000]
    if not text:
        return []
    client, model = _get_gemini_client()
    raw_events: list[dict] = []
    if client:
        prompt = (
            "The text below was taken from a web page, newsletter or notice. List the student "
            "opportunities it announces (hackathons, contests, internships, workshops, fellowships, "
            "research calls). Ignore ads and navigation. "
            + ("It may announce several. " if allow_many else "Return at most one. ")
            + "Return JSON only: {\"events\": [{\"title\", \"category\" (one of " + ", ".join(CATEGORIES)
            + "), \"description\" (2-3 sentences), \"url\", \"organiser\", \"deadline\" (YYYY-MM-DD or empty), "
            "\"event_date\" (YYYY-MM-DD or empty), \"mode\" (Online/Offline/Hybrid), \"venue\", \"eligibility\", \"fee\"}]}. "
            "Use only facts written in the text; leave a field empty if it is not stated.\n\nTEXT:\n" + text
        )
        data, _ = _gemini_generate_json(client, model, prompt, temperature=0.1)
        if isinstance(data, dict) and isinstance(data.get("events"), list):
            raw_events = [e for e in data["events"] if isinstance(e, dict) and e.get("title")]
    if not raw_events:
        parsed = parse_notice_text(text)
        raw_events = [{
            "title": title_hint or parsed.get("title", ""),
            "category": parsed.get("category", ""),
            "description": text[:600],
            "url": url or parsed.get("registration_link", ""),
            "mode": parsed.get("mode", ""),
            "venue": "" if parsed.get("venue") == "RVCE Campus" else parsed.get("venue", ""),
            "fee": "" if parsed.get("fee") == "Check Notice" else parsed.get("fee", ""),
        }]

    items = []
    text_deadline, text_event = extract_dates(text)
    for n, ev in enumerate(raw_events[: (10 if allow_many else 1)]):
        deadline = parse_iso(ev.get("deadline")) or (text_deadline if len(raw_events) == 1 else None)
        event_date = parse_iso(ev.get("event_date")) or (text_event if len(raw_events) == 1 else None) or deadline
        guessed = deadline is None
        if guessed:
            deadline = event_date = _now() + timedelta(days=14)
        ev_url = str(ev.get("url") or "").strip()
        if not re.match(r"^https?://", ev_url, re.I):
            ev_url = url
        title = clean_text(str(ev.get("title") or ""), 200)
        blob = f"{title} {ev.get('description', '')}"
        items.append(Item(
            external_id=(external_id or ev_url or title) + (f"#{n}" if len(raw_events) > 1 else ""),
            title=title,
            url=ev_url,
            description=clean_text(str(ev.get("description") or ""), 5000) or text[:600],
            event_date=event_date,
            deadline=min(deadline, event_date) if event_date else deadline,
            organiser=clean_text(str(ev.get("organiser") or ""), 120) or organiser,
            category=ev.get("category") if ev.get("category") in CATEGORIES else guess_category(blob),
            mode=ev.get("mode") if ev.get("mode") in ("Online", "Offline", "Hybrid") else guess_mode(blob),
            venue=clean_text(str(ev.get("venue") or ""), 180),
            eligibility=clean_text(str(ev.get("eligibility") or ""), 1000),
            fee=clean_text(str(ev.get("fee") or ""), 64),
            dates_guessed=guessed,
        ))
    return [i for i in items if i.title]


def items_from_page(url: str, *, allow_text_fallback: bool) -> list[Item]:
    final_url, ctype, body = fetch(url)
    if "calendar" in ctype or body.lstrip().startswith("BEGIN:VCALENDAR"):
        return parse_ical(body)
    events = parse_jsonld_events(body, final_url)
    if events or not allow_text_fallback:
        return events
    title, text, meta = html_to_text(body) if "<" in body[:2000] else ("", body, {})
    title = meta.get("og:title") or title
    summary = meta.get("og:description") or meta.get("description") or ""
    return items_from_text(f"{title}\n{summary}\n{text}", url=final_url, title_hint=title, external_id=final_url)


# --------------------------------------------------------------------------- APIs

def codeforces(source: Source) -> list[Item]:
    data = fetch_json("https://codeforces.com/api/contest.list?gym=false")
    if not isinstance(data, dict) or data.get("status") != "OK":
        raise FetchError("Codeforces did not return a contest list.")
    items = []
    for c in data.get("result", []):
        if c.get("phase") != "BEFORE" or not c.get("startTimeSeconds"):
            continue
        start = datetime.fromtimestamp(int(c["startTimeSeconds"]), tz=timezone.utc)
        name = str(c.get("name", ""))[:200]
        beginner = bool(re.search(r"Div\.\s*[34]", name))
        hours = round(int(c.get("durationSeconds") or 0) / 3600, 1)
        items.append(Item(
            external_id=f"cf-{c['id']}",
            title=name,
            url=f"https://codeforces.com/contests/{c['id']}",
            description=f"Online programming contest on Codeforces, {hours:g} hours long. Register on Codeforces before it starts.",
            event_date=start, deadline=start,
            organiser="Codeforces", category="Competition", mode="Online", venue="Online (codeforces.com)",
            eligibility="Anyone with a free Codeforces account.", fee="Free",
            beginner_friendly=beginner,
            difficulty="Beginner" if beginner else ("Advanced" if re.search(r"Div\.\s*1", name) else "Intermediate"),
            tags=["Competitive Programming", "Codeforces"], skills=["Algorithms", "Data Structures"],
        ))
    return _upcoming(items)


_SITE_NAMES = {
    "codechef.com": "CodeChef", "atcoder.jp": "AtCoder", "leetcode.com": "LeetCode",
    "codingninjas.com": "Coding Ninjas", "hackerearth.com": "HackerEarth", "topcoder.com": "Topcoder",
    "hackerrank.com": "HackerRank", "codeforces.com": "Codeforces", "geeksforgeeks.org": "GeeksforGeeks",
}
_CLIST_DEFAULT_HOSTS = "codechef.com,atcoder.jp,leetcode.com,codingninjas.com,hackerearth.com,topcoder.com"


def clist(source: Source) -> list[Item]:
    s = get_settings()
    if not (s.CLIST_USERNAME and s.CLIST_API_KEY):
        raise SourceError("Set CLIST_USERNAME and CLIST_API_KEY in the server's .env (free key at clist.by).")
    hosts = [h.strip().lower() for h in (source.url or _CLIST_DEFAULT_HOSTS).split(",") if h.strip()]
    start_from = _now().strftime("%Y-%m-%dT%H:%M:%S")
    data = fetch_json(
        f"https://clist.by/api/v4/contest/?format=json&upcoming=true&order_by=start&limit=200&start__gt={start_from}",
        headers={"Authorization": f"ApiKey {s.CLIST_USERNAME}:{s.CLIST_API_KEY}"},
    )
    items = []
    for c in (data or {}).get("objects", []):
        host = str(c.get("host") or c.get("resource") or "").lower()
        if hosts and host not in hosts:
            continue
        start = parse_iso(c.get("start"))
        if not start or not c.get("event"):
            continue
        name = str(c["event"])[:200]
        org = _SITE_NAMES.get(host) or (host.split(".")[0].capitalize() if host else "CLIST")
        items.append(Item(
            external_id=f"clist-{c.get('id')}",
            title=name, url=str(c.get("href") or ""),
            description=f"Programming contest on {host}. Register on the contest site before it starts.",
            event_date=start, deadline=start, organiser=org,
            category="Competition", mode="Online", venue=f"Online ({host})",
            eligibility=f"Anyone with a free {host} account.", fee="Free",
            beginner_friendly=bool(re.search(r"starter|beginner|div\.?\s*[34]|abc", name, re.I)),
            tags=["Competitive Programming", org], skills=["Algorithms", "Data Structures"],
        ))
    return _upcoming(items)


def kaggle(source: Source) -> list[Item]:
    s = get_settings()
    if not (s.KAGGLE_USERNAME and s.KAGGLE_KEY):
        raise SourceError("Set KAGGLE_USERNAME and KAGGLE_KEY in the server's .env (Kaggle account > Settings > API).")
    url = "https://www.kaggle.com/api/v1/competitions/list?sortBy=latestDeadline"
    try:
        # Legacy keys from kaggle.json use basic auth.
        data = fetch_json(url, auth=(s.KAGGLE_USERNAME, s.KAGGLE_KEY))
    except FetchError as exc:
        if "401" not in str(exc) and "403" not in str(exc):
            raise
        # Newer Kaggle API tokens are sent as a bearer token.
        try:
            data = fetch_json(url, headers={"Authorization": f"Bearer {s.KAGGLE_KEY}"})
        except FetchError as exc2:
            if "401" in str(exc2) or "403" in str(exc2):
                raise SourceError("Kaggle refused the key. Create a new token at kaggle.com/settings and update KAGGLE_KEY.")
            raise
    rows = data if isinstance(data, list) else (data or {}).get("competitions", [])
    items = []
    for c in rows:
        if not isinstance(c, dict):
            continue
        deadline = parse_iso(c.get("deadline"))
        title = str(c.get("title") or "").strip()
        if not deadline or not title:
            continue
        ref = str(c.get("ref") or c.get("url") or "")
        url = ref if ref.startswith("http") else f"https://www.kaggle.com/competitions/{ref.strip('/')}"
        reward = str(c.get("reward") or "").strip()
        items.append(Item(
            external_id=f"kaggle-{c.get('id') or ref}",
            title=title[:200], url=url,
            description=clean_text(str(c.get("description") or "")) or "Data science and machine learning competition on Kaggle.",
            event_date=deadline, deadline=deadline, organiser="Kaggle",
            category="Competition", mode="Online", venue="Online (kaggle.com)",
            eligibility="Anyone with a Kaggle account; check the competition rules.",
            fee="Free", beginner_friendly=str(c.get("category", "")).lower() in ("getting started", "playground"),
            tags=["Machine Learning", "Kaggle"] + ([reward] if reward else []), skills=["Python", "Machine Learning"],
        ))
    return _upcoming(items)


# --------------------------------------------------------------------------- feeds and pages

def ical(source: Source) -> list[Item]:
    _, _, body = fetch(source.url)
    items = parse_ical(body)
    if not items and "BEGIN:VCALENDAR" not in body:
        raise FetchError("That link is not an iCalendar (.ics) feed.")
    for i in items:
        i.organiser = i.organiser or source.name
    return _upcoming(items)


_OPPORTUNITY_WORDS = re.compile(
    r"\b(hackathons?|contests?|competitions?|challenges?|internships?|fellowships?|scholarships?|workshops?|"
    r"bootcamps?|olympiads?|call for (papers|proposals|applications)|apply|applications? (open|close)|"
    r"register|registrations?|deadline|webinars?|meetups?|summits?|conferences?|study jams?)\b",
    re.I,
)


def looks_like_opportunity(text: str) -> bool:
    """News feeds mix announcements with events; keep only posts that invite people to take part."""
    return bool(_OPPORTUNITY_WORDS.search(text or ""))


def rss(source: Source) -> list[Item]:
    _, _, body = fetch(source.url)
    entries = parse_feed(body)
    if not entries and "<rss" not in body[:500] and "<feed" not in body[:500]:
        raise FetchError("That link is not an RSS or Atom feed.")
    items = []
    for e in entries[:25]:
        text = f"{e['title']}\n{e['summary']}"
        deadline, event_date = extract_dates(text)
        if deadline is None and not looks_like_opportunity(text):
            continue
        guessed = deadline is None
        if guessed:
            deadline = event_date = _now() + timedelta(days=14)
        items.append(Item(
            external_id=e["id"], title=e["title"], url=e["url"], description=e["summary"][:5000],
            event_date=event_date, deadline=deadline, organiser=source.name,
            category=guess_category(text, source.category), mode=guess_mode(text), dates_guessed=guessed,
        ))
    return _upcoming(items)


def webpage(source: Source) -> list[Item]:
    if not robots_allows(source.url):
        raise FetchError("This site's robots.txt asks automated tools not to read that page.")
    items = items_from_page(source.url, allow_text_fallback=False)
    if not items:
        raise FetchError("No event data was found on that page. Ask the site for a calendar or RSS feed instead.")
    for i in items:
        i.organiser = i.organiser or source.name
    return _upcoming(items)


# --------------------------------------------------------------------------- mailbox

def _decode(value) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:
        return str(value or "")


def _email_text(msg) -> str:
    plain, markup = [], []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() != "text" or part.get_filename():
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        (plain if part.get_content_subtype() == "plain" else markup).append(text)
    if plain:
        return "\n".join(plain)
    return "\n".join(html_to_text(m)[1] for m in markup)


def mailbox(source: Source) -> list[Item]:
    """Newsletters sent to a dedicated inbox (Unstop, Devfolio, MLH, Internshala, college lists)."""
    s = get_settings()
    if not (s.IMAP_HOST and s.IMAP_USER and s.IMAP_PASSWORD):
        raise SourceError("Set IMAP_HOST, IMAP_USER and IMAP_PASSWORD in the server's .env for the newsletter inbox.")
    items: list[Item] = []
    conn = imaplib.IMAP4_SSL(s.IMAP_HOST, s.IMAP_PORT, timeout=30)
    try:
        conn.login(s.IMAP_USER, s.IMAP_PASSWORD)
        conn.select(s.IMAP_FOLDER)
        _, data = conn.search(None, "UNSEEN")
        for num in (data[0].split() if data and data[0] else [])[:20]:
            _, parts = conn.fetch(num, "(RFC822)")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if not raw:
                continue
            msg = email.message_from_bytes(raw)
            subject = _decode(msg.get("Subject"))
            sender = parseaddr(_decode(msg.get("From")))[0]
            mid = (msg.get("Message-ID") or f"{subject}|{msg.get('Date')}").strip()
            items.extend(items_from_text(f"{subject}\n{_email_text(msg)}", title_hint=subject, external_id=mid,
                                         organiser=sender, allow_many=True))
            conn.store(num, "+FLAGS", "\\Seen")
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    return _upcoming(items)


ADAPTERS: dict[str, Callable[[Source], list[Item]]] = {
    "codeforces": codeforces,
    "clist": clist,
    "kaggle": kaggle,
    "ical": ical,
    "rss": rss,
    "webpage": webpage,
    "mailbox": mailbox,
}

# Kinds that need a URL from the admin; the rest use built-in endpoints or server settings.
NEEDS_URL = {"ical", "rss", "webpage"}
KIND_LABELS = {
    "codeforces": "Codeforces contests (API)",
    "clist": "Contest calendar from CLIST (API key)",
    "kaggle": "Kaggle competitions (API key)",
    "ical": "Calendar feed (.ics)",
    "rss": "News feed (RSS or Atom)",
    "webpage": "Web page with event data",
    "mailbox": "Newsletter inbox (IMAP)",
    "submissions": "Links shared by students",
}
