import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { motion as Motion } from "motion/react";
import { useAuth } from "../AuthContext";
import BrandMark from "../components/BrandMark";
import InlineAlert from "../components/InlineAlert";
import ThemeToggle from "../components/ThemeToggle";
import { ease, fadeUp, stagger } from "../motionTokens";

export default function Login() {
  const { login, sessionError } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username, password, otpCode);
      const next = location.state?.from;
      const destination = typeof next === "string" && next.startsWith("/") && next !== "/login"
        ? next
        : `${location.pathname}${location.search}`;
      navigate(destination === "/login" ? "/dashboard" : destination, { replace: true });
    } catch (err) {
      setError(err.message || "Login failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Motion.div className="login" initial="hidden" animate="show" variants={stagger}>
      <Motion.header className="login__brand" variants={fadeUp} transition={{ duration: 0.36, ease }}>
        <BrandMark size={76} />
        <p className="login__wordmark">
          <span className="wordmark__nova">Nova</span><span className="wordmark__ledger">Ledger</span>
        </p>
        <p className="login__tagline">Warehouse management</p>
        <Motion.div
          className="hazard-stripe login__edge"
          aria-hidden="true"
          initial={{ scaleY: 0 }}
          animate={{ scaleY: 1 }}
          transition={{ duration: 0.45, delay: 0.12, ease }}
          style={{ transformOrigin: "top center" }}
        />
      </Motion.header>

      <Motion.main className="login__main" variants={fadeUp} transition={{ duration: 0.36, ease }}>
        <div className="login__theme"><ThemeToggle /></div>
        <div className="login__box">
          <h1 className="login__title">Sign in</h1>
          <p className="login__hint">Use your NovaLedger username and password.</p>

          <InlineAlert style={{ marginBottom: 16 }}>{error || sessionError}</InlineAlert>

          <form onSubmit={handleSubmit} className="login__form">
            <div className="input-group">
              <label className="input-label" htmlFor="login-username">Username</label>
              <input
                id="login-username"
                className="input"
                value={username}
                onChange={e => setUsername(e.target.value)}
                autoFocus
                autoComplete="username"
                required
              />
            </div>
            <div className="input-group">
              <label className="input-label" htmlFor="login-password">Password</label>
              <input
                id="login-password"
                className="input"
                type="password"
                value={password}
                onChange={e => setPassword(e.target.value)}
                autoComplete="current-password"
                required
              />
            </div>
            <div className="input-group">
              <label className="input-label" htmlFor="login-otp">Authenticator code</label>
              <input
                id="login-otp"
                className="input"
                inputMode="numeric"
                autoComplete="one-time-code"
                value={otpCode}
                onChange={e => setOtpCode(e.target.value)}
                placeholder="Only if your account uses one"
              />
            </div>
            <Motion.button
              type="submit"
              className="btn btn-primary"
              disabled={submitting || !username || !password}
              style={{ marginTop: 6 }}
              whileTap={submitting ? undefined : { scale: 0.985 }}
            >
              {submitting ? "Signing in..." : "Sign In"}
            </Motion.button>
          </form>
        </div>
      </Motion.main>
    </Motion.div>
  );
}
