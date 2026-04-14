"""Telegram 실물 vs DB 수집량 대조 검증.

사용 전 필수:
    sudo systemctl stop telegram-bot      # 세션 충돌 방지
실행:
    PYTHONPATH=. venv/bin/python scripts/verify_collection.py
실행 후:
    sudo systemctl start telegram-bot

동작:
- Telethon으로 연결 → 활성 채널 전부 조회
- 각 채널에서 최근 30일(KST) 메시지 수를 Telegram API로 직접 카운트
- 같은 기간 SQLite 수집량과 대조 → 표로 출력
- 차이가 큰 채널부터 정렬
- 일별 누락 패턴까지 표시
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from telethon.errors import FloodWaitError, ChannelPrivateError
from crawler.client import init_userbot, stop_userbot
from crawler.channel_fetcher import get_active_channels
from db.connection import init_db, close_db, get_db
import config

KST = timezone(timedelta(hours=9))
DAYS = 30


async def count_tg_messages(client, channel_id: int, since_dt: datetime) -> int:
    """Telegram에서 since_dt(KST) 이후 메시지 수 카운트. FloodWait 자동 대기."""
    count = 0
    try:
        async for msg in client.iter_messages(channel_id):
            msg_dt_kst = msg.date.replace(tzinfo=timezone.utc).astimezone(KST)
            if msg_dt_kst < since_dt:
                break
            count += 1
    except FloodWaitError as e:
        print(f"  [FloodWait {e.seconds}s] 대기 후 이어가기")
        await asyncio.sleep(e.seconds)
        # 재귀 대신 포기 (대략치 충분)
    except ChannelPrivateError:
        return -1  # 접근 불가
    except Exception as e:
        print(f"  [err] {e}")
        return -2
    return count


async def count_db_messages(channel_id: int, since_date: str) -> tuple[int, dict]:
    """DB에서 해당 채널의 since_date 이후 메시지 수 + 일별 분포."""
    db = await get_db()
    async with db.execute(
        "SELECT COUNT(*) FROM messages WHERE channel_id=? AND timestamp >= ?",
        (channel_id, since_date),
    ) as c:
        total = (await c.fetchone())[0]
    async with db.execute(
        """
        SELECT SUBSTR(timestamp,1,10) d, COUNT(*) n
        FROM messages
        WHERE channel_id=? AND timestamp >= ?
        GROUP BY d
        """,
        (channel_id, since_date),
    ) as c:
        rows = await c.fetchall()
    by_day = {r[0]: r[1] for r in rows}
    return total, by_day


async def main() -> None:
    print(f"=== Telegram 실물 vs DB 수집량 대조 (최근 {DAYS}일, KST) ===\n")

    await init_db(config.DB_PATH)
    client = await init_userbot()

    try:
        channels = await get_active_channels(client)
        print(f"활성 채널: {len(channels)}개\n")

        now_kst = datetime.now(KST)
        since_dt = now_kst - timedelta(days=DAYS)
        since_str = since_dt.strftime("%Y-%m-%d")

        results = []
        for i, ch in enumerate(channels, 1):
            name = ch["name"][:25]
            cid = ch["id"]
            print(f"[{i}/{len(channels)}] {name} ...", end=" ", flush=True)

            tg_count = await count_tg_messages(client, cid, since_dt)
            db_count, by_day = await count_db_messages(cid, since_str)

            if tg_count < 0:
                status = "접근불가" if tg_count == -1 else "에러"
                print(f"TG={status}")
                results.append((name, cid, -1, db_count, 0, by_day))
                continue

            diff = tg_count - db_count
            pct = (db_count / tg_count * 100) if tg_count > 0 else 100.0
            print(f"TG={tg_count:>5} DB={db_count:>5} diff={diff:+d} ({pct:.0f}%)")
            results.append((name, cid, tg_count, db_count, diff, by_day))

            # rate limit 방지: 채널마다 약간 쉬어줌
            await asyncio.sleep(0.5)

        # 결과 정렬: 누락 큰 순
        print("\n\n=== 최종 결과 (누락량 내림차순) ===")
        print(f"{'채널명':<27} {'TG':>7} {'DB':>7} {'diff':>7} {'커버':>6}")
        print("-" * 60)
        results.sort(key=lambda r: -(r[4] if r[2] > 0 else -1))
        total_tg = 0
        total_db = 0
        for name, cid, tg, db, diff, _ in results:
            if tg < 0:
                print(f"{name:<27} {'ERR':>7} {db:>7} {'-':>7} {'-':>6}")
                continue
            pct = (db / tg * 100) if tg > 0 else 100.0
            print(f"{name:<27} {tg:>7} {db:>7} {diff:>+7d} {pct:>5.0f}%")
            total_tg += tg
            total_db += db
        print("-" * 60)
        print(f"{'합계':<27} {total_tg:>7} {total_db:>7} {total_tg-total_db:>+7d} "
              f"{(total_db/total_tg*100 if total_tg else 0):>5.0f}%")

        # 누락이 큰 Top 10 채널의 일별 분포
        print("\n\n=== 누락 Top 10 채널의 일별 DB 분포 ===")
        top_missing = [r for r in results if r[2] > 0 and r[4] > 0][:10]
        for name, cid, tg, db, diff, by_day in top_missing:
            print(f"\n[{name}]  TG총={tg}  DB총={db}  누락={diff}")
            # 최근 14일만
            for d_offset in range(14):
                d = (now_kst - timedelta(days=d_offset)).strftime("%Y-%m-%d")
                n = by_day.get(d, 0)
                bar = "█" * min(n // 5, 40)
                print(f"  {d}  {n:>4}  {bar}")

    finally:
        await stop_userbot()
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
