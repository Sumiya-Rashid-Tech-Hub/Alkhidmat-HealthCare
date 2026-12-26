from types import SimpleNamespace

from backend.app.db.database import SessionLocal
from backend.app.db.models import ChatMessage


def test_delete_legacy_chat_history_is_scoped_to_session(client):
    db = SessionLocal()
    try:
        db.add_all([
            ChatMessage(session_id="session-old-1", role="user", content="old chat"),
            ChatMessage(session_id="session-other", role="user", content="other chat"),
        ])
        db.commit()
    finally:
        db.close()

    response = client.delete("/api/chat/history?session_id=session-old-1")

    assert response.status_code == 200
    db = SessionLocal()
    try:
        remaining = db.query(ChatMessage).all()
        assert [(message.session_id, message.content) for message in remaining] == [
            ("session-other", "other chat")
        ]
    finally:
        db.close()


def test_chat_does_not_persist_messages_even_with_legacy_session_id(client, monkeypatch):
    from backend.app.api import public

    monkeypatch.setattr(
        public,
        "run_public_query",
        lambda *args, **kwargs: SimpleNamespace(
            answer="answer",
            sources=[],
            faq_hit=False,
            centers=[],
            media={},
            unresolved=False,
            latency_ms=1,
        ),
    )

    response = client.post(
        "/api/chat",
        json={"message": "hello", "session_id": "session-old-2"},
    )

    assert response.status_code == 200
    db = SessionLocal()
    try:
        assert db.query(ChatMessage).filter_by(session_id="session-old-2").count() == 0
    finally:
        db.close()
