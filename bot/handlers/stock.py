"""종목 분석 명령어 핸들러.

처리 흐름:
1. 사용자가 /stock [종목명] 또는 /stock [6자리코드] 입력
2. 종목명 → 종목코드 매핑 (stock_resolver)
3. 병렬 실행:
   a) 채널 데이터 검색 (messages_repo.search_messages_by_keyword)
   b) KIS 실시간 스냅샷 (kis_service.get_stock_snapshot)
4. 두 소스 합쳐서 build_stock_prompt 호출
5. LLM 응답
"""

import asyncio
from telethon import TelegramClient
from db.messages_repo import search_messages_by_keyword
from crawler.preprocessor import preprocess_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_stock_prompt
from summarizer.kis_service import get_stock_snapshot
from utils.stock_resolver import resolve_stock_code
from bot.formatters import split_message
from utils.logger import logger


async def stock_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await event.respond(
            "종목명 또는 종목코드를 입력하세요.\n"
            "예: /stock 삼성전자\n"
            "예: /stock 005930"
        )
        return

    query = parts[1].strip()
    await event.respond(f"🔍 '{query}' 분석 중...")

    # 1. 종목코드 매핑
    code, canonical_name = resolve_stock_code(query)

    # 2. 병렬 수집: 채널 데이터 + KIS 스냅샷
    async def _fetch_channels():
        raw = await search_messages_by_keyword(query, days=7)
        # canonical 이름이 따로 있으면 그것도 검색해서 합치기
        if canonical_name and canonical_name != query:
            extra = await search_messages_by_keyword(canonical_name, days=7)
            # 중복 제거 (channel_id, message_id 기준)
            seen = {(m["channel_id"], m["message_id"]) for m in raw}
            for m in extra:
                key = (m["channel_id"], m["message_id"])
                if key not in seen:
                    raw.append(m)
                    seen.add(key)
        return preprocess_messages(raw)

    async def _fetch_kis():
        if not code:
            return None
        try:
            return await get_stock_snapshot(code)
        except Exception as e:
            logger.warning(f"KIS 스냅샷 조회 실패 ({code}): {e}")
            return None

    messages, kis_snapshot = await asyncio.gather(_fetch_channels(), _fetch_kis())

    logger.info(
        f"[/stock] query={query!r}, code={code}, "
        f"channel_msgs={len(messages)}, kis={'OK' if kis_snapshot else 'N/A'}"
    )

    # 3. 데이터 검증
    has_channel = bool(messages)
    has_kis = kis_snapshot and not kis_snapshot.get("error")

    if not has_channel and not has_kis:
        msg = f"📭 '{query}' 관련 데이터를 찾지 못했습니다.\n"
        if not code:
            msg += "• 종목 매핑 실패 (하드코딩된 154개 종목 외에는 6자리 코드 입력)\n"
        msg += "• 최근 7일 채널 언급 없음\n"
        msg += "종목명 또는 종목코드를 다시 확인해 주세요."
        await event.respond(msg)
        return

    # 경고 메시지 (한쪽만 있을 때)
    warnings = []
    if not has_kis:
        warnings.append("⚠️ 실시간 시세 데이터 없음 (채널 데이터만으로 분석)")
    if not has_channel:
        warnings.append("⚠️ 최근 채널 언급 없음 (실시간 시세만으로 분석)")

    # 4. 프롬프트 조립 + LLM 호출
    try:
        await acquire()
        system, prompt = build_stock_prompt(
            stock_query=canonical_name or query,
            messages=messages,
            kis_snapshot=kis_snapshot,
        )
        logger.info(f"[/stock] 프롬프트 크기: system={len(system)}, prompt={len(prompt)}")

        answer = await generate(prompt, None, system=system)

        # 경고 메시지 맨 앞에 prepend
        if warnings:
            answer = "\n".join(warnings) + "\n\n" + answer

        for chunk in split_message(answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"종목 분석 오류: {e}")
        await event.respond(f"❌ 오류: {e}")
