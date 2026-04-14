# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

텔레그램 주식 채널 자동 수집 + LLM 요약 봇. Telethon userbot으로 채널 메시지를 수집하고, OpenAI/OpenRouter/Gemini LLM으로 분석하여 텔레그램으로 전송한다. 한국투자증권(KIS) API로 실시간 시세·수급·지수를 주입해 할루시네이션을 차단한다. `/chat` 자유 질문은 SQLite 다중 키워드 검색 + 채널·날짜 필터 기반(2026-04-15 ChromaDB 벡터 검색 방식 폐기).

## How to Run

```bash
pip install -r requirements.txt
python main.py
```

`.env` 필수 키:
- `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `BOT_TOKEN`, `ALLOWED_USER_ID`
- `OPENAI_API_KEY` (주 LLM, gpt-4.1-mini + gpt-4o-mini), `GEMINI_API_KEY` (폴백), `OPENROUTER_API_KEY` (보조 폴백)
- `KIS_APP_KEY`, `KIS_APP_SECRET` (KIS OpenAPI), `KIS_BASE_URL` (기본 모의투자)

DB 상태 확인: `python scripts/real_db_stats.py` (30일 일별·채널별 수집 집계)

## Architecture

**데이터 흐름:**
Telegram Channels → Crawler(Telethon) → SQLite(영구) → Preprocessor → [KIS 스냅샷 주입] → Prompt Builder → LLM(OpenAI gpt-4.1-mini → OpenRouter → Gemini 폴백) → Tool Calling(KIS) → Formatter → Telegram

**핵심 레이어:**
- `crawler/` - Telethon userbot 수집 + 증분/미디어 다운로드. `kis_api.py`는 KIS OpenAPI sync 래퍼 (종목, 지수, 업종, 시장 수급, 환율, 재무)
- `db/` - aiosqlite Repository 패턴. `messages_repo.search_messages_advanced()`가 /chat의 키워드 OR + 채널 LIKE + 날짜 범위 + 제외 채널 필터 담당
- `summarizer/` - `gemini_client.py`(LLM 폴백 체인 + Tool Calling), `kis_service.py`(async 래퍼 + 스냅샷 빌더), `keyword_extractor.py`(질문 → {keywords, days, channel} JSON 추출), `prompt_builder.py`(시스템/프롬프트 생성), `rate_limiter.py`
- `bot/handlers/` - 명령어별 핸들러 (summary, us_summary, weekend, weekly, hotissue, stock, news, chat, watch, register, channels, status, refresh)
- `scheduler/collector.py` - APScheduler. 매시간 수집 + 19시 한국 요약 + 07시(화-토) 미국 요약 + 월요일 06시 주말 요약

## Key Patterns

### System/Prompt 분리
`prompt_builder.py`의 모든 `build_*()` 함수는 `(system, prompt)` 튜플 반환. 핸들러는 `generate(prompt, None, system=system)` 호출. `gemini_client.py`의 `generate()`가 OpenAI는 system message로, Gemini는 `system_instruction`으로 분리 전달.

### LLM 폴백 체인
`gemini_client.py`: OpenAI(`gpt-4.1-mini`, 1M 컨텍스트) 먼저 시도 → 실패 시 OpenRouter 텍스트 모델 체인 → 최종 Gemini 2.0 Flash. 이미지 포함 시 Vision 모델 분기. 키워드 추출만 별도로 `gpt-4o-mini`(저비용) 사용.

### KIS Tool Calling
OpenAI function calling으로 LLM이 필요시 자율 호출. 등록 Tool: `resolve_stock_code`, `get_stock_price`, `get_investor_trend`, `get_us_stock_price`, `get_kr_index`, `get_us_index`, `get_kr_sector_index`, `get_market_investor_flow`, `get_foreign_institution_top`, `get_usd_krw_rate`. `_execute_tool()`에서 디스패치.

### KIS 사전 주입 (할루시네이션 차단)
요약 핸들러는 LLM 호출 전에 `build_kr_market_snapshot()` / `build_us_market_snapshot()` + `build_date_context()` 를 프롬프트 맨 앞에 prepend. 자동 스케줄/오늘 날짜는 실시간 조회 후 `market_snapshots` 테이블(`db/market_snapshots_repo.py`)에 저장. 과거 날짜 수동 요약은 DB 캐시에서 조회, 없으면 생략(시점 불일치 방지). 백필은 없고 오늘부터 자연 축적 방식.

### 3-소스 데이터 원칙 (프롬프트 규칙)
모든 요약 프롬프트는 (A) 사전 주입 KIS 확정 데이터, (B) LLM Tool Call 결과, (C) 채널 데이터 — 이 셋만 쓰도록 강제. 학습 지식 수치 사용 금지. 개별 종목 수치는 B 먼저 시도 → 실패 시 C 폴백 → 둘 다 없으면 정성 표현.

### /chat 키워드 검색 (SQLite)
`bot/handlers/chat.py` → `summarizer/keyword_extractor.extract_query_intent()`로 질문에서 {keywords, days, channel} JSON 추출 → `db/messages_repo.search_messages_advanced()`로 SQLite 다중 LIKE OR + 채널 LIKE + 날짜 범위 + 제외 채널 필터 → `_apply_budget()`에서 timestamp DESC 정렬된 후보를 `CHAT_CHAR_BUDGET`(250K자) + `CHAT_MSG_COUNT_LIMIT`(300건) + `CHAT_PER_CHANNEL_MAX`(15K자) 이중 상한으로 선별 → `build_chat_prompt()`에서 `[MM-DD HH:MM] [채널명]` 포맷으로 timestamp 오름차순 출력. ChromaDB 폐기(2026-04-15).

### Rate Limiter
`rate_limiter.py`: 15 calls/min, 1500/day (Gemini 무료 기준). async lock으로 동시 호출 방지.

### 메시지 포매팅
`bot/formatters.py`의 `split_message()`로 텔레그램 `TELEGRAM_MAX_LEN=4096` 제한 처리.

## Important Rules

- **텔레그램 포맷**: LLM 프롬프트·출력에 마크다운 테이블(`| --- |`), 헤더(`###`), 굵은글씨(`**`) 사용 금지. 텔레그램에서 깨진다. 이모지+줄바꿈으로 구조화.
- **새 명령어 추가 시**: `bot/handlers/`에 핸들러 파일 생성 → `bot/application.py`에 import + 이벤트 등록 → `/start` 안내 메시지에 추가.
- **새 프롬프트 추가 시**: `prompt_builder.py`에 `XXX_SYSTEM` 상수 + `build_xxx_prompt()` 함수 추가. 반드시 `(system, prompt)` 튜플 반환. 시스템 프롬프트에 "3-소스 원칙" 블록 포함.
- **새 KIS Tool 추가 시**: `crawler/kis_api.py`에 sync 함수 → `summarizer/kis_service.py`에 async 래퍼(+캐시) → `summarizer/gemini_client.py`의 `kis_tools` 리스트에 스키마 등록 → `_execute_tool()`에 dispatch 추가.
- **Python 3.10 호환**: 파이프 타입(`X | None`) 쓰는 파일은 `from __future__ import annotations` 필수 (서버 Python 3.10).
- **전체 async**: 모든 I/O는 async/await. DB, API, Telegram 호출 모두 비동기. sync KIS 호출은 `loop.run_in_executor`로 래핑.
- **단일 사용자**: `from_users=config.ALLOWED_USER_ID`로 모든 핸들러 접근 제한.

## Config Constants (config.py)

- `MAX_CHARS_PER_CHANNEL = 3000` / `MAX_CHARS_PER_CHANNEL_WEEKLY = 800` - LLM 입력 채널당 최대
- `TELEGRAM_MAX_LEN = 4096` - 메시지 분할 기준
- `COLLECT_HOURS = range(24)` - 1시간 간격 자동 수집
- `AUTO_SUMMARY_HOUR = 19` - 월-금 저녁 한국 일별 요약
- `AUTO_US_SUMMARY_HOUR = 7` - 화-토 아침 미국 세션 요약
- `OPENAI_MODEL`, `GEMINI_MODEL`, `OPENROUTER_TEXT_MODELS` - LLM 폴백 체인 구성
- `CHAT_DEFAULT_DAYS`, `CHAT_MSG_COUNT_LIMIT`, `CHAT_CHAR_BUDGET`, `CHAT_PER_CHANNEL_MAX`, `CHAT_MSG_TRUNCATE` - /chat 키워드 검색 파라미터
- `KIS_RATE_LIMIT_PER_SEC = 18` - KIS 모의투자 제한

## Deploy

Google Cloud VM(Oracle Cloud 설정 파일은 `deploy/setup.sh` + `deploy/telegram-bot.service`). systemd 서비스로 자동 재시작. 배포 흐름:

```bash
cd ~/telegram-bot && git pull && sudo systemctl restart telegram-bot
journalctl -u telegram-bot -n 100 -f
```

venv를 통해 `pip install -r requirements.txt` 실행.
