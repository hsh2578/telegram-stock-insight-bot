"""OpenAI text-embedding-3-small 래퍼.

- 단일 텍스트 임베딩: embed_text()
- 배치 임베딩: embed_batch() (API 호출 최소화, 에러 재시도)
- 텍스트 전처리: 너무 긴 메시지는 config.EMBEDDING_MAX_CHARS로 truncate

비용: $0.02 / 1M 토큰. 메시지당 ~200 토큰 → 약 0.04원/메시지.
"""

import asyncio
from openai import OpenAI
import config
from utils.logger import logger

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY가 .env에 설정되지 않았습니다 (임베딩 필수)")
        _client = OpenAI(api_key=config.OPENAI_API_KEY, timeout=60)
    return _client


def _truncate(text: str) -> str:
    """임베딩 전 텍스트 truncate (너무 긴 메시지 방지)."""
    if len(text) <= config.EMBEDDING_MAX_CHARS:
        return text
    return text[: config.EMBEDDING_MAX_CHARS]


async def embed_text(text: str) -> list[float]:
    """단일 텍스트 임베딩. 실패 시 예외 발생."""
    if not text or not text.strip():
        raise ValueError("빈 텍스트는 임베딩할 수 없음")

    client = _get_client()
    truncated = _truncate(text)

    def _call():
        return client.embeddings.create(
            model=config.EMBEDDING_MODEL,
            input=truncated,
        )

    loop = asyncio.get_event_loop()
    response = await loop.run_in_executor(None, _call)
    return response.data[0].embedding


async def embed_batch(texts: list[str]) -> list[list[float]]:
    """배치 임베딩. OpenAI API는 한 호출에 여러 input 지원.

    주의: 빈 문자열은 input에 넣으면 400 에러 발생. 호출 전에 필터링 필요.
    """
    if not texts:
        return []

    client = _get_client()
    inputs = [_truncate(t) for t in texts]

    # 빈 input 검증
    for i, t in enumerate(inputs):
        if not t or not t.strip():
            raise ValueError(f"inputs[{i}]가 빈 문자열 (배치 임베딩 불가)")

    def _call():
        return client.embeddings.create(
            model=config.EMBEDDING_MODEL,
            input=inputs,
        )

    loop = asyncio.get_event_loop()
    response = await loop.run_in_executor(None, _call)
    # OpenAI는 요청 순서대로 응답 보장
    return [item.embedding for item in response.data]
