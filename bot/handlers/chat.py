"""SQLite 키워드 검색 기반 /chat 핸들러 (2026-04-15 재설계).

처리 흐름:
1. 사용자 질문 수신
2. LLM(gpt-4o-mini)로 {keywords, days, channel} 추출
3. SQLite에서 다중 키워드 OR + 채널 LIKE + 날짜 범위 검색
4. 매치 스코어 + timestamp 내림차순 정렬
5. 글자수·건수 상한 내에서 선별
6. build_chat_prompt로 프롬프트 조립 (시간 포맷 [MM-DD HH:MM])
7. LLM(gpt-4.1-mini) 호출 → 분할 전송

ChromaDB 의존 제거. 벡터 임베딩 비용 0. 채널·기간 정확 제어.
"""
from __future__ import annotations

from datetime import date, timedelta
from telethon import TelegramClient
from db.excluded_channels_repo import get_excluded_ids
from db.messages_repo import search_messages_advanced
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.keyword_extractor import extract_query_intent
from summarizer.prompt_builder import build_chat_prompt
from bot.formatters import split_message
from utils.logger import logger
import config


async def chat_handler(client: TelegramClient, event) -> None:
    question = event.raw_text.strip()
    if not question:
        return

    await event.respond("🔍 키워드·날짜·채널 분석 중...")

    # 1. LLM로 질문 의도 파싱
    try:
        intent = await extract_query_intent(question)
    except Exception as e:
        logger.error(f"질문 파싱 실패: {e}")
        await event.respond(f"❌ 질문 분석 실패: {e}")
        return

    logger.info(
        f"[/chat] 질문={question[:40]!r} → "
        f"keywords={intent.keywords}, days={intent.days}, channel={intent.channel!r}"
    )

    # 2. SQLite 검색
    excluded_ids = await get_excluded_ids()
    try:
        # 상한의 2~3배 후보 가져와서 Python에서 글자수 누적 cutoff 적용
        fetch_limit = max(config.CHAT_MSG_COUNT_LIMIT * 3, 1000)
        candidates = await search_messages_advanced(
            keywords=intent.keywords,
            days=intent.days,
            channel_hint=intent.channel,
            excluded_channel_ids=excluded_ids,
            limit=fetch_limit,
        )
    except Exception as e:
        logger.error(f"SQLite 검색 실패: {e}")
        await event.respond(f"❌ DB 검색 실패: {e}")
        return

    if not candidates:
        msg = (
            f"조건에 맞는 메시지를 찾지 못했습니다.\n"
            f"- 키워드: {intent.keywords or '(없음)'}\n"
            f"- 날짜 범위: 최근 {intent.days}일\n"
            f"- 채널: {intent.channel or '전체'}"
        )
        await event.respond(msg)
        return

    # 3. 글자수·건수 이중 상한 + 채널당 상한
    selected = _apply_budget(candidates)
    logger.info(
        f"[/chat] 후보 {len(candidates)}개 → 선별 {len(selected)}개, "
        f"총 {sum(len(m.get('text') or '') for m in selected):,}자"
    )

    # 4. 프롬프트 빌드 + LLM 호출
    today = date.today()
    try:
        await acquire()
        system, prompt = build_chat_prompt(
            user_question=question,
            rag_messages=selected,
            today=today,
        )
        logger.info(
            f"[/chat] 프롬프트 system={len(system):,}자 / prompt={len(prompt):,}자"
        )
        answer = await generate(prompt, system=system)

        if not answer or not answer.strip():
            await event.respond("⚠️ LLM이 빈 응답을 반환했습니다.")
            return

        for chunk in split_message(answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"/chat 처리 오류: {e}")
        await event.respond(f"❌ 오류: {e}")


def _apply_budget(candidates: list[dict]) -> list[dict]:
    """글자수 + 채널당 + 건수 이중 상한 적용.

    candidates는 이미 match_score DESC, timestamp DESC 정렬됨.
    앞에서부터 담되:
    - 총 글자수 CHAT_CHAR_BUDGET 넘으면 중단
    - 건수 CHAT_MSG_COUNT_LIMIT 넘으면 중단
    - 채널당 누적 CHAT_PER_CHANNEL_MAX 넘으면 해당 채널 스킵
    - 개별 메시지 CHAT_MSG_TRUNCATE로 잘라서 집계
    """
    selected: list[dict] = []
    total_chars = 0
    per_channel_chars: dict[int, int] = {}

    for m in candidates:
        if len(selected) >= config.CHAT_MSG_COUNT_LIMIT:
            break

        text = (m.get("text") or "")[: config.CHAT_MSG_TRUNCATE]
        tlen = len(text)
        if tlen == 0:
            continue

        if total_chars + tlen > config.CHAT_CHAR_BUDGET:
            break

        ch_id = m.get("channel_id")
        ch_used = per_channel_chars.get(ch_id, 0)
        if ch_used + tlen > config.CHAT_PER_CHANNEL_MAX:
            continue  # 이 채널 예산 초과 → 스킵하고 다음 메시지

        # 선택 확정 — truncate된 텍스트로 업데이트
        m = dict(m)
        m["text"] = text
        selected.append(m)
        total_chars += tlen
        per_channel_chars[ch_id] = ch_used + tlen

    return selected
