from datetime import datetime
from zoneinfo import ZoneInfo
from telethon import TelegramClient
from summarizer.rate_limiter import get_status
import config

KST = ZoneInfo("Asia/Seoul")


async def status_handler(client: TelegramClient, event) -> None:
    rate = get_status()
    now = datetime.now(KST)

    next_hour = None
    for h in sorted(config.COLLECT_HOURS):
        if now.hour < h:
            next_hour = h
            break
    if next_hour is None:
        next_hour = config.COLLECT_HOURS[0]

    text = (
        f"📊 시스템 상태\n\n"
        f"⏰ 다음 자동 수집: {next_hour:02d}:00\n"
        f"🤖 LLM 모델: {config.GEMINI_MODEL}\n\n"
        f"📈 Gemini API 사용량\n"
        f"  오늘: {rate['daily_calls']} / {rate['daily_limit']} 회\n"
        f"  이번 분: {rate['minute_calls']} / {rate['minute_limit']} 회"
    )
    await event.respond(text)
