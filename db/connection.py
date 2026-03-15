import os
import aiosqlite
from utils.logger import logger

_conn: aiosqlite.Connection | None = None


async def get_db() -> aiosqlite.Connection:
    global _conn
    if _conn is None:
        raise RuntimeError("DB가 초기화되지 않았습니다. init_db()를 먼저 호출하세요.")
    return _conn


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
    logger.info(f"DB 초기화 완료: {db_path}")


async def close_db() -> None:
    global _conn
    if _conn:
        await _conn.close()
        _conn = None
