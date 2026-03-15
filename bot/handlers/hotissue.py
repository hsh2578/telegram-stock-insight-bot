import re
from datetime import date
from telethon import TelegramClient
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channel_messages
from crawler.preprocessor import preprocess_messages
from db.messages_repo import get_messages_by_date
from db.excluded_channels_repo import get_excluded_ids
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_hotissue_prompt
from bot.formatters import split_message
from utils.logger import logger

URL_PATTERN = re.compile(r'https?://[^\s<>"]+')


def _filter_url_messages(messages: list[dict]) -> list[dict]:
    """URL이 포함된 메시지만 필터링"""
    return [m for m in messages if m.get("text") and URL_PATTERN.search(m["text"])]


async def hotissue_handler(client: TelegramClient, event) -> None:
    parts = event.raw_text.split()[1:]  # /hotissue 이후 인수

    # 날짜 파싱: /hotissue 또는 /hotissue 2026-03-12
    if parts:
        try:
            target_date = date.fromisoformat(parts[0])
        except ValueError:
            await event.respond(
                "날짜 형식이 올바르지 않습니다.\n"
                "예: /hotissue\n"
                "예: /hotissue 2026-03-12"
            )
            return
    else:
        target_date = date.today()

    await event.respond(f"🔥 {target_date} 주요 뉴스 분석 중...")

    channels = await get_active_channels(client)
    excluded_ids = await get_excluded_ids()

    # 메시지 수집 (오늘인 경우 최신 수집)
    if target_date == date.today():
        for channel in channels:
            await fetch_channel_messages(client, channel, target_date)

    messages = await get_messages_by_date(target_date, excluded_ids)
    messages = preprocess_messages(messages)

    if not messages:
        await event.respond(f"📭 {target_date}: 수집된 데이터가 없습니다.")
        return

    # URL 포함 메시지만 필터링
    url_messages = _filter_url_messages(messages)

    if not url_messages:
        await event.respond(f"📭 {target_date}: URL이 포함된 메시지가 없습니다.")
        return

    url_count = len(url_messages)
    channel_count = len({m["channel_name"] for m in url_messages})
    await event.respond(f"📰 URL 포함 메시지 {url_count}건 ({channel_count}개 채널) 분석 중...")

    try:
        await acquire()
        system, prompt = build_hotissue_prompt(target_date, url_messages)
        result = await generate(prompt, None, system=system)

        header = f"🔥 {target_date.strftime('%Y년 %m월 %d일')} 주요 뉴스\n\n"
        for chunk in split_message(header + result):
            await event.respond(chunk)

    except RuntimeError as e:
        await event.respond(f"⚠️ 분석 실패: {e}")
    except Exception as e:
        logger.error(f"hotissue 오류: {e}")
        await event.respond(f"❌ 주요 뉴스 분석 실패: {e}")
