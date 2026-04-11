import asyncio
from datetime import date, datetime, timezone, timedelta
from telethon import TelegramClient
from telethon.errors import FloodWaitError, ChannelPrivateError
from db.messages_repo import insert_message, get_latest_message_id
from db.vector_store import upsert_messages
from summarizer.embedder import embed_batch
import config
from utils.logger import logger

# 한국 표준시 (UTC+9) - 채널 메시지 날짜 분류 기준
KST = timezone(timedelta(hours=9))


async def _index_to_vector_store(pending: list[dict]) -> int:
    """수집된 메시지 배치를 ChromaDB에 인덱싱.

    - 텍스트가 없는(이미지 전용) 메시지는 벡터 저장 대상에서 제외
    - config.EMBEDDING_BATCH_SIZE 단위로 OpenAI embed API 호출
    - 실패 시 warning만 남기고 진행 (SQLite 저장은 이미 완료된 상태)

    Returns: 벡터 저장에 성공한 레코드 수
    """
    if not pending:
        return 0

    # 텍스트 있는 것만 필터
    text_records = [r for r in pending if (r.get("text") or "").strip()]
    if not text_records:
        return 0

    batch_size = config.EMBEDDING_BATCH_SIZE
    total_upserted = 0

    for i in range(0, len(text_records), batch_size):
        batch = text_records[i : i + batch_size]
        texts = [r["text"] for r in batch]
        try:
            embeddings = await embed_batch(texts)
            upserted = await upsert_messages(batch, embeddings)
            total_upserted += upserted
        except Exception as e:
            logger.warning(
                f"벡터 인덱싱 배치 실패 (크기={len(batch)}): {e} "
                f"(SQLite는 저장됨, 다음 backfill에서 복구 가능)"
            )

    return total_upserted


async def fetch_channel_messages(
    client: TelegramClient,
    channel: dict,
    target_date: date,
) -> int:
    """
    채널에서 특정 날짜(KST 기준)의 메시지를 수집하여 DB + 벡터 저장소에 저장.
    반환값: 새로 저장된 메시지 수
    """
    channel_id = channel["id"]
    channel_name = channel["name"]

    # KST 기준 하루: 00:00 ~ 23:59 KST → UTC로 변환
    start_dt = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=KST)
    end_dt = datetime.combine(target_date, datetime.max.time()).replace(tzinfo=KST)

    saved = 0
    pending: list[dict] = []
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

            # KST 기준 타임스탬프/날짜 계산
            msg_dt_kst = msg_dt.astimezone(KST)
            msg_date_str = msg_dt_kst.strftime("%Y-%m-%d")
            msg_timestamp = msg_dt_kst.isoformat()

            text = message.text or ""
            has_media = message.photo is not None

            await insert_message(
                channel_id=channel_id,
                channel_name=channel_name,
                message_id=message.id,
                msg_date=msg_date_str,
                text=text if text else None,
                has_media=has_media,
                timestamp=msg_timestamp,
            )
            saved += 1

            # 벡터 인덱싱용 누적 (텍스트 있는 것만)
            if text:
                pending.append({
                    "channel_id": channel_id,
                    "channel_name": channel_name,
                    "message_id": message.id,
                    "date": msg_date_str,
                    "timestamp": msg_timestamp,
                    "text": text,
                })

    except FloodWaitError as e:
        logger.warning(f"FloodWait {e.seconds}초 대기 중... (채널: {channel_name})")
        await asyncio.sleep(e.seconds)
    except ChannelPrivateError:
        logger.warning(f"비공개 채널 접근 불가: {channel_name}")
    except Exception as e:
        logger.error(f"채널 {channel_name} 수집 오류: {e}")

    # 수집 완료 후 배치 벡터 인덱싱
    if pending:
        indexed = await _index_to_vector_store(pending)
        if indexed:
            logger.info(f"[{channel_name}] 벡터 인덱싱 {indexed}/{len(pending)}")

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
        pending: list[dict] = []

        try:
            async for message in client.iter_messages(channel_id, min_id=min_id):
                text = message.text or ""
                has_media = message.photo is not None
                msg_dt_kst = message.date.replace(tzinfo=timezone.utc).astimezone(KST)
                date_str = msg_dt_kst.strftime("%Y-%m-%d")
                msg_timestamp = msg_dt_kst.isoformat()

                await insert_message(
                    channel_id=channel_id,
                    channel_name=channel_name,
                    message_id=message.id,
                    msg_date=date_str,
                    text=text if text else None,
                    has_media=has_media,
                    timestamp=msg_timestamp,
                )
                saved += 1

                if text:
                    pending.append({
                        "channel_id": channel_id,
                        "channel_name": channel_name,
                        "message_id": message.id,
                        "date": date_str,
                        "timestamp": msg_timestamp,
                        "text": text,
                    })

        except FloodWaitError as e:
            logger.warning(f"FloodWait {e.seconds}초 대기 (채널: {channel_name})")
            await asyncio.sleep(e.seconds)
        except ChannelPrivateError:
            logger.warning(f"비공개 채널: {channel_name}")
        except Exception as e:
            logger.error(f"채널 {channel_name} 증분 수집 오류: {e}")

        logger.info(f"[{channel_name}] 새 메시지 {saved}개 수집")

        # 배치 벡터 인덱싱
        if pending:
            indexed = await _index_to_vector_store(pending)
            if indexed:
                logger.info(f"[{channel_name}] 벡터 인덱싱 {indexed}/{len(pending)}")

        total += saved
        await asyncio.sleep(config.MESSAGE_DELAY)

    return total
