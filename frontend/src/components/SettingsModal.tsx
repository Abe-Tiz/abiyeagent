import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch, UnauthorizedError } from "../api";
import { ApiKeyStatus, UserProfile, UserQuotas } from "../types";

type Props = {
  open: boolean;
  user: UserProfile;
  quotas: UserQuotas | null;
  onClose: () => void;
  onKeysChanged: () => void;
  onUnauthorized: () => void;
};

const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Google Gemini",
  openai: "OpenAI ChatGPT",
  deepseek: "DeepSeek",
  anthropic: "Anthropic Claude",
};

const QUOTA_LABELS: { key: keyof UserQuotas; label: string }[] = [
  { key: "research", label: "Research chats / day" },
  { key: "deep_dive", label: "Deep dives / day" },
  { key: "sync", label: "Feed syncs / day" },
];

export default function SettingsModal({
  open,
  user,
  quotas,
  onClose,
  onKeysChanged,
  onUnauthorized,
}: Props) {
  const [keys, setKeys] = useState<ApiKeyStatus[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [savingProvider, setSavingProvider] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");

  const loadKeys = useCallback(async () => {
    try {
      const res = await apiFetch("/api/settings/api-keys");
      if (!res.ok) return;
      const data = await res.json();
      setKeys(data.items ?? []);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }, [onUnauthorized]);

  useEffect(() => {
    if (open) {
      setStatusMsg("");
      setErrorMsg("");
      loadKeys();
    }
  }, [open, loadKeys]);

  if (!open) return null;

  async function handleSave(e: FormEvent, provider: string) {
    e.preventDefault();
    const apiKey = (drafts[provider] || "").trim();
    if (apiKey.length < 8) {
      setErrorMsg("Please enter a valid API key.");
      return;
    }
    setSavingProvider(provider);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await apiFetch("/api/settings/api-keys", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider, api_key: apiKey }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setDrafts((prev) => ({ ...prev, [provider]: "" }));
      setStatusMsg(`Saved ${PROVIDER_LABELS[provider] || provider} key.`);
      await loadKeys();
      onKeysChanged();
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setErrorMsg(err instanceof Error ? err.message : "Failed to save key.");
    } finally {
      setSavingProvider(null);
    }
  }

  async function handleRemove(provider: string) {
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await apiFetch(`/api/settings/api-keys/${provider}`, {
        method: "DELETE",
      });
      if (!res.ok) return;
      setStatusMsg(`Removed ${PROVIDER_LABELS[provider] || provider} key.`);
      await loadKeys();
      onKeysChanged();
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div
        className="w-full max-w-xl max-h-[85vh] overflow-y-auto rounded-3xl border p-6 shadow-xl space-y-6"
        style={{
          backgroundColor: "var(--bg-card)",
          borderColor: "var(--border-strong)",
          color: "var(--ink)",
        }}
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="font-serif-display text-2xl font-medium">Account & API Keys</h2>
            <p className="text-xs mt-1" style={{ color: "var(--ink-muted)" }}>
              {user.display_name} · {user.email}{" "}
              <span
                className="ml-1 rounded px-1.5 py-0.5 text-[10px] font-medium uppercase"
                style={{ backgroundColor: "var(--bg-soft)", color: "var(--ink-secondary)" }}
              >
                {user.role}
              </span>
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg px-2 py-1 text-sm cursor-pointer hover:opacity-75"
            style={{ color: "var(--ink-muted)" }}
            aria-label="Close settings"
          >
            ✕
          </button>
        </div>

        {/* Daily Quotas */}
        {quotas && (
          <div className="space-y-2.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider" style={{ color: "var(--ink-muted)" }}>
              Daily Usage (Shared Server Keys)
            </h3>
            <div className="grid sm:grid-cols-3 gap-2.5">
              {QUOTA_LABELS.map(({ key, label }) => {
                const q = quotas[key];
                const unlimited = q.limit === 0;
                const pct = unlimited ? 0 : Math.min(100, Math.round((q.used / q.limit) * 100));
                return (
                  <div
                    key={key}
                    className="rounded-2xl border p-3 space-y-1.5"
                    style={{ backgroundColor: "var(--bg)", borderColor: "var(--border)" }}
                  >
                    <p className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
                      {label}
                    </p>
                    <p className="text-sm font-semibold">
                      {unlimited ? `${q.used} / ∞` : `${q.used} / ${q.limit}`}
                    </p>
                    {!unlimited && (
                      <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: "var(--bg-soft)" }}>
                        <div
                          className="h-full rounded-full transition-all"
                          style={{
                            width: `${pct}%`,
                            backgroundColor: pct >= 90 ? "#e11d48" : "var(--accent)",
                          }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* BYOK API Keys */}
        <div className="space-y-3">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider" style={{ color: "var(--ink-muted)" }}>
              Bring Your Own API Keys (BYOK)
            </h3>
            <p className="text-xs mt-1 leading-relaxed" style={{ color: "var(--ink-muted)" }}>
              Keys are encrypted at rest on the server and never shown again. Using your own key unlocks that provider and bypasses daily server limits.
            </p>
          </div>

          {statusMsg && <p className="text-xs text-emerald-600">{statusMsg}</p>}
          {errorMsg && <p className="text-xs text-rose-600">{errorMsg}</p>}

          <div className="space-y-2.5">
            {keys.map((item) => (
              <form
                key={item.provider}
                onSubmit={(e) => handleSave(e, item.provider)}
                className="rounded-2xl border p-3.5 space-y-2"
                style={{ backgroundColor: "var(--bg)", borderColor: "var(--border)" }}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium">
                      {PROVIDER_LABELS[item.provider] || item.provider}
                    </span>
                    {item.configured ? (
                      <span
                        className="rounded-full px-2 py-0.5 text-[10px] font-medium"
                        style={{ backgroundColor: "var(--accent-soft)", color: "var(--accent)" }}
                      >
                        BYOK active ({item.key_hint})
                      </span>
                    ) : item.server_configured ? (
                      <span
                        className="rounded-full px-2 py-0.5 text-[10px]"
                        style={{ backgroundColor: "var(--bg-soft)", color: "var(--ink-muted)" }}
                      >
                        Using shared key
                      </span>
                    ) : (
                      <span
                        className="rounded-full px-2 py-0.5 text-[10px]"
                        style={{ backgroundColor: "var(--bg-soft)", color: "var(--ink-muted)" }}
                      >
                        Not configured
                      </span>
                    )}
                  </div>
                  {item.configured && (
                    <button
                      type="button"
                      onClick={() => handleRemove(item.provider)}
                      className="text-xs text-rose-600 hover:underline cursor-pointer"
                    >
                      Remove
                    </button>
                  )}
                </div>

                <div className="flex gap-2">
                  <input
                    type="password"
                    value={drafts[item.provider] || ""}
                    onChange={(e) =>
                      setDrafts((prev) => ({ ...prev, [item.provider]: e.target.value }))
                    }
                    placeholder={
                      item.configured ? "Replace saved key…" : `Paste ${PROVIDER_LABELS[item.provider]} API key…`
                    }
                    className="flex-1 rounded-xl border px-3 py-1.5 text-xs focus:outline-none"
                    style={{
                      backgroundColor: "var(--bg-card)",
                      borderColor: "var(--border-strong)",
                      color: "var(--ink)",
                    }}
                  />
                  <button
                    type="submit"
                    disabled={savingProvider === item.provider || !(drafts[item.provider] || "").trim()}
                    className="rounded-xl px-3.5 py-1.5 text-xs font-medium cursor-pointer disabled:opacity-45"
                    style={{
                      backgroundColor: "var(--accent)",
                      color: "var(--accent-ink)",
                    }}
                  >
                    {savingProvider === item.provider ? "Saving…" : "Save"}
                  </button>
                </div>
              </form>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
