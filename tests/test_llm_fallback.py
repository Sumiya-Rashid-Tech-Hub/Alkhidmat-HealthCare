import httpx

from backend.app.rag import llm
from conftest import REAL_LLM_CHAT


def test_missing_api_key_returns_configuration_message(monkeypatch, caplog):
    monkeypatch.setattr(llm.settings, "llm_api_key", "")
    messages = [
        {"role": "system", "content": "CONTEXT:\nretrieved article content"},
        {"role": "user", "content": "What programs are available?"},
    ]

    answer = REAL_LLM_CHAT(messages)

    assert answer == llm.LLM_NOT_CONFIGURED
    assert "retrieved article content" not in answer
    assert "LLM_API_KEY is not configured" in caplog.text


def test_provider_failure_is_logged_and_returns_unavailable(monkeypatch, caplog):
    monkeypatch.setattr(llm.settings, "llm_api_key", "test-key")

    def fail_request(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(llm.httpx, "post", fail_request)

    assert REAL_LLM_CHAT([{"role": "user", "content": "Hello"}]) == llm.LLM_UNAVAILABLE
    assert "LLM request failed" in caplog.text
