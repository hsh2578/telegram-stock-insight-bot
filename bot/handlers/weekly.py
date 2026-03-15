from telethon import TelegramClient
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channel_messages
from crawler.preprocessor import preprocess_messages
from db.messages_repo import get_messages_by_date_range
from db.summaries_repo import get_summary, save_summary, get_summaries_by_date_range
from db.excluded_channels_repo import get_excluded_ids
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_weekly_from_summaries_prompt, build_summary_prompt
from bot.formatters import split_message
from utils.date_parser import parse_summary_args, date_range
from utils.logger import logger
import config


async def weekly_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()[1:]

    try:
        start_date, end_date = parse_summary_args(parts)
    except ValueError:
        await event.respond(
            "날짜 형식이 올바르지 않습니다.\n"
            "예: /weekly 2026-03-06 2026-03-12\n"
            "예: /weekly 2026-03-06  (해당 날짜부터 오늘까지)"
        )
        return

    days = date_range(start_date, end_date)
    await event.respond(f"📊 {start_date} ~ {end_date} 주간 요약 시작... ({len(days)}일)")

    channels = await get_active_channels(client)
    excluded_ids = await get_excluded_ids()

    # 1단계: 일별 요약이 없는 날짜는 먼저 생성
    missing_days = []
    for target_date in days:
        cached = await get_summary(target_date)
        if not cached:
            missing_days.append(target_date)

    if missing_days:
        await event.respond(f"⏳ 일별 요약 없는 {len(missing_days)}일치 먼저 생성 중...")
        for target_date in missing_days:
            for channel in channels:
                await fetch_channel_messages(client, channel, target_date)

            from db.messages_repo import get_messages_by_date
            messages = await get_messages_by_date(target_date, excluded_ids)
            messages = preprocess_messages(messages)

            if not messages:
                continue

            messages_by_channel: dict[str, list[dict]] = {}
            for msg in messages:
                messages_by_channel.setdefault(msg["channel_name"], []).append(msg)

            try:
                await acquire()
                system, prompt = build_summary_prompt(target_date, messages_by_channel)
                summary_text = await generate(prompt, None, system=system)
                await save_summary(
                    target_date, summary_text, config.GEMINI_MODEL,
                    [ch["id"] for ch in channels],
                )
                logger.info(f"{target_date} 일별 요약 생성 완료")
            except Exception as e:
                logger.error(f"{target_date} 일별 요약 생성 실패: {e}")

    # 2단계: 일별 요약들을 가져와 주간 종합 요약 생성
    daily_summaries = await get_summaries_by_date_range(start_date, end_date)

    if not daily_summaries:
        await event.respond(f"📭 {start_date} ~ {end_date}: 요약 데이터 없음\n먼저 /summary 로 일별 요약을 생성해주세요.")
        return

    await event.respond(f"🤖 {len(daily_summaries)}일치 요약 기반으로 주간 종합 요약 생성 중...")

    try:
        await acquire()
        system, prompt = build_weekly_from_summaries_prompt(start_date, end_date, daily_summaries)
        summary_text = await generate(prompt, None, system=system)

        header = f"📅 {start_date.strftime('%Y년 %m월 %d일')} ~ {end_date.strftime('%Y년 %m월 %d일')} 주간 시장 요약\n\n"
        for chunk in split_message(header + summary_text):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ 주간 요약 실패: {e}")
    except Exception as e:
        logger.error(f"주간 요약 오류: {e}")
        await event.respond(f"❌ 주간 요약 실패: {e}")
