"""실제 DB 상태 진단 (timestamp NULL 포함 전체 집계)."""
import sqlite3

conn = sqlite3.connect("data/telegram_summary.db")
c = conn.cursor()

print("=== [1] 최근 30일 date 기준 일별 (timestamp NULL 포함) ===")
for r in c.execute(
    "SELECT date, COUNT(*), SUM(CASE WHEN timestamp IS NULL THEN 1 ELSE 0 END) "
    "FROM messages WHERE date >= '2026-03-16' GROUP BY date ORDER BY date DESC"
):
    print(f"  {r[0]}  total={r[1]:>5}  null_ts={r[2]:>5}")

print()
print("=== [2] 채널별 30일 합계 Top 20 ===")
for r in c.execute(
    "SELECT channel_name, COUNT(*) FROM messages WHERE date >= '2026-03-16' "
    "GROUP BY channel_id ORDER BY 2 DESC LIMIT 20"
):
    name = (r[0] or "")[:40]
    print(f"  {r[1]:>6}  {name}")

print()
print("=== [3] 전체 timestamp NULL 비율 ===")
r = c.execute(
    "SELECT COUNT(*), SUM(CASE WHEN timestamp IS NULL THEN 1 ELSE 0 END) FROM messages"
).fetchone()
total, nc = r
pct = nc / total * 100 if total else 0
print(f"  total={total}  null={nc}  ({pct:.1f}%)")

print()
print("=== [4] 30일 내 timestamp NULL 비율 ===")
r = c.execute(
    "SELECT COUNT(*), SUM(CASE WHEN timestamp IS NULL THEN 1 ELSE 0 END) "
    "FROM messages WHERE date >= '2026-03-16'"
).fetchone()
total, nc = r
pct = nc / total * 100 if total else 0
print(f"  total={total}  null={nc}  ({pct:.1f}%)")

conn.close()
