"""로컬 DB를 최신 상태로 빠르게 증분 크롤링."""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from db.connection import init_db, close_db
from crawler.client import init_userbot, stop_userbot
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channels_incremental
import config


async def main():
    await init_db(config.DB_PATH)
    client = await init_userbot()
    try:
        channels = await get_active_channels(client)
        print(f"활성 채널: {len(channels)}개")
        # 최대 4일치까지 끌어오기 (과도한 백필 방지, 증분 위주)
        total = await fetch_channels_incremental(client, channels, max_age_days=4)
        print(f"\n총 신규 메시지: {total}건")
    finally:
        await stop_userbot()
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
