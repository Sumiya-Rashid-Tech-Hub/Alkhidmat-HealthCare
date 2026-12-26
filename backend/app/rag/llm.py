"""LLM client for OpenAI-compatible chat endpoints."""
import httpx

from ..core.config import get_settings

settings = get_settings()


def chat(messages: list[dict], model: str | None = None,
         temperature: float = 0.2, max_tokens: int = 600) -> str:
    model = model or settings.fast_model
    if not settings.llm_api_key:
        # graceful offline fallback: answer from retrieved context only
        ctx = "\n\n".join(m["content"] for m in messages
                         if m["role"] == "system" and "CONTEXT:" in m["content"])
        ctx = ctx.split("CONTEXT:", 1)[-1].strip() if ctx else ""
        return ("Based on Alkhidmat's official information:\n\n" + ctx[:1500]
                if ctx else "I don't have information on that topic yet.")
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
    except Exception:
        # never 500 the public chat because the LLM endpoint failed — degrade to context
        ctx = "\n\n".join(m["content"] for m in messages
                         if m["role"] == "system" and "CONTEXT:" in m["content"])
        ctx = ctx.split("CONTEXT:", 1)[-1].strip() if ctx else ""
        return ("Based on Alkhidmat's official information:\n\n" + ctx[:1500]
                if ctx else "I don't have information on that topic yet.")
