from datetime import datetime
from db.connection import get_db


async def get_excluded_ids() -> set[int]:
    db = await get_db()
    async with db.execute("SELECT channel_id FROM excluded_channels") as cursor:
        rows = await cursor.fetchall()
    return {row["channel_id"] for row in rows}


async def add_excluded(channel_id: int, channel_name: str) -> None:
    db = await get_db()
    await db.execute(
        """
        INSERT OR IGNORE INTO excluded_channels (channel_id, channel_name, excluded_at)
        VALUES (?, ?, ?)
        """,
        (channel_id, channel_name, datetime.now().isoformat()),
    )
    await db.commit()


async def remove_excluded(channel_id: int) -> None:
    db = await get_db()
    await db.execute(
        "DELETE FROM excluded_channels WHERE channel_id = ?",
        (channel_id,),
    )
    await db.commit()


async def get_all_excluded() -> list[dict]:
    db = await get_db()
    async with db.execute("SELECT * FROM excluded_channels ORDER BY excluded_at") as cursor:
        rows = await cursor.fetchall()
    return [dict(row) for row in rows]
