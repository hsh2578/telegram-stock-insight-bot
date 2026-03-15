from telethon import TelegramClient
from crawler.channel_fetcher import get_active_channels
from db.watched_channels_repo import (
    get_all_watched, add_watched, remove_watched, clear_watched, get_watched_ids
)


async def watch_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()
    if len(parts) < 2:
        await event.respond(
            "사용법: /watch @채널이름 또는 채널ID\n"
            "등록된 채널만 수집합니다."
        )
        return

    target = parts[1].lstrip("@")

    # 전체 채널에서 검색 (watched 여부 무관)
    from db.excluded_channels_repo import get_excluded_ids
    from telethon.tl.types import Channel
    excluded_ids = await get_excluded_ids()

    all_channels = []
    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        if not isinstance(entity, Channel):
            continue
        all_channels.append({
            "id": entity.id,
            "name": dialog.name,
            "username": getattr(entity, "username", None),
            "is_megagroup": getattr(entity, "megagroup", False),
        })

    matched = next(
        (ch for ch in all_channels
         if ch["username"] == target or str(ch["id"]) == target),
        None,
    )

    if not matched:
        await event.respond(f"채널을 찾을 수 없습니다: {target}")
        return

    await add_watched(matched["id"], matched["name"])
    watched = await get_all_watched()
    await event.respond(
        f"✅ '{matched['name']}' 채널을 수집 목록에 추가했습니다.\n"
        f"현재 수집 채널: {len(watched)}개\n"
        "/watched 로 목록 확인"
    )


async def unwatch_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()
    if len(parts) < 2:
        await event.respond("사용법: /unwatch @채널이름 또는 채널ID")
        return

    target = parts[1].lstrip("@")
    watched = await get_all_watched()

    matched = next(
        (w for w in watched
         if str(w["channel_id"]) == target),
        None,
    )

    if not matched:
        await event.respond(f"수집 목록에서 찾을 수 없습니다: {target}\n채널ID로 입력해주세요. (/watched 로 확인)")
        return

    await remove_watched(matched["channel_id"])
    await event.respond(f"✅ '{matched['channel_name']}' 채널을 수집 목록에서 제거했습니다.")


async def watched_handler(client: TelegramClient, event) -> None:
    watched = await get_all_watched()

    if not watched:
        await event.respond(
            "📋 수집 채널 미지정 (전체 채널 수집 중)\n\n"
            "/watch @채널이름 으로 특정 채널만 지정할 수 있습니다."
        )
        return

    lines = [f"📋 수집 중인 채널 ({len(watched)}개)\n"]
    for w in watched:
        lines.append(f"• {w['channel_name']} (ID: {w['channel_id']})")
    lines.append("\n/unwatch [채널ID] 로 제거")
    await event.respond("\n".join(lines))


async def watchclear_handler(client: TelegramClient, event) -> None:
    await clear_watched()
    await event.respond("✅ 수집 채널 목록을 초기화했습니다. 전체 채널 수집 모드로 전환됩니다.")
