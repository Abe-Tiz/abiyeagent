# Abiye Agent — Multi-User AI & Cyber Research Agent

A calm, Claude-inspired **multi-user** intelligence and research agent built with **Python (FastAPI + SQLite + multi-provider LLMs)** and **React (Vite + TypeScript + Tailwind CSS)**. It searches the live web and curated feeds for **AI news & models**, **cybersecurity breaches & CVEs**, and **Ethiopia tech & business** news, with per-user accounts, isolated chat history, shared global feed + personal bookmarks, daily usage quotas, encrypted Bring Your Own Key (BYOK) support, SSE streaming, and an **admin-only User Management & Statistics Console**.

For a full walkthrough of the architecture, database schema, API endpoints, security model, and changelog, read [AGENT_DOCUMENTATION.md](AGENT_DOCUMENTATION.md).

## Features

- **Multi-user accounts & sessions (like Claude)**: Self-hosted email/password sign-up and sign-in with memory-hard `scrypt` password hashing and revocable `HttpOnly`, `SameSite=Lax` session cookies stored server-side in SQLite. The first registered account automatically becomes `admin` (and adopts any legacy single-user data), or you can auto-seed a bootstrap admin with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.
- **Admin-only User Management & Statistics Console**: Admins see an **Admin Console** view in the sidebar with KPI overview cards, a 7-day request & signup activity chart, top-models breakdown, searchable/filterable user table (promote/demote role, suspend/reactivate with instant session revocation, force sign-out, delete), and live runtime **Controls** (toggle public registration and adjust daily quotas without redeploying).
- **Shared global feed + per-user isolation**: All users browse the curated global news feed (`briefs.user_id IS NULL`) to avoid duplicate LLM sync costs, while **bookmarks (`user_briefs`)**, **conversations**, **messages**, **custom sources**, **private research briefs**, **BYOK keys**, and **audit logs** are strictly isolated per user.
- **Daily quotas + encrypted BYOK**: Non-admin users get configurable daily limits (`DAILY_RESEARCH_QUOTA`, `DAILY_SYNC_QUOTA`, `DAILY_DEEP_DIVE_QUOTA`) when using shared server API keys. Users can add their own **Gemini**, **OpenAI**, **DeepSeek**, or **Anthropic** keys in **Settings & API Keys** (encrypted at rest with Fernet via `ENCRYPTION_KEY`) to unlock additional models and bypass server quotas.
- **Multi-model selector**: Grouped picker supporting **Google Gemini** (`3.5 Flash-Lite`, `3.8 Flash`, `4 Helium`, `4 Hydrogen`, `4 Neon`, `4 Carbon`), **OpenAI ChatGPT** (`GPT-4o mini`, `GPT-4o`, `o3-mini`), **DeepSeek** (`V3`, `R1`), and **Anthropic Claude** (`Sonnet 4.5`, `Haiku 4.5`). Models using a personal key show a `BYOK` badge.
- **Claude-style interface**: Warm editorial light & dark themes, collapsible sidebar, centered greeting composer, reading-width conversation threads, account switcher/sign-out footer, and persistent recent chats stored in SQLite.
- **Multi-turn streaming research agent (SSE)**: Streams live research stages, early sources, and progressive replies like Claude via `POST /api/agent/research/stream` while searching Google News RSS + DuckDuckGo + visible briefs, synthesizes briefings with key takeaways, next steps, clickable sources, and follow-up suggestions.
- **Intelligence Feed & Saved Briefs**: Domain filtering, keyword search, relevance score filtering, per-user bookmarks, **Ask in chat**, and expandable **cached Deep dive** technical breakdowns (zero repeat tokens/quota, with **Regenerate**).
- **Ready to deploy**: Single-container multi-stage `Dockerfile`, `docker-compose.yml`, `render.yaml` Blueprint, and optional `netlify.toml` frontend proxy.

## Local Development

### 1. Backend
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set GEMINI_API_KEY and ENCRYPTION_KEY in .env
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` and create your first account (automatically granted the `admin` role), or sign in with your configured `ADMIN_EMAIL` / `ADMIN_PASSWORD`.

## Production Deployment & Persistence

### Option A: Docker Compose (Self-Hosted / VPS)
Ensure `backend/.env` contains `GEMINI_API_KEY` and a generated `ENCRYPTION_KEY`:
```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
docker compose up --build -d
```
Visit `http://localhost:8000`. All users, sessions, briefs, sources, encrypted keys, runtime settings, and chat history persist in the `abiye_data` Docker volume (`/data/abiye_agent.db`).

### Option B: Render (One-Click Blueprint)
1. Push this repo to GitHub.
2. In Render, choose **New → Blueprint** and select this repo (`render.yaml` is pre-configured).
3. Enter your `GEMINI_API_KEY` when prompted. Render automatically generates `ENCRYPTION_KEY`.
4. **User Persistence Across Deploys**: Render's **free tier** uses an ephemeral filesystem, so `/data/abiye_agent.db` resets on every redeploy or restart.
   - **Quick workaround (stays free):** Set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `ADMIN_DISPLAY_NAME` in Render **Environment** so your admin account is automatically re-seeded on startup (other users/chats will still reset on redeploy).
   - **Full persistence:** Upgrade to Render **Starter** and attach a persistent disk mounted at `/data` (uncomment the `disk:` block in `render.yaml`).

### Option C: Railway / Fly.io
Deploy directly from the root `Dockerfile`. Set `GEMINI_API_KEY`, `ENCRYPTION_KEY`, and mount a persistent volume at `/data` with `DB_PATH=/data/abiye_agent.db`.

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes *(default)* | — | Google Gemini API key (shared server default) |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Override default Gemini model name |
| `OPENAI_API_KEY` | No | — | Optional shared key: enables ChatGPT `GPT-4o mini`, `GPT-4o` & `o3-mini` |
| `DEEPSEEK_API_KEY` | No | — | Optional shared key: enables DeepSeek V3 & R1 |
| `ANTHROPIC_API_KEY` | No | — | Optional shared key: enables Claude Sonnet 4.5 & Haiku 4.5 |
| `ALLOW_REGISTRATION` | No | `true` | Allow public self-registration (overridable live in Admin Console) |
| `ADMIN_EMAIL` | No | — | Optional bootstrap admin email auto-seeded on startup if missing |
| `ADMIN_PASSWORD` | No | — | Optional bootstrap admin password (used with `ADMIN_EMAIL`) |
| `ADMIN_DISPLAY_NAME` | No | `Admin` | Optional display name for the bootstrap admin account |
| `SESSION_TTL_DAYS` | No | `14` | Session cookie lifetime in days (`1`–`90`) |
| `ENCRYPTION_KEY` | Recommended | *(auto dev file)* | Fernet key (or passphrase) used to encrypt BYOK API keys at rest |
| `DAILY_RESEARCH_QUOTA` | No | `20` | Daily free research queries per non-admin user (`0` = unlimited) |
| `DAILY_SYNC_QUOTA` | No | `5` | Daily free feed syncs per non-admin user (`0` = unlimited) |
| `DAILY_DEEP_DIVE_QUOTA` | No | `10` | Daily free deep dives per non-admin user (`0` = unlimited) |
| `LOG_LEVEL` | No | `INFO` | Set `DEBUG` for verbose backend & HTTP client debugging logs |
| `DB_PATH` | No | `backend/abiye_agent.db` | SQLite file path (`/data/abiye_agent.db` in Docker) |
| `ALLOWED_ORIGINS` | No | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated CORS origins (credentials enabled) |
| `STATIC_DIR` | No | auto-detected | Built frontend directory served by FastAPI |

## Verification

```bash
# Backend unit tests
cd backend && .venv/bin/python -m unittest discover -s tests -v

# Frontend production build
cd frontend && npm run build
```
