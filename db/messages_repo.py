from __future__ import annotations
from datetime import date
from db.connection import get_db


async def insert_message(
    channel_id: int,
    channel_name: str,
    message_id: int,
    msg_date: str,
    text: str | None,
    has_media: bool,
    image_path: str | None = None,
    timestamp: str | None = None,
) -> None:
    db = await get_db()
    await db.execute(
        """
        INSERT OR IGNORE INTO messages
            (channel_id, channel_name, message_id, date, timestamp, text, has_media, image_path)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            channel_id,
            channel_name,
            message_id,
            msg_date,
            timestamp,
            text,
            int(has_media),
            image_path,
        ),
    )
    await db.commit()


async def update_image_path(channel_id: int, message_id: int, image_path: str) -> None:
    db = await get_db()
    await db.execute(
        "UPDATE messages SET image_path = ? WHERE channel_id = ? AND message_id = ?",
        (image_path, channel_id, message_id),
    )
    await db.commit()


async def get_messages_by_date(target_date: date, excluded_channel_ids: set[int]) -> list[dict]:
    db = await get_db()
    date_str = target_date.isoformat()
    async with db.execute(
        "SELECT * FROM messages WHERE date = ? ORDER BY channel_id, message_id",
        (date_str,),
    ) as cursor:
        rows = await cursor.fetchall()

    return [
        dict(row)
        for row in rows
        if row["channel_id"] not in excluded_channel_ids
    ]


async def get_messages_by_date_range(
    start_date: date, end_date: date, excluded_channel_ids: set[int]
) -> list[dict]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM messages WHERE date >= ? AND date <= ? ORDER BY date, channel_id, message_id",
        (start_date.isoformat(), end_date.isoformat()),
    ) as cursor:
        rows = await cursor.fetchall()

    return [
        dict(row)
        for row in rows
        if row["channel_id"] not in excluded_channel_ids
    ]


async def get_messages_by_datetime_range_hybrid(
    start_ts: str,
    end_ts: str,
    legacy_start_date: date,
    legacy_end_date: date,
    excluded_channel_ids: set[int],
) -> list[dict]:
    """하이브리드 시간 범위 쿼리.

    - 타임스탬프가 있는 신규 데이터: start_ts <= timestamp < end_ts 로 정확히 필터링
    - 타임스탬프가 NULL인 레거시 데이터: legacy_start_date <= date <= legacy_end_date 로 날짜 필터링

    주말 요약(금 19시 ~ 월 06시)에 사용. legacy는 토~일로 지정하여 금요일 낮 중복 회피.

    Args:
        start_ts: ISO 8601 포함 타임존, 예: '2026-04-10T19:00:00+09:00'
        end_ts:   ISO 8601 포함 타임존, 예: '2026-04-13T06:00:00+09:00'
        legacy_start_date: 레거시 데이터 날짜 범위 시작 (예: 토요일)
        legacy_end_date:   레거시 데이터 날짜 범위 끝 (예: 일요일)
    """
    db = await get_db()
    async with db.execute(
        """
        SELECT * FROM messages
        WHERE (
            (timestamp IS NOT NULL AND timestamp >= ? AND timestamp < ?)
            OR
            (timestamp IS NULL AND date >= ? AND date <= ?)
        )
        ORDER BY COALESCE(timestamp, date || 'T00:00:00+09:00'), channel_id, message_id
        """,
        (
            start_ts,
            end_ts,
            legacy_start_date.isoformat(),
            legacy_end_date.isoformat(),
        ),
    ) as cursor:
        rows = await cursor.fetchall()

    return [
        dict(row)
        for row in rows
        if row["channel_id"] not in excluded_channel_ids
    ]


async def get_existing_message_ids(channel_id: int, date_str: str) -> set[int]:
    db = await get_db()
    async with db.execute(
        "SELECT message_id FROM messages WHERE channel_id = ? AND date = ?",
        (channel_id, date_str),
    ) as cursor:
        rows = await cursor.fetchall()
    return {row["message_id"] for row in rows}


async def search_messages_by_keyword(keyword: str, days: int = 7) -> list[dict]:
    """키워드가 포함된 최근 N일치 메시지 검색"""
    from datetime import date, timedelta
    start_date = (date.today() - timedelta(days=days - 1)).isoformat()
    db = await get_db()
    async with db.execute(
        "SELECT * FROM messages WHERE date >= ? AND text LIKE ? ORDER BY date, channel_id, message_id",
        (start_date, f"%{keyword}%"),
    ) as cursor:
        rows = await cursor.fetchall()
    return [dict(row) for row in rows]


async def search_messages_advanced(
    keywords: list[str],
    days: int,
    channel_hint: str | None = None,
    excluded_channel_ids: set[int] | None = None,
    limit: int = 1000,
) -> list[dict]:
    """다중 키워드 OR + 채널명 LIKE + 날짜 범위 + 제외 채널 필터.

    - 키워드 비어있으면 텍스트 필터 없이 날짜·채널만 적용 (채널 전체 요약 케이스)
    - 매치된 키워드 수로 내림차순 + timestamp 내림차순 정렬 → 상위 limit개 반환
    - channel_hint는 channel_name LIKE '%hint%' (부분 매칭)
    - text IS NOT NULL 조건으로 이미지 전용 메시지 제외
    """
    from datetime import date, timedelta

    start_date = (date.today() - timedelta(days=max(days - 1, 0))).isoformat()
    db = await get_db()

    params: list = [start_date]
    where = ["date >= ?", "text IS NOT NULL", "text != ''"]

    if channel_hint:
        # 채널명 띄어쓰기 무시 매칭: "트리플아이" → "트리플 아이 - Insight..." 매칭 가능
        # SQLite REPLACE로 양쪽 공백 제거 후 LIKE
        where.append("REPLACE(channel_name, ' ', '') LIKE ?")
        params.append(f"%{channel_hint.replace(' ', '')}%")

    if keywords:
        kw_clauses = ["text LIKE ?" for _ in keywords]
        where.append("(" + " OR ".join(kw_clauses) + ")")
        for kw in keywords:
            params.append(f"%{kw}%")

        # 매치된 키워드 수 계산용 CASE SUM
        match_score_expr = " + ".join(
            [f"CASE WHEN text LIKE ? THEN 1 ELSE 0 END" for _ in keywords]
        )
        score_params = [f"%{kw}%" for kw in keywords]
    else:
        match_score_expr = "0"
        score_params = []

    sql = f"""
        SELECT *, ({match_score_expr}) AS match_score
        FROM messages
        WHERE {' AND '.join(where)}
        ORDER BY timestamp DESC, date DESC, match_score DESC, message_id DESC
        LIMIT ?
    """
    params = score_params + params + [limit]

    async with db.execute(sql, params) as cursor:
        rows = await cursor.fetchall()

    excluded = excluded_channel_ids or set()
    return [dict(row) for row in rows if row["channel_id"] not in excluded]


async def get_latest_message_id(channel_id: int) -> int | None:
    """채널의 가장 최근 수집된 메시지 ID (증분 수집용)"""
    db = await get_db()
    async with db.execute(
        "SELECT MAX(message_id) as max_id FROM messages WHERE channel_id = ?",
        (channel_id,),
    ) as cursor:
        row = await cursor.fetchone()
    return row["max_id"] if row and row["max_id"] else None
