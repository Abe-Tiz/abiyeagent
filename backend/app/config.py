import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "abiye_agent.db"

PROVIDER_ENV_MAP = {
    "gemini": "GEMINI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
}


def get_db_path() -> Path:
    return Path(os.getenv("DB_PATH", str(DEFAULT_DB_PATH)))


def get_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [o.strip() for o in raw.split(",") if o.strip()]


def get_allow_registration() -> bool:
    return os.getenv("ALLOW_REGISTRATION", "true").strip().lower() in {"1", "true", "yes", "on"}


def get_session_ttl_days() -> int:
    try:
        val = int(os.getenv("SESSION_TTL_DAYS", "14"))
        return max(1, min(val, 90))
    except ValueError:
        return 14


def get_encryption_key() -> str:
    return os.getenv("ENCRYPTION_KEY", "").strip()


def get_daily_quota(action: str) -> int:
    env_map = {
        "research": ("DAILY_RESEARCH_QUOTA", 20),
        "sync": ("DAILY_SYNC_QUOTA", 5),
        "deep_dive": ("DAILY_DEEP_DIVE_QUOTA", 10),
    }
    env_name, default_val = env_map.get(action, ("", 0))
    if not env_name:
        return 0
    try:
        val = int(os.getenv(env_name, str(default_val)))
        return max(0, val)
    except ValueError:
        return default_val


def get_log_level() -> str:
    level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    return level if level in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"} else "INFO"


def get_default_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"


def get_provider_key(provider: str) -> str:
    env_name = PROVIDER_ENV_MAP.get(provider, "")
    return os.getenv(env_name, "").strip() if env_name else ""


def get_provider_env_name(provider: str) -> str:
    return PROVIDER_ENV_MAP.get(provider, "")


def resolve_static_dir() -> Path | None:
    env_dir = os.getenv("STATIC_DIR", "").strip()
    candidates = [
        Path(env_dir) if env_dir else None,
        Path(__file__).resolve().parent.parent.parent / "frontend" / "dist",
        Path("/app/static"),
    ]
    for candidate in candidates:
        if candidate and candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
    return None


def get_admin_seed() -> tuple[str, str, str]:
    """Optional bootstrap admin credentials for persistent auto-seed on empty DB."""
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "").strip()
    display_name = os.getenv("ADMIN_DISPLAY_NAME", "Admin").strip() or "Admin"
    return email, password, display_name
