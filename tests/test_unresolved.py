from types import SimpleNamespace

from backend.app.db import models
from backend.app.db.database import SessionLocal
from backend.app.rag import pipeline


def test_abstention_with_retrieved_context_is_unresolved_without_sources(client, monkeypatch):
    question = "how many campuses are there"
    fallback = "I’m sorry, I don’t have that information right now. Please contact Al-Khidmat directly."
    chunk = SimpleNamespace(source="health-programs.md", text="Some unrelated health information.")

    monkeypatch.setattr(pipeline.faqs, "lookup", lambda question: None)
    monkeypatch.setattr(
        pipeline,
        "get_vector_store",
        lambda: SimpleNamespace(
            smart_search=lambda *args, **kwargs: [{"chunk": chunk, "score": 0.9}]
        ),
    )
    monkeypatch.setattr(pipeline, "chat", lambda *args, **kwargs: fallback)

    db = SessionLocal()
    try:
        result = pipeline.run_public_query(question, db)
        log = db.query(models.QueryLog).filter_by(question=question).one()
        unresolved = db.query(models.UnresolvedQuery).filter_by(
            question=question, status="open",
        ).one()
    finally:
        db.close()

    assert result.unresolved is True
    assert result.sources == []
    assert result.rag_scores == {}
    assert log.resolved is False
    assert log.source_files is None
    assert unresolved.question == question


def test_repair_legacy_abstentions_and_show_them_as_unresolved(client, admin_token):
    question = "legacy campus count question"
    fallback = "I’m sorry, I don’t have that information right now. Please contact Al-Khidmat directly."
    db = SessionLocal()
    try:
        log = models.QueryLog(
            question=question,
            answer=fallback,
            source_files="health-programs.md,page-programs-health-services.md",
            resolved=True,
            rag_scores="{'groundedness': 0.9}",
        )
        db.add(log)
        db.commit()
        log_id = log.id

        assert pipeline.repair_legacy_unresolved_queries(db) == 1
        assert pipeline.repair_legacy_unresolved_queries(db) == 0
    finally:
        db.close()

    headers = {"Authorization": f"Bearer {admin_token}"}
    history = client.get("/api/admin/queries?limit=100", headers=headers)
    unresolved = client.get("/api/admin/unresolved", headers=headers)
    row = next(item for item in history.json()["queries"] if item["id"] == log_id)

    assert row["resolved"] is False
    assert row["sources"] == []
    assert row["faq_hit"] is False
    assert question in [item["question"] for item in unresolved.json()["unresolved"]]
