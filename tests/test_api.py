"""End-to-end API & AI integration tests for Open Doors (RVCE)."""

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

# Use isolated temp DB for tests
tmp_db = Path(tempfile.gettempdir()) / "open_doors_test.db"
if tmp_db.exists():
    tmp_db.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db}"

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Opportunity  # noqa: E402


def test_full_open_doors_platform():
    with TestClient(app) as client:
        # 1. Health & Landing page
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        r = client.get("/")
        assert r.status_code == 200
        assert "Open Doors" in r.text

        # 2. Stats & Seeded RVCE Opportunities
        stats = client.get("/api/opportunities/stats").json()
        assert stats["active_opportunities"] >= 12
        assert stats["verified_clubs"] >= 6

        opps = client.get("/api/opportunities").json()
        assert opps["total"] >= 12

        # 3. Student Login (Aarav - 1st Yr CSE)
        login_res = client.post(
            "/api/auth/login",
            json={"email": "aarav.cs26@rvce.edu.in", "password": "Student@123"},
        )
        assert login_res.status_code == 200
        stu_token = login_res.json()["access_token"]
        stu_headers = {"Authorization": f"Bearer {stu_token}"}

        # 4. Student Dashboard & AI Recommendations
        dash = client.get("/api/student/dashboard", headers=stu_headers).json()
        assert len(dash["recommendations"]) >= 5
        top_rec = dash["recommendations"][0]
        assert 35 <= top_rec["match_percent"] <= 99
        assert len(top_rec["match_reasons"]) >= 1

        # 5. Save, Register, ICS, Teammate Post
        target_id = dash["recommendations"][1]["id"]
        assert client.post(f"/api/opportunities/{target_id}/save", headers=stu_headers).status_code == 200
        assert (
            client.post(
                f"/api/opportunities/{target_id}/register",
                json={"team_name": "RVCE Innovators", "notes": "Test"},
                headers=stu_headers,
            ).status_code
            == 200
        )
        ics = client.get(f"/api/opportunities/{target_id}/ics")
        assert ics.status_code == 200
        assert "BEGIN:VCALENDAR" in ics.text

        # 6. AI Assistant - All 7 Required Sample Queries + Anti-Hallucination Check
        sample_queries = [
            "I'm a first-year student. What opportunities can I participate in?",
            "Find beginner-friendly coding competitions.",
            "What opportunities are suitable for someone interested in AI?",
            "Which events have registration deadlines approaching?",
            "I know Python. What opportunities should I explore?",
            "Explain the eligibility requirements of this hackathon.",
            "Suggest some workshops to improve my technical skills.",
        ]
        all_opp_ids = {o["id"] for o in opps["items"]}
        for idx, q in enumerate(sample_queries):
            chat_res = client.post(
                "/api/ai/chat",
                json={
                    "message": q,
                    "session_id": "pytest-session",
                    "opportunity_id": opps["items"][0]["id"] if idx == 5 else None,
                    "use_profile": True,
                },
                headers=stu_headers,
            )
            assert chat_res.status_code == 200
            body = chat_res.json()
            assert body["reply"]
            for o in body["opportunities"]:
                assert o["id"] in all_opp_ids

        # Non-existent opportunity check
        no_match = client.post(
            "/api/ai/chat",
            json={"message": "Find underwater basketweaving Olympics in Antarctica", "session_id": "pytest-session"},
            headers=stu_headers,
        ).json()
        assert no_match["opportunities"] == []
        assert "isn't an exact match" in no_match["reply"].lower() or "no" in no_match["reply"].lower()

        # Regression: Platform info queries should NEVER be hijacked by focused opportunity_id
        for p_query in [
            "What are the features of this platform",
            "I am saying what are the features of OPEN DOORS",
        ]:
            plat = client.post(
                "/api/ai/chat",
                json={
                    "message": p_query,
                    "session_id": "pytest-session",
                    "opportunity_id": opps["items"][0]["id"],
                    "use_profile": True,
                },
                headers=stu_headers,
            ).json()
            assert plat["opportunities"] == []
            assert "OPEN DOORS" in plat["reply"]
            assert plat["engine"].startswith("gemini") or plat["engine"] == "platform-knowledge-rag"

        # 6b. Event Feedback & Discussion + AI Summary
        db = SessionLocal()  # reviews open once the event has started
        db.query(Opportunity).filter(Opportunity.id == target_id).update(
            {"event_date": datetime.now(timezone.utc) - timedelta(hours=1)}
        )
        db.commit()
        db.close()
        fb_res = client.post(
            f"/api/opportunities/{target_id}/feedback",
            json={"rating": 5, "comment": "Super helpful mentors and great SDG 4 alignment!"},
            headers=stu_headers,
        )
        assert fb_res.status_code == 201
        assert fb_res.json()["rating"] == 5

        disc_res = client.post(
            f"/api/opportunities/{target_id}/discussions",
            json={"message": "Will beginners get starter templates during the session?"},
            headers=stu_headers,
        )
        assert disc_res.status_code == 201

        detail = client.get(f"/api/opportunities/{target_id}", headers=stu_headers).json()
        assert detail["avg_rating"] == 5.0
        assert len(detail["feedbacks"]) >= 1
        assert len(detail["discussions"]) >= 1
        assert detail["discussion_ai_summary"]["summary"]

        sum_res = client.get(f"/api/opportunities/{target_id}/discussions/summary")
        assert sum_res.status_code == 200
        assert sum_res.json()["post_count"] >= 1

        # 6c. Conversational Personalisation + Privacy Guardrails
        recs_before = client.get("/api/ai/recommendations", headers=stu_headers).json()["items"]
        astra_before = next(o for o in recs_before if "ASTRA" in o["title"])["match_percent"]

        chat_rob = client.post(
            "/api/ai/chat",
            json={
                "message": "I want to learn Robotics and ROS2 in a workshop!",
                "session_id": "pytest-session",
                "use_profile": True,
            },
            headers=stu_headers,
        ).json()
        assert chat_rob["recommendations_updated"] is True
        assert any("robot" in t.lower() or "ros2" in t.lower() for t in chat_rob["conversational_signals"]["topics"])

        recs_after = client.get("/api/ai/recommendations", headers=stu_headers).json()["items"]
        astra_after = next(o for o in recs_after if "ASTRA" in o["title"])
        assert astra_after["match_percent"] > astra_before
        assert any("Updated from your AI chats" in r for r in astra_after["match_reasons"])

        # Privacy respected when use_profile=False: no new topics learned
        chat_priv = client.post(
            "/api/ai/chat",
            json={
                "message": "Tell me about Arduino and Embedded Systems",
                "session_id": "pytest-session",
                "use_profile": False,
            },
            headers=stu_headers,
        ).json()
        assert chat_priv["recommendations_updated"] is False

        # Reset learned topics
        clr = client.delete("/api/ai/signals", headers=stu_headers).json()
        assert clr["cleared"] is True
        assert clr["conversational_signals"]["topics"] == []

        # 7. Organiser Login, AI Notice Parser & Opportunity CRUD
        org_login = client.post(
            "/api/auth/login",
            json={"email": "codingclub@rvce.edu.in", "password": "Club@123"},
        ).json()
        org_headers = {"Authorization": f"Bearer {org_login['access_token']}"}

        parsed = client.post(
            "/api/ai/parse-notice",
            json={
                "raw_text": "RVCE Cloud Native Workshop\nVenue: CSE Seminar Hall\nOpen to 1st year beginners, Free entry, 10 AICTE points. Learn Python and Git! https://rvce.edu.in/cloud"
            },
            headers=org_headers,
        )
        assert parsed.status_code == 200
        assert parsed.json()["category"] == "Workshop"

        now = datetime.now(timezone.utc)
        created = client.post(
            "/api/opportunities",
            json={
                "title": "Pytest Cloud Workshop RVCE",
                "category": "Workshop",
                "description": "Hands-on cloud workshop for RVCE students.",
                "eligibility": "All years",
                "venue": "CSE Seminar Hall",
                "mode": "Offline",
                "deadline": (now + timedelta(days=7)).isoformat(),
                "event_date": (now + timedelta(days=12)).isoformat(),
                "required_skills": ["Python"],
                "activity_points": 10,
            },
            headers=org_headers,
        )
        assert created.status_code == 201
        new_opp_id = created.json()["id"]

        assert client.delete(f"/api/opportunities/{new_opp_id}", headers=org_headers).status_code == 200

        # 8. Admin Login & Overview
        adm_login = client.post(
            "/api/auth/login",
            json={"email": "admin@rvce.edu.in", "password": "Admin@123"},
        ).json()
        adm_headers = {"Authorization": f"Bearer {adm_login['access_token']}"}
        adm_data = client.get("/api/admin/overview", headers=adm_headers).json()
        assert adm_data["kpis"]["pending_organisers"] >= 1
        assert adm_data["kpis"]["sdg4_beginner_ratio_pct"] > 0
