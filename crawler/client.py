from __future__ import annotations
import os
from telethon import TelegramClient
import config
from utils.logger import logger

_client: TelegramClient | None = None


async def get_userbot() -> TelegramClient:
    global _client
    if _client is None:
        raise RuntimeError("Userbot이 초기화되지 않았습니다.")
    return _client


async def init_userbot() -> TelegramClient:
    global _client
    os.makedirs(config.SESSIONS_DIR, exist_ok=True)
    session_path = os.path.join(config.SESSIONS_DIR, "userbot")

    _client = TelegramClient(session_path, config.TELEGRAM_API_ID, config.TELEGRAM_API_HASH)
    await _client.start()
    me = await _client.get_me()
    logger.info(f"Userbot 연결 완료: {me.first_name} (ID: {me.id})")
    return _client


async def stop_userbot() -> None:
    global _client
    if _client:
        await _client.disconnect()
        _client = None
