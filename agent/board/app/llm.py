"""LLM clients: OpenAI / Anthropic / OpenAI-compatible."""

from __future__ import annotations

from typing import Any

import httpx


async def chat_completion(settings: dict[str, Any], system: str, user: str) -> str:
    provider = (settings.get("llm_provider") or "openai").lower()
    model = settings.get("llm_model") or "gpt-4o-mini"
    api_key = settings.get("llm_api_key") or ""
    if not api_key:
        raise ValueError("LLM API key is not set. Configure it in Settings.")

    if provider == "anthropic":
        return await _anthropic(api_key, model, system, user)
    base_url = (settings.get("llm_base_url") or "").rstrip("/")
    if provider in ("openai", "openai_compatible", "compatible"):
        if not base_url:
            base_url = "https://api.openai.com/v1"
        return await _openai_compatible(base_url, api_key, model, system, user)
    raise ValueError(f"Unsupported llm_provider: {provider}")


async def _openai_compatible(base_url: str, api_key: str, model: str, system: str, user: str) -> str:
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        if r.status_code >= 400:
            raise RuntimeError(f"OpenAI-compatible API error {r.status_code}: {r.text[:500]}")
        data = r.json()
    return data["choices"][0]["message"]["content"]


async def _anthropic(api_key: str, model: str, system: str, user: str) -> str:
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 2048,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Anthropic API error {r.status_code}: {r.text[:500]}")
        data = r.json()
    parts = data.get("content") or []
    texts = [p.get("text", "") for p in parts if p.get("type") == "text"]
    return "\n".join(texts).strip()

