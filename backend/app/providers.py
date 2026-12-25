import json
import time
from typing import Any, TypeVar

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import get_provider_env_name, get_provider_key
from app.logging_config import get_logger
from app.models_registry import ModelSpec

logger = get_logger("providers")

T = TypeVar("T", bound=BaseModel)

PROVIDER_TIMEOUT = httpx.Timeout(60.0, connect=10.0)


def _require_key(provider: str, api_key_override: str | None = None) -> str:
    key = (api_key_override or "").strip() or get_provider_key(provider)
    if not key:
        env_name = get_provider_env_name(provider)
        raise RuntimeError(
            f"{env_name} is not set. Add it in Settings (BYOK) or backend/.env to use {provider} models."
        )
    return key


def _extract_json_object(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def _call_gemini(
    spec: ModelSpec,
    system_instruction: str,
    user_prompt: str,
    schema: type[T],
    temperature: float,
    api_key_override: str | None = None,
) -> T:
    api_key = _require_key("gemini", api_key_override)
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=spec.id,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=temperature,
        ),
    )
    return schema.model_validate_json(response.text)


def _call_anthropic(
    spec: ModelSpec,
    system_instruction: str,
    user_prompt: str,
    schema: type[T],
    temperature: float,
    api_key_override: str | None = None,
) -> T:
    api_key = _require_key("anthropic", api_key_override)
    json_schema = schema.model_json_schema()
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": spec.id,
        "max_tokens": 2048,
        "temperature": temperature,
        "system": (
            f"{system_instruction}\n\n"
            f"Respond ONLY with valid JSON matching this schema:\n{json.dumps(json_schema)}"
        ),
        "messages": [{"role": "user", "content": user_prompt}],
    }
    with httpx.Client(timeout=PROVIDER_TIMEOUT) as client:
        resp = client.post("https://api.anthropic.com/v1/messages", headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()

    text_blocks = [
        b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"
    ]
    cleaned = _extract_json_object("\n".join(text_blocks))
    return schema.model_validate_json(cleaned)


def _call_openai_compatible(
    *,
    provider: str,
    endpoint: str,
    spec: ModelSpec,
    system_instruction: str,
    user_prompt: str,
    schema: type[T],
    temperature: float,
    is_reasoning_model: bool = False,
    api_key_override: str | None = None,
) -> T:
    api_key = _require_key(provider, api_key_override)
    json_schema = schema.model_json_schema()
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {
        "model": spec.id,
        "messages": [
            {
                "role": "system",
                "content": (
                    f"{system_instruction}\n\n"
                    f"Respond ONLY with valid JSON matching this schema:\n{json.dumps(json_schema)}"
                ),
            },
            {"role": "user", "content": user_prompt},
        ],
    }
    # Reasoning models (e.g. o3-mini, deepseek-reasoner) often reject custom temperature/json_object
    if not is_reasoning_model:
        body["temperature"] = temperature
        body["response_format"] = {"type": "json_object"}

    with httpx.Client(timeout=PROVIDER_TIMEOUT) as client:
        resp = client.post(endpoint, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()

    content = data["choices"][0]["message"]["content"]
    cleaned = _extract_json_object(content)
    return schema.model_validate_json(cleaned)


def generate_structured_json(
    spec: ModelSpec,
    system_instruction: str,
    user_prompt: str,
    schema: type[T],
    temperature: float = 0.2,
    api_key_override: str | None = None,
) -> T:
    start = time.perf_counter()
    logger.info(
        "LLM request started | provider=%s | model=%s | schema=%s | prompt_chars=%d | byok=%s",
        spec.provider,
        spec.id,
        schema.__name__,
        len(user_prompt),
        bool(api_key_override),
    )
    if spec.provider == "gemini":
        result = _call_gemini(
            spec, system_instruction, user_prompt, schema, temperature, api_key_override
        )
    elif spec.provider == "anthropic":
        result = _call_anthropic(
            spec, system_instruction, user_prompt, schema, temperature, api_key_override
        )
    elif spec.provider == "openai":
        result = _call_openai_compatible(
            provider="openai",
            endpoint="https://api.openai.com/v1/chat/completions",
            spec=spec,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema=schema,
            temperature=temperature,
            is_reasoning_model=spec.id.startswith("o3"),
            api_key_override=api_key_override,
        )
    elif spec.provider == "deepseek":
        result = _call_openai_compatible(
            provider="deepseek",
            endpoint="https://api.deepseek.com/chat/completions",
            spec=spec,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            schema=schema,
            temperature=temperature,
            is_reasoning_model=spec.id == "deepseek-reasoner",
            api_key_override=api_key_override,
        )
    else:
        raise RuntimeError(f"Unsupported provider: {spec.provider}")

    elapsed_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "LLM request finished | provider=%s | model=%s | schema=%s | duration_ms=%.1f",
        spec.provider,
        spec.id,
        schema.__name__,
        elapsed_ms,
    )
    return result
