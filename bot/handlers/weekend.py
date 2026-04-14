"""주말 시장 요약 명령어 핸들러.

/weekend          → 직전 주말 요약 (금 19시 ~ 월 06시 KST)
/weekend 2026-04-07 → 특정 월요일 기준 주말 요약
"""

import asyncio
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
        # 오늘 기준으로 적절한 주말 범위 결정
        now = datetime.now(KST)
        today = now.date()
        weekday = today.weekday()  # 월=0, 화=1, ..., 토=5, 일=6

        if weekday == 5:
            # 토요일: 이번 금요일 19시 ~ 지금
            friday = today - timedelta(days=1)
            monday = today + timedelta(days=2)  # 다음 월요일 (표시용)
        elif weekday == 6:
            # 일요일: 이번 금요일 19시 ~ 지금
            friday = today - timedelta(days=2)
            monday = today + timedelta(days=1)
        elif weekday == 0:
            # 월요일: 지난 금요일 19시 ~ 오늘 06시
            friday = today - timedelta(days=3)
            monday = today
        else:
            # 화~금: 지난 주말 (지난 금요일 ~ 지난 월요일)
            days_since_monday = weekday
            last_monday = today - timedelta(days=days_since_monday)
            friday = last_monday - timedelta(days=3)
            monday = last_monday

    sunday = friday + timedelta(days=2)
    saturday = friday + timedelta(days=1)

    # 시간 범위 결정
    start_dt = datetime.combine(friday, datetime.min.time()).replace(hour=19, tzinfo=KST)

    now = datetime.now(KST)
    weekday = now.date().weekday()
    if weekday in (5, 6):
        # 토/일: 금 19시 ~ 지금 (진행 중인 주말)
        end_dt = now
        end_label = f"현재 ({now.strftime('%H:%M')})"
    elif weekday == 0 and now.hour < 6:
        # 월요일 06시 이전: 주말 세션 아직 진행 중
        end_dt = now
        end_label = f"현재 ({now.strftime('%H:%M')})"
    else:
        # 월 06시 이후 ~ 금: 완료된 주말 (같은 답)
        end_dt = datetime.combine(monday, datetime.min.time()).replace(hour=6, tzinfo=KST)
        end_label = f"{monday.strftime('%m/%d 월')} 06시"

    await event.respond(
        f"📅 주말 요약 생성 중...\n"
        f"범위: {friday.strftime('%m/%d 금')} 19시 ~ {end_label}"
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
        from summarizer.kis_service import (
            build_kr_market_snapshot, build_us_market_snapshot, build_date_context,
            build_top_kr_stocks_snapshot, build_top_us_stocks_snapshot,
        )
        from db.market_snapshots_repo import save_snapshot, get_snapshot
        from datetime import datetime as _dt

        today_kst = _dt.now(KST).date()
        is_current = monday == today_kst

        if is_current:
            kr_snap, us_snap, kr_top, us_top = await asyncio.gather(
                build_kr_market_snapshot(),
                build_us_market_snapshot(),
                build_top_kr_stocks_snapshot(messages, top_n=8),
                build_top_us_stocks_snapshot(messages, top_n=8),
            )
            if kr_snap:
                await save_snapshot(monday, "KR", kr_snap)
            if us_snap:
                await save_snapshot(monday, "US", us_snap)
        else:
            kr_snap = await get_snapshot(monday, "KR") or ""
            us_snap = await get_snapshot(monday, "US") or ""
            kr_top = ""
            us_top = ""

        snapshot = (kr_snap + "\n" + us_snap).strip()
        top_block = (kr_top + "\n" + us_top).strip()
        date_ctx = build_date_context()
        await acquire()
        system, prompt = build_weekend_prompt(friday, sunday, messages)
        prefix = date_ctx
        if snapshot:
            prefix += "\n" + snapshot
        if top_block:
            prefix += "\n" + top_block
        prompt = prefix + "\n\n" + prompt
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
