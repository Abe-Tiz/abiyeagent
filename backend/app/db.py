import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.logging_config import get_logger

logger = get_logger("db")

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "abiye_agent.db"
DB_PATH = Path(os.getenv("DB_PATH", str(DEFAULT_DB_PATH)))

DEFAULT_SOURCES: list[dict[str, str]] = [
    {
        "name": "The Hacker News",
        "source_type": "rss",
        "value": "https://thehackernews.com/feeds/posts/default",
        "domain": "cybersecurity",
    },
    {
        "name": "BleepingComputer",
        "source_type": "rss",
        "value": "https://www.bleepingcomputer.com/feed/",
        "domain": "cybersecurity",
    },
    {
        "name": "Data Breaches & Cyberattacks",
        "source_type": "search_query",
        "value": "cybersecurity data breach ransomware zero-day vulnerability",
        "domain": "cybersecurity",
    },
    {
        "name": "arXiv AI Research",
        "source_type": "rss",
        "value": "https://export.arxiv.org/rss/cs.AI",
        "domain": "ai",
    },
    {
        "name": "AI Models & LLM Releases",
        "source_type": "search_query",
        "value": "new AI model LLM release open weights benchmark",
        "domain": "ai",
    },
    {
        "name": "Ethiopia Tech & Startups",
        "source_type": "search_query",
        "value": "Ethiopia technology AI fintech startup digital economy",
        "domain": "ethiopia_business",
    },
    {
        "name": "Ethiopia Business & Telecom",
        "source_type": "search_query",
        "value": "Ethiopia business economy Ethio Telecom Safaricom banking",
        "domain": "ethiopia_business",
    },
    {
        "name": "Tech & Cloud Engineering",
        "source_type": "search_query",
        "value": "software engineering cloud infrastructure developer tools",
        "domain": "general_tech",
    },
]


def _utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def init_db() -> None:
    with get_conn() as conn:
        # --- Users & Sessions ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                last_login_at TEXT
            )
            """
        )
        user_cols = _table_columns(conn, "users")
        if "is_active" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                token_hash TEXT UNIQUE NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at)")

        # --- BYOK Encrypted API Keys ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                provider TEXT NOT NULL CHECK(provider IN ('gemini', 'openai', 'deepseek', 'anthropic')),
                encrypted_key TEXT NOT NULL,
                key_hint TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE(user_id, provider),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )

        # --- Daily Usage Tracking (Quotas) ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('research', 'sync', 'deep_dive')),
                model TEXT,
                used_byok INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_user_action_date ON usage_logs(user_id, action, created_at)"
        )

        # --- Briefs (NULL user_id = shared global feed; set user_id = private research brief) ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS briefs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                url_hash TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                source TEXT NOT NULL,
                domain TEXT NOT NULL,
                published_at TEXT,
                summary TEXT NOT NULL,
                career_takeaway TEXT NOT NULL,
                relevance_score INTEGER NOT NULL,
                bookmarked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        brief_cols = _table_columns(conn, "briefs")
        if "user_id" not in brief_cols:
            conn.execute("ALTER TABLE briefs ADD COLUMN user_id INTEGER")
        if "deep_dive_json" not in brief_cols:
            conn.execute("ALTER TABLE briefs ADD COLUMN deep_dive_json TEXT")
        if "deep_dive_model" not in brief_cols:
            conn.execute("ALTER TABLE briefs ADD COLUMN deep_dive_model TEXT")
        if "deep_dive_at" not in brief_cols:
            conn.execute("ALTER TABLE briefs ADD COLUMN deep_dive_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_briefs_domain ON briefs(domain)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_briefs_score ON briefs(relevance_score DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_briefs_user ON briefs(user_id)")

        # --- Per-User Bookmarks on Shared & Private Briefs ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_briefs (
                user_id INTEGER NOT NULL,
                brief_id INTEGER NOT NULL,
                bookmarked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (user_id, brief_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (brief_id) REFERENCES briefs(id) ON DELETE CASCADE
            )
            """
        )

        # --- Sources (NULL user_id = global default feed; set user_id = user custom source) ---
        sources_exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sources'"
        ).fetchone()
        if not sources_exists:
            conn.execute(
                """
                CREATE TABLE sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL CHECK(source_type IN ('rss', 'search_query')),
                    value TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
                """
            )
        else:
            src_cols = _table_columns(conn, "sources")
            if "user_id" not in src_cols:
                # Rebuild table so global `UNIQUE(value)` becomes partial indexes per scope
                conn.execute(
                    """
                    CREATE TABLE sources_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER,
                        name TEXT NOT NULL,
                        source_type TEXT NOT NULL CHECK(source_type IN ('rss', 'search_query')),
                        value TEXT NOT NULL,
                        domain TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        created_at TEXT NOT NULL DEFAULT (datetime('now')),
                        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO sources_new (id, user_id, name, source_type, value, domain, enabled, created_at)
                    SELECT id, NULL, name, source_type, value, domain, enabled, created_at FROM sources
                    """
                )
                conn.execute("DROP TABLE sources")
                conn.execute("ALTER TABLE sources_new RENAME TO sources")

        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_global_val ON sources(value) WHERE user_id IS NULL"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_user_val ON sources(user_id, value) WHERE user_id IS NOT NULL"
        )

        # --- Conversations ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                title TEXT NOT NULL,
                domain_focus TEXT NOT NULL DEFAULT 'all',
                model TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        conv_cols = _table_columns(conn, "conversations")
        if "model" not in conv_cols:
            conn.execute("ALTER TABLE conversations ADD COLUMN model TEXT")
        else:
            conn.execute(
                """
                UPDATE conversations
                SET model = 'gemini-3.8-flash'
                WHERE model IN ('gemini-2.5-pro', 'gemini-2.5-flash')
                """
            )
        if "user_id" not in conv_cols:
            conn.execute("ALTER TABLE conversations ADD COLUMN user_id INTEGER")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations(user_id, updated_at DESC)")

        # --- Messages ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                metadata_json TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id)"
        )

        # --- Audit Logs ---
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                request_id TEXT,
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'info' CHECK(severity IN ('info', 'warning', 'error')),
                method TEXT,
                path TEXT,
                status_code INTEGER,
                client_ip TEXT,
                model TEXT,
                summary TEXT NOT NULL,
                duration_ms REAL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        audit_cols = _table_columns(conn, "audit_logs")
        if "user_id" not in audit_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN user_id INTEGER")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC, id DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_event ON audit_logs(event_type)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_user ON audit_logs(user_id)"
        )

        # Seed default global sources if empty
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM sources WHERE user_id IS NULL").fetchone()["cnt"]
        if existing == 0:
            logger.info("Seeding default global sources | count=%d", len(DEFAULT_SOURCES))
            for src in DEFAULT_SOURCES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sources (user_id, name, source_type, value, domain, enabled)
                    VALUES (NULL, ?, ?, ?, ?, 1)
                    """,
                    (src["name"], src["source_type"], src["value"], src["domain"]),
                )
        else:
            conn.execute(
                """
                UPDATE sources
                SET name = 'arXiv AI Research',
                    value = 'https://export.arxiv.org/rss/cs.AI'
                WHERE value = 'https://rsshub.app/huggingface/daily-papers'
                """
            )


# --- Users & Sessions CRUD ---


def count_users() -> int:
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]


def create_user(email: str, password_hash: str, display_name: str) -> dict[str, Any]:
    with get_conn() as conn:
        is_first = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"] == 0
        role = "admin" if is_first else "user"
        cur = conn.execute(
            """
            INSERT INTO users (email, password_hash, display_name, role)
            VALUES (?, ?, ?, ?)
            """,
            (email, password_hash, display_name.strip(), role),
        )
        user_id = cur.lastrowid
        # Adopt any pre-multi-user legacy conversations & bookmarks for the first admin account
        if is_first:
            conn.execute("UPDATE conversations SET user_id = ? WHERE user_id IS NULL", (user_id,))
            conn.execute("UPDATE audit_logs SET user_id = ? WHERE user_id IS NULL", (user_id,))
            legacy_bm = conn.execute("SELECT id FROM briefs WHERE bookmarked = 1").fetchall()
            for row in legacy_bm:
                conn.execute(
                    "INSERT OR IGNORE INTO user_briefs (user_id, brief_id, bookmarked) VALUES (?, ?, 1)",
                    (user_id, row["id"]),
                )
        row = conn.execute(
            "SELECT id, email, display_name, role, is_active, created_at, last_login_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return dict(row)


def get_user_by_email(email: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, email, display_name, role, is_active, created_at, last_login_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def touch_user_login(user_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET last_login_at = datetime('now') WHERE id = ?",
            (user_id,),
        )


def create_session(user_id: int, token_hash: str, expires_at: str) -> None:
    with get_conn() as conn:
        # Opportunistic cleanup of expired sessions
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_utc_now_str(),))
        conn.execute(
            """
            INSERT INTO sessions (user_id, token_hash, expires_at)
            VALUES (?, ?, ?)
            """,
            (user_id, token_hash, expires_at),
        )


def get_user_by_session_hash(token_hash: str) -> dict[str, Any] | None:
    now_str = _utc_now_str()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.display_name, u.role, u.is_active, u.created_at, u.last_login_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ? AND u.is_active = 1
            """,
            (token_hash, now_str),
        ).fetchone()
    return dict(row) if row else None


def delete_session(token_hash: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


# --- BYOK API Keys ---


def upsert_user_api_key(user_id: int, provider: str, encrypted_key: str, key_hint: str) -> dict[str, Any]:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO user_api_keys (user_id, provider, encrypted_key, key_hint, updated_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT(user_id, provider) DO UPDATE SET
                encrypted_key = excluded.encrypted_key,
                key_hint = excluded.key_hint,
                updated_at = datetime('now')
            """,
            (user_id, provider, encrypted_key, key_hint),
        )
        row = conn.execute(
            "SELECT provider, key_hint, updated_at FROM user_api_keys WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        ).fetchone()
    return dict(row)


def list_user_api_keys(user_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT provider, key_hint, updated_at
            FROM user_api_keys
            WHERE user_id = ?
            ORDER BY provider ASC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_user_api_key_row(user_id: int, provider: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT provider, encrypted_key, key_hint, updated_at
            FROM user_api_keys
            WHERE user_id = ? AND provider = ?
            """,
            (user_id, provider),
        ).fetchone()
    return dict(row) if row else None


def delete_user_api_key(user_id: int, provider: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM user_api_keys WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        )
    return cur.rowcount > 0


# --- Daily Usage Quotas ---


def record_usage(user_id: int, action: str, model: str | None = None, used_byok: bool = False) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO usage_logs (user_id, action, model, used_byok)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, action, model, 1 if used_byok else 0),
        )


def count_daily_server_usage(user_id: int, action: str) -> int:
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM usage_logs
            WHERE user_id = ? AND action = ? AND used_byok = 0 AND created_at >= ?
            """,
            (user_id, action, f"{today_prefix} 00:00:00"),
        ).fetchone()
    return row["cnt"] if row else 0


# --- Briefs (Shared Global Feed + Per-User Bookmarks & Private Briefs) ---


def hash_url(url: str) -> str:
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()


def filter_unseen(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not items:
        return []
    deduped: list[dict[str, Any]] = []
    seen_in_batch: set[str] = set()
    hashes: list[str] = []
    for item in items:
        h = hash_url(item["url"])
        if h in seen_in_batch:
            continue
        seen_in_batch.add(h)
        deduped.append(item)
        hashes.append(h)

    placeholders = ",".join("?" for _ in hashes)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT url_hash FROM briefs WHERE url_hash IN ({placeholders})",
            hashes,
        ).fetchall()
    seen = {r["url_hash"] for r in rows}
    return [item for item, h in zip(deduped, hashes) if h not in seen]


def save_briefs(briefs: list[dict[str, Any]], user_id: int | None = None) -> int:
    """Save briefs. Pass user_id=None for shared global feed items."""
    inserted = 0
    with get_conn() as conn:
        for b in briefs:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO briefs (
                    user_id, url_hash, title, url, source, domain,
                    published_at, summary, career_takeaway, relevance_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    hash_url(b["url"]),
                    b["title"],
                    b["url"],
                    b["source"],
                    b["domain"],
                    b.get("published_at"),
                    b["summary"],
                    b["career_takeaway"],
                    b["relevance_score"],
                ),
            )
            inserted += cur.rowcount
    return inserted


def list_briefs(
    user_id: int,
    domain: str | None = None,
    bookmarked_only: bool = False,
    query: str | None = None,
    min_score: int = 1,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses: list[str] = ["(b.user_id IS NULL OR b.user_id = ?)"]
    params: list[Any] = [user_id, user_id]
    if domain and domain != "all":
        clauses.append("b.domain = ?")
        params.append(domain)
    if bookmarked_only:
        clauses.append("COALESCE(ub.bookmarked, 0) = 1")
    if min_score > 1:
        clauses.append("b.relevance_score >= ?")
        params.append(min_score)
    if query and query.strip():
        like = f"%{query.strip()}%"
        clauses.append(
            "(b.title LIKE ? OR b.summary LIKE ? OR b.career_takeaway LIKE ? OR b.source LIKE ?)"
        )
        params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT b.id, b.user_id, b.title, b.url, b.source, b.domain, b.published_at,
                   b.summary, b.career_takeaway, b.relevance_score,
                   COALESCE(ub.bookmarked, 0) AS bookmarked,
                   CASE WHEN b.deep_dive_json IS NOT NULL THEN 1 ELSE 0 END AS has_deep_dive,
                   b.created_at
            FROM briefs b
            LEFT JOIN user_briefs ub ON ub.brief_id = b.id AND ub.user_id = ?
            {where}
            ORDER BY b.created_at DESC, b.relevance_score DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def get_brief(brief_id: int, user_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT b.id, b.user_id, b.title, b.url, b.source, b.domain, b.published_at,
                   b.summary, b.career_takeaway, b.relevance_score,
                   COALESCE(ub.bookmarked, 0) AS bookmarked,
                   b.deep_dive_json, b.deep_dive_model, b.deep_dive_at,
                   CASE WHEN b.deep_dive_json IS NOT NULL THEN 1 ELSE 0 END AS has_deep_dive,
                   b.created_at
            FROM briefs b
            LEFT JOIN user_briefs ub ON ub.brief_id = b.id AND ub.user_id = ?
            WHERE b.id = ? AND (b.user_id IS NULL OR b.user_id = ?)
            """,
            (user_id, brief_id, user_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    raw_dd = item.pop("deep_dive_json", None)
    if raw_dd:
        try:
            item["deep_dive"] = json.loads(raw_dd)
        except json.JSONDecodeError:
            item["deep_dive"] = None
    else:
        item["deep_dive"] = None
    return item


def save_brief_deep_dive(brief_id: int, analysis: dict[str, Any], model_id: str | None = None) -> str:
    now_str = _utc_now_str()
    payload = json.dumps(analysis, ensure_ascii=False)
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE briefs
            SET deep_dive_json = ?, deep_dive_model = ?, deep_dive_at = ?
            WHERE id = ?
            """,
            (payload, model_id, now_str, brief_id),
        )
    return now_str


def delete_brief(brief_id: int, user_id: int, is_admin: bool = False) -> bool:
    with get_conn() as conn:
        if is_admin:
            cur = conn.execute(
                "DELETE FROM briefs WHERE id = ? AND (user_id IS NULL OR user_id = ?)",
                (brief_id, user_id),
            )
        else:
            cur = conn.execute(
                "DELETE FROM briefs WHERE id = ? AND user_id = ?",
                (brief_id, user_id),
            )
    return cur.rowcount > 0


def toggle_bookmark(brief_id: int, user_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        brief = conn.execute(
            "SELECT id FROM briefs WHERE id = ? AND (user_id IS NULL OR user_id = ?)",
            (brief_id, user_id),
        ).fetchone()
        if not brief:
            return None
        existing = conn.execute(
            "SELECT bookmarked FROM user_briefs WHERE user_id = ? AND brief_id = ?",
            (user_id, brief_id),
        ).fetchone()
        new_val = 0 if (existing and existing["bookmarked"]) else 1
        conn.execute(
            """
            INSERT INTO user_briefs (user_id, brief_id, bookmarked)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, brief_id) DO UPDATE SET bookmarked = excluded.bookmarked
            """,
            (user_id, brief_id, new_val),
        )
        updated = conn.execute(
            """
            SELECT b.id, b.user_id, b.title, b.url, b.source, b.domain, b.published_at,
                   b.summary, b.career_takeaway, b.relevance_score,
                   COALESCE(ub.bookmarked, 0) AS bookmarked,
                   b.created_at
            FROM briefs b
            LEFT JOIN user_briefs ub ON ub.brief_id = b.id AND ub.user_id = ?
            WHERE b.id = ?
            """,
            (user_id, brief_id),
        ).fetchone()
    return dict(updated) if updated else None


def get_stats(user_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        total = conn.execute(
            "SELECT COUNT(*) AS cnt FROM briefs WHERE user_id IS NULL OR user_id = ?",
            (user_id,),
        ).fetchone()["cnt"]
        bookmarked = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM user_briefs ub
            JOIN briefs b ON b.id = ub.brief_id
            WHERE ub.user_id = ? AND ub.bookmarked = 1
              AND (b.user_id IS NULL OR b.user_id = ?)
            """,
            (user_id, user_id),
        ).fetchone()["cnt"]
        high_priority = conn.execute(
            "SELECT COUNT(*) AS cnt FROM briefs WHERE (user_id IS NULL OR user_id = ?) AND relevance_score >= 4",
            (user_id,),
        ).fetchone()["cnt"]
        sources_enabled = conn.execute(
            "SELECT COUNT(*) AS cnt FROM sources WHERE (user_id IS NULL OR user_id = ?) AND enabled = 1",
            (user_id,),
        ).fetchone()["cnt"]
        domain_rows = conn.execute(
            "SELECT domain, COUNT(*) AS cnt FROM briefs WHERE user_id IS NULL OR user_id = ? GROUP BY domain",
            (user_id,),
        ).fetchall()
    by_domain = {r["domain"]: r["cnt"] for r in domain_rows}
    return {
        "total": total,
        "bookmarked": bookmarked,
        "high_priority": high_priority,
        "sources_enabled": sources_enabled,
        "by_domain": by_domain,
    }


# --- Sources (Global Defaults + Per-User Custom Sources) ---


def list_sources(user_id: int | None = None, enabled_only: bool = False) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if user_id is None:
        clauses.append("user_id IS NULL")
    else:
        clauses.append("(user_id IS NULL OR user_id = ?)")
        params.append(user_id)
    if enabled_only:
        clauses.append("enabled = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, user_id, name, source_type, value, domain, enabled, created_at
            FROM sources
            {where}
            ORDER BY CASE WHEN user_id IS NULL THEN 0 ELSE 1 END, id ASC
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def add_source(
    name: str,
    source_type: str,
    value: str,
    domain: str,
    user_id: int | None = None,
) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sources (user_id, name, source_type, value, domain, enabled)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (user_id, name.strip(), source_type, value.strip(), domain),
        )
        row = conn.execute(
            "SELECT * FROM sources WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def toggle_source(source_id: int, user_id: int, is_admin: bool = False) -> dict[str, Any] | None:
    with get_conn() as conn:
        if is_admin:
            row = conn.execute(
                "SELECT enabled FROM sources WHERE id = ? AND (user_id IS NULL OR user_id = ?)",
                (source_id, user_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT enabled FROM sources WHERE id = ? AND user_id = ?",
                (source_id, user_id),
            ).fetchone()
        if not row:
            return None
        new_val = 0 if row["enabled"] else 1
        conn.execute(
            "UPDATE sources SET enabled = ? WHERE id = ?",
            (new_val, source_id),
        )
        updated = conn.execute(
            "SELECT * FROM sources WHERE id = ?", (source_id,)
        ).fetchone()
    return dict(updated) if updated else None


def delete_source(source_id: int, user_id: int, is_admin: bool = False) -> bool:
    with get_conn() as conn:
        if is_admin:
            cur = conn.execute(
                "DELETE FROM sources WHERE id = ? AND (user_id IS NULL OR user_id = ?)",
                (source_id, user_id),
            )
        else:
            cur = conn.execute(
                "DELETE FROM sources WHERE id = ? AND user_id = ?",
                (source_id, user_id),
            )
    return cur.rowcount > 0


# --- Persistent Conversations & Messages (Strictly User-Scoped) ---


def _make_title(text: str, max_len: int = 56) -> str:
    clean = " ".join(text.strip().split())
    if len(clean) <= max_len:
        return clean or "New chat"
    return clean[: max_len - 1].rstrip() + "…"


def create_conversation(
    user_id: int,
    first_query: str,
    domain_focus: str = "all",
    model: str | None = None,
) -> dict[str, Any]:
    title = _make_title(first_query)
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO conversations (user_id, title, domain_focus, model)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, title, domain_focus, model),
        )
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def update_conversation(
    conv_id: int,
    user_id: int,
    title: str | None = None,
    model: str | None = None,
) -> dict[str, Any] | None:
    fields: list[str] = []
    params: list[Any] = []
    if title is not None and title.strip():
        fields.append("title = ?")
        params.append(_make_title(title, max_len=120))
    if model is not None:
        fields.append("model = ?")
        params.append(model.strip() or None)
    if not fields:
        return get_conversation_with_messages(conv_id, user_id)

    fields.append("updated_at = datetime('now')")
    params.extend([conv_id, user_id])
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE conversations SET {', '.join(fields)} WHERE id = ? AND user_id = ?",
            params,
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, user_id),
        ).fetchone()
    return dict(row) if row else None


def list_conversations(user_id: int, limit: int = 40) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.title, c.domain_focus, c.model, c.created_at, c.updated_at,
                   COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            WHERE c.user_id = ?
            GROUP BY c.id
            ORDER BY c.updated_at DESC, c.id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def get_conversation_with_messages(conv_id: int, user_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        conv = conn.execute(
            "SELECT * FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, user_id),
        ).fetchone()
        if not conv:
            return None
        rows = conn.execute(
            """
            SELECT id, conversation_id, role, content, metadata_json, created_at
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conv_id,),
        ).fetchall()

    messages: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        raw_meta = item.pop("metadata_json", None)
        if raw_meta:
            try:
                item["research"] = json.loads(raw_meta)
            except json.JSONDecodeError:
                item["research"] = None
        messages.append(item)

    result = dict(conv)
    result["messages"] = messages
    return result


def add_message(
    conv_id: int,
    role: str,
    content: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta_json = json.dumps(metadata, ensure_ascii=False) if metadata else None
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO messages (conversation_id, role, content, metadata_json)
            VALUES (?, ?, ?, ?)
            """,
            (conv_id, role, content, meta_json),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = datetime('now') WHERE id = ?",
            (conv_id,),
        )
        row = conn.execute(
            "SELECT id, conversation_id, role, content, metadata_json, created_at FROM messages WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    item = dict(row)
    raw_meta = item.pop("metadata_json", None)
    if raw_meta:
        try:
            item["research"] = json.loads(raw_meta)
        except json.JSONDecodeError:
            item["research"] = None
    return item


def get_recent_messages(conv_id: int, user_id: int, limit: int = 6) -> list[dict[str, str]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT m.role, m.content
            FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE m.conversation_id = ? AND c.user_id = ?
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (conv_id, user_id, limit),
        ).fetchall()
    return [{"role": r["role"], "content": r["content"][:800]} for r in reversed(rows)]


def delete_conversation(conv_id: int, user_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, user_id),
        )
    return cur.rowcount > 0


# --- Security & Interaction Audit Logs ---


def record_audit_log(
    *,
    event_type: str,
    summary: str,
    severity: str = "info",
    user_id: int | None = None,
    request_id: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status_code: int | None = None,
    client_ip: str | None = None,
    model: str | None = None,
    duration_ms: float | None = None,
) -> None:
    safe_severity = severity if severity in {"info", "warning", "error"} else "info"
    safe_summary = " ".join(summary.strip().split())[:400]
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (
                    user_id, request_id, event_type, severity, method, path,
                    status_code, client_ip, model, summary, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    request_id,
                    event_type,
                    safe_severity,
                    method,
                    path,
                    status_code,
                    client_ip,
                    model,
                    safe_summary,
                    round(duration_ms, 1) if duration_ms is not None else None,
                ),
            )
    except Exception as exc:
        logger.warning("Failed to write audit log | event=%s | error=%s", event_type, exc)


def list_audit_logs(
    *,
    user_id: int | None = None,
    is_admin: bool = False,
    event_type: str | None = None,
    severity: str | None = None,
    query: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if not is_admin:
        clauses.append("user_id = ?")
        params.append(user_id)
    if event_type and event_type != "all":
        clauses.append("event_type = ?")
        params.append(event_type)
    if severity and severity != "all":
        clauses.append("severity = ?")
        params.append(severity)
    if query and query.strip():
        like = f"%{query.strip()}%"
        clauses.append("(summary LIKE ? OR request_id LIKE ? OR path LIKE ? OR event_type LIKE ?)")
        params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    count_where = "" if is_admin else "WHERE user_id = ?"
    count_params = () if is_admin else (user_id,)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, user_id, request_id, event_type, severity, method, path,
                   status_code, client_ip, model, summary, duration_ms, created_at
            FROM audit_logs
            {where}
            ORDER BY id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        counts_rows = conn.execute(
            f"SELECT severity, COUNT(*) AS cnt FROM audit_logs {count_where} GROUP BY severity",
            count_params,
        ).fetchall()
        events_rows = conn.execute(
            f"SELECT DISTINCT event_type FROM audit_logs {count_where} ORDER BY event_type ASC",
            count_params,
        ).fetchall()

    counts = {"info": 0, "warning": 0, "error": 0}
    for r in counts_rows:
        counts[r["severity"]] = r["cnt"]

    return {
        "items": [dict(r) for r in rows],
        "counts": counts,
        "total": sum(counts.values()),
        "event_types": [r["event_type"] for r in events_rows],
    }


# --- Admin App Settings (Live Runtime Overrides) ---


def get_app_setting(key: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_app_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = datetime('now')
            """,
            (key, value),
        )


def get_all_app_settings() -> dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def ensure_admin_seed(email: str, password_hash: str, display_name: str) -> dict[str, Any] | None:
    """Idempotently create a bootstrap admin account if email does not yet exist."""
    if not email or not password_hash:
        return None
    with get_conn() as conn:
        existing = conn.execute("SELECT id, role FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            return None
        cur = conn.execute(
            """
            INSERT INTO users (email, password_hash, display_name, role, is_active)
            VALUES (?, ?, ?, 'admin', 1)
            """,
            (email, password_hash, display_name.strip() or "Admin"),
        )
        user_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, email, display_name, role, is_active, created_at, last_login_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    logger.info("Seeded bootstrap admin account | email=%s", email)
    return dict(row) if row else None


# --- Admin Statistics & User Management ---


def admin_get_overview() -> dict[str, Any]:
    from datetime import timedelta

    now_utc = datetime.now(timezone.utc)
    today_prefix = now_utc.strftime("%Y-%m-%d")
    seven_days_ago = (now_utc - timedelta(days=6)).strftime("%Y-%m-%d 00:00:00")

    with get_conn() as conn:
        total_users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        admin_users = conn.execute("SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin'").fetchone()["cnt"]
        suspended_users = conn.execute("SELECT COUNT(*) AS cnt FROM users WHERE is_active = 0").fetchone()["cnt"]
        active_today = conn.execute(
            "SELECT COUNT(DISTINCT user_id) AS cnt FROM usage_logs WHERE created_at >= ?",
            (f"{today_prefix} 00:00:00",),
        ).fetchone()["cnt"]
        active_7d = conn.execute(
            """
            SELECT COUNT(DISTINCT id) AS cnt FROM (
                SELECT user_id AS id FROM usage_logs WHERE created_at >= ?
                UNION
                SELECT id FROM users WHERE last_login_at >= ?
            )
            """,
            (seven_days_ago, seven_days_ago),
        ).fetchone()["cnt"]
        total_conversations = conn.execute("SELECT COUNT(*) AS cnt FROM conversations").fetchone()["cnt"]
        total_messages = conn.execute("SELECT COUNT(*) AS cnt FROM messages").fetchone()["cnt"]
        total_briefs = conn.execute("SELECT COUNT(*) AS cnt FROM briefs").fetchone()["cnt"]
        cached_deep_dives = conn.execute(
            "SELECT COUNT(*) AS cnt FROM briefs WHERE deep_dive_json IS NOT NULL"
        ).fetchone()["cnt"]
        today_total_requests = conn.execute(
            "SELECT COUNT(*) AS cnt FROM usage_logs WHERE created_at >= ?",
            (f"{today_prefix} 00:00:00",),
        ).fetchone()["cnt"]
        today_byok_requests = conn.execute(
            "SELECT COUNT(*) AS cnt FROM usage_logs WHERE used_byok = 1 AND created_at >= ?",
            (f"{today_prefix} 00:00:00",),
        ).fetchone()["cnt"]
        total_byok_keys = conn.execute("SELECT COUNT(*) AS cnt FROM user_api_keys").fetchone()["cnt"]

        top_models_rows = conn.execute(
            """
            SELECT COALESCE(model, 'unknown') AS model, COUNT(*) AS cnt
            FROM usage_logs
            GROUP BY model
            ORDER BY cnt DESC
            LIMIT 8
            """
        ).fetchall()

        daily_usage_rows = conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS cnt
            FROM usage_logs
            WHERE created_at >= ?
            GROUP BY day
            """,
            (seven_days_ago,),
        ).fetchall()
        daily_signup_rows = conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS cnt
            FROM users
            WHERE created_at >= ?
            GROUP BY day
            """,
            (seven_days_ago,),
        ).fetchall()

    usage_by_day = {r["day"]: r["cnt"] for r in daily_usage_rows}
    signups_by_day = {r["day"]: r["cnt"] for r in daily_signup_rows}
    daily_activity: list[dict[str, Any]] = []
    for offset in range(6, -1, -1):
        day_str = (now_utc - timedelta(days=offset)).strftime("%Y-%m-%d")
        daily_activity.append(
            {
                "day": day_str,
                "label": (now_utc - timedelta(days=offset)).strftime("%b %d"),
                "requests": usage_by_day.get(day_str, 0),
                "signups": signups_by_day.get(day_str, 0),
            }
        )

    return {
        "users": {
            "total": total_users,
            "admins": admin_users,
            "suspended": suspended_users,
            "active_today": active_today,
            "active_7d": active_7d,
        },
        "content": {
            "conversations": total_conversations,
            "messages": total_messages,
            "briefs": total_briefs,
            "cached_deep_dives": cached_deep_dives,
        },
        "usage": {
            "today_total": today_total_requests,
            "today_byok": today_byok_requests,
            "today_server": max(0, today_total_requests - today_byok_requests),
            "byok_keys_stored": total_byok_keys,
        },
        "top_models": [{"model": r["model"], "count": r["cnt"]} for r in top_models_rows],
        "daily_activity": daily_activity,
    }


def admin_list_users(
    *,
    query: str | None = None,
    role: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    clauses: list[str] = []
    params: list[Any] = [f"{today_prefix} 00:00:00"]

    if query and query.strip():
        like = f"%{query.strip()}%"
        clauses.append("(u.email LIKE ? OR u.display_name LIKE ?)")
        params.extend([like, like])
    if role in {"user", "admin"}:
        clauses.append("u.role = ?")
        params.append(role)
    if status == "active":
        clauses.append("u.is_active = 1")
    elif status == "suspended":
        clauses.append("u.is_active = 0")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT u.id, u.email, u.display_name, u.role, u.is_active,
                   u.created_at, u.last_login_at,
                   (SELECT COUNT(*) FROM conversations c WHERE c.user_id = u.id) AS conversation_count,
                   (SELECT COUNT(*) FROM user_briefs ub WHERE ub.user_id = u.id AND ub.bookmarked = 1) AS bookmark_count,
                   (SELECT COUNT(*) FROM user_api_keys k WHERE k.user_id = u.id) AS byok_count,
                   (SELECT COUNT(*) FROM usage_logs ul WHERE ul.user_id = u.id) AS total_requests,
                   (SELECT COUNT(*) FROM usage_logs ul WHERE ul.user_id = u.id AND ul.action = 'research' AND ul.used_byok = 0 AND ul.created_at >= ?) AS today_research_used
            FROM users u
            {where}
            ORDER BY u.created_at DESC, u.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def admin_update_user(
    user_id: int,
    *,
    role: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any] | None:
    fields: list[str] = []
    params: list[Any] = []
    if role in {"user", "admin"}:
        fields.append("role = ?")
        params.append(role)
    if is_active is not None:
        fields.append("is_active = ?")
        params.append(1 if is_active else 0)
    if not fields:
        return get_user_by_id(user_id)

    params.append(user_id)
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE users SET {', '.join(fields)} WHERE id = ?",
            params,
        )
        if cur.rowcount == 0:
            return None
        # Immediately invalidate all sessions if account is suspended
        if is_active is False:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        row = conn.execute(
            "SELECT id, email, display_name, role, is_active, created_at, last_login_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def admin_revoke_user_sessions(user_id: int) -> int:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    return cur.rowcount


def admin_delete_user(user_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return cur.rowcount > 0
