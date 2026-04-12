from __future__ import annotations
import os
import aiosqlite
from utils.logger import logger

_conn: aiosqlite.Connection | None = None


async def get_db() -> aiosqlite.Connection:
    global _conn
    if _conn is None:
        raise RuntimeError("DB가 초기화되지 않았습니다. init_db()를 먼저 호출하세요.")
    return _conn


async def _migrate(conn: aiosqlite.Connection) -> None:
    """기존 DB에 신규 컬럼이 없으면 ALTER TABLE로 추가 (additive only)."""
    async with conn.execute("PRAGMA table_info(messages)") as cursor:
        rows = await cursor.fetchall()
    columns = {row[1] for row in rows}

    if "timestamp" not in columns:
        await conn.execute("ALTER TABLE messages ADD COLUMN timestamp TEXT")
        await conn.commit()
        logger.info("마이그레이션: messages.timestamp 컬럼 추가")

    # 타임스탬프 인덱스는 항상 보장 (신규/기존 DB 모두)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_messages_timestamp ON messages(timestamp)"
    )
    await conn.commit()


async def init_db(db_path: str) -> None:
    global _conn
    os.makedirs(os.path.dirname(db_path), exist_ok=True)

    _conn = await aiosqlite.connect(db_path)
    _conn.row_factory = aiosqlite.Row

    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(schema_path, encoding="utf-8") as f:
        schema = f.read()
    await _conn.executescript(schema)
    await _conn.commit()

    # 기존 DB 마이그레이션 (신규 컬럼 추가)
    await _migrate(_conn)

    logger.info(f"DB 초기화 완료: {db_path}")


async def close_db() -> None:
    global _conn
    if _conn:
        await _conn.close()
        _conn = None
