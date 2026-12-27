import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ZOS_JWT_SECRET", "test-secret-that-is-long-enough-for-tests")
os.environ.setdefault("ZOS_DB_PATH", tempfile.mktemp(suffix=".db"))

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health_is_public_and_reports_android_17():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "zos-control-plane"
    assert body["android_release"] == "17"


def test_sessions_require_authentication():
    assert client.get("/v1/sessions").status_code == 401


def test_invalid_token_is_rejected():
    response = client.get("/v1/sessions", headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 401


def test_google_auth_fails_closed_without_oauth_client(monkeypatch):
    monkeypatch.setattr("app.main.GOOGLE_CLIENT_ID", "")
    response = client.post("/auth/google", json={"credential": "not-a-real-token"})
    assert response.status_code == 503



def _create_test_user(email: str) -> tuple[str, str]:
    from datetime import datetime, timezone
    from app.main import db_connect, init_db, issue_access_token

    init_db()
    user_id = "test-" + email.replace("@", "-").replace(".", "-")
    with db_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO users(id, google_sub, email, display_name, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, "sub-" + user_id, email, "Test User", datetime.now(timezone.utc).isoformat()),
        )
    return user_id, issue_access_token(user_id, email)


def test_session_creation_and_listing_are_account_scoped(monkeypatch):
    from app.main import runtime

    user_a, token_a = _create_test_user("a@example.test")
    user_b, token_b = _create_test_user("b@example.test")
    monkeypatch.setattr(
        runtime,
        "start",
        lambda user_id, session_id: {
            "workspace": f"/tmp/zos-test-{user_id}",
            "viewer_url": "https://viewer.example.test/session",
        },
    )
    monkeypatch.setattr(runtime, "stop", lambda workspace: None)

    created = client.post(
        "/v1/sessions",
        json={"device_profile": "pixel_phone"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert created.status_code == 201
    session_id = created.json()["id"]

    own_sessions = client.get(
        "/v1/sessions",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    other_sessions = client.get(
        "/v1/sessions",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert own_sessions.status_code == 200
    assert any(item["id"] == session_id for item in own_sessions.json())
    assert all(item["id"] != session_id for item in other_sessions.json())
    cleanup = client.delete(
        f"/v1/sessions/{session_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert cleanup.status_code == 200


def test_account_cannot_stop_another_users_session(monkeypatch):
    from app.main import runtime

    _, owner_token = _create_test_user("owner@example.test")
    _, stranger_token = _create_test_user("stranger@example.test")
    monkeypatch.setattr(
        runtime,
        "start",
        lambda user_id, session_id: {
            "workspace": f"/tmp/zos-test-{user_id}",
            "viewer_url": "https://viewer.example.test/session",
        },
    )
    monkeypatch.setattr(runtime, "stop", lambda workspace: None)

    created = client.post(
        "/v1/sessions",
        json={"device_profile": "pixel_phone"},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert created.status_code == 201
    session_id = created.json()["id"]

    denied = client.delete(
        f"/v1/sessions/{session_id}",
        headers={"Authorization": f"Bearer {stranger_token}"},
    )
    assert denied.status_code == 404

    stopped = client.delete(
        f"/v1/sessions/{session_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"
