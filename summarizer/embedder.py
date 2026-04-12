from __future__ import annotations
"""OpenAI text-embedding-3-small 래퍼.

- 단일 텍스트 임베딩: embed_text()
- 배치 임베딩: embed_batch() (API 호출 최소화, 명시적 rate limit 처리)
- 텍스트 전처리: 너무 긴 메시지는 config.EMBEDDING_MAX_CHARS로 truncate

비용: $0.02 / 1M 토큰. 메시지당 ~200 토큰 → 약 0.04원/메시지.

Rate Limit (Tier 1):
- 1,000,000 TPM (tokens per minute)
- 3,000 RPM (requests per minute)
- 우리 배치 100개 × 평균 200토큰 = 20,000 토큰/배치
- 분당 50배치까지 가능 → 배치 간 약 1.2초 sleep 권장
- 큰 채널 (9000+ 메시지) 처리 시 폭주 방지 필수
"""

import asyncio
import time
from openai import OpenAI, RateLimitError, APIError
import config
from utils.logger import logger

_client: OpenAI | None = None

# Rate limit 관리: 실패 시 backoff
_RATE_LIMIT_BACKOFF_BASE = 5.0   # 첫 실패 후 5초 대기
_RATE_LIMIT_MAX_RETRIES = 5      # 최대 5번 재시도


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY가 .env에 설정되지 않았습니다 (임베딩 필수)")
        _client = OpenAI(
            api_key=config.OPENAI_API_KEY,
            timeout=60,
            max_retries=0,  # SDK 자동 retry 비활성화 (우리가 직접 관리)
        )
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

    Rate limit 명시적 처리:
    - RateLimitError 발생 시 5/10/20/40/80초 exponential backoff
    - 최대 5회 재시도 후 포기
    - SDK 자동 retry 는 비활성화 (max_retries=0)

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

    # Rate limit 명시적 retry 로직
    last_error: Exception | None = None
    for attempt in range(_RATE_LIMIT_MAX_RETRIES):
        try:
            response = await loop.run_in_executor(None, _call)
            return [item.embedding for item in response.data]
        except RateLimitError as e:
            last_error = e
            wait = _RATE_LIMIT_BACKOFF_BASE * (2 ** attempt)
            logger.warning(
                f"OpenAI rate limit (attempt {attempt + 1}/{_RATE_LIMIT_MAX_RETRIES}), "
                f"{wait:.0f}초 대기 후 재시도"
            )
            await asyncio.sleep(wait)
        except APIError as e:
            # 5xx 등 일시 오류는 짧은 대기 후 1회만 재시도
            last_error = e
            if attempt == 0:
                logger.warning(f"OpenAI API 오류 (재시도): {e}")
                await asyncio.sleep(2)
                continue
            raise

    raise RuntimeError(f"OpenAI 임베딩 {_RATE_LIMIT_MAX_RETRIES}회 재시도 모두 실패: {last_error}")
