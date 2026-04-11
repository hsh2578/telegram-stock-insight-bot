# 📋 다음 작업 — 2026-04-12 세션 종료 후 이어가기

자고 일어나서 또는 다음 세션에서 빠르게 컨텍스트 복원하기 위한 메모.

---

## ⚡ 빠른 컨텍스트 (30초 안에 읽기)

**이 프로젝트가 뭐?**
텔레그램 주식 채널 자동 수집 + LLM 요약 봇. RAG (ChromaDB) + 한국투자증권 KIS API + 7개 LLM 명령어.

**지금 어디까지 했어?**
대규모 리팩토링 1차 커밋 완료 (`95a432c`). 그 후 3가지 추가 변경 미커밋:
1. WEEKLY_SYSTEM Catalyst Calendar 강화 (가짜 일정 차단)
2. crawler `max_age_days` 파라미터 (히스토리 무한 fetch 방지)
3. embedder 명시적 rate limit retry

**다음에 뭐 해?** 
1. 추가 변경분 커밋
2. 종목코드 위조 검증 post-process 추가
3. `/news` smoke test
4. 서버 반영

---

## 🎯 우선순위 작업 목록

### 🔴 즉시 (필수)
- [ ] **추가 변경분 커밋** — 로컬 변경 잃지 않게
  ```bash
  git status --short
  git add summarizer/prompt_builder.py summarizer/embedder.py crawler/message_fetcher.py
  git commit -m "..."
  ```

### 🟡 우선 (추천)
- [ ] **종목코드 위조 검증 post-process** (30분)
  - 문제: gpt-oss-20b, gpt-4o-mini 모두 채널 데이터에 없는 6자리 코드 본인 지식으로 위조
  - 예: "폴라리스세원(158298)" — 실제 코드는 091340
  - 해결: 답변에서 `(\d{6})` 패턴 추출 → 채널 데이터/`stock_master.json` 에 있는지 대조 → 없으면 코드 부분만 제거 (종목명은 유지)
  - 위치: `summarizer/gemini_client.py` 의 `generate()` 반환 직전 또는 별도 헬퍼

- [ ] **`/news` 명령어 smoke test** (5분)
  - 5개 명령어는 검증 끝났음 (`/chat`, `/summary`, `/weekly`, `/hotissue`, `/stock`)
  - `/news` 만 새 NEWS_SYSTEM 동작 검증 안 됨
  - 6/6 마무리

### 🟢 선택
- [ ] **서버 반영** (사용자 결정)
  ```bash
  ssh hsh2578111@telegram-bot
  cd ~/telegram-bot
  git pull
  pip install -r requirements.txt
  sudo systemctl restart telegram-bot
  # backfill 한 번 (선택, ChromaDB 비어 있으면 필수)
  python scripts/backfill_embeddings.py
  ```

- [ ] `/chat` 에 KIS 통합 (질문에서 종목명 자동 감지 → KIS 시세 자동 추가)
- [ ] `/summary` 수급 동향을 KIS 실데이터로 전환

---

## ✅ 이번 세션 검증 결과 (5개 명령어 smoke test)

| 명령어 | 등급 | 핵심 발견 |
|---|---|---|
| `/chat` (RAG + 시간 감쇠) | 🟢 A | 17.6초, 출처 인용 정확 |
| `/summary` (BLUF + 신뢰도) | 🟡 B+ | 30.9초, 종목코드 위조 1건 |
| `/weekly` (계층적) | 🟡 B+ | 108.5초, Catalyst Calendar 강화 검증 ✅ |
| `/hotissue` (4/11 풀데이) | 🟢 A- | 38.9초, URL/상태/임팩트 정상 |
| `/stock` (KIS+RAG) | 🟢 A+ | 45.2초, 할루시네이션 0 |

평균: 🟢 **A-**

---

## ⚠️ 알려진 모델 결함 (해결 필요)

1. **종목코드 위조** — gpt-oss-20b, gpt-4o-mini 모두
2. **시계열 이벤트 일정 위조** — gpt-4o-mini도 발생
3. **gpt-oss-20b 한국어 표현 어색**
4. **OpenRouter 무료 체인 매우 불안정** — gpt-4o-mini 폴백이 실질 주력

월 비용 예상: 약 5,000~8,000원 (gpt-4o-mini 위주)

---

## 💾 데이터 상태

| 항목 | 카운트 |
|---|---|
| SQLite messages (텍스트 있음) | 48,847 |
| ChromaDB 벡터 | 37,308 |
| 누락 (대부분 키움증권 해외선물) | 11,539 |
| 활성 채널 | 33개 |

→ 누락된 11,539개는 분석 가치 낮은 시세 알림 봇 채널이므로 무시 가능. 필요 시 `python scripts/backfill_embeddings.py` 한 번 실행하면 복구.

---

## 🔧 환경 확인 (다음 세션 시작 시)

```bash
# 1. Git 상태
git status --short
git log --oneline -5

# 2. 로컬 DB 카운트
sqlite3 data/telegram_summary.db "SELECT COUNT(*) FROM messages WHERE timestamp IS NOT NULL"

# 3. ChromaDB 카운트  
python -c "
import asyncio
from db.vector_store import init_vector_store, count_messages
async def main():
    await init_vector_store()
    print('ChromaDB:', await count_messages())
asyncio.run(main())
"

# 4. 서버 상태 (사용자에게 묻기)
# - 서버 봇이 켜져 있나? 꺼져 있나?
```

---

## 🗂️ 핵심 파일 위치

| 파일 | 역할 |
|---|---|
| `summarizer/prompt_builder.py` | 7개 시스템 프롬프트 (CHAT, SUMMARY, WEEKLY, WEEKEND, HOTISSUE, STOCK, NEWS) |
| `summarizer/gemini_client.py` | LLM 폴백 체인 (OpenRouter→OpenAI) + 마크다운 필터 |
| `summarizer/kis_service.py` | KIS API async 래퍼 (캐시 5분/30분/1시간/24시간) |
| `summarizer/embedder.py` | OpenAI 임베딩 + rate limit retry |
| `crawler/kis_api.py` | KIS sync 래퍼 (⚠️ 한글 키 사용 중요) |
| `crawler/message_fetcher.py` | 크롤러 + max_age_days + 자동 인덱싱 throttle |
| `db/vector_store.py` | ChromaDB 래퍼 + 시간 감쇠 재랭킹 (반감기 7일) |
| `utils/stock_resolver.py` | 종목명 → 코드 매핑 (154 종목) |
| `bot/handlers/stock.py` | KIS+RAG 통합 핸들러 (참고용) |
| `bot/handlers/chat.py` | RAG 기반 핸들러 |
| `data/stock_master.json` | 종목 매핑 테이블 |
| `scripts/backfill_embeddings.py` | 기존 메시지 임베딩 백필 |
| `공모전/` | 공모전 관련 문서 (코드 작업과 별도) |

---

## 📝 메모 / 컨벤션

- **할루시네이션 차단** 절대 원칙: 모든 답변은 텔레그램 채널 데이터에만 근거. 사전 학습 지식 사용 금지.
- **종목코드는 채널 데이터에 정확히 있을 때만** 표시 (LLM이 자주 위반)
- **마크다운 절대 금지**: `**bold**`, `## header`, `| --- |` 텔레그램에서 깨짐. 이모지+줄바꿈만.
- **BLUF 원칙**: 모든 리포트 첫 줄에 결론 (애널리스트 스타일)
- **출처 인용 강제**: 수치는 반드시 `(출처: 채널명, 날짜)` 형식
- **한국어만**: 외국어 혼용 금지 (gpt-oss-20b 가끔 위반)

---

## 🔗 관련 메모리 (자동 메모리에 저장됨)

- `~/.claude/projects/.../memory/project_session_2026_04_12.md` (자동 로드)
- `~/.claude/projects/.../memory/project_bot_architecture.md` (전반적 아키텍처)
- `~/.claude/projects/.../memory/project_server_deploy.md` (서버 배포 정보)

다음 세션에서 Claude 가 자동으로 위 메모리 로드하므로 별도 안내 불필요.
