"""Small Prometheus text exposition without an extra process or dependency."""

from threading import Lock

_lock = Lock()
_requests = {}


def record_request(method: str, path: str, status: int) -> None:
    # Collapse ids so a busy catalog cannot create one series per row.
    parts = []
    for part in path.split("/"):
        parts.append(":id" if part.isdigit() else part)
    key = (method, "/".join(parts) or "/", int(status))
    with _lock:
        _requests[key] = _requests.get(key, 0) + 1


def render() -> str:
    lines = [
        "# HELP novaledger_http_requests_total HTTP responses by method, path, and status.",
        "# TYPE novaledger_http_requests_total counter",
    ]
    with _lock:
        items = list(_requests.items())
    for (method, path, status), count in sorted(items):
        lines.append(
            "novaledger_http_requests_total"
            f'{{method="{method}",path="{path}",status="{status}"}} {count}'
        )
    lines.append("")
    return "\n".join(lines)
