"""Telegram 실물 메시지 수 정확 측정 via message_id 차이.

FloodWait iter 없이 GetHistoryRequest 2회로 끝. 빠르고 정확.
- 최신 message_id
- 30일 전 시점의 message_id
- 차이 = 30일간 생성된 메시지 수 (삭제분 제외, 보통 ±1%)

사용 전: sudo systemctl stop telegram-bot
실행: PYTHONPATH=. venv/bin/python scripts/verify_channel_ids.py
사용 후: sudo systemctl start telegram-bot
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from telethon.tl.functions.messages import GetHistoryRequest
from crawler.client import init_userbot, stop_userbot
from crawler.channel_fetcher import get_active_channels
from db.connection import init_db, close_db
import config

KST = timezone(timedelta(hours=9))


async def get_id_at(client, entity, offset_dt=None):
    """offset_dt 시점 근처의 message_id. offset_dt=None이면 최신."""
    result = await client(GetHistoryRequest(
        peer=entity,
        offset_id=0,
        offset_date=offset_dt,
        add_offset=0,
        limit=1,
        max_id=0,
        min_id=0,
        hash=0,
    ))
    total = result.count
    mid = result.messages[0].id if result.messages else None
    return mid, total


async def main() -> None:
    await init_db(config.DB_PATH)
    client = await init_userbot()
    conn = sqlite3.connect(config.DB_PATH)
    try:
        channels = await get_active_channels(client)
        since_dt = datetime.now(KST) - timedelta(days=30)
        since_str = since_dt.strftime("%Y-%m-%d")

        print(f"=== Telegram 실물 30일 vs DB (message_id 차이 기반) ===")
        print(f"{'채널명':<30} {'TG total':>8} {'TG 30d':>7} {'DB 30d':>7} {'커버':>6}")
        print("-" * 65)

        results = []
        for ch in channels:
            name = ch["name"][:28]
            try:
                entity = await client.get_entity(ch["id"])
                latest_id, total = await get_id_at(client, entity, offset_dt=None)
                since_id, _ = await get_id_at(client, entity, offset_dt=since_dt)
                if latest_id is None:
                    print(f"{name:<30} {'?':>8} {'?':>7} {'?':>7} {'-':>6}")
                    continue
                since_id = since_id or 0
                tg30 = max(latest_id - since_id, 0)

                db30 = conn.execute(
                    "SELECT COUNT(*) FROM messages WHERE channel_id=? AND date>=?",
                    (ch["id"], since_str),
                ).fetchone()[0]

                pct = (db30 / tg30 * 100) if tg30 else 100.0
                print(f"{name:<30} {total:>8} {tg30:>7} {db30:>7} {pct:>5.0f}%")
                results.append((name, total, tg30, db30, pct))
                await asyncio.sleep(0.3)
            except Exception as e:
                print(f"{name:<30} ERR: {e}")

        print("-" * 65)
        tot_tg30 = sum(r[2] for r in results)
        tot_db30 = sum(r[3] for r in results)
        pct = (tot_db30 / tot_tg30 * 100) if tot_tg30 else 0
        print(f"{'합계':<30} {'':>8} {tot_tg30:>7} {tot_db30:>7} {pct:>5.0f}%")

    finally:
        conn.close()
        await stop_userbot()
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
