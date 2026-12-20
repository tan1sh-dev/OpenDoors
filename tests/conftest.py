"""Test configuration: every test run uses a throwaway SQLite database and dev secret file in
a temp directory, never the developer's open_doors.db or .env values."""

import os
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="open_doors_tests_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["DEV_SECRET_FILE"] = str(_TMP / "dev_secret")
os.environ["APP_ENV"] = "development"
os.environ["DEMO_MODE"] = "true"
os.environ["INGEST_ENABLED"] = "false"  # no background imports or network calls in tests
# Never use the developer's real import credentials from .env (load_dotenv does not
# override variables that are already set, so blank values win).
for var in ("CLIST_USERNAME", "CLIST_API_KEY", "KAGGLE_USERNAME", "KAGGLE_KEY",
            "IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"):
    os.environ[var] = ""
os.environ["GEMINI_API_KEY"] = ""  # tests never call the real Gemini API
for var in ("SECRET_KEY", "ALLOWED_EMAIL_DOMAINS", "CORS_ORIGINS", "ADMIN_EMAIL", "ADMIN_PASSWORD"):
    os.environ.pop(var, None)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.security import limiter  # noqa: E402

PASSWORD = "TestPass123"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    limiter.reset()
    yield
    limiter.reset()


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client, email: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return auth(r.json()["access_token"])


@pytest.fixture()
def admin_headers(client):
    return login(client, "admin@rvce.edu.in", "Admin@123")


@pytest.fixture()
def make_student(client):
    def _make(year: int = 1, **extra) -> tuple[dict, dict]:
        body = {
            "name": "Test Student",
            "email": f"stu-{uuid.uuid4().hex[:10]}@example.edu",
            "password": PASSWORD,
            "year_of_study": year,
            **extra,
        }
        r = client.post("/api/auth/register/student", json=body)
        assert r.status_code == 201, r.text
        data = r.json()
        return auth(data["access_token"]), data["user"]

    return _make


@pytest.fixture()
def make_organiser(client, admin_headers):
    def _make(approved: bool = True) -> tuple[dict, dict]:
        body = {
            "name": "Club Lead",
            "email": f"club-{uuid.uuid4().hex[:10]}@example.edu",
            "password": PASSWORD,
            "club_name": f"Club {uuid.uuid4().hex[:6]}",
        }
        r = client.post("/api/auth/register/organiser", json=body)
        assert r.status_code == 201, r.text
        user = r.json()["user"]
        if approved:
            r2 = client.patch(f"/api/admin/users/{user['id']}", headers=admin_headers, json={"is_approved": True})
            assert r2.status_code == 200
        return login(client, body["email"], PASSWORD), user

    return _make


def opp_payload(**overrides) -> dict:
    now = datetime.now(timezone.utc)
    body = {
        "title": f"Test Event {uuid.uuid4().hex[:6]}",
        "category": "Workshop",
        "description": "A hands-on workshop for testing purposes.",
        "venue": "IEM Auditorium",
        "deadline": (now + timedelta(days=7)).isoformat(),
        "event_date": (now + timedelta(days=10)).isoformat(),
        "max_participants": 50,
    }
    body.update(overrides)
    return body


@pytest.fixture()
def make_opportunity(client, make_organiser):
    def _make(org_headers: dict | None = None, **overrides) -> tuple[dict, dict]:
        headers = org_headers or make_organiser()[0]
        r = client.post("/api/opportunities", headers=headers, json=opp_payload(**overrides))
        assert r.status_code == 201, r.text
        return r.json(), headers

    return _make


@pytest.fixture()
def settings():
    return get_settings()
