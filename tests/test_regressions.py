"""Regression tests for bugs found while testing the deployed site."""

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from app import ai_engine
from app.ai_engine import days_until, format_ist, urgency_badge
from app.database import SessionLocal
from app.models import Opportunity, Source


def _set_opp(opp_id: int, **fields):
    db = SessionLocal()
    try:
        db.query(Opportunity).filter(Opportunity.id == opp_id).update(fields)
        db.commit()
    finally:
        db.close()


def _close(opp_id: int, **ago):
    past = datetime.now(timezone.utc) - timedelta(**(ago or {"days": 5}))
    _set_opp(opp_id, deadline=past, event_date=past)


# --- Closed events were shown as "closes today" and suggested by the assistant -------------

def test_passed_deadline_is_never_closing_today():
    now = datetime.now(timezone.utc)
    assert days_until(now - timedelta(minutes=1)) < 0  # closed earlier today
    assert days_until(now - timedelta(days=5)) == -5
    assert urgency_badge(now - timedelta(minutes=1)) == "Registration closed"
    assert days_until(now + timedelta(seconds=30)) >= 0


def test_assistant_and_recommendations_skip_closed_events(client, make_opportunity):
    word = "Zymurgy"
    closed, _ = make_opportunity(title=f"{word} closed contest")
    live, _ = make_opportunity(title=f"{word} live contest", deadline=(datetime.now(timezone.utc) + timedelta(days=2)).isoformat())
    _close(closed["id"])
    for message in (f"Tell me about {word}", f"Which {word} deadlines are closing soon?"):
        ids = [o["id"] for o in client.post("/api/ai/chat", json={"message": message}).json()["opportunities"]]
        assert closed["id"] not in ids
    ids = [o["id"] for o in client.post("/api/ai/chat", json={"message": word}).json()["opportunities"]]
    assert live["id"] in ids
    recs = client.get("/api/ai/recommendations").json()["items"]
    assert closed["id"] not in [o["id"] for o in recs]


def test_assistant_can_still_explain_the_closed_event_being_viewed(client, make_opportunity):
    opp, _ = make_opportunity()
    _close(opp["id"])
    r = client.post("/api/ai/chat", json={
        "message": "Explain the eligibility requirements of this opportunity.", "opportunity_id": opp["id"],
    }).json()
    assert [o["id"] for o in r["opportunities"]] == [opp["id"]]
    assert "Registration closed" in r["reply"]
    assert not any("Register before" in s for s in r["next_steps"])


def test_gemini_context_has_no_closed_events_and_uses_india_time(client, make_opportunity, monkeypatch):
    closed, _ = make_opportunity(title="Closed for Gemini")
    _close(closed["id"])
    live, _ = make_opportunity(title="Xylograph live event")
    deadline = datetime.now(timezone.utc) + timedelta(days=3)
    _set_opp(live["id"], deadline=deadline, event_date=deadline)
    seen = {}

    def fake(client, primary_model, contents, **kw):
        seen["contents"] = contents
        return {"reply": "ok", "opportunity_ids": [closed["id"], live["id"]]}, "fake"

    monkeypatch.setattr(ai_engine, "_get_gemini_client", lambda *a: (object(), "fake"))
    monkeypatch.setattr(ai_engine, "_gemini_generate_json", fake)
    r = client.post("/api/ai/chat", json={"message": "Xylograph"}).json()
    assert [o["id"] for o in r["opportunities"]] == [live["id"]]
    assert "Closed for Gemini" not in seen["contents"]
    assert format_ist(deadline, True) in seen["contents"] and "+00:00" not in seen["contents"]


def test_saved_closed_event_reports_closed(client, make_opportunity, make_student):
    opp, _ = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/save", headers=stu)
    _close(opp["id"])
    saved = client.get("/api/student/dashboard", headers=stu).json()["saved"][0]
    assert saved["days_left"] < 0 and saved["registration_open"] is False
    assert saved["urgency_label"] == "Registration closed"


# --- Simultaneous registrations overbooked an event -----------------------------------------

def test_simultaneous_registrations_cannot_overbook(client, make_opportunity, make_student):
    _, org = make_opportunity()
    # The sign-up limit is 5 per window, so stay under it.
    students = [make_student()[0] for _ in range(3)]
    for _ in range(8):
        opp, _ = make_opportunity(org, max_participants=1)
        with ThreadPoolExecutor(len(students)) as pool:
            codes = list(pool.map(
                lambda h: client.post(f"/api/opportunities/{opp['id']}/register", headers=h, json={}).status_code, students
            ))
        assert sorted(codes) == [200, 409, 409]


def test_same_student_registering_twice_at_once(client, make_opportunity, make_student):
    _, org = make_opportunity()
    stu, _ = make_student()
    for _ in range(5):
        opp, _ = make_opportunity(org)
        with ThreadPoolExecutor(3) as pool:
            codes = list(pool.map(
                lambda _: client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={}).status_code, range(3)
            ))
        assert codes == [200, 200, 200]
        assert client.get(f"/api/opportunities/{opp['id']}").json()["registrations_count"] == 1


# --- Start times and wording for outside listings --------------------------------------------

def _external(client, make_opportunity, kind, **fields):
    opp, _ = make_opportunity()
    db = SessionLocal()
    try:
        src = Source(name=f"Test {kind}", kind=kind, url="", enabled=False)
        db.add(src)
        db.commit()
        src_id = src.id
    finally:
        db.close()
    _set_opp(opp["id"], is_external=True, source_id=src_id, external_id=str(opp["id"]),
             external_url="https://example.com/x", **fields)
    return client.get(f"/api/opportunities/{opp['id']}").json()


def test_time_is_shown_only_when_the_source_gives_one(client, make_opportunity):
    club, _ = make_opportunity()
    assert club["time_known"] is True
    assert _external(client, make_opportunity, "codeforces")["time_known"] is True
    assert _external(client, make_opportunity, "rss")["time_known"] is False
    assert format_ist(datetime(2027, 1, 5, 14, 35, tzinfo=timezone.utc), True) == "05 Jan 2027, 08:05 PM IST"


def test_outside_contest_is_not_called_a_featured_campus_event(client, make_opportunity):
    data = _external(client, make_opportunity, "codeforces", mode="Online", venue="Online (codeforces.com)", beginner_friendly=False)
    assert not any("Featured" in r or "campus" in r for r in data["match_reasons"])
    steps = " ".join(data["prep_roadmap"]["steps"])
    assert "arrive" not in steps and "laptop" not in steps


# --- Reviews before the event -----------------------------------------------------------------

def test_cannot_review_before_the_event_starts(client, make_opportunity, make_student):
    opp, _ = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    url = f"/api/opportunities/{opp['id']}"
    assert client.get(url, headers=stu).json()["event_started"] is False
    r = client.post(f"{url}/feedback", headers=stu, json={"rating": 1, "comment": "too early"})
    assert r.status_code == 400 and "started" in r.json()["detail"]
    _close(opp["id"], hours=1)
    assert client.get(url, headers=stu).json()["event_started"] is True
    assert client.post(f"{url}/feedback", headers=stu, json={"rating": 5, "comment": "went well"}).status_code == 201


# --- CSV export ---------------------------------------------------------------------------------

def test_csv_blank_fields_stay_blank(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    text = client.get(f"/api/opportunities/{opp['id']}/registrations?format=csv", headers=org).text
    row = next(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    assert row["usn"] == row["team_name"] == row["notes"] == ""


# --- Impossible ids -------------------------------------------------------------------------------

@pytest.mark.parametrize("bad_id", ["99999999999999999999", "2147483648", "0", "abc"])
def test_impossible_ids_are_404(client, make_student, admin_headers, bad_id):
    stu, _ = make_student()
    base = f"/api/opportunities/{bad_id}"
    calls = [
        ("GET", base, stu), ("GET", f"{base}/ics", stu), ("POST", f"{base}/save", stu), ("DELETE", f"{base}/save", stu),
        ("DELETE", f"{base}/register", stu), ("GET", f"{base}/discussions/summary", stu),
        ("GET", f"{base}/registrations", admin_headers), ("DELETE", f"/api/admin/users/{bad_id}", admin_headers),
        ("POST", f"/api/admin/sources/{bad_id}/run", admin_headers),
        ("POST", f"/api/student/notifications/{bad_id}/read", stu),
    ]
    for method, url, headers in calls:
        assert client.request(method, url, headers=headers).status_code == 404, (method, url)


def test_oversized_ids_in_bodies_are_422(client, make_opportunity, make_student):
    opp, _ = make_opportunity()
    stu, _ = make_student()
    big = 10**20
    assert client.post("/api/ai/chat", json={"message": "hi there", "opportunity_id": big}).status_code == 422
    r = client.post(f"/api/opportunities/{opp['id']}/discussions", headers=stu, json={"message": "hello", "parent_id": big})
    assert r.status_code == 422
