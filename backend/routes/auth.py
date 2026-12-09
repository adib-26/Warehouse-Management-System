from datetime import datetime, timedelta, timezone
from functools import lru_cache
import secrets

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from database import get_db
from security import (
    bearer_scheme,
    bump_token_version,
    create_token,
    decode_token,
    get_current_user,
    get_role_permissions,
    hash_password,
    log_audit,
    verify_password,
)
from totp import generate_secret, provisioning_uri, verify_totp

router = APIRouter()

_LOGIN_WINDOW_MINUTES = 15
_LOGIN_FAILURE_LIMIT = 8


@lru_cache(maxsize=1)
def _unknown_user_password_hash() -> str:
    """A bcrypt hash that no submitted password will match."""
    return hash_password(secrets.token_urlsafe(24))


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)
    otp_code: str = Field(default="", max_length=12)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=72)


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=12)


def _public_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "totp_enabled": bool(user.get("totp_enabled")),
    }


def _issue_session(user: dict) -> dict:
    return {
        "token": create_token(user),
        "refresh_token": create_token(user, token_type="refresh"),
        "expires_in": 2 * 60 * 60,
        "user": _public_user(user),
        "permissions": get_role_permissions(user["role"]),
    }


def _recent_failures(cur, username: str) -> int:
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=_LOGIN_WINDOW_MINUTES)
    row = cur.execute(
        """
        SELECT COUNT(*) AS n FROM audit_logs
        WHERE username=? AND action='LOGIN_FAILED' AND created_at>=?
        """,
        (username, cutoff.strftime("%Y-%m-%d %H:%M:%S")),
    ).fetchone()
    return int(row["n"] or 0)


@router.post("/login")
def login(req: LoginRequest):
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT * FROM users WHERE username=?", (req.username,)
        ).fetchone()

        # Run bcrypt even for unknown usernames. Otherwise those requests return
        # much faster, which reveals which usernames exist.
        password_ok = verify_password(
            req.password,
            row["password_hash"] if row else _unknown_user_password_hash(),
        )
        locked = _recent_failures(cur, req.username) >= _LOGIN_FAILURE_LIMIT
        otp_ok = True
        if row and row["totp_enabled"]:
            secret = cur.execute(
                "SELECT totp_secret FROM users WHERE id=?", (row["id"],)
            ).fetchone()
            otp_ok = bool(secret and secret["totp_secret"]) and verify_totp(
                secret["totp_secret"], req.otp_code
            )
        if locked:
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Wait 15 minutes, then try again.",
            )
        if not row or not row["active"] or not password_ok or not otp_ok:
            actor = (
                {"id": row["id"], "username": row["username"]}
                if row
                else {"id": None, "username": req.username}
            )
            log_audit(
                cur,
                actor,
                "LOGIN_FAILED",
                "auth",
                "user",
                row["id"] if row else None,
                f"Failed sign-in for username '{req.username[:64]}'",
            )
            conn.commit()
            raise HTTPException(status_code=401, detail="Invalid username or password")

        user = dict(row)
        log_audit(cur, user, "LOGIN", "auth", "user", user["id"], f"{user['username']} logged in")
        conn.commit()
    finally:
        conn.close()

    return _issue_session(user)


@router.post("/refresh")
def refresh(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)):
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token(credentials.credentials)
    if payload.get("typ") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id, username, full_name, role, active, token_version, totp_enabled "
            "FROM users WHERE id=?",
            (user_id,),
        ).fetchone()
        if not row or not row["active"] or int(payload.get("ver", -1)) != int(row["token_version"] or 0):
            raise HTTPException(status_code=401, detail="Invalid or expired token")
        user = dict(row)
        log_audit(conn.cursor(), user, "REFRESH", "auth", "user", user["id"], "Refreshed session")
        conn.commit()
    finally:
        conn.close()
    return _issue_session(user)


@router.post("/logout")
def logout(user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        cur = conn.cursor()
        bump_token_version(cur, user["id"])
        log_audit(cur, user, "LOGOUT", "auth", "user", user["id"], f"{user['username']} signed out")
        conn.commit()
    finally:
        conn.close()
    return {"status": "signed_out"}


@router.post("/change-password")
def change_password(body: PasswordChangeRequest, user: dict = Depends(get_current_user)):
    if len(body.new_password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="Password must be no more than 72 UTF-8 bytes")
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT password_hash FROM users WHERE id=?", (user["id"],)
        ).fetchone()
        if not row or not verify_password(body.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        cur.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (hash_password(body.new_password), user["id"]),
        )
        bump_token_version(cur, user["id"])
        log_audit(cur, user, "PASSWORD_CHANGE", "auth", "user", user["id"], "Changed own password")
        conn.commit()
        refreshed = cur.execute(
            "SELECT id, username, full_name, role, active, token_version, totp_enabled "
            "FROM users WHERE id=?",
            (user["id"],),
        ).fetchone()
    finally:
        conn.close()
    return _issue_session(dict(refreshed))


@router.post("/mfa/setup")
def setup_mfa(user: dict = Depends(get_current_user)):
    secret = generate_secret()
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE users SET totp_secret=?, totp_enabled=0 WHERE id=?",
            (secret, user["id"]),
        )
        log_audit(cur, user, "MFA_SETUP", "auth", "user", user["id"], "Started authenticator setup")
        conn.commit()
    finally:
        conn.close()
    return {
        "secret": secret,
        "otpauth_uri": provisioning_uri(secret, user["username"]),
    }


@router.post("/mfa/enable")
def enable_mfa(body: MfaCodeRequest, user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT totp_secret FROM users WHERE id=?", (user["id"],)
        ).fetchone()
        if not row or not row["totp_secret"] or not verify_totp(row["totp_secret"], body.code):
            raise HTTPException(status_code=400, detail="Authenticator code is not valid")
        cur.execute("UPDATE users SET totp_enabled=1 WHERE id=?", (user["id"],))
        bump_token_version(cur, user["id"])
        log_audit(cur, user, "MFA_ENABLED", "auth", "user", user["id"], "Enabled authenticator")
        conn.commit()
    finally:
        conn.close()
    return {"totp_enabled": True}


@router.post("/mfa/disable")
def disable_mfa(body: MfaCodeRequest, user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT totp_secret, totp_enabled FROM users WHERE id=?", (user["id"],)
        ).fetchone()
        if not row or not row["totp_enabled"] or not verify_totp(row["totp_secret"], body.code):
            raise HTTPException(status_code=400, detail="Authenticator code is not valid")
        cur.execute(
            "UPDATE users SET totp_enabled=0, totp_secret=NULL WHERE id=?",
            (user["id"],),
        )
        bump_token_version(cur, user["id"])
        log_audit(cur, user, "MFA_DISABLED", "auth", "user", user["id"], "Disabled authenticator")
        conn.commit()
    finally:
        conn.close()
    return {"totp_enabled": False}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return {
        "user": _public_user(user),
        "permissions": get_role_permissions(user["role"]),
    }
