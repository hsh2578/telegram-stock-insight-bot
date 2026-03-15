from datetime import date
from telethon import TelegramClient
from db.summaries_repo import delete_summary, get_summary


async def refresh_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()
    if len(parts) < 2:
        await event.respond("사용법: /refresh 2026-03-05")
        return

    try:
        target_date = date.fromisoformat(parts[1])
    except ValueError:
        await event.respond("날짜 형식이 올바르지 않습니다. 예: /refresh 2026-03-05")
        return

    existing = await get_summary(target_date)
    if not existing:
        await event.respond(f"{target_date} 날짜의 캐시가 없습니다.")
        return

    await delete_summary(target_date)
    await event.respond(
        f"✅ {target_date} 캐시를 삭제했습니다.\n"
        f"/summary {target_date}로 다시 요약을 생성할 수 있습니다."
    )
