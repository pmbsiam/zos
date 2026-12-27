from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel

app = FastAPI(title="Z OS Cloud Phone API", version="0.1.0")


def config(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def current_user(authorization: str | None = Header(default=None)) -> str:
    secret = config("ZOS_JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    try:
        claims = jwt.decode(authorization[7:], secret, algorithms=["HS256"])
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("Missing subject")
        return subject
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid Z OS access token")


class SessionRequest(BaseModel):
    device_profile: str = "pixel_phone"


class CuttlefishRuntime:
    """One isolated Cuttlefish HOME directory per session/user."""

    def __init__(self) -> None:
        self.root = Path(config("ZOS_CVD_ROOT", "/opt/cuttlefish"))
        self.sessions = Path(config("ZOS_SESSION_ROOT", "/var/lib/zos/sessions"))

    def available(self) -> bool:
        return (self.root / "bin" / "launch_cvd").is_file() and Path("/dev/kvm").exists()

    def start(self, session_id: str) -> dict[str, Any]:
        if not self.available():
            raise HTTPException(status_code=503, detail="Android runtime unavailable: install matching Cuttlefish host tools and enable /dev/kvm")
        home = self.sessions / session_id
        home.mkdir(parents=True, exist_ok=False)
        launch = self.root / "bin" / "launch_cvd"
        env = os.environ.copy()
        env["HOME"] = str(home)
        try:
            result = subprocess.run(
                [str(launch), "--daemon", "--start_webrtc"],
                cwd=str(home), env=env, text=True, capture_output=True,
                timeout=int(config("ZOS_CVD_START_TIMEOUT", "90")), check=False,
            )
            if result.returncode != 0:
                shutil.rmtree(home, ignore_errors=True)
                raise HTTPException(status_code=502, detail=f"Cuttlefish failed to start: {result.stderr[-1200:]}")
            return {"session_id": session_id, "status": "starting", "runtime": "aosp-cuttlefish-android17", "home": str(home)}
        except subprocess.TimeoutExpired:
            shutil.rmtree(home, ignore_errors=True)
            raise HTTPException(status_code=504, detail="Cuttlefish startup timed out")

    def stop(self, session_id: str) -> None:
        home = self.sessions / session_id
        if not home.is_dir():
            raise HTTPException(status_code=404, detail="Session not found")
        stop = self.root / "bin" / "stop_cvd"
        env = os.environ.copy()
        env["HOME"] = str(home)
        result = subprocess.run([str(stop)], cwd=str(home), env=env, text=True, capture_output=True, timeout=60, check=False)
        if result.returncode != 0:
            raise HTTPException(status_code=502, detail=f"Cuttlefish stop failed: {result.stderr[-800:]}")
        shutil.rmtree(home, ignore_errors=True)


runtime = CuttlefishRuntime()
# In-memory registry is intentionally a development-stage registry; replace with PostgreSQL before multi-worker production.
SESSIONS: dict[str, dict[str, Any]] = {}


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "zos-control-plane", "android_runtime_ready": runtime.available()}


@app.post("/v1/sessions", status_code=status.HTTP_201_CREATED)
def create_session(payload: SessionRequest, user_id: str = Depends(current_user)) -> dict[str, Any]:
    if payload.device_profile != "pixel_phone":
        raise HTTPException(status_code=422, detail="Unsupported device profile")
    max_sessions = int(config("ZOS_MAX_SESSIONS_PER_USER", "1"))
    active = [s for s in SESSIONS.values() if s["user_id"] == user_id and s["status"] != "stopped"]
    if len(active) >= max_sessions:
        raise HTTPException(status_code=409, detail="Active session limit reached")
    session_id = str(uuid.uuid4())
    result = runtime.start(session_id)
    SESSIONS[session_id] = {**result, "user_id": user_id, "device_profile": payload.device_profile}
    return {k: v for k, v in SESSIONS[session_id].items() if k != "user_id"}


@app.get("/v1/sessions")
def list_sessions(user_id: str = Depends(current_user)) -> list[dict[str, Any]]:
    return [{k: v for k, v in s.items() if k != "user_id"} for s in SESSIONS.values() if s["user_id"] == user_id]


@app.delete("/v1/sessions/{session_id}")
def stop_session(session_id: str, user_id: str = Depends(current_user)) -> dict[str, str]:
    session = SESSIONS.get(session_id)
    if not session or session["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Session not found")
    runtime.stop(session_id)
    session["status"] = "stopped"
    return {"session_id": session_id, "status": "stopped"}
