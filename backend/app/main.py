import secrets
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agent import analyze_articles, deep_dive_brief, run_research_agent
from app.config import (
    get_access_key,
    get_allowed_origins,
    get_default_model,
    get_provider_key,
    resolve_static_dir,
)
from app.db import (
    add_message,
    add_source,
    create_conversation,
    delete_brief,
    delete_conversation,
    delete_source,
    filter_unseen,
    get_brief,
    get_conversation_with_messages,
    get_recent_messages,
    get_stats,
    init_db,
    list_audit_logs,
    list_briefs,
    list_conversations,
    list_sources,
    record_audit_log,
    save_briefs,
    toggle_bookmark,
    toggle_source,
    update_conversation,
)
from app.errors import classify_ai_error, safe_db_error
from app.logging_config import client_ip_var, get_logger, request_id_var, setup_logging
from app.models_registry import list_models, resolve_model
from app.schemas import (
    CreateSourceRequest,
    DeepDiveRequest,
    ResearchRequest,
    SyncRequest,
    UpdateConversationRequest,
)
from app.tools import fetch_all_sources, search_internet

setup_logging()
logger = get_logger("api")


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _audit(
    event_type: str,
    summary: str,
    *,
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
        request_id=request_id_var.get(),
        method=method,
        path=path,
        status_code=status_code,
        client_ip=client_ip_var.get(),
        model=model,
        duration_ms=duration_ms,
    )


def verify_access_key(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
) -> None:
    expected = get_access_key()
    if not expected:
        return
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_api_key:
        token = x_api_key.strip()
    if not token or not secrets.compare_digest(token, expected):
        logger.warning("Unauthorized API request rejected | path=%s", request.url.path)
        _audit(
            "auth_failed",
            f"Rejected unauthorized access attempt to {request.url.path}",
            severity="warning",
            method=request.method,
            path=request.url.path,
            status_code=401,
        )
        raise HTTPException(status_code=401, detail="Invalid or missing access passphrase.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    logger.info("Abiye Agent started | default_model=%s", get_default_model())
    yield
    logger.info("Abiye Agent shutting down")


app = FastAPI(title="Abiye Agent", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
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


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "model": get_default_model(),
        "gemini_configured": bool(get_provider_key("gemini")),
        "openai_configured": bool(get_provider_key("openai")),
        "deepseek_configured": bool(get_provider_key("deepseek")),
        "anthropic_configured": bool(get_provider_key("anthropic")),
        "auth_required": bool(get_access_key()),
    }


@app.get("/api/models", dependencies=[Depends(verify_access_key)])
def get_models():
    return list_models()


@app.get("/api/stats", dependencies=[Depends(verify_access_key)])
def stats():
    return get_stats()


@app.get("/api/audit-logs", dependencies=[Depends(verify_access_key)])
def get_audit_logs(
    event_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    return list_audit_logs(event_type=event_type, severity=severity, query=q, limit=limit)


@app.post("/api/sync", dependencies=[Depends(verify_access_key)])
def sync_feeds(req: SyncRequest | None = None):
    start = time.perf_counter()
    raw = fetch_all_sources()
    unseen = filter_unseen(raw)
    if not unseen:
        logger.info("Feed sync finished | fetched=%d | unseen=0", len(raw))
        _audit(
            "feed_sync",
            f"Synced feeds: {len(raw)} fetched, 0 new items",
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
            severity="warning",
            method="POST",
            path="/api/sync",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    try:
        analyzed = analyze_articles(unseen, model=spec.id)
    except RuntimeError as exc:
        logger.warning("Sync missing configuration | model=%s | error=%s", spec.id, exc)
        _audit(
            "ai_error",
            f"Feed sync blocked: provider {spec.provider} not configured",
            severity="warning",
            method="POST",
            path="/api/sync",
            status_code=503,
            model=spec.id,
        )
        raise HTTPException(
            status_code=503,
            detail=f"The selected provider ({spec.provider}) is not configured on the server.",
        ) from exc
    except Exception as exc:
        code, message = classify_ai_error(exc, action="feed sync", model=spec.id)
        _audit(
            "ai_error",
            f"Feed sync failed with HTTP {code} ({spec.id})",
            severity="error",
            method="POST",
            path="/api/sync",
            status_code=code,
            model=spec.id,
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        raise HTTPException(status_code=code, detail=message) from exc

    saved = save_briefs(analyzed)
    duration_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "Feed sync saved | fetched=%d | analyzed=%d | new_saved=%d | model=%s",
        len(raw),
        len(unseen),
        saved,
        spec.id,
    )
    _audit(
        "feed_sync",
        f"Synced feeds: {len(raw)} fetched, {len(unseen)} analyzed, {saved} saved",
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
    }


@app.get("/api/briefs", dependencies=[Depends(verify_access_key)])
def get_briefs(
    domain: str | None = Query(default=None),
    bookmarked: bool = Query(default=False),
    q: str | None = Query(default=None),
    min_score: int = Query(default=1, ge=1, le=5),
    limit: int = Query(default=50, ge=1, le=200),
):
    return {
        "items": list_briefs(
            domain=domain,
            bookmarked_only=bookmarked,
            query=q,
            min_score=min_score,
            limit=limit,
        )
    }


@app.patch("/api/briefs/{brief_id}/bookmark", dependencies=[Depends(verify_access_key)])
def bookmark_brief(brief_id: int):
    updated = toggle_bookmark(brief_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Brief not found")
    state = "bookmarked" if updated["bookmarked"] else "unbookmarked"
    _audit(
        "brief_bookmarked",
        f"Brief #{brief_id} {state}",
        method="PATCH",
        path=f"/api/briefs/{brief_id}/bookmark",
        status_code=200,
    )
    return updated


@app.delete("/api/briefs/{brief_id}", dependencies=[Depends(verify_access_key)])
def remove_brief(brief_id: int):
    deleted = delete_brief(brief_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Brief not found")
    _audit(
        "brief_deleted",
        f"Deleted brief #{brief_id}",
        severity="warning",
        method="DELETE",
        path=f"/api/briefs/{brief_id}",
        status_code=200,
    )
    return {"deleted": True, "id": brief_id}


@app.post("/api/briefs/{brief_id}/deep-dive", dependencies=[Depends(verify_access_key)])
def analyze_brief_deep_dive(brief_id: int, req: DeepDiveRequest | None = None):
    start = time.perf_counter()
    brief = get_brief(brief_id)
    if not brief:
        raise HTTPException(status_code=404, detail="Brief not found")

    requested_model = req.model if req else None
    try:
        spec = resolve_model(requested_model)
    except ValueError:
        logger.warning("Invalid model requested for deep dive | model=%r", requested_model)
        _audit(
            "model_rejected",
            f"Rejected unsupported model for deep dive on brief #{brief_id}",
            severity="warning",
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    try:
        analysis = deep_dive_brief(brief, model=spec.id)
    except RuntimeError as exc:
        logger.warning("Deep dive missing configuration | model=%s | error=%s", spec.id, exc)
        _audit(
            "ai_error",
            f"Deep dive blocked for brief #{brief_id}: provider {spec.provider} not configured",
            severity="warning",
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=503,
            model=spec.id,
        )
        raise HTTPException(
            status_code=503,
            detail=f"The selected provider ({spec.provider}) is not configured on the server.",
        ) from exc
    except Exception as exc:
        code, message = classify_ai_error(exc, action="deep dive analysis", model=spec.id)
        _audit(
            "ai_error",
            f"Deep dive failed for brief #{brief_id} with HTTP {code}",
            severity="error",
            method="POST",
            path=f"/api/briefs/{brief_id}/deep-dive",
            status_code=code,
            model=spec.id,
            duration_ms=(time.perf_counter() - start) * 1000,
        )
        raise HTTPException(status_code=code, detail=message) from exc
    _audit(
        "deep_dive",
        f"Generated deep dive for brief #{brief_id}",
        method="POST",
        path=f"/api/briefs/{brief_id}/deep-dive",
        status_code=200,
        model=spec.id,
        duration_ms=(time.perf_counter() - start) * 1000,
    )
    return {"brief_id": brief_id, **analysis}


@app.get("/api/conversations", dependencies=[Depends(verify_access_key)])
def get_conversations():
    return {"items": list_conversations()}


@app.get("/api/conversations/{conv_id}", dependencies=[Depends(verify_access_key)])
def get_conversation(conv_id: int):
    conv = get_conversation_with_messages(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@app.patch("/api/conversations/{conv_id}", dependencies=[Depends(verify_access_key)])
def patch_conversation(conv_id: int, req: UpdateConversationRequest):
    if req.model is not None:
        try:
            resolve_model(req.model)
        except ValueError:
            logger.warning("Invalid model in conversation update | conv_id=%d | model=%r", conv_id, req.model)
            _audit(
                "model_rejected",
                f"Rejected unsupported model on conversation #{conv_id}",
                severity="warning",
                method="PATCH",
                path=f"/api/conversations/{conv_id}",
                status_code=400,
            )
            raise HTTPException(status_code=400, detail="Unsupported model selected.")
    updated = update_conversation(conv_id, title=req.title, model=req.model)
    if not updated:
        raise HTTPException(status_code=404, detail="Conversation not found")
    _audit(
        "conversation_updated",
        f"Updated conversation #{conv_id}" + (f" (model={req.model})" if req.model else ""),
        method="PATCH",
        path=f"/api/conversations/{conv_id}",
        status_code=200,
        model=req.model,
    )
    return updated


@app.delete("/api/conversations/{conv_id}", dependencies=[Depends(verify_access_key)])
def remove_conversation(conv_id: int):
    deleted = delete_conversation(conv_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found")
    _audit(
        "conversation_deleted",
        f"Deleted conversation #{conv_id}",
        severity="warning",
        method="DELETE",
        path=f"/api/conversations/{conv_id}",
        status_code=200,
    )
    return {"deleted": True, "id": conv_id}


@app.post("/api/agent/research", dependencies=[Depends(verify_access_key)])
def research_topic(req: ResearchRequest):
    start = time.perf_counter()
    try:
        chosen_spec = resolve_model(req.model)
    except ValueError:
        logger.warning("Invalid model requested for research | model=%r", req.model)
        _audit(
            "model_rejected",
            f"Rejected unsupported model for research query",
            severity="warning",
            method="POST",
            path="/api/agent/research",
            status_code=400,
        )
        raise HTTPException(status_code=400, detail="Unsupported model selected.")

    conv_id = req.conversation_id
    conv_title = ""
    history: list[dict[str, str]] = []

    if conv_id is not None:
        existing = get_conversation_with_messages(conv_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conv_title = existing["title"]
        history = get_recent_messages(conv_id, limit=6)
        update_conversation(conv_id, model=chosen_spec.id)
    else:
        created = create_conversation(req.query, req.domain_focus, model=chosen_spec.id)
        conv_id = created["id"]
        conv_title = created["title"]

    domain_hint = "general_tech" if req.domain_focus == "all" else req.domain_focus
    web_results = search_internet(req.query, domain_hint=domain_hint, max_results=10)
    local_matches = list_briefs(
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
        )
    except RuntimeError as exc:
        logger.warning("Research missing configuration | model=%s | error=%s", chosen_spec.id, exc)
        _audit(
            "ai_error",
            f"Research blocked: provider {chosen_spec.provider} not configured (conv #{conv_id})",
            severity="warning",
            method="POST",
            path="/api/agent/research",
            status_code=503,
            model=chosen_spec.id,
        )
        raise HTTPException(
            status_code=503,
            detail=f"The selected provider ({chosen_spec.provider}) is not configured on the server.",
        ) from exc
    except Exception as exc:
        code, message = classify_ai_error(exc, action="research request", model=chosen_spec.id)
        _audit(
            "ai_error",
            f"Research failed (HTTP {code}) for conv #{conv_id}: \"{query_preview}\"",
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
                analyzed = analyze_articles(unseen, model=chosen_spec.id)
                saved_count = save_briefs(analyzed)
            except Exception:
                logger.exception("Auto-save briefs during research failed | model=%s", chosen_spec.id)
                saved_count = 0

    response_payload = {
        "conversation_id": conv_id,
        "conversation_title": conv_title,
        "query": req.query,
        "saved_briefs": saved_count,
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
        method="POST",
        path="/api/agent/research",
        status_code=200,
        model=chosen_spec.id,
        duration_ms=(time.perf_counter() - start) * 1000,
    )

    return response_payload


@app.get("/api/sources", dependencies=[Depends(verify_access_key)])
def get_sources():
    return {"items": list_sources(enabled_only=False)}


@app.post("/api/sources", dependencies=[Depends(verify_access_key)])
def create_source(req: CreateSourceRequest):
    if req.source_type == "rss":
        parsed = urlparse(req.value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            _audit(
                "source_rejected",
                f"Rejected invalid RSS URL for source '{req.name}'",
                severity="warning",
                method="POST",
                path="/api/sources",
                status_code=400,
            )
            raise HTTPException(status_code=400, detail="RSS source must be a valid http/https URL")
    try:
        created = add_source(req.name, req.source_type, req.value, req.domain)
    except Exception as exc:
        code, message = safe_db_error(exc, action="adding the source")
        raise HTTPException(status_code=code, detail=message) from exc
    _audit(
        "source_added",
        f"Added {req.source_type} source '{created['name']}' [{created['domain']}]",
        method="POST",
        path="/api/sources",
        status_code=200,
    )
    return created


@app.patch("/api/sources/{source_id}/toggle", dependencies=[Depends(verify_access_key)])
def toggle_source_enabled(source_id: int):
    updated = toggle_source(source_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Source not found")
    state = "enabled" if updated["enabled"] else "paused"
    _audit(
        "source_toggled",
        f"Source #{source_id} ('{updated['name']}') {state}",
        method="PATCH",
        path=f"/api/sources/{source_id}/toggle",
        status_code=200,
    )
    return updated


@app.delete("/api/sources/{source_id}", dependencies=[Depends(verify_access_key)])
def remove_source(source_id: int):
    deleted = delete_source(source_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Source not found")
    _audit(
        "source_deleted",
        f"Deleted source #{source_id}",
        severity="warning",
        method="DELETE",
        path=f"/api/sources/{source_id}",
        status_code=200,
    )
    return {"deleted": True, "id": source_id}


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
