from __future__ import annotations
"""KIS 시장 스냅샷 캐시 저장/조회.

자동 스케줄에서 매일 생성되는 KIS 스냅샷(지수·환율·시장 수급 등)을 DB에 저장해
과거 날짜 수동 요약 시 같은 날짜의 스냅샷을 재사용할 수 있게 한다.

market: 'KR' (한국장) 또는 'US' (미국장)
"""

import json
from datetime import date, datetime
from db.connection import get_db


async def save_snapshot(
    target_date: date,
    market: str,
    snapshot_text: str,
    raw: dict | None = None,
) -> None:
    """스냅샷 저장 (동일 date+market 있으면 덮어씀)."""
    if not snapshot_text or not snapshot_text.strip():
        return
    db = await get_db()
    await db.execute(
        """
        INSERT OR REPLACE INTO market_snapshots
            (date, market, snapshot_text, raw_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            target_date.isoformat(),
            market.upper(),
            snapshot_text,
            json.dumps(raw, ensure_ascii=False) if raw else None,
            datetime.now().isoformat(),
        ),
    )
    await db.commit()


async def get_snapshot(target_date: date, market: str) -> str | None:
    """해당 날짜·시장의 스냅샷 텍스트. 없으면 None."""
    db = await get_db()
    async with db.execute(
        "SELECT snapshot_text FROM market_snapshots WHERE date = ? AND market = ?",
        (target_date.isoformat(), market.upper()),
    ) as cursor:
        row = await cursor.fetchone()
    return row[0] if row else None
