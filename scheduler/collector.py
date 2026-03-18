import asyncio
from datetime import date, datetime
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from telegram import Bot

KST = ZoneInfo("Asia/Seoul")
from crawler.client import get_userbot
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channels_incremental, fetch_channel_messages
from crawler.preprocessor import preprocess_messages
from db.messages_repo import get_messages_by_date
from db.summaries_repo import save_summary
from db.excluded_channels_repo import get_excluded_ids
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_summary_prompt
from bot.formatters import split_message
import config
from utils.logger import logger

_bot_client = None  # Telethon userbot (하위 호환)


def set_bot_client(client) -> None:
    global _bot_client
    _bot_client = client


async def _send_bot_message(chat_id: int, text: str) -> None:
    """BOT_TOKEN으로 메시지 전송 (알림이 정상적으로 옴)"""
    bot = Bot(token=config.BOT_TOKEN)
    async with bot:
        await bot.send_message(chat_id=chat_id, text=text)

_scheduler: AsyncIOScheduler | None = None


async def _collect_job() -> None:
    logger.info("자동 수집 시작...")
    try:
        client = await get_userbot()
        channels = await get_active_channels(client)
        total = await fetch_channels_incremental(client, channels)
        logger.info(f"자동 수집 완료: 새 메시지 {total}개")
    except Exception as e:
        logger.error(f"자동 수집 오류: {e}")


async def _auto_summary_job() -> None:
    """매일 저녁 자동 일별 요약 생성 후 텔레그램 전송"""
    today = datetime.now(KST).date()
    logger.info(f"자동 요약 시작: {today}")
    try:
        client = await get_userbot()
        channels = await get_active_channels(client)
        excluded_ids = await get_excluded_ids()

        # 오늘치 메시지 수집
        for channel in channels:
            await fetch_channel_messages(client, channel, today)

        messages = await get_messages_by_date(today, excluded_ids)
        messages = preprocess_messages(messages)

        if not messages:
            logger.warning(f"자동 요약: {today} 데이터 없음")
            return

        messages_by_channel: dict[str, list[dict]] = {}
        for msg in messages:
            messages_by_channel.setdefault(msg["channel_name"], []).append(msg)

        await acquire()
        system, prompt = build_summary_prompt(today, messages_by_channel)
        summary_text = await generate(prompt, None, system=system)

        # DB 저장 (오늘은 항상 덮어쓰기)
        await save_summary(today, summary_text, config.GEMINI_MODEL, [ch["id"] for ch in channels])

        # 텔레그램 전송 (BOT_TOKEN으로 전송하여 알림이 정상 수신됨)
        if config.ALLOWED_USER_ID:
            header = f"📅 {today.strftime('%Y년 %m월 %d일')} 자동 시장 요약\n\n"
            for chunk in split_message(header + summary_text):
                await _send_bot_message(config.ALLOWED_USER_ID, chunk)
            logger.info(f"자동 요약 전송 완료: {today}")

    except Exception as e:
        logger.error(f"자동 요약 오류: {e}")
        if config.ALLOWED_USER_ID:
            try:
                await _send_bot_message(
                    config.ALLOWED_USER_ID,
                    f"⚠️ 자동 요약 실패: {e}"
                )
            except Exception:
                pass


def start_scheduler() -> AsyncIOScheduler:
    global _scheduler
    _scheduler = AsyncIOScheduler(timezone="Asia/Seoul")

    for hour in config.COLLECT_HOURS:
        _scheduler.add_job(
            _collect_job,
            trigger="cron",
            hour=hour,
            minute=0,
            id=f"collect_{hour}",
        )

    # 매일 저녁 자동 요약
    _scheduler.add_job(
        _auto_summary_job,
        trigger="cron",
        hour=config.AUTO_SUMMARY_HOUR,
        minute=0,
        id="auto_summary",
    )

    _scheduler.start()
    logger.info(f"스케줄러 시작 (수집: {config.COLLECT_HOURS}시, 자동요약: {config.AUTO_SUMMARY_HOUR}시)")
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown()
        _scheduler = None
