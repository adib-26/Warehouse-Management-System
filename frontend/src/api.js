const apiBase = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");
export const API_ROOT = apiBase;
export const API = `${apiBase}/v1`;

const SESSION_EVENT = "novaledger:session-expired";

export function getToken() {
  return localStorage.getItem("token");
}

export function getRefreshToken() {
  return localStorage.getItem("refreshToken");
}

export function setToken(token) {
  if (token) localStorage.setItem("token", token);
  else localStorage.removeItem("token");
}

export function setRefreshToken(token) {
  if (token) localStorage.setItem("refreshToken", token);
  else localStorage.removeItem("refreshToken");
}

export function clearSession() {
  setToken(null);
  setRefreshToken(null);
}

export function newIdempotencyKey() {
  return crypto.randomUUID();
}

let refreshPromise = null;

async function refreshAccessToken() {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return false;
  if (!refreshPromise) {
    refreshPromise = fetch(`${API}/auth/refresh`, {
      method: "POST",
      headers: { Authorization: `Bearer ${refreshToken}` },
    })
      .then(async (res) => {
        if (!res.ok) return false;
        const data = await res.json();
        setToken(data.token);
        setRefreshToken(data.refresh_token);
        return true;
      })
      .catch(() => false)
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

function expireSession() {
  clearSession();
  window.dispatchEvent(new CustomEvent(SESSION_EVENT));
}

export function onSessionExpired(listener) {
  window.addEventListener(SESSION_EVENT, listener);
  return () => window.removeEventListener(SESSION_EVENT, listener);
}

export async function authFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let res;
  try {
    res = await fetch(`${API}${path}`, { ...options, headers });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    const network = new Error("Could not reach the API.");
    network.cause = error;
    network.network = true;
    throw network;
  }

  if (res.status === 401 && !options._retry && path !== "/auth/refresh" && path !== "/auth/login") {
    const refreshed = await refreshAccessToken();
    if (refreshed) return authFetch(path, { ...options, _retry: true });
    expireSession();
    const unauthorized = new Error("Unauthorized");
    unauthorized.status = 401;
    throw unauthorized;
  }
  return res;
}

export async function readJson(res) {
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, data };
}

export async function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename || "download";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function downloadAttachment(id, filename) {
  const res = await authFetch(`/attachments/${id}`);
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const error = new Error(data.detail || "Could not download the file.");
    error.status = res.status;
    throw error;
  }
  await saveBlob(await res.blob(), filename);
}
