from datetime import date
from telethon import TelegramClient
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channel_messages
from crawler.preprocessor import preprocess_messages
from db.messages_repo import get_messages_by_date
from db.summaries_repo import get_summary, save_summary
from db.excluded_channels_repo import get_excluded_ids
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_summary_prompt
from bot.formatters import split_message
from utils.date_parser import parse_summary_args, date_range
import config
from utils.logger import logger


async def summary_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()[1:]  # /summary 이후 인수

    try:
        start_date, end_date = parse_summary_args(parts)
    except ValueError:
        await event.respond(
            "날짜 형식이 올바르지 않습니다.\n"
            "예: /summary 2026-03-05\n"
            "예: /summary 2026-03-01 2026-03-11"
        )
        return

    days = date_range(start_date, end_date)
    await event.respond(f"📊 {start_date} ~ {end_date} 요약 시작... ({len(days)}일)")

    channels = await get_active_channels(client)
    excluded_ids = await get_excluded_ids()

    completed = []
    failed = []

    for target_date in days:
        await event.respond(f"⏳ {target_date} 처리 중...")

        # 캐시 확인 (오늘 날짜는 캐시 사용 안 함 - 당일 데이터 계속 누적)
        if target_date < date.today():
            cached = await get_summary(target_date)
            if cached:
                header = f"📅 {target_date} (캐시)\n\n"
                for chunk in split_message(header + cached["summary_text"]):
                    await event.respond(chunk)
                completed.append(target_date)
                continue

        # 메시지 수집
        for channel in channels:
            await fetch_channel_messages(client, channel, target_date)

        messages = await get_messages_by_date(target_date, excluded_ids)
        messages = preprocess_messages(messages)

        if not messages:
            await event.respond(f"📭 {target_date}: 데이터 없음")
            completed.append(target_date)
            continue

        # 채널별 그룹핑
        messages_by_channel: dict[str, list[dict]] = {}
        for msg in messages:
            messages_by_channel.setdefault(msg["channel_name"], []).append(msg)

        # 텍스트 전용 요약 (KIS 실시간 시장 데이터 사전 주입)
        # - 오늘 날짜: 실시간 KIS 조회 → DB에 캐시
        # - 과거 날짜: DB 캐시에서 조회, 없으면 생략
        try:
            from summarizer.kis_service import (
                build_kr_market_snapshot, build_date_context, build_top_kr_stocks_snapshot,
            )
            from db.market_snapshots_repo import save_snapshot, get_snapshot
            from datetime import datetime, timezone, timedelta
            today_kst = datetime.now(timezone(timedelta(hours=9))).date()

            if target_date == today_kst:
                snapshot = await build_kr_market_snapshot()
                if snapshot:
                    await save_snapshot(target_date, "KR", snapshot)
                top_stocks = await build_top_kr_stocks_snapshot(messages, top_n=8)
            else:
                snapshot = await get_snapshot(target_date, "KR") or ""
                top_stocks = ""  # 과거 날짜는 시점 일치 안 함

            date_ctx = build_date_context()
            await acquire()
            system, prompt = build_summary_prompt(target_date, messages_by_channel)
            prefix = date_ctx
            if snapshot:
                prefix += "\n" + snapshot
            if top_stocks:
                prefix += "\n" + top_stocks
            prompt = prefix + "\n" + prompt
            summary_text = await generate(prompt, None, system=system)

            await save_summary(
                target_date,
                summary_text,
                config.GEMINI_MODEL,
                [ch["id"] for ch in channels],
            )

            header = f"📅 {target_date.strftime('%Y년 %m월 %d일')} 시장 요약\n\n"
            for chunk in split_message(header + summary_text):
                await event.respond(chunk)

            completed.append(target_date)

        except RuntimeError as e:
            await event.respond(f"⚠️ {target_date}: {e}")
            failed.append(target_date)
        except Exception as e:
            logger.error(f"{target_date} 요약 오류: {e}")
            await event.respond(f"❌ {target_date} 요약 실패: {e}")
            failed.append(target_date)

    result = f"✅ 완료: {len(completed)}일"
    if failed:
        result += f"\n⚠️ 실패: {', '.join(str(d) for d in failed)}"
    await event.respond(result)
