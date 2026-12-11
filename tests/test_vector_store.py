"""rag/vector_store.py 임베딩 연결과 색인 생성 테스트. 외부 API는 부르지 않는다."""

from __future__ import annotations

import httpx
import pytest
from langchain_core.documents import Document
from openai import RateLimitError

from agent import llm
from rag import vector_store


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "LLM_MODEL", "EMBEDDING_MODEL", "GEMINI_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(vector_store, "load_dotenv", lambda *args, **kwargs: None)  # 실제 .env를 읽지 않는다


def test_collection_name_differs_by_embedding_model() -> None:
    gemini = vector_store.collection_name("gemini-embedding-2")
    openai = vector_store.collection_name("text-embedding-3-small")
    assert gemini != openai
    assert gemini.startswith(vector_store.COLLECTION_PREFIX)
    assert vector_store.collection_name("models/x:y") == f"{vector_store.COLLECTION_PREFIX}_models_x_y"


def test_vector_store_requires_provider_key(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        vector_store.get_vector_store()


def test_vector_store_embeddings_use_provider(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(vector_store, "CHROMA_DIR", tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    store = vector_store.get_vector_store()
    embeddings = store.embeddings
    assert embeddings.model == "gemini-embedding-2"
    assert embeddings.openai_api_base == llm.PROVIDERS["gemini"].base_url
    assert embeddings.check_embedding_ctx_length is False
    assert store._collection.name == vector_store.collection_name("gemini-embedding-2")


def _rate_limit_error() -> RateLimitError:
    request = httpx.Request("POST", "https://example.invalid/embeddings")
    return RateLimitError("한도 초과", response=httpx.Response(429, request=request), body=None)


class FlakyStore:
    """첫 add_documents에서 한도 초과를 내고 그다음부터 저장하는 가짜 저장소."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.ids: list[str] = []

    def get(self, include: list[str]) -> dict[str, list[str]]:
        return {"ids": list(self.ids)}

    def add_documents(self, documents: list[Document], ids: list[str]) -> None:
        if self.failures:
            self.failures -= 1
            raise _rate_limit_error()
        self.ids.extend(ids)

    def delete(self, ids: list[str]) -> None:
        self.ids = [i for i in self.ids if i not in ids]


def _patch_build(monkeypatch: pytest.MonkeyPatch, store: FlakyStore) -> list[float]:
    docs = [Document(page_content=f"조문 {n}", metadata={"source": "가상.pdf", "page": n}) for n in range(3)]
    sleeps: list[float] = []
    monkeypatch.setattr(vector_store, "build_chunks", lambda: docs)
    monkeypatch.setattr(vector_store, "get_vector_store", lambda: store)
    monkeypatch.setattr(vector_store.time, "sleep", sleeps.append)
    return sleeps


def test_build_waits_and_retries_on_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FlakyStore(failures=1)
    sleeps = _patch_build(monkeypatch, store)
    vector_store.build_vector_store()
    assert len(store.ids) == 3
    assert sleeps == [vector_store.RATE_LIMIT_WAIT_SEC]


def test_build_gives_up_after_max_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FlakyStore(failures=vector_store.RATE_LIMIT_MAX_RETRIES + 1)
    sleeps = _patch_build(monkeypatch, store)
    with pytest.raises(RateLimitError):
        vector_store.build_vector_store()
    assert len(sleeps) == vector_store.RATE_LIMIT_MAX_RETRIES
