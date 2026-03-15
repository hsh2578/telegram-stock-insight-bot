from telethon import TelegramClient
from crawler.channel_fetcher import get_active_channels
from db.excluded_channels_repo import (
    get_all_excluded,
    add_excluded,
    remove_excluded,
)


async def channels_handler(client: TelegramClient, event) -> None:
    await event.respond("채널 목록 조회 중...")

    channels = await get_active_channels(client)
    excluded = await get_all_excluded()
    excluded_ids = {e["channel_id"] for e in excluded}

    if not channels:
        await event.respond("팔로우 중인 채널이 없습니다.")
        return

    lines = [f"📋 팔로우 채널 ({len(channels)}개)\n"]
    for ch in channels:
        tag = " [제외됨]" if ch["id"] in excluded_ids else ""
        kind = "슈퍼그룹" if ch["is_megagroup"] else "채널"
        username = f" @{ch['username']}" if ch["username"] else ""
        lines.append(f"• {ch['name']}{username} ({kind}){tag}")

    if excluded:
        lines.append(f"\n🚫 제외 목록 ({len(excluded)}개)")
        for e in excluded:
            lines.append(f"• {e['channel_name']}")

    await event.respond("\n".join(lines))


async def exclude_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()
    if len(parts) < 2:
        await event.respond("사용법: /exclude @채널이름 또는 채널ID")
        return

    target = parts[1].lstrip("@")
    channels = await get_active_channels(client)

    matched = next(
        (ch for ch in channels if ch["username"] == target or str(ch["id"]) == target),
        None,
    )

    if not matched:
        await event.respond(f"채널을 찾을 수 없습니다: {target}")
        return

    await add_excluded(matched["id"], matched["name"])
    await event.respond(f"✅ '{matched['name']}' 채널을 제외 목록에 추가했습니다.")


async def include_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()
    if len(parts) < 2:
        await event.respond("사용법: /include @채널이름 또는 채널ID")
        return

    target = parts[1].lstrip("@")
    excluded = await get_all_excluded()

    matched = next(
        (e for e in excluded if str(e["channel_id"]) == target),
        None,
    )

    if not matched:
        await event.respond(f"제외 목록에서 찾을 수 없습니다: {target}")
        return

    await remove_excluded(matched["channel_id"])
    await event.respond(f"✅ '{matched['channel_name']}' 채널을 제외 목록에서 제거했습니다.")
