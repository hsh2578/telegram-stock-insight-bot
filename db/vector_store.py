from __future__ import annotations

"""ChromaDB 로컬 벡터 저장소 래퍼.

컬렉션: telegram_messages
- id 형식: f"{channel_id}_{message_id}"  (중복 방지)
- embedding: OpenAI text-embedding-3-small (1536 dim)
- metadata: channel_id, channel_name, date, timestamp, message_id
- document: 메시지 본문 텍스트

ChromaDB는 동기 클라이언트만 있으므로 executor로 래핑.
"""

import os
import math
import asyncio
from datetime import date, timedelta
from typing import Iterable
import chromadb
from chromadb.config import Settings
import config
from utils.logger import logger

_client: chromadb.PersistentClient | None = None
_collection = None  # chromadb.Collection

COLLECTION_NAME = "telegram_messages"


def _make_id(channel_id: int, message_id: int) -> str:
    return f"{channel_id}_{message_id}"


def _date_to_int(date_str: str) -> int:
    """'YYYY-MM-DD' → YYYYMMDD 정수 (ChromaDB 숫자 연산자용)."""
    if not date_str:
        return 0
    try:
        return int(date_str.replace("-", ""))
    except ValueError:
        return 0


def _ensure_client() -> None:
    """ChromaDB 클라이언트와 컬렉션 초기화 (동기)."""
    global _client, _collection
    if _client is not None and _collection is not None:
        return

    os.makedirs(config.CHROMA_PATH, exist_ok=True)
    _client = chromadb.PersistentClient(
        path=config.CHROMA_PATH,
        settings=Settings(
            anonymized_telemetry=False,
            allow_reset=False,
        ),
    )
    # 컬렉션은 get_or_create로 멱등 생성. embedding_function=None → 외부에서 벡터 주입.
    _collection = _client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},  # 코사인 유사도
    )
    logger.info(
        f"ChromaDB 초기화 완료: {config.CHROMA_PATH}, "
        f"collection={COLLECTION_NAME}, count={_collection.count()}"
    )


async def init_vector_store() -> None:
    """비동기 초기화 (main.py에서 호출)."""
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _ensure_client)


async def upsert_messages(
    records: list[dict],
    embeddings: list[list[float]],
) -> int:
    """배치 upsert.

    Args:
        records: 각 항목은 dict로 다음 키를 가져야 함:
                 channel_id, channel_name, message_id, date, timestamp, text
        embeddings: records와 같은 순서의 벡터 리스트

    Returns:
        저장된 레코드 수
    """
    if not records:
        return 0
    if len(records) != len(embeddings):
        raise ValueError(f"records({len(records)}) != embeddings({len(embeddings)})")

    _ensure_client()

    ids = [_make_id(r["channel_id"], r["message_id"]) for r in records]
    documents = [r.get("text") or "" for r in records]
    metadatas = []
    for r in records:
        date_str = str(r.get("date") or "")
        md = {
            "channel_id": int(r["channel_id"]),
            "channel_name": str(r.get("channel_name") or ""),
            "message_id": int(r["message_id"]),
            "date": date_str,
            "date_int": _date_to_int(date_str),  # YYYYMMDD 정수 (범위 쿼리용)
        }
        # timestamp는 None 가능 (레거시 데이터)
        ts = r.get("timestamp")
        if ts:
            md["timestamp"] = str(ts)
        metadatas.append(md)

    def _call():
        _collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )
        return len(ids)

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _call)


def _age_penalty(age_days: float, half_life: float, max_weight: float) -> float:
    """나이 기반 페널티 계산.

    공식: penalty = max_weight × (1 - exp(-age_days / half_life))

    - age_days=0 (오늘): 페널티 0
    - age_days=half_life: 페널티 63% of max (1 - 1/e)
    - age_days=2×half_life: 페널티 86% of max
    - age_days=∞: 페널티 100% of max
    """
    if age_days <= 0 or half_life <= 0 or max_weight <= 0:
        return 0.0
    return max_weight * (1.0 - math.exp(-age_days / half_life))


async def search_messages(
    query_embedding: list[float],
    top_k: int,
    start_date: date | None = None,
    end_date: date | None = None,
    excluded_channel_ids: set[int] | None = None,
    reference_date: date | None = None,
    age_half_life_days: float = 0.0,
    age_penalty_weight: float = 0.0,
    candidate_mult: int = 2,
) -> list[dict]:
    """벡터 유사도 검색 + 선택적 시간 감쇠 재랭킹.

    Args:
        query_embedding: 검색 쿼리 벡터
        top_k: 최종 반환할 결과 수
        start_date, end_date: 날짜 필터 (포함)
        excluded_channel_ids: 제외할 채널 ID 집합
        reference_date: 시간 감쇠 기준일 (보통 오늘). None이면 재랭킹 안 함
        age_half_life_days: 반감기 (일). 0 이하면 재랭킹 안 함
        age_penalty_weight: 최대 페널티 가중치 (거리 스케일, 0~1 권장)
        candidate_mult: 재랭킹 후보 풀 배수 (top_k × candidate_mult 만큼 fetch)

    Returns:
        dict 리스트: [{id, score, raw_score, age_days, text, channel_id, channel_name,
                    message_id, date, timestamp}]
        score는 재랭킹 후 최종 점수(낮을수록 유사). raw_score는 페널티 적용 전 원점수.
    """
    _ensure_client()

    # 메타데이터 필터 구성 (ChromaDB는 $gte/$lte에 int/float만 허용 → date_int 사용)
    where_conditions: list[dict] = []
    if start_date is not None:
        where_conditions.append({"date_int": {"$gte": _date_to_int(start_date.isoformat())}})
    if end_date is not None:
        where_conditions.append({"date_int": {"$lte": _date_to_int(end_date.isoformat())}})
    if excluded_channel_ids:
        where_conditions.append({"channel_id": {"$nin": list(excluded_channel_ids)}})

    where: dict | None = None
    if len(where_conditions) == 1:
        where = where_conditions[0]
    elif len(where_conditions) > 1:
        where = {"$and": where_conditions}

    # 재랭킹을 위해 후보를 넉넉히 가져옴 (top_k × candidate_mult)
    do_rerank = (
        reference_date is not None
        and age_half_life_days > 0
        and age_penalty_weight > 0
    )
    n_results = max(top_k * candidate_mult, top_k) if do_rerank else max(top_k * 2, top_k)

    def _call():
        return _collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _call)

    candidates: list[dict] = []
    ids_batch = result.get("ids", [[]])[0]
    docs_batch = result.get("documents", [[]])[0]
    metas_batch = result.get("metadatas", [[]])[0]
    dists_batch = result.get("distances", [[]])[0]

    for i, rid in enumerate(ids_batch):
        meta = metas_batch[i] if i < len(metas_batch) else {}
        raw = dists_batch[i] if i < len(dists_batch) else None
        candidates.append({
            "id": rid,
            "score": raw,         # 재랭킹 시 덮어씀
            "raw_score": raw,     # 페널티 적용 전 원 거리
            "age_days": None,     # 재랭킹 시 채움
            "text": docs_batch[i] if i < len(docs_batch) else "",
            "channel_id": meta.get("channel_id"),
            "channel_name": meta.get("channel_name"),
            "message_id": meta.get("message_id"),
            "date": meta.get("date"),
            "timestamp": meta.get("timestamp"),
        })

    # 시간 감쇠 재랭킹
    if do_rerank:
        for r in candidates:
            date_str = r.get("date")
            if not date_str or r.get("raw_score") is None:
                continue
            try:
                msg_date = date.fromisoformat(date_str)
                age = (reference_date - msg_date).days
                if age < 0:
                    age = 0
                penalty = _age_penalty(
                    age_days=age,
                    half_life=age_half_life_days,
                    max_weight=age_penalty_weight,
                )
                r["age_days"] = age
                r["score"] = r["raw_score"] + penalty
            except (ValueError, TypeError):
                # 날짜 파싱 실패 시 원점수 유지
                continue

        # 최종 점수 기준 재정렬
        candidates.sort(key=lambda r: (r.get("score") is None, r.get("score") or float("inf")))

    # 상위 top_k만 반환
    return candidates[:top_k]


async def get_existing_ids() -> set[str]:
    """컬렉션에 이미 저장된 id 전체 반환 (incremental backfill 용)."""
    _ensure_client()

    def _call():
        # ChromaDB는 .get() 으로 전체 조회 가능 (id만 필요)
        result = _collection.get(include=[])
        return set(result.get("ids", []))

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _call)


async def count_messages() -> int:
    """컬렉션 내 레코드 수."""
    _ensure_client()

    def _call():
        return _collection.count()

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _call)
