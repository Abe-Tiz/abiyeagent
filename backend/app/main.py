import json
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.agent import analyze_articles, deep_dive_brief, run_research_agent
from app.auth import (
    SESSION_COOKIE_NAME,
    decrypt_secret,
    encrypt_secret,
    generate_session_token,
    hash_password,
    hash_session_token,
    mask_api_key,
    normalize_email,
    validate_email,
    verify_password,
)
from app.config import (
    get_admin_seed,
    get_allow_registration,
    get_allowed_origins,
    get_daily_quota,
    get_default_model,
    get_provider_key,
    get_session_ttl_days,
    resolve_static_dir,
)
from app.db import (
    add_message,
    admin_delete_user,
    admin_get_overview,
    admin_list_users,
    admin_revoke_user_sessions,
    admin_update_user,
    ensure_admin_seed,
    get_app_setting,
    set_app_setting,
    add_source,
    count_daily_server_usage,
    create_conversation,
    create_session,
    create_user,
    delete_brief,
    delete_conversation,
    delete_session,
    delete_source,
    delete_user_api_key,
    filter_unseen,
    get_brief,
    get_conversation_with_messages,
    get_recent_messages,
    get_stats,
    get_user_api_key_row,
    get_user_by_email,
    get_user_by_session_hash,
    init_db,
    list_audit_logs,
    list_briefs,
    list_conversations,
    list_sources,
    list_user_api_keys,
    record_audit_log,
    record_usage,
    save_brief_deep_dive,
    save_briefs,
    toggle_bookmark,
    toggle_source,
    touch_user_login,
    update_conversation,
    upsert_user_api_key,
)
from app.errors import classify_ai_error, safe_db_error
from app.logging_config import client_ip_var, get_logger, request_id_var, setup_logging
from app.models_registry import list_models, resolve_model
from app.schemas import (
    AdminUpdateSettingsRequest,
    AdminUpdateUserRequest,
    CreateSourceRequest,
    DeepDiveRequest,
    LoginRequest,
    RegisterRequest,
    ResearchRequest,
    SaveApiKeyRequest,
    SyncRequest,
    UpdateConversationRequest,
)
from app.tools import fetch_all_sources, search_internet

setup_logging()
logger = get_logger("api")

ALL_PROVIDERS = ("gemini", "openai", "deepseek", "anthropic")


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _is_https_request(request: Request) -> bool:
    proto = request.headers.get("X-Forwarded-Proto", "").strip().lower()
    if proto:
        return proto.startswith("https")
    return request.url.scheme == "https"


def _set_session_cookie(response: Response, request: Request, raw_token: str) -> None:
    ttl_seconds = get_session_ttl_days() * 86400
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        max_age=ttl_seconds,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/", samesite="lax")


def _extract_raw_token(
    session_cookie: str | None,
    authorization: str | None,
) -> str:
    if session_cookie and session_cookie.strip():
        return session_cookie.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def _audit(
    event_type: str,
    summary: str,
    *,
    user_id: int | None = None,
    severity: str = "info",
    method: str | None = None,
    path: str | None = None,
    status_code: int | None = None,
    model: str | None = None,
    duration_ms: float | None = None,
) -> None:
    record_audit_log(
        event_type=event_type,
        summary=summary,
        severity=severity,
        user_id=user_id,
        request_id=request_id_var.get(),
        method=method,
        path=path,
        status_code=status_code,
        client_ip=client_ip_var.get(),
        model=model,
        duration_ms=duration_ms,
    )



def _is_registration_enabled() -> bool:
    override = get_app_setting("allow_registration")
    if override is not None:
        return override.strip().lower() in {"1", "true", "yes", "on"}
    return get_allow_registration()


def _get_effective_daily_quota(action: str) -> int:
    key = f"daily_{action}_quota"
    override = get_app_setting(key)
    if override is not None:
        try:
            return max(0, int(override))
        except ValueError:
            pass
    return get_daily_quota(action)


def _get_effective_settings_payload() -> dict[str, Any]:
    return {
        "allow_registration": _is_registration_enabled(),
        "daily_research_quota": _get_effective_daily_quota("research"),
        "daily_sync_quota": _get_effective_daily_quota("sync"),
        "daily_deep_dive_quota": _get_effective_daily_quota("deep_dive"),
    }


def _build_quotas_payload(user: dict[str, Any]) -> dict[str, Any]:
    is_admin = user["role"] == "admin"
    payload: dict[str, Any] = {}
    for action in ("research", "sync", "deep_dive"):
        used = count_daily_server_usage(user["id"], action)
        limit = 0 if is_admin else _get_effective_daily_quota(action)
        payload[action] = {
            "used": used,
            "limit": limit,  # 0 means unlimited
            "remaining": None if limit == 0 else max(0, limit - used),
        }
    return payload


def _build_byok_status(user_id: int) -> list[dict[str, Any]]:
    stored = {row["provider"]: row for row in list_user_api_keys(user_id)}
    items: list[dict[str, Any]] = []
    for provider in ALL_PROVIDERS:
        row = stored.get(provider)
        items.append(
            {
                "provider": provider,
                "configured": row is not None,
                "key_hint": row["key_hint"] if row else None,
                "updated_at": row["updated_at"] if row else None,
                "server_configured": bool(get_provider_key(provider)),
            }
        )
    return items


def get_current_user(
    request: Request,
    abiye_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    raw_token = _extract_raw_token(abiye_session, authorization)
    if not raw_token:
        _audit(
            "auth_failed",
            f"Rejected unauthenticated request to {request.url.path}",
            severity="warning",
            method=request.method,
            path=request.url.path,
            status_code=401,
        )
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
    user = get_user_by_session_hash(hash_session_token(raw_token))
    if not user:
        _audit(
            "auth_failed",
            f"Rejected invalid or expired session on {request.url.path}",
            severity="warning",
            method=request.method,
            path=request.url.path,
            status_code=401,
        )
        raise HTTPException(status_code=401, detail="Session expired. Please sign in again.")
    return user


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        _audit(
            "admin_forbidden",
            f"Non-admin user '{user.get('email')}' denied access to admin endpoint",
            user_id=user.get("id"),
            severity="warning",
            status_code=403,
        )
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user


def _resolve_key_and_check_quota(
    user: dict[str, Any],
    *,
    provider: str,
    action: str,
    model_id: str,
    path: str,
) -> tuple[str | None, bool]:
    """Return (api_key_override, used_byok). Raises HTTP 429/503 when blocked."""
    byok_row = get_user_api_key_row(user["id"], provider)
    if byok_row:
        decrypted = decrypt_secret(byok_row["encrypted_key"])
        if decrypted:
            return decrypted, True

    if not get_provider_key(provider):
        _audit(
            "ai_error",
            f"{action} blocked: provider {provider} not configured",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path=path,
            status_code=503,
            model=model_id,
        )
        raise HTTPException(
            status_code=503,
            detail=(
                f"The selected provider ({provider}) is not configured on the server. "
                "Add your own API key in Settings to use it."
            ),
        )

    if user["role"] != "admin":
        limit = _get_effective_daily_quota(action)
        if limit > 0:
            used = count_daily_server_usage(user["id"], action)
            if used >= limit:
                _audit(
                    "quota_exceeded",
                    f"Daily {action} quota reached ({used}/{limit})",
                    user_id=user["id"],
                    severity="warning",
                    method="POST",
                    path=path,
                    status_code=429,
                    model=model_id,
                )
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"Daily free limit reached for {action.replace('_', ' ')} ({used}/{limit}). "
                        "Add your own API key in Settings for unlimited usage, or try again tomorrow."
                    ),
                )

    return None, False


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    admin_email, admin_password, admin_name = get_admin_seed()
    if admin_email and admin_password:
        ensure_admin_seed(admin_email, hash_password(admin_password), admin_name)
    logger.info(
        "Abiye Agent started | mode=multi_user | default_model=%s | registration=%s",
        get_default_model(),
        _is_registration_enabled(),
    )
    yield
    logger.info("Abiye Agent shutting down")


app = FastAPI(title="Abiye Agent", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:8]
    client_ip = _extract_client_ip(request)
    req_token = request_id_var.set(req_id)
    ip_token = client_ip_var.set(client_ip)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        if request.url.path.startswith("/api/") and request.url.path != "/api/health":
            logger.info(
                "HTTP %s %s -> %d (%.1fms) ip=%s",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
                client_ip,
            )
        else:
            logger.debug(
                "HTTP %s %s -> %d (%.1fms) ip=%s",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
                client_ip,
            )
        response.headers["X-Request-ID"] = req_id
        return response
    finally:
        request_id_var.reset(req_token)
        client_ip_var.reset(ip_token)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    req_id = request_id_var.get()
    logger.exception(
        "Unhandled server error | method=%s | path=%s | exc_type=%s",
        request.method,
        request.url.path,
        type(exc).__name__,
    )
    _audit(
        "server_error",
        f"Unhandled server error on {request.method} {request.url.path} ({type(exc).__name__})",
        severity="error",
        method=request.method,
        path=request.url.path,
        status_code=500,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"An unexpected server error occurred. Please try again. (Ref: {req_id})"
        },
        headers={"X-Request-ID": req_id},
    )


# --- Public Health ---


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "mode": "multi_user",
        "model": get_default_model(),
        "gemini_configured": bool(get_provider_key("gemini")),
        "openai_configured": bool(get_provider_key("openai")),
        "deepseek_configured": bool(get_provider_key("deepseek")),
        "anthropic_configured": bool(get_provider_key("anthropic")),
        "auth_required": True,
        "registration_enabled": _is_registration_enabled(),
    }


# --- Authentication Endpoints ---


@app.post("/api/auth/register", status_code=201)
def register(req: RegisterRequest, request: Request, response: Response):
    if not _is_registration_enabled():
        raise HTTPException(
            status_code=403,
            detail="New account registration is currently disabled by the administrator.",
        )

    email = normalize_email(req.email)
    if not validate_email(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if get_user_by_email(email):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    pw_hash = hash_password(req.password)
    user = create_user(email=email, password_hash=pw_hash, display_name=req.display_name)
    touch_user_login(user["id"])

    raw_token, token_hash = generate_session_token()
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=get_session_ttl_days())
    ).strftime("%Y-%m-%d %H:%M:%S")
    create_session(user["id"], token_hash, expires_at)
    _set_session_cookie(response, request, raw_token)

    _audit(
        "user_registered",
        f"Registered account '{user['email']}' (role={user['role']})",
        user_id=user["id"],
        method="POST",
        path="/api/auth/register",
        status_code=201,
    )
    return {
        "user": user,
        "quotas": _build_quotas_payload(user),
    }


@app.post("/api/auth/login")
def login(req: LoginRequest, request: Request, response: Response):
    email = normalize_email(req.email)
    user_row = get_user_by_email(email)
    if not user_row or not verify_password(req.password, user_row["password_hash"]):
        _audit(
            "auth_failed",
            f"Failed login attempt for '{email}'",
            severity="warning",
            method="POST",
            path="/api/auth/login",
            status_code=401,
        )
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user_row.get("is_active", 1):
        _audit(
            "auth_failed",
            f"Blocked login for suspended account '{email}'",
            user_id=user_row["id"],
            severity="warning",
            method="POST",
            path="/api/auth/login",
            status_code=403,
        )
        raise HTTPException(status_code=403, detail="This account has been suspended by an administrator.")

    touch_user_login(user_row["id"])
    raw_token, token_hash = generate_session_token()
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=get_session_ttl_days())
    ).strftime("%Y-%m-%d %H:%M:%S")
    create_session(user_row["id"], token_hash, expires_at)
    _set_session_cookie(response, request, raw_token)

    public_user = {
        "id": user_row["id"],
        "email": user_row["email"],
        "display_name": user_row["display_name"],
        "role": user_row["role"],
        "created_at": user_row["created_at"],
        "last_login_at": user_row["last_login_at"],
    }
    _audit(
        "user_login",
        f"Signed in '{public_user['email']}'",
        user_id=public_user["id"],
        method="POST",
        path="/api/auth/login",
        status_code=200,
    )
    return {
        "user": public_user,
        "quotas": _build_quotas_payload(public_user),
    }


@app.post("/api/auth/logout")
def logout(
    response: Response,
    abiye_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
):
    raw_token = _extract_raw_token(abiye_session, authorization)
    if raw_token:
        token_hash = hash_session_token(raw_token)
        user = get_user_by_session_hash(token_hash)
        delete_session(token_hash)
        if user:
            _audit(
                "user_logout",
                f"Signed out '{user['email']}'",
                user_id=user["id"],
                method="POST",
                path="/api/auth/logout",
                status_code=200,
            )
    _clear_session_cookie(response)
    return {"ok": True}


@app.get("/api/auth/me")
def get_me(user: dict[str, Any] = Depends(get_current_user)):
    return {
        "user": user,
        "quotas": _build_quotas_payload(user),
        "api_keys": _build_byok_status(user["id"]),
    }


# --- Per-User BYOK API Keys ---


@app.get("/api/settings/api-keys")
def get_my_api_keys(user: dict[str, Any] = Depends(get_current_user)):
    return {"items": _build_byok_status(user["id"])}


@app.put("/api/settings/api-keys")
def save_my_api_key(
    req: SaveApiKeyRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    cleaned = req.api_key.strip()
    if len(cleaned) < 8:
        raise HTTPException(status_code=400, detail="API key looks too short.")
    encrypted = encrypt_secret(cleaned)
    hint = mask_api_key(cleaned)
    saved = upsert_user_api_key(user["id"], req.provider, encrypted, hint)
    _audit(
        "byok_key_saved",
        f"Saved BYOK API key for {req.provider} ({hint})",
        user_id=user["id"],
        method="PUT",
        path="/api/settings/api-keys",
        status_code=200,
    )
    return {"saved": True, **saved}


@app.delete("/api/settings/api-keys/{provider}")
def remove_my_api_key(provider: str, user: dict[str, Any] = Depends(get_current_user)):
    if provider not in ALL_PROVIDERS:
        raise HTTPException(status_code=400, detail="Unsupported provider.")
    deleted = delete_user_api_key(user["id"], provider)
    if not deleted:
        raise HTTPException(status_code=404, detail="No saved API key for this provider.")
    _audit(
        "byok_key_deleted",
        f"Removed BYOK API key for {provider}",
        user_id=user["id"],
        severity="warning",
        method="DELETE",
        path=f"/api/settings/api-keys/{provider}",
        status_code=200,
    )
    return {"deleted": True, "provider": provider}


# --- Models, Stats, Audit Logs ---


@app.get("/api/models")
def get_models(user: dict[str, Any] = Depends(get_current_user)):
    byok_providers = {row["provider"] for row in list_user_api_keys(user["id"])}
    return list_models(user_byok_providers=byok_providers)


@app.get("/api/stats")
def stats(user: dict[str, Any] = Depends(get_current_user)):
    return {
        **get_stats(user["id"]),
        "quotas": _build_quotas_payload(user),
    }


@app.get("/api/audit-logs")
def get_audit_logs(
    event_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: dict[str, Any] = Depends(get_current_user),
):
    return list_audit_logs(
        user_id=user["id"],
        is_admin=user["role"] == "admin",
        event_type=event_type,
        severity=severity,
        query=q,
        limit=limit,
    )


# --- Feed Sync (Shared Global Feed + User Custom Sources) ---


@app.post("/api/sync")
def sync_feeds(
    req: SyncRequest | None = None,
    user: dict[str, Any] = Depends(get_current_user),
):
    start = time.perf_counter()
    raw = fetch_all_sources(user_id=user["id"])
    unseen = filter_unseen(raw)
    if not unseen:
        logger.info("Feed sync finished | fetched=%d | unseen=0", len(raw))
        _audit(
            "feed_sync",
            f"Synced feeds: {len(raw)} fetched, 0 new items",
            user_id=user["id"],
            method="POST",
            path="/api/sync",
            status_code=200,
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        return {"fetched": len(raw), "analyzed": 0, "new_saved": 0}

    chosen_model = req.model if req else None
    try:
        spec = resolve_model(chosen_model)
    except ValueError:
        logger.warning("Invalid model requested for sync | model=%r", chosen_model)
        _audit(
            "model_rejected",
            f"Rejected unsupported model during feed sync: {chosen_model}",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path="/api/sync",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    api_key_override, used_byok = _resolve_key_and_check_quota(
        user,
        provider=spec.provider,
        action="sync",
        model_id=spec.id,
        path="/api/sync",
    )

    try:
        analyzed = analyze_articles(
            unseen, model=spec.id, api_key_override=api_key_override
        )
    except RuntimeError as exc:
        logger.warning("Sync missing configuration | model=%s | error=%s", spec.id, exc)
        _audit(
            "ai_error",
            f"Feed sync blocked: provider {spec.provider} not configured",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path="/api/sync",
            status_code=503,
            model=spec.id,
        )
        raise HTTPException(
            status_code=503,
            detail=f"The selected provider ({spec.provider}) is not configured.",
        ) from exc
    except Exception as exc:
        code, message = classify_ai_error(exc, action="feed sync", model=spec.id)
        _audit(
            "ai_error",
            f"Feed sync failed with HTTP {code} ({spec.id})",
            user_id=user["id"],
            severity="error",
            method="POST",
            path="/api/sync",
            status_code=code,
            model=spec.id,
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        raise HTTPException(status_code=code, detail=message) from exc

    # Admin sync populates shared global feed (user_id=None); regular user sync saves privately
    owner_id = None if user["role"] == "admin" else user["id"]
    saved = save_briefs(analyzed, user_id=owner_id)
    record_usage(user["id"], "sync", model=spec.id, used_byok=used_byok)
    duration_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "Feed sync saved | fetched=%d | analyzed=%d | new_saved=%d | model=%s | user=%d | byok=%s",
        len(raw),
        len(unseen),
        saved,
        spec.id,
        user["id"],
        used_byok,
    )
    _audit(
        "feed_sync",
        f"Synced feeds: {len(raw)} fetched, {len(unseen)} analyzed, {saved} saved",
        user_id=user["id"],
        method="POST",
        path="/api/sync",
        status_code=200,
        model=spec.id,
        duration_ms=duration_ms,
    )
    return {
        "fetched": len(raw),
        "analyzed": len(unseen),
        "new_saved": saved,
        "model_used": spec.id,
        "used_byok": used_byok,
    }


# --- Briefs (Shared Global + Private + Per-User Bookmarks) ---


@app.get("/api/briefs")
def get_briefs(
    domain: str | None = Query(default=None),
    bookmarked: bool = Query(default=False),
    q: str | None = Query(default=None),
    min_score: int = Query(default=1, ge=1, le=5),
    limit: int = Query(default=50, ge=1, le=200),
    user: dict[str, Any] = Depends(get_current_user),
):
    return {
        "items": list_briefs(
            user_id=user["id"],
            domain=domain,
            bookmarked_only=bookmarked,
            query=q,
            min_score=min_score,
            limit=limit,
        )
    }


@app.patch("/api/briefs/{brief_id}/bookmark")
def bookmark_brief(brief_id: int, user: dict[str, Any] = Depends(get_current_user)):
    updated = toggle_bookmark(brief_id, user["id"])
    if not updated:
        raise HTTPException(status_code=404, detail="Brief not found")
    state = "bookmarked" if updated["bookmarked"] else "unbookmarked"
    _audit(
        "brief_bookmarked",
        f"Brief #{brief_id} {state}",
        user_id=user["id"],
        method="PATCH",
        path=f"/api/briefs/{brief_id}/bookmark",
        status_code=200,
    )
    return updated


@app.delete("/api/briefs/{brief_id}")
def remove_brief(brief_id: int, user: dict[str, Any] = Depends(get_current_user)):
    deleted = delete_brief(brief_id, user["id"], is_admin=user["role"] == "admin")
    if not deleted:
        raise HTTPException(status_code=404, detail="Brief not found or cannot be deleted.")
    _audit(
        "brief_deleted",
        f"Deleted brief #{brief_id}",
        user_id=user["id"],
        severity="warning",
        method="DELETE",
        path=f"/api/briefs/{brief_id}",
        status_code=200,
    )
    return {"deleted": True, "id": brief_id}


@app.post("/api/briefs/{brief_id}/deep-dive")
def analyze_brief_deep_dive(
    brief_id: int,
    req: DeepDiveRequest | None = None,
    refresh: bool = Query(default=False),
    user: dict[str, Any] = Depends(get_current_user),
):
    start = time.perf_counter()
    brief = get_brief(brief_id, user["id"])
    if not brief:
        raise HTTPException(status_code=404, detail="Brief not found")

    force_refresh = refresh or bool(req and req.refresh)
    if not force_refresh and brief.get("deep_dive"):
        _audit(
            "deep_dive_cache_hit",
            f"Served cached deep dive for brief #{brief_id}",
            user_id=user["id"],
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=200,
            model=brief.get("deep_dive_model"),
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        return {
            "brief_id": brief_id,
            "cached": True,
            "cached_at": brief.get("deep_dive_at"),
            "used_byok": False,
            **brief["deep_dive"],
        }

    requested_model = req.model if req else None
    try:
        spec = resolve_model(requested_model)
    except ValueError:
        logger.warning("Invalid model requested for deep dive | model=%r", requested_model)
        _audit(
            "model_rejected",
            f"Rejected unsupported model for deep dive on brief #{brief_id}",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    api_key_override, used_byok = _resolve_key_and_check_quota(
        user,
        provider=spec.provider,
        action="deep_dive",
        model_id=spec.id,
        path=f"/api/briefs/{brief_id}/deep-dive",
    )

    try:
        analysis = deep_dive_brief(brief, model=spec.id, api_key_override=api_key_override)
    except RuntimeError as exc:
        logger.warning("Deep dive missing configuration | model=%s | error=%s", spec.id, exc)
        _audit(
            "ai_error",
            f"Deep dive blocked for brief #{brief_id}: provider {spec.provider} not configured",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=503,
            model=spec.id,
        )
        raise HTTPException(
            status_code=503,
            detail=f"The selected provider ({spec.provider}) is not configured.",
        ) from exc
    except Exception as exc:
        code, message = classify_ai_error(exc, action="deep dive analysis", model=spec.id)
        _audit(
            "ai_error",
            f"Deep dive failed for brief #{brief_id} with HTTP {code}",
            user_id=user["id"],
            severity="error",
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=code,
            model=spec.id,
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        raise HTTPException(status_code=code, detail=message) from exc

    cached_at = save_brief_deep_dive(brief_id, analysis, model_id=spec.id)
    record_usage(user["id"], "deep_dive", model=spec.id, used_byok=used_byok)
    _audit(
        "deep_dive",
        f"Generated{' & refreshed' if force_refresh else ''} deep dive for brief #{brief_id}",
        user_id=user["id"],
        method="POST",
        path=f"/api/briefs/{brief_id}/deep-dive",
        status_code=200,
        model=spec.id,
        duration_ms=(time.perf_counter() - start) * 1000,
    )
    return {
        "brief_id": brief_id,
        "cached": False,
        "cached_at": cached_at,
        "used_byok": used_byok,
        **analysis,
    }


# --- Conversations (Strictly Per-User) ---


@app.get("/api/conversations")
def get_conversations(user: dict[str, Any] = Depends(get_current_user)):
    return {"items": list_conversations(user["id"])}


@app.get("/api/conversations/{conv_id}")
def get_conversation(conv_id: int, user: dict[str, Any] = Depends(get_current_user)):
    conv = get_conversation_with_messages(conv_id, user["id"])
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@app.patch("/api/conversations/{conv_id}")
def patch_conversation(
    conv_id: int,
    req: UpdateConversationRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    if req.model is not None:
        try:
            resolve_model(req.model)
        except ValueError:
            logger.warning("Invalid model in conversation update | conv_id=%d | model=%r", conv_id, req.model)
            _audit(
                "model_rejected",
                f"Rejected unsupported model on conversation #{conv_id}",
                user_id=user["id"],
                severity="warning",
                method="PATCH",
                path=f"/api/conversations/{conv_id}",
                status_code=400,
            )
            raise HTTPException(status_code=400, detail="Unsupported model selected.")
    updated = update_conversation(conv_id, user["id"], title=req.title, model=req.model)
    if not updated:
        raise HTTPException(status_code=404, detail="Conversation not found")
    _audit(
        "conversation_updated",
        f"Updated conversation #{conv_id}" + (f" (model={req.model})" if req.model else ""),
        user_id=user["id"],
        method="PATCH",
        path=f"/api/conversations/{conv_id}",
        status_code=200,
        model=req.model,
    )
    return updated


@app.delete("/api/conversations/{conv_id}")
def remove_conversation(conv_id: int, user: dict[str, Any] = Depends(get_current_user)):
    deleted = delete_conversation(conv_id, user["id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found")
    _audit(
        "conversation_deleted",
        f"Deleted conversation #{conv_id}",
        user_id=user["id"],
        severity="warning",
        method="DELETE",
        path=f"/api/conversations/{conv_id}",
        status_code=200,
    )
    return {"deleted": True, "id": conv_id}


# --- Research Chat Agent ---


@app.post("/api/agent/research")
def research_topic(req: ResearchRequest, user: dict[str, Any] = Depends(get_current_user)):
    start = time.perf_counter()
    try:
        chosen_spec = resolve_model(req.model)
    except ValueError:
        logger.warning("Invalid model requested for research | model=%r", req.model)
        _audit(
            "model_rejected",
            "Rejected unsupported model for research query",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path="/api/agent/research",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    api_key_override, used_byok = _resolve_key_and_check_quota(
        user,
        provider=chosen_spec.provider,
        action="research",
        model_id=chosen_spec.id,
        path="/api/agent/research",
    )

    conv_id = req.conversation_id
    conv_title = ""
    history: list[dict[str, str]] = []

    if conv_id is not None:
        existing = get_conversation_with_messages(conv_id, user["id"])
        if not existing:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conv_title = existing["title"]
        history = get_recent_messages(conv_id, user["id"], limit=6)
        update_conversation(conv_id, user["id"], model=chosen_spec.id)
    else:
        created = create_conversation(
            user["id"], req.query, req.domain_focus, model=chosen_spec.id
        )
        conv_id = created["id"]
        conv_title = created["title"]

    domain_hint = "general_tech" if req.domain_focus == "all" else req.domain_focus
    web_results = search_internet(req.query, domain_hint=domain_hint, max_results=10)
    local_matches = list_briefs(
        user_id=user["id"],
        domain=None if req.domain_focus == "all" else req.domain_focus,
        query=req.query,
        limit=5,
    )

    query_preview = " ".join(req.query.split())[:120]
    try:
        synthesis = run_research_agent(
            query=req.query,
            search_results=web_results,
            local_briefs=local_matches,
            history=history,
            model=chosen_spec.id,
            api_key_override=api_key_override,
        )
    except RuntimeError as exc:
        logger.warning("Research missing configuration | model=%s | error=%s", chosen_spec.id, exc)
        _audit(
            "ai_error",
            f"Research blocked: provider {chosen_spec.provider} not configured (conv #{conv_id})",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path="/api/agent/research",
            status_code=503,
            model=chosen_spec.id,
        )
        raise HTTPException(
            status_code=503,
            detail=f"The selected provider ({chosen_spec.provider}) is not configured.",
        ) from exc
    except Exception as exc:
        code, message = classify_ai_error(exc, action="research request", model=chosen_spec.id)
        _audit(
            "ai_error",
            f"Research failed (HTTP {code}) for conv #{conv_id}: \"{query_preview}\"",
            user_id=user["id"],
            severity="error",
            method="POST",
            path="/api/agent/research",
            status_code=code,
            model=chosen_spec.id,
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        raise HTTPException(status_code=code, detail=message) from exc

    saved_count = 0
    if req.save_briefs and web_results:
        unseen = filter_unseen(web_results[:5])
        if unseen:
            try:
                analyzed = analyze_articles(
                    unseen, model=chosen_spec.id, api_key_override=api_key_override
                )
                saved_count = save_briefs(analyzed, user_id=user["id"])
            except Exception:
                logger.exception("Auto-save briefs during research failed | model=%s", chosen_spec.id)
                saved_count = 0

    record_usage(user["id"], "research", model=chosen_spec.id, used_byok=used_byok)

    response_payload = {
        "conversation_id": conv_id,
        "conversation_title": conv_title,
        "query": req.query,
        "saved_briefs": saved_count,
        "used_byok": used_byok,
        "sources": [
            {
                "title": item["title"],
                "url": item["url"],
                "source": item["source"],
                "published_at": item.get("published_at"),
            }
            for item in web_results
        ],
        **synthesis,
    }

    add_message(conv_id, "user", req.query)
    add_message(conv_id, "assistant", synthesis["answer"], metadata=response_payload)

    _audit(
        "research_query",
        f"Conv #{conv_id} [{req.domain_focus}]: \"{query_preview}\" ({len(web_results)} web, {saved_count} saved)",
        user_id=user["id"],
        method="POST",
        path="/api/agent/research",
        status_code=200,
        model=chosen_spec.id,
        duration_ms=(time.perf_counter() - start) * 1000,
    )

    return response_payload


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _chunk_text_for_stream(text: str, words_per_chunk: int = 3) -> list[str]:
    if not text:
        return []
    parts = re.findall(r"\S+\s*|\s+", text)
    chunks: list[str] = []
    for i in range(0, len(parts), words_per_chunk):
        chunks.append("".join(parts[i : i + words_per_chunk]))
    return chunks


@app.post("/api/agent/research/stream")
def research_topic_stream(req: ResearchRequest, user: dict[str, Any] = Depends(get_current_user)):
    start = time.perf_counter()
    try:
        chosen_spec = resolve_model(req.model)
    except ValueError:
        _audit(
            "model_rejected",
            "Rejected unsupported model for streaming research query",
            user_id=user["id"],
            severity="warning",
            method="POST",
            path="/api/agent/research/stream",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    api_key_override, used_byok = _resolve_key_and_check_quota(
        user,
        provider=chosen_spec.provider,
        action="research",
        model_id=chosen_spec.id,
        path="/api/agent/research/stream",
    )

    conv_id = req.conversation_id
    conv_title = ""
    history: list[dict[str, str]] = []

    if conv_id is not None:
        existing = get_conversation_with_messages(conv_id, user["id"])
        if not existing:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conv_title = existing["title"]
        history = get_recent_messages(conv_id, user["id"], limit=6)
        update_conversation(conv_id, user["id"], model=chosen_spec.id)
    else:
        created = create_conversation(
            user["id"], req.query, req.domain_focus, model=chosen_spec.id
        )
        conv_id = created["id"]
        conv_title = created["title"]

    def event_stream():
        try:
            yield _sse_event(
                "status",
                {"stage": "searching", "message": "Searching live web and your briefs…"},
            )
            domain_hint = "general_tech" if req.domain_focus == "all" else req.domain_focus
            web_results = search_internet(req.query, domain_hint=domain_hint, max_results=10)
            local_matches = list_briefs(
                user_id=user["id"],
                domain=None if req.domain_focus == "all" else req.domain_focus,
                query=req.query,
                limit=5,
            )
            formatted_sources = [
                {
                    "title": item["title"],
                    "url": item["url"],
                    "source": item["source"],
                    "published_at": item.get("published_at"),
                }
                for item in web_results
            ]
            yield _sse_event(
                "sources",
                {
                    "conversation_id": conv_id,
                    "conversation_title": conv_title,
                    "model_used": chosen_spec.id,
                    "sources": formatted_sources,
                },
            )

            yield _sse_event(
                "status",
                {
                    "stage": "synthesizing",
                    "message": f"Synthesizing briefing with {chosen_spec.short_label}…",
                },
            )
            query_preview = " ".join(req.query.split())[:120]
            try:
                synthesis = run_research_agent(
                    query=req.query,
                    search_results=web_results,
                    local_briefs=local_matches,
                    history=history,
                    model=chosen_spec.id,
                    api_key_override=api_key_override,
                )
            except RuntimeError as exc:
                logger.warning("Stream research config error | model=%s | error=%s", chosen_spec.id, exc)
                _audit(
                    "ai_error",
                    f"Stream research blocked: provider {chosen_spec.provider} not configured (conv #{conv_id})",
                    user_id=user["id"],
                    severity="warning",
                    method="POST",
                    path="/api/agent/research/stream",
                    status_code=503,
                    model=chosen_spec.id,
                )
                yield _sse_event(
                    "error",
                    {"detail": f"The selected provider ({chosen_spec.provider}) is not configured."},
                )
                return
            except Exception as exc:
                code, message = classify_ai_error(exc, action="research request", model=chosen_spec.id)
                _audit(
                    "ai_error",
                    f"Stream research failed (HTTP {code}) for conv #{conv_id}: \"{query_preview}\"",
                    user_id=user["id"],
                    severity="error",
                    method="POST",
                    path="/api/agent/research/stream",
                    status_code=code,
                    model=chosen_spec.id,
                    duration_ms=(time.perf_counter() - start) * 1000,
                )
                yield _sse_event("error", {"detail": message})
                return

            # Stream the synthesized answer smoothly in small word chunks
            for chunk in _chunk_text_for_stream(synthesis.get("answer", ""), words_per_chunk=3):
                yield _sse_event("token", {"text": chunk})

            saved_count = 0
            if req.save_briefs and web_results:
                yield _sse_event(
                    "status",
                    {"stage": "saving", "message": "Saving new briefs to your feed…"},
                )
                unseen = filter_unseen(web_results[:5])
                if unseen:
                    try:
                        analyzed = analyze_articles(
                            unseen, model=chosen_spec.id, api_key_override=api_key_override
                        )
                        saved_count = save_briefs(analyzed, user_id=user["id"])
                    except Exception:
                        logger.exception("Auto-save briefs during stream failed | model=%s", chosen_spec.id)
                        saved_count = 0

            record_usage(user["id"], "research", model=chosen_spec.id, used_byok=used_byok)
            response_payload = {
                "conversation_id": conv_id,
                "conversation_title": conv_title,
                "query": req.query,
                "saved_briefs": saved_count,
                "used_byok": used_byok,
                "sources": formatted_sources,
                **synthesis,
            }
            add_message(conv_id, "user", req.query)
            add_message(conv_id, "assistant", synthesis["answer"], metadata=response_payload)

            _audit(
                "research_query",
                f"Conv #{conv_id} [{req.domain_focus}] (SSE): \"{query_preview}\" ({len(web_results)} web, {saved_count} saved)",
                user_id=user["id"],
                method="POST",
                path="/api/agent/research/stream",
                status_code=200,
                model=chosen_spec.id,
                duration_ms=(time.perf_counter() - start) * 1000,
            )
            yield _sse_event("done", response_payload)
        except Exception:
            logger.exception("Unhandled error inside SSE research stream")
            yield _sse_event(
                "error",
                {"detail": "Stream interrupted unexpectedly. Please try again."},
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# --- Sources (Global Defaults + Per-User Custom Sources) ---


@app.get("/api/sources")
def get_sources(user: dict[str, Any] = Depends(get_current_user)):
    return {"items": list_sources(user_id=user["id"], enabled_only=False)}


@app.post("/api/sources")
def create_source(
    req: CreateSourceRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    if req.source_type == "rss":
        parsed = urlparse(req.value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            _audit(
                "source_rejected",
                f"Rejected invalid RSS URL for source '{req.name}'",
                user_id=user["id"],
                severity="warning",
                method="POST",
                path="/api/sources",
                status_code=400,
            )
            raise HTTPException(status_code=400, detail="RSS source must be a valid http/https URL")
    try:
        created = add_source(
            req.name, req.source_type, req.value, req.domain, user_id=user["id"]
        )
    except Exception as exc:
        code, message = safe_db_error(exc, action="adding the source")
        raise HTTPException(status_code=code, detail=message) from exc
    _audit(
        "source_added",
        f"Added {req.source_type} source '{created['name']}' [{created['domain']}]",
        user_id=user["id"],
        method="POST",
        path="/api/sources",
        status_code=200,
    )
    return created


@app.patch("/api/sources/{source_id}/toggle")
def toggle_source_enabled(
    source_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    updated = toggle_source(source_id, user["id"], is_admin=user["role"] == "admin")
    if not updated:
        raise HTTPException(status_code=404, detail="Source not found or read-only.")
    state = "enabled" if updated["enabled"] else "paused"
    _audit(
        "source_toggled",
        f"Source #{source_id} ('{updated['name']}') {state}",
        user_id=user["id"],
        method="PATCH",
        path=f"/api/sources/{source_id}/toggle",
        status_code=200,
    )
    return updated


@app.delete("/api/sources/{source_id}")
def remove_source(source_id: int, user: dict[str, Any] = Depends(get_current_user)):
    deleted = delete_source(source_id, user["id"], is_admin=user["role"] == "admin")
    if not deleted:
        raise HTTPException(status_code=404, detail="Source not found or read-only.")
    _audit(
        "source_deleted",
        f"Deleted source #{source_id}",
        user_id=user["id"],
        severity="warning",
        method="DELETE",
        path=f"/api/sources/{source_id}",
        status_code=200,
    )
    return {"deleted": True, "id": source_id}



# --- Admin Console (Strictly Admin-Only) ---


@app.get("/api/admin/overview")
def get_admin_overview(_: dict[str, Any] = Depends(require_admin)):
    return {
        **admin_get_overview(),
        "settings": _get_effective_settings_payload(),
    }


@app.get("/api/admin/users")
def get_admin_users(
    q: str | None = Query(default=None),
    role: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _: dict[str, Any] = Depends(require_admin),
):
    return {"items": admin_list_users(query=q, role=role, status=status, limit=limit)}


@app.patch("/api/admin/users/{target_user_id}")
def patch_admin_user(
    target_user_id: int,
    req: AdminUpdateUserRequest,
    admin: dict[str, Any] = Depends(require_admin),
):
    if target_user_id == admin["id"]:
        if req.is_active is False:
            raise HTTPException(status_code=400, detail="You cannot suspend your own admin account.")
        if req.role == "user":
            raise HTTPException(status_code=400, detail="You cannot demote your own admin account.")
    updated = admin_update_user(
        target_user_id,
        role=req.role,
        is_active=req.is_active,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="User not found.")
    _audit(
        "admin_user_updated",
        f"Admin updated user #{target_user_id} (role={req.role}, is_active={req.is_active})",
        user_id=admin["id"],
        severity="warning" if req.is_active is False else "info",
        method="PATCH",
        path=f"/api/admin/users/{target_user_id}",
        status_code=200,
    )
    return updated


@app.post("/api/admin/users/{target_user_id}/revoke-sessions")
def revoke_admin_user_sessions(
    target_user_id: int,
    admin: dict[str, Any] = Depends(require_admin),
):
    revoked = admin_revoke_user_sessions(target_user_id)
    _audit(
        "admin_sessions_revoked",
        f"Admin revoked {revoked} session(s) for user #{target_user_id}",
        user_id=admin["id"],
        severity="warning",
        method="POST",
        path=f"/api/admin/users/{target_user_id}/revoke-sessions",
        status_code=200,
    )
    return {"revoked": revoked, "user_id": target_user_id}


@app.delete("/api/admin/users/{target_user_id}")
def delete_admin_user(
    target_user_id: int,
    admin: dict[str, Any] = Depends(require_admin),
):
    if target_user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="You cannot delete your own admin account.")
    deleted = admin_delete_user(target_user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="User not found.")
    _audit(
        "admin_user_deleted",
        f"Admin deleted user #{target_user_id}",
        user_id=admin["id"],
        severity="warning",
        method="DELETE",
        path=f"/api/admin/users/{target_user_id}",
        status_code=200,
    )
    return {"deleted": True, "id": target_user_id}


@app.get("/api/admin/settings")
def get_admin_settings(_: dict[str, Any] = Depends(require_admin)):
    return _get_effective_settings_payload()


@app.patch("/api/admin/settings")
def patch_admin_settings(
    req: AdminUpdateSettingsRequest,
    admin: dict[str, Any] = Depends(require_admin),
):
    if req.allow_registration is not None:
        set_app_setting("allow_registration", "true" if req.allow_registration else "false")
    if req.daily_research_quota is not None:
        set_app_setting("daily_research_quota", str(req.daily_research_quota))
    if req.daily_sync_quota is not None:
        set_app_setting("daily_sync_quota", str(req.daily_sync_quota))
    if req.daily_deep_dive_quota is not None:
        set_app_setting("daily_deep_dive_quota", str(req.daily_deep_dive_quota))
    updated = _get_effective_settings_payload()
    _audit(
        "admin_settings_updated",
        f"Admin updated runtime settings: {updated}",
        user_id=admin["id"],
        method="PATCH",
        path="/api/admin/settings",
        status_code=200,
    )
    return updated


# --- Production SPA Static Serving ---
STATIC_DIR = resolve_static_dir()
if STATIC_DIR:
    assets_dir = STATIC_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        target = (STATIC_DIR / full_path).resolve()
        if (
            full_path
            and target.is_file()
            and STATIC_DIR.resolve() in target.parents
        ):
            return FileResponse(target)
        return FileResponse(STATIC_DIR / "index.html")
