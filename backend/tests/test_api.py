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
