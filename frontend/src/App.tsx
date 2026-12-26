import { useCallback, useEffect, useState } from "react";
import { apiFetch, apiUrl, UnauthorizedError } from "./api";
import AdminDashboardView from "./components/AdminDashboardView";
import AgentChatView from "./components/AgentChatView";
import AuditLogsView from "./components/AuditLogsView";
import AuthScreen from "./components/AuthScreen";
import BrandMark from "./components/BrandMark";
import BriefCard from "./components/BriefCard";
import SettingsModal from "./components/SettingsModal";
import SourcesModal from "./components/SourcesModal";
import {
  Brief,
  ChatMessage,
  ConversationSummary,
  DomainKey,
  ModelInfo,
  Stats,
  UserProfile,
  UserQuotas,
  ViewMode,
} from "./types";

const DOMAIN_TABS: { key: DomainKey; label: string }[] = [
  { key: "all", label: "All" },
  { key: "ai", label: "AI & Models" },
  { key: "cybersecurity", label: "Cybersecurity" },
  { key: "ethiopia_business", label: "Ethiopia" },
  { key: "general_tech", label: "Tech" },
];

const THEME_KEY = "abiye_agent_theme";
const MODEL_KEY = "abiye_agent_model";

export default function App() {
  const [dark, setDark] = useState<boolean>(() => {
    try {
      return localStorage.getItem(THEME_KEY) === "dark";
    } catch {
      return false;
    }
  });
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1024 : true
  );
  const [view, setView] = useState<ViewMode>("chat");
  const [domain, setDomain] = useState<DomainKey>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [minScore, setMinScore] = useState(1);

  const [items, setItems] = useState<Brief[]>([]);
  const [loadingBriefs, setLoadingBriefs] = useState(false);
  const [stats, setStats] = useState<Stats | null>(null);

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConvId, setActiveConvId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [selectedModel, setSelectedModel] = useState<string>(() => {
    try {
      return localStorage.getItem(MODEL_KEY) || "";
    } catch {
      return "";
    }
  });

  const [syncing, setSyncing] = useState(false);
  const [toast, setToast] = useState<{ text: string; tone: "ok" | "err" } | null>(null);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [incomingPrompt, setIncomingPrompt] = useState<{
    query: string;
    domain: DomainKey;
  } | null>(null);

  const [authChecking, setAuthChecking] = useState(true);
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);
  const [quotas, setQuotas] = useState<UserQuotas | null>(null);
  const [registrationEnabled, setRegistrationEnabled] = useState(true);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try {
      localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
    } catch {
      // ignore storage errors
    }
  }, [dark]);

  const showToast = useCallback((text: string, tone: "ok" | "err" = "ok") => {
    setToast({ text, tone });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 4500);
    return () => clearTimeout(timer);
  }, [toast]);

  const handleUnauthorized = useCallback(() => {
    setCurrentUser(null);
    setQuotas(null);
    setConversations([]);
    setMessages([]);
    setActiveConvId(null);
  }, []);

  const loadModels = useCallback(async () => {
    try {
      const res = await apiFetch("/api/models");
      if (!res.ok) return;
      const data = await res.json();
      const list: ModelInfo[] = data.items ?? [];
      setModels(list);
      setSelectedModel((prev) => {
        const valid = list.find((m) => m.id === prev && m.configured);
        if (valid) return valid.id;
        return data.default_model || list[0]?.id || "";
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }, []);

  const loadConversations = useCallback(async () => {
    try {
      const res = await apiFetch("/api/conversations");
      if (!res.ok) return;
      const data = await res.json();
      setConversations(data.items ?? []);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }, []);

  const loadBriefs = useCallback(async () => {
    setLoadingBriefs(true);
    try {
      const params = new URLSearchParams();
      if (domain !== "all") params.set("domain", domain);
      if (view === "saved") params.set("bookmarked", "true");
      if (searchQuery.trim()) params.set("q", searchQuery.trim());
      if (minScore > 1) params.set("min_score", String(minScore));

      const [briefsRes, statsRes] = await Promise.all([
        apiFetch(`/api/briefs?${params.toString()}`),
        apiFetch("/api/stats"),
      ]);
      const briefsData = await briefsRes.json();
      const statsData = await statsRes.json();
      setItems(briefsData.items ?? []);
      setStats(statsData);
      if (statsData.quotas) setQuotas(statsData.quotas);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    } finally {
      setLoadingBriefs(false);
    }
  }, [domain, view, searchQuery, minScore]);

  useEffect(() => {
    async function bootstrap() {
      try {
        const healthRes = await fetch(apiUrl("/api/health"));
        if (healthRes.ok) {
          const h = await healthRes.json();
          setRegistrationEnabled(Boolean(h.registration_enabled ?? true));
        }
        const meRes = await apiFetch("/api/auth/me");
        if (meRes.ok) {
          const meData = await meRes.json();
          setCurrentUser(meData.user);
          setQuotas(meData.quotas ?? null);
          await Promise.all([loadBriefs(), loadConversations(), loadModels()]);
        }
      } catch {
        setCurrentUser(null);
      } finally {
        setAuthChecking(false);
      }
    }
    bootstrap();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function handleSelectModel(modelId: string) {
    setSelectedModel(modelId);
    try {
      localStorage.setItem(MODEL_KEY, modelId);
    } catch {
      // ignore storage errors
    }
    if (activeConvId !== null) {
      apiFetch(`/api/conversations/${activeConvId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: modelId }),
      }).catch(() => {});
    }
  }

  useEffect(() => {
    if (currentUser) loadBriefs();
  }, [domain, view, searchQuery, minScore, currentUser, loadBriefs]);

  async function handleAuthenticated(user: UserProfile, userQuotas: UserQuotas) {
    setCurrentUser(user);
    setQuotas(userQuotas);
    await Promise.all([loadBriefs(), loadConversations(), loadModels()]);
  }

  async function handleLogout() {
    try {
      await fetch(apiUrl("/api/auth/logout"), {
        method: "POST",
        credentials: "include",
      });
    } catch {
      // clear local state anyway
    }
    handleUnauthorized();
    setSettingsOpen(false);
  }

  function handleNewChat() {
    setActiveConvId(null);
    setMessages([]);
    setView("chat");
    if (window.innerWidth < 1024) setSidebarOpen(false);
  }

  async function handleSelectConversation(convId: number) {
    try {
      const res = await apiFetch(`/api/conversations/${convId}`);
      if (!res.ok) return;
      const data = await res.json();
      setActiveConvId(convId);
      setMessages(data.messages ?? []);
      if (data.model && models.some((m) => m.id === data.model && m.configured)) {
        setSelectedModel(data.model);
      }
      setView("chat");
      if (window.innerWidth < 1024) setSidebarOpen(false);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  async function handleDeleteConversation(convId: number) {
    try {
      const res = await apiFetch(`/api/conversations/${convId}`, { method: "DELETE" });
      if (!res.ok) return;
      setConversations((prev) => prev.filter((c) => c.id !== convId));
      if (activeConvId === convId) {
        setActiveConvId(null);
        setMessages([]);
      }
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  function handleConversationCreated(id: number, title: string, model: string) {
    setActiveConvId(id);
    setConversations((prev) => [
      {
        id,
        title,
        domain_focus: "all",
        model,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        message_count: 2,
      },
      ...prev.filter((c) => c.id !== id),
    ]);
  }

  async function handleSync() {
    setSyncing(true);
    showToast("Syncing latest AI, security, and Ethiopia news…", "ok");
    try {
      const res = await apiFetch("/api/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: selectedModel || undefined }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      showToast(
        `Synced: ${data.new_saved} new brief${data.new_saved === 1 ? "" : "s"} added.`,
        "ok"
      );
      await loadBriefs();
    } catch (err) {
      if (err instanceof UnauthorizedError) {
        handleUnauthorized();
        return;
      }
      showToast(
        err instanceof Error ? err.message : "Sync failed. Check backend logs.",
        "err"
      );
    } finally {
      setSyncing(false);
    }
  }

  async function handleBookmark(id: number) {
    try {
      const res = await apiFetch(`/api/briefs/${id}/bookmark`, { method: "PATCH" });
      if (!res.ok) return;
      setItems((prev) =>
        prev.map((item) =>
          item.id === id ? { ...item, bookmarked: item.bookmarked ? 0 : 1 } : item
        )
      );
      const statsRes = await apiFetch("/api/stats");
      if (statsRes.ok) setStats(await statsRes.json());
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  async function handleDeleteBrief(id: number) {
    try {
      const res = await apiFetch(`/api/briefs/${id}`, { method: "DELETE" });
      if (!res.ok) return;
      setItems((prev) => prev.filter((item) => item.id !== id));
      const statsRes = await apiFetch("/api/stats");
      if (statsRes.ok) setStats(await statsRes.json());
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  function handleAskAgent(brief: Brief) {
    setActiveConvId(null);
    setMessages([]);
    setIncomingPrompt({
      query: `Explain "${brief.title}" clearly and tell me how it matters for AI or cybersecurity work in Ethiopia.`,
      domain: brief.domain,
    });
    setView("chat");
  }

  if (authChecking) {
    return (
      <div
        className="min-h-screen flex items-center justify-center p-4"
        style={{ backgroundColor: "var(--bg)", color: "var(--ink-muted)" }}
      >
        <div className="flex items-center gap-2.5 text-sm">
          <BrandMark size={22} />
          <span>Loading Abiye Agent…</span>
        </div>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <AuthScreen
        registrationEnabled={registrationEnabled}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  return (
    <div
      className="h-screen flex overflow-hidden"
      style={{ backgroundColor: "var(--bg)", color: "var(--ink)" }}
    >
      {/* Mobile backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/30 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Calm Collapsible Sidebar */}
      <aside
        className={`fixed lg:static inset-y-0 left-0 z-40 w-[264px] shrink-0 flex flex-col border-r transition-transform duration-200 ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full lg:hidden"
        }`}
        style={{
          backgroundColor: "var(--bg-sidebar)",
          borderColor: "var(--border)",
        }}
      >
        <div className="px-4 pt-4 pb-3 flex items-center justify-between">
          <button
            onClick={handleNewChat}
            className="flex items-center gap-2 cursor-pointer"
          >
            <BrandMark size={20} />
            <span className="font-serif-display text-xl font-medium tracking-tight">
              Abiye Agent
            </span>
          </button>
          <button
            onClick={() => setSidebarOpen(false)}
            className="rounded-lg p-1.5 text-xs transition hover:opacity-80 cursor-pointer"
            style={{ color: "var(--ink-muted)" }}
            title="Hide sidebar"
            aria-label="Hide sidebar"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
              <rect
                x="2"
                y="2.5"
                width="12"
                height="11"
                rx="2"
                stroke="currentColor"
                strokeWidth="1.4"
              />
              <path d="M6 2.5V13.5" stroke="currentColor" strokeWidth="1.4" />
            </svg>
          </button>
        </div>

        <div className="px-3 pb-3">
          <button
            onClick={handleNewChat}
            className="w-full flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium transition cursor-pointer"
            style={{
              backgroundColor: "var(--accent-soft)",
              color: "var(--accent)",
            }}
          >
            <span className="text-base leading-none">+</span>
            <span>New chat</span>
          </button>
        </div>

        <nav className="px-3 space-y-0.5">
          <button
            onClick={() => {
              setView("feed");
              if (window.innerWidth < 1024) setSidebarOpen(false);
            }}
            className="w-full flex items-center justify-between rounded-lg px-3 py-1.5 text-sm transition cursor-pointer"
            style={{
              backgroundColor: view === "feed" ? "var(--bg-soft)" : "transparent",
              color: view === "feed" ? "var(--ink)" : "var(--ink-secondary)",
              fontWeight: view === "feed" ? 500 : 400,
            }}
          >
            <span>News Feed</span>
            {stats && (
              <span className="text-xs" style={{ color: "var(--ink-muted)" }}>
                {stats.total}
              </span>
            )}
          </button>

          <button
            onClick={() => {
              setView("saved");
              if (window.innerWidth < 1024) setSidebarOpen(false);
            }}
            className="w-full flex items-center justify-between rounded-lg px-3 py-1.5 text-sm transition cursor-pointer"
            style={{
              backgroundColor: view === "saved" ? "var(--bg-soft)" : "transparent",
              color: view === "saved" ? "var(--ink)" : "var(--ink-secondary)",
              fontWeight: view === "saved" ? 500 : 400,
            }}
          >
            <span>Saved</span>
            {stats && (
              <span className="text-xs" style={{ color: "var(--ink-muted)" }}>
                {stats.bookmarked}
              </span>
            )}
          </button>
        </nav>

        {/* Recent Chats */}
        <div className="flex-1 overflow-y-auto px-3 pt-5 pb-2">
          {conversations.length > 0 && (
            <>
              <p
                className="px-3 mb-1.5 text-[11px] font-medium"
                style={{ color: "var(--ink-muted)" }}
              >
                Recent
              </p>
              <div className="space-y-0.5">
                {conversations.map((conv) => {
                  const active = view === "chat" && activeConvId === conv.id;
                  return (
                    <div
                      key={conv.id}
                      className="group flex items-center justify-between rounded-lg px-2.5 py-1.5 text-xs transition"
                      style={{
                        backgroundColor: active ? "var(--bg-soft)" : "transparent",
                        color: active ? "var(--ink)" : "var(--ink-secondary)",
                      }}
                    >
                      <button
                        onClick={() => handleSelectConversation(conv.id)}
                        className="flex-1 text-left truncate cursor-pointer pr-1"
                        title={conv.title}
                      >
                        {conv.title}
                      </button>
                      <button
                        onClick={() => handleDeleteConversation(conv.id)}
                        className="opacity-0 group-hover:opacity-100 transition hover:text-rose-600 cursor-pointer px-1"
                        style={{ color: "var(--ink-muted)" }}
                        title="Delete chat"
                      >
                        ✕
                      </button>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>

        {/* Bottom Utility Actions */}
        <div
          className="px-3 py-3 border-t space-y-1 text-xs"
          style={{ borderColor: "var(--border)" }}
        >
          <button
            onClick={handleSync}
            disabled={syncing}
            className="w-full flex items-center justify-between rounded-lg px-3 py-2 transition cursor-pointer disabled:opacity-50 hover:opacity-90"
            style={{ color: "var(--ink-secondary)" }}
          >
            <span>{syncing ? "Syncing feeds…" : "Sync feeds"}</span>
            <span
              className={`h-2 w-2 rounded-full ${syncing ? "animate-pulse" : ""}`}
              style={{ backgroundColor: "var(--accent)" }}
            />
          </button>

          {currentUser.role === "admin" && (
            <button
              onClick={() => {
                setView("admin");
                if (window.innerWidth < 1024) setSidebarOpen(false);
              }}
              className="w-full flex items-center justify-between rounded-lg px-3 py-2 transition cursor-pointer hover:opacity-90"
              style={{
                backgroundColor: view === "admin" ? "var(--bg-soft)" : "transparent",
                color: view === "admin" ? "var(--ink)" : "var(--ink-secondary)",
                fontWeight: view === "admin" ? 500 : 400,
              }}
            >
              <span>Admin</span>
              <span style={{ color: "var(--accent)" }}>Console</span>
            </button>
          )}

          <button
            onClick={() => {
              setView("audit");
              if (window.innerWidth < 1024) setSidebarOpen(false);
            }}
            className="w-full flex items-center justify-between rounded-lg px-3 py-2 transition cursor-pointer hover:opacity-90"
            style={{
              backgroundColor: view === "audit" ? "var(--bg-soft)" : "transparent",
              color: view === "audit" ? "var(--ink)" : "var(--ink-secondary)",
              fontWeight: view === "audit" ? 500 : 400,
            }}
          >
            <span>Activity log</span>
            <span style={{ color: "var(--ink-muted)" }}>Audit</span>
          </button>

          <button
            onClick={() => setSourcesOpen(true)}
            className="w-full flex items-center justify-between rounded-lg px-3 py-2 transition cursor-pointer hover:opacity-90"
            style={{ color: "var(--ink-secondary)" }}
          >
            <span>Sources</span>
            <span style={{ color: "var(--ink-muted)" }}>
              {stats?.sources_enabled ?? ""}
            </span>
          </button>

          <button
            onClick={() => setSettingsOpen(true)}
            className="w-full flex items-center justify-between rounded-lg px-3 py-2 transition cursor-pointer hover:opacity-90"
            style={{ color: "var(--ink-secondary)" }}
          >
            <span>Settings & API Keys</span>
            <span style={{ color: "var(--ink-muted)" }}>BYOK</span>
          </button>

          <button
            onClick={() => setDark((d) => !d)}
            className="w-full flex items-center justify-between rounded-lg px-3 py-2 transition cursor-pointer hover:opacity-90"
            style={{ color: "var(--ink-secondary)" }}
          >
            <span>{dark ? "Light mode" : "Dark mode"}</span>
            <span>{dark ? "☀" : "☾"}</span>
          </button>

          <div
            className="mt-2 pt-2 border-t flex items-center justify-between gap-2 px-2"
            style={{ borderColor: "var(--border)" }}
          >
            <div className="min-w-0">
              <p className="text-xs font-medium truncate" style={{ color: "var(--ink)" }}>
                {currentUser.display_name}
              </p>
              <p className="text-[10px] truncate" style={{ color: "var(--ink-muted)" }}>
                {currentUser.email}
              </p>
            </div>
            <button
              onClick={handleLogout}
              className="shrink-0 rounded-lg border px-2 py-1 text-[10px] font-medium cursor-pointer hover:opacity-80"
              style={{ borderColor: "var(--border-strong)", color: "var(--ink-secondary)" }}
              title="Sign out"
            >
              Sign out
            </button>
          </div>
        </div>
      </aside>

      {/* Main Canvas */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Minimal Top Header */}
        <header className="h-12 shrink-0 px-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5 min-w-0">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                className="rounded-lg p-1.5 transition hover:opacity-80 cursor-pointer"
                style={{ color: "var(--ink-muted)" }}
                title="Open sidebar"
                aria-label="Open sidebar"
              >
                <svg width="18" height="18" viewBox="0 0 16 16" fill="none">
                  <rect
                    x="2"
                    y="2.5"
                    width="12"
                    height="11"
                    rx="2"
                    stroke="currentColor"
                    strokeWidth="1.4"
                  />
                  <path d="M6 2.5V13.5" stroke="currentColor" strokeWidth="1.4" />
                </svg>
              </button>
            )}
            {view === "chat" && activeConvId !== null && (
              <span
                className="text-sm font-medium truncate"
                style={{ color: "var(--ink-secondary)" }}
              >
                {conversations.find((c) => c.id === activeConvId)?.title || "Chat"}
              </span>
            )}
          </div>

          {toast && (
            <div
              className="rounded-full border px-3 py-1 text-xs shadow-xs"
              style={{
                backgroundColor: "var(--bg-card)",
                borderColor: toast.tone === "err" ? "#e11d48" : "var(--border-strong)",
                color: toast.tone === "err" ? "#e11d48" : "var(--ink-secondary)",
              }}
            >
              {toast.text}
            </div>
          )}

          <div className="w-8" />
        </header>

        {view === "chat" ? (
          <AgentChatView
            conversationId={activeConvId}
            messages={messages}
            models={models}
            selectedModel={selectedModel}
            onSelectModel={handleSelectModel}
            onMessagesChange={setMessages}
            onConversationCreated={handleConversationCreated}
            onBriefsSaved={loadBriefs}
            onUnauthorized={handleUnauthorized}
            incomingPrompt={incomingPrompt}
            onIncomingPromptHandled={() => setIncomingPrompt(null)}
          />
        ) : view === "admin" && currentUser.role === "admin" ? (
          <AdminDashboardView currentUser={currentUser} onUnauthorized={handleUnauthorized} />
        ) : view === "audit" ? (
          <AuditLogsView onUnauthorized={handleUnauthorized} />
        ) : (
          <main className="flex-1 overflow-y-auto px-4 sm:px-8 pb-12 pt-4">
            <div className="max-w-4xl mx-auto space-y-6">
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div>
                  <h1 className="font-serif-display text-3xl font-normal tracking-tight">
                    {view === "saved" ? "Saved briefs" : "Intelligence feed"}
                  </h1>
                  <p className="text-xs mt-1" style={{ color: "var(--ink-muted)" }}>
                    {stats
                      ? `${stats.total} briefs · ${stats.high_priority} high impact · ${stats.bookmarked} saved`
                      : "Loading your latest intelligence…"}
                  </p>
                </div>

                <button
                  onClick={handleSync}
                  disabled={syncing}
                  className="rounded-full border px-4 py-1.5 text-xs font-medium transition cursor-pointer disabled:opacity-50"
                  style={{
                    backgroundColor: "var(--bg-card)",
                    borderColor: "var(--border-strong)",
                    color: "var(--ink)",
                  }}
                >
                  {syncing ? "Syncing…" : "Sync now"}
                </button>
              </div>

              {/* Clean Filter Strip */}
              <div
                className="flex flex-wrap items-center justify-between gap-3 border-b pb-3"
                style={{ borderColor: "var(--border)" }}
              >
                <div className="flex flex-wrap gap-1.5">
                  {DOMAIN_TABS.map((tab) => {
                    const active = domain === tab.key;
                    return (
                      <button
                        key={tab.key}
                        onClick={() => setDomain(tab.key)}
                        className="rounded-full px-3 py-1 text-xs font-medium transition cursor-pointer"
                        style={
                          active
                            ? {
                                backgroundColor: "var(--ink)",
                                color: "var(--bg)",
                              }
                            : {
                                backgroundColor: "transparent",
                                color: "var(--ink-muted)",
                              }
                        }
                      >
                        {tab.label}
                      </button>
                    );
                  })}
                </div>

                <div className="flex items-center gap-2">
                  <div className="relative">
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="Filter…"
                      className="rounded-full border pl-3 pr-7 py-1 text-xs focus:outline-none w-40 sm:w-48"
                      style={{
                        backgroundColor: "var(--bg-card)",
                        borderColor: "var(--border)",
                        color: "var(--ink)",
                      }}
                    />
                    {searchQuery && (
                      <button
                        onClick={() => setSearchQuery("")}
                        className="absolute right-2.5 top-1 text-xs cursor-pointer"
                        style={{ color: "var(--ink-muted)" }}
                      >
                        ✕
                      </button>
                    )}
                  </div>
                  <select
                    value={minScore}
                    onChange={(e) => setMinScore(Number(e.target.value))}
                    className="rounded-full border px-2.5 py-1 text-xs focus:outline-none cursor-pointer"
                    style={{
                      backgroundColor: "var(--bg-card)",
                      borderColor: "var(--border)",
                      color: "var(--ink-secondary)",
                    }}
                  >
                    <option value={1}>All scores</option>
                    <option value={4}>4+ only</option>
                    <option value={5}>5/5 only</option>
                  </select>
                </div>
              </div>

              {loadingBriefs ? (
                <div className="grid gap-4 md:grid-cols-2">
                  {[1, 2, 3, 4].map((n) => (
                    <div
                      key={n}
                      className="h-44 rounded-2xl border animate-pulse"
                      style={{
                        backgroundColor: "var(--bg-soft)",
                        borderColor: "var(--border)",
                      }}
                    />
                  ))}
                </div>
              ) : items.length === 0 ? (
                <div
                  className="rounded-2xl border border-dashed p-12 text-center space-y-3"
                  style={{ borderColor: "var(--border-strong)" }}
                >
                  <p className="text-sm" style={{ color: "var(--ink-muted)" }}>
                    {view === "saved"
                      ? "No saved briefs yet. Star any item in your feed to keep it here."
                      : "No briefs match your current filter."}
                  </p>
                  <button
                    onClick={handleNewChat}
                    className="rounded-full px-4 py-1.5 text-xs font-medium cursor-pointer"
                    style={{
                      backgroundColor: "var(--accent)",
                      color: "var(--accent-ink)",
                    }}
                  >
                    Ask in chat
                  </button>
                </div>
              ) : (
                <div className="grid gap-4 md:grid-cols-2">
                  {items.map((item) => (
                    <BriefCard
                      key={item.id}
                      item={item}
                      selectedModel={selectedModel}
                      onBookmark={handleBookmark}
                      onDelete={handleDeleteBrief}
                      onAskAgent={handleAskAgent}
                      onUnauthorized={handleUnauthorized}
                    />
                  ))}
                </div>
              )}
            </div>
          </main>
        )}
      </div>

      <SourcesModal
        open={sourcesOpen}
        onClose={() => setSourcesOpen(false)}
        onUnauthorized={handleUnauthorized}
        onChanged={loadBriefs}
      />

      <SettingsModal
        open={settingsOpen}
        user={currentUser}
        quotas={quotas}
        onClose={() => setSettingsOpen(false)}
        onKeysChanged={() => {
          loadModels();
          loadBriefs();
        }}
        onUnauthorized={handleUnauthorized}
      />
    </div>
  );
}
