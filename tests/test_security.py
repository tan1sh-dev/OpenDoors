"""Regression tests for the security review findings. One test (at least) per finding."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.config import ConfigError, Settings
from app.database import SessionLocal
from app.models import Opportunity
from tests.conftest import PASSWORD, auth, login, opp_payload

PUBLIC_DEV_SECRET = "open-doors-rvce-dtl-sdg4-dev-secret-change-in-prod"


# --- Finding 1: guests shared one chat history ------------------------------------------

def test_guest_chat_histories_are_isolated(client):
    guest_a = "g" + uuid.uuid4().hex
    guest_b = "g" + uuid.uuid4().hex
    r = client.post("/api/ai/chat", json={"message": "my phone is 9876543210, hackathons?", "session_id": guest_a})
    assert r.status_code == 200

    own = client.get(f"/api/ai/history?session_id={guest_a}").json()["messages"]
    assert any("9876543210" in m["content"] for m in own)
    other = client.get(f"/api/ai/history?session_id={guest_b}").json()["messages"]
    assert other == []


@pytest.mark.parametrize("weak_id", ["default", "rvce-main", "abc"])
def test_guessable_guest_session_ids_store_nothing(client, weak_id):
    r = client.post("/api/ai/chat", json={"message": "secret 5550001 any workshops?", "session_id": weak_id})
    assert r.status_code == 200
    assert client.get(f"/api/ai/history?session_id={weak_id}").json()["messages"] == []


def test_signed_in_chat_history_is_per_account(client, make_student):
    h1, _ = make_student()
    h2, _ = make_student()
    client.post("/api/ai/chat", headers=h1, json={"message": "private note 4242 python events", "session_id": "main"})
    assert any("4242" in m["content"] for m in client.get("/api/ai/history?session_id=main", headers=h1).json()["messages"])
    assert client.get("/api/ai/history?session_id=main", headers=h2).json()["messages"] == []


# --- Finding 2: demo credentials (including admin) were public ---------------------------

def test_demo_accounts_hidden_outside_demo_mode(client, settings, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    data = client.get("/api/auth/demo-accounts").json()
    assert data["admin"] == [] and data["students"] == [] and data["organisers"] == []
    assert "Admin@123" not in json.dumps(data)


def test_demo_accounts_disabled_when_demo_mode_off(client):
    from app.database import SessionLocal
    from app.models import User
    from app.seed import disable_demo_accounts

    db = SessionLocal()
    try:
        n = disable_demo_accounts(db)
        assert n >= 1
        assert client.post("/api/auth/login", json={"email": "aarav.cs26@rvce.edu.in", "password": "Student@123"}).status_code == 403
    finally:
        # Restore for the other tests, which use the demo admin.
        db.query(User).update({"is_active": True})
        db.commit()
        db.close()


def test_bootstrap_admin_rejects_weak_password_and_demo_email():
    from app.database import SessionLocal
    from app.seed import bootstrap_admin

    db = SessionLocal()
    try:
        with pytest.raises(ValueError):
            bootstrap_admin(db, f"boss-{uuid.uuid4().hex[:6]}@example.edu", "short", "Boss")
        assert bootstrap_admin(db, f"boss-{uuid.uuid4().hex[:6]}@example.edu", "StrongPass9", "Boss") is True
    finally:
        db.close()


# --- Finding 3: tokens could be forged with the committed default secret ------------------

def test_production_requires_strong_secret(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.delenv("ENABLE_API_DOCS", raising=False)
    monkeypatch.setenv("SECRET_KEY", PUBLIC_DEV_SECRET)
    with pytest.raises(ConfigError):
        Settings()
    monkeypatch.setenv("SECRET_KEY", "too-short")
    with pytest.raises(ConfigError):
        Settings()
    monkeypatch.setenv("SECRET_KEY", "x" * 48)
    s = Settings()
    assert s.IS_PRODUCTION and s.DEMO_MODE is False and s.ENABLE_API_DOCS is False


def test_public_default_secret_is_never_used(settings):
    assert settings.SECRET_KEY != PUBLIC_DEV_SECRET
    assert len(settings.SECRET_KEY) >= 32


def test_token_forged_with_public_secret_is_rejected(client, admin_headers):
    admin_id = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    forged = jwt.encode(
        {"sub": str(admin_id), "iat": int(datetime.now(timezone.utc).timestamp()),
         "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        PUBLIC_DEV_SECRET,
        algorithm="HS256",
    )
    assert client.get("/api/admin/overview", headers=auth(forged)).status_code == 401


# --- Finding 4: stored XSS through javascript: registration links -------------------------

@pytest.mark.parametrize("link", ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,<script>x</script>", "vbscript:x", "//evil.example"])
def test_non_http_links_rejected(client, make_organiser, link):
    org, _ = make_organiser()
    r = client.post("/api/opportunities", headers=org, json=opp_payload(registration_link=link))
    assert r.status_code == 422


def test_non_http_link_rejected_on_update(client, make_opportunity):
    opp, org = make_opportunity()
    r = client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"registration_link": "javascript:alert(1)"})
    assert r.status_code == 422
    ok = client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"registration_link": "https://rvce.edu.in/x"})
    assert ok.status_code == 200 and ok.json()["registration_link"] == "https://rvce.edu.in/x"


def test_parsed_notice_drops_script_links(client, make_organiser):
    org, _ = make_organiser()
    r = client.post("/api/ai/parse-notice", headers=org, json={"raw_text": "Big Hackathon! Venue: IEM. Register javascript:alert(1)"})
    assert r.status_code == 200
    assert not r.json()["registration_link"].lower().startswith("javascript")


# --- Finding 5: anyone could spend the Gemini quota via /test-key -------------------------

def test_gemini_key_test_requires_admin(client, make_student, admin_headers):
    assert client.post("/api/ai/test-key", json={}).status_code == 401
    stu, _ = make_student()
    assert client.post("/api/ai/test-key", headers=stu, json={}).status_code == 403
    assert client.post("/api/ai/test-key", headers=admin_headers, json={}).status_code == 200


# --- Data exits: nothing private leaves through public endpoints ---------------------------

def _start_event(opp_id: int):
    db = SessionLocal()
    try:
        db.query(Opportunity).filter(Opportunity.id == opp_id).update(
            {"event_date": datetime.now(timezone.utc) - timedelta(hours=1)}
        )
        db.commit()
    finally:
        db.close()


def test_public_endpoints_never_leak_private_fields(client, make_opportunity, make_student):
    opp, org = make_opportunity()
    stu, stu_user = make_student()
    client.post(f"/api/opportunities/{opp['id']}/register", headers=stu, json={})
    _start_event(opp["id"])
    assert client.post(f"/api/opportunities/{opp['id']}/feedback", headers=stu, json={"rating": 4, "comment": "Nice event"}).status_code == 201
    client.post(f"/api/opportunities/{opp['id']}/discussions", headers=stu, json={"message": "A question?"})
    client.post(f"/api/opportunities/{opp['id']}/teammates", headers=stu, json={"message": "Looking for a team"})

    for path in ["/api/opportunities", f"/api/opportunities/{opp['id']}", "/api/opportunities/stats",
                 "/api/ai/recommendations", f"/api/opportunities/{opp['id']}/discussions/summary"]:
        body = client.get(path).text
        assert "password_hash" not in body
        assert stu_user["email"] not in body, path
        assert '"user_id"' not in body, path


def test_participant_list_is_owner_only(client, make_opportunity, make_organiser, make_student):
    opp, owner = make_opportunity()
    other_org, _ = make_organiser()
    stu, _ = make_student()
    path = f"/api/opportunities/{opp['id']}/registrations"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=stu).status_code == 403
    assert client.get(path, headers=other_org).status_code == 403
    assert client.get(path, headers=owner).status_code == 200


# --- Auth hardening --------------------------------------------------------------------------

def test_password_change_revokes_old_tokens(client, make_student):
    old_headers, user = make_student()
    import time
    time.sleep(1.1)  # token iat has one-second resolution
    r = client.post("/api/auth/change-password", headers=old_headers,
                    json={"current_password": PASSWORD, "new_password": "NewerPass456"})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=old_headers).status_code == 401
    assert client.get("/api/auth/me", headers=auth(r.json()["access_token"])).status_code == 200
    assert client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD}).status_code == 401


def test_change_password_requires_current_password(client, make_student):
    h, _ = make_student()
    r = client.post("/api/auth/change-password", headers=h, json={"current_password": "wrong", "new_password": "NewerPass456"})
    assert r.status_code == 400


def test_admin_reset_password(client, make_student, admin_headers):
    h, user = make_student()
    import time
    time.sleep(1.1)
    r = client.post(f"/api/admin/users/{user['id']}/reset-password", headers=admin_headers)
    assert r.status_code == 200
    temp = r.json()["temporary_password"]
    assert client.get("/api/auth/me", headers=h).status_code == 401
    login(client, user["email"], temp)


def test_deactivated_user_token_rejected(client, make_student, admin_headers):
    h, user = make_student()
    client.patch(f"/api/admin/users/{user['id']}", headers=admin_headers, json={"is_active": False})
    assert client.get("/api/auth/me", headers=h).status_code == 401


@pytest.mark.parametrize("body,field", [
    ({"email": "not-an-email"}, "email"),
    ({"password": "short1A"}, "password"),
    ({"password": "alllowercase1"}, "password"),
    ({"password": "NoDigitsHere"}, "password"),
    ({"year_of_study": 7}, "year_of_study"),
    ({"skills": "python"}, "skills"),
])
def test_registration_validates_input(client, body, field):
    payload = {"name": "Val Test", "email": f"v-{uuid.uuid4().hex[:8]}@example.edu", "password": PASSWORD, **body}
    r = client.post("/api/auth/register/student", json=payload)
    assert r.status_code == 422
    assert field in r.json()["detail"]


def test_allowed_email_domains(client, settings, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_EMAIL_DOMAINS", ["rvce.edu.in"])
    bad = client.post("/api/auth/register/student", json={"name": "Dom", "email": f"x{uuid.uuid4().hex[:6]}@gmail.com", "password": PASSWORD})
    assert bad.status_code == 422
    good = client.post("/api/auth/register/student", json={"name": "Dom", "email": f"x{uuid.uuid4().hex[:6]}@rvce.edu.in", "password": PASSWORD})
    assert good.status_code == 201


def test_duplicate_email_is_409(client, make_student):
    _, user = make_student()
    r = client.post("/api/auth/register/student", json={"name": "Dup", "email": user["email"].upper(), "password": PASSWORD})
    assert r.status_code == 409


def test_login_rate_limited(client):
    email = f"nobody-{uuid.uuid4().hex[:6]}@example.edu"
    codes = [client.post("/api/auth/login", json={"email": email, "password": "Wrong1234"}).status_code for _ in range(12)]
    assert codes[0] == 401
    assert 429 in codes


def test_status_codes_401_vs_403(client, make_student):
    assert client.get("/api/admin/overview").status_code == 401
    stu, _ = make_student()
    assert client.get("/api/admin/overview", headers=stu).status_code == 403
    assert client.get("/api/admin/overview", headers=auth("garbage.token.value")).status_code == 401


def test_malformed_bodies_are_422_not_500(client, make_student, make_opportunity):
    stu, _ = make_student()
    opp, org = make_opportunity()
    assert client.patch("/api/auth/profile", headers=stu, json={"name": None}).status_code == 422
    assert client.patch("/api/auth/profile", headers=stu, json={"year_of_study": "abc"}).status_code == 422
    assert client.patch(f"/api/opportunities/{opp['id']}", headers=org, json={"title": None}).status_code == 422
    assert client.post("/api/auth/login", content=b"not json", headers={"Content-Type": "application/json"}).status_code == 422


def test_role_specific_profile_fields(client, make_student, make_organiser):
    stu, _ = make_student()
    assert client.patch("/api/auth/profile", headers=stu, json={"club_name": "Fake Club"}).status_code == 400
    org, _ = make_organiser()
    assert client.patch("/api/auth/profile", headers=org, json={"skills": ["x"]}).status_code == 400


def test_security_headers(client):
    r = client.get("/")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert client.get("/api/opportunities").headers["Cache-Control"] == "no-store"


def test_cors_closed_by_default(client):
    r = client.get("/api/opportunities", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_upload_limits(client, make_organiser, settings, monkeypatch):
    org, _ = make_organiser()
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    big = b"%PDF-" + b"0" * (1024 * 1024 + 10)
    r = client.post("/api/ai/parse-pdf", headers=org, files={"file": ("n.pdf", big, "application/pdf")})
    assert r.status_code == 413
    r = client.post("/api/ai/parse-pdf", headers=org, files={"file": ("x.exe", b"MZ\x90\x00binary", "application/octet-stream")})
    assert r.status_code == 415
    r = client.post("/api/ai/parse-pdf", headers=org, files={"file": ("bad.pdf", b"%PDF-garbage", "application/pdf")})
    assert r.status_code == 400
    r = client.post("/api/ai/parse-pdf", headers=org, files={"file": ("n.txt", b"Robotics Workshop at IEM Auditorium, free entry", "text/plain")})
    assert r.status_code == 200 and r.json()["category"] == "Workshop"


def test_page_loads_no_third_party_scripts(client):
    """The UI ships only first-party JavaScript, and the CSP enforces it."""
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    script_src = next(d for d in csp.split("; ") if d.startswith("script-src"))
    assert script_src == "script-src 'self'"
    assert "<script" in r.text
    for tag in r.text.split("<script")[1:]:
        assert 'src="/static/' in tag.split(">")[0]


def test_page_and_scripts_are_revalidated(client):
    """Browsers must not keep running an old app.js after a deploy."""
    for path in ("/", "/static/js/app.js", "/static/css/styles.css"):
        assert client.get(path).headers.get("cache-control") == "no-cache", path
