import pytest
from backend.app.db.database import SessionLocal
from backend.app.db import models
from backend.app.core.config import get_settings


def test_login_reports_missing_admin_password_configuration(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "admin_password_hash", "")

    r = client.post("/api/admin/login", json={"password": "anything"})

    assert r.status_code == 503
    assert "ADMIN_PASSWORD_HASH" in r.json()["detail"]


def test_lockout_after_5_attempts_and_redirect(client):
    settings = get_settings()
    db = SessionLocal()
    ip = "203.0.113.99"
    # clear any prior attempts for this ip
    db.query(models.LoginAttempt).filter_by(ip_address=ip).delete()
    db.commit()
    db.close()

    # simulate 5 failed logins from that IP via X-Forwarded-For
    for i in range(5):
        r = client.post("/api/admin/login",
                        json={"password": "wrong"},
                        headers={"X-Forwarded-For": ip})
        assert r.status_code == 401

    # 6th attempt while locked -> 423 (silent lockout)
    r = client.post("/api/admin/login", json={"password": "wrong"},
                    headers={"X-Forwarded-For": ip})
    assert r.status_code == 423

    # visiting /admin while locked silently redirects to public chat
    r = client.get("/admin", headers={"X-Forwarded-For": ip}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/"


def test_success_resets_counter(client):
    db = SessionLocal()
    ip = "203.0.113.100"
    db.query(models.LoginAttempt).filter_by(ip_address=ip).delete()
    db.commit(); db.close()

    for i in range(3):
        client.post("/api/admin/login", json={"password": "wrong"},
                    headers={"X-Forwarded-For": ip})
    # one correct login grants access and clears failures
    r = client.post("/api/admin/login", json={"password": "testpass"},
                    headers={"X-Forwarded-For": ip})
    assert r.status_code == 200

    # now 4 more wrong attempts should NOT lock (counter was reset)
    for i in range(4):
        r = client.post("/api/admin/login", json={"password": "wrong"},
                        headers={"X-Forwarded-For": ip})
        assert r.status_code == 401


def test_unrecognized_ip_alert_and_revoke(client, admin_token):
    # login from a fresh IP -> notification created
    ip = "198.51.100.7"
    db = SessionLocal()
    db.query(models.AdminNotification).filter_by(ip_address=ip).delete()
    db.query(models.LoginAttempt).filter_by(ip_address=ip).delete()
    db.commit(); db.close()

    r = client.post("/api/admin/login", json={"password": "testpass"},
                    headers={"X-Forwarded-For": ip})
    assert r.status_code == 200
    jti = r.json()["jti"]

    n = client.get("/api/admin/notifications",
                   headers={"Authorization": f"Bearer {admin_token}"})
    notes = [x for x in n.json()["notifications"] if x["ip"] == ip]
    assert notes and notes[0]["kind"] == "unrecognized_ip"
    nid = notes[0]["id"]

    # kick him out -> revoke that session jti
    r = client.post(f"/api/admin/security/revoke-session?jti={jti}",
                    headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200
    client.post(f"/api/admin/notifications/{nid}/ack",
                headers={"Authorization": f"Bearer {admin_token}"})

    # revoked jti is rejected even with a freshly signed token carrying it
    r = client.get("/api/admin/me",
                   headers={"Authorization": "Bearer " + _token_with_jti(jti)})
    assert r.status_code == 401


def _token_with_jti(jti):
    from backend.app.security.auth import create_token
    return create_token(jti)
