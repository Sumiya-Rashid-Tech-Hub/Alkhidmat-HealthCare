"""LangGraph HITL: disapprove -> paused job keeps staging; Continue Again moves
 the active button to the newest paused log; approve then saves."""
import json
import pytest

from backend.app.db.database import SessionLocal
from backend.app.db import models
from backend.app.agents import supervisor


@pytest.fixture()
def fake_scrape(monkeypatch):
    monkeypatch.setattr(supervisor, "fetch_page", lambda url, timeout=20.0: {
        "url": url, "title": "Test Page — Vaccination Drive 2026",
        "text": ("Alkhidmat Foundation announced a new free vaccination drive "
                 "covering polio and routine immunization across Punjab camps. "
                 "The campaign runs through March with mobile units."),
        "images": ["https://example.com/vax.jpg"],
        "videos": ["https://youtube.com/watch?v=abc"],
        "links": [],
    })


def _job_and_run(client, admin_token, urls):
    import time
    r = client.post("/api/admin/agent/gather", json={"urls": urls},
                    headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    # gather now runs in a background thread — poll until it reaches approval
    for _ in range(120):
        db = SessionLocal()
        job = db.query(models.AgentJob).filter_by(id=job_id).first()
        status = job.status if job else None
        db.close()
        if status in ("pending_approval", "paused", "completed", "error"):
            return job_id
        time.sleep(0.5)
    raise AssertionError("gather did not reach approval in time")


def test_disapprove_then_continue_then_approve(client, admin_token, fake_scrape):
    job_id = _job_and_run(client, admin_token, ["https://example.com/vax"])

    # job should be pending approval with staging payload
    db = SessionLocal()
    job = db.query(models.AgentJob).filter_by(id=job_id).first()
    assert job.status == "pending_approval"
    db.close()

    # DISAPPROVE
    r = client.post(f"/api/admin/agent/jobs/{job_id}/decision",
                    json={"approved": False, "reason": "needs review"},
                    headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200
    assert r.json()["status"] == "paused"

    db = SessionLocal()
    job = db.query(models.AgentJob).filter_by(id=job_id).first()
    assert job.status == "paused"
    assert job.stop_reason == "needs review"
    # staging payload must NOT be discarded
    assert job.diff_payload
    # a paused audit log exists with continue_active=True
    paused_logs = db.query(models.AuditLog).filter_by(
        staging_ref=job_id, action_type="agent_paused",
        continue_active=True).all()
    assert len(paused_logs) == 1
    first_log_no = paused_logs[0].log_no
    db.close()

    # CONTINUE AGAIN -> re-triggers approval interrupt
    r = client.post(f"/api/admin/audit/{first_log_no}/continue",
                    headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200

    # after continue, job is pending approval again and button moved to newest paused log
    db = SessionLocal()
    job = db.query(models.AgentJob).filter_by(id=job_id).first()
    assert job.status == "pending_approval"
    active = db.query(models.AuditLog).filter_by(
        staging_ref=job_id, action_type="agent_paused",
        continue_active=True).all()
    assert len(active) == 1
    db.close()

    # APPROVE -> files saved, index updated, success logged
    r = client.post(f"/api/admin/agent/jobs/{job_id}/decision",
                    json={"approved": True},
                    headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200

    db = SessionLocal()
    job = db.query(models.AgentJob).filter_by(id=job_id).first()
    assert job.status == "completed"
    assert db.query(models.AuditLog).filter_by(
        staging_ref=job_id, action_type="agent_save").count() == 1
    db.close()

    # a new KB file or appended file exists on disk
    from backend.app.core.config import get_settings
    assert any(get_settings().kb_path.glob("*.md"))


def test_second_disapprove_moves_continue_button(client, admin_token, fake_scrape):
    job_id = _job_and_run(client, admin_token, ["https://example.com/vax2"])
    h = {"Authorization": f"Bearer {admin_token}"}
    r1 = client.post(f"/api/admin/agent/jobs/{job_id}/decision",
                     json={"approved": False, "reason": "first no"}, headers=h)
    assert r1.status_code == 200, r1.text
    db = SessionLocal()
    log1 = db.query(models.AuditLog).filter_by(
        staging_ref=job_id, action_type="agent_paused").order_by(
        models.AuditLog.log_no).first()
    db.close()
    client.post(f"/api/admin/audit/{log1.log_no}/continue", headers=h)
    client.post(f"/api/admin/agent/jobs/{job_id}/decision",
                json={"approved": False, "reason": "second no"}, headers=h)

    db = SessionLocal()
    logs = db.query(models.AuditLog).filter_by(
        staging_ref=job_id, action_type="agent_paused").order_by(
        models.AuditLog.log_no).all()
    assert len(logs) == 2
    # previous log's button disabled, newest holds the active button
    assert logs[0].continue_active is False
    assert logs[1].continue_active is True
    db.close()
