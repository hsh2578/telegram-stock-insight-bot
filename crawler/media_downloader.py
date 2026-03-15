import asyncio
import os
from datetime import date
from telethon import TelegramClient
from db.messages_repo import update_image_path
import config
from utils.logger import logger


async def download_images_for_date(
    client: TelegramClient,
    channel: dict,
    target_date: date,
    messages: list[dict],
) -> list[str]:
    """
    채널의 특정 날짜 이미지 메시지에서 최대 3장 다운로드.
    반환값: 다운로드된 이미지 경로 리스트
    """
    channel_id = channel["id"]
    date_str = target_date.isoformat()

    save_dir = os.path.join(config.IMAGES_DIR, date_str, str(channel_id))
    os.makedirs(save_dir, exist_ok=True)

    # 이미지가 있는 메시지만 필터 (텍스트 없이 이미지만 있는 것 우선)
    image_msgs = [
        m for m in messages
        if m["channel_id"] == channel_id and m["has_media"] and not m.get("image_path")
    ]

    # 채널당 최대 3장
    image_msgs = image_msgs[: config.MAX_IMAGES_PER_CHANNEL_PER_DAY]

    paths = []
    for msg in image_msgs:
        try:
            tg_msg = await client.get_messages(channel_id, ids=msg["message_id"])
            if not tg_msg or not tg_msg.photo:
                continue

            path = await client.download_media(tg_msg, file=save_dir + "/")
            if path:
                await update_image_path(channel_id, msg["message_id"], path)
                paths.append(path)
                logger.info(f"이미지 다운로드: {path}")

            await asyncio.sleep(config.IMAGE_DELAY)

        except Exception as e:
            logger.error(f"이미지 다운로드 실패 (msg_id={msg['message_id']}): {e}")

    return paths
