export type DomainKey =
  | "all"
  | "ai"
  | "cybersecurity"
  | "ethiopia_business"
  | "general_tech";

export type ViewMode = "chat" | "feed" | "saved" | "audit" | "admin";

export type UserProfile = {
  id: number;
  email: string;
  display_name: string;
  role: "user" | "admin";
  created_at: string;
  last_login_at?: string | null;
};

export type QuotaItem = {
  used: number;
  limit: number; // 0 = unlimited
  remaining: number | null;
};

export type UserQuotas = {
  research: QuotaItem;
  sync: QuotaItem;
  deep_dive: QuotaItem;
};

export type ApiKeyStatus = {
  provider: "gemini" | "openai" | "deepseek" | "anthropic" | string;
  configured: boolean;
  key_hint: string | null;
  updated_at: string | null;
  server_configured: boolean;
};

export type ModelInfo = {
  id: string;
  name: string;
  short_label: string;
  provider: "gemini" | "anthropic" | "openai" | "deepseek" | string;
  tier: string;
  description: string;
  configured: boolean;
  key_source?: "byok" | "server" | "none";
  env_var: string;
  is_default: boolean;
};

export type Brief = {
  id: number;
  user_id?: number | null;
  title: string;
  url: string;
  source: string;
  domain: Exclude<DomainKey, "all">;
  published_at: string | null;
  summary: string;
  career_takeaway: string;
  relevance_score: number;
  bookmarked: number;
  has_deep_dive?: number;
  created_at?: string;
};

export type Stats = {
  total: number;
  bookmarked: number;
  high_priority: number;
  sources_enabled?: number;
  by_domain: Record<string, number>;
  quotas?: UserQuotas;
};

export type ResearchSource = {
  title: string;
  url: string;
  source: string;
  published_at: string | null;
};

export type ResearchResult = {
  conversation_id: number;
  conversation_title: string;
  query: string;
  saved_briefs: number;
  used_byok?: boolean;
  model_used?: string;
  model_label?: string;
  answer: string;
  key_takeaways: string[];
  recommended_next_steps: string[];
  follow_up_questions?: string[];
  sources: ResearchSource[];
};

export type ConversationSummary = {
  id: number;
  title: string;
  domain_focus: DomainKey;
  model?: string | null;
  created_at: string;
  updated_at: string;
  message_count: number;
};

export type ChatMessage = {
  id: string | number;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  research?: ResearchResult | null;
  error?: string;
};

export type DeepDiveResult = {
  brief_id: number;
  cached?: boolean;
  cached_at?: string | null;
  used_byok?: boolean;
  model_used?: string;
  model_label?: string;
  technical_breakdown: string;
  security_or_ai_impact: string;
  ethiopia_relevance: string;
  hands_on_exercise: string;
};

export type SourceItem = {
  id: number;
  user_id?: number | null;
  name: string;
  source_type: "rss" | "search_query";
  value: string;
  domain: Exclude<DomainKey, "all">;
  enabled: number;
};

export type AuditLogEntry = {
  id: number;
  user_id?: number | null;
  request_id: string | null;
  event_type: string;
  severity: "info" | "warning" | "error";
  method: string | null;
  path: string | null;
  status_code: number | null;
  client_ip: string | null;
  model: string | null;
  summary: string;
  duration_ms: number | null;
  created_at: string;
};

export type AuditLogsResponse = {
  items: AuditLogEntry[];
  counts: { info: number; warning: number; error: number };
  total: number;
  event_types: string[];
};

export const DOMAIN_LABELS: Record<Exclude<DomainKey, "all">, string> = {
  ai: "AI & Models",
  cybersecurity: "Cybersecurity",
  ethiopia_business: "Ethiopia Tech & Biz",
  general_tech: "General Tech",
};

export const DOMAIN_SHORT: Record<DomainKey, string> = {
  all: "All topics",
  ai: "AI",
  cybersecurity: "Cyber",
  ethiopia_business: "Ethiopia",
  general_tech: "Tech",
};

export type AdminSettings = {
  allow_registration: boolean;
  daily_research_quota: number;
  daily_sync_quota: number;
  daily_deep_dive_quota: number;
};

export type AdminOverview = {
  users: {
    total: number;
    admins: number;
    suspended: number;
    active_today: number;
    active_7d: number;
  };
  content: {
    conversations: number;
    messages: number;
    briefs: number;
    cached_deep_dives: number;
  };
  usage: {
    today_total: number;
    today_byok: number;
    today_server: number;
    byok_keys_stored: number;
  };
  top_models: { model: string; count: number }[];
  daily_activity: { day: string; label: string; requests: number; signups: number }[];
  settings: AdminSettings;
};

export type AdminUserRow = {
  id: number;
  email: string;
  display_name: string;
  role: "user" | "admin";
  is_active: number;
  created_at: string;
  last_login_at: string | null;
  conversation_count: number;
  bookmark_count: number;
  byok_count: number;
  total_requests: number;
  today_research_used: number;
};
