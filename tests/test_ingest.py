"""Importing listings from outside sources. No test touches the network: fetches are replaced
with fixtures, and URL safety checks use literal IP addresses (no DNS needed)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.database import SessionLocal
from app.ingest import adapters, runner
from app.ingest.fetch import FetchError, check_public_url
from app.ingest.parsing import Item, extract_dates, parse_feed, parse_ical, parse_jsonld_events
from app.models import Notification, Opportunity, Source, User

from .conftest import PASSWORD, auth

NOW = datetime.now(timezone.utc)


def _ts(days: float) -> int:
    return int((NOW + timedelta(days=days)).timestamp())


def _make_source(**kw) -> int:
    db = SessionLocal()
    try:
        src = Source(name=kw.pop("name", f"Test source {uuid.uuid4().hex[:6]}"), kind=kw.pop("kind", "codeforces"), **kw)
        db.add(src)
        db.commit()
        return src.id
    finally:
        db.close()


def _opps_for(source_id: int) -> list[Opportunity]:
    db = SessionLocal()
    try:
        return db.query(Opportunity).filter(Opportunity.source_id == source_id).order_by(Opportunity.id).all()
    finally:
        db.close()


# --------------------------------------------------------------------------- parsers

def test_extract_dates_reads_deadline_and_event():
    y = NOW.year + 1
    text = f"Grand Hackathon on 20 March {y}. Last date to register: 10 March {y}. Venue: online."
    deadline, event = extract_dates(text)
    assert (deadline.month, deadline.day) == (3, 10)
    assert (event.month, event.day) == (3, 20)


def test_extract_dates_ignores_past_dates():
    assert extract_dates("Held on 1 Jan 2001") == (None, None)


def test_parse_ical_events():
    y = NOW.year + 1
    ics = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:abc-1\r\nSUMMARY:ML Study Jam\r\n"
        f"DTSTART:{y}0115T103000Z\r\nLOCATION:Online\r\nDESCRIPTION:Join us\\, it's free\r\n"
        " at https://example.org/jam\r\nEND:VEVENT\r\n"
        f"BEGIN:VEVENT\r\nUID:abc-2\r\nSUMMARY:Cancelled thing\r\nSTATUS:CANCELLED\r\nDTSTART;VALUE=DATE:{y}0201\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    items = parse_ical(ics)
    assert len(items) == 1
    it = items[0]
    assert it.external_id == "abc-1" and it.title == "ML Study Jam"
    assert it.event_date.year == y and it.event_date.hour == 10
    assert it.url == "https://example.org/jam"  # folded line joined
    assert it.mode == "Online"


def test_parse_rss_and_atom():
    rss = """<?xml version="1.0"?><rss><channel>
      <item><title>Hackathon &amp; more</title><link>https://ex.org/h</link><guid>g1</guid>
      <description>&lt;p&gt;Big &lt;b&gt;event&lt;/b&gt;&lt;/p&gt;</description></item>
    </channel></rss>"""
    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Talk</title>
      <link rel="alternate" href="https://ex.org/t"/><id>t1</id><summary>Hi</summary></entry></feed>"""
    r = parse_feed(rss)
    assert r[0]["title"] == "Hackathon & more" and r[0]["url"] == "https://ex.org/h" and r[0]["summary"] == "Big event"
    a = parse_feed(atom)
    assert a[0]["id"] == "t1" and a[0]["url"] == "https://ex.org/t"
    assert parse_feed("not xml") == []


def test_parse_jsonld_event():
    y = NOW.year + 1
    page = f"""<html><head><script type="application/ld+json">
      {{"@context":"https://schema.org","@graph":[{{"@type":"Event","name":"DevFest","startDate":"{y}-11-02T09:00:00+05:30",
        "url":"https://ex.org/devfest","eventAttendanceMode":"https://schema.org/OfflineEventAttendanceMode",
        "location":{{"@type":"Place","name":"Bangalore"}},"organizer":{{"name":"GDG"}},
        "offers":{{"price":"0","validThrough":"{y}-10-30"}}}}]}}
    </script></head></html>"""
    items = parse_jsonld_events(page)
    assert len(items) == 1
    it = items[0]
    assert it.title == "DevFest" and it.organiser == "GDG" and it.venue == "Bangalore"
    assert it.fee == "Free" and it.mode == "Offline"
    assert it.deadline.month == 10 and it.deadline.day == 30


# --------------------------------------------------------------------------- URL safety

@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "file:///etc/passwd",
        "ftp://8.8.8.8/",
        "http://user:pw@8.8.8.8/",
        "javascript:alert(1)",
        "",
    ],
)
def test_private_and_odd_urls_are_refused(url):
    with pytest.raises(FetchError):
        check_public_url(url)


def test_public_ip_url_is_allowed():
    assert check_public_url("https://8.8.8.8/x") == "https://8.8.8.8/x"


def test_redirect_to_private_address_is_refused(monkeypatch):
    """A public page that redirects to an internal address must not be followed."""
    import httpx

    from app.ingest import fetch as fetch_mod

    def handler(request):
        if request.url.host == "8.8.8.8":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        return httpx.Response(200, text="secret")

    real_client = httpx.Client
    monkeypatch.setattr(fetch_mod.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    with pytest.raises(FetchError, match="public internet"):
        fetch_mod.fetch("https://8.8.8.8/start")


def test_oversized_response_is_refused(monkeypatch):
    import httpx

    from app.ingest import fetch as fetch_mod

    real_client = httpx.Client
    monkeypatch.setattr(
        fetch_mod.httpx, "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 5000)), **kw),
    )
    with pytest.raises(FetchError, match="too large"):
        fetch_mod.fetch("https://8.8.8.8/big", max_bytes=1000)


# --------------------------------------------------------------------------- API imports

def _cf_payload(contests):
    return {"status": "OK", "result": contests}


def test_codeforces_import_publishes_and_blocks_onsite_registration(client, monkeypatch, make_student):
    cid = 900000 + int(uuid.uuid4().int % 99999)
    payload = _cf_payload([
        {"id": cid, "name": f"Codeforces Round {cid} (Div. 3)", "phase": "BEFORE", "durationSeconds": 7200, "startTimeSeconds": _ts(3)},
        {"id": cid + 1, "name": "Old round", "phase": "FINISHED", "durationSeconds": 7200, "startTimeSeconds": _ts(-3)},
    ])
    monkeypatch.setattr(adapters, "fetch_json", lambda url, **kw: payload)
    sid = _make_source(kind="codeforces", auto_publish=True)

    result = runner.run_source(sid)
    assert result["ok"] and result["new"] == 1, result
    opp = _opps_for(sid)[0]
    assert opp.status == "published" and opp.is_external
    assert opp.beginner_friendly  # Div. 3

    # Public detail shows where to register, and nothing private.
    r = client.get(f"/api/opportunities/{opp.id}")
    assert r.status_code == 200
    body = r.json()
    assert body["is_external"] is True
    assert body["external_url"] == f"https://codeforces.com/contests/{cid}"
    assert "submitted_by" not in body and "submitted_by_id" not in body and "source_id" not in body
    listed = client.get("/api/opportunities", params={"q": f"Round {cid}"}).json()["items"]
    assert [o["id"] for o in listed] == [opp.id]

    stu, _ = make_student()
    r = client.post(f"/api/opportunities/{opp.id}/register", headers=stu, json={})
    assert r.status_code == 400
    assert client.post(f"/api/opportunities/{opp.id}/save", headers=stu).status_code in (200, 201)
    assert client.get(f"/api/opportunities/{opp.id}/ics").status_code == 200

    # Second run: same contest moved by a day. No duplicate; savers are told.
    payload["result"][0]["startTimeSeconds"] = _ts(4)
    result = runner.run_source(sid)
    assert result["new"] == 0 and result["updated"] == 1
    assert len(_opps_for(sid)) == 1
    db = SessionLocal()
    try:
        assert db.query(Notification).filter(Notification.opportunity_id == opp.id, Notification.type == "update").count() == 1
    finally:
        db.close()


def test_source_without_auto_publish_goes_to_review(client, monkeypatch):
    cid = 800000 + int(uuid.uuid4().int % 99999)
    monkeypatch.setattr(adapters, "fetch_json", lambda url, **kw: _cf_payload([
        {"id": cid, "name": f"Review me {cid}", "phase": "BEFORE", "durationSeconds": 3600, "startTimeSeconds": _ts(5)},
    ]))
    sid = _make_source(kind="codeforces", auto_publish=False)
    assert runner.run_source(sid)["pending"] == 1
    opp = _opps_for(sid)[0]
    assert opp.status == "pending"
    assert client.get(f"/api/opportunities/{opp.id}").status_code == 404


def test_failed_source_records_error_and_releases_lease(monkeypatch):
    def boom(url, **kw):
        raise FetchError("The website took too long to answer.")

    monkeypatch.setattr(adapters, "fetch_json", boom)
    sid = _make_source(kind="codeforces")
    res = runner.run_source(sid)
    assert not res["ok"]
    db = SessionLocal()
    try:
        src = db.get(Source, sid)
        assert src.last_status == "error" and "too long" in src.last_message and src.lease_until is None
    finally:
        db.close()


def test_running_source_is_not_run_twice(monkeypatch):
    sid = _make_source(kind="codeforces")
    db = SessionLocal()
    try:
        db.get(Source, sid).lease_until = NOW + timedelta(minutes=5)
        db.commit()
    finally:
        db.close()
    monkeypatch.setattr(adapters, "fetch_json", lambda url, **kw: pytest.fail("should not fetch"))
    assert runner.run_source(sid)["message"] == "This source is already running."


def test_missing_api_keys_give_a_clear_message():
    sid = _make_source(kind="clist")
    res = runner.run_source(sid)
    assert not res["ok"] and "CLIST_API_KEY" in res["message"]


def test_same_event_from_two_sources_is_listed_once():
    y = NOW + timedelta(days=9)
    a, b = _make_source(kind="ical", auto_publish=True), _make_source(kind="rss", auto_publish=True)
    url = f"https://www.example.org/events/{uuid.uuid4().hex[:8]}/"
    db = SessionLocal()
    try:
        s1 = runner.store_items(db, db.get(Source, a), [Item(external_id="x1", title="Same Event", url=url, event_date=y, deadline=y)])
        s2 = runner.store_items(db, db.get(Source, b), [Item(external_id="y9", title="Same event!", url=url.replace("www.", "") + "?utm=1", event_date=y, deadline=y)])
    finally:
        db.close()
    assert s1["new"] == 1
    assert s2["new"] == 0 and s2["duplicates"] == 1


def test_unreviewed_items_leave_queue_after_deadline():
    sid = _make_source(kind="rss")
    past = NOW - timedelta(days=1)
    db = SessionLocal()
    try:
        owner = runner.system_account(db)
        opp = Opportunity(
            title="Expired pending", category="Seminar", organiser_id=owner.id, club_name="X", description="d", eligibility="All",
            venue="Online", mode="Online", deadline=past, event_date=past, status="pending",
            is_external=True, source_id=sid, external_id="old-1",
        )
        db.add(opp)
        db.commit()
        oid = opp.id
        runner.close_stale_pending(db)
        assert db.get(Opportunity, oid).status == "archived"
    finally:
        db.close()


# --------------------------------------------------------------------------- the importer account

def test_importer_account_cannot_sign_in_or_be_managed(client, admin_headers):
    db = SessionLocal()
    try:
        sys_user = runner.system_account(db)
        sys_id = sys_user.id
    finally:
        db.close()
    r = client.post("/api/auth/login", json={"email": runner.SYSTEM_EMAIL, "password": "anything-at-all"})
    assert r.status_code == 401
    overview = client.get("/api/admin/overview", params={"limit": 200}, headers=admin_headers).json()
    assert all(u["email"] != runner.SYSTEM_EMAIL for u in overview["users"])
    assert client.patch(f"/api/admin/users/{sys_id}", headers=admin_headers, json={"is_active": False}).status_code == 404
    assert client.delete(f"/api/admin/users/{sys_id}", headers=admin_headers).status_code == 404
    assert client.post(f"/api/admin/users/{sys_id}/reset-password", headers=admin_headers).status_code == 404


# --------------------------------------------------------------------------- student submissions

def _fake_page(monkeypatch, title):
    monkeypatch.setattr(runner, "check_public_url", lambda u: u)
    when = NOW + timedelta(days=12)
    monkeypatch.setattr(
        runner, "items_from_page",
        lambda url, allow_text_fallback: [Item(external_id=url, title=title, url=url, event_date=when, deadline=when, category="Hackathon")],
    )


def test_student_submission_is_reviewed_then_submitter_is_told(client, monkeypatch, make_student, admin_headers):
    title = f"Shared Hack {uuid.uuid4().hex[:6]}"
    url = f"https://example.org/{uuid.uuid4().hex[:8]}"
    _fake_page(monkeypatch, title)
    stu, stu_user = make_student()

    assert client.post("/api/opportunities/submit-link", json={"url": url}).status_code == 401
    r = client.post("/api/opportunities/submit-link", headers=stu, json={"url": url})
    assert r.status_code == 201 and r.json()["status"] == "submitted", r.text

    # Not public until reviewed.
    assert not client.get("/api/opportunities", params={"q": title}).json()["items"]
    overview = client.get("/api/admin/overview", headers=admin_headers).json()
    row = next(o for o in overview["opportunities"] if o["title"] == title)
    assert row["status"] == "pending" and row["submitted_by"]["email"] == stu_user["email"]

    # The same link again is recognised.
    again = client.post("/api/opportunities/submit-link", headers=stu, json={"url": url + "/"})
    assert again.json()["status"] == "already_submitted"

    assert client.patch(f"/api/admin/opportunities/{row['id']}", headers=admin_headers, json={"status": "published"}).status_code == 200
    public = client.get("/api/opportunities", params={"q": title}).json()["items"]
    assert len(public) == 1
    # Who shared it never reaches the public listing or detail.
    assert "submitted_by" not in public[0]
    assert "submitted_by" not in client.get(f"/api/opportunities/{row['id']}").json()
    notes = client.get("/api/notifications", headers=stu).json()
    items = notes["items"] if isinstance(notes, dict) else notes
    assert any(n["title"] == f"Now listed: {title}" for n in items)


def test_submission_of_private_address_is_refused(client, make_student):
    stu, _ = make_student()
    r = client.post("/api/opportunities/submit-link", headers=stu, json={"url": "http://127.0.0.1:8000/api"})
    assert r.status_code == 400
    r = client.post("/api/opportunities/submit-link", headers=stu, json={"url": 12345678})
    assert r.status_code in (400, 422)


def test_submissions_can_be_turned_off(client, monkeypatch, make_student, admin_headers):
    _fake_page(monkeypatch, "Off test")
    src = next(s for s in client.get("/api/admin/sources", headers=admin_headers).json()["items"] if s["kind"] == "submissions")
    client.patch(f"/api/admin/sources/{src['id']}", headers=admin_headers, json={"enabled": False})
    try:
        stu, _ = make_student()
        r = client.post("/api/opportunities/submit-link", headers=stu, json={"url": "https://example.org/off"})
        assert r.status_code == 403
    finally:
        client.patch(f"/api/admin/sources/{src['id']}", headers=admin_headers, json={"enabled": True})


def test_deleting_submitter_keeps_listing_without_name(client, monkeypatch, make_student, admin_headers):
    title = f"Orphan {uuid.uuid4().hex[:6]}"
    _fake_page(monkeypatch, title)
    stu, _ = make_student()
    assert client.post("/api/opportunities/submit-link", headers=stu, json={"url": f"https://example.org/{title}"}).status_code == 201
    r = client.request("DELETE", "/api/auth/account", headers=stu, json={"password": PASSWORD})
    assert r.status_code == 200, r.text
    row = next(o for o in client.get("/api/admin/overview", headers=admin_headers).json()["opportunities"] if o["title"] == title)
    assert row["submitted_by"] is None


# --------------------------------------------------------------------------- admin sources API

def test_sources_api_requires_admin(client, make_student):
    assert client.get("/api/admin/sources").status_code == 401
    stu, _ = make_student()
    assert client.get("/api/admin/sources", headers=stu).status_code == 403
    assert client.post("/api/admin/sources", headers=stu, json={"name": "x", "kind": "rss", "url": "https://8.8.8.8/"}).status_code == 403


def test_sources_api_validates_input(client, admin_headers):
    bad = [
        {"name": "Local", "kind": "rss", "url": "http://127.0.0.1/feed"},
        {"name": "No link", "kind": "ical", "url": ""},
    ]
    for body in bad:
        assert client.post("/api/admin/sources", headers=admin_headers, json=body).status_code == 400, body
    assert client.post("/api/admin/sources", headers=admin_headers, json={"name": "Odd", "kind": "telnet"}).status_code == 422
    assert client.post("/api/admin/sources", headers=admin_headers, json=["not", "an", "object"]).status_code == 422


def test_source_crud_and_delete_keeps_or_removes_listings(client, admin_headers, monkeypatch):
    r = client.post("/api/admin/sources", headers=admin_headers, json={"name": "Contests", "kind": "codeforces", "auto_publish": True})
    assert r.status_code == 201
    sid = r.json()["id"]
    cid = 700000 + int(uuid.uuid4().int % 99999)
    monkeypatch.setattr(adapters, "fetch_json", lambda url, **kw: _cf_payload([
        {"id": cid, "name": f"Round {cid}", "phase": "BEFORE", "durationSeconds": 3600, "startTimeSeconds": _ts(6)},
    ]))
    run = client.post(f"/api/admin/sources/{sid}/run", headers=admin_headers)
    assert run.status_code == 200 and run.json()["new"] == 1
    listed = next(s for s in client.get("/api/admin/sources", headers=admin_headers).json()["items"] if s["id"] == sid)
    assert listed["published_count"] == 1 and listed["last_status"] == "ok"
    opp_id = _opps_for(sid)[0].id

    assert client.patch(f"/api/admin/sources/{sid}", headers=admin_headers, json={"enabled": False}).json()["enabled"] is False
    r = client.delete(f"/api/admin/sources/{sid}", params={"remove_listings": True}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["listings_removed"] == 1
    assert client.get(f"/api/opportunities/{opp_id}").status_code == 404


def test_submissions_source_cannot_be_run_or_deleted(client, admin_headers):
    src = next(s for s in client.get("/api/admin/sources", headers=admin_headers).json()["items"] if s["kind"] == "submissions")
    assert client.post(f"/api/admin/sources/{src['id']}/run", headers=admin_headers).status_code == 400
    assert client.delete(f"/api/admin/sources/{src['id']}", headers=admin_headers).status_code == 400


def test_news_feed_keeps_only_posts_that_invite_participation(monkeypatch):
    feed = """<rss><channel>
      <item><title>New model is now available</title><link>https://ex.org/a</link><guid>a</guid><description>Faster.</description></item>
      <item><title>Join our winter hackathon</title><link>https://ex.org/b</link><guid>b</guid><description>Build things.</description></item>
    </channel></rss>"""
    monkeypatch.setattr(adapters, "fetch", lambda url, **kw: (url, "application/rss+xml", feed))
    items = adapters.rss(Source(name="Blog", kind="rss", url="https://ex.org/feed", category=""))
    assert [i.title for i in items] == ["Join our winter hackathon"]
    assert items[0].dates_guessed and items[0].category == "Hackathon"


def test_deleting_source_drops_its_review_queue(client, admin_headers, monkeypatch):
    sid = _make_source(kind="codeforces", auto_publish=False)
    cid = 600000 + int(uuid.uuid4().int % 99999)
    monkeypatch.setattr(adapters, "fetch_json", lambda url, **kw: _cf_payload([
        {"id": cid, "name": f"Queued {cid}", "phase": "BEFORE", "durationSeconds": 3600, "startTimeSeconds": _ts(6)},
    ]))
    runner.run_source(sid)
    opp_id = _opps_for(sid)[0].id
    r = client.delete(f"/api/admin/sources/{sid}", headers=admin_headers)
    assert r.status_code == 200 and r.json()["listings_removed"] == 1
    db = SessionLocal()
    try:
        assert db.get(Opportunity, opp_id).status == "removed"
    finally:
        db.close()


def test_items_without_category_get_one_from_their_text():
    sid = _make_source(kind="webpage")
    when = NOW + timedelta(days=8)
    db = SessionLocal()
    try:
        runner.store_items(db, db.get(Source, sid), [
            Item(external_id=f"m-{uuid.uuid4().hex[:6]}", title="MongoDB user group meetup", event_date=when, deadline=when),
            Item(external_id=f"h-{uuid.uuid4().hex[:6]}", title="Winter Hackathon 48h", event_date=when, deadline=when),
        ])
    finally:
        db.close()
    assert [o.category for o in _opps_for(sid)] == ["Seminar", "Hackathon"]


def test_kaggle_falls_back_to_bearer_token(monkeypatch):
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "KAGGLE_USERNAME", "someone")
    monkeypatch.setattr(s, "KAGGLE_KEY", "token-value")
    deadline = (NOW + timedelta(days=20)).isoformat()
    calls = []

    def fake(url, **kw):
        calls.append(kw)
        if "auth" in kw:
            raise FetchError("The website answered with error 401.")
        assert kw["headers"]["Authorization"] == "Bearer token-value"
        return [{"id": 1, "ref": "comp-x", "title": "Comp X", "deadline": deadline, "category": "Playground"}]

    monkeypatch.setattr(adapters, "fetch_json", fake)
    items = adapters.kaggle(Source(name="Kaggle", kind="kaggle", url=""))
    assert [i.title for i in items] == ["Comp X"] and len(calls) == 2
    assert items[0].url == "https://www.kaggle.com/competitions/comp-x"


def test_days_left_counts_calendar_days_in_india_time():
    from app.ai_engine import IST, days_until

    now_ist = datetime.now(IST)
    tomorrow_late = (now_ist + timedelta(days=1)).replace(hour=23, minute=0)
    tomorrow_early = (now_ist + timedelta(days=1)).replace(hour=0, minute=30)
    today_late = now_ist.replace(hour=23, minute=59)
    assert days_until(tomorrow_late) == 1
    assert days_until(tomorrow_early) == 1
    assert days_until(today_late) == 0
    assert days_until(now_ist + timedelta(days=7)) == 7
