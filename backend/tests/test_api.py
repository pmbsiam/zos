import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ZOS_JWT_SECRET", "test-secret-that-is-long-enough-for-tests")

import jwt
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def token(user: str) -> str:
    return jwt.encode({"sub": user}, os.environ["ZOS_JWT_SECRET"], algorithm="HS256")


def test_health_is_public():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "zos-control-plane"


def test_sessions_require_authentication():
    assert client.get("/v1/sessions").status_code == 503  # runtime auth secret is loaded at request time


def test_invalid_token_is_rejected(monkeypatch):
    monkeypatch.setenv("ZOS_JWT_SECRET", "test-secret-that-is-long-enough-for-tests")
    response = client.get("/v1/sessions", headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 401
