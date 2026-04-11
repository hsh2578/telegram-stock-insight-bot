"""기존 SQLite messages 테이블의 전체 메시지를 ChromaDB에 임베딩·인덱싱.

사용법:
    python scripts/backfill_embeddings.py

특징:
- 중단 재개: 이미 ChromaDB에 있는 id는 스킵
- 배치 처리: config.EMBEDDING_BATCH_SIZE (기본 100) 단위로 OpenAI API 호출
- 진행도 출력: 100개마다 로그
- 텍스트 없는 메시지(이미지 전용) 제외

비용 추정: 15,601 메시지 × 200 토큰 ≈ 3.1M 토큰 × $0.02/1M = $0.062 (~87원)
"""

import asyncio
import sys
from pathlib import Path

# 프로젝트 루트를 import path에 추가
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from db.connection import init_db, close_db, get_db
from db.vector_store import init_vector_store, upsert_messages, get_existing_ids, count_messages
from summarizer.embedder import embed_batch
import config
from utils.logger import logger


async def backfill() -> None:
    await init_db(config.DB_PATH)
    await init_vector_store()

    initial_count = await count_messages()
    logger.info(f"현재 ChromaDB 레코드 수: {initial_count}")

    # 이미 인덱싱된 id 집합
    existing_ids = await get_existing_ids()
    logger.info(f"이미 인덱싱된 id 수: {len(existing_ids)}")

    # SQLite에서 텍스트 있는 메시지만 읽기
    db = await get_db()
    async with db.execute(
        """
        SELECT channel_id, channel_name, message_id, date, timestamp, text
        FROM messages
        WHERE text IS NOT NULL AND text != ''
        ORDER BY date, channel_id, message_id
        """
    ) as cursor:
        rows = await cursor.fetchall()

    all_records = [dict(row) for row in rows]
    logger.info(f"SQLite 텍스트 있는 메시지: {len(all_records)}개")

    # 미인덱싱 레코드만 필터
    pending: list[dict] = []
    for r in all_records:
        rid = f"{r['channel_id']}_{r['message_id']}"
        if rid not in existing_ids:
            pending.append(r)

    logger.info(f"미인덱싱 대기 중: {len(pending)}개")

    if not pending:
        logger.info("모든 메시지가 이미 인덱싱됨. 종료.")
        await close_db()
        return

    batch_size = config.EMBEDDING_BATCH_SIZE
    total = len(pending)
    indexed_so_far = 0
    failed_batches = 0

    logger.info(
        f"백필 시작: 총 {total}개, 배치 크기 {batch_size}, "
        f"예상 배치 수 {(total + batch_size - 1) // batch_size}"
    )

    for i in range(0, total, batch_size):
        batch = pending[i : i + batch_size]
        texts = [r["text"] for r in batch]

        try:
            embeddings = await embed_batch(texts)
            upserted = await upsert_messages(batch, embeddings)
            indexed_so_far += upserted

            if (i // batch_size + 1) % 5 == 0 or i + batch_size >= total:
                progress_pct = (indexed_so_far / total) * 100
                logger.info(
                    f"진행도: {indexed_so_far}/{total} ({progress_pct:.1f}%), "
                    f"실패 배치 {failed_batches}"
                )

        except Exception as e:
            failed_batches += 1
            logger.error(f"배치 {i // batch_size + 1} 실패: {e}")
            # 진행 계속
            await asyncio.sleep(2)

    final_count = await count_messages()
    logger.info(
        f"백필 완료: 인덱싱된 {indexed_so_far}개, 실패 배치 {failed_batches}, "
        f"최종 ChromaDB 레코드 {final_count}"
    )

    await close_db()


if __name__ == "__main__":
    asyncio.run(backfill())
