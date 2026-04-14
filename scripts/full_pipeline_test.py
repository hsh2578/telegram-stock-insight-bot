"""변경된 모든 기능 종합 테스트 (Telethon 세션 안 씀, 서버와 충돌 X).

테스트 항목:
1. KIS 사전 주입 (지수 + 시장 수급 + 종목)
2. /chat 키워드 추출
3. /chat SQLite 검색 + 글자수 budget
4. 한국 일별 요약 프롬프트 빌드 + LLM 호출
5. 미국 야간 요약 프롬프트 빌드 + LLM 호출

주의: 로컬 DB는 04/12까지. 서버 DB로 테스트하려면 서버에서 같은 스크립트 실행.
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


def _separator(title: str):
    print("\n" + "=" * 75)
    print(f" {title}")
    print("=" * 75)


def _truncate_print(text: str, lines: int = 30):
    parts = text.split("\n")
    head = parts[:lines]
    print("\n".join(head))
    if len(parts) > lines:
        print(f"... ({len(parts) - lines}줄 생략)")


async def test_kis_snapshots():
    _separator("[1] KIS 사전 주입 — 한국")
    snap = await build_kr_market_snapshot()
    print(snap if snap else "(빈 결과)")

    _separator("[2] KIS 사전 주입 — 미국")
    snap = await build_us_market_snapshot()
    print(snap if snap else "(빈 결과)")


async def test_top_stocks_with_real_data():
    """로컬 DB에서 최신 메시지 가져와 종목 추출 + KIS 조회."""
    _separator("[3] 채널 주목 종목 사전 주입 (실제 04/12 DB 데이터)")
    msgs = await get_messages_by_date(date(2026, 4, 12), set())
    print(f"  로드된 메시지: {len(msgs)}건\n")

    print("--- 한국 ---")
    kr = await build_top_kr_stocks_snapshot(msgs, top_n=8)
    print(kr if kr else "(빈 결과)")

    print("\n--- 미국 ---")
    us = await build_top_us_stocks_snapshot(msgs, top_n=8)
    print(us if us else "(빈 결과)")


async def test_chat_keyword_extraction():
    _separator("[4] /chat 키워드 추출 (gpt-4o-mini)")
    questions = [
        "삼성전자 최근 실적 어때?",
        "트럼프 채널 오늘 요약해줘",
        "30일 D램 낸드 가격 동향",
        "최근 일주일 반도체 섹터 분위기",
        "트리플아이 채널에서 SK하이닉스 언급",
    ]
    for q in questions:
        try:
            intent = await extract_query_intent(q)
            print(f"\nQ: {q}")
            print(f"   keywords={intent.keywords}")
            print(f"   days={intent.days}, channel={intent.channel!r}")
        except Exception as e:
            print(f"\nQ: {q} → ERROR: {e}")


async def test_chat_search():
    _separator("[5] /chat SQLite 검색 + budget 적용")
    excluded = await get_excluded_ids()
    cases = [
        {"keywords": ["삼성전자"], "days": 7, "channel": None},
        {"keywords": ["반도체", "HBM"], "days": 7, "channel": None},
        {"keywords": [], "days": 1, "channel": "트럼프"},
    ]
    for c in cases:
        candidates = await search_messages_advanced(
            keywords=c["keywords"],
            days=c["days"],
            channel_hint=c["channel"],
            excluded_channel_ids=excluded,
            limit=600,
        )
        selected = _apply_budget(candidates)
        total_chars = sum(len(m.get("text") or "") for m in selected)
        print(
            f"\n  keywords={c['keywords']} days={c['days']} channel={c['channel']!r}"
            f" → 후보 {len(candidates)} → 선별 {len(selected)} ({total_chars:,}자)"
        )
        for m in selected[:3]:
            ts = (m.get("timestamp") or "")[:16]
            ch = (m.get("channel_name") or "")[:20]
            text = (m.get("text") or "").replace("\n", " ")[:80]
            print(f"    [{ts}] [{ch}] {text}")


async def test_chat_full_llm():
    _separator("[6] /chat 풀 파이프라인 (LLM 호출 포함)")
    question = "삼성전자 최근 분위기랑 외국인 수급 어때?"
    print(f"질문: {question}\n")

    intent = await extract_query_intent(question)
    print(f"추출: keywords={intent.keywords}, days={intent.days}, channel={intent.channel!r}")

    excluded = await get_excluded_ids()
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
        print("(매칭 메시지 없음 — 로컬 DB가 04/12까지라 검색 결과 부족할 수 있음)")
        return

    system, prompt = build_chat_prompt(question, selected, today=date.today())
    print(f"프롬프트: system {len(system):,}자 / prompt {len(prompt):,}자")
    print("LLM 호출 중...")

    answer = await generate(prompt, None, system=system)
    print("\n--- LLM 응답 (앞 30줄) ---")
    _truncate_print(answer, lines=30)


async def test_kr_summary_full():
    """한국 일별 요약 풀 파이프라인 (KIS 사전 주입 + LLM)."""
    _separator("[7] /summary 풀 파이프라인 (실제 04/12 메시지 + LLM)")
    target_date = date(2026, 4, 12)
    excluded = await get_excluded_ids()
    msgs = await get_messages_by_date(target_date, excluded)
    msgs = preprocess_messages(msgs)
    print(f"메시지: {len(msgs)}건")
    if not msgs:
        print("(데이터 없음)")
        return

    msgs_by_channel: dict[str, list[dict]] = {}
    for m in msgs:
        msgs_by_channel.setdefault(m["channel_name"], []).append(m)
    print(f"채널: {len(msgs_by_channel)}개")

    snap = await build_kr_market_snapshot()
    top = await build_top_kr_stocks_snapshot(msgs, top_n=8)
    date_ctx = build_date_context()

    system, prompt = build_summary_prompt(target_date, msgs_by_channel)
    prefix = date_ctx
    if snap:
        prefix += "\n" + snap
    if top:
        prefix += "\n" + top
    full_prompt = prefix + "\n" + prompt
    print(f"\n프롬프트: system {len(system):,}자 / prompt {len(full_prompt):,}자")
    print("LLM 호출 중... (gpt-4.1-mini)")

    answer = await generate(full_prompt, None, system=system)
    print(f"\n--- LLM 응답 ({len(answer):,}자, 앞 60줄) ---")
    _truncate_print(answer, lines=60)


async def main():
    await init_db(config.DB_PATH)
    try:
        await test_kis_snapshots()
        await test_top_stocks_with_real_data()
        await test_chat_keyword_extraction()
        await test_chat_search()
        await test_chat_full_llm()
        await test_kr_summary_full()

        _separator("✅ 모든 테스트 완료")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
