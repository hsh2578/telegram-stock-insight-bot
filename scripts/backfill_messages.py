"""각 채널의 최근 N일 과거 메시지를 Telegram API에서 역방향 수집.

min_id 기반 증분 수집으로는 누락된 채널별 과거 데이터를 일괄 복구한다.
기존 insert_message는 UNIQUE 제약으로 중복 무시되므로 덮어쓰기 걱정 없음.

사용 전:
    sudo systemctl stop telegram-bot   # 세션 충돌 방지
실행:
    PYTHONPATH=. venv/bin/python scripts/backfill_messages.py        # 기본 30일
    PYTHONPATH=. venv/bin/python scripts/backfill_messages.py 14     # 14일만
실행 후:
    sudo systemctl start telegram-bot
"""
from __future__ import annotations

import asyncio
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from telethon.errors import FloodWaitError, ChannelPrivateError
from crawler.client import init_userbot, stop_userbot
from crawler.channel_fetcher import get_active_channels
from crawler.message_fetcher import fetch_channel_messages
from db.connection import init_db, close_db, get_db
import config

KST = timezone(timedelta(hours=9))


async def _db_count(channel_id: int, d: date) -> int:
    db = await get_db()
    async with db.execute(
        "SELECT COUNT(*) FROM messages WHERE channel_id=? AND date=?",
        (channel_id, d.isoformat()),
    ) as c:
        return (await c.fetchone())[0]


async def main(days: int) -> None:
    print(f"=== 최근 {days}일 역방향 백필 (KST) ===\n")
    await init_db(config.DB_PATH)
    client = await init_userbot()

    today = datetime.now(KST).date()
    target_dates = [today - timedelta(days=i) for i in range(days + 1)]  # 오늘 포함 N+1일

    try:
        channels = await get_active_channels(client)
        print(f"활성 채널: {len(channels)}개, 대상 날짜 {len(target_dates)}일\n")

        grand_new = 0
        grand_skip = 0
        for ci, ch in enumerate(channels, 1):
            name = ch["name"][:30]
            print(f"\n[{ci}/{len(channels)}] {name}")
            ch_new = 0
            for d in target_dates:
                before = await _db_count(ch["id"], d)
                try:
                    saved = await fetch_channel_messages(client, ch, d)
                except FloodWaitError as e:
                    print(f"  [{d}] FloodWait {e.seconds}s → 대기")
                    await asyncio.sleep(e.seconds)
                    saved = await fetch_channel_messages(client, ch, d)
                except ChannelPrivateError:
                    print(f"  [{d}] 비공개, 건너뜀")
                    break
                except Exception as e:
                    print(f"  [{d}] 에러: {e}")
                    continue

                after = await _db_count(ch["id"], d)
                new = after - before
                ch_new += new
                skip = saved - new
                if saved:
                    print(f"  [{d}] saved={saved} new={new} dup={skip}")
                grand_new += new
                grand_skip += skip
                await asyncio.sleep(0.3)  # 채널 내 날짜 간 throttle
            print(f"  -> 채널 소계: 신규 {ch_new}건")
            await asyncio.sleep(1.0)  # 채널 간 throttle

        print(f"\n=== 최종 ===")
        print(f"신규 저장 총합: {grand_new}")
        print(f"중복 스킵 총합: {grand_skip}")

    finally:
        await stop_userbot()
        await close_db()


if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    asyncio.run(main(days))
