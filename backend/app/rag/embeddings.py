"""Embedding provider: OpenAI-compatible API or local sentence-transformers."""
import numpy as np
import httpx

from ..core.config import get_settings

settings = get_settings()

_local_model = None


def _get_local_model():
    global _local_model
    if _local_model is None:
        from sentence_transformers import SentenceTransformer
        _local_model = SentenceTransformer("all-MiniLM-L6-v2")
    return _local_model


def embed_texts(texts: list[str]) -> np.ndarray:
    texts = [t or " " for t in texts]
    if settings.local_embeddings or not settings.llm_api_key:
        model = _get_local_model()
        return np.asarray(model.encode(texts, normalize_embeddings=True), dtype="float32")
    # OpenAI-compatible embeddings endpoint
    resp = httpx.post(
        f"{settings.llm_base_url.rstrip('/')}/embeddings",
        headers={"Authorization": f"Bearer {settings.llm_api_key}"},
        json={"model": settings.embedding_model, "input": texts},
        timeout=60,
    )
    resp.raise_for_status()
    data = sorted(resp.json()["data"], key=lambda d: d["index"])
    return np.asarray([d["embedding"] for d in data], dtype="float32")


def embed_one(text: str) -> np.ndarray:
    return embed_texts([text])[0]
