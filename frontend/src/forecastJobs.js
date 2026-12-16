import { authFetch } from "./api";

const FIRST_POLL_MS = 1200;
const MAX_POLL_MS = 5000;

function wait(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = window.setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      window.clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }, { once: true });
  });
}

/**
 * POST a forecast request and resolve with its final result.
 *
 * When forecasts run on the request (tests, a local uvicorn) the API answers
 * 200 or 201 with the run summary. With FORECAST_ASYNC=1, which Compose sets,
 * it answers 202 with a job id, and this polls /forecasts/jobs/{id} until the
 * worker finishes. Either way the caller gets { ok, status, data }.
 */
export async function postForecast(path, payload, { signal, onProgress } = {}) {
  const response = await authFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  const data = await response.json().catch(() => ({}));
  if (response.status !== 202 || !data?.job_id) {
    return { ok: response.ok, status: response.status, data };
  }

  const jobId = data.job_id;
  onProgress?.({ jobId, status: data.status || "queued" });
  let delay = FIRST_POLL_MS;
  for (;;) {
    await wait(delay, signal);
    const poll = await authFetch(`/forecasts/jobs/${encodeURIComponent(jobId)}`, { signal });
    const job = await poll.json().catch(() => ({}));
    if (!poll.ok) return { ok: false, status: poll.status, data: job };
    onProgress?.({ jobId, status: job.status });
    if (job.status === "completed") return { ok: true, status: 200, data: job.result || {} };
    if (job.status === "failed") {
      return { ok: false, status: job.status_code || 500, data: { detail: job.detail } };
    }
    delay = Math.min(MAX_POLL_MS, Math.round(delay * 1.3));
  }
}
