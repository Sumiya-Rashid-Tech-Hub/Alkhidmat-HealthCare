"""FAQ semantic cache backed by faqs.csv."""
import csv
import datetime
import threading
from pathlib import Path

import numpy as np

from ..core.config import get_settings
from .embeddings import embed_texts, embed_one

settings = get_settings()
_lock = threading.Lock()
_cache_embs: np.ndarray | None = None
_cache_rows: list[dict] = []

HEADER = ["question", "answer", "source", "status", "timestamp"]


def _norm(q: str) -> str:
    return " ".join(q.lower().strip().split())


def _ensure_file():
    p = Path(settings.faq_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        with p.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(HEADER)


def _load():
    global _cache_embs, _cache_rows
    _ensure_file()
    rows = []
    with Path(settings.faq_file).open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(r)
    _cache_rows = rows
    if rows:
        _cache_embs = embed_texts([r["question"] for r in rows])
    else:
        _cache_embs = np.zeros((0, 384), dtype="float32")


def _reload_if_needed():
    # simple: reload each call is fine for moderate sizes; keep a cheap guard
    global _cache_rows
    try:
        mtime = Path(settings.faq_file).stat().st_mtime
    except FileNotFoundError:
        mtime = 0
    if getattr(_load, "_mtime", None) != mtime:
        with _lock:
            if getattr(_load, "_mtime", None) != mtime:
                _load()
                _load._mtime = mtime


def lookup(question: str, threshold: float | None = None) -> dict | None:
    """Normalized exact match first, then embedding similarity."""
    _reload_if_needed()
    thr = threshold if threshold is not None else settings.faq_similarity_threshold
    nq = _norm(question)
    for r in _cache_rows:
        if _norm(r["question"]) == nq:
            return r
    if _cache_embs is None or len(_cache_rows) == 0:
        return None
    qv = embed_one(question)
    sims = _cache_embs @ qv  # cosine (normalized)
    i = int(np.argmax(sims))
    if float(sims[i]) >= thr:
        return _cache_rows[i]
    return None


def append(question: str, answer: str, source: str = "", status: str = "auto"):
    _ensure_file()
    ts = datetime.datetime.utcnow().isoformat()
    with _lock:
        with Path(settings.faq_file).open("a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([question, answer, source, status, ts])
        _load._mtime = None  # force reload
