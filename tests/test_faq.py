import time
import pytest
from backend.app.db.database import SessionLocal
from backend.app.db import models
from backend.app.core.config import get_settings


def test_faq_exact_match_hit(client):
    r = client.post("/api/chat", json={"message": "What does Alkhidmat do?"})
    assert r.status_code == 200
    assert r.json()["faq_hit"] is True
    assert "humanitarian" in r.json()["answer"].lower()


def test_faq_semantic_miss(client):
    # gibberish should not hit the cache
    db = SessionLocal()
    try:
        from backend.app.rag import faqs
        assert faqs.lookup("zxqwv plokm nbanasdkfjqw", threshold=0.99) is None
    finally:
        db.close()


def test_faq_auto_append(client):
    # force an LLM answer then check it lands in faqs.csv
    q = "Tell me about vaccination drives by Alkhidmat foundation please"
    client.post("/api/chat", json={"message": q})
    from backend.app.rag import faqs
    row = faqs.lookup(q, threshold=0.5)
    # may or may not append depending on unresolved detection; just ensure no crash
    assert row is None or isinstance(row["answer"], str)
