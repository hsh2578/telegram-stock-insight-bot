from datetime import date
from db.connection import get_db


async def insert_message(
    channel_id: int,
    channel_name: str,
    message_id: int,
    msg_date: str,
    text: str | None,
    has_media: bool,
    image_path: str | None = None,
) -> None:
    db = await get_db()
    await db.execute(
        """
        INSERT OR IGNORE INTO messages
            (channel_id, channel_name, message_id, date, text, has_media, image_path)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (channel_id, channel_name, message_id, msg_date, text, int(has_media), image_path),
    )
    await db.commit()


async def update_image_path(channel_id: int, message_id: int, image_path: str) -> None:
    db = await get_db()
    await db.execute(
        "UPDATE messages SET image_path = ? WHERE channel_id = ? AND message_id = ?",
        (image_path, channel_id, message_id),
    )
    await db.commit()


async def get_messages_by_date(target_date: date, excluded_channel_ids: set[int]) -> list[dict]:
    db = await get_db()
    date_str = target_date.isoformat()
    async with db.execute(
        "SELECT * FROM messages WHERE date = ? ORDER BY channel_id, message_id",
        (date_str,),
    ) as cursor:
        rows = await cursor.fetchall()

    return [
        dict(row)
        for row in rows
        if row["channel_id"] not in excluded_channel_ids
    ]


async def get_messages_by_date_range(
    start_date: date, end_date: date, excluded_channel_ids: set[int]
) -> list[dict]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM messages WHERE date >= ? AND date <= ? ORDER BY date, channel_id, message_id",
        (start_date.isoformat(), end_date.isoformat()),
    ) as cursor:
        rows = await cursor.fetchall()

    return [
        dict(row)
        for row in rows
        if row["channel_id"] not in excluded_channel_ids
    ]


async def get_existing_message_ids(channel_id: int, date_str: str) -> set[int]:
    db = await get_db()
    async with db.execute(
        "SELECT message_id FROM messages WHERE channel_id = ? AND date = ?",
        (channel_id, date_str),
    ) as cursor:
        rows = await cursor.fetchall()
    return {row["message_id"] for row in rows}


async def search_messages_by_keyword(keyword: str, days: int = 7) -> list[dict]:
    """키워드가 포함된 최근 N일치 메시지 검색"""
    from datetime import date, timedelta
    start_date = (date.today() - timedelta(days=days - 1)).isoformat()
    db = await get_db()
    async with db.execute(
        "SELECT * FROM messages WHERE date >= ? AND text LIKE ? ORDER BY date, channel_id, message_id",
        (start_date, f"%{keyword}%"),
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(row) for row in rows]


async def get_latest_message_id(channel_id: int) -> int | None:
    """채널의 가장 최근 수집된 메시지 ID (증분 수집용)"""
    db = await get_db()
    async with db.execute(
        "SELECT MAX(message_id) as max_id FROM messages WHERE channel_id = ?",
        (channel_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return row["max_id"] if row and row["max_id"] else None
