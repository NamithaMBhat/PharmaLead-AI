"""End-to-end API tests for PharmaLead AI."""

from __future__ import annotations

import os
from pathlib import Path

TEST_DB = Path(__file__).resolve().parent / "test_pharmalead.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def _login(client: TestClient, username: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"username": username, "password": settings.DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_end_to_end_pharma_workflow():
    with TestClient(app) as client:
        # 1. Health & static frontend
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["status"] == "healthy"

        idx = client.get("/")
        assert idx.status_code == 200
        assert "PharmaLead AI" in idx.text

        # 2. Login as manager & verify 500-lead dataset seeded
        mgr_hdrs = _login(client, settings.MANAGER_USERNAME)
        dash = client.get("/api/analytics/dashboard", headers=mgr_hdrs)
        assert dash.status_code == 200
        assert dash.json()["kpis"]["total_leads"] >= 500

        # 3. Multimodal NLP parse & create
        mm = client.post(
            "/api/leads/parse-multimodal",
            headers=mgr_hdrs,
            json={
                "channel": "voice_note",
                "auto_create": True,
                "raw_text": (
                    "Namaskara, Dr. Priya Nair from Aster Oncology Hospital Bengaluru 560001. "
                    "OncoCare Therapy A demo beku, est 22 lakhs. priya.nair@astertest.example.com "
                    "9845099887. Consent agreed."
                ),
            },
        )
        assert mm.status_code == 200, mm.text
        created = mm.json()["created_lead"]
        assert created is not None
        assert created["territory"] == "Karnataka South"
        assert created["therapeutic_area"] == "Oncology"
        assert created["rule_score"] >= 50
        assert created["priority_category"] in {"High", "Medium"}
        assert created["blended_score"] > 0
        lid = created["lead_id"]

        # 4. Intelligent assignment evaluation & assignment
        ev = client.get(f"/api/assignment/leads/{lid}/evaluate", headers=mgr_hdrs)
        assert ev.status_code == 200
        rec = ev.json()["recommended_rep"]
        assert rec is not None
        assigned = client.post(
            f"/api/assignment/leads/{lid}/assign",
            headers=mgr_hdrs,
            json={"rep_id": rec["rep_id"]},
        )
        assert assigned.status_code == 200

        # 5. GenAI brief & compliance guardrail check
        brief = client.get(f"/api/copilot/leads/{lid}/brief", headers=mgr_hdrs)
        assert brief.status_code == 200
        assert brief.json()["next_best_action"]

        bad_draft = client.post(
            "/api/compliance/check-draft",
            headers=mgr_hdrs,
            json={
                "lead_id": lid,
                "channel": "Email",
                "draft_text": "Guaranteed 100% cure and a free trip to Singapore.",
            },
        )
        assert bad_draft.status_code == 200
        assert bad_draft.json()["verdict"] == "Blocked"

        # 6. What-If Simulator
        sim = client.post(
            "/api/analytics/what-if",
            headers=mgr_hdrs,
            json={"scoring_weights": {"priority_thresholds": {"high": 70, "medium": 45}}},
        )
        assert sim.status_code == 200
        assert sim.json()["total_simulated"] >= 500

        # 7. RBAC isolation check for rep001
        rep_hdrs = _login(client, "rep001")
        rep_leads = client.get("/api/leads", headers=rep_hdrs)
        assert rep_leads.status_code == 200
        for item in rep_leads.json()["items"]:
            assert item["assigned_rep_id"] == "REP001"

        # Rep cannot trigger batch-optimize (manager-only)
        forbidden = client.post("/api/assignment/batch-optimize", headers=rep_hdrs, json={"limit": 5})
        assert forbidden.status_code == 403

        # 8. Duplicates, Copilot & Frontend JS asset check
        dupes = client.get("/api/duplicates?status=Pending", headers=mgr_hdrs)
        assert dupes.status_code == 200
        assert dupes.json()["total"] >= 1

        cop = client.post("/api/copilot/ask", headers=mgr_hdrs, json={"query": "Which high-priority leads are stalled?"})
        assert cop.status_code == 200
        assert len(cop.json()["matched_leads"]) >= 1

        js_asset = client.get("/js/app.js")
        assert js_asset.status_code == 200
        assert "PharmaLead" in js_asset.text
