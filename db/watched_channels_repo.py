from datetime import datetime
from db.connection import get_db


async def get_watched_ids() -> set[int]:
    db = await get_db()
    async with db.execute("SELECT channel_id FROM watched_channels") as cursor:
        rows = await cursor.fetchall()
    return {row["channel_id"] for row in rows}


async def get_all_watched() -> list[dict]:
    db = await get_db()
    async with db.execute("SELECT * FROM watched_channels ORDER BY added_at") as cursor:
        rows = await cursor.fetchall()
    return [dict(row) for row in rows]


async def add_watched(channel_id: int, channel_name: str) -> None:
    db = await get_db()
    await db.execute(
        "INSERT OR IGNORE INTO watched_channels (channel_id, channel_name, added_at) VALUES (?, ?, ?)",
        (channel_id, channel_name, datetime.now().isoformat()),
    )
    await db.commit()


async def remove_watched(channel_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM watched_channels WHERE channel_id = ?", (channel_id,))
    await db.commit()


async def clear_watched() -> None:
    db = await get_db()
    await db.execute("DELETE FROM watched_channels")
    await db.commit()
