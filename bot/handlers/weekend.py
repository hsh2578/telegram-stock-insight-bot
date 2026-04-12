"""주말 시장 요약 명령어 핸들러.

/weekend          → 직전 주말 요약 (금 19시 ~ 월 06시 KST)
/weekend 2026-04-07 → 특정 월요일 기준 주말 요약
"""

from datetime import date, datetime, timedelta, timezone
from telethon import TelegramClient
from db.messages_repo import get_messages_by_datetime_range_hybrid
from db.excluded_channels_repo import get_excluded_ids
from crawler.preprocessor import preprocess_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_weekend_prompt
from bot.formatters import split_message
from utils.logger import logger

KST = timezone(timedelta(hours=9))


async def weekend_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()[1:]

    # 월요일 날짜 결정
    if parts:
        try:
            monday = date.fromisoformat(parts[0])
        except ValueError:
            await event.respond(
                "날짜 형식이 올바르지 않습니다.\n"
                "예: /weekend\n"
                "예: /weekend 2026-04-07  (월요일 날짜 기준)"
            )
            return
    else:
        # 오늘 기준으로 가장 최근 월요일 찾기
        today = datetime.now(KST).date()
        days_since_monday = today.weekday()  # 월=0, 화=1, ..., 일=6
        if days_since_monday == 0:
            monday = today  # 오늘이 월요일
        else:
            monday = today - timedelta(days=days_since_monday)

    sunday = monday - timedelta(days=1)
    saturday = monday - timedelta(days=2)
    friday = monday - timedelta(days=3)

    # 시간 범위: 금 19:00 ~ 월 06:00 KST
    start_dt = datetime.combine(friday, datetime.min.time()).replace(hour=19, tzinfo=KST)
    end_dt = datetime.combine(monday, datetime.min.time()).replace(hour=6, tzinfo=KST)

    await event.respond(
        f"📅 주말 요약 생성 중...\n"
        f"범위: {friday.strftime('%m/%d 금')} 19시 ~ {monday.strftime('%m/%d 월')} 06시"
    )

    excluded_ids = await get_excluded_ids()
    messages = await get_messages_by_datetime_range_hybrid(
        start_ts=start_dt.isoformat(),
        end_ts=end_dt.isoformat(),
        legacy_start_date=saturday,
        legacy_end_date=sunday,
        excluded_channel_ids=excluded_ids,
    )
    messages = preprocess_messages(messages)

    if not messages:
        await event.respond(
            f"📭 {friday.strftime('%m/%d 금')} ~ {sunday.strftime('%m/%d 일')} 주말 데이터가 없습니다.\n"
            "먼저 /status 로 데이터 수집 상태를 확인해 주세요."
        )
        return

    try:
        await acquire()
        system, prompt = build_weekend_prompt(friday, sunday, messages)
        answer = await generate(prompt, None, system=system)

        header = (
            f"📅 주말 시장 정리\n"
            f"({friday.strftime('%m/%d 금')} 19시 ~ {monday.strftime('%m/%d 월')} 6시)\n\n"
        )
        for chunk in split_message(header + answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"주말 요약 오류: {e}")
        await event.respond(f"❌ 주말 요약 실패: {e}")
