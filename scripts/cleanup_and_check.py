"""04/15 US 스냅샷 캐시 삭제 + 트리플아이 채널 데이터 확인."""
import sqlite3

c = sqlite3.connect("data/telegram_summary.db")

# 1) 옛 04/15 US 스냅샷(다우 0 포함) 삭제 → 다음 호출 시 새 가드로 재저장
c.execute(
    "DELETE FROM market_snapshots WHERE date=? AND market=?",
    ("2026-04-15", "US"),
)
c.commit()
print("✅ 04/15 US 스냅샷 캐시 삭제 완료")
print()

# 2) 트리플아이 채널 최근 데이터 확인
print("=== 트리플아이 채널 최근 메시지 ===")
rows = c.execute(
    "SELECT date, COUNT(*) FROM messages "
    "WHERE channel_name LIKE '%트리플%' AND date >= '2026-04-13' "
    "GROUP BY date ORDER BY date DESC"
).fetchall()
if rows:
    for d, n in rows:
        print(f"  {d}: {n}건")
else:
    print("  (해당 기간 메시지 없음)")

# 3) 채널명 정확 확인
print()
print("=== '트리플' 포함 채널명 ===")
rows = c.execute(
    "SELECT DISTINCT channel_name FROM messages WHERE channel_name LIKE '%트리플%' LIMIT 5"
).fetchall()
for (n,) in rows:
    print(f"  '{n}'")

c.close()
