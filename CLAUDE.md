# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

텔레그램 주식 채널 자동 수집 + LLM 요약 봇. Telethon userbot으로 채널 메시지를 수집하고, OpenAI(`gpt-4.1-mini`) → OpenRouter → Gemini 폴백 체인으로 분석하여 텔레그램으로 전송한다. 한국투자증권(KIS) API로 실시간 시세·수급·지수 + 채널 주목 종목을 사전 주입해 할루시네이션을 차단한다. `/chat` 자유 질문은 SQLite 다중 키워드 검색 + 채널·날짜 필터 기반 (2026-04-15 ChromaDB 벡터 검색 폐기).

## How to Run

```bash
pip install -r requirements.txt
python main.py
```

`.env` 필수 키:
- `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `BOT_TOKEN`, `ALLOWED_USER_ID`
- `OPENAI_API_KEY` (주 LLM `gpt-4.1-mini` + 키워드 추출 `gpt-4o-mini`), `GEMINI_API_KEY`, `OPENROUTER_API_KEY`
- `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_BASE_URL` (실전 `https://openapi.koreainvestment.com:9443` / 모의 `https://openapivts.koreainvestment.com:29443`)

DB·KIS·파이프라인 진단:
- `python scripts/real_db_stats.py` — 30일 일별·채널별 수집 집계 (timestamp NULL 포함)
- `python scripts/test_kis_snapshot.py` — KIS 개별 API + 스냅샷 빌더 동작 확인
- `python scripts/full_pipeline_test.py` — KIS 사전 주입 + 키워드 추출 + LLM 요약 종단 검증
- `python scripts/verify_collection.py` — Telegram 실물 vs DB 수집 커버리지 (Telethon 세션 사용 — 봇 stop 후 실행)

## Architecture

**데이터 흐름:**
Telegram Channels → Crawler(Telethon) → SQLite → Preprocessor → [KIS 시장 스냅샷 + 채널 주목 종목 사전 주입] → Prompt Builder → LLM(OpenAI gpt-4.1-mini → OpenRouter → Gemini 폴백) → Tool Calling(KIS) → Formatter → Telegram

**핵심 레이어:**
- `crawler/` — Telethon userbot 수집 + 증분/미디어 다운로드. `kis_api.py`는 KIS OpenAPI sync 래퍼 (종목·지수·업종·시장수급·환율·재무). `message_fetcher.py`의 `fetch_channels_incremental`은 `min_id=MAX(message_id)` 기반 (한 번 누락된 구간은 자가복구 불가 — `fetch_channel_messages(channel, date)` 날짜 기반으로 보강해야 함).
- `db/` — aiosqlite Repository 패턴. `messages_repo.search_messages_advanced()`가 /chat의 키워드 OR + 채널 LIKE(공백 무시) + 날짜 범위 + 제외 채널 필터 담당. `messages` 테이블 PK=(channel_id, message_id), `INSERT OR IGNORE`로 중복 자동 처리. `market_snapshots`는 (date, market) PK로 KIS 사전 주입 캐시.
- `summarizer/` — `gemini_client.py`(LLM 폴백 체인 + KIS Tool Calling), `kis_service.py`(async 래퍼 + 캐시 + 스냅샷 빌더 + 채널 종목 추출), `keyword_extractor.py`(질문 → {keywords, days, channel} JSON 추출), `prompt_builder.py`(시스템/프롬프트 생성).
- `bot/handlers/` — 명령어별 핸들러 (summary, us_summary, weekend, weekly, hotissue, stock, news, chat, watch, register, channels, status, refresh).
- `scheduler/collector.py` — APScheduler. 매시간 수집 + 평일 19시 한국 요약 + 화-토 07시 미국 요약 + 월요일 06시 주말 요약.

## Key Patterns

### System/Prompt 분리
`prompt_builder.py`의 모든 `build_*()` 함수는 `(system, prompt)` 튜플 반환. 핸들러는 `generate(prompt, None, system=system)` 호출. `gemini_client.py`의 `generate()`가 OpenAI는 system message로, Gemini는 `system_instruction`으로 분리 전달.

### LLM 폴백 체인
`gemini_client.py`: OpenAI(`gpt-4.1-mini`, 1M 컨텍스트) → OpenRouter 텍스트 모델 체인 → Gemini 2.0 Flash. 이미지 포함 시 Vision 모델 분기. 키워드 추출만 별도로 `gpt-4o-mini`(저비용) 사용. **Tool Calling은 OpenAI에서만 활성**, 폴백으로 넘어가면 KIS Tool 호출 사라짐.

### KIS Tool Calling
OpenAI function calling으로 LLM이 필요시 자율 호출 (`tool_choice="auto"`). 등록 Tool: `resolve_stock_code`, `get_stock_price`, `get_investor_trend`, `get_us_stock_price`, `get_kr_index`, `get_us_index`, `get_kr_sector_index`, `get_market_investor_flow`, `get_foreign_institution_top`, `get_usd_krw_rate`. `_execute_tool()`에서 디스패치. 최대 5라운드 루프.

### KIS 사전 주입 (할루시네이션 차단)
요약 핸들러는 LLM 호출 전에 두 종류 블록을 프롬프트 맨 앞에 prepend:
1. **시장 스냅샷** — `build_kr_market_snapshot()` / `build_us_market_snapshot()`: KOSPI/KOSDAQ/NASDAQ/SP500/업종/수급. 각 항목 `current > 0` 가드 (KIS 모의 0값 또는 다우 미지원 자동 제외).
2. **채널 주목 종목** — `build_top_kr_stocks_snapshot(messages)` / `build_top_us_stocks_snapshot(messages)`: 메시지에서 가장 자주 언급된 종목 N개 자동 추출 → KIS 시세·수급 사전 조회. LLM이 Tool 안 불러도 정확한 수치가 이미 프롬프트에 있음.

자동 스케줄/오늘 날짜는 실시간 조회 후 `market_snapshots` 테이블 캐시. 과거 날짜 수동 요약은 캐시에서 읽고, 채널 종목 사전 주입은 시점 불일치 방지 위해 생략.

### KIS 모의/실전 차이 (중요)
KIS 모의투자(VTS)는 다음 데이터를 0값/빈값으로 반환:
- 시장 수급 (외인/기관/개인 순매수): 항상 0
- 외국인/기관 순매수 상위 종목: 빈 리스트
- 다우 지수(DJI): 0값
- USD/KRW 환율: 404
- 자동차/은행/바이오 업종 일부: 0값

→ 정확한 데이터 필요하면 `KIS_BASE_URL`을 실전(`openapi.koreainvestment.com:9443`)으로 변경. APP_KEY/SECRET은 동일.

### 3-소스 데이터 원칙 (프롬프트 규칙)
모든 요약 프롬프트는 (A) KIS 사전 주입 확정 데이터, (B) LLM Tool Call 결과, (C) 채널 데이터 — 이 셋만 쓰도록 강제. 학습 지식 수치 사용 금지. 개별 종목 수치는 B 먼저 시도 → 실패 시 C 폴백 → 둘 다 없으면 정성 표현. 미국 요약 프롬프트는 추가로 "상한가/하한가 개념 금지", "메가캡 ±5% 이상 단정 금지" 규칙 포함.

### /chat 키워드 검색 (SQLite)
`bot/handlers/chat.py` → `keyword_extractor.extract_query_intent()`로 `gpt-4o-mini`가 질문에서 `{keywords, days, channel}` JSON 추출 → `messages_repo.search_messages_advanced()`로 SQLite 다중 LIKE OR + 채널 LIKE(공백 제거 매칭) + 날짜 범위 + 제외 채널 필터 → `_apply_budget()`에서 timestamp DESC 정렬 후 글자수·건수·채널당 이중 상한으로 선별 → `build_chat_prompt()`에서 `[MM-DD HH:MM] [채널명]` 포맷으로 timestamp 오름차순 출력.

### 종목 카운트 (build_top_kr_stocks_snapshot)
`stock_master.json` + 별칭에서 메시지 본문 substring 매칭. **길이 ≤ 3 별칭(SK, LG, SM 등)은 한글/영문/숫자 단어 경계 정규식**으로만 매칭 (substring 부풀림 방지). 6자리 코드 직접 매칭도 추가. 미국 ticker는 `\(([A-Z]{2,5})\)` 정규식 + 블랙리스트(통화/매크로/기술지표/재무지표/직책 등 ~120개) + 거래량 50만주 미만 필터.

### Rate Limiter
`summarizer/rate_limiter.py`: 15 calls/min, 1500/day (Gemini 무료 기준). async lock으로 동시 호출 방지.

### 메시지 포매팅
`bot/formatters.py`의 `split_message()`로 텔레그램 `TELEGRAM_MAX_LEN=4096` 제한 처리. `gemini_client._strip_markdown()`이 `**`/`##`/표/인라인코드/`---` 자동 제거 (LLM이 마크다운 출력 시 텔레그램에서 깨짐 방지).

## Important Rules

- **텔레그램 포맷**: LLM 프롬프트·출력에 마크다운 테이블(`| --- |`), 헤더(`###`), 굵은글씨(`**`) 사용 금지. 텔레그램에서 깨진다. 이모지+줄바꿈으로 구조화. (LLM 출력은 `_strip_markdown`이 자동 정리하지만 프롬프트에서 아예 마크다운 예시를 안 주는 게 안전).
- **새 명령어 추가 시**: `bot/handlers/`에 핸들러 파일 생성 → `bot/application.py`에 import + 이벤트 등록 → `/start` 안내 메시지에 추가.
- **새 프롬프트 추가 시**: `prompt_builder.py`에 `XXX_SYSTEM` 상수 + `build_xxx_prompt()` 함수 추가. 반드시 `(system, prompt)` 튜플 반환. 시스템 프롬프트에 "3-소스 원칙" 블록 포함.
- **새 KIS Tool 추가 시**: `crawler/kis_api.py`에 sync 함수 → `summarizer/kis_service.py`에 async 래퍼(+캐시) → `summarizer/gemini_client.py`의 `kis_tools` 리스트에 스키마 등록 → `_execute_tool()`에 dispatch 추가.
- **KIS 단위 주의**: 가격은 원/달러, 시가총액 `hts_avls`는 **억원**(조원 환산은 ÷10,000), 수급은 거래대금 `_tr_pbmn` 사용 시 백만원(억원 환산은 ÷100). 수량 `_qty` 필드는 주식 수이므로 금액과 혼동 금지.
- **Python 3.10 호환**: 파이프 타입(`X | None`) 쓰는 파일은 `from __future__ import annotations` 필수 (서버 Python 3.10).
- **전체 async**: 모든 I/O는 async/await. DB, API, Telegram 호출 모두 비동기. sync KIS 호출은 `loop.run_in_executor`로 래핑.
- **단일 사용자**: `from_users=config.ALLOWED_USER_ID`로 모든 핸들러 접근 제한.
- **Telethon 세션 충돌**: `data/sessions/userbot.session`은 동시에 한 곳에서만 사용 가능. 로컬 테스트 시 서버 봇을 먼저 stop해야 AuthKeyDuplicated 에러 안 남.

## Config Constants (config.py)

- `OPENAI_MODEL = "gpt-4.1-mini"` (1M 컨텍스트, 주 LLM) / `OPENAI_KEYWORD_MODEL = "gpt-4o-mini"` (키워드 추출)
- `MAX_CHARS_PER_CHANNEL = 6000` / `MAX_CHARS_PER_CHANNEL_WEEKLY = 2500` — LLM 입력 채널당 최대
- `TELEGRAM_MAX_LEN = 4096` — 메시지 분할 기준
- `COLLECT_HOURS = list(range(24))` — 매시간 자동 수집
- `AUTO_SUMMARY_HOUR = 19` — 평일 저녁 한국 일별 요약
- `AUTO_US_SUMMARY_HOUR = 7` — 화-토 아침 미국 세션 요약
- `WEEKEND_SUMMARY_HOUR = 6` — 월요일 주말 종합
- `CHAT_DEFAULT_DAYS = 14`, `CHAT_MSG_COUNT_LIMIT = 300`, `CHAT_CHAR_BUDGET = 250_000`, `CHAT_PER_CHANNEL_MAX = 15_000`, `CHAT_MSG_TRUNCATE = 600` — /chat 파라미터
- `KIS_RATE_LIMIT_PER_SEC = 18` — KIS 호출 제한 (모의)

## Deploy

Google Cloud Compute Engine VM에 systemd 서비스로 배포. 코드 경로 `~/telegram-bot`. 배포 흐름:

```bash
cd ~/telegram-bot && git pull && sudo systemctl restart telegram-bot
journalctl -u telegram-bot -n 100 -f
```

venv 사용 (`venv/bin/python`). KIS 토큰 캐시는 `data/.kis_token.json` (모의↔실전 전환 시 삭제 후 재발급).
