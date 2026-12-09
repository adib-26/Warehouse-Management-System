import os
import secrets
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mysql://novaledger:novaledger@127.0.0.1:3306/novaledger",
).strip()
# An orchestrator can provide the password separately so generated secrets do
# not have to be encoded as URL syntax. DATABASE_URL remains backwards
# compatible for local and existing deployments.
DATABASE_PASSWORD = os.getenv("DATABASE_PASSWORD")
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", BASE_DIR / "uploads")).expanduser()
# Fail closed: an unset environment is production, which refuses the published
# development secret and the published admin password.
APP_ENV = os.getenv("APP_ENV", "production").strip().lower()

_secret = os.getenv("SECRET_KEY")
if _secret is None or not _secret.strip():
    # A development process that forgot SECRET_KEY still must not sign tokens
    # with the secret published in this repository.
    SECRET_KEY = secrets.token_hex(32) if APP_ENV == "development" else ""
else:
    SECRET_KEY = _secret.strip()

INITIAL_ADMIN_USERNAME = os.getenv("INITIAL_ADMIN_USERNAME", "admin").strip()
_admin_password = os.getenv("INITIAL_ADMIN_PASSWORD")
if _admin_password is None:
    # The published password is available only to the isolated test schema.
    INITIAL_ADMIN_PASSWORD = "admin123" if APP_ENV == "test" else ""
else:
    INITIAL_ADMIN_PASSWORD = _admin_password

try:
    MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
except ValueError as exc:
    raise RuntimeError("MAX_UPLOAD_BYTES must be a positive integer") from exc

try:
    MAX_IMPORT_ROWS = int(os.getenv("MAX_IMPORT_ROWS", "5000"))
except ValueError as exc:
    raise RuntimeError("MAX_IMPORT_ROWS must be a positive integer") from exc

try:
    MAX_UNCOMPRESSED_BYTES = int(
        os.getenv("MAX_UNCOMPRESSED_BYTES", str(32 * 1024 * 1024))
    )
except ValueError as exc:
    raise RuntimeError("MAX_UNCOMPRESSED_BYTES must be a positive integer") from exc

PUBLISHED_SECRETS = {
    "novaledger-dev-secret-change-me",
    "replace-with-a-long-random-secret",
}


def get_cors_origins() -> list[str]:
    configured = os.getenv("CORS_ORIGINS", "http://localhost:5173")
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


def validate_runtime_config() -> None:
    if APP_ENV not in {"development", "test", "production"}:
        raise RuntimeError("APP_ENV must be development, test, or production")
    if MAX_UPLOAD_BYTES <= 0:
        raise RuntimeError("MAX_UPLOAD_BYTES must be a positive integer")
    if MAX_IMPORT_ROWS <= 0:
        raise RuntimeError("MAX_IMPORT_ROWS must be a positive integer")
    if MAX_UNCOMPRESSED_BYTES <= 0:
        raise RuntimeError("MAX_UNCOMPRESSED_BYTES must be a positive integer")

    if APP_ENV == "production":
        if (
            len(SECRET_KEY) < 32
            or SECRET_KEY in PUBLISHED_SECRETS
            or SECRET_KEY.lower().startswith(("replace-", "change-"))
        ):
            raise RuntimeError(
                "Production requires a unique SECRET_KEY of at least 32 characters"
            )
        if "*" in get_cors_origins():
            raise RuntimeError("Production CORS_ORIGINS must list explicit origins")
    elif APP_ENV == "test" and len(SECRET_KEY) < 32:
        raise RuntimeError("APP_ENV=test requires SECRET_KEY of at least 32 characters")


def validate_initial_admin_credentials() -> None:
    if not INITIAL_ADMIN_USERNAME:
        raise RuntimeError("INITIAL_ADMIN_USERNAME cannot be empty")
    if not INITIAL_ADMIN_PASSWORD.strip():
        raise RuntimeError("INITIAL_ADMIN_PASSWORD cannot be empty")
    if len(INITIAL_ADMIN_PASSWORD.encode("utf-8")) > 72:
        raise RuntimeError("INITIAL_ADMIN_PASSWORD must be no more than 72 UTF-8 bytes")
    if INITIAL_ADMIN_PASSWORD == "admin123" and APP_ENV != "test":
        raise RuntimeError("admin123 is only allowed when APP_ENV=test")
    if APP_ENV == "production" and (
        len(INITIAL_ADMIN_PASSWORD) < 16
        or INITIAL_ADMIN_PASSWORD.lower().startswith(("change-", "replace-"))
    ):
        raise RuntimeError(
            "Set INITIAL_ADMIN_PASSWORD to a unique password of at least 16 characters before first production startup"
        )
