import { FormEvent, useEffect, useState } from "react";
import { apiFetch, UnauthorizedError } from "../api";
import { DOMAIN_LABELS, DomainKey, SourceItem } from "../types";

type Props = {
  open: boolean;
  onClose: () => void;
  onUnauthorized: () => void;
  onChanged?: () => void;
};

export default function SourcesModal({ open, onClose, onUnauthorized, onChanged }: Props) {
  const [sources, setSources] = useState<SourceItem[]>([]);
  const [name, setName] = useState("");
  const [sourceType, setSourceType] = useState<"search_query" | "rss">("search_query");
  const [value, setValue] = useState("");
  const [domain, setDomain] = useState<Exclude<DomainKey, "all">>("ethiopia_business");
  const [error, setError] = useState("");

  async function loadSources() {
    try {
      const res = await apiFetch("/api/sources");
      const data = await res.json();
      setSources(data.items ?? []);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }

  useEffect(() => {
    if (open) loadSources();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  async function handleAdd(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const res = await apiFetch("/api/sources", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, source_type: sourceType, value, domain }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Could not add source");
        return;
      }
      setName("");
      setValue("");
      setSources((prev) => [...prev, data]);
      onChanged?.();
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }

  async function handleToggle(id: number) {
    try {
      const res = await apiFetch(`/api/sources/${id}/toggle`, { method: "PATCH" });
      if (!res.ok) return;
      const updated = await res.json();
      setSources((prev) => prev.map((s) => (s.id === id ? updated : s)));
      onChanged?.();
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }

  async function handleDelete(id: number) {
    try {
      const res = await apiFetch(`/api/sources/${id}`, { method: "DELETE" });
      if (!res.ok) return;
      setSources((prev) => prev.filter((s) => s.id !== id));
      onChanged?.();
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-[2px] p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-2xl border p-6 shadow-xl max-h-[85vh] flex flex-col"
        style={{
          backgroundColor: "var(--bg-card)",
          borderColor: "var(--border)",
          color: "var(--ink)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          className="flex items-start justify-between border-b pb-4 mb-4"
          style={{ borderColor: "var(--border)" }}
        >
          <div>
            <h2 className="font-serif-display text-2xl font-medium tracking-tight">
              Sources &amp; Watchlist
            </h2>
            <p className="text-xs mt-1" style={{ color: "var(--ink-muted)" }}>
              RSS feeds and web search topics pulled whenever you sync.
            </p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg px-2.5 py-1 text-sm transition hover:opacity-80"
            style={{ color: "var(--ink-muted)" }}
            aria-label="Close modal"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleAdd} className="grid gap-2.5 sm:grid-cols-2 mb-5">
          <input
            type="text"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Name (e.g. Shega Media)"
            className="rounded-xl border px-3 py-2 text-sm focus:outline-none"
            style={{
              backgroundColor: "var(--bg)",
              borderColor: "var(--border-strong)",
              color: "var(--ink)",
            }}
          />
          <div className="flex gap-2">
            <select
              value={sourceType}
              onChange={(e) => setSourceType(e.target.value as "search_query" | "rss")}
              className="rounded-xl border px-2.5 py-2 text-sm focus:outline-none"
              style={{
                backgroundColor: "var(--bg)",
                borderColor: "var(--border-strong)",
                color: "var(--ink)",
              }}
            >
              <option value="search_query">Search</option>
              <option value="rss">RSS</option>
            </select>
            <select
              value={domain}
              onChange={(e) => setDomain(e.target.value as Exclude<DomainKey, "all">)}
              className="flex-1 rounded-xl border px-2.5 py-2 text-sm focus:outline-none"
              style={{
                backgroundColor: "var(--bg)",
                borderColor: "var(--border-strong)",
                color: "var(--ink)",
              }}
            >
              {Object.entries(DOMAIN_LABELS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <input
            type="text"
            required
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder={
              sourceType === "rss"
                ? "https://example.com/feed.xml"
                : "Keywords (e.g. Ethiopia fintech AI)"
            }
            className="sm:col-span-2 rounded-xl border px-3 py-2 text-sm focus:outline-none"
            style={{
              backgroundColor: "var(--bg)",
              borderColor: "var(--border-strong)",
              color: "var(--ink)",
            }}
          />
          {error && <p className="sm:col-span-2 text-xs text-rose-600">{error}</p>}
          <button
            type="submit"
            className="sm:col-span-2 rounded-xl py-2 text-sm font-medium transition cursor-pointer"
            style={{
              backgroundColor: "var(--accent)",
              color: "var(--accent-ink)",
            }}
          >
            Add source
          </button>
        </form>

        <div className="overflow-y-auto space-y-2 pr-1">
          {sources.map((src) => (
            <div
              key={src.id}
              className="flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5"
              style={{
                backgroundColor: "var(--bg)",
                borderColor: "var(--border)",
              }}
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium truncate">{src.name}</span>
                  <span
                    className="rounded-md px-1.5 py-0.5 text-[10px] font-medium uppercase"
                    style={{
                      backgroundColor: "var(--bg-soft)",
                      color: "var(--ink-muted)",
                    }}
                  >
                    {src.source_type === "rss" ? "RSS" : "Search"}
                  </span>
                  <span
                    className="text-[11px]"
                    style={{ color: "var(--accent)" }}
                  >
                    {DOMAIN_LABELS[src.domain]}
                  </span>
                </div>
                <p className="text-xs truncate mt-0.5" style={{ color: "var(--ink-muted)" }}>
                  {src.value}
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  onClick={() => handleToggle(src.id)}
                  className="rounded-lg border px-2.5 py-1 text-xs font-medium transition cursor-pointer"
                  style={
                    src.enabled
                      ? {
                          backgroundColor: "var(--accent-soft)",
                          borderColor: "transparent",
                          color: "var(--accent)",
                        }
                      : {
                          backgroundColor: "transparent",
                          borderColor: "var(--border)",
                          color: "var(--ink-muted)",
                        }
                  }
                >
                  {src.enabled ? "Active" : "Paused"}
                </button>
                <button
                  onClick={() => handleDelete(src.id)}
                  className="rounded-lg px-2 py-1 text-xs transition hover:text-rose-600 cursor-pointer"
                  style={{ color: "var(--ink-muted)" }}
                >
                  Remove
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
