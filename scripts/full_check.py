"""서버 DB 상태 종합 점검. 사용: PYTHONPATH=. venv/bin/python scripts/full_check.py"""
import sqlite3
from pathlib import Path

DB = Path("data/telegram_summary.db")

def q(conn, sql):
    return conn.execute(sql).fetchall()

def header(title):
    print(f"\n=== {title} ===")

def main():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    header("[1] 테이블 목록")
    for r in q(conn, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        print(" -", r["name"])

    header("[2] messages MAX/MIN timestamp")
    for r in q(conn, "SELECT MAX(timestamp) mx, MIN(timestamp) mn, COUNT(*) cnt FROM messages"):
        print(f" total={r['cnt']}  min={r['mn']}  max={r['mx']}")

    header("[3] 최근 30일 일별 수집량")
    rows = q(conn, """
        SELECT SUBSTR(timestamp,1,10) d, COUNT(*) n
        FROM messages
        WHERE timestamp >= '2026-03-16'
        GROUP BY d
        ORDER BY d DESC
    """)
    for r in rows:
        print(f" {r['d']}  {r['n']:>6}")

    header("[4] 오늘(04/15) 수집 여부 / 시간대별")
    for r in q(conn, """
        SELECT SUBSTR(timestamp,12,2) h, COUNT(*) n
        FROM messages
        WHERE timestamp LIKE '2026-04-15%'
        GROUP BY h ORDER BY h
    """):
        print(f" {r['h']}시  {r['n']:>4}")

    header("[5] market_snapshots 상태")
    try:
        for r in q(conn, "SELECT COUNT(*) cnt, MIN(date) mn, MAX(date) mx FROM market_snapshots"):
            print(f" count={r['cnt']}  min={r['mn']}  max={r['mx']}")
        for r in q(conn, "SELECT date, market, SUBSTR(created_at,1,19) ca FROM market_snapshots ORDER BY created_at DESC LIMIT 10"):
            print(f"   {r['date']}  {r['market']:>3}  {r['ca']}")
    except Exception as e:
        print(" 테이블 없음 또는 에러:", e)

    header("[6] summaries 최근 10건")
    for r in q(conn, "SELECT date, SUBSTR(created_at,1,19) ca, model_used FROM summaries ORDER BY created_at DESC LIMIT 10"):
        print(f" {r['date']}  {r['ca']}  {r['model_used']}")

    header("[7] 활성 채널 수 / 채널별 최근 메시지")
    for r in q(conn, "SELECT COUNT(DISTINCT channel_id) c FROM messages"):
        print(f" distinct channels = {r['c']}")
    rows = q(conn, """
        SELECT channel_name, MAX(timestamp) last_ts, COUNT(*) n
        FROM messages
        GROUP BY channel_id
        ORDER BY last_ts DESC
        LIMIT 20
    """)
    print(" (최근 활동 상위 20개)")
    for r in rows:
        name = (r["channel_name"] or "")[:30]
        print(f"   {r['last_ts']}  n={r['n']:>5}  {name}")

    header("[8] 임베딩 갭 계산")
    sql_cnt = q(conn, "SELECT COUNT(*) c FROM messages")[0]["c"]
    try:
        import sys
        sys.path.insert(0, ".")
        import asyncio
        from db.vector_store import init_vector_store, count_messages
        async def _c():
            await init_vector_store()
            return await count_messages()
        chroma_cnt = asyncio.run(_c())
        gap = sql_cnt - chroma_cnt
        pct = 100 * gap / sql_cnt if sql_cnt else 0
        print(f" SQLite={sql_cnt}  ChromaDB={chroma_cnt}  gap={gap} ({pct:.1f}% 누락)")
    except Exception as e:
        print(" ChromaDB 조회 실패:", e)

    header("[9] summaries 테이블 04/13~04/15 본문 미리보기")
    for r in q(conn, "SELECT date, SUBSTR(created_at,1,19) ca, SUBSTR(summary_text,1,200) preview FROM summaries WHERE date >= '2026-04-13' ORDER BY created_at DESC"):
        print(f"\n [{r['date']} / {r['ca']}]")
        print(f" {r['preview']}...")

    conn.close()

if __name__ == "__main__":
    main()
