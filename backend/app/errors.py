import httpx

from app.logging_config import get_logger, request_id_var

logger = get_logger("errors")


def _ref_suffix() -> str:
    req_id = request_id_var.get()
    return f" (Ref: {req_id})" if req_id and req_id != "-" else ""


def classify_ai_error(exc: Exception, *, action: str, model: str | None = None) -> tuple[int, str]:
    """Map raw LLM/provider exceptions to safe, user-friendly HTTP status + message.

    Full exception details and stack traces are always logged server-side, never returned to clients.
    """
    logger.exception(
        "AI operation failed | action=%s | model=%s | exc_type=%s",
        action,
        model or "default",
        type(exc).__name__,
    )

    ref = _ref_suffix()
    raw_lower = str(exc).lower()

    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return (
            504,
            f"The AI request timed out. Please try again or pick a faster model.{ref}",
        )

    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 404:
            return (
                404,
                f"The selected model is currently unavailable. Please choose another model (e.g., Flash Lite or 3.8 Flash).{ref}",
            )
        if status == 429:
            return (
                429,
                f"Rate limit or quota reached for this model. Wait a moment or switch to Flash Lite.{ref}",
            )
        if status in {401, 403}:
            return (
                502,
                f"The AI provider rejected the configured API key. Please check your server settings.{ref}",
            )
        if status == 503:
            return (
                503,
                f"The selected AI model is temporarily overloaded. Please retry shortly or switch models.{ref}",
            )

    if "404" in raw_lower or "not_found" in raw_lower or "no longer available" in raw_lower:
        return (
            404,
            f"The selected model is currently unavailable. Please choose another model (e.g., Flash Lite or 3.8 Flash).{ref}",
        )
    if "429" in raw_lower or "resource_exhausted" in raw_lower or "quota" in raw_lower:
        return (
            429,
            f"Rate limit or quota reached for this model. Wait a moment or switch to Flash Lite.{ref}",
        )
    if "503" in raw_lower or "unavailable" in raw_lower or "high demand" in raw_lower:
        return (
            503,
            f"The selected AI model is temporarily overloaded. Please retry shortly or switch models.{ref}",
        )
    if "401" in raw_lower or "403" in raw_lower or "api key" in raw_lower or "permission_denied" in raw_lower:
        return (
            502,
            f"The AI provider rejected the configured API key. Please check your server settings.{ref}",
        )

    return (
        502,
        f"Unable to complete {action} right now. Please try again.{ref}",
    )


def safe_db_error(exc: Exception, *, action: str) -> tuple[int, str]:
    logger.exception("Database operation failed | action=%s | exc_type=%s", action, type(exc).__name__)
    return (
        400,
        f"Could not complete {action}. Please check your input and try again.{_ref_suffix()}",
    )
