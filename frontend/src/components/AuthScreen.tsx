import { FormEvent, useState } from "react";
import { apiUrl } from "../api";
import { UserProfile, UserQuotas } from "../types";
import BrandMark from "./BrandMark";

type Props = {
  registrationEnabled: boolean;
  onAuthenticated: (user: UserProfile, quotas: UserQuotas) => void;
};

export default function AuthScreen({ registrationEnabled, onAuthenticated }: Props) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const endpoint = mode === "register" ? "/api/auth/register" : "/api/auth/login";
      const payload =
        mode === "register"
          ? { display_name: displayName.trim(), email: email.trim(), password }
          : { email: email.trim(), password };
      const res = await fetch(apiUrl(endpoint), {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      onAuthenticated(data.user, data.quotas);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div
      className="min-h-screen flex items-center justify-center p-4"
      style={{ backgroundColor: "var(--bg)", color: "var(--ink)" }}
    >
      <div
        className="w-full max-w-sm rounded-3xl border p-7 shadow-sm space-y-5"
        style={{
          backgroundColor: "var(--bg-card)",
          borderColor: "var(--border)",
        }}
      >
        <div className="flex flex-col items-center text-center gap-2">
          <BrandMark size={30} />
          <h1 className="font-serif-display text-2xl font-medium">
            {mode === "register" ? "Create your account" : "Sign in to Abiye Agent"}
          </h1>
          <p className="text-xs leading-relaxed" style={{ color: "var(--ink-muted)" }}>
            Your personal workspace for AI, cybersecurity, and Ethiopia tech research.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          {mode === "register" && (
            <input
              type="text"
              required
              minLength={2}
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Full name"
              autoComplete="name"
              className="w-full rounded-xl border px-3.5 py-2.5 text-sm focus:outline-none"
              style={{
                backgroundColor: "var(--bg)",
                borderColor: "var(--border-strong)",
                color: "var(--ink)",
              }}
            />
          )}

          <input
            type="email"
            required
            autoFocus
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Email address"
            autoComplete="email"
            className="w-full rounded-xl border px-3.5 py-2.5 text-sm focus:outline-none"
            style={{
              backgroundColor: "var(--bg)",
              borderColor: "var(--border-strong)",
              color: "var(--ink)",
            }}
          />

          <input
            type="password"
            required
            minLength={mode === "register" ? 8 : 1}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={mode === "register" ? "Password (min. 8 characters)" : "Password"}
            autoComplete={mode === "register" ? "new-password" : "current-password"}
            className="w-full rounded-xl border px-3.5 py-2.5 text-sm focus:outline-none"
            style={{
              backgroundColor: "var(--bg)",
              borderColor: "var(--border-strong)",
              color: "var(--ink)",
            }}
          />

          {error && <p className="text-xs text-rose-600">{error}</p>}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-xl py-2.5 text-sm font-medium cursor-pointer transition disabled:opacity-50"
            style={{
              backgroundColor: "var(--accent)",
              color: "var(--accent-ink)",
            }}
          >
            {loading
              ? mode === "register"
                ? "Creating account…"
                : "Signing in…"
              : mode === "register"
              ? "Create account"
              : "Sign in"}
          </button>
        </form>

        {registrationEnabled && (
          <div className="pt-1 text-center text-xs" style={{ color: "var(--ink-muted)" }}>
            {mode === "register" ? (
              <>
                Already have an account?{" "}
                <button
                  type="button"
                  onClick={() => {
                    setMode("login");
                    setError("");
                  }}
                  className="font-medium underline cursor-pointer"
                  style={{ color: "var(--ink)" }}
                >
                  Sign in
                </button>
              </>
            ) : (
              <>
                New here?{" "}
                <button
                  type="button"
                  onClick={() => {
                    setMode("register");
                    setError("");
                  }}
                  className="font-medium underline cursor-pointer"
                  style={{ color: "var(--ink)" }}
                >
                  Create an account
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
