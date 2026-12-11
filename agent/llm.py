"""LLM·임베딩 제공자 설정 (담당 A).

에이전트와 RAG가 같은 제공자를 쓰도록 접속 정보를 한곳에 둔다.
Gemini는 OpenAI 호환 주소를 제공하므로 openai 라이브러리를 그대로 쓰고 주소·키·모델만 바꾼다.
제공자는 환경 변수 LLM_PROVIDER로 고른다 (gemini | openai).

- 기본값을 gemini로 둔 이유: 팀이 쓰던 OpenAI 키의 크레딧이 끊겨(2026-12-11) 무료 등급이 있는 Gemini로 옮겼다.
- OpenAI 설정을 남겨 둔 이유: 크레딧이 생기면 .env만 바꿔 되돌릴 수 있게 한다.
- 모델 이름은 2026-12-11에 Gemini 키로 실제 호출해 확인했다.
  gemini-3.5-flash는 도구 호출이 됐고, gemini-3.8-flash·gemini-flash-latest는 503, gemini-2.5-flash는 404였다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

DEFAULT_PROVIDER = "gemini"


@dataclass(frozen=True)
class ProviderConfig:
    """제공자별 접속 정보와 기본 모델."""

    key_env: str  # API 키를 읽을 환경 변수 이름
    base_url: str | None  # None이면 openai 라이브러리 기본 주소
    chat_model: str  # 에이전트 기본 모델 (LLM_MODEL로 덮어쓸 수 있음)
    embedding_model: str  # RAG 임베딩 모델 (EMBEDDING_MODEL로 덮어쓸 수 있음)


PROVIDERS: dict[str, ProviderConfig] = {
    # https://ai.google.dev/gemini-api/docs/openai
    "gemini": ProviderConfig(
        key_env="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        chat_model="gemini-3.5-flash",
        embedding_model="gemini-embedding-2",
    ),
    "openai": ProviderConfig(
        key_env="OPENAI_API_KEY",
        base_url=None,
        chat_model="gpt-4o",
        embedding_model="text-embedding-3-small",
    ),
}


def provider_name() -> str:
    """LLM_PROVIDER 값. 비었거나 모르는 값이면 ValueError."""
    name = (os.getenv("LLM_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER는 {', '.join(PROVIDERS)} 중 하나여야 합니다: {name}")
    return name


def provider() -> ProviderConfig:
    """지금 고른 제공자의 설정."""
    return PROVIDERS[provider_name()]


def api_key_env() -> str:
    """지금 제공자의 API 키 환경 변수 이름 (화면 안내용)."""
    return provider().key_env


def api_key() -> str | None:
    """지금 제공자의 API 키. 없으면 None."""
    return os.getenv(api_key_env()) or None


def chat_model() -> str:
    """에이전트가 쓸 모델 ID."""
    return os.getenv("LLM_MODEL") or provider().chat_model


def embedding_model() -> str:
    """RAG 임베딩 모델 ID."""
    return os.getenv("EMBEDDING_MODEL") or provider().embedding_model


def make_client() -> Any:
    """지금 제공자로 접속하는 openai 클라이언트를 만든다."""
    from openai import OpenAI  # 테스트에서는 가짜 클라이언트를 넘기므로 여기서 불러온다.

    config = provider()
    return OpenAI(api_key=api_key(), base_url=config.base_url)
