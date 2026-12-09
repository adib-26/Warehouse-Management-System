from contextlib import asynccontextmanager
import logging
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pymysql import MySQLError
from database import DatabaseError, get_db, init_db, request_connection
from config import APP_ENV, get_cors_origins, UPLOAD_DIR, validate_runtime_config
from metrics import record_request, render
from request_context import client_ip, request_id
from routes import products, movements, suppliers, inbound, attachments, customers, outbound, auth, admin, warehouses, forecasting, batches, orders

logger = logging.getLogger("novaledger")


def _configure_logging() -> None:
    if APP_ENV != "production":
        return
    handler = logging.StreamHandler()

    class _JsonFormatter(logging.Formatter):
        def format(self, record):
            import json

            payload = {
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
                "request_id": request_id.get(),
            }
            return json.dumps(payload)

    handler.setFormatter(_JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _configure_logging()
    validate_runtime_config()
    init_db()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    yield

app = FastAPI(title="NovaLedger WMS API", version="4.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Idempotency-Key", "If-Match"],
    expose_headers=["Location", "ETag", "X-Request-ID"],
)


@app.middleware("http")
async def request_scope(request: Request, call_next):
    incoming = request.headers.get("x-request-id") or uuid.uuid4().hex
    request_token = request_id.set(incoming[:64])
    forwarded = request.headers.get("x-forwarded-for", "")
    address = forwarded.split(",")[0].strip() if forwarded else ""
    if not address and request.client is not None:
        address = request.client.host or ""
    ip_token = client_ip.set(address[:64])
    try:
        with request_connection():
            try:
                response = await call_next(request)
            except (DatabaseError, MySQLError):
                logger.exception("Database unavailable")
                response = JSONResponse(status_code=503, content={"detail": "Database unavailable"})
    except DatabaseError:
        logger.exception("Database unavailable")
        response = JSONResponse(status_code=503, content={"detail": "Database unavailable"})
    finally:
        client_ip.reset(ip_token)
        request_id.reset(request_token)
    response.headers["X-Request-ID"] = incoming[:64]
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api"):
        response.headers["Deprecation"] = "true"
        response.headers["Sunset"] = "Wed, 01 Jul 2026 00:00:00 GMT"
        response.headers["Link"] = '</v1>; rel="successor-version"'
    record_request(request.method, request.url.path, response.status_code)
    return response


@app.exception_handler(DatabaseError)
async def database_unavailable(_request: Request, _exc: DatabaseError):
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

V1 = "/v1"

app.include_router(auth.router, prefix=f"{V1}/auth", tags=["Auth"])
app.include_router(products.router, prefix=f"{V1}/products", tags=["Products"])
app.include_router(movements.router, prefix=f"{V1}/movements", tags=["Movements"])
app.include_router(movements.stats_router, prefix=f"{V1}/stats", tags=["Stats"])
app.include_router(suppliers.router, prefix=f"{V1}/suppliers", tags=["Suppliers"])
app.include_router(customers.router, prefix=f"{V1}/customers", tags=["Customers"])
app.include_router(inbound.router, prefix=f"{V1}/inbound-shipments", tags=["Inbound Shipments"])
app.include_router(outbound.router, prefix=f"{V1}/outbound-shipments", tags=["Outbound Shipments"])
app.include_router(warehouses.router, prefix=f"{V1}/warehouses", tags=["Warehouses"])
app.include_router(forecasting.router, prefix=f"{V1}/forecasts", tags=["Forecasting"])
app.include_router(forecasting.compat_router, prefix="/api/forecast", tags=["Forecasting Compatibility"])
app.include_router(products.compat_reorder_router, prefix="/api/products", tags=["Product Reorder Settings Compatibility"])
app.include_router(batches.router, prefix="/api", tags=["Inventory Batches"])
app.include_router(batches.router, prefix="/v1", tags=["Inventory Batches"])
app.include_router(attachments.router, prefix=f"{V1}/attachments", tags=["Attachments"])
app.include_router(orders.router, prefix=V1, tags=["Orders"])
app.include_router(admin.router, prefix=f"{V1}/admin", tags=["Admin"])
app.include_router(admin.audit_router, prefix=f"{V1}/audit-logs", tags=["Audit"])


@app.get("/")
def root():
    return {"status": "NovaLedger API running", "version": "4.0.0", "api": "/v1"}


@app.get("/metrics")
def metrics():
    return PlainTextResponse(render(), media_type="text/plain; version=0.0.4")


@app.get("/health")
def health():
    conn = None
    try:
        conn = get_db()
        conn.execute("SELECT 1").fetchone()
    # get_db() wraps connection errors, but a server can also drop a connection
    # between checkout and this probe. Health checks should consistently report
    # that as an unavailable dependency rather than an application 500.
    except (OSError, DatabaseError, MySQLError):
        raise HTTPException(status_code=503, detail="Database unavailable")
    finally:
        if conn is not None:
            conn.close()
    return {"status": "ok", "database": "ok"}


@app.get(f"{V1}")
def v1_root():
    return {
        "status": "NovaLedger API v1",
        "version": "4.0.0",
        "docs": "/docs",
        "resources": {
            "auth": f"{V1}/auth",
            "products": f"{V1}/products",
            "movements": f"{V1}/movements",
            "stats": f"{V1}/stats",
            "suppliers": f"{V1}/suppliers",
            "customers": f"{V1}/customers",
            "inbound_shipments": f"{V1}/inbound-shipments",
            "outbound_shipments": f"{V1}/outbound-shipments",
            "warehouses": f"{V1}/warehouses",
            "forecasts": f"{V1}/forecasts",
            "batches": "/api/batches",
            "attachments": f"{V1}/attachments",
            "admin": f"{V1}/admin",
            "audit_logs": f"{V1}/audit-logs",
        },
    }
