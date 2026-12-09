import { createContext, useContext, useEffect, useState } from "react";
import { API, authFetch, clearSession, getToken, onSessionExpired, setRefreshToken, setToken } from "./api";
import { responseErrorMessage } from "./format";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [permissions, setPermissions] = useState({});
  const [loading, setLoading] = useState(() => Boolean(getToken()));
  const [sessionError, setSessionError] = useState(null);

  useEffect(() => onSessionExpired(() => {
    setUser(null);
    setPermissions({});
    setLoading(false);
    setSessionError("Your session ended. Sign in again to continue.");
  }), []);

  useEffect(() => {
    if (!getToken()) {
      return undefined;
    }
    let active = true;
    authFetch("/auth/me")
      .then(async (response) => {
        const data = await response.json().catch(() => null);
        if (!active) return;
        if (response.ok && data) {
          setUser(data.user);
          setPermissions(data.permissions);
          setSessionError(null);
        } else if (!response.ok && response.status !== 401) {
          setSessionError("The API is unavailable. Try again in a moment.");
        }
      })
      .catch((error) => {
        if (!active || error?.status === 401) return;
        setSessionError(error.network ? "The API is unavailable. Try again in a moment." : null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const login = async (username, password, otpCode = "") => {
    const res = await fetch(`${API}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password, otp_code: otpCode }),
    });
    if (res.status === 429) {
      throw new Error("Too many sign-in attempts. Wait 15 minutes, then try again.");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(responseErrorMessage(data, "Login failed"));
    setToken(data.token);
    setRefreshToken(data.refresh_token);
    setUser(data.user);
    setPermissions(data.permissions);
    setSessionError(null);
    return data;
  };

  const logout = async () => {
    try {
      await authFetch("/auth/logout", { method: "POST" });
    } catch {
      // Clearing the browser session still signs this tab out.
    }
    clearSession();
    setUser(null);
    setPermissions({});
  };

  const can = (module, action) => !!permissions?.[module]?.[action];

  return (
    <AuthContext.Provider value={{ user, permissions, loading, login, logout, can, sessionError }}>
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  return useContext(AuthContext);
}
