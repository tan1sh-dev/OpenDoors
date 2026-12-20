"""Turning outside formats into `Item`s: iCalendar, RSS/Atom, schema.org Event data embedded
in web pages, plain text (emails, notices), and the dates written inside them."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Iterable, Optional
from xml.etree import ElementTree as ET

CATEGORIES = ["Hackathon", "Workshop", "Bootcamp", "Competition", "Internship", "Research", "Volunteering", "Seminar"]


@dataclass
class Item:
    """One opportunity as read from a source, before it becomes a listing."""

    external_id: str
    title: str
    url: str = ""
    description: str = ""
    event_date: Optional[datetime] = None
    deadline: Optional[datetime] = None
    organiser: str = ""
    category: str = ""
    mode: str = ""
    venue: str = ""
    eligibility: str = ""
    fee: str = ""
    beginner_friendly: Optional[bool] = None
    difficulty: str = ""
    tags: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    # True when no date could be read and one had to be assumed: always needs a human check.
    dates_guessed: bool = False


# --------------------------------------------------------------------------- dates

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE_PATTERNS = [
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),  # 2026-12-15
    re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON},?\s+(\d{{4}})\b", re.I),  # 15 Dec 2026
    re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I),  # December 15, 2026
    re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b"),  # 15/12/2026 (day first, as written in India)
]
_DEADLINE_WORDS = re.compile(
    r"(deadline|last date|apply by|register by|registrations? close|registration ends|closes on|submit by|apply before)",
    re.I,
)


def _mk(y: int, m: int, d: int) -> Optional[datetime]:
    try:
        return datetime(y, m, d, 23, 59, tzinfo=timezone.utc)
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[int, datetime]]:
    """Every calendar date written in the text, with its position."""
    out = []
    for i, pat in enumerate(_DATE_PATTERNS):
        for m in pat.finditer(text or ""):
            g = m.groups()
            if i == 0:
                dt = _mk(int(g[0]), int(g[1]), int(g[2]))
            elif i == 1:
                dt = _mk(int(g[2]), _MONTHS[g[1][:3].lower()], int(g[0]))
            elif i == 2:
                dt = _mk(int(g[2]), _MONTHS[g[0][:3].lower()], int(g[1]))
            else:
                dt = _mk(int(g[2]), int(g[1]), int(g[0]))
            if dt:
                out.append((m.start(), dt))
    out.sort(key=lambda x: x[0])
    return out


def extract_dates(text: str, now: Optional[datetime] = None) -> tuple[Optional[datetime], Optional[datetime]]:
    """(deadline, event_date) read from free text. The deadline is the first date that follows a
    word like "deadline" or "register by"; the event date is the first other future date."""
    now = now or datetime.now(timezone.utc)
    dates = [(pos, dt) for pos, dt in find_dates(text) if dt >= now - timedelta(days=1)]
    if not dates:
        return None, None
    deadline = None
    for m in _DEADLINE_WORDS.finditer(text):
        after = [dt for pos, dt in dates if 0 <= pos - m.end() <= 60]
        if after:
            deadline = after[0]
            break
    others = [dt for _, dt in dates if dt != deadline]
    event_date = others[0] if others else None
    if deadline is None:
        deadline = event_date
    return deadline, event_date or deadline


def parse_iso(value) -> Optional[datetime]:
    if not value:
        return None
    s = str(value).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return datetime.fromisoformat(s).replace(hour=23, minute=59, tzinfo=timezone.utc)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- text helpers

class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    _BREAK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:title", "og:description", "description", "og:url") and a.get("content"):
                self.meta[key] = a["content"]
        if tag in self._SKIP:
            self.skip += 1
        elif tag in self._BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self._SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def html_to_text(markup: str) -> tuple[str, str, dict]:
    """(title, visible text, meta tags) of an HTML document."""
    p = _TextExtractor()
    try:
        p.feed(markup or "")
    except Exception:
        pass
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return p.title.strip(), text, p.meta


def clean_text(value: str, limit: int = 5000) -> str:
    """Plain text from a value that may contain HTML."""
    if not value:
        return ""
    if "<" in value and ">" in value:
        value = html_to_text(value)[1]
    return re.sub(r"\s+", " ", html.unescape(value)).strip()[:limit]


def guess_category(text: str, default: str = "") -> str:
    lower = (text or "").lower()
    rules = [
        ("Hackathon", ["hackathon", "buildathon", "hack "]),
        ("Internship", ["internship", "intern ", "summer fellowship", "trainee"]),
        ("Research", ["research", "call for papers", "fellowship", "symposium", "conference"]),
        ("Competition", ["contest", "competition", "challenge", "olympiad", "round", "championship", "kaggle"]),
        ("Bootcamp", ["bootcamp", "boot camp"]),
        ("Volunteering", ["volunteer", "outreach", "nss"]),
        ("Seminar", ["seminar", "talk", "webinar", "lecture", "meetup"]),
        ("Workshop", ["workshop", "hands-on", "training"]),
    ]
    for cat, words in rules:
        if any(w in lower for w in words):
            return cat
    return default if default in CATEGORIES else "Workshop"


def guess_mode(text: str) -> str:
    lower = (text or "").lower()
    if "hybrid" in lower:
        return "Hybrid"
    if any(w in lower for w in ("online", "virtual", "remote", "zoom", "google meet")):
        return "Online"
    return "Offline"


# --------------------------------------------------------------------------- schema.org JSON-LD

_LD_RE = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)


def _walk_ld(node) -> Iterable[dict]:
    if isinstance(node, list):
        for n in node:
            yield from _walk_ld(n)
    elif isinstance(node, dict):
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(isinstance(t, str) and t.endswith("Event") for t in types):
            yield node
        for key in ("@graph", "itemListElement", "item", "subEvent", "event"):
            if key in node:
                yield from _walk_ld(node[key])


def _ld_text(v) -> str:
    if isinstance(v, dict):
        return str(v.get("name") or v.get("@id") or "")
    if isinstance(v, list):
        return ", ".join(_ld_text(x) for x in v if x)
    return str(v or "")


def parse_jsonld_events(markup: str, page_url: str = "") -> list[Item]:
    """schema.org Event objects embedded in a page (the data search engines read)."""
    items = []
    for raw in _LD_RE.findall(markup or ""):
        try:
            data = json.loads(html.unescape(raw.strip()))
        except ValueError:
            continue
        for ev in _walk_ld(data):
            name = clean_text(_ld_text(ev.get("name")), 200)
            start = parse_iso(ev.get("startDate"))
            if not name or not start:
                continue
            url = _ld_text(ev.get("url")) or page_url
            loc = ev.get("location")
            loc_types = [(l or {}).get("@type", "") if isinstance(l, dict) else "" for l in (loc if isinstance(loc, list) else [loc])]
            attendance = str(ev.get("eventAttendanceMode") or "")
            mode = "Online" if ("Online" in attendance or "VirtualLocation" in loc_types) else (
                "Hybrid" if "Mixed" in attendance else "Offline")
            venue = "Online" if mode == "Online" else clean_text(_ld_text(loc), 180)
            offers = ev.get("offers")
            offer = offers[0] if isinstance(offers, list) and offers else offers if isinstance(offers, dict) else {}
            deadline = parse_iso((offer or {}).get("validThrough")) or start
            price = str((offer or {}).get("price") or "").strip()
            items.append(Item(
                external_id=url or f"{name}|{start.isoformat()}",
                title=name,
                url=url,
                description=clean_text(str(ev.get("description") or ""), 5000),
                event_date=start,
                deadline=min(deadline, start),
                organiser=clean_text(_ld_text(ev.get("organizer")), 120).split(", ")[0],
                mode=mode,
                venue=venue,
                fee="Free" if price in ("0", "0.0", "0.00") else (f"{price} {offer.get('priceCurrency', '')}".strip() if price else ""),
            ))
    return items


# --------------------------------------------------------------------------- iCalendar

def _ical_unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _ical_dt(value: str, params: str) -> Optional[datetime]:
    v = value.strip()
    try:
        if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", v):
            return datetime.strptime(v[:8], "%Y%m%d").replace(hour=9, tzinfo=timezone.utc)
        if v.endswith("Z"):
            return datetime.strptime(v, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        dt = datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
        tzid = re.search(r"TZID=([^;:]+)", params)
        if tzid:
            try:
                from zoneinfo import ZoneInfo

                return dt.replace(tzinfo=ZoneInfo(tzid.group(1).strip('"'))).astimezone(timezone.utc)
            except Exception:
                pass
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_ical(text: str) -> list[Item]:
    """VEVENTs from an iCalendar feed (Google Calendar, Luma, Meetup and most event tools)."""
    unfolded = re.sub(r"\r?\n[ \t]", "", text or "")
    items, cur = [], None
    for line in unfolded.splitlines():
        if line.startswith("BEGIN:VEVENT"):
            cur = {}
        elif line.startswith("END:VEVENT"):
            if cur is not None:
                start = cur.get("DTSTART")
                title = clean_text(cur.get("SUMMARY", ""), 200)
                if title and start and cur.get("STATUS", "").upper() != "CANCELLED":
                    desc = clean_text(cur.get("DESCRIPTION", ""))
                    url = cur.get("URL") or (re.search(r"https?://\S+", desc).group(0) if re.search(r"https?://\S+", desc) else "")
                    loc = clean_text(cur.get("LOCATION", ""), 180)
                    items.append(Item(
                        external_id=cur.get("UID") or f"{title}|{start.isoformat()}",
                        title=title, url=url, description=desc,
                        event_date=start, deadline=start,
                        venue=loc, mode=guess_mode(f"{loc} {desc}") if loc or desc else "",
                    ))
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, _, params = head.partition(";")
            name = name.upper()
            if name in ("DTSTART", "DTEND"):
                cur[name] = _ical_dt(value, params)
            elif name in ("SUMMARY", "DESCRIPTION", "LOCATION", "URL", "UID", "STATUS"):
                cur[name] = _ical_unescape(value).strip()
    return items


# --------------------------------------------------------------------------- RSS / Atom

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(xml_text: str) -> list[dict]:
    """Entries of an RSS 2.0 or Atom feed as {id, title, url, summary, published}."""
    try:
        root = ET.fromstring((xml_text or "").encode("utf-8", errors="replace"))
    except ET.ParseError:
        return []
    entries = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        rec = {"id": "", "title": "", "url": "", "summary": "", "published": None}
        for child in el:
            name = _local(child.tag)
            text = (child.text or "").strip()
            if name == "title":
                rec["title"] = clean_text(text, 200)
            elif name == "link":
                href = child.attrib.get("href")
                if href and child.attrib.get("rel", "alternate") == "alternate":
                    rec["url"] = href
                elif text:
                    rec["url"] = text
            elif name in ("guid", "id"):
                rec["id"] = text
            elif name in ("description", "summary", "content", "encoded") and not rec["summary"]:
                rec["summary"] = clean_text(text)
            elif name in ("pubdate", "published", "updated", "date") and not rec["published"]:
                rec["published"] = text
        rec["id"] = rec["id"] or rec["url"] or rec["title"]
        if rec["title"]:
            entries.append(rec)
    return entries
