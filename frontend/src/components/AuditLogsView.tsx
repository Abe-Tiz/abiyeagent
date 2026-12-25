import { useCallback, useEffect, useState } from "react";
import { apiFetch, UnauthorizedError } from "../api";
import { AuditLogEntry, AuditLogsResponse } from "../types";

type Props = {
  onUnauthorized: () => void;
};

const SEVERITY_OPTIONS = ["all", "info", "warning", "error"] as const;

function severityStyle(severity: AuditLogEntry["severity"]) {
  if (severity === "error") {
    return { backgroundColor: "rgba(225, 29, 72, 0.12)", color: "#be123c" };
  }
  if (severity === "warning") {
    return { backgroundColor: "var(--accent-soft)", color: "var(--accent)" };
  }
  return { backgroundColor: "var(--bg-soft)", color: "var(--ink-secondary)" };
}

export default function AuditLogsView({ onUnauthorized }: Props) {
  const [data, setData] = useState<AuditLogsResponse>({
    items: [],
    counts: { info: 0, warning: 0, error: 0 },
    total: 0,
    event_types: [],
  });
  const [severity, setSeverity] = useState<string>("all");
  const [eventType, setEventType] = useState<string>("all");
  const [query, setQuery] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (severity !== "all") params.set("severity", severity);
      if (eventType !== "all") params.set("event_type", eventType);
      if (query.trim()) params.set("q", query.trim());
      params.set("limit", "150");

      const res = await apiFetch(`/api/audit-logs?${params.toString()}`);
      if (!res.ok) return;
      const json = (await res.json()) as AuditLogsResponse;
      setData(json);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    } finally {
      setLoading(false);
    }
  }, [severity, eventType, query, onUnauthorized]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  return (
    <main className="flex-1 overflow-y-auto px-4 sm:px-8 pb-12 pt-4">
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="font-serif-display text-3xl font-normal tracking-tight">
              Security &amp; Activity Log
            </h1>
            <p className="text-xs mt-1" style={{ color: "var(--ink-muted)" }}>
              Read-only audit trail of every interaction, model call, and security event. Secrets and API keys are never logged.
            </p>
          </div>

          <button
            onClick={loadLogs}
            disabled={loading}
            className="rounded-full border px-4 py-1.5 text-xs font-medium transition cursor-pointer disabled:opacity-50"
            style={{
              backgroundColor: "var(--bg-card)",
              borderColor: "var(--border-strong)",
              color: "var(--ink)",
            }}
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>

        {/* Summary Strip */}
        <div className="grid gap-3 grid-cols-2 sm:grid-cols-4">
          <div
            className="rounded-2xl border p-3.5"
            style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
          >
            <p className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
              Total events
            </p>
            <p className="text-2xl font-medium mt-0.5">{data.total}</p>
          </div>
          <div
            className="rounded-2xl border p-3.5"
            style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
          >
            <p className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
              Info
            </p>
            <p className="text-2xl font-medium mt-0.5">{data.counts.info}</p>
          </div>
          <div
            className="rounded-2xl border p-3.5"
            style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
          >
            <p className="text-[11px]" style={{ color: "var(--accent)" }}>
              Warnings
            </p>
            <p className="text-2xl font-medium mt-0.5" style={{ color: "var(--accent)" }}>
              {data.counts.warning}
            </p>
          </div>
          <div
            className="rounded-2xl border p-3.5"
            style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
          >
            <p className="text-[11px] text-rose-600">Errors</p>
            <p className="text-2xl font-medium mt-0.5 text-rose-600">
              {data.counts.error}
            </p>
          </div>
        </div>

        {/* Filters */}
        <div
          className="flex flex-wrap items-center justify-between gap-3 border-b pb-3"
          style={{ borderColor: "var(--border)" }}
        >
          <div className="flex flex-wrap gap-1.5">
            {SEVERITY_OPTIONS.map((sev) => {
              const active = severity === sev;
              return (
                <button
                  key={sev}
                  onClick={() => setSeverity(sev)}
                  className="rounded-full px-3 py-1 text-xs font-medium capitalize transition cursor-pointer"
                  style={
                    active
                      ? { backgroundColor: "var(--ink)", color: "var(--bg)" }
                      : { backgroundColor: "transparent", color: "var(--ink-muted)" }
                  }
                >
                  {sev}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={eventType}
              onChange={(e) => setEventType(e.target.value)}
              className="rounded-full border px-3 py-1 text-xs focus:outline-none cursor-pointer"
              style={{
                backgroundColor: "var(--bg-card)",
                borderColor: "var(--border)",
                color: "var(--ink-secondary)",
              }}
            >
              <option value="all">All event types</option>
              {data.event_types.map((ev) => (
                <option key={ev} value={ev}>
                  {ev}
                </option>
              ))}
            </select>

            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search summary, req ID, path…"
              className="rounded-full border px-3 py-1 text-xs focus:outline-none w-52"
              style={{
                backgroundColor: "var(--bg-card)",
                borderColor: "var(--border)",
                color: "var(--ink)",
              }}
            />
          </div>
        </div>

        {/* Log Entries */}
        {data.items.length === 0 ? (
          <div
            className="rounded-2xl border border-dashed p-12 text-center"
            style={{ borderColor: "var(--border-strong)" }}
          >
            <p className="text-sm" style={{ color: "var(--ink-muted)" }}>
              No security or activity events recorded yet for this filter.
            </p>
          </div>
        ) : (
          <div
            className="rounded-2xl border overflow-hidden divide-y"
            style={{
              backgroundColor: "var(--bg-card)",
              borderColor: "var(--border)",
            }}
          >
            {data.items.map((entry) => (
              <div
                key={entry.id}
                className="px-4 py-3 text-xs space-y-1.5"
                style={{ borderColor: "var(--border)" }}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className="rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase"
                      style={severityStyle(entry.severity)}
                    >
                      {entry.severity}
                    </span>
                    <span className="font-mono font-medium" style={{ color: "var(--ink)" }}>
                      {entry.event_type}
                    </span>
                    {entry.status_code && (
                      <span style={{ color: "var(--ink-muted)" }}>
                        HTTP {entry.status_code}
                      </span>
                    )}
                    {entry.model && (
                      <span
                        className="rounded px-1.5 py-0.5 text-[10px]"
                        style={{
                          backgroundColor: "var(--bg-soft)",
                          color: "var(--ink-secondary)",
                        }}
                      >
                        {entry.model}
                      </span>
                    )}
                  </div>

                  <span className="font-mono text-[11px]" style={{ color: "var(--ink-muted)" }}>
                    {entry.created_at} UTC
                  </span>
                </div>

                <p className="text-[13px] leading-snug" style={{ color: "var(--ink-secondary)" }}>
                  {entry.summary}
                </p>

                <div
                  className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px]"
                  style={{ color: "var(--ink-muted)" }}
                >
                  {entry.request_id && <span>req={entry.request_id}</span>}
                  {entry.client_ip && <span>ip={entry.client_ip}</span>}
                  {entry.method && entry.path && (
                    <span>
                      {entry.method} {entry.path}
                    </span>
                  )}
                  {entry.duration_ms !== null && <span>{entry.duration_ms}ms</span>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </main>
  );
}
