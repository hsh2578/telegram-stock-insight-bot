"""미국 시장 요약 명령어 핸들러.

/us_summary        → 어젯밤 미국 시장 요약 (전일 19:00 ~ 당일 06:30 KST)
/us_summary 2026-04-10 → 특정 날짜 야간 미국 시장 요약
"""

from datetime import date, datetime, timedelta, timezone
from telethon import TelegramClient
from db.connection import get_db
from db.messages_repo import get_messages_by_datetime_range_hybrid
from db.excluded_channels_repo import get_excluded_ids
from crawler.preprocessor import preprocess_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_us_summary_prompt
from bot.formatters import split_message
from utils.logger import logger

KST = timezone(timedelta(hours=9))


async def us_summary_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()[1:]

    # 날짜 파싱 (없으면 오늘 = 어젯밤 미국장)
    if parts:
        try:
            target = date.fromisoformat(parts[0])
        except ValueError:
            await event.respond(
                "날짜 형식이 올바르지 않습니다.\n"
                "예: /us_summary\n"
                "예: /us_summary 2026-04-10"
            )
            return
    else:
        target = datetime.now(KST).date()

    yesterday = target - timedelta(days=1)
    start_dt = datetime.combine(yesterday, datetime.min.time()).replace(hour=19, tzinfo=KST)
    end_dt = datetime.combine(target, datetime.min.time()).replace(hour=6, minute=30, tzinfo=KST)

    await event.respond(
        f"🇺🇸 미국 시장 요약 생성 중...\n"
        f"범위: {yesterday.strftime('%m/%d')} 19:00 ~ {target.strftime('%m/%d')} 06:30 KST"
    )

    excluded_ids = await get_excluded_ids()
    messages = await get_messages_by_datetime_range_hybrid(
        start_ts=start_dt.isoformat(),
        end_ts=end_dt.isoformat(),
        legacy_start_date=yesterday,
        legacy_end_date=yesterday,
        excluded_channel_ids=excluded_ids,
    )
    messages = preprocess_messages(messages)

    if not messages:
        await event.respond(
            f"📭 {yesterday.strftime('%m/%d')} 야간 미국 시장 데이터가 없습니다.\n"
            "먼저 /status 로 데이터 수집 상태를 확인해 주세요."
        )
        return

    try:
        await acquire()
        system, prompt = build_us_summary_prompt(messages)
        answer = await generate(prompt, None, system=system)

        header = f"🇺🇸 미국 시장 요약 ({yesterday.strftime('%m/%d')} 야간)\n\n"
        for chunk in split_message(header + answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"미국 요약 오류: {e}")
        await event.respond(f"❌ 미국 요약 실패: {e}")
