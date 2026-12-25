from contextvars import ContextVar
import logging
import sys

from app.config import get_log_level

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
client_ip_var: ContextVar[str] = ContextVar("client_ip", default="-")


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging() -> None:
    level_name = get_log_level()
    level = getattr(logging, level_name, logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    # Configure our application namespace cleanly without duplicating handlers on reload
    app_logger = logging.getLogger("abiye_agent")
    app_logger.setLevel(level)
    app_logger.propagate = False

    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(level)
        handler.addFilter(_RequestIdFilter())
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-7s | req=%(request_id)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        app_logger.addHandler(handler)
    else:
        for handler in app_logger.handlers:
            handler.setLevel(level)

    # Keep noisy HTTP client internals at WARNING unless explicitly debugging
    noisy_level = logging.DEBUG if level == logging.DEBUG else logging.WARNING
    logging.getLogger("httpx").setLevel(noisy_level)
    logging.getLogger("httpcore").setLevel(noisy_level)
    logging.getLogger("google").setLevel(noisy_level)

    app_logger.info("Logging initialized at level=%s", level_name)


def get_logger(name: str) -> logging.Logger:
    if name.startswith("abiye_agent"):
        return logging.getLogger(name)
    return logging.getLogger(f"abiye_agent.{name}")
