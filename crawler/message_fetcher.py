import asyncio
from datetime import date, datetime, timezone, timedelta
from telethon import TelegramClient
from telethon.errors import FloodWaitError, ChannelPrivateError
from db.messages_repo import insert_message, get_latest_message_id
import config
from utils.logger import logger

# 한국 표준시 (UTC+9) - 채널 메시지 날짜 분류 기준
KST = timezone(timedelta(hours=9))


async def fetch_channel_messages(
    client: TelegramClient,
    channel: dict,
    target_date: date,
) -> int:
    """
    채널에서 특정 날짜(KST 기준)의 메시지를 수집하여 DB에 저장.
    반환값: 새로 저장된 메시지 수
    """
    channel_id = channel["id"]
    channel_name = channel["name"]
    date_str = target_date.isoformat()

    # KST 기준 하루: 00:00 ~ 23:59 KST → UTC로 변환
    start_dt = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=KST)
    end_dt = datetime.combine(target_date, datetime.max.time()).replace(tzinfo=KST)

    saved = 0
    try:
        async for message in client.iter_messages(
            channel_id,
            offset_date=end_dt,
            reverse=False,
        ):
            msg_dt = message.date.replace(tzinfo=timezone.utc)
            if msg_dt < start_dt:
                break
            if msg_dt > end_dt:
                continue

            # KST 기준 날짜로 저장
            msg_date_str = msg_dt.astimezone(KST).strftime("%Y-%m-%d")

            text = message.text or ""
            has_media = message.photo is not None

            await insert_message(
                channel_id=channel_id,
                channel_name=channel_name,
                message_id=message.id,
                msg_date=msg_date_str,
                text=text if text else None,
                has_media=has_media,
            )
            saved += 1

    except FloodWaitError as e:
        logger.warning(f"FloodWait {e.seconds}초 대기 중... (채널: {channel_name})")
        await asyncio.sleep(e.seconds)
    except ChannelPrivateError:
        logger.warning(f"비공개 채널 접근 불가: {channel_name}")
    except Exception as e:
        logger.error(f"채널 {channel_name} 수집 오류: {e}")

    return saved


async def fetch_channels_incremental(
    client: TelegramClient,
    channels: list[dict],
) -> int:
    """
    스케줄러용: 각 채널에서 마지막 수집 이후 새 메시지만 수집
    반환값: 전체 새 메시지 수
    """
    total = 0
    for channel in channels:
        channel_id = channel["id"]
        channel_name = channel["name"]

        min_id = await get_latest_message_id(channel_id) or 0
        saved = 0

        try:
            async for message in client.iter_messages(channel_id, min_id=min_id):
                text = message.text or ""
                has_media = message.photo is not None
                date_str = message.date.replace(tzinfo=timezone.utc).astimezone(KST).strftime("%Y-%m-%d")

                await insert_message(
                    channel_id=channel_id,
                    channel_name=channel_name,
                    message_id=message.id,
                    msg_date=date_str,
                    text=text if text else None,
                    has_media=has_media,
                )
                saved += 1

        except FloodWaitError as e:
            logger.warning(f"FloodWait {e.seconds}초 대기 (채널: {channel_name})")
            await asyncio.sleep(e.seconds)
        except ChannelPrivateError:
            logger.warning(f"비공개 채널: {channel_name}")
        except Exception as e:
            logger.error(f"채널 {channel_name} 증분 수집 오류: {e}")

        logger.info(f"[{channel_name}] 새 메시지 {saved}개 수집")
        total += saved
        await asyncio.sleep(config.MESSAGE_DELAY)

    return total
