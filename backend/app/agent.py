from typing import Any

from app.logging_config import get_logger
from app.models_registry import resolve_model
from app.prompts import (
    DEEP_DIVE_INSTRUCTION,
    RESEARCH_INSTRUCTION,
    SYSTEM_INSTRUCTION,
    build_articles_prompt,
    build_deep_dive_prompt,
    build_research_prompt,
)
from app.providers import generate_structured_json
from app.schemas import DeepDiveAnalysis, DigestBatch, ResearchSynthesis

logger = get_logger("agent")


def analyze_articles(
    raw_items: list[dict[str, Any]],
    batch_size: int = 10,
    model: str | None = None,
    api_key_override: str | None = None,
) -> list[dict[str, Any]]:
    if not raw_items:
        return []

    spec = resolve_model(model)
    logger.info("Analyzing articles | count=%d | batch_size=%d | model=%s", len(raw_items), batch_size, spec.id)
    results: list[dict[str, Any]] = []

    for i in range(0, len(raw_items), batch_size):
        chunk = raw_items[i : i + batch_size]
        prompt = build_articles_prompt(chunk)
        batch = generate_structured_json(
            spec=spec,
            system_instruction=SYSTEM_INSTRUCTION,
            user_prompt=prompt,
            schema=DigestBatch,
            temperature=0.2,
            api_key_override=api_key_override,
        )
        results.extend(item.model_dump() for item in batch.items)

    return results


def run_research_agent(
    query: str,
    search_results: list[dict[str, Any]],
    local_briefs: list[dict[str, Any]] | None = None,
    history: list[dict[str, str]] | None = None,
    model: str | None = None,
    api_key_override: str | None = None,
) -> dict[str, Any]:
    spec = resolve_model(model)
    logger.info(
        "Running research agent | model=%s | web_results=%d | local_briefs=%d | history_turns=%d",
        spec.id,
        len(search_results),
        len(local_briefs or []),
        len(history or []),
    )
    prompt = build_research_prompt(
        query=query,
        search_results=search_results,
        local_briefs=local_briefs,
        history=history,
    )
    parsed = generate_structured_json(
        spec=spec,
        system_instruction=RESEARCH_INSTRUCTION,
        user_prompt=prompt,
        schema=ResearchSynthesis,
        temperature=0.25,
        api_key_override=api_key_override,
    )
    return {"model_used": spec.id, "model_label": spec.short_label, **parsed.model_dump()}


def deep_dive_brief(
    brief: dict[str, Any],
    model: str | None = None,
    api_key_override: str | None = None,
) -> dict[str, Any]:
    spec = resolve_model(model)
    prompt = build_deep_dive_prompt(brief)
    parsed = generate_structured_json(
        spec=spec,
        system_instruction=DEEP_DIVE_INSTRUCTION,
        user_prompt=prompt,
        schema=DeepDiveAnalysis,
        temperature=0.25,
        api_key_override=api_key_override,
    )
    return {"model_used": spec.id, "model_label": spec.short_label, **parsed.model_dump()}
