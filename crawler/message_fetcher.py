from __future__ import annotations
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
    - 배치 간 sleep으로 rate limit 폭주 방지 (큰 채널 9000+ 메시지 대응)
    - embed_batch 자체에 RateLimitError exponential backoff 내장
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
    total_batches = (len(text_records) + batch_size - 1) // batch_size

    # 큰 채널 (>10 배치)일 때만 sleep 적용 (작은 채널은 빠르게 처리)
    apply_throttle = total_batches > 10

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
            # rate limit 에러 후 잠시 더 대기
            await asyncio.sleep(3)

        # 큰 채널은 배치 간 1.5초 throttle (분당 약 40배치 = 800k 토큰 안전 한도)
        if apply_throttle and i + batch_size < len(text_records):
            await asyncio.sleep(1.5)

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
    max_age_days: int | None = None,
) -> int:
    """
    스케줄러용: 각 채널에서 마지막 수집 이후 새 메시지만 수집

    Args:
        client: Telethon 클라이언트
        channels: 수집할 채널 목록
        max_age_days: 최대 N일 이전 메시지까지만 수집 (이전 메시지 만나면 중단).
                      None이면 min_id 이후 전체 수집 (기존 동작).

    반환값: 전체 새 메시지 수
    """
    cutoff_dt: datetime | None = None
    if max_age_days is not None and max_age_days > 0:
        cutoff_dt = datetime.now(KST) - timedelta(days=max_age_days)
        logger.info(f"[수집] 최대 {max_age_days}일 이전 메시지까지 (cutoff: {cutoff_dt.isoformat()})")

    total = 0
    for channel in channels:
        channel_id = channel["id"]
        channel_name = channel["name"]

        min_id = await get_latest_message_id(channel_id) or 0
        saved = 0
        pending: list[dict] = []

        try:
            async for message in client.iter_messages(channel_id, min_id=min_id):
                msg_dt_kst = message.date.replace(tzinfo=timezone.utc).astimezone(KST)

                # max_age_days 컷오프: 이전 메시지면 중단
                if cutoff_dt is not None and msg_dt_kst < cutoff_dt:
                    break

                text = message.text or ""
                has_media = message.photo is not None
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
