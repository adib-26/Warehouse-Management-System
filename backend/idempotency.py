"""Store a posting response so a retried request does not move stock twice."""

import hashlib
import json

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from database import IntegrityError, savepoint

_MAX_KEY_LENGTH = 200


def request_hash(payload) -> str:
    if isinstance(payload, (bytes, bytearray)):
        raw = bytes(payload)
    else:
        raw = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), default=str
        ).encode()
    return hashlib.sha256(raw).hexdigest()


def claim_idempotency(
    cur, user: dict, key: str | None, digest: str, method: str, path: str
):
    """Reserve ``key`` inside the caller's transaction.

    Returns a stored response row when the same request already finished, or
    None when this attempt should do the work.
    """
    if not key:
        return None
    if len(key) > _MAX_KEY_LENGTH or not key.strip():
        raise HTTPException(
            status_code=400, detail="Idempotency-Key must be 1 to 200 characters"
        )
    try:
        with savepoint(cur, "idempotency_claim"):
            cur.execute(
                """
                INSERT INTO idempotency_keys
                    (idempotency_key, user_id, request_hash, method, path, status_code, response_body, state)
                VALUES (?, ?, ?, ?, ?, 0, '', 'started')
                """,
                (key.strip(), user["id"], digest, method, path[:255]),
            )
    except IntegrityError:
        row = cur.execute(
            """
            SELECT request_hash, status_code, response_body, state
            FROM idempotency_keys
            WHERE user_id=? AND idempotency_key=?
            FOR UPDATE
            """,
            (user["id"], key.strip()),
        ).fetchone()
        if row is None:
            raise
        if row["request_hash"] != digest:
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key was already used with a different request",
            )
        if row["state"] != "complete":
            raise HTTPException(
                status_code=409,
                detail="A request with this Idempotency-Key is already in progress",
            )
        return row
    return None


def complete_idempotency(
    cur, user: dict, key: str | None, status_code: int, body
) -> None:
    if not key:
        return
    cur.execute(
        """
        UPDATE idempotency_keys
        SET status_code=?, response_body=?, state='complete'
        WHERE user_id=? AND idempotency_key=?
        """,
        (status_code, json.dumps(body, default=str), user["id"], key.strip()),
    )


def replay_response(row) -> JSONResponse:
    body = json.loads(row["response_body"] or "{}")
    return JSONResponse(status_code=int(row["status_code"]), content=body)
