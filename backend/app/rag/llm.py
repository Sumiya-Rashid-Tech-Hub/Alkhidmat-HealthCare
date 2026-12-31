"""LLM client for OpenAI-compatible chat endpoints."""
import logging

import httpx

from ..core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

LLM_NOT_CONFIGURED = (
    "AI responses are not available yet because the language model is not configured. "
    "Please contact the site administrator."
)
LLM_UNAVAILABLE = "AI responses are not available right now. Please try again later."


def chat(messages: list[dict], model: str | None = None,
         temperature: float = 0.2, max_tokens: int = 600) -> str:
    model = model or settings.fast_model
    if not settings.llm_api_key:
        logger.error("LLM_API_KEY is not configured; AI responses are disabled.")
        return LLM_NOT_CONFIGURED
    try:
        resp = httpx.post(
            f"{settings.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json={
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()
    except (httpx.HTTPError, AttributeError, KeyError, IndexError, TypeError, ValueError):
        logger.exception("LLM request failed; returning an unavailable response.")
        return LLM_UNAVAILABLE
