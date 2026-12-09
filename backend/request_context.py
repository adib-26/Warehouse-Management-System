"""Per-request values that route code can read without a Request argument."""

from contextvars import ContextVar

client_ip: ContextVar[str] = ContextVar("novaledger_client_ip", default="")
request_id: ContextVar[str] = ContextVar("novaledger_request_id", default="")
