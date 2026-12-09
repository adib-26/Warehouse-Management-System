"""RFC 6238 TOTP (SHA-1, 30-second step, 6 digits) without an extra dependency."""

import base64
import hashlib
import hmac
import os
import struct
import time


def generate_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode("ascii").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    padded = secret.strip().upper()
    padded += "=" * (-len(padded) % 8)
    return base64.b32decode(padded, casefold=True)


def hotp(secret: bytes, counter: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


def verify_totp(
    secret: str, code: str, *, now: float | None = None, window: int = 1
) -> bool:
    digits = "".join(character for character in str(code or "") if character.isdigit())
    if len(digits) != 6:
        return False
    try:
        key = _decode_secret(secret)
    except Exception:
        return False
    counter = int((time.time() if now is None else now) // 30)
    for offset in range(-window, window + 1):
        if hmac.compare_digest(hotp(key, counter + offset), digits):
            return True
    return False


def provisioning_uri(secret: str, username: str, issuer: str = "NovaLedger") -> str:
    label = f"{issuer}:{username}"
    return f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30"
