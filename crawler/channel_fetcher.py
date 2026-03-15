from telethon import TelegramClient
from telethon.tl.types import Channel
from db.excluded_channels_repo import get_excluded_ids
from db.watched_channels_repo import get_watched_ids
from utils.logger import logger


async def get_active_channels(client: TelegramClient) -> list[dict]:
    """
    팔로우 중인 채널 반환.
    - watched_channels에 등록된 채널이 있으면 그것만 반환 (화이트리스트 모드)
    - 없으면 전체 채널에서 excluded_channels 제외 후 반환
    """
    excluded_ids = await get_excluded_ids()
    watched_ids = await get_watched_ids()
    channels = []

    async for dialog in client.iter_dialogs():
        entity = dialog.entity
        if not isinstance(entity, Channel):
            continue

        ch = {
            "id": entity.id,
            "name": dialog.name,
            "username": getattr(entity, "username", None),
            "is_megagroup": getattr(entity, "megagroup", False),
        }

        if watched_ids:
            # 화이트리스트 모드: 등록된 채널만
            if entity.id in watched_ids:
                channels.append(ch)
        else:
            # 전체 모드: 제외 채널만 빼고
            if entity.id not in excluded_ids:
                channels.append(ch)

    mode = f"화이트리스트 {len(watched_ids)}개" if watched_ids else "전체"
    logger.info(f"활성 채널 {len(channels)}개 조회 완료 ({mode} 모드)")
    return channels
