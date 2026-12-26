# Abiye Agent — Complete System Documentation & Enhancement Guide

This document explains how **Abiye Agent** (your Personal AI & Cyber Research Agent) works from end to end—its purpose, Claude-inspired architecture, multi-model provider layer, database schema, API contract, security design, deployment setup, changelog, and future enhancement roadmap.

Every update made to the codebase is recorded here so any new user or developer can read this file once and immediately understand, run, and extend the agent.

---

## 1. What This Agent Does

**Abiye Agent** is a personal intelligence and research assistant focused on helping a software engineer in Ethiopia become an expert in:

- **AI & Models** — new model releases, open-weight LLMs, benchmarks, and research papers.
- **Cybersecurity** — data breaches, ransomware campaigns, zero-days, and CISA Known Exploited Vulnerabilities (KEV).
- **Ethiopia Tech & Business** — startups, fintech, telecom (Ethio Telecom, Safaricom), banking, and digital economy news.
- **General Tech** — cloud infrastructure, developer tools, and software engineering trends.

It works in two complementary modes:

1. **Automated Feed Sync (`Sync feeds`)** — pulls items from configured RSS feeds, Google News RSS search queries, and CISA KEV; deduplicates against SQLite; analyzes unseen items with your selected AI model into structured summaries, career takeaways, and relevance scores (`1–5`).
2. **Multi-Turn Research Chat (`New chat`)** — accepts any natural-language question, searches the live internet (Google News RSS + DuckDuckGo HTML) plus your saved briefs, remembers recent conversation turns, lets you **switch AI models inside the composer** (like Claude's model selector), and synthesizes a clear briefing with takeaways, next steps, clickable sources, and follow-up questions.

---

## 2. High-Level Architecture (Claude-Style Layered Design)

```mermaid
flowchart LR
    U[User in Browser] -->|React + Vite + Tailwind| SPA[Frontend UI\nModelPicker + Chat + Feed]
    SPA -->|/api/* JSON + optional Bearer token| API[FastAPI Router\nmain.py]

    API --> CFG[config.py\nEnv & paths]
    API --> SCH[schemas.py\nPydantic contracts]
    API --> REG[models_registry.py\nMulti-model catalog]
    API --> DB[(db.py · SQLite WAL\nbriefs, sources,\nconversations, messages)]
    API --> TOOLS[tools.py\nRSS, Google News,\nDuckDuckGo, CISA KEV]
    API --> AGENT[agent.py\nOrchestration]

    AGENT --> PRM[prompts.py\nSafe XML prompts]
    AGENT --> PRV[providers.py\nUnified LLM Client]

    TOOLS --> WEB[(Live Internet)]
    PRV --> GEM[(Google Gemini\n3.5 / 3.8 / 4 Series)]
    PRV --> OAI[(OpenAI ChatGPT)]
    PRV --> DSK[(DeepSeek V3 / R1)]
    PRV --> ANT[(Anthropic Claude)]
```

In **local development**, Vite runs on `http://localhost:5173` and proxies `/api` requests to FastAPI on `http://localhost:8000`.
In **production (Docker / Render / VPS)**, a single multi-stage `Dockerfile` and single `docker-compose.yml` serve both `/api/*` and the compiled React app from `/app/static` on **one port (`8000`)**.

---

## 3. Repository Structure

```text
abiye-agent/
├── backend/
│   ├── app/
│   │   ├── main.py             # Thin FastAPI router, request-ID middleware, global error handler, SPA serving
│   │   ├── config.py           # Centralized env vars, LOG_LEVEL, DB/static paths, provider key helpers
│   │   ├── logging_config.py   # Structured stdout logger with per-request correlation IDs
│   │   ├── errors.py           # Maps raw upstream/DB exceptions to safe user-facing messages
│   │   ├── schemas.py          # Pydantic request & structured AI output schemas
│   │   ├── models_registry.py  # Curated model catalog (Gemini, Claude, OpenAI) & resolver
│   │   ├── prompts.py          # System instructions & XML-delimited prompt builders
│   │   ├── providers.py        # Unified structured JSON client (Gemini SDK, Anthropic & OpenAI via httpx)
│   │   ├── agent.py            # High-level orchestration (analyze_articles, run_research_agent, deep_dive_brief)
│   │   ├── tools.py            # RSS fetcher, Google News search, DuckDuckGo parser, CISA KEV
│   │   └── db.py               # SQLite WAL mode, idempotent migrations, CRUD for all tables
│   ├── tests/
│   │   └── test_api.py         # Offline unit tests (mocked web + LLM, temp SQLite DB)
│   ├── requirements.txt        # Python dependencies
│   └── .env.example            # Environment variable template
├── frontend/
│   ├── index.html              # App metadata, terracotta emblem icon, Inter + Newsreader fonts
│   └── src/
│       ├── main.tsx            # React entrypoint
│       ├── index.css           # Warm parchment light & warm dark CSS custom properties
│       ├── types.ts            # Shared TypeScript interfaces & domain labels
│       ├── api.ts              # Fetch wrapper with optional Bearer token & 401 handling
│       ├── App.tsx             # Collapsible sidebar, theme toggle, model state, chat/feed/saved shell
│       └── components/
│           ├── BrandMark.tsx      # Terracotta starburst SVG emblem
│           ├── ModelPicker.tsx    # Claude-style floating model selector popover
│           ├── AgentChatView.tsx  # Centered greeting home & reading-width multi-turn chat
│           ├── AuthScreen.tsx     # Claude-style Sign In & Create Account screen
│           ├── SettingsModal.tsx  # Account info, daily quota meters & encrypted BYOK API keys
│           ├── AdminDashboardView.tsx # Admin-only user management, stats & live controls console
│           ├── AuditLogsView.tsx  # Read-only Security & Activity audit log viewer
│           ├── BriefCard.tsx      # Editorial brief card with Ask in chat & Deep dive
│           └── SourcesModal.tsx   # Add, pause/resume, and remove RSS/search sources
├── .github/
│   └── workflows/
│       └── ci.yml              # GitHub Actions CI (backend tests, frontend build, Docker check)
├── Dockerfile                  # Single multi-stage Node 22 + Python 3.12-slim container
├── .dockerignore               # Excludes .env, .venv, *.db, node_modules, tests
├── docker-compose.yml          # One-command self-hosted deployment with /data volume
├── netlify.toml                # Netlify frontend build, security headers & /api/* proxy
├── render.yaml                 # Optional backend Docker Blueprint configuration
├── README.md                   # Quick-start and deployment commands
└── AGENT_DOCUMENTATION.md      # This file (always updated on every change)
```

---

## 4. Multi-Model & Multi-Provider System

The agent uses a **provider-agnostic registry** (`backend/app/models_registry.py` + `backend/app/providers.py`), matching how modern Claude/multi-model assistants separate routing from orchestration.

### Supported Models Out of the Box

| Model ID | Short Label | Provider | Tier | Env Var Required |
| --- | --- | --- | --- | --- |
| `gemini-3.5-flash-lite` | Flash Lite | Google Gemini | Fast *(default)* | `GEMINI_API_KEY` |
| `gemini-3.8-flash` | 3.8 Flash | Google Gemini | Balanced | `GEMINI_API_KEY` |
| `gemini-4-helium` | 4 Helium | Google Gemini | Deep | `GEMINI_API_KEY` |
| `gemini-4-hydrogen` | 4 Hydrogen | Google Gemini | Deep | `GEMINI_API_KEY` |
| `gemini-4-neon` | 4 Neon | Google Gemini | Pro *(higher quota)* | `GEMINI_API_KEY` |
| `gemini-4-carbon` | 4 Carbon | Google Gemini | Pro *(higher quota)* | `GEMINI_API_KEY` |
| `gpt-4o-mini` | 4o mini | OpenAI ChatGPT | Fast | `OPENAI_API_KEY` |
| `gpt-4o` | GPT-4o | OpenAI ChatGPT | Balanced | `OPENAI_API_KEY` |
| `o3-mini` | o3-mini | OpenAI ChatGPT | Reasoning | `OPENAI_API_KEY` |
| `deepseek-chat` | DeepSeek V3 | DeepSeek | Balanced | `DEEPSEEK_API_KEY` |
| `deepseek-reasoner` | DeepSeek R1 | DeepSeek | Reasoning | `DEEPSEEK_API_KEY` |
| `claude-sonnet-4-5` | Sonnet 4.5 | Anthropic Claude | Balanced | `ANTHROPIC_API_KEY` |
| `claude-haiku-4-5` | Haiku 4.5 | Anthropic Claude | Fast | `ANTHROPIC_API_KEY` |

> **Gemini 4 Availability Note**: `gemini-4-helium` and `gemini-4-hydrogen` are enabled on standard keys (may temporarily return `503` during high-demand spikes). `gemini-4-neon` and `gemini-4-carbon` require higher-quota/paid plans (`429` on free quota). Retired models `gemini-2.5-flash`, `gemini-2.5-pro`, and `gemini-4-argon` return `404` for new keys and were intentionally excluded.

- **Automatic availability detection**: `GET /api/models` reports `configured: true/false` per model based on which API keys are set. Unconfigured providers remain visible in the grouped selector as disabled with a quiet hint (`Add DEEPSEEK_API_KEY in backend/.env`).
- **Zero extra SDK bloat**: Gemini uses the official `google-genai` SDK; OpenAI ChatGPT, DeepSeek (`https://api.deepseek.com/chat/completions`), and Anthropic Claude use `httpx` directly.
- **Reasoning-model compatibility**: `o3-mini` and `deepseek-reasoner` omit custom `temperature` and strict `response_format` fields and extract JSON cleanly.
- **Per-conversation model persistence**: Switching models saves to `localStorage` and updates `conversations.model` via `PATCH /api/conversations/{id}`. Re-opening an older chat restores its model automatically.
- **How to add a new model**: Add a single `ModelSpec(...)` entry to `MODEL_CATALOG` in `backend/app/models_registry.py`—no frontend changes needed!

---

## 5. Core Workflows Explained

### A. Feed Sync Pipeline (`POST /api/sync`)

1. `tools.fetch_all_sources()` reads enabled sources from SQLite (`rss` and `search_query`) plus CISA KEV.
2. `db.filter_unseen()` deduplicates using `SHA-256(url)` (`url_hash` UNIQUE constraint) so already-analyzed articles are never re-sent to an LLM.
3. `agent.analyze_articles()` batches unseen articles (`batch_size=10`) and calls `providers.generate_structured_json()` with your selected model and the `DigestBatch` schema.
4. `db.save_briefs()` persists the structured briefs in SQLite.

### B. Multi-Turn Research Chat (`POST /api/agent/research`)

1. Resolves the requested model (falling back to `GEMINI_MODEL` / `gemini-3.5-flash-lite`).
2. Creates a new conversation (or loads the existing conversation's last 6 turns and updates its active `model`).
3. Searches the live web via `tools.search_internet()` (Google News RSS + DuckDuckGo HTML, max 10 deduplicated results).
4. Pulls up to 5 matching local briefs from SQLite.
5. Calls `agent.run_research_agent()` using `<conversation_history>`, `<search_results>`, and `<local_briefs>` to return `ResearchSynthesis` (`answer`, `key_takeaways`, `recommended_next_steps`, `follow_up_questions`, plus `model_used` & `model_label`).
6. Optionally analyzes & saves up to 5 unseen web results into `briefs` when `save_briefs` is checked.
7. Stores both user and assistant messages (with metadata JSON) in SQLite.

### C. Technical Deep Dive (`POST /api/briefs/{id}/deep-dive`)

Generates a structured `DeepDiveAnalysis` (`technical_breakdown`, `security_or_ai_impact`, `ethiopia_relevance`, `hands_on_exercise`) using the currently selected model.

---

## 6. Database Schema (SQLite with WAL Mode)

File location: `DB_PATH` env var (defaults to `backend/abiye_agent.db`; `/data/abiye_agent.db` in Docker).

| Table | Purpose | Key Columns |
| --- | --- | --- |
| `briefs` | Analyzed news & CVE briefs | `id`, `url_hash` (UNIQUE), `title`, `url`, `source`, `domain`, `published_at`, `summary`, `career_takeaway`, `relevance_score` (1–5), `bookmarked` (0/1), `created_at` |
| `sources` | Configurable RSS feeds & search topics | `id`, `name`, `source_type` (`rss` \| `search_query`), `value` (UNIQUE), `domain`, `enabled` (0/1), `created_at` |
| `conversations` | Persistent chat threads | `id`, `title`, `domain_focus`, `model`, `created_at`, `updated_at` |
| `messages` | Ordered turns per conversation | `id`, `conversation_id` (FK CASCADE), `role` (`user` \| `assistant`), `content`, `metadata_json`, `created_at` |
| `audit_logs` | Read-only security & interaction audit trail | `id`, `request_id`, `event_type`, `severity` (`info` \| `warning` \| `error`), `method`, `path`, `status_code`, `client_ip`, `model`, `summary`, `duration_ms`, `created_at` |

### Idempotent Migrations
- On startup, `init_db()` automatically upgrades older SQLite DB files:
  - Replaces blocked `https://rsshub.app/huggingface/daily-papers` with `https://export.arxiv.org/rss/cs.AI`.
  - Adds the `model` column to `conversations` if missing (`ALTER TABLE`).
  - Migrates retired `gemini-2.5-pro` / `gemini-2.5-flash` conversation selections to `gemini-3.8-flash`.

---

## 7. REST API Reference

Every endpoint except `GET /api/health`, `POST /api/auth/register`, `POST /api/auth/login`, and `POST /api/auth/logout` requires a valid `abiye_session` `HttpOnly` cookie (or `Authorization: Bearer <session_token>`). Multi-user endpoints added in v1.0: `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `GET /api/settings/api-keys`, `PUT /api/settings/api-keys`, and `DELETE /api/settings/api-keys/{provider}`.

| Method & Path | Description |
| --- | --- |
| `GET /api/health` | Status, default model, provider key flags (`gemini_configured`, `openai_configured`, `deepseek_configured`, `anthropic_configured`), `auth_required` |
| `GET /api/models` | List available models, default model ID, tier, descriptions, and `configured` status |
| `GET /api/stats` | Brief counts (`total`, `bookmarked`, `high_priority`, `sources_enabled`, `by_domain`) |
| `GET /api/audit-logs` | Read-only security & interaction audit log (`event_type`, `severity`, `q`, `limit`) |
| `POST /api/sync` | Fetch enabled sources + CISA KEV, deduplicate, analyze (accepts optional `{ "model": "..." }`) |
| `GET /api/briefs` | List briefs (`domain`, `bookmarked`, `q`, `min_score`, `limit`) |
| `PATCH /api/briefs/{id}/bookmark` | Toggle bookmark status |
| `DELETE /api/briefs/{id}` | Delete a brief |
| `POST /api/briefs/{id}/deep-dive` | Generate a structured technical deep-dive (accepts optional `{ "model": "..." }`) |
| `GET /api/conversations` | List saved chat threads with `model` and `message_count` |
| `GET /api/conversations/{id}` | Fetch one chat thread with all messages and metadata |
| `PATCH /api/conversations/{id}` | Rename a chat (`title`) or switch its active model (`model`) |
| `DELETE /api/conversations/{id}` | Delete a chat thread and its messages |
| `POST /api/agent/research` | Live web search + multi-turn AI synthesis (accepts `query`, `domain_focus`, `save_briefs`, `conversation_id`, `model`) |
| `GET /api/sources` | List all configured sources |
| `POST /api/sources` | Add a new RSS feed or search query source |
| `PATCH /api/sources/{id}/toggle` | Enable or pause a source |
| `DELETE /api/sources/{id}` | Delete a source |

---

## 8. Security & Safety Design

- **Safe error handling & structured logging**: Raw SDK/network errors and tracebacks are logged server-side with `X-Request-ID` correlation IDs (`logging_config.py` + `errors.py`) and never leaked directly to the browser. Clients receive clear, actionable messages with a short `(Ref: <id>)`.
- **Read-only security audit trail**: Every key interaction (research queries, feed syncs, deep dives, bookmarks, deletions, source changes, invalid model rejections, unauthorized access attempts, and AI/server errors) is stored in `audit_logs` with `request_id`, `client_ip`, `status_code`, and `duration_ms`—never logging API keys, tokens, or passphrases. Viewable anytime under **Activity log** in the sidebar.
- **Prompt-injection isolation**: All untrusted article snippets, web results, saved briefs, and history are wrapped in JSON inside XML-style delimiters (`<articles>`, `<search_results>`, `<local_briefs>`, `<conversation_history>`) with explicit instructions to ignore embedded commands.
- **URL validation**: Only `http` and `https` schemes are allowed for scraped links and user-added RSS feeds.
- **Constant-time auth check**: Optional `APP_ACCESS_KEY` is verified with `secrets.compare_digest()`.
- **No secrets in Git or Docker images**: `.env` and `*.db*` are listed in `.gitignore` and `.dockerignore`.
- **Non-root container**: Docker runtime runs as UID `1000` (`appuser`).
- **Path-traversal protection**: SPA static serving confirms resolved file paths stay inside `STATIC_DIR`.

---

## 9. Configuration (Environment Variables)

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes *(for default)* | — | Google Gemini API key |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Default Gemini model ID |
| `OPENAI_API_KEY` | No | — | Enables ChatGPT GPT-4o mini, GPT-4o & o3-mini |
| `DEEPSEEK_API_KEY` | No | — | Enables DeepSeek V3 (`deepseek-chat`) & DeepSeek R1 (`deepseek-reasoner`) |
| `ANTHROPIC_API_KEY` | No | — | Enables Claude Sonnet 4.5 & Haiku 4.5 |
| `APP_ACCESS_KEY` | No | *(empty)* | Enables passphrase lock on all `/api/*` endpoints except `/api/health` |
| `LOG_LEVEL` | No | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`); `DEBUG` enables verbose feed/HTTP debugging |
| `DB_PATH` | No | `backend/abiye_agent.db` | SQLite database file path (`/data/abiye_agent.db` in Docker) |
| `ALLOWED_ORIGINS` | No | `http://localhost:5173,http://127.0.0.1:5173` | Allowed CORS origins |
| `STATIC_DIR` | No | auto-detected | Built React frontend directory served by FastAPI |

---

## 10. Changelog

- **v1.2 — Admin User Management, Statistics Dashboard, Live Controls & Bootstrap Persistence (2026-12-26):** Added `is_active` column migration on `users`, `app_settings` key/value table for runtime overrides, and idempotent `ensure_admin_seed()` (`ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_DISPLAY_NAME`) so deployments on ephemeral hosts can auto-restore the admin account on startup. Added `require_admin` RBAC guard (`403` for non-admins) and endpoints `GET /api/admin/overview`, `GET /api/admin/users`, `PATCH /api/admin/users/{id}` (role + suspend/reactivate with automatic session revocation and self-protection), `POST /api/admin/users/{id}/revoke-sessions`, `DELETE /api/admin/users/{id}`, and `GET/PATCH /api/admin/settings` (live registration toggle & daily quotas). Added `AdminDashboardView.tsx` in the React frontend with Overview KPIs, 7-day activity chart, Top Models breakdown, searchable/filterable Users table, and Controls tab (visible only to `role === 'admin'`). Updated `render.yaml`, `backend/.env.example`, `README.md`, and `backend/tests/test_api.py` (all 9 unit tests passing). Retained v1.1 SQLite-cached deep dives and Claude-style SSE streaming (`POST /api/agent/research/stream`).
- **v1.1 — Cached Deep Dives in SQLite & SSE Streaming Chat (2026-12-26):** Added idempotent `deep_dive_json`, `deep_dive_model`, and `deep_dive_at` columns to `briefs` in `backend/app/db.py` plus `save_brief_deep_dive()` and `has_deep_dive` flag in feed listings. Updated `POST /api/briefs/{id}/deep-dive` to serve cached deep dives immediately with zero LLM cost and zero daily quota usage (`cached: true`), with optional `refresh: true` (or `?refresh=true`) to regenerate. Updated `BriefCard.tsx` with a `Cached` badge and **Regenerate** button. Added `POST /api/agent/research/stream` Server-Sent Events (SSE) endpoint (`status`, `sources`, `token`, `done`, `error` events with `X-Accel-Buffering: no`) and updated `AgentChatView.tsx` to stream live stage updates, early sources, and word-chunked assistant replies with a blinking cursor while preserving structured `ResearchSynthesis` output. Added unit tests for both features in `backend/tests/test_api.py`.
- **v1.0 — Public Multi-User Accounts, Shared Feed, Quotas & BYOK (2026-12-25):** Upgraded Abiye Agent from single-user (`APP_ACCESS_KEY`) to full public multi-user accounts. Added `backend/app/auth.py` with stdlib memory-hard `scrypt` password hashing, server-side SQLite `sessions` with `HttpOnly`, `SameSite=Lax` cookies (Bearer header also accepted), and Fernet encryption (`ENCRYPTION_KEY`) for per-user BYOK API keys. Added `users`, `sessions`, `user_api_keys`, `user_briefs`, and `usage_logs` tables plus idempotent `user_id` migrations on `briefs`, `sources`, `conversations`, and `audit_logs` in `backend/app/db.py`. Implemented shared global feed (`briefs.user_id IS NULL`, populated by admin sync) with isolated per-user bookmarks (`user_briefs`), private research briefs (`briefs.user_id = user.id`), private custom sources, strictly scoped conversations/messages, and role-scoped audit logs (users see own; admins see all). Added daily free-tier server quotas (`DAILY_RESEARCH_QUOTA`, `DAILY_SYNC_QUOTA`, `DAILY_DEEP_DIVE_QUOTA`) bypassed automatically when using a personal BYOK key. Added `/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`, `/api/settings/api-keys`, and updated frontend with `AuthScreen.tsx`, `SettingsModal.tsx`, `BYOK` badge in `ModelPicker.tsx`, cookie-based `apiFetch`, and sidebar account/sign-out footer. First registered user becomes `admin` and adopts any pre-existing legacy conversations and bookmarks. Updated `backend/tests/test_api.py`, `backend/requirements.txt` (`cryptography>=42.0`), `backend/.env.example`, `render.yaml`, `README.md`, and `AGENT_DOCUMENTATION.md`.
### v0.10 — Netlify Frontend Deployment Config (2026-12-25)
- Added `netlify.toml` at repo root to build and publish `frontend/dist` on Netlify with Node 22, security headers, SPA fallback, and `/api/*` proxy redirect to your deployed FastAPI backend.
- Added optional `VITE_API_BASE_URL` / `apiUrl()` helper in `frontend/src/api.ts` (defaults to same-origin `""`, so Docker, Vite dev proxy, and Netlify proxy all work with zero changes).
- Note: Netlify hosts the static React frontend only; the Python FastAPI + SQLite backend still runs in Docker (e.g., Railway, Fly.io, Render, or a VPS).

### v0.9 — GitHub Actions CI & Render CD Blueprint (2026-12-25)
- Added `.github/workflows/ci.yml` running backend unit tests (`unittest`), frontend TypeScript + Vite build, and a production Docker image check on every push and PR to `main`.
- Enhanced `render.yaml` with `branch: main`, `autoDeploy: true`, `region: frankfurt`, `LOG_LEVEL: INFO`, and commented optional provider key slots (`OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `ANTHROPIC_API_KEY`).

### v0.8 — Full Project Rename to Abiye Agent (2026-12-25)
- Renamed package, Docker service/image/container/volume, Render config, logger namespace, localStorage keys, default DB path, and test class from `intel-agent` / `intel_agent` / `intel.db` to **`abiye-agent`** / **`abiye_agent`** / **`abiye_agent.db`** / **`abiye_data`**.
- Updated `frontend/package.json`, `frontend/src/api.ts`, `frontend/src/App.tsx`, `backend/app/config.py`, `backend/app/db.py`, `backend/app/logging_config.py`, `backend/tests/test_api.py`, `backend/.env.example`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `render.yaml`, `README.md`, and `AGENT_DOCUMENTATION.md`.
- Migrated existing Docker SQLite database cleanly from `intel_data` (`/data/intel.db`) to `abiye_data` (`/data/abiye_agent.db`).

### v0.7.1 — Pre-Git Review & Hardened `.gitignore` (2026-12-25)
- Expanded `.gitignore` to cover SQLite WAL files (`*.db-shm`, `*.db-wal`), all `__pycache__/` folders (including `backend/tests/__pycache__/`), `.env` / `.env.*` (while keeping `!.env.example`), Python/Node caches, logs, and editor/OS files.
- Verified zero hardcoded API keys or private keys exist across source files.

### v0.7 — Security & Interaction Audit Log (2026-12-25)
- Added `audit_logs` SQLite table with indexes and `record_audit_log()` / `list_audit_logs()` helpers in `backend/app/db.py`.
- Added `client_ip_var` ContextVar in `backend/app/logging_config.py` and automatic client IP capture (`X-Forwarded-For` aware) in `backend/app/main.py`.
- Recorded security and interaction events (`auth_failed`, `research_query`, `feed_sync`, `deep_dive`, `brief_bookmarked`, `brief_deleted`, `source_added`, `source_toggled`, `source_deleted`, `source_rejected`, `conversation_updated`, `conversation_deleted`, `model_rejected`, `ai_error`, `server_error`) without ever storing secrets or passphrases.
- Exposed read-only `GET /api/audit-logs` with `severity`, `event_type`, `q`, and `limit` filters.
- Built `frontend/src/components/AuditLogsView.tsx` and added **Activity log** to the sidebar in `App.tsx`.
- Added `test_security_audit_logs_record_interactions` verifying audit recording and secret redaction.

### v0.6.1 — Renamed Agent to Abiye Agent (2026-12-25)
- Renamed user-facing branding from **Intel** / **Personal Intel Agent** to **Abiye Agent** in `frontend/index.html`, `frontend/src/App.tsx`, `backend/app/main.py`, `README.md`, and `AGENT_DOCUMENTATION.md`.
- Kept internal Docker volume (`intel_data`) and database path (`/data/intel.db`) unchanged to preserve all existing synced briefs and chat history.

### v0.6 — Structured Debugging Logger & Safe Error Handling (2026-12-25)
- Added `backend/app/logging_config.py` with structured timestamps, log levels (`LOG_LEVEL`, default `INFO`), logger names, and per-request correlation IDs (`X-Request-ID` header + `contextvars`).
- Added `backend/app/errors.py` (`classify_ai_error`, `safe_db_error`) so raw provider/SDK/database exceptions are logged with full stack traces **only on the server**, while the UI receives clean, friendly messages with `(Ref: <request_id>)`.
- Added HTTP request/latency logging middleware and global unhandled exception handler in `backend/app/main.py`.
- Replaced `print("[warn] ...")` in `tools.py` with structured `logger.warning/debug/info` and added timing/count logs in `providers.py`, `agent.py`, and `db.py`.
- Added unit test `test_safe_error_handling_hides_raw_upstream_errors` verifying no raw SDK payloads leak.
- Updated `backend/.env.example`, `README.md`, and `AGENT_DOCUMENTATION.md`.

### v0.5 — Gemini 4 Series, DeepSeek & ChatGPT o3-mini Support (2026-12-25)
- Added new **Google Gemini 4** models verified on the API: `gemini-4-helium`, `gemini-4-hydrogen`, `gemini-4-neon`, and `gemini-4-carbon` (excluded retired `gemini-4-argon`).
- Added **DeepSeek** provider (`DEEPSEEK_API_KEY`) supporting `deepseek-chat` (V3) and `deepseek-reasoner` (R1) via OpenAI-compatible HTTP client in `providers.py`.
- Added **ChatGPT `o3-mini`** reasoning model under OpenAI (`OPENAI_API_KEY`).
- Updated `providers.py` to handle reasoning models cleanly (omitting custom `temperature` & `response_format` when needed).
- Grouped `ModelPicker.tsx` cleanly by provider (**Google Gemini**, **OpenAI ChatGPT**, **DeepSeek**, **Anthropic Claude**).
- Exposed `deepseek_configured` in `/api/health`, updated `.env.example`, `README.md`, `test_api.py`, and `AGENT_DOCUMENTATION.md`.

### v0.4.1 — Replaced Retired `gemini-2.5-pro` with `gemini-3.8-flash` (2026-12-25)
- Replaced `gemini-2.5-pro` (which returned `404 NOT_FOUND` for new Google AI Studio keys) with verified **`gemini-3.8-flash`** in `backend/app/models_registry.py`.
- Added idempotent migration in `backend/app/db.py` updating any saved conversations referencing `gemini-2.5-pro` or `gemini-2.5-flash` to `gemini-3.8-flash`.
- Updated `AGENT_DOCUMENTATION.md` and `README.md`.

### v0.4 — Multi-Model Selection & Claude-Style Modular Architecture (2026-12-25)
- Split backend into clean layered modules: `config.py`, `schemas.py`, `models_registry.py`, `prompts.py`, `providers.py`, `agent.py`, `tools.py`, `db.py`, `main.py`.
- Added multi-provider structured generation supporting **Google Gemini** (`google-genai`), **Anthropic Claude**, and **OpenAI** (via `httpx`).
- Added `GET /api/models`, `PATCH /api/conversations/{id}`, optional `model` parameter on `/api/agent/research`, `/api/sync`, and `/api/briefs/{id}/deep-dive`.
- Added idempotent `conversations.model` SQLite migration.
- Added Claude-style floating `ModelPicker.tsx` inside the chat composer; assistant replies now show which model answered (`model_label`).
- Updated `backend/.env.example`, `README.md`, `test_api.py`, and `AGENT_DOCUMENTATION.md`.

### v0.3 — Claude-Style UI & Production Docker Deployment (2026-12-25)
- Redesigned frontend with warm parchment light mode (`#FAF9F5`) + warm dark mode, terracotta accent (`#C96442`), `Newsreader` serif + `Inter` sans typography, collapsible sidebar, centered greeting composer, and reading-width chat threads.
- Added SQLite WAL mode, persistent `conversations` & `messages` tables, optional `APP_ACCESS_KEY` passphrase lock, and FastAPI static SPA serving.
- Added single multi-stage `Dockerfile`, `.dockerignore`, `docker-compose.yml` (with persistent `/data` volume), and `render.yaml`.
- Migrated existing 43 synced briefs & 8 sources into the Docker volume.

### v0.2 — Gemini Model & Feed Fixes (2026-12-24)
- Switched default model from deprecated `gemini-2.5-flash` to `gemini-3.5-flash-lite`.
- Replaced blocked `rsshub.app/huggingface/daily-papers` (`403 Forbidden`) with `https://export.arxiv.org/rss/cs.AI`.

### v0.1 — Completed MVP (2026-12-24)
- Added `sources` watchlist table, live internet search (`Google News RSS` + `DuckDuckGo HTML`), technical deep dives, keyword/score filtering, and offline `unittest` suite.

---

## 11. Future Enhancements Roadmap

1. **Streaming Responses (SSE)**: Stream assistant output token-by-token in `/api/agent/research`.
2. **Cache Deep Dives in SQLite**: Save `deep_dive_json` on `briefs` so repeat views cost zero tokens.
3. **Scheduled Daily Sync**: Auto-run feed sync every morning via `APScheduler` or cron.
4. **Telegram / Email Digest**: Push top 5 high-impact (`4–5`) daily briefs to mobile.
5. **Inline Chat Rename in Sidebar**: Add a quick rename button wired to the existing `PATCH /api/conversations/{id}` endpoint.
6. **Semantic Search (RAG)**: Store embeddings (`sqlite-vec` or `pgvector`) to retrieve relevant past research across months.
7. **Tool-Calling Agent Loop**: Let the model dynamically invoke NVD CVE lookups, GitHub searches, or full article fetchers (`trafilatura`).
8. **Learning Roadmap Tracker**: Track completed hands-on labs from Deep Dives across AI and cybersecurity skills.
9. **Multi-User Accounts**: Replace `APP_ACCESS_KEY` with per-user auth and PostgreSQL when sharing with a team.

---

## 12. Quick Checklist for Every Update

1. Run backend tests:
   ```bash
   cd backend && .venv/bin/python -m unittest discover -s tests -v
   ```
2. Build frontend:
   ```bash
   cd frontend && npm run build
   ```
3. Rebuild & restart Docker (single container serves frontend + backend on port `8000`):
   ```bash
   docker build -t abiye-agent:latest . && docker compose up -d --no-build
   ```
4. **Update `AGENT_DOCUMENTATION.md`** (architecture, API table, env vars, and **Changelog**) for every change.
