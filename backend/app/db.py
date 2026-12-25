import hashlib
import json
import os
import sqlite3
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


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS briefs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_briefs_domain ON briefs(domain)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_briefs_score ON briefs(relevance_score DESC)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                source_type TEXT NOT NULL CHECK(source_type IN ('rss', 'search_query')),
                value TEXT UNIQUE NOT NULL,
                domain TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                domain_focus TEXT NOT NULL DEFAULT 'all',
                model TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        # Idempotent migration for existing databases created before `model` column
        conv_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(conversations)").fetchall()
        }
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at DESC, id DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_logs_event ON audit_logs(event_type)"
        )

        existing = conn.execute("SELECT COUNT(*) AS cnt FROM sources").fetchone()["cnt"]
        if existing == 0:
            logger.info("Seeding default sources | count=%d", len(DEFAULT_SOURCES))
            for src in DEFAULT_SOURCES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sources (name, source_type, value, domain, enabled)
                    VALUES (?, ?, ?, ?, 1)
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


def save_briefs(briefs: list[dict[str, Any]]) -> int:
    inserted = 0
    with get_conn() as conn:
        for b in briefs:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO briefs (
                    url_hash, title, url, source, domain,
                    published_at, summary, career_takeaway, relevance_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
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
    domain: str | None = None,
    bookmarked_only: bool = False,
    query: str | None = None,
    min_score: int = 1,
    limit: int = 50,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if domain and domain != "all":
        clauses.append("domain = ?")
        params.append(domain)
    if bookmarked_only:
        clauses.append("bookmarked = 1")
    if min_score > 1:
        clauses.append("relevance_score >= ?")
        params.append(min_score)
    if query and query.strip():
        like = f"%{query.strip()}%"
        clauses.append(
            "(title LIKE ? OR summary LIKE ? OR career_takeaway LIKE ? OR source LIKE ?)"
        )
        params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, title, url, source, domain, published_at,
                   summary, career_takeaway, relevance_score,
                   bookmarked, created_at
            FROM briefs
            {where}
            ORDER BY created_at DESC, relevance_score DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def get_brief(brief_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, title, url, source, domain, published_at,
                   summary, career_takeaway, relevance_score,
                   bookmarked, created_at
            FROM briefs
            WHERE id = ?
            """,
            (brief_id,),
        ).fetchone()
    return dict(row) if row else None


def delete_brief(brief_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM briefs WHERE id = ?", (brief_id,))
    return cur.rowcount > 0


def toggle_bookmark(brief_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT bookmarked FROM briefs WHERE id = ?", (brief_id,)
        ).fetchone()
        if not row:
            return None
        new_val = 0 if row["bookmarked"] else 1
        conn.execute(
            "UPDATE briefs SET bookmarked = ? WHERE id = ?",
            (new_val, brief_id),
        )
        updated = conn.execute(
            "SELECT * FROM briefs WHERE id = ?", (brief_id,)
        ).fetchone()
    return dict(updated) if updated else None


def get_stats() -> dict[str, Any]:
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS cnt FROM briefs").fetchone()["cnt"]
        bookmarked = conn.execute(
            "SELECT COUNT(*) AS cnt FROM briefs WHERE bookmarked = 1"
        ).fetchone()["cnt"]
        high_priority = conn.execute(
            "SELECT COUNT(*) AS cnt FROM briefs WHERE relevance_score >= 4"
        ).fetchone()["cnt"]
        sources_enabled = conn.execute(
            "SELECT COUNT(*) AS cnt FROM sources WHERE enabled = 1"
        ).fetchone()["cnt"]
        domain_rows = conn.execute(
            "SELECT domain, COUNT(*) AS cnt FROM briefs GROUP BY domain"
        ).fetchall()
    by_domain = {r["domain"]: r["cnt"] for r in domain_rows}
    return {
        "total": total,
        "bookmarked": bookmarked,
        "high_priority": high_priority,
        "sources_enabled": sources_enabled,
        "by_domain": by_domain,
    }


def list_sources(enabled_only: bool = False) -> list[dict[str, Any]]:
    where = "WHERE enabled = 1" if enabled_only else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, name, source_type, value, domain, enabled, created_at
            FROM sources
            {where}
            ORDER BY id ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def add_source(name: str, source_type: str, value: str, domain: str) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sources (name, source_type, value, domain, enabled)
            VALUES (?, ?, ?, ?, 1)
            """,
            (name.strip(), source_type, value.strip(), domain),
        )
        row = conn.execute(
            "SELECT * FROM sources WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def toggle_source(source_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT enabled FROM sources WHERE id = ?", (source_id,)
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


def delete_source(source_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
    return cur.rowcount > 0


# --- Persistent Conversations & Messages ---


def _make_title(text: str, max_len: int = 56) -> str:
    clean = " ".join(text.strip().split())
    if len(clean) <= max_len:
        return clean or "New chat"
    return clean[: max_len - 1].rstrip() + "…"


def create_conversation(
    first_query: str,
    domain_focus: str = "all",
    model: str | None = None,
) -> dict[str, Any]:
    title = _make_title(first_query)
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO conversations (title, domain_focus, model)
            VALUES (?, ?, ?)
            """,
            (title, domain_focus, model),
        )
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return dict(row)


def update_conversation(
    conv_id: int,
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
        return get_conversation_with_messages(conv_id)

    fields.append("updated_at = datetime('now')")
    params.append(conv_id)
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE conversations SET {', '.join(fields)} WHERE id = ?",
            params,
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (conv_id,)
        ).fetchone()
    return dict(row) if row else None


def list_conversations(limit: int = 40) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.title, c.domain_focus, c.model, c.created_at, c.updated_at,
                   COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            GROUP BY c.id
            ORDER BY c.updated_at DESC, c.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_conversation_with_messages(conv_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        conv = conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (conv_id,)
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


def get_recent_messages(conv_id: int, limit: int = 6) -> list[dict[str, str]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT role, content
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (conv_id, limit),
        ).fetchall()
    return [{"role": r["role"], "content": r["content"][:800]} for r in reversed(rows)]


def delete_conversation(conv_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
    return cur.rowcount > 0


# --- Security & Interaction Audit Logs ---


def record_audit_log(
    *,
    event_type: str,
    summary: str,
    severity: str = "info",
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
                    request_id, event_type, severity, method, path,
                    status_code, client_ip, model, summary, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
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
    event_type: str | None = None,
    severity: str | None = None,
    query: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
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
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT id, request_id, event_type, severity, method, path,
                   status_code, client_ip, model, summary, duration_ms, created_at
            FROM audit_logs
            {where}
            ORDER BY id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        counts_rows = conn.execute(
            "SELECT severity, COUNT(*) AS cnt FROM audit_logs GROUP BY severity"
        ).fetchall()
        events_rows = conn.execute(
            "SELECT DISTINCT event_type FROM audit_logs ORDER BY event_type ASC"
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
