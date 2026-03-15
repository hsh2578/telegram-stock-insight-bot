from datetime import date, timedelta
from telethon import TelegramClient
from db.messages_repo import get_messages_by_date
from db.excluded_channels_repo import get_excluded_ids
from crawler.preprocessor import preprocess_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_chat_prompt
from bot.formatters import split_message
from utils.date_parser import date_range
from utils.logger import logger


async def chat_handler(client: TelegramClient, event) -> None:
    question = event.raw_text.strip()
    if not question:
        return

    await event.respond("🤔 분석 중...")

    excluded_ids = await get_excluded_ids()
    today = date.today()
    days = date_range(today - timedelta(days=6), today)

    all_messages = []
    for d in days:
        msgs = await get_messages_by_date(d, excluded_ids)
        all_messages.extend(msgs)

    all_messages = preprocess_messages(all_messages)

    if not all_messages:
        await event.respond(
            "최근 7일간 수집된 데이터가 없습니다.\n"
            "/summary 오늘날짜 로 먼저 데이터를 수집해 주세요."
        )
        return

    try:
        await acquire()
        system, prompt = build_chat_prompt(question, all_messages)
        answer = await generate(prompt, system=system)

        for chunk in split_message(answer):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"자유 질문 처리 오류: {e}")
        await event.respond(f"❌ 오류: {e}")
