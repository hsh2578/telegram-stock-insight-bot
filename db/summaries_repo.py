import json
from datetime import date, datetime
from db.connection import get_db


async def get_summary(target_date: date) -> dict | None:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM summaries WHERE date = ?",
        (target_date.isoformat(),),
    ) as cursor:
        row = await cursor.fetchone()
    return dict(row) if row else None


async def save_summary(
    target_date: date,
    summary_text: str,
    model_used: str,
    channel_ids: list[int],
) -> None:
    db = await get_db()
    await db.execute(
        """
        INSERT OR REPLACE INTO summaries
            (date, summary_text, model_used, created_at, channel_ids)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            target_date.isoformat(),
            summary_text,
            model_used,
            datetime.now().isoformat(),
            json.dumps(channel_ids),
        ),
    )
    await db.commit()


async def get_summaries_by_date_range(start_date: date, end_date: date) -> list[dict]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM summaries WHERE date >= ? AND date <= ? ORDER BY date",
        (start_date.isoformat(), end_date.isoformat()),
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(row) for row in rows]


async def delete_summary(target_date: date) -> None:
    db = await get_db()
    await db.execute(
        "DELETE FROM summaries WHERE date = ?",
        (target_date.isoformat(),),
    )
    await db.commit()
