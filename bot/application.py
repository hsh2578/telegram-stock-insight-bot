from telethon import TelegramClient, events
from bot.handlers.summary import summary_handler
from bot.handlers.chat import chat_handler
from bot.handlers.channels import channels_handler, exclude_handler, include_handler
from bot.handlers.status import status_handler
from bot.handlers.refresh import refresh_handler
from bot.handlers.watch import watch_handler, unwatch_handler, watched_handler, watchclear_handler
from bot.handlers.weekly import weekly_handler
from bot.handlers.stock import stock_handler
from bot.handlers.news import news_handler, analyze_handler
from bot.handlers.hotissue import hotissue_handler
import config
from utils.logger import logger


def register_handlers(client: TelegramClient) -> None:
    allowed = config.ALLOWED_USER_ID

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/start'))
    async def start(event):
        await event.respond(
            "✅ 봇이 정상 작동 중입니다!\n\n"
            "/channels - 팔로우 채널 목록\n"
            "/summary 2026-03-12 - 하루 요약\n"
            "/weekly 2026-03-06 2026-03-12 - 기간 종합 요약\n"
            "/stock 삼성전자 - 종목 투자포인트 분석\n"
            "/hotissue - 오늘 주요 핫이슈 (여러 채널 공통 언급)\n"
            "/news [URL] - 뉴스 기사 투자 분석\n"
            "/analyze [텍스트] - 텍스트 직접 분석\n"
            "/status - 현재 상태\n"
            "일반 텍스트 - 자유 질문"
        )

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/channels'))
    async def channels(event):
        await channels_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/exclude'))
    async def exclude(event):
        await exclude_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/include'))
    async def include(event):
        await include_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/status'))
    async def status(event):
        await status_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/refresh'))
    async def refresh(event):
        await refresh_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/watch\b'))
    async def watch(event):
        await watch_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/unwatch'))
    async def unwatch(event):
        await unwatch_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/watched'))
    async def watched(event):
        await watched_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/watchclear'))
    async def watchclear(event):
        await watchclear_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/weekly'))
    async def weekly(event):
        await weekly_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/stock'))
    async def stock(event):
        await stock_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/hotissue'))
    async def hotissue(event):
        await hotissue_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/news'))
    async def news(event):
        await news_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/analyze'))
    async def analyze(event):
        await analyze_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed, pattern=r'^/summary'))
    async def summary(event):
        await summary_handler(client, event)

    @client.on(events.NewMessage(from_users=allowed))
    async def chat(event):
        text = event.raw_text.strip()
        if text.startswith('/'):
            return
        await chat_handler(client, event)

    logger.info("봇 핸들러 등록 완료")
