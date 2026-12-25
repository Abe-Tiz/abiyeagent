from dataclasses import dataclass
from typing import Any

from app.config import get_default_model, get_provider_env_name, get_provider_key


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    short_label: str
    provider: str
    tier: str
    description: str


MODEL_CATALOG: tuple[ModelSpec, ...] = (
    # --- Google Gemini ---
    ModelSpec(
        id="gemini-3.5-flash-lite",
        name="Gemini 3.5 Flash-Lite",
        short_label="Flash Lite",
        provider="gemini",
        tier="Fast",
        description="Fast, reliable default for daily research & feed sync.",
    ),
    ModelSpec(
        id="gemini-3.8-flash",
        name="Gemini 3.8 Flash",
        short_label="3.8 Flash",
        provider="gemini",
        tier="Balanced",
        description="Stronger reasoning for architecture, research & CVEs.",
    ),
    ModelSpec(
        id="gemini-4-helium",
        name="Gemini 4 Helium",
        short_label="4 Helium",
        provider="gemini",
        tier="Deep",
        description="New Gemini 4 Helium model for complex analysis.",
    ),
    ModelSpec(
        id="gemini-4-hydrogen",
        name="Gemini 4 Hydrogen",
        short_label="4 Hydrogen",
        provider="gemini",
        tier="Deep",
        description="New Gemini 4 Hydrogen model for deep synthesis.",
    ),
    ModelSpec(
        id="gemini-4-neon",
        name="Gemini 4 Neon",
        short_label="4 Neon",
        provider="gemini",
        tier="Pro",
        description="Gemini 4 Neon (requires higher quota / paid tier).",
    ),
    ModelSpec(
        id="gemini-4-carbon",
        name="Gemini 4 Carbon",
        short_label="4 Carbon",
        provider="gemini",
        tier="Pro",
        description="Gemini 4 Carbon (requires higher quota / paid tier).",
    ),
    # --- OpenAI ChatGPT ---
    ModelSpec(
        id="gpt-4o-mini",
        name="ChatGPT GPT-4o mini",
        short_label="4o mini",
        provider="openai",
        tier="Fast",
        description="Fast, affordable ChatGPT model for research & summaries.",
    ),
    ModelSpec(
        id="gpt-4o",
        name="ChatGPT GPT-4o",
        short_label="GPT-4o",
        provider="openai",
        tier="Balanced",
        description="Strong general-purpose OpenAI analysis & synthesis.",
    ),
    ModelSpec(
        id="o3-mini",
        name="ChatGPT o3-mini",
        short_label="o3-mini",
        provider="openai",
        tier="Reasoning",
        description="Focused OpenAI reasoning model for technical & CVE tasks.",
    ),
    # --- DeepSeek ---
    ModelSpec(
        id="deepseek-chat",
        name="DeepSeek V3 (Chat)",
        short_label="DeepSeek V3",
        provider="deepseek",
        tier="Balanced",
        description="Strong, cost-effective coding & technical synthesis.",
    ),
    ModelSpec(
        id="deepseek-reasoner",
        name="DeepSeek R1 (Reasoner)",
        short_label="DeepSeek R1",
        provider="deepseek",
        tier="Reasoning",
        description="Deep step-by-step reasoning for security & AI architecture.",
    ),
    # --- Anthropic Claude ---
    ModelSpec(
        id="claude-sonnet-4-5",
        name="Claude Sonnet 4.5",
        short_label="Sonnet 4.5",
        provider="anthropic",
        tier="Balanced",
        description="Best-in-class writing, coding, and security briefings.",
    ),
    ModelSpec(
        id="claude-haiku-4-5",
        name="Claude Haiku 4.5",
        short_label="Haiku 4.5",
        provider="anthropic",
        tier="Fast",
        description="Low-latency Claude model for quick briefings.",
    ),
)

_MODEL_MAP: dict[str, ModelSpec] = {m.id: m for m in MODEL_CATALOG}


def list_models(user_byok_providers: set[str] | None = None) -> dict[str, Any]:
    default_id = get_default_model()
    byok = user_byok_providers or set()
    items: list[dict[str, Any]] = []
    for spec in MODEL_CATALOG:
        has_byok = spec.provider in byok
        has_server = bool(get_provider_key(spec.provider))
        key_source = "byok" if has_byok else ("server" if has_server else "none")
        items.append(
            {
                "id": spec.id,
                "name": spec.name,
                "short_label": spec.short_label,
                "provider": spec.provider,
                "tier": spec.tier,
                "description": spec.description,
                "configured": has_byok or has_server,
                "key_source": key_source,
                "env_var": get_provider_env_name(spec.provider),
                "is_default": spec.id == default_id,
            }
        )

    # Include custom GEMINI_MODEL env override if it isn't already in catalog
    if default_id not in _MODEL_MAP:
        has_byok = "gemini" in byok
        has_server = bool(get_provider_key("gemini"))
        key_source = "byok" if has_byok else ("server" if has_server else "none")
        items.insert(
            0,
            {
                "id": default_id,
                "name": default_id,
                "short_label": default_id,
                "provider": "gemini",
                "tier": "Custom",
                "description": "Custom default model configured via GEMINI_MODEL.",
                "configured": has_byok or has_server,
                "key_source": key_source,
                "env_var": "GEMINI_API_KEY",
                "is_default": True,
            },
        )

    return {"default_model": default_id, "items": items}


def resolve_model(model_id: str | None = None) -> ModelSpec:
    requested = (model_id or "").strip() or get_default_model()
    if requested in _MODEL_MAP:
        return _MODEL_MAP[requested]
    if requested.startswith("gemini-"):
        return ModelSpec(
            id=requested,
            name=requested,
            short_label=requested,
            provider="gemini",
            tier="Custom",
            description="Custom Gemini model ID.",
        )
    if requested.startswith("deepseek-"):
        return ModelSpec(
            id=requested,
            name=requested,
            short_label=requested,
            provider="deepseek",
            tier="Custom",
            description="Custom DeepSeek model ID.",
        )
    raise ValueError(f"Unsupported model: {requested}")
