"""RAG + 시간 감쇠 기반 /chat 핸들러.

처리 흐름:
1. 사용자 질문 수신
2. 질문을 OpenAI 임베딩 (text-embedding-3-small)
3. ChromaDB에서 30일(config.CHAT_RAG_DAYS) 범위 벡터 검색
   - top_k × candidate_mult 후보 fetch
   - 시간 감쇠 페널티 적용 (half_life=7일, max_weight=0.3)
   - 상위 top_k(50) 선택
4. build_chat_prompt로 프롬프트 조립 (recent 블록 없음)
5. LLM 호출 (OpenRouter → OpenAI 폴백)
6. 결과 분할 후 전송
"""

from datetime import date, timedelta
from telethon import TelegramClient
from db.excluded_channels_repo import get_excluded_ids
from db.vector_store import search_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.embedder import embed_text
from summarizer.prompt_builder import build_chat_prompt
from bot.formatters import split_message
from utils.logger import logger
import config


async def chat_handler(client: TelegramClient, event) -> None:
    question = event.raw_text.strip()
    if not question:
        return

    await event.respond("🔍 벡터 검색 중...")

    excluded_ids = await get_excluded_ids()
    today = date.today()
    rag_start = today - timedelta(days=config.CHAT_RAG_DAYS - 1)

    # 1. 질문 임베딩
    try:
        query_vec = await embed_text(question)
    except Exception as e:
        logger.error(f"질문 임베딩 실패: {e}")
        await event.respond(f"❌ 질문 임베딩 실패: {e}")
        return

    # 2. 벡터 검색 + 시간 감쇠 재랭킹
    try:
        rag_results = await search_messages(
            query_embedding=query_vec,
            top_k=config.CHAT_TOP_K,
            start_date=rag_start,
            end_date=today,
            excluded_channel_ids=excluded_ids,
            reference_date=today,
            age_half_life_days=config.CHAT_AGE_HALF_LIFE_DAYS,
            age_penalty_weight=config.CHAT_AGE_PENALTY_WEIGHT,
            candidate_mult=config.CHAT_RERANK_CANDIDATE_MULT,
        )
    except Exception as e:
        logger.error(f"벡터 검색 실패: {e}")
        await event.respond(f"❌ 벡터 검색 실패: {e}")
        return

    logger.info(
        f"[/chat] 질문={question[:30]!r}, 결과={len(rag_results)}, "
        f"범위={rag_start}~{today}, 반감기={config.CHAT_AGE_HALF_LIFE_DAYS}일"
    )

    if not rag_results:
        await event.respond(
            f"최근 {config.CHAT_RAG_DAYS}일간 질문과 관련된 데이터가 없습니다.\n"
            "먼저 /status 로 데이터 수집 상태를 확인해 주세요."
        )
        return

    # 3. 프롬프트 조립 + LLM 호출
    try:
        await acquire()
        system, prompt = build_chat_prompt(
            user_question=question,
            rag_messages=rag_results,
            today=today,
        )
        logger.info(
            f"[/chat] 프롬프트 크기: system={len(system)}, prompt={len(prompt)}"
        )
        answer = await generate(prompt, system=system)

        for chunk in split_message(answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"자유 질문 처리 오류: {e}")
        await event.respond(f"❌ 오류: {e}")
