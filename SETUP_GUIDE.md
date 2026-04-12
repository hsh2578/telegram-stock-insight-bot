# 텔레그램 주식 요약 봇 설치 가이드

## 1. 코드 다운로드

```bash
git clone https://github.com/hsh2578/telegram-stock-bot.git
cd telegram-stock-bot
```

## 2. API 키 발급 (모두 무료)

| 항목 | 발급 방법 |
|------|----------|
| TELEGRAM_API_ID, TELEGRAM_API_HASH | https://my.telegram.org → API development tools에서 발급 |
| BOT_TOKEN | 텔레그램에서 @BotFather 검색 → /newbot → 이름 설정 → 토큰 복사 |
| ALLOWED_USER_ID | 텔레그램에서 @userinfobot 검색 → 메시지 보내면 본인 ID 표시 |
| GEMINI_API_KEY | https://aistudio.google.com → API Key 발급 (무료 1500회/일) |
| OPENROUTER_API_KEY | https://openrouter.ai → 회원가입 → Keys에서 발급 (무료 모델 사용) |

## 3. 환경 설정

프로젝트 루트에 `.env` 파일 생성:

```
TELEGRAM_API_ID=발급받은_숫자
TELEGRAM_API_HASH=발급받은_해시
BOT_TOKEN=발급받은_봇토큰
ALLOWED_USER_ID=본인_텔레그램_ID
GEMINI_API_KEY=발급받은_제미나이키
OPENROUTER_API_KEY=발급받은_오픈라우터키
```

## 4. 실행

```bash
pip install -r requirements.txt
python main.py
```

첫 실행 시 텔레그램 전화번호 인증이 필요합니다 (1회만).

## 5. 사용 방법

텔레그램에서 본인이 만든 봇에게 메시지를 보내면 됩니다.

| 명령어 | 기능 |
|--------|------|
| /start | 명령어 목록 |
| /summary | 오늘 시장 요약 |
| /summary 2026-03-18 | 특정 날짜 요약 |
| /weekly 2026-03-12 2026-03-18 | 기간 종합 요약 |
| /hotissue | 오늘 주요 핫이슈 (여러 채널 공통 뉴스) |
| /stock 삼성전자 | 종목별 투자포인트 분석 |
| /news [URL] | 뉴스 기사 투자 분석 |
| /channels | 팔로우 채널 목록 |
| /status | 시스템 상태 확인 |
| /register | 사용자 등록 요청 (다른 사용자용) |
| 일반 텍스트 | 자유 질문 |

## 6. 자동 기능

- 자동 수집: 2시간 간격 (0시, 2시, 4시 ... 22시)
- 자동 요약: 매일 저녁 7시에 봇이 시장 요약을 자동 전송

## 7. 주의사항

- `.env` 파일은 절대 공유하지 마세요 (개인 API 키 포함)
- 텔레그램 주식 채널을 팔로우해야 데이터가 수집됩니다
- 첫 수집 전에는 /summary 결과가 없을 수 있습니다
