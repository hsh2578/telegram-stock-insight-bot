# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

텔레그램 주식 채널 자동 수집 + LLM 요약 봇. Telethon userbot으로 채널 메시지를 수집하고, OpenRouter/Gemini LLM으로 분석하여 텔레그램으로 전송한다.

## How to Run

```bash
pip install -r requirements.txt
python main.py
```

`.env` 필수: `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `BOT_TOKEN`, `ALLOWED_USER_ID`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`

## Architecture

**데이터 흐름:** Telegram Channels → Crawler → DB(SQLite) → Preprocessor → Prompt Builder → LLM(OpenRouter→Gemini 폴백) → Formatter → Telegram User

**핵심 레이어:**
- `crawler/` - Telethon userbot 기반 채널 메시지 수집 (증분 수집, 미디어 다운로드)
- `db/` - aiosqlite, Repository 패턴 (`messages_repo`, `summaries_repo`, `excluded_channels_repo`, `watched_channels_repo`)
- `summarizer/` - LLM 호출 파이프라인. OpenRouter 무료 모델 체인 → Gemini 폴백
- `bot/handlers/` - 명령어별 핸들러 (summary, weekly, hotissue, stock, news, chat 등)
- `scheduler/` - APScheduler로 자동 수집(0,4,8,12,16,18,20시) + 자동 요약(19시)

## Key Patterns

### System/Prompt 분리
`prompt_builder.py`의 모든 `build_*()` 함수는 `(system, prompt)` 튜플을 반환한다. 핸들러에서 `generate(prompt, system=system)` 형태로 호출. `gemini_client.py`의 `generate()`는 OpenRouter에 system message, Gemini에 `system_instruction`으로 분리 전달.

### LLM 폴백 체인
`gemini_client.py`: OpenRouter 텍스트 모델 5개 순차 시도 → 전부 실패 시 Gemini 2.0 Flash 폴백. 이미지 포함 시 Vision 모델 체인 사용.

### Rate Limiter
`rate_limiter.py`: 15 calls/min, 1500/day. async lock으로 동시 호출 방지.

### 메시지 포매팅
`bot/formatters.py`의 `split_message()`로 텔레그램 4096자 제한 처리.

## Important Rules

- **텔레그램 포맷**: LLM 프롬프트에 마크다운 테이블(`| --- |`), 헤더(`###`), 굵은글씨(`**`) 사용 금지. 텔레그램에서 깨진다. 이모지+줄바꿈으로 구조화.
- **새 명령어 추가 시**: `bot/handlers/`에 핸들러 파일 생성 → `bot/application.py`에 import + 이벤트 등록 → `/start` 안내 메시지에 추가
- **새 프롬프트 추가 시**: `prompt_builder.py`에 `XXX_SYSTEM` 상수 + `build_xxx_prompt()` 함수 추가. 반드시 `(system, prompt)` 튜플 반환.
- **전체 async**: 모든 I/O는 async/await. DB, API, Telegram 호출 모두 비동기.
- **단일 사용자**: `from_users=config.ALLOWED_USER_ID`로 모든 핸들러 접근 제한.

## Config Constants (config.py)

- `MAX_CHARS_PER_CHANNEL = 3000` - 일일 요약 채널당 LLM 입력 최대
- `MAX_CHARS_PER_CHANNEL_WEEKLY = 800` - 주간 요약 채널당
- `TELEGRAM_MAX_LEN = 4096` - 메시지 분할 기준
- `COLLECT_HOURS = [0, 4, 8, 12, 16, 18, 20]` - 자동 수집 시간
- `AUTO_SUMMARY_HOUR = 19` - 자동 요약 시간

## Deploy

`deploy/setup.sh` + `deploy/telegram-bot.service`로 Oracle Cloud Free Tier 배포 준비됨. systemd 서비스로 자동 재시작.
