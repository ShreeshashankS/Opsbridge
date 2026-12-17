/** Sign-in screen. */

import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useAuth } from "../../lib/auth";

export function LoginPage(): JSX.Element {
  const { login, status, error } = useAuth();
  const location = useLocation();

  const [email, setEmail] = useState("supervisor@opsbridge.dev");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const from = (location.state as { from?: string } | null)?.from ?? "/tickets";

  if (status === "authenticated") {
    return <Navigate to={from} replace />;
  }

  async function handleSubmit(event: FormEvent): Promise<void> {
    event.preventDefault();
    setSubmitting(true);
    try {
      await login(email, password);
    } catch {
      // The error is already on the context and rendered below.
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-full items-center justify-center px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="mb-8">
          <h1 className="text-xl font-semibold tracking-tight">OpsBridge</h1>
          <p className="mt-1 text-sm" style={{ color: "var(--text-secondary)" }}>
            Sign in to review and route customer tickets.
          </p>
        </div>

        <form className="card space-y-4 p-6" onSubmit={(event) => void handleSubmit(event)}>
          <div>
            <label htmlFor="email" className="mb-1 block text-xs font-medium">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              required
              className="input w-full"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </div>

          <div>
            <label htmlFor="password" className="mb-1 block text-xs font-medium">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              className="input w-full"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>

          {error && (
            <p className="text-sm" role="alert" style={{ color: "var(--status-critical)" }}>
              {error}
            </p>
          )}

          <button type="submit" className="btn btn-primary w-full" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <p className="mt-6 text-xs leading-relaxed" style={{ color: "var(--text-secondary)" }}>
          Seeded accounts: <code>supervisor@opsbridge.dev</code>,{" "}
          <code>agent@opsbridge.dev</code> or <code>admin@opsbridge.dev</code>. The
          passwords are set by <code>make seed</code>.
        </p>
      </div>
    </div>
  );
}
