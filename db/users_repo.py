from datetime import datetime
from zoneinfo import ZoneInfo
from db.connection import get_db

KST = ZoneInfo("Asia/Seoul")


async def add_approved_user(user_id: int, username: str | None, first_name: str | None) -> None:
    db = await get_db()
    now = datetime.now(KST).isoformat()
    await db.execute(
        "INSERT OR IGNORE INTO approved_users (user_id, username, first_name, approved_at) VALUES (?, ?, ?, ?)",
        (user_id, username, first_name, now),
    )
    await db.commit()


async def remove_approved_user(user_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM approved_users WHERE user_id = ?", (user_id,))
    await db.commit()


async def get_approved_user_ids() -> set[int]:
    db = await get_db()
    rows = await db.execute_fetchall("SELECT user_id FROM approved_users")
    return {row[0] for row in rows}


async def is_approved(user_id: int) -> bool:
    ids = await get_approved_user_ids()
    return user_id in ids
