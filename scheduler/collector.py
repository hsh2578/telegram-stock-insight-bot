from __future__ import annotations
import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from telegram import Bot

KST = ZoneInfo("Asia/Seoul")
from crawler.client import get_userbot
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channels_incremental, fetch_channel_messages
from crawler.preprocessor import preprocess_messages
from db.messages_repo import (
    get_messages_by_date,
    get_messages_by_date_range,
    get_messages_by_datetime_range_hybrid,
)
from db.summaries_repo import save_summary
from db.excluded_channels_repo import get_excluded_ids
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_summary_prompt, build_weekend_prompt, build_us_summary_prompt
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
    """평일 저녁 자동 일별 요약 생성 후 텔레그램 전송 (토/일 스킵)"""
    today = datetime.now(KST).date()
    # 토(5) / 일(6)은 장이 안 열리므로 스킵. 주말은 월요일 06시 _weekend_summary_job이 처리
    if today.weekday() >= 5:
        logger.info(f"자동 요약 스킵 (주말): {today}")
        return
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

        # KIS 실시간 시장 데이터 사전 주입 + DB 캐시 저장
        from summarizer.kis_service import (
            build_kr_market_snapshot, build_date_context, build_top_kr_stocks_snapshot,
        )
        from db.market_snapshots_repo import save_snapshot
        snapshot = await build_kr_market_snapshot()
        if snapshot:
            try:
                await save_snapshot(today, "KR", snapshot)
            except Exception as e:
                logger.warning(f"KR 스냅샷 저장 실패({today}): {e}")
        # 채널 주목 한국 종목 KIS 사전 조회 (Tool Calling 미작동 환각 차단)
        top_stocks = await build_top_kr_stocks_snapshot(messages, top_n=8)
        date_ctx = build_date_context()

        await acquire()
        system, prompt = build_summary_prompt(today, messages_by_channel)
        prefix = date_ctx
        if snapshot:
            prefix += "\n" + snapshot
        if top_stocks:
            prefix += "\n" + top_stocks
        prompt = prefix + "\n" + prompt
        summary_text = await generate(prompt, None, system=system)

        if not summary_text or not summary_text.strip():
            raise RuntimeError("LLM이 빈 응답을 반환했습니다 (OpenRouter/Gemini 모두 유효한 요약 생성 실패)")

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


async def _auto_us_summary_job() -> None:
    """매일 아침 7시 미국 시장 요약 (전일 19:00 KST ~ 당일 06:30 KST).

    화~토 실행 (월요일은 주말 요약이 06시에 이미 발송).
    일요일은 미국장 없어서 스킵.
    """
    today = datetime.now(KST).date()
    weekday = today.weekday()

    # 일(6), 월(0) 스킵. 일=미국장 없음. 월=주말 요약이 6시에 별도 발송.
    if weekday in (0, 6):
        logger.info(f"미국 요약 스킵 (weekday={weekday}): {today}")
        return

    # 시간 범위: 전일 19:00 ~ 당일 07:00 KST
    yesterday = today - timedelta(days=1)
    start_dt = datetime.combine(yesterday, datetime.min.time()).replace(hour=19, tzinfo=KST)
    end_dt = datetime.combine(today, datetime.min.time()).replace(hour=7, tzinfo=KST)

    logger.info(f"미국 시장 요약 시작: {start_dt.isoformat()} ~ {end_dt.isoformat()}")
    try:
        client = await get_userbot()
        excluded_ids = await get_excluded_ids()

        # 하이브리드 쿼리: 전일 저녁 ~ 당일 새벽 메시지
        messages = await get_messages_by_datetime_range_hybrid(
            start_ts=start_dt.isoformat(),
            end_ts=end_dt.isoformat(),
            legacy_start_date=yesterday,  # 레거시: 전일 날짜만
            legacy_end_date=yesterday,
            excluded_channel_ids=excluded_ids,
        )
        messages = preprocess_messages(messages)

        if not messages:
            logger.warning(f"미국 요약: {start_dt} ~ {end_dt} 데이터 없음")
            if config.ALLOWED_USER_ID:
                await _send_bot_message(
                    config.ALLOWED_USER_ID,
                    f"🇺🇸 미국 시장 요약: 어젯밤 수집 데이터가 없어 요약을 생성하지 못했습니다."
                )
            return

        # KIS 실시간 미국 시장 스냅샷 사전 주입 + DB 캐시
        from summarizer.kis_service import (
            build_us_market_snapshot, build_date_context, build_top_us_stocks_snapshot,
        )
        from db.market_snapshots_repo import save_snapshot
        snapshot = await build_us_market_snapshot()
        if snapshot:
            try:
                await save_snapshot(today, "US", snapshot)
            except Exception as e:
                logger.warning(f"US 스냅샷 저장 실패({today}): {e}")
        # 채널 주목 미국 종목 KIS 사전 조회 (Tool Calling 미작동 환각 차단)
        top_stocks = await build_top_us_stocks_snapshot(messages, top_n=8)
        date_ctx = build_date_context()

        await acquire()
        system, prompt = build_us_summary_prompt(messages)
        prefix = date_ctx
        if snapshot:
            prefix += "\n" + snapshot
        if top_stocks:
            prefix += "\n" + top_stocks
        prompt = prefix + "\n" + prompt
        summary_text = await generate(prompt, None, system=system)

        if not summary_text or not summary_text.strip():
            raise RuntimeError("LLM이 빈 응답을 반환했습니다")

        # 텔레그램 전송
        if config.ALLOWED_USER_ID:
            header = f"🇺🇸 미국 시장 요약 ({yesterday.strftime('%m/%d')} 야간)\n\n"
            for chunk in split_message(header + summary_text):
                await _send_bot_message(config.ALLOWED_USER_ID, chunk)
            logger.info(f"미국 요약 전송 완료: {start_dt} ~ {end_dt}")

    except Exception as e:
        logger.error(f"미국 요약 오류: {e}")
        if config.ALLOWED_USER_ID:
            try:
                await _send_bot_message(
                    config.ALLOWED_USER_ID,
                    f"⚠️ 미국 시장 요약 실패: {e}"
                )
            except Exception:
                pass


async def _weekend_summary_job() -> None:
    """월요일 아침 주말 종합 요약 생성 후 전송.

    데이터 범위: 금요일 19:00 KST ~ 월요일 06:00 KST (시간 단위 필터)
    - 신규 데이터 (timestamp 있음): 정확한 시간 범위로 필터
    - 레거시 데이터 (timestamp NULL): 토~일 2일만 포함 (금요일 낮 중복 방지)
    """
    today = datetime.now(KST).date()          # 월요일
    sunday = today - timedelta(days=1)
    saturday = today - timedelta(days=2)
    friday = today - timedelta(days=3)

    # 시간 기반 범위: 금 19:00 KST ~ 월 06:00 KST
    start_dt = datetime.combine(friday, datetime.min.time()).replace(hour=19, tzinfo=KST)
    end_dt = datetime.combine(today, datetime.min.time()).replace(hour=6, tzinfo=KST)

    logger.info(f"주말 요약 시작: {start_dt.isoformat()} ~ {end_dt.isoformat()}")
    try:
        client = await get_userbot()
        channels = await get_active_channels(client)
        excluded_ids = await get_excluded_ids()

        # 누락 메시지 보강 수집 (금요일 저녁, 토, 일, 월요일 새벽 장전)
        for channel in channels:
            await fetch_channel_messages(client, channel, friday)   # 금요일 (저녁 부분)
            await fetch_channel_messages(client, channel, saturday)
            await fetch_channel_messages(client, channel, sunday)
            await fetch_channel_messages(client, channel, today)    # 월요일 (새벽 부분)

        # 하이브리드 쿼리: 신규 데이터는 시간 범위, 레거시는 토~일만
        messages = await get_messages_by_datetime_range_hybrid(
            start_ts=start_dt.isoformat(),
            end_ts=end_dt.isoformat(),
            legacy_start_date=saturday,
            legacy_end_date=sunday,
            excluded_channel_ids=excluded_ids,
        )
        messages = preprocess_messages(messages)

        if not messages:
            logger.warning(f"주말 요약: {start_dt} ~ {end_dt} 데이터 없음")
            if config.ALLOWED_USER_ID:
                await _send_bot_message(
                    config.ALLOWED_USER_ID,
                    f"📅 주말 ({friday.strftime('%m/%d 금')} 19시 ~ {today.strftime('%m/%d 월')} 6시) 수집 데이터가 없어 요약을 생성하지 못했습니다."
                )
            return

        # KIS 실시간 시장 스냅샷 사전 주입 (한국+미국) + DB 캐시
        from summarizer.kis_service import (
            build_kr_market_snapshot, build_us_market_snapshot, build_date_context,
            build_top_kr_stocks_snapshot, build_top_us_stocks_snapshot,
        )
        from db.market_snapshots_repo import save_snapshot
        kr_snap, us_snap = await asyncio.gather(
            build_kr_market_snapshot(),
            build_us_market_snapshot(),
            return_exceptions=True,
        )
        if isinstance(kr_snap, str) and kr_snap:
            try:
                await save_snapshot(today, "KR", kr_snap)
            except Exception as e:
                logger.warning(f"KR 스냅샷 저장 실패({today}): {e}")
        else:
            kr_snap = ""
        if isinstance(us_snap, str) and us_snap:
            try:
                await save_snapshot(today, "US", us_snap)
            except Exception as e:
                logger.warning(f"US 스냅샷 저장 실패({today}): {e}")
        else:
            us_snap = ""
        # 채널 주목 종목 KIS 사전 조회 (한국 + 미국 둘 다)
        kr_top, us_top = await asyncio.gather(
            build_top_kr_stocks_snapshot(messages, top_n=8),
            build_top_us_stocks_snapshot(messages, top_n=8),
            return_exceptions=True,
        )
        kr_top = kr_top if isinstance(kr_top, str) else ""
        us_top = us_top if isinstance(us_top, str) else ""
        date_ctx = build_date_context()

        await acquire()
        system, prompt = build_weekend_prompt(friday, sunday, messages)
        prefix = date_ctx
        if kr_snap:
            prefix += "\n" + kr_snap
        if kr_top:
            prefix += "\n" + kr_top
        if us_snap:
            prefix += "\n" + us_snap
        if us_top:
            prefix += "\n" + us_top
        prompt = prefix + "\n" + prompt
        summary_text = await generate(prompt, None, system=system)

        if not summary_text or not summary_text.strip():
            raise RuntimeError("LLM이 빈 응답을 반환했습니다 (OpenRouter/OpenAI 모두 유효한 요약 생성 실패)")

        # DB 저장 (월요일 날짜로 저장)
        await save_summary(today, summary_text, config.GEMINI_MODEL, [ch["id"] for ch in channels])

        # 텔레그램 전송
        if config.ALLOWED_USER_ID:
            header = (
                f"📅 월요일 장 시작 전 브리핑\n"
                f"({friday.strftime('%m/%d 금')} 19시 ~ {today.strftime('%m/%d 월')} 6시)\n\n"
            )
            for chunk in split_message(header + summary_text):
                await _send_bot_message(config.ALLOWED_USER_ID, chunk)
            logger.info(f"주말 요약 전송 완료: {start_dt} ~ {end_dt}")

    except Exception as e:
        logger.error(f"주말 요약 오류: {e}")
        if config.ALLOWED_USER_ID:
            try:
                await _send_bot_message(
                    config.ALLOWED_USER_ID,
                    f"⚠️ 주말 요약 실패: {e}"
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

    # 평일(월~금) 저녁 자동 일별 요약
    _scheduler.add_job(
        _auto_summary_job,
        trigger="cron",
        day_of_week="mon-fri",
        hour=config.AUTO_SUMMARY_HOUR,
        minute=0,
        id="auto_summary",
    )

    # 매일 아침 미국 시장 요약 (화~토, 07:00 KST)
    _scheduler.add_job(
        _auto_us_summary_job,
        trigger="cron",
        day_of_week="tue-sat",
        hour=config.AUTO_US_SUMMARY_HOUR,
        minute=0,
        id="auto_us_summary",
    )

    # 월요일 아침 주말(토-일) 종합 요약
    _scheduler.add_job(
        _weekend_summary_job,
        trigger="cron",
        day_of_week="mon",
        hour=config.WEEKEND_SUMMARY_HOUR,
        minute=0,
        id="weekend_summary",
    )

    _scheduler.start()
    logger.info(
        f"스케줄러 시작 (수집: 매시, "
        f"한국요약: 월-금 {config.AUTO_SUMMARY_HOUR}시, "
        f"미국요약: 화-토 {config.AUTO_US_SUMMARY_HOUR}시, "
        f"주말요약: 월 {config.WEEKEND_SUMMARY_HOUR}시)"
    )
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown()
        _scheduler = None
