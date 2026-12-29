# 텔레그램 주식 채널 AI 요약 봇

> 50여 개 주식 텔레그램 채널을 자동 수집하고, 한국투자증권 OpenAPI 실시간 시세로 환각을 차단한 LLM이 매일 시장 요약·종목 분석·자유 질의응답을 텔레그램으로 전송하던 봇 (GCP VM에서 2026년 5월까지 운영, 현재 중단).

<p>
<img alt="Python" src="https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white">
<img alt="Telethon" src="https://img.shields.io/badge/Telethon-userbot-2CA5E0?logo=telegram&logoColor=white">
<img alt="LLM" src="https://img.shields.io/badge/LLM-OpenAI%20%E2%86%92%20OpenRouter%20%E2%86%92%20Gemini-412991?logo=openai&logoColor=white">
<img alt="async" src="https://img.shields.io/badge/Architecture-fully%20async-success">
<img alt="deploy" src="https://img.shields.io/badge/Deploy-systemd%20%C2%B7%20GCP%20VM-4285F4?logo=googlecloud&logoColor=white">
</p>

---

## 1. 무엇을 푸는가

주식 정보 텔레그램 채널은 하루 수백 개의 메시지를 쏟아낸다. 사람이 전부 읽을 수 없고, 그대로 LLM에 넣으면 **수치 환각**(주가·시총·수급을 지어냄)이 발생한다.

이 봇은 두 문제를 동시에 푼다.

1. **정보 과부하** → Telethon userbot이 채널을 1시간 간격으로 자동 수집, 매일 정해진 시각에 시장 요약을 생성·전송
2. **LLM 수치 환각** → 한국투자증권(KIS) OpenAPI로 실시간 시세·수급·지수를 **LLM 호출 전에 프롬프트로 사전 주입** + LLM이 필요 시 직접 호출하는 **Tool Calling** 이중 방어

---

## 2. 핵심 기능

| 명령어 | 기능 |
|---|---|
| `/summary 2026-03-12` | 특정 날짜 전체 채널 한국 시장 요약 |
| `/us_summary` | 어젯밤 미국 시장 요약 (지수·메가캡·환율) |
| `/weekly A B` | 기간 종합 요약 (여러 날 누적 분석) |
| `/weekend` | 주말 누적 메시지 종합 |
| `/hotissue` | 여러 채널이 공통 언급한 핫이슈 추출 |
| `/stock 삼성전자` | 종목 투자포인트 분석 (KIS 시세 결합) |
| `/news [URL]` · `/analyze [텍스트]` | 뉴스/텍스트 직접 투자 분석 |
| 일반 텍스트 | SQLite 다중 키워드 검색으로 원문을 찾아 답하는 자유 질의응답 |
| `/watch` · `/channels` · `/register` | 관심 채널·수집 채널·사용자 승인 관리 |

자동 스케줄: **매시간 수집** · 평일 19시 한국 요약 · 화–토 07시 미국 요약 · 월요일 06시 주말 종합.

---

## 3. 시스템 아키텍처

```
 ┌─────────────┐   Telethon    ┌──────────┐  Repository  ┌──────────────┐
 │  텔레그램     │  userbot 수집  │  SQLite  │   패턴       │ Preprocessor │
 │  주식 채널 50+│ ────────────▶ │ aiosqlite│ ───────────▶ │  정제·중복제거 │
 └─────────────┘  (증분 min_id) └──────────┘              └──────┬───────┘
                                                                  │
        ┌─────────────────────────────────────────────────────────┘
        ▼
 ┌───────────────────────────────┐   환각 차단 1차
 │ KIS 시장 스냅샷 + 채널 주목 종목 │  (실시간 시세·수급·지수 사전 주입)
 │   사전 주입 (market_snapshots) │
 └───────────────┬───────────────┘
                 ▼
 ┌──────────────────┐   ┌────────────────────────────────────┐
 │  Prompt Builder  │──▶│  LLM 폴백 체인                       │
 │ (system/prompt   │   │  OpenAI gpt-4.1-mini (Tool Calling)  │  환각 차단 2차
 │  분리 · 3-소스원칙)│   │   → OpenRouter 4모델 → Gemini 2.0    │  (KIS Tool Call)
 └──────────────────┘   └────────────────┬───────────────────┘
                                          ▼
                          ┌──────────────────────────────┐
                          │ Formatter (마크다운 제거·4096  │──▶ 텔레그램 전송
                          │  분할) · Rate Limiter          │
                          └──────────────────────────────┘
```

**레이어 분리**

- `crawler/` — Telethon userbot 수집, KIS OpenAPI sync 래퍼, 증분/미디어 다운로드
- `db/` — aiosqlite Repository 패턴 (messages / summaries / market_snapshots / users / watched)
- `summarizer/` — LLM 폴백 체인·KIS async 서비스·키워드 추출·프롬프트 빌더·레이트 리미터
- `bot/handlers/` — 명령어별 14개 핸들러 + 단일 사용자 권한 게이트
- `scheduler/` — APScheduler 기반 수집·요약 자동화

---

## 4. 기술 스택

| 영역 | 사용 기술 |
|---|---|
| 수집 | Telethon (userbot), 증분 페치 (`min_id`), 미디어 다운로드 |
| 저장 | SQLite + aiosqlite, Repository 패턴, 복합 PK·인덱스 설계 |
| LLM | OpenAI `gpt-4.1-mini` (1M ctx) → OpenRouter 4모델 → Gemini 2.0 Flash 폴백 |
| 외부 데이터 | 한국투자증권 OpenAPI (시세·수급·지수·환율·재무) |
| 봇/스케줄 | python-telegram-bot, APScheduler |
| 비동기 | 전 구간 async/await, sync 호출은 `run_in_executor` 래핑 |
| 배포 | systemd 서비스, Google Cloud Compute Engine, 크래시 자동 재시작 |

---

## 5. 핵심 엔지니어링

### 5.1 LLM 수치 환각 이중 방어

LLM은 "삼성전자 주가 7만 8천 원" 같은 수치를 그럴듯하게 지어낸다. 투자 정보 봇에서 이는 치명적이다. 두 단계로 차단했다.

1. **사전 주입** — 요약 생성 전, KIS API로 KOSPI/KOSDAQ/NASDAQ·업종·시장 수급을 조회해 프롬프트 맨 앞에 확정 데이터로 prepend. 채널에서 가장 많이 언급된 종목 N개도 자동 추출해 시세를 미리 주입.
2. **Tool Calling** — 그래도 LLM이 추가 수치가 필요하면 `resolve_stock_code`, `get_stock_price`, `get_investor_trend` 등 10개 KIS 함수를 자율 호출 (`tool_choice="auto"`, 최대 5라운드).
3. **3-소스 원칙** — 프롬프트가 (A) 사전 주입 확정값, (B) Tool Call 결과, (C) 채널 원문 — 이 셋만 쓰도록 강제. 학습 지식 수치 인용 금지.

### 5.2 3단 LLM 폴백 체인

무료/유료 모델의 가용성·레이트리밋 변동에 대응하는 복원력 설계.

```
OpenAI gpt-4.1-mini  (주력, Tool Calling 활성, 1M 컨텍스트)
        │ 실패·한도 초과
        ▼
OpenRouter 무료 4모델  (gpt-oss-20b → nemotron → qwen3 → llama-3.3)
        │ 전부 실패
        ▼
Gemini 2.0 Flash  (최종 안전망)
```

키워드 추출처럼 가벼운 작업은 비용 최적화를 위해 `gpt-4o-mini`로 분리.

### 5.3 자가 복구형 증분 수집

`fetch_channels_incremental`은 채널별 `MAX(message_id)` 기준으로만 신규 메시지를 가져와 중복·비용을 최소화. 복합 PK `(channel_id, message_id)` + `INSERT OR IGNORE`로 DB 레벨 멱등성 보장. 누락 구간은 날짜 기반 보강 페치로 복구.

### 5.4 시점 정합성을 지키는 스냅샷 캐시

과거 날짜를 수동 요약할 때 "오늘" 시세를 주입하면 시점이 어긋난다. 자동 스케줄이 조회한 KIS 데이터를 `market_snapshots (date, market)` 테이블에 캐시해, 과거 요약은 그 날짜 스냅샷을 끌어 쓰고 실시간 종목 주입은 생략한다.

### 5.5 텔레그램 출력 안정화

LLM이 마크다운 표·헤더를 출력하면 텔레그램에서 깨진다. `_strip_markdown()`이 `**`/`##`/표/`---`를 자동 제거하고, `split_message()`가 4096자 제한에 맞춰 분할 전송.

---

## 6. 프로젝트 구조

```
.
├── main.py                  진입점 (크래시 자동 재시작 루프)
├── config.py                환경변수·모델·스케줄 상수
├── crawler/                 Telethon 수집 + KIS OpenAPI 래퍼
│   ├── client.py            userbot 세션 관리
│   ├── message_fetcher.py   증분/날짜 기반 페치
│   ├── kis_api.py           KIS sync API (시세·수급·지수·재무)
│   └── preprocessor.py      메시지 정제
├── db/                      aiosqlite Repository 패턴
│   ├── schema.sql           스키마 (복합 PK·인덱스)
│   ├── messages_repo.py     다중 키워드 검색 (질의응답 근거)
│   └── market_snapshots_repo.py
├── summarizer/
│   ├── gemini_client.py     LLM 폴백 체인 + KIS Tool Calling
│   ├── kis_service.py       async 래퍼 + 캐시 + 스냅샷 빌더
│   ├── keyword_extractor.py 질문 → {keywords, days, channel}
│   └── prompt_builder.py    system/prompt 생성 (3-소스 원칙)
├── bot/
│   ├── application.py       핸들러 등록 + 권한 게이트
│   ├── handlers/            14개 명령어 핸들러
│   └── formatters.py        마크다운 제거·메시지 분할
├── scheduler/collector.py   APScheduler 자동화
└── deploy/                  systemd 서비스 유닛 + setup.sh
```

---

## 7. 실행 방법

```bash
pip install -r requirements.txt
cp .env.example .env      # 키 입력
python main.py
```

`.env` 필수 키 (`.env.example` 참고):

```
TELEGRAM_API_ID / TELEGRAM_API_HASH / BOT_TOKEN / ALLOWED_USER_ID
OPENAI_API_KEY / GEMINI_API_KEY / OPENROUTER_API_KEY
KIS_APP_KEY / KIS_APP_SECRET / KIS_BASE_URL
```

> 모든 키는 `.env`로만 주입되며 저장소에 포함되지 않는다 (`.gitignore` 처리). 코드·히스토리 어디에도 자격증명이 없다.

진단 스크립트:

```bash
python scripts/real_db_stats.py        # 30일 수집 집계
python scripts/test_kis_snapshot.py    # KIS API + 스냅샷 빌더 검증
python scripts/full_pipeline_test.py   # 사전 주입→요약 종단 검증
```

---

## 8. 배포

Google Cloud Compute Engine VM에 **systemd 서비스**로 상시 구동.

```bash
cd ~/telegram-bot && git pull && sudo systemctl restart telegram-bot
journalctl -u telegram-bot -f
```

`main.py`는 예외 발생 시 10초 후 자동 재시작하는 supervisor 루프를 내장해 무중단 운영한다.

---

## 9. 기술적 의사결정 기록

| 결정 | 이유 |
|---|---|
| ChromaDB 벡터 검색 → SQLite 다중 키워드 검색 전환 | 주식 도메인은 종목명·날짜 등 정확 매칭이 의미 검색보다 정밀. 인프라 단순화·비용 절감 |
| Tool Calling만으로 안 끝내고 사전 주입 추가 | LLM이 Tool을 호출하지 않고 환각하는 케이스 차단 (이중 방어) |
| 단일 LLM 대신 3단 폴백 | 무료 모델 가용성 변동·레이트리밋에 대한 복원력 확보 |
| 전 구간 async + sync는 executor 래핑 | I/O 바운드(텔레그램·DB·API) 동시성 극대화, 이벤트 루프 블로킹 방지 |
| 프롬프트에서 system/prompt 튜플 분리 | OpenAI는 system message, Gemini는 system_instruction — 모델별 최적 주입 |
