import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch, UnauthorizedError } from "../api";
import { AdminOverview, AdminSettings, AdminUserRow, UserProfile } from "../types";

type Props = {
  currentUser: UserProfile;
  onUnauthorized: () => void;
};

type AdminTab = "overview" | "users" | "controls";

export default function AdminDashboardView({ currentUser, onUnauthorized }: Props) {
  const [tab, setTab] = useState<AdminTab>("overview");
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [settingsDraft, setSettingsDraft] = useState<AdminSettings>({
    allow_registration: true,
    daily_research_quota: 20,
    daily_sync_quota: 5,
    daily_deep_dive_quota: 10,
  });
  const [savingSettings, setSavingSettings] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      const res = await apiFetch("/api/admin/overview");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setOverview(data);
      if (data.settings) setSettingsDraft(data.settings);
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load admin stats.");
    }
  }, [onUnauthorized]);

  const loadUsers = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set("q", search.trim());
      if (roleFilter !== "all") params.set("role", roleFilter);
      if (statusFilter !== "all") params.set("status", statusFilter);
      const res = await apiFetch(`/api/admin/users?${params.toString()}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setUsers(data.items ?? []);
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load users.");
    }
  }, [search, roleFilter, statusFilter, onUnauthorized]);

  useEffect(() => {
    let active = true;
    async function init() {
      setLoading(true);
      setError("");
      await Promise.all([loadOverview(), loadUsers()]);
      if (active) setLoading(false);
    }
    init();
    return () => {
      active = false;
    };
  }, [loadOverview, loadUsers]);

  async function flashNotice(text: string) {
    setNotice(text);
    setTimeout(() => setNotice(""), 3200);
  }

  async function handleUpdateUser(
    userId: number,
    payload: { role?: "user" | "admin"; is_active?: boolean },
    label: string
  ) {
    setError("");
    try {
      const res = await apiFetch(`/api/admin/users/${userId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      await Promise.all([loadUsers(), loadOverview()]);
      flashNotice(label);
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  async function handleRevokeSessions(userId: number, email: string) {
    setError("");
    try {
      const res = await apiFetch(`/api/admin/users/${userId}/revoke-sessions`, {
        method: "POST",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      flashNotice(`Signed out ${email} from ${data.revoked} session(s).`);
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Could not revoke sessions.");
    }
  }

  async function handleDeleteUser(userId: number, email: string) {
    if (!window.confirm(`Delete ${email} and all their chats, sources, and keys?`)) {
      return;
    }
    setError("");
    try {
      const res = await apiFetch(`/api/admin/users/${userId}`, {
        method: "DELETE",
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      await Promise.all([loadUsers(), loadOverview()]);
      flashNotice(`Deleted account ${email}.`);
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  async function handleSaveSettings(e: FormEvent) {
    e.preventDefault();
    setSavingSettings(true);
    setError("");
    try {
      const res = await apiFetch("/api/admin/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settingsDraft),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setSettingsDraft(data);
      await loadOverview();
      flashNotice("Saved live settings.");
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSavingSettings(false);
    }
  }

  const maxDailyReq = Math.max(
    1,
    ...(overview?.daily_activity.map((d) => d.requests) ?? [1])
  );
  const maxModelCount = Math.max(
    1,
    ...(overview?.top_models.map((m) => m.count) ?? [1])
  );

  return (
    <main className="flex-1 overflow-y-auto px-4 sm:px-8 pb-12 pt-4">
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="font-serif-display text-3xl font-normal tracking-tight">
              Admin Console
            </h1>
            <p className="text-xs mt-1" style={{ color: "var(--ink-muted)" }}>
              Users, usage statistics, and live workspace controls.
            </p>
          </div>
          <div className="flex items-center gap-1.5 rounded-full border p-1" style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}>
            {(
              [
                { key: "overview", label: "Overview" },
                { key: "users", label: "Users" },
                { key: "controls", label: "Controls" },
              ] as { key: AdminTab; label: string }[]
            ).map((t) => {
              const active = tab === t.key;
              return (
                <button
                  key={t.key}
                  onClick={() => setTab(t.key)}
                  className="rounded-full px-3.5 py-1 text-xs font-medium cursor-pointer transition"
                  style={
                    active
                      ? { backgroundColor: "var(--ink)", color: "var(--bg)" }
                      : { color: "var(--ink-muted)" }
                  }
                >
                  {t.label}
                </button>
              );
            })}
          </div>
        </div>

        {notice && (
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-700 dark:text-emerald-400">
            {notice}
          </div>
        )}
        {error && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2 text-xs text-rose-600">
            {error}
          </div>
        )}

        {loading && !overview ? (
          <div className="grid gap-4 sm:grid-cols-4">
            {[1, 2, 3, 4].map((n) => (
              <div
                key={n}
                className="h-24 rounded-2xl border animate-pulse"
                style={{ backgroundColor: "var(--bg-soft)", borderColor: "var(--border)" }}
              />
            ))}
          </div>
        ) : tab === "overview" && overview ? (
          <div className="space-y-6">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {[
                {
                  label: "Total users",
                  value: overview.users.total,
                  sub: `${overview.users.admins} admin · ${overview.users.suspended} suspended`,
                },
                {
                  label: "Active (7 days)",
                  value: overview.users.active_7d,
                  sub: `${overview.users.active_today} active today`,
                },
                {
                  label: "Requests today",
                  value: overview.usage.today_total,
                  sub: `${overview.usage.today_server} server · ${overview.usage.today_byok} BYOK`,
                },
                {
                  label: "Cached deep dives",
                  value: overview.content.cached_deep_dives,
                  sub: `of ${overview.content.briefs} total briefs`,
                },
              ].map((card) => (
                <div
                  key={card.label}
                  className="rounded-2xl border p-4 space-y-1"
                  style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
                >
                  <p className="text-xs" style={{ color: "var(--ink-muted)" }}>
                    {card.label}
                  </p>
                  <p className="font-serif-display text-3xl font-medium">
                    {card.value}
                  </p>
                  <p className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
                    {card.sub}
                  </p>
                </div>
              ))}
            </div>

            <div className="grid gap-4 lg:grid-cols-2">
              {/* 7-Day Activity */}
              <div
                className="rounded-2xl border p-5 space-y-4"
                style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
              >
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold">7-Day Activity</h2>
                  <span className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
                    {overview.content.conversations} chats · {overview.content.messages} msgs
                  </span>
                </div>
                <div className="flex items-end gap-2 h-36 pt-2">
                  {overview.daily_activity.map((d) => {
                    const hPct = Math.max(4, Math.round((d.requests / maxDailyReq) * 100));
                    return (
                      <div key={d.day} className="flex-1 flex flex-col items-center gap-1.5 h-full justify-end">
                        <span className="text-[10px]" style={{ color: "var(--ink-muted)" }}>
                          {d.requests}
                        </span>
                        <div
                          className="w-full max-w-[36px] rounded-t-lg transition-all"
                          style={{
                            height: `${hPct}%`,
                            backgroundColor: d.requests > 0 ? "var(--accent)" : "var(--bg-soft)",
                          }}
                          title={`${d.label}: ${d.requests} request(s), ${d.signups} signup(s)`}
                        />
                        <span className="text-[10px]" style={{ color: "var(--ink-muted)" }}>
                          {d.label}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Top Models */}
              <div
                className="rounded-2xl border p-5 space-y-3"
                style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
              >
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold">Top Models Used</h2>
                  <span className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
                    {overview.usage.byok_keys_stored} BYOK keys saved
                  </span>
                </div>
                {overview.top_models.length === 0 ? (
                  <p className="text-xs py-6 text-center" style={{ color: "var(--ink-muted)" }}>
                    No model usage recorded yet.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    {overview.top_models.map((m) => {
                      const pct = Math.max(5, Math.round((m.count / maxModelCount) * 100));
                      return (
                        <div key={m.model} className="space-y-1">
                          <div className="flex items-center justify-between text-xs">
                            <span className="font-medium truncate">{m.model}</span>
                            <span style={{ color: "var(--ink-muted)" }}>{m.count}</span>
                          </div>
                          <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: "var(--bg-soft)" }}>
                            <div
                              className="h-full rounded-full"
                              style={{ width: `${pct}%`, backgroundColor: "var(--accent)" }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          </div>
        ) : tab === "users" ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search name or email…"
                className="rounded-full border px-3.5 py-1.5 text-xs focus:outline-none w-56"
                style={{
                  backgroundColor: "var(--bg-card)",
                  borderColor: "var(--border-strong)",
                  color: "var(--ink)",
                }}
              />
              <select
                value={roleFilter}
                onChange={(e) => setRoleFilter(e.target.value)}
                className="rounded-full border px-3 py-1.5 text-xs cursor-pointer"
                style={{
                  backgroundColor: "var(--bg-card)",
                  borderColor: "var(--border)",
                  color: "var(--ink-secondary)",
                }}
              >
                <option value="all">All roles</option>
                <option value="admin">Admins</option>
                <option value="user">Users</option>
              </select>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="rounded-full border px-3 py-1.5 text-xs cursor-pointer"
                style={{
                  backgroundColor: "var(--bg-card)",
                  borderColor: "var(--border)",
                  color: "var(--ink-secondary)",
                }}
              >
                <option value="all">All statuses</option>
                <option value="active">Active</option>
                <option value="suspended">Suspended</option>
              </select>
            </div>

            <div
              className="rounded-2xl border overflow-x-auto"
              style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
            >
              <table className="w-full text-xs text-left border-collapse">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--border)", color: "var(--ink-muted)" }}>
                    <th className="px-4 py-3 font-medium">User</th>
                    <th className="px-3 py-3 font-medium">Role</th>
                    <th className="px-3 py-3 font-medium">Status</th>
                    <th className="px-3 py-3 font-medium">Chats</th>
                    <th className="px-3 py-3 font-medium">Today</th>
                    <th className="px-3 py-3 font-medium">BYOK</th>
                    <th className="px-4 py-3 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => {
                    const isSelf = u.id === currentUser.id;
                    return (
                      <tr key={u.id} className="border-b last:border-b-0" style={{ borderColor: "var(--border)" }}>
                        <td className="px-4 py-3">
                          <div className="font-medium" style={{ color: "var(--ink)" }}>
                            {u.display_name} {isSelf && <span style={{ color: "var(--ink-muted)" }}>(you)</span>}
                          </div>
                          <div className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
                            {u.email}
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <span
                            className="rounded-full px-2 py-0.5 text-[10px] font-medium uppercase"
                            style={{
                              backgroundColor: u.role === "admin" ? "var(--accent-soft)" : "var(--bg-soft)",
                              color: u.role === "admin" ? "var(--accent)" : "var(--ink-secondary)",
                            }}
                          >
                            {u.role}
                          </span>
                        </td>
                        <td className="px-3 py-3">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                              u.is_active ? "text-emerald-700 bg-emerald-500/10" : "text-rose-600 bg-rose-500/10"
                            }`}
                          >
                            {u.is_active ? "Active" : "Suspended"}
                          </span>
                        </td>
                        <td className="px-3 py-3">{u.conversation_count}</td>
                        <td className="px-3 py-3">{u.today_research_used}</td>
                        <td className="px-3 py-3">{u.byok_count}</td>
                        <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                          {!isSelf && (
                            <>
                              <button
                                onClick={() =>
                                  handleUpdateUser(
                                    u.id,
                                    { role: u.role === "admin" ? "user" : "admin" },
                                    `Updated role for ${u.email}.`
                                  )
                                }
                                className="hover:underline cursor-pointer"
                                style={{ color: "var(--ink-secondary)" }}
                              >
                                {u.role === "admin" ? "Demote" : "Make admin"}
                              </button>
                              <button
                                onClick={() =>
                                  handleUpdateUser(
                                    u.id,
                                    { is_active: !u.is_active },
                                    u.is_active ? `Suspended ${u.email}.` : `Reactivated ${u.email}.`
                                  )
                                }
                                className="hover:underline cursor-pointer"
                                style={{ color: u.is_active ? "#d97706" : "#059669" }}
                              >
                                {u.is_active ? "Suspend" : "Activate"}
                              </button>
                            </>
                          )}
                          <button
                            onClick={() => handleRevokeSessions(u.id, u.email)}
                            className="hover:underline cursor-pointer"
                            style={{ color: "var(--ink-muted)" }}
                          >
                            Sign out
                          </button>
                          {!isSelf && (
                            <button
                              onClick={() => handleDeleteUser(u.id, u.email)}
                              className="text-rose-600 hover:underline cursor-pointer"
                            >
                              Delete
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {users.length === 0 && (
                    <tr>
                      <td colSpan={7} className="px-4 py-8 text-center" style={{ color: "var(--ink-muted)" }}>
                        No users match your filter.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <form
            onSubmit={handleSaveSettings}
            className="max-w-xl rounded-2xl border p-6 space-y-5"
            style={{ backgroundColor: "var(--bg-card)", borderColor: "var(--border)" }}
          >
            <div>
              <h2 className="text-base font-semibold">Live Runtime Controls</h2>
              <p className="text-xs mt-1" style={{ color: "var(--ink-muted)" }}>
                Changes take effect immediately in SQLite without redeploying.
              </p>
            </div>

            <label className="flex items-center justify-between gap-4 rounded-xl border p-3.5 cursor-pointer" style={{ borderColor: "var(--border)" }}>
              <div>
                <p className="text-sm font-medium">Public registration</p>
                <p className="text-xs" style={{ color: "var(--ink-muted)" }}>
                  Allow new visitors to create accounts from the sign-in screen.
                </p>
              </div>
              <input
                type="checkbox"
                checked={settingsDraft.allow_registration}
                onChange={(e) =>
                  setSettingsDraft((prev) => ({ ...prev, allow_registration: e.target.checked }))
                }
                className="h-4 w-4 accent-[var(--accent)]"
              />
            </label>

            <div className="grid sm:grid-cols-3 gap-3">
              {[
                { key: "daily_research_quota", label: "Research / day" },
                { key: "daily_deep_dive_quota", label: "Deep dives / day" },
                { key: "daily_sync_quota", label: "Feed syncs / day" },
              ].map((field) => (
                <div key={field.key} className="space-y-1">
                  <label className="text-xs font-medium" style={{ color: "var(--ink-secondary)" }}>
                    {field.label}
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={10000}
                    value={settingsDraft[field.key as keyof AdminSettings] as number}
                    onChange={(e) =>
                      setSettingsDraft((prev) => ({
                        ...prev,
                        [field.key]: Math.max(0, Number(e.target.value) || 0),
                      }))
                    }
                    className="w-full rounded-xl border px-3 py-2 text-sm focus:outline-none"
                    style={{
                      backgroundColor: "var(--bg)",
                      borderColor: "var(--border-strong)",
                      color: "var(--ink)",
                    }}
                  />
                </div>
              ))}
            </div>
            <p className="text-[11px]" style={{ color: "var(--ink-muted)" }}>
              Set a quota to 0 for unlimited shared-key usage. Users with their own BYOK keys always bypass these limits.
            </p>

            <button
              type="submit"
              disabled={savingSettings}
              className="rounded-xl px-4 py-2 text-sm font-medium cursor-pointer disabled:opacity-50"
              style={{ backgroundColor: "var(--accent)", color: "var(--accent-ink)" }}
            >
              {savingSettings ? "Saving…" : "Save live controls"}
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
