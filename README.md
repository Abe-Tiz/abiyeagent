# Abiye Agent — Personal AI & Cyber Research Agent

A calm, Claude-inspired personal intelligence agent built with **Python (FastAPI + SQLite + Gemini)** and **React (Vite + TypeScript + Tailwind CSS)**. It searches the live web and curated feeds for **AI news & models**, **cybersecurity breaches & CVEs**, and **Ethiopia tech & business** news, with persistent multi-turn chat history and one-command Docker deployment.

For a full walkthrough of how the agent works, its architecture, database schema, API endpoints, security model, and future enhancement roadmap, read [AGENT_DOCUMENTATION.md](AGENT_DOCUMENTATION.md).

## Features

- **Multi-model selector (like Claude)**: Grouped picker supporting **Google Gemini** (`3.5 Flash-Lite`, `3.8 Flash`, `4 Helium`, `4 Hydrogen`, `4 Neon`, `4 Carbon`), **OpenAI ChatGPT** (`GPT-4o mini`, `GPT-4o`, `o3-mini`), **DeepSeek** (`V3`, `R1`), and **Anthropic Claude** (`Sonnet 4.5`, `Haiku 4.5`). Set optional keys in `backend/.env` to unlock each provider.
- **Claude-style interface**: Warm editorial light & dark themes, collapsible sidebar, centered greeting composer, reading-width conversation threads, and persistent recent chats stored in SQLite.
- **Multi-turn research agent**: Searches Google News RSS + DuckDuckGo + your saved briefs, synthesizes briefings with key takeaways, next steps, clickable sources, and follow-up suggestions.
- **Intelligence Feed & Saved Briefs**: Domain filtering, keyword search, relevance score filtering, bookmarks, **Ask in chat**, and expandable **Deep dive** technical breakdowns with hands-on exercises.
- **Dynamic Sources Watchlist**: Add, pause, or remove RSS feeds and web search topics directly from the UI.
- **Ready to deploy**: Single-container multi-stage `Dockerfile` serving both the API and built React SPA, `docker-compose.yml`, `render.yaml`, SQLite WAL mode, configurable `DB_PATH`, and optional `APP_ACCESS_KEY` passphrase lock.

## Local Development

### 1. Backend
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set GEMINI_API_KEY in .env
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## Production Deployment

### Option A: Docker Compose (Self-Hosted / VPS)
Ensure `backend/.env` contains `GEMINI_API_KEY` (and optionally `APP_ACCESS_KEY` if exposed publicly):
```bash
docker compose up --build -d
```
Visit `http://localhost:8000`. All briefs, sources, and chat history persist in the `abiye_data` Docker volume (`/data/abiye_agent.db`).

### Option B: Render (One-Click Blueprint)
1. Push this repo to GitHub.
2. In Render, choose **New → Blueprint** and select this repo (`render.yaml` is pre-configured).
3. Enter your `GEMINI_API_KEY` when prompted. Render automatically generates `APP_ACCESS_KEY` to protect your personal agent URL.
4. For persistent SQLite storage across redeploys, switch to a Starter plan and uncomment the `disk:` block in `render.yaml`.

### Option C: Railway / Fly.io
Deploy directly from the root `Dockerfile`. Set `GEMINI_API_KEY`, optional `APP_ACCESS_KEY`, and mount a persistent volume at `/data` with `DB_PATH=/data/abiye_agent.db`.

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Yes *(default)* | — | Google Gemini API key |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Override default Gemini model name |
| `OPENAI_API_KEY` | No | — | Optional: enables ChatGPT `GPT-4o mini`, `GPT-4o` & `o3-mini` |
| `DEEPSEEK_API_KEY` | No | — | Optional: enables DeepSeek V3 (`deepseek-chat`) & R1 (`deepseek-reasoner`) |
| `ANTHROPIC_API_KEY` | No | — | Optional: enables Claude Sonnet 4.5 & Haiku 4.5 |
| `APP_ACCESS_KEY` | No | *(empty = open)* | If set, protects all `/api/*` endpoints (except `/api/health`) behind a passphrase prompt |
| `LOG_LEVEL` | No | `INFO` | Set `DEBUG` for verbose backend & HTTP client debugging logs (`docker compose logs -f`) |
| `DB_PATH` | No | `backend/abiye_agent.db` | SQLite file path (`/data/abiye_agent.db` in Docker) |
| `ALLOWED_ORIGINS` | No | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated CORS origins |
| `STATIC_DIR` | No | auto-detected | Built frontend directory served by FastAPI |

## Verification

```bash
# Backend unit tests
cd backend && .venv/bin/python -m unittest discover -s tests -v

# Frontend production build
cd frontend && npm run build
```
