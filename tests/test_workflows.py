"""State x action tests for opportunities, registrations, moderation and account lifecycle."""

from datetime import datetime, timedelta, timezone

import pytest

from app.database import SessionLocal
from app.models import EventDiscussion, Notification, Opportunity, User
from tests.conftest import PASSWORD, opp_payload


def _set_opp(opp_id: int, **fields):
    db = SessionLocal()
    try:
        db.query(Opportunity).filter(Opportunity.id == opp_id).update(fields)
        db.commit()
    finally:
        db.close()


# --- Finding 6: organisers could feature themselves / override admin -----------------------

def test_organiser_cannot_feature_own_event(client, make_opportunity):
    opp, org = make_opportunity()
    r = client.post("/api/opportunities", headers=org, json=opp_payload(featured=True))
    assert r.json()["featured"] is False
    r = client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"featured": True})
    assert r.status_code == 200 and r.json()["featured"] is False


def test_organiser_cannot_undo_admin_takedown(client, make_opportunity, admin_headers):
    opp, org = make_opportunity()
    client.patch(f"/api/admin/opportunities/{opp['id']}", headers=admin_headers, json={"status": "removed"})
    r = client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"status": "published"})
    assert r.status_code == 403
    r = client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"title": "Sneaky rename"})
    assert r.status_code == 403


def test_organiser_can_close_and_reopen(client, make_opportunity):
    opp, org = make_opportunity()
    assert client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"status": "archived"}).json()["status"] == "archived"
    assert client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"status": "published"}).json()["status"] == "published"
    assert client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"status": "removed"}).status_code == 422


def test_admin_status_is_validated(client, make_opportunity, admin_headers):
    opp, _ = make_opportunity()
    assert client.patch(f"/api/admin/opportunities/{opp['id']}", headers=admin_headers, json={"status": "banana"}).status_code == 422


def test_unapproved_organiser_cannot_publish_or_edit(client, make_organiser, make_opportunity, admin_headers):
    pending, _ = make_organiser(approved=False)
    assert client.post("/api/opportunities", headers=pending, json=opp_payload()).status_code == 403

    opp, org = make_opportunity()
    org_id = client.get("/api/auth/me", headers=org).json()["id"]
    client.patch(f"/api/admin/users/{org_id}", headers=admin_headers, json={"is_approved": False})
    assert client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"title": "Still mine"}).status_code == 403
    # ...and its events leave the public feed while unapproved.
    ids = [o["id"] for o in client.get("/api/opportunities").json()["items"]]
    assert opp["id"] not in ids


# --- Finding 7: archived/removed events were readable by anyone ----------------------------

@pytest.mark.parametrize("status", ["archived", "removed", "pending"])
def test_non_published_event_hidden_from_public(client, make_opportunity, make_student, status):
    opp, org = make_opportunity()
    _set_opp(opp["id"], status=status)
    stu, _ = make_student()
    assert client.get(f"/api/opportunities/{opp['id']}").status_code == 404
    assert client.get(f"/api/opportunities/{opp['id']}", headers=stu).status_code == 404
    assert client.get(f"/api/opportunities/{opp['id']}/ics").status_code == 404
    assert client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={}).status_code == 404
    assert client.post(f"/api/opportunities/{opp['id']}/discussions", headers=stu, json={"message": "hello"}).status_code == 404
    assert client.get(f"/api/opportunities/{opp['id']}", headers=org).status_code == 200


# --- Finding 8: deactivated club's events stayed public ------------------------------------

def test_deactivated_organiser_events_hidden(client, make_opportunity, admin_headers):
    opp, org = make_opportunity()
    org_id = client.get("/api/auth/me", headers=org).json()["id"]
    client.patch(f"/api/admin/users/{org_id}", headers=admin_headers, json={"is_active": False})
    assert opp["id"] not in [o["id"] for o in client.get("/api/opportunities").json()["items"]]
    assert client.get(f"/api/opportunities/{opp['id']}").status_code == 404
    client.patch(f"/api/admin/users/{org_id}", headers=admin_headers, json={"is_active": True})
    assert client.get(f"/api/opportunities/{opp['id']}").status_code == 200


# --- Finding 9: registration ignored deadline, capacity and eligibility --------------------

def test_registration_closed_after_deadline(client, make_opportunity, make_student):
    opp, _ = make_opportunity()
    _set_opp(opp["id"], deadline=datetime.now(timezone.utc) - timedelta(hours=1))
    stu, _ = make_student()
    r = client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    assert r.status_code == 400 and "closed" in r.json()["detail"]


def test_registration_capacity(client, make_opportunity, make_student):
    opp, org = make_opportunity(max_participants=1)
    s1, _ = make_student()
    s2, _ = make_student()
    assert client.post(f"/api/opportunities/{opp['id']}/register", headers=s1, json={}).json()["registered"]
    assert client.post(f"/api/opportunities/{opp['id']}/register", headers=s2, json={}).status_code == 409
    # A cancellation frees the seat.
    client.delete(f"/api/opportunities/{opp['id']}/register", headers=s1)
    assert client.post(f"/api/opportunities/{opp['id']}/register", headers=s2, json={}).status_code == 200
    # Capacity cannot drop below current registrations.
    _set_opp(opp["id"], max_participants=5)
    client.post(f"/api/opportunities/{opp['id']}/register", headers=s1, json={})
    assert client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"max_participants": 1}).status_code == 400


def test_registration_respects_eligible_years(client, make_opportunity, make_student):
    opp, _ = make_opportunity(eligible_years=[3, 4])
    first_year, _ = make_student(year=1)
    third_year, _ = make_student(year=3)
    assert client.post(f"/api/opportunities/{opp['id']}/register", headers=first_year, json={}).status_code == 400
    assert client.post(f"/api/opportunities/{opp['id']}/register", headers=third_year, json={}).status_code == 200


def test_event_date_must_follow_deadline(client, make_organiser, make_opportunity):
    org, _ = make_organiser()
    now = datetime.now(timezone.utc)
    bad = opp_payload(deadline=(now + timedelta(days=5)).isoformat(), event_date=(now + timedelta(days=1)).isoformat())
    assert client.post("/api/opportunities", headers=org, json=bad).status_code == 422
    past = opp_payload(deadline=(now - timedelta(days=1)).isoformat(), event_date=(now + timedelta(days=1)).isoformat())
    assert client.post("/api/opportunities", headers=org, json=past).status_code == 400
    opp, org2 = make_opportunity()
    r = client.patch(f"/api/opportunities/{opp['id']}", headers=org2, json={"event_date": (now + timedelta(days=1)).isoformat()})
    assert r.status_code == 400


def test_closed_events_leave_discovery(client, make_opportunity):
    opp, _ = make_opportunity()
    _set_opp(opp["id"], deadline=datetime.now(timezone.utc) - timedelta(days=1))
    ids = [o["id"] for o in client.get("/api/opportunities").json()["items"]]
    assert opp["id"] not in ids
    ids = [o["id"] for o in client.get("/api/opportunities?include_closed=true").json()["items"]]
    assert opp["id"] in ids


def test_list_is_paginated(client):
    r = client.get("/api/opportunities?limit=2&offset=0").json()
    assert len(r["items"]) <= 2 and r["total"] >= len(r["items"])
    assert client.get("/api/opportunities?limit=1000").status_code == 422


# --- Finding 10: discussion replies could point anywhere -----------------------------------

def test_discussion_parent_must_exist_in_same_event(client, make_opportunity, make_student):
    a, _ = make_opportunity()
    b, _ = make_opportunity()
    stu, _ = make_student()
    root_b = client.post(f"/api/opportunities/{b['id']}/discussions", headers=stu, json={"message": "Root in B"}).json()
    assert client.post(f"/api/opportunities/{a['id']}/discussions", headers=stu, json={"message": "hi there", "parent_id": 999999}).status_code == 400
    assert client.post(f"/api/opportunities/{a['id']}/discussions", headers=stu, json={"message": "hi there", "parent_id": root_b["id"]}).status_code == 400
    assert client.post(f"/api/opportunities/{b['id']}/discussions", headers=stu, json={"message": "reply ok", "parent_id": root_b["id"]}).status_code == 201


def test_discussion_delete_permissions_and_cascade(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    author, _ = make_student()
    other, _ = make_student()
    root = client.post(f"/api/opportunities/{opp['id']}/discussions", headers=author, json={"message": "Question?"}).json()
    reply = client.post(f"/api/opportunities/{opp['id']}/discussions", headers=other, json={"message": "Answer", "parent_id": root["id"]}).json()
    assert client.delete(f"/api/opportunities/{opp['id']}/discussions/{root['id']}", headers=other).status_code == 403
    # The event's organiser can moderate; the reply goes with its parent.
    r = client.delete(f"/api/opportunities/{opp['id']}/discussions/{root['id']}", headers=org)
    assert r.status_code == 200 and r.json()["count"] == 2
    db = SessionLocal()
    try:
        assert db.query(EventDiscussion).filter(EventDiscussion.id == reply["id"]).first() is None
    finally:
        db.close()


def test_new_question_notifies_organiser(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/discussions", headers=stu, json={"message": "Is there parking?"})
    notes = client.get("/api/notifications", headers=org).json()
    assert notes["unread"] >= 1
    assert any("parking" in n["message"] for n in notes["items"])


# --- Finding 11: anyone could rate an event they never joined -----------------------------

def test_feedback_requires_registration(client, make_opportunity, make_student, make_organiser):
    opp, _ = make_opportunity()
    stu, _ = make_student()
    assert client.post(f"/api/opportunities/{opp['id']}/feedback", headers=stu, json={"rating": 1, "comment": "never went"}).status_code == 403
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    _set_opp(opp["id"], event_date=datetime.now(timezone.utc) - timedelta(hours=1))
    assert client.post(f"/api/opportunities/{opp['id']}/feedback", headers=stu, json={"rating": 5, "comment": "great"}).status_code == 201
    # Posting again updates the same review instead of adding another.
    client.post(f"/api/opportunities/{opp['id']}/feedback", headers=stu, json={"rating": 4, "comment": "good"})
    detail = client.get(f"/api/opportunities/{opp['id']}", headers=stu).json()
    assert len(detail["feedbacks"]) == 1 and detail["feedbacks"][0]["rating"] == 4
    assert detail["feedbacks"][0]["can_delete"] is True


def test_organiser_cannot_delete_reviews_of_own_event(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    _set_opp(opp["id"], event_date=datetime.now(timezone.utc) - timedelta(hours=1))
    fb = client.post(f"/api/opportunities/{opp['id']}/feedback", headers=stu, json={"rating": 1, "comment": "poorly run"}).json()
    assert client.delete(f"/api/opportunities/{opp['id']}/feedback/{fb['id']}", headers=org).status_code == 403


def test_teammate_post_one_per_student(client, make_opportunity, make_student):
    opp, _ = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/teammates", headers=stu, json={"message": "first post here"})
    client.post(f"/api/opportunities/{opp['id']}/teammates", headers=stu, json={"message": "updated post"})
    posts = client.get(f"/api/opportunities/{opp['id']}").json()["teammate_posts"]
    assert len(posts) == 1 and posts[0]["message"] == "updated post"
    assert client.delete(f"/api/opportunities/{opp['id']}/teammates/{posts[0]['id']}", headers=stu).status_code == 200


# --- Notifications cascade -------------------------------------------------------------------

def test_registrants_notified_of_changes_and_cancellation(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"venue": "New Hall"})
    titles = [n["title"] for n in client.get("/api/notifications", headers=stu).json()["items"]]
    assert any(t.startswith("Updated:") for t in titles)

    assert client.delete(f"/api/opportunities/{opp['id']}", headers=org).status_code == 200
    notes = client.get("/api/notifications", headers=stu).json()["items"]
    assert any(n["title"].startswith("Cancelled:") for n in notes)
    # No notification points at the deleted event any more.
    assert all(n["opportunity_id"] != opp["id"] for n in notes)


def test_organiser_approval_notifies(client, make_organiser, admin_headers):
    org, user = make_organiser(approved=False)
    client.patch(f"/api/admin/users/{user['id']}", headers=admin_headers, json={"is_approved": True})
    assert any(n["title"] == "Club approved" for n in client.get("/api/notifications", headers=org).json()["items"])


# --- Account lifecycle ------------------------------------------------------------------------

def test_student_can_delete_account_with_password(client, make_opportunity, make_student):
    opp, _ = make_opportunity()
    stu, user = make_student()
    other, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    root = client.post(f"/api/opportunities/{opp['id']}/discussions", headers=stu, json={"message": "mine"}).json()
    reply = client.post(f"/api/opportunities/{opp['id']}/discussions", headers=other, json={"message": "theirs", "parent_id": root["id"]}).json()

    assert client.request("DELETE", "/api/auth/account", headers=stu, json={"password": "wrong"}).status_code == 400
    assert client.request("DELETE", "/api/auth/account", headers=stu, json={"password": PASSWORD}).status_code == 200
    assert client.get("/api/auth/me", headers=stu).status_code == 401

    detail = client.get(f"/api/opportunities/{opp['id']}").json()
    assert detail["registrations_count"] == 0
    kept = [d for d in detail["discussions"] if d["id"] == reply["id"]]
    assert kept and kept[0]["parent_id"] is None  # other people's replies survive, detached


def test_organiser_account_deletion_removes_events(client, make_opportunity):
    opp, org = make_opportunity()
    assert client.request("DELETE", "/api/auth/account", headers=org, json={"password": PASSWORD}).status_code == 200
    assert client.get(f"/api/opportunities/{opp['id']}").status_code == 404


def test_last_admin_cannot_be_disabled(client, admin_headers):
    me = client.get("/api/auth/me", headers=admin_headers).json()
    assert client.patch(f"/api/admin/users/{me['id']}", headers=admin_headers, json={"is_active": False}).status_code == 400
    assert client.request("DELETE", "/api/auth/account", headers=admin_headers, json={"password": "Admin@123"}).status_code == 400
    assert client.delete(f"/api/admin/users/{me['id']}", headers=admin_headers).status_code == 400


def test_admin_user_search_and_paging(client, admin_headers, make_organiser):
    _, org_user = make_organiser(approved=False)
    r = client.get(f"/api/admin/overview?q={org_user['email']}", headers=admin_headers).json()
    assert r["users_total"] == 1 and r["users"][0]["id"] == org_user["id"]
    r = client.get("/api/admin/overview?role=organiser&limit=1", headers=admin_headers).json()
    assert len(r["users"]) == 1 and r["users_total"] >= 1
    # Pending clubs come first.
    assert r["users"][0]["is_approved"] is False


def test_club_rename_updates_event_cards(client, make_opportunity):
    opp, org = make_opportunity()
    client.patch("/api/auth/profile", headers=org, json={"club_name": "Renamed Club"})
    assert client.get(f"/api/opportunities/{opp['id']}").json()["club_name"] == "Renamed Club"


# --- Exports ------------------------------------------------------------------------------------

def test_participants_csv_neutralises_formulas(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={"team_name": "=HYPERLINK(\"http://x\")"})
    r = client.get(f"/api/opportunities/{opp['id']}/registrations?format=csv", headers=org)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "'=HYPERLINK" in r.text


def test_ics_is_escaped_and_uses_event_date(client, make_opportunity):
    opp, _ = make_opportunity(title="Hack; Night, v2", venue="Hall A\nBLOCK B")
    body = client.get(f"/api/opportunities/{opp['id']}/ics").text
    assert "SUMMARY:Hack\\; Night\\, v2" in body
    assert "\nBLOCK B" not in body
    assert body.count("BEGIN:VEVENT") == 2
    assert all(len(line.encode()) <= 75 for line in body.split("\r\n"))


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["database"] is True


def test_resaving_same_minute_is_not_a_date_change(client, make_opportunity, make_student):
    """The edit form sends dates without seconds; that must not notify students of a 'change'."""
    opp, org = make_opportunity()
    stu, _ = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    detail = client.get(f"/api/opportunities/{opp['id']}", headers=org).json()
    trimmed = {k: datetime.fromisoformat(detail[k]).replace(second=0, microsecond=0).isoformat() for k in ("deadline", "event_date")}
    client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={**trimmed, "venue": "Hall Z"})
    msg = next(n["message"] for n in client.get("/api/notifications", headers=stu).json()["items"] if n["title"].startswith("Updated:"))
    assert "venue" in msg and "deadline" not in msg and "event date" not in msg
