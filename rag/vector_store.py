
"""LLM_PROVIDER(gemini | openai)의 임베딩으로 RAG 문서를 ChromaDB에 저장한다."""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from openai import RateLimitError

from agent import llm
from rag.chunking import build_chunks

logger = logging.getLogger(__name__)

# 프로젝트 설정
BASE_DIR = Path(__file__).resolve().parent.parent
CHROMA_DIR = BASE_DIR / "data" / "chroma"

# 임베딩 모델마다 벡터 공간과 차원이 달라 섞어 쓸 수 없으므로 모델 이름을 컬렉션 이름에 붙인다.
COLLECTION_PREFIX = "salzip_law_v1"
BATCH_SIZE = 50
# Gemini 무료 등급은 임베딩 요청 수를 분 단위로 제한한다(청크 1개 = 1건, 2026-12-11 확인: 분당 100건).
# 한도에 걸리면 1분 기다렸다가 같은 묶음을 다시 보낸다.
RATE_LIMIT_WAIT_SEC = 60
RATE_LIMIT_MAX_RETRIES = 5


def collection_name(model: str) -> str:
    """임베딩 모델별 Chroma 컬렉션 이름 (영문·숫자·.-_만 허용)."""
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in model)
    return f"{COLLECTION_PREFIX}_{safe}"


def get_vector_store() -> Chroma:
    """지금 제공자의 임베딩을 사용하는 로컬 ChromaDB에 연결한다."""
    load_dotenv(BASE_DIR / ".env")

    key = llm.api_key()
    if not key:
        raise ValueError(
            f"{llm.api_key_env()}가 설정되지 않았습니다. .env를 확인하세요."
        )

    model = llm.embedding_model()
    embeddings = OpenAIEmbeddings(
        model=model,
        api_key=key,
        base_url=llm.provider().base_url,
        # 기본값(True)은 텍스트를 토큰 ID로 바꿔 보내는데, Gemini 호환 주소는 문자열만 받는다.
        check_embedding_ctx_length=False,
    )

    return Chroma(
        collection_name=collection_name(model),
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )


def make_document_id(document: Document) -> str:
    """문서 출처와 내용을 기준으로 고유 ID를 생성한다."""
    metadata = document.metadata

    unique_content = "|".join(
        [
            str(metadata.get("source", "")),
            str(metadata.get("page", "")),
            str(metadata.get("page_end", "")),
            str(metadata.get("section_type", "")),
            str(metadata.get("article", "")),
            document.page_content,
        ]
    )

    return hashlib.sha256(
        unique_content.encode("utf-8")
    ).hexdigest()


def build_vector_store() -> None:
    """검색용 청크를 임베딩하여 ChromaDB에 저장한다."""
    logger.info("PDF 문서 분할 시작")

    documents = build_chunks()

    # 내용이 같은 문서는 동일한 ID 사용
    documents_by_id = {
        make_document_id(doc): doc
        for doc in documents
    }

    logger.info(
        "임베딩 대상: %d개 청크",
        len(documents_by_id),
    )

    store = get_vector_store()

    # 기존 저장 내역 확인: 중복 임베딩 방지
    existing_ids = set(
        store.get(include=[])["ids"]
    )

    new_items = [
        (doc_id, document)
        for doc_id, document in documents_by_id.items()
        if doc_id not in existing_ids
    ]

    logger.info(
        "새로 임베딩할 청크: %d개",
        len(new_items),
    )

    # API 호출량과 중복 비용을 줄이도록 나누어 저장
    for start in range(0, len(new_items), BATCH_SIZE):
        batch = new_items[start:start + BATCH_SIZE]

        for attempt in range(RATE_LIMIT_MAX_RETRIES + 1):
            try:
                store.add_documents(
                    documents=[doc for _, doc in batch],
                    ids=[doc_id for doc_id, _ in batch],
                )
                break
            except RateLimitError:
                if attempt == RATE_LIMIT_MAX_RETRIES:
                    raise
                logger.info(
                    "요청 한도 초과: %d초 기다린 뒤 다시 시도 (%d/%d)",
                    RATE_LIMIT_WAIT_SEC,
                    attempt + 1,
                    RATE_LIMIT_MAX_RETRIES,
                )
                time.sleep(RATE_LIMIT_WAIT_SEC)

        logger.info(
            "임베딩 및 저장 완료: %d/%d",
            min(start + BATCH_SIZE, len(new_items)),
            len(new_items),
        )

    # 문서 수정으로 더 이상 사용하지 않는 청크 제거
    obsolete_ids = existing_ids - set(documents_by_id)

    if obsolete_ids:
        store.delete(ids=list(obsolete_ids))
        logger.info(
            "오래된 청크 %d개 삭제",
            len(obsolete_ids),
        )

    total = len(store.get(include=[])["ids"])

    logger.info(
        "ChromaDB 구축 완료: 총 %d개 청크 저장",
        total,
    )
    logger.info("DB 위치: %s", CHROMA_DIR)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
    )

    build_vector_store()
