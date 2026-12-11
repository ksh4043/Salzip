"""agent/llm.py 제공자 설정 테스트. 외부 API는 부르지 않는다."""

from __future__ import annotations

import pytest

from agent import llm


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "LLM_MODEL", "EMBEDDING_MODEL", "GEMINI_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_default_provider_is_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    assert llm.provider_name() == "gemini"
    assert llm.api_key_env() == "GEMINI_API_KEY"
    assert llm.api_key() == "test-gemini"
    assert llm.chat_model() == llm.PROVIDERS["gemini"].chat_model
    assert llm.embedding_model() == llm.PROVIDERS["gemini"].embedding_model


def test_openai_provider_uses_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "OpenAI")  # 대소문자 무시
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    assert llm.api_key_env() == "OPENAI_API_KEY"
    assert llm.api_key() is None  # 다른 제공자의 키를 빌려 쓰지 않는다
    assert llm.chat_model() == "gpt-4o"


def test_model_env_overrides_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "custom-chat")
    monkeypatch.setenv("EMBEDDING_MODEL", "custom-embed")
    assert llm.chat_model() == "custom-chat"
    assert llm.embedding_model() == "custom-embed"


def test_unknown_provider_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        llm.provider()


def test_make_client_uses_provider_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    client = llm.make_client()
    assert str(client.base_url).rstrip("/") == llm.PROVIDERS["gemini"].base_url.rstrip("/")
    assert client.api_key == "test-gemini"
