"""04/14 한국 요약 + 04/14 야간 미국 요약 + 자유 질문 통합 테스트.

서버에서 실행 (실제 04/14 데이터 사용):
    sudo systemctl stop telegram-bot
    PYTHONPATH=. venv/bin/python scripts/test_apr14.py 2>&1 | tee /tmp/apr14_test.log
    sudo systemctl start telegram-bot

출력은 /tmp/apr14_test.log 에 저장됨.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from db.connection import init_db, close_db
from db.messages_repo import (
    get_messages_by_date,
    get_messages_by_datetime_range_hybrid,
    search_messages_advanced,
)
from db.excluded_channels_repo import get_excluded_ids
from db.market_snapshots_repo import get_snapshot
from crawler.preprocessor import preprocess_messages
from summarizer.kis_service import (
    build_kr_market_snapshot,
    build_us_market_snapshot,
    build_top_kr_stocks_snapshot,
    build_top_us_stocks_snapshot,
    build_date_context,
)
from summarizer.keyword_extractor import extract_query_intent
from summarizer.prompt_builder import (
    build_summary_prompt,
    build_us_summary_prompt,
    build_chat_prompt,
)
from summarizer.gemini_client import generate
from bot.handlers.chat import _apply_budget
import config

KST = timezone(timedelta(hours=9))


def _sep(title: str):
    print("\n" + "█" * 78)
    print(f"█  {title}")
    print("█" * 78)


async def kr_summary_apr14():
    _sep("[A] 04/14 한국 시장 자동 요약 재현 (gpt-4.1-mini + 신규 사전 주입)")
    target_date = date(2026, 4, 14)
    excluded = await get_excluded_ids()
    msgs = await get_messages_by_date(target_date, excluded)
    msgs = preprocess_messages(msgs)
    print(f"04/14 메시지: {len(msgs)}건")
    if not msgs:
        print("(데이터 없음 — 로컬 DB가 04/12까지인 경우)")
        return

    msgs_by_channel: dict[str, list[dict]] = {}
    for m in msgs:
        msgs_by_channel.setdefault(m["channel_name"], []).append(m)
    print(f"채널: {len(msgs_by_channel)}개")

    # KIS 사전 주입: 04/14는 과거이므로 DB 캐시에서 가져오기 (실시간 호출 X — 시점 불일치 방지)
    snap = await get_snapshot(target_date, "KR") or ""
    if snap:
        print(f"KIS 스냅샷 (DB 캐시 04/14 KR) 있음:\n{snap}")
    else:
        print("⚠️ 04/14 KR 스냅샷 DB 캐시 없음 — 그래서 04/14 자동 요약이 환각 났던 원인")
        print("   → 새 코드는 04/14 19시 시점 호출 실패 시 진단 로그 + 가드 작동")

    # 채널 주목 종목 (오늘 시점 KIS 호출 — 시점 차이 있음을 인지)
    print("\n[종목 사전 주입은 오늘(04/15) 시점 KIS 시세 — 04/14 분위기 검증용]")
    top = await build_top_kr_stocks_snapshot(msgs, top_n=8)
    print(top if top else "(빈 결과)")

    date_ctx = build_date_context()
    system, prompt = build_summary_prompt(target_date, msgs_by_channel)
    prefix = date_ctx
    if snap:
        prefix += "\n" + snap
    if top:
        prefix += "\n" + top
    full_prompt = prefix + "\n" + prompt
    print(f"\n프롬프트: system {len(system):,}자 / prompt {len(full_prompt):,}자")
    print("LLM 호출 중...")
    answer = await generate(full_prompt, None, system=system)
    print(f"\n--- LLM 응답 ({len(answer):,}자) ---")
    print(answer)


async def us_summary_apr14_night():
    _sep("[B] 04/14 야간 미국 시장 요약 재현")
    yesterday = date(2026, 4, 14)
    today = date(2026, 4, 15)
    start_dt = datetime.combine(yesterday, datetime.min.time()).replace(hour=19, tzinfo=KST)
    end_dt = datetime.combine(today, datetime.min.time()).replace(hour=7, tzinfo=KST)
    excluded = await get_excluded_ids()

    msgs = await get_messages_by_datetime_range_hybrid(
        start_ts=start_dt.isoformat(),
        end_ts=end_dt.isoformat(),
        legacy_start_date=yesterday,
        legacy_end_date=yesterday,
        excluded_channel_ids=excluded,
    )
    msgs = preprocess_messages(msgs)
    print(f"04/14 야간 메시지: {len(msgs)}건 (범위: {start_dt} ~ {end_dt})")
    if not msgs:
        print("(데이터 없음)")
        return

    snap = await get_snapshot(today, "US") or ""
    if snap:
        print(f"\nKIS 스냅샷 (DB 캐시 04/15 US) 있음:\n{snap}")
    else:
        print("\n⚠️ 04/15 US 스냅샷 DB 캐시 없음")

    print("\n[채널 주목 미국 종목 사전 주입]")
    top = await build_top_us_stocks_snapshot(msgs, top_n=8)
    print(top if top else "(빈 결과)")

    date_ctx = build_date_context()
    system, prompt = build_us_summary_prompt(msgs)
    prefix = date_ctx
    if snap:
        prefix += "\n" + snap
    if top:
        prefix += "\n" + top
    full_prompt = prefix + "\n" + prompt
    print(f"\n프롬프트: system {len(system):,}자 / prompt {len(full_prompt):,}자")
    print("LLM 호출 중...")
    answer = await generate(full_prompt, None, system=system)
    print(f"\n--- LLM 응답 ({len(answer):,}자) ---")
    print(answer)


async def chat_questions():
    """문제됐던 질문들 재실행."""
    _sep("[C] /chat 자유 질문 (이전에 환각/빈약 답변이 났던 질문들)")
    excluded = await get_excluded_ids()
    today = date.today()

    questions = [
        "도널드 J. 트럼프 대통령 채널을 오늘 데이터 기준으로 요약해줘 10줄 이내로",
        "D램이랑 낸드 가격 그래프 데이터 있는 채널있어?",
        "30일 데이터 D램 낸드 가격 동향",
        "트리플아이 채널 오늘 데이터 기준으로 10줄 이내로 요약해줘",
    ]

    for i, q in enumerate(questions, 1):
        print(f"\n────────── Q{i}: {q} ──────────")
        intent = await extract_query_intent(q)
        print(f"추출: keywords={intent.keywords}, days={intent.days}, channel={intent.channel!r}")

        candidates = await search_messages_advanced(
            keywords=intent.keywords,
            days=intent.days,
            channel_hint=intent.channel,
            excluded_channel_ids=excluded,
            limit=900,
        )
        selected = _apply_budget(candidates)
        print(f"검색: 후보 {len(candidates)} → 선별 {len(selected)}건")

        if not selected:
            print("(데이터 없음)")
            continue

        system, prompt = build_chat_prompt(q, selected, today=today)
        print(f"프롬프트: {len(prompt):,}자")
        answer = await generate(prompt, None, system=system)
        print(f"\n--- 응답 ({len(answer):,}자) ---")
        print(answer)


async def main():
    await init_db(config.DB_PATH)
    try:
        await kr_summary_apr14()
        await us_summary_apr14_night()
        await chat_questions()
        _sep("✅ 모든 테스트 완료")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
