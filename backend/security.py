from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from config import SECRET_KEY
from database import get_db
from request_context import client_ip

ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 2
REFRESH_TTL_HOURS = 24 * 7

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_token(user: dict, *, token_type: str = "access") -> str:
    hours = TOKEN_TTL_HOURS if token_type == "access" else REFRESH_TTL_HOURS
    payload = {
        "sub": str(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "ver": int(user.get("token_version") or 0),
        "typ": token_type,
        "exp": datetime.now(timezone.utc) + timedelta(hours=hours),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc


def _load_user(cur, user_id: int, payload: dict) -> dict:
    row = cur.execute(
        "SELECT id, username, full_name, role, active, token_version, totp_enabled "
        "FROM users WHERE id=?",
        (user_id,),
    ).fetchone()
    if not row or not row["active"]:
        raise HTTPException(status_code=401, detail="User not found or deactivated")
    if int(payload.get("ver", -1)) != int(row["token_version"] or 0):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = dict(row)
    permissions = cur.execute(
        "SELECT module, can_read, can_write, can_delete FROM permissions WHERE role=?",
        (user["role"],),
    ).fetchall()
    user["_permissions"] = {
        item["module"]: {
            "read": bool(item["can_read"]),
            "write": bool(item["can_write"]),
            "delete": bool(item["can_delete"]),
        }
        for item in permissions
    }
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token(credentials.credentials)
    if payload.get("typ") == "refresh":
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc

    conn = get_db()
    try:
        return _load_user(conn.cursor(), user_id, payload)
    finally:
        conn.close()


def get_role_permissions(role: str) -> dict:
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT module, can_read, can_write, can_delete FROM permissions WHERE role=?",
            (role,),
        ).fetchall()
    finally:
        conn.close()
    return {
        r["module"]: {
            "read": bool(r["can_read"]),
            "write": bool(r["can_write"]),
            "delete": bool(r["can_delete"]),
        }
        for r in rows
    }


def has_permission(user: dict, module: str, action: str) -> bool:
    # Admins always keep access to the admin module so they can't lock themselves out.
    if user["role"] == "admin" and module == "admin":
        return True

    cached = user.get("_permissions")
    if cached is not None:
        return bool(cached.get(module, {}).get(action))

    conn = get_db()
    try:
        row = conn.execute(
            f"SELECT can_{action} AS allowed FROM permissions WHERE role=? AND module=?",
            (user["role"], module),
        ).fetchone()
    finally:
        conn.close()
    return bool(row and row["allowed"])


def check_permission(user: dict, module: str, action: str):
    if not has_permission(user, module, action):
        raise HTTPException(
            status_code=403,
            detail=f"Permission denied: requires {action} access to {module}",
        )


def require_permission(module: str, action: str):
    def dependency(user: dict = Depends(get_current_user)) -> dict:
        check_permission(user, module, action)
        return user

    return dependency


def bump_token_version(cur, user_id: int) -> None:
    cur.execute(
        "UPDATE users SET token_version=token_version+1, updated_at=UTC_TIMESTAMP() WHERE id=?",
        (user_id,),
    )


def log_audit(cur, user, action, module, entity_type="", entity_id=None, details=""):
    cur.execute(
        """
        INSERT INTO audit_logs
            (user_id, username, action, module, entity_type, entity_id, details, client_ip)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user["id"] if user else None,
            user["username"] if user else "",
            action,
            module,
            entity_type,
            entity_id,
            details,
            client_ip.get()[:64],
        ),
    )
