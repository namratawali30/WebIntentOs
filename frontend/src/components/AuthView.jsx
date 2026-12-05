import { useState } from "react";
import { Lock, LogIn, ShieldCheck, UserPlus, Workflow } from "lucide-react";

const AuthView = ({ onLogin, onRegister, busy, error, notice }) => {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [localError, setLocalError] = useState("");

  const isRegister = mode === "register";

  const handleModeChange = (nextMode) => {
    setMode(nextMode);
    setLocalError("");
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setLocalError("");

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setLocalError("Please enter a valid email address.");
      return;
    }

    if (isRegister && password.length < 12) {
      setLocalError("Password must be at least 12 characters long.");
      return;
    }

    if (!password) {
      setLocalError("Please enter your password.");
      return;
    }

    if (isRegister) {
      await onRegister(trimmedEmail, password);
    } else {
      await onLogin(trimmedEmail, password);
    }
  };

  const displayError = localError || error;

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-header">
          <div className="brand-icon auth-brand-icon">
            <Workflow size={22} />
          </div>

          <div>
            <span className="eyebrow">WEBINTENTOS WORKSPACE</span>
            <h1>{isRegister ? "Create an account" : "Sign in to continue"}</h1>
            <p>
              Controlled natural-language operational workflow automation.
            </p>
          </div>
        </div>

        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={!isRegister}
            className={`auth-tab ${!isRegister ? "active" : ""}`}
            onClick={() => handleModeChange("login")}
            disabled={busy}
          >
            <LogIn size={15} />
            Sign in
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={isRegister}
            className={`auth-tab ${isRegister ? "active" : ""}`}
            onClick={() => handleModeChange("register")}
            disabled={busy}
          >
            <UserPlus size={15} />
            Register
          </button>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="auth-field">
            <label htmlFor="auth-email">Work email</label>
            <input
              id="auth-email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="operator@company.com"
              disabled={busy}
              required
            />
          </div>

          <div className="auth-field">
            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              type="password"
              autoComplete={isRegister ? "new-password" : "current-password"}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder={
                isRegister
                  ? "At least 12 characters"
                  : "Enter your password"
              }
              minLength={isRegister ? 12 : 1}
              maxLength={128}
              disabled={busy}
              required
            />
          </div>

          {notice && (
            <div className="notice-message" role="status">
              {notice}
            </div>
          )}

          {displayError && (
            <div className="error-message" role="alert">
              {displayError}
            </div>
          )}

          <button
            className="primary-button auth-submit"
            type="submit"
            disabled={busy}
          >
            <Lock size={15} />
            {busy
              ? isRegister
                ? "Creating account..."
                : "Signing in..."
              : isRegister
                ? "Create account"
                : "Sign in"}
          </button>
        </form>

        <div className="auth-security-note">
          <ShieldCheck size={16} />
          <span>
            Every workflow is owner-scoped and requires explicit approval before execution.
          </span>
        </div>
      </div>
    </div>
  );
};

export default AuthView;
