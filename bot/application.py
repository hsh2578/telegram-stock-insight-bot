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
from bot.handlers.us_summary import us_summary_handler
from bot.handlers.weekend import weekend_handler
from bot.handlers.register import register_handler, approval_callback
from db.users_repo import is_approved
import config
from utils.logger import logger


async def _is_allowed(user_id: int) -> bool:
    """관리자(.env) 또는 DB 승인된 사용자인지 확인"""
    if user_id in config.ALLOWED_USER_IDS:
        return True
    return await is_approved(user_id)


async def _check_or_reject(event) -> bool:
    """권한 없으면 안내 메시지 보내고 False 반환"""
    if await _is_allowed(event.sender_id):
        return True
    await event.respond("🔒 등록되지 않은 사용자입니다.\n/register 를 입력해 등록 요청을 보내세요.")
    return False


def register_handlers(client: TelegramClient) -> None:

    # /register - 누구나 사용 가능 (승인 요청)
    @client.on(events.NewMessage(pattern=r'^/register'))
    async def register(event):
        await register_handler(client, event)

    # 승인/거절 버튼 콜백
    @client.on(events.CallbackQuery(pattern=rb'^(approve|reject):'))
    async def approval(event):
        if event.sender_id in config.ALLOWED_USER_IDS:
            await approval_callback(client, event)

    @client.on(events.NewMessage(pattern=r'^/start'))
    async def start(event):
        if not await _check_or_reject(event):
            return
        await event.respond(
            "✅ 봇이 정상 작동 중입니다!\n\n"
            "/channels - 팔로우 채널 목록\n"
            "/summary 2026-03-12 - 하루 요약\n"
            "/weekly 2026-03-06 2026-03-12 - 기간 종합 요약\n"
            "/stock 삼성전자 - 종목 투자포인트 분석\n"
            "/hotissue - 오늘 주요 핫이슈 (여러 채널 공통 언급)\n"
            "/us_summary - 어젯밤 미국 시장 요약\n"
            "/weekend - 주말 시장 종합 요약\n"
            "/news [URL] - 뉴스 기사 투자 분석\n"
            "/analyze [텍스트] - 텍스트 직접 분석\n"
            "/status - 현재 상태\n"
            "/register - 사용자 등록 요청\n"
            "일반 텍스트 - 자유 질문"
        )

    @client.on(events.NewMessage(pattern=r'^/channels'))
    async def channels(event):
        if not await _check_or_reject(event):
            return
        await channels_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/exclude'))
    async def exclude(event):
        if not await _check_or_reject(event):
            return
        await exclude_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/include'))
    async def include(event):
        if not await _check_or_reject(event):
            return
        await include_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/status'))
    async def status(event):
        if not await _check_or_reject(event):
            return
        await status_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/refresh'))
    async def refresh(event):
        if not await _check_or_reject(event):
            return
        await refresh_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/watch\b'))
    async def watch(event):
        if not await _check_or_reject(event):
            return
        await watch_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/unwatch'))
    async def unwatch(event):
        if not await _check_or_reject(event):
            return
        await unwatch_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/watched'))
    async def watched(event):
        if not await _check_or_reject(event):
            return
        await watched_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/watchclear'))
    async def watchclear(event):
        if not await _check_or_reject(event):
            return
        await watchclear_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/weekly'))
    async def weekly(event):
        if not await _check_or_reject(event):
            return
        await weekly_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/stock'))
    async def stock(event):
        if not await _check_or_reject(event):
            return
        await stock_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/hotissue'))
    async def hotissue(event):
        if not await _check_or_reject(event):
            return
        await hotissue_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/us_summary'))
    async def us_summary(event):
        if not await _check_or_reject(event):
            return
        await us_summary_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/weekend'))
    async def weekend(event):
        if not await _check_or_reject(event):
            return
        await weekend_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/news'))
    async def news(event):
        if not await _check_or_reject(event):
            return
        await news_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/analyze'))
    async def analyze(event):
        if not await _check_or_reject(event):
            return
        await analyze_handler(client, event)

    @client.on(events.NewMessage(pattern=r'^/summary'))
    async def summary(event):
        if not await _check_or_reject(event):
            return
        await summary_handler(client, event)

    @client.on(events.NewMessage())
    async def chat(event):
        text = event.raw_text.strip()
        if text.startswith('/'):
            return
        if not await _is_allowed(event.sender_id):
            return
        await chat_handler(client, event)

    logger.info("봇 핸들러 등록 완료")
