import { useState } from "react";
import { apiFetch, UnauthorizedError } from "../api";
import { Brief, DeepDiveResult, DOMAIN_LABELS } from "../types";

type Props = {
  item: Brief;
  selectedModel?: string;
  onBookmark: (id: number) => void;
  onDelete: (id: number) => void;
  onAskAgent: (brief: Brief) => void;
  onUnauthorized: () => void;
};

export default function BriefCard({
  item,
  selectedModel,
  onBookmark,
  onDelete,
  onAskAgent,
  onUnauthorized,
}: Props) {
  const [deepDive, setDeepDive] = useState<DeepDiveResult | null>(null);
  const [hasCached, setHasCached] = useState<boolean>(Boolean(item.has_deep_dive));
  const [loadingDive, setLoadingDive] = useState(false);
  const [diveError, setDiveError] = useState("");
  const [expanded, setExpanded] = useState(false);

  async function handleDeepDive(forceRefresh = false) {
    if (deepDive && !forceRefresh) {
      setExpanded((v) => !v);
      return;
    }
    setLoadingDive(true);
    setDiveError("");
    try {
      const res = await apiFetch(`/api/briefs/${item.id}/deep-dive`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: selectedModel || undefined,
          refresh: forceRefresh,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setDeepDive(data);
      setHasCached(true);
      setExpanded(true);
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setDiveError(err instanceof Error ? err.message : "Deep dive failed.");
    } finally {
      setLoadingDive(false);
    }
  }

  return (
    <article
      className="flex flex-col rounded-2xl border p-5 transition"
      style={{
        backgroundColor: "var(--bg-card)",
        borderColor: "var(--border)",
      }}
    >
      <div className="flex items-center justify-between gap-2 text-xs mb-2">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className="font-medium shrink-0"
            style={{ color: "var(--accent)" }}
          >
            {DOMAIN_LABELS[item.domain]}
          </span>
          <span style={{ color: "var(--border-strong)" }}>·</span>
          <span className="truncate" style={{ color: "var(--ink-muted)" }}>
            {item.source}
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <span
            className="rounded-full px-2 py-0.5 text-[11px] font-medium"
            style={
              item.relevance_score >= 4
                ? {
                    backgroundColor: "var(--accent-soft)",
                    color: "var(--accent)",
                  }
                : {
                    backgroundColor: "var(--bg-soft)",
                    color: "var(--ink-muted)",
                  }
            }
          >
            {item.relevance_score}/5
          </span>
          <button
            onClick={() => onBookmark(item.id)}
            className="text-base leading-none transition cursor-pointer"
            style={{
              color: item.bookmarked ? "var(--accent)" : "var(--border-strong)",
            }}
            title={item.bookmarked ? "Remove bookmark" : "Save brief"}
          >
            {item.bookmarked ? "★" : "☆"}
          </button>
          <button
            onClick={() => onDelete(item.id)}
            className="text-xs transition hover:text-rose-600 cursor-pointer px-0.5"
            style={{ color: "var(--ink-muted)" }}
            title="Delete brief"
          >
            ✕
          </button>
        </div>
      </div>

      <a
        href={item.url}
        target="_blank"
        rel="noreferrer"
        className="font-serif-display text-xl leading-snug font-medium hover:underline underline-offset-4 decoration-[var(--accent)] mb-2"
        style={{ color: "var(--ink)" }}
      >
        {item.title}
      </a>

      <p
        className="text-sm leading-relaxed mb-3.5 flex-1"
        style={{ color: "var(--ink-secondary)" }}
      >
        {item.summary}
      </p>

      <div
        className="rounded-xl px-3.5 py-2.5 text-xs leading-relaxed mb-3.5"
        style={{
          backgroundColor: "var(--bg-soft)",
          color: "var(--ink-secondary)",
        }}
      >
        <span className="font-semibold" style={{ color: "var(--ink)" }}>
          Takeaway:{" "}
        </span>
        {item.career_takeaway}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span style={{ color: "var(--ink-muted)" }}>
          {item.published_at ? item.published_at.slice(0, 16) : "Recent"}
        </span>

        <div className="flex items-center gap-3">
          <button
            onClick={() => onAskAgent(item)}
            className="font-medium transition hover:underline underline-offset-4 cursor-pointer"
            style={{ color: "var(--ink-secondary)" }}
          >
            Ask in chat
          </button>
          <button
            onClick={() => handleDeepDive(false)}
            disabled={loadingDive}
            className="font-medium transition hover:underline underline-offset-4 disabled:opacity-50 cursor-pointer"
            style={{ color: "var(--accent)" }}
          >
            {loadingDive
              ? "Analyzing…"
              : deepDive && expanded
              ? "Hide deep dive"
              : hasCached
              ? "Deep dive (cached)"
              : "Deep dive"}
          </button>
        </div>
      </div>

      {diveError && <p className="mt-2 text-xs text-rose-600">{diveError}</p>}

      {deepDive && expanded && (
        <div
          className="mt-3.5 rounded-xl border p-4 space-y-2.5 text-xs leading-relaxed"
          style={{
            backgroundColor: "var(--bg)",
            borderColor: "var(--border)",
            color: "var(--ink-secondary)",
          }}
        >
          <div className="flex items-center justify-between gap-2 pb-1">
            <div className="flex items-center gap-2 text-[11px]" style={{ color: "var(--ink-muted)" }}>
              {deepDive.cached && (
                <span
                  className="rounded-full px-2 py-0.5 font-medium"
                  style={{ backgroundColor: "var(--bg-soft)", color: "var(--ink-secondary)" }}
                >
                  Cached
                </span>
              )}
              {deepDive.model_label && <span>{deepDive.model_label}</span>}
            </div>
            <button
              type="button"
              onClick={() => handleDeepDive(true)}
              disabled={loadingDive}
              className="text-[11px] font-medium hover:underline cursor-pointer disabled:opacity-50"
              style={{ color: "var(--accent)" }}
              title="Regenerate deep dive using your current model"
            >
              {loadingDive ? "Refreshing…" : "Regenerate"}
            </button>
          </div>
          <div>
            <span className="font-semibold" style={{ color: "var(--ink)" }}>
              Technical breakdown:{" "}
            </span>
            {deepDive.technical_breakdown}
          </div>
          <div>
            <span className="font-semibold" style={{ color: "var(--ink)" }}>
              Engineering &amp; security impact:{" "}
            </span>
            {deepDive.security_or_ai_impact}
          </div>
          <div>
            <span className="font-semibold" style={{ color: "var(--ink)" }}>
              Ethiopia relevance:{" "}
            </span>
            {deepDive.ethiopia_relevance}
          </div>
          <div
            className="rounded-lg p-2.5"
            style={{ backgroundColor: "var(--accent-soft)", color: "var(--ink)" }}
          >
            <span className="font-semibold" style={{ color: "var(--accent)" }}>
              Hands-on exercise:{" "}
            </span>
            {deepDive.hands_on_exercise}
          </div>
        </div>
      )}
    </article>
  );
}
