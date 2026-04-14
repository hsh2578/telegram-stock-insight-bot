# 서버 DB 상태 체크 명령어

Google Cloud Console → Compute Engine → `telegram-bot` VM → SSH 접속 후, 아래 블록을 **한 덩어리로 복붙**.

## 0. 먼저 python 경로 확인

```bash
ls ~/telegram-bot/venv/bin/python 2>/dev/null && echo "venv OK" || echo "venv 없음, python3 사용"
```

venv 있으면 아래 1번 블록의 `PY=...` 줄을 `PY=~/telegram-bot/venv/bin/python`으로, 없으면 `PY=python3`으로 쓰세요 (기본값은 venv).

## 1. 한 번에 실행 (추천)

```bash
PY=~/telegram-bot/venv/bin/python; \
[ -x "$PY" ] || PY=python3; \
cd ~/telegram-bot && \
echo "=== [0] python: $PY ===" && \
echo "=== [1] check_db.py ===" && \
PYTHONPATH=. $PY scripts/check_db.py && \
echo "" && \
echo "=== [2] messages MAX/MIN timestamp ===" && \
sqlite3 data/telegram_summary.db "SELECT MAX(timestamp), MIN(timestamp) FROM messages;" && \
echo "" && \
echo "=== [3] 최근 30일 일별 수집량 ===" && \
sqlite3 data/telegram_summary.db "SELECT SUBSTR(timestamp,1,10) AS d, COUNT(*) FROM messages WHERE timestamp >= '2026-03-16' GROUP BY d ORDER BY d DESC;" && \
echo "" && \
echo "=== [4] market_snapshots 상태 ===" && \
sqlite3 data/telegram_summary.db "SELECT COUNT(*) AS cnt, MIN(date) AS min_d, MAX(date) AS max_d FROM market_snapshots;" && \
echo "" && \
echo "=== [5] summaries 최근 10건 ===" && \
sqlite3 data/telegram_summary.db "SELECT date, SUBSTR(created_at,1,19) AS created, model_used FROM summaries ORDER BY created_at DESC LIMIT 10;" && \
echo "" && \
echo "=== [6] 활성 채널 수 ===" && \
sqlite3 data/telegram_summary.db "SELECT COUNT(DISTINCT channel_id) FROM messages;" && \
echo "" && \
echo "=== [7] 서비스 상태 ===" && \
sudo systemctl status telegram-bot --no-pager | head -25 && \
echo "" && \
echo "=== [8] 최근 로그 50줄 ===" && \
journalctl -u telegram-bot -n 50 --no-pager
```

## 2. 한 줄씩 나눠서 실행하고 싶으면

```bash
cd ~/telegram-bot
```

```bash
PYTHONPATH=. ~/telegram-bot/venv/bin/python scripts/check_db.py
```

(venv 없으면 `PYTHONPATH=. python3 scripts/check_db.py`)

```bash
sqlite3 data/telegram_summary.db "SELECT MAX(timestamp), MIN(timestamp) FROM messages;"
```

```bash
sqlite3 data/telegram_summary.db "SELECT SUBSTR(timestamp,1,10) AS d, COUNT(*) FROM messages WHERE timestamp >= '2026-03-16' GROUP BY d ORDER BY d DESC;"
```

```bash
sqlite3 data/telegram_summary.db "SELECT COUNT(*), MIN(date), MAX(date) FROM market_snapshots;"
```

```bash
sqlite3 data/telegram_summary.db "SELECT date, SUBSTR(created_at,1,19), model_used FROM summaries ORDER BY created_at DESC LIMIT 10;"
```

```bash
sudo systemctl status telegram-bot --no-pager | head -25
```

```bash
journalctl -u telegram-bot -n 50 --no-pager
```

## 3. 결과 확인 포인트

| 섹션 | 정상 | 비정상 |
|---|---|---|
| [2] MAX timestamp | 오늘(2026-04-15) 또는 어제 | 2026-04-12 이전 → 수집 중단 |
| [3] 최근 일별 수집량 | 04/13·04/14·04/15 모두 존재 | 빈 날짜 있음 → 해당일 수집 실패 |
| [4] market_snapshots | cnt > 0, max_d 최근 | cnt=0 → KIS 스냅샷 DB 저장 버그 |
| [5] summaries | 04/13, 04/14 자동 요약 포함 | 누락 → 스케줄러 문제 |
| [7] systemd 상태 | `active (running)` | `failed` / `inactive` |
| [8] 로그 | 에러 없음 | Telethon 세션 만료, KIS 401, 임베딩 실패 등 |

## 4. 출력이 너무 길면

결과를 파일로 저장 후 일부만 복사:

```bash
cd ~/telegram-bot && bash -c '
python scripts/check_db.py
sqlite3 data/telegram_summary.db "SELECT MAX(timestamp), MIN(timestamp) FROM messages;"
sqlite3 data/telegram_summary.db "SELECT SUBSTR(timestamp,1,10), COUNT(*) FROM messages WHERE timestamp >= \"2026-03-16\" GROUP BY 1 ORDER BY 1 DESC;"
sqlite3 data/telegram_summary.db "SELECT COUNT(*), MIN(date), MAX(date) FROM market_snapshots;"
sqlite3 data/telegram_summary.db "SELECT date, SUBSTR(created_at,1,19), model_used FROM summaries ORDER BY created_at DESC LIMIT 10;"
' > /tmp/check.txt 2>&1
cat /tmp/check.txt
```
