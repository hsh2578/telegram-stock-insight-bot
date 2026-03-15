from telethon import TelegramClient
from db.messages_repo import search_messages_by_keyword
from crawler.preprocessor import preprocess_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_stock_prompt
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

    messages = await search_messages_by_keyword(query, days=7)
    messages = preprocess_messages(messages)

    if not messages:
        await event.respond(
            f"📭 최근 7일간 '{query}' 관련 데이터가 없습니다.\n"
            "종목명 또는 종목코드를 다시 확인해 주세요."
        )
        return

    try:
        await acquire()
        system, prompt = build_stock_prompt(query, messages)
        answer = await generate(prompt, None, system=system)

        for chunk in split_message(answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"종목 분석 오류: {e}")
        await event.respond(f"❌ 오류: {e}")
