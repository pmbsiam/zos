from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pydantic import BaseModel, EmailStr

app = FastAPI(title="Z OS Cloud Phone API", version="0.2.0")
DEVICE_LOCK = threading.Lock()


def config(name: str, default: str = "") -> str:
    return os.getenv(name, default)


DB_PATH = Path(config("ZOS_DB_PATH", "/var/lib/zos/zos.db"))
JWT_SECRET = config("ZOS_JWT_SECRET")
GOOGLE_CLIENT_ID = config("GOOGLE_CLIENT_ID")
CVD_ROOT = Path(config("ZOS_CVD_ROOT", "/opt/zos/cuttlefish"))
SESSION_ROOT = Path(config("ZOS_SESSION_ROOT", "/var/lib/zos/sessions"))
VIEWER_BASE_URL = config("ZOS_CVD_VIEWER_BASE_URL")
JWT_TTL_HOURS = int(config("ZOS_JWT_TTL_HOURS", "12"))


class GoogleLogin(BaseModel):
    credential: str


class SessionRequest(BaseModel):
    device_profile: str = "pixel_phone"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: EmailStr


def db_connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db_connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            google_sub TEXT UNIQUE NOT NULL,
            email TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            status TEXT NOT NULL,
            workspace TEXT NOT NULL,
            viewer_url TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status)")


def require_config() -> None:
    if len(JWT_SECRET) < 32:
        raise HTTPException(status_code=503, detail="Set ZOS_JWT_SECRET to a random value of at least 32 characters")


def issue_access_token(user_id: str, email: str) -> str:
    require_config()
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": user_id, "email": email, "iat": now, "exp": now + timedelta(hours=JWT_TTL_HOURS)},
        JWT_SECRET,
        algorithm="HS256",
    )


def current_user(authorization: str | None = Header(default=None)) -> dict[str, str]:
    require_config()
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    try:
        claims = jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])
        user_id = claims.get("sub")
        if not isinstance(user_id, str) or not user_id:
            raise ValueError("Missing subject")
    except (jwt.InvalidTokenError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid or expired Z OS token")
    init_db()
    with db_connect() as conn:
        row = conn.execute("SELECT id, email, display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Z OS account not found")
    return dict(row)


def verify_google_credential(credential: str) -> dict[str, Any]:
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=503, detail="Google Sign-In is not configured (GOOGLE_CLIENT_ID)")
    try:
        claims = id_token.verify_oauth2_token(credential, google_requests.Request(), GOOGLE_CLIENT_ID)
    except ValueError:
        raise HTTPException(status_code=401, detail="Google credential is invalid or expired")
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise HTTPException(status_code=401, detail="Invalid Google token issuer")
    if not claims.get("sub") or not claims.get("email") or not claims.get("email_verified"):
        raise HTTPException(status_code=401, detail="A verified Google email is required")
    return claims


class CuttlefishRuntime:
    """Single-worker runtime. Each user gets a separate writable Cuttlefish workspace."""

    def ready(self) -> bool:
        return (
            Path("/dev/kvm").exists()
            and (CVD_ROOT / "bin" / "launch_cvd").is_file()
            and (CVD_ROOT / "bin" / "stop_cvd").is_file()
            and bool(VIEWER_BASE_URL)
        )

    def start(self, user_id: str, session_id: str) -> dict[str, Any]:
        if not Path("/dev/kvm").exists():
            raise HTTPException(status_code=503, detail="KVM is unavailable. Use a KVM-enabled Linux cloud host.")
        if not (CVD_ROOT / "bin" / "launch_cvd").is_file():
            raise HTTPException(status_code=503, detail="Cuttlefish host package is missing from ZOS_CVD_ROOT")
        if not VIEWER_BASE_URL:
            raise HTTPException(status_code=503, detail="ZOS_CVD_VIEWER_BASE_URL must be configured behind an authenticated HTTPS gateway")

        SESSION_ROOT.mkdir(parents=True, exist_ok=True)
        workspace = SESSION_ROOT / user_id
        if SESSION_ROOT.resolve() not in workspace.resolve().parents:
            raise HTTPException(status_code=400, detail="Invalid account workspace")
        # Keep one stable workspace per Z OS user so app installs and Android data survive
        # stop/start cycles. Hard-link immutable base artifacts when possible to avoid
        # duplicating multi-GB system images; fall back to copies across filesystems.
        workspace = SESSION_ROOT / user_id
        if not workspace.exists():
            def link_or_copy(source: str, destination: str) -> str:
                try:
                    os.link(source, destination)
                except OSError:
                    shutil.copy2(source, destination)
                return destination
            shutil.copytree(CVD_ROOT, workspace, symlinks=True, copy_function=link_or_copy)
        env = os.environ.copy()
        env["HOME"] = str(workspace)
        command = [str(workspace / "bin" / "launch_cvd"), "--daemon", "--start_webrtc", "--num_instances=1"]
        try:
            result = subprocess.run(
                command, cwd=workspace, env=env, capture_output=True, text=True,
                timeout=int(config("ZOS_CVD_START_TIMEOUT", "180")), check=False,
            )
        except subprocess.TimeoutExpired:
            shutil.rmtree(workspace, ignore_errors=True)
            raise HTTPException(status_code=504, detail="Cuttlefish startup timed out")
        if result.returncode != 0:
            shutil.rmtree(workspace, ignore_errors=True)
            message = (result.stderr or result.stdout or "launch_cvd failed")[-1600:]
            raise HTTPException(status_code=502, detail=f"Cuttlefish failed to start: {message}")
        viewer_url = VIEWER_BASE_URL.rstrip("/") + "/" + session_id
        return {"workspace": str(workspace), "viewer_url": viewer_url}

    def stop(self, workspace_value: str) -> None:
        workspace = Path(workspace_value).resolve()
        root = SESSION_ROOT.resolve()
        if root not in workspace.parents or not workspace.is_dir():
            raise HTTPException(status_code=500, detail="Invalid Cuttlefish workspace")
        stopper = workspace / "bin" / "stop_cvd"
        env = os.environ.copy()
        env["HOME"] = str(workspace)
        try:
            result = subprocess.run(
                [str(stopper)], cwd=workspace, env=env, capture_output=True, text=True,
                timeout=int(config("ZOS_CVD_STOP_TIMEOUT", "90")), check=False,
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=504, detail="Cuttlefish stop timed out")
        if result.returncode != 0:
            message = (result.stderr or result.stdout or "stop_cvd failed")[-1000:]
            raise HTTPException(status_code=502, detail=f"Cuttlefish failed to stop: {message}")
        # Preserve this user's workspace. Android app/data persistence is intentional;
        # a separate account-deletion worker must securely erase it when requested.


runtime = CuttlefishRuntime()


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "service": "zos-control-plane",
        "android_release": "17",
        "kvm_available": Path("/dev/kvm").exists(),
        "cuttlefish_ready": runtime.ready(),
    }


@app.post("/auth/google", response_model=TokenResponse)
def google_login(payload: GoogleLogin) -> TokenResponse:
    require_config()
    claims = verify_google_credential(payload.credential)
    init_db()
    now = datetime.now(timezone.utc).isoformat()
    with db_connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE google_sub = ?", (claims["sub"],)).fetchone()
        if row:
            user_id = row["id"]
            conn.execute(
                "UPDATE users SET email = ?, display_name = ? WHERE id = ?",
                (claims["email"], claims.get("name", ""), user_id),
            )
        else:
            user_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO users(id, google_sub, email, display_name, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, claims["sub"], claims["email"], claims.get("name", ""), now),
            )
    return TokenResponse(
        access_token=issue_access_token(user_id, claims["email"]),
        user_id=user_id,
        email=claims["email"],
    )


@app.get("/me")
def me(user: dict[str, str] = Depends(current_user)) -> dict[str, str]:
    return user


@app.get("/v1/sessions")
def list_sessions(user: dict[str, str] = Depends(current_user)) -> list[dict[str, Any]]:
    init_db()
    with db_connect() as conn:
        rows = conn.execute(
            "SELECT id, status, viewer_url, created_at FROM sessions WHERE user_id = ? ORDER BY created_at DESC",
            (user["id"],),
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/v1/sessions", status_code=status.HTTP_201_CREATED)
def create_session(payload: SessionRequest, user: dict[str, str] = Depends(current_user)) -> dict[str, Any]:
    if payload.device_profile != "pixel_phone":
        raise HTTPException(status_code=422, detail="Unsupported device profile")
    if not DEVICE_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Cloud phone worker is busy")
    try:
        init_db()
        with db_connect() as conn:
            active = conn.execute("SELECT id, user_id FROM sessions WHERE status = 'running' LIMIT 1").fetchone()
            existing = conn.execute(
                "SELECT id, status, viewer_url FROM sessions WHERE user_id = ? AND status = 'running'",
                (user["id"],),
            ).fetchone()
        if active and active["user_id"] != user["id"]:
            raise HTTPException(status_code=409, detail="No free Android 17 worker is available")
        if existing:
            return dict(existing)
        session_id = str(uuid.uuid4())
        runtime_data = runtime.start(user["id"], session_id)
        created_at = datetime.now(timezone.utc).isoformat()
        with db_connect() as conn:
            conn.execute(
                "INSERT INTO sessions(id, user_id, status, workspace, viewer_url, created_at) VALUES (?, ?, 'running', ?, ?, ?)",
                (session_id, user["id"], runtime_data["workspace"], runtime_data["viewer_url"], created_at),
            )
        return {"id": session_id, "status": "running", "viewer_url": runtime_data["viewer_url"], "created_at": created_at}
    finally:
        DEVICE_LOCK.release()


@app.delete("/v1/sessions/{session_id}")
def stop_session(session_id: str, user: dict[str, str] = Depends(current_user)) -> dict[str, str]:
    if not DEVICE_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A device operation is already in progress")
    try:
        init_db()
        with db_connect() as conn:
            row = conn.execute(
                "SELECT id, workspace FROM sessions WHERE id = ? AND user_id = ? AND status = 'running'",
                (session_id, user["id"]),
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Session not found")
        runtime.stop(row["workspace"])
        with db_connect() as conn:
            conn.execute("UPDATE sessions SET status = 'stopped' WHERE id = ?", (session_id,))
        return {"session_id": session_id, "status": "stopped"}
    finally:
        DEVICE_LOCK.release()
