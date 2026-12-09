"""Run forecast handlers off the request thread outside the test suite.

Tests keep the historical synchronous response. Production returns 202 and the
UI polls ``GET /v1/forecasts/jobs/{id}``. One process holds the job table, so
the API container stays on a single Uvicorn worker.
"""

from concurrent.futures import ThreadPoolExecutor
import os
import threading
import uuid

from fastapi import HTTPException
from fastapi.responses import JSONResponse


_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="forecast")
_state = threading.local()
_jobs = {}
_guard = threading.Lock()
_MAX_PER_USER = 2


def forecasts_are_inline() -> bool:
    """Keep the request thread unless the process is explicitly told to queue.

    Compose sets FORECAST_ASYNC=1. Tests and a local uvicorn stay synchronous so
    a forecast response still contains the run summary.
    """
    return os.getenv("FORECAST_ASYNC") != "1"


def in_forecast_worker() -> bool:
    return bool(getattr(_state, "inside", False))


def dispatch_forecast(user: dict, fn):
    """Queue ``fn`` unless this process is already inside a forecast worker or a test."""
    if forecasts_are_inline() or getattr(_state, "inside", False):
        return fn()

    def execute():
        _state.inside = True
        try:
            return fn()
        finally:
            _state.inside = False

    return schedule_forecast(user, execute)


def schedule_forecast(user: dict, fn):
    if forecasts_are_inline():
        return fn()
    user_id = int(user["id"])
    with _guard:
        active = [
            job
            for job in _jobs.values()
            if job.get("user_id") == user_id
            and job.get("status") in {"queued", "running"}
        ]
        if len(active) >= _MAX_PER_USER:
            raise HTTPException(
                status_code=429,
                detail="Too many forecasts are already running for this account. Retry shortly.",
            )
        job_id = uuid.uuid4().hex
        _jobs[job_id] = {
            "status": "queued",
            "user_id": user_id,
            "result": None,
            "detail": None,
        }

    def work():
        with _guard:
            _jobs[job_id]["status"] = "running"
        try:
            result = fn()
            body = result
            if isinstance(result, JSONResponse):
                body = {"status_code": result.status_code}
            with _guard:
                _jobs[job_id]["status"] = "completed"
                _jobs[job_id]["result"] = body
        except HTTPException as exc:
            with _guard:
                _jobs[job_id]["status"] = "failed"
                _jobs[job_id]["detail"] = exc.detail
                _jobs[job_id]["status_code"] = exc.status_code
        except Exception as exc:  # noqa: BLE001 - the job row must record the failure
            with _guard:
                _jobs[job_id]["status"] = "failed"
                _jobs[job_id]["detail"] = "The forecast failed. Start it again."
                _jobs[job_id]["status_code"] = 500
                _jobs[job_id]["error"] = str(exc)

    _executor.submit(work)
    return JSONResponse(status_code=202, content={"job_id": job_id, "status": "queued"})


def get_job(job_id: str, user: dict) -> dict:
    with _guard:
        job = _jobs.get(job_id)
        if job is None or job.get("user_id") != int(user["id"]):
            raise HTTPException(status_code=404, detail="Forecast job not found")
        payload = {
            "job_id": job_id,
            "status": job["status"],
        }
        if job["status"] == "completed":
            payload["result"] = job["result"]
        if job["status"] == "failed":
            payload["detail"] = job.get("detail")
            payload["status_code"] = job.get("status_code", 500)
        return payload
