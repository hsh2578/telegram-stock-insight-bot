import os
from dotenv import load_dotenv

load_dotenv()


def _require(key: str) -> str:
    value = os.getenv(key)
    if not value:
        raise ValueError(f".env에 {key}가 없습니다.")
    return value


TELEGRAM_API_ID = int(_require("TELEGRAM_API_ID"))
TELEGRAM_API_HASH = _require("TELEGRAM_API_HASH")
BOT_TOKEN = _require("BOT_TOKEN")
# 쉼표로 여러 사용자 ID 지정 가능 (예: 123456,789012)
ALLOWED_USER_IDS = [int(uid.strip()) for uid in _require("ALLOWED_USER_ID").split(",")]
ALLOWED_USER_ID = ALLOWED_USER_IDS[0]  # 자동요약 전송 대상 (첫 번째 사용자)
GEMINI_API_KEY = _require("GEMINI_API_KEY")

OPENROUTER_API_KEY = _require("OPENROUTER_API_KEY")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# OpenAI API (1차 LLM - 유료)
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = "gpt-4.1-mini"  # 1M 컨텍스트, 긴 입력 품질 우수 ($0.40/$1.60 per 1M tokens)
OPENAI_KEYWORD_MODEL = "gpt-4o-mini"  # 키워드 추출용 (저비용, 500토큰 수준 쿼리)

# 한국투자증권 OpenAPI (실시간 시세/수급/재무 조회)
KIS_APP_KEY = os.getenv("KIS_APP_KEY", "")
KIS_APP_SECRET = os.getenv("KIS_APP_SECRET", "")
KIS_BASE_URL = os.getenv("KIS_BASE_URL", "https://openapivts.koreainvestment.com:29443")  # 모의투자
KIS_TOKEN_CACHE_PATH = "data/.kis_token.json"
KIS_RATE_LIMIT_PER_SEC = 18         # 한투 모의투자 제한

# OpenRouter 텍스트 모델 폴백 체인 (2026-04-12 로컬 테스트 검증)
# 제외 사유:
#   - google/gemma-*:free → 사용자 Google AI Studio 계정 할당량 0으로 429
#   - minimax/minimax-m2.5:free → 45초 타임아웃 2회 연속 (과부하)
#   - nvidia/nemotron-3-super-120b / arcee-trinity / glm-4.5-air → 과부하 타임아웃
# 순서: "오늘 검증된 동작 모델" 우선
OPENROUTER_TEXT_MODELS = [
    "openai/gpt-oss-20b:free",                            # ✅ 2026-04-12 검증 (41초, 2172자) - 마크다운 유출 경향
    "nvidia/nemotron-3-nano-30b-a3b:free",                # 간헐적 동작 (50% 성공률 관찰)
    "qwen/qwen3-next-80b-a3b-instruct:free",              # 저사용 (941M/주), 알리바바 다국어
    "meta-llama/llama-3.3-70b-instruct:free",             # Llama 3.3 다국어 (429 빈도 있음)
]

# OpenRouter 이미지(Vision) 전용 모델 (현재 Vision 기능 미사용, 로드맵 용도)
OPENROUTER_VISION_MODELS = [
    "nvidia/nemotron-nano-12b-v2-vl:free",                # NVIDIA Vision 9.34B
]

# Gemini (1차 폴백, 무료)
GEMINI_MODEL = "gemini-2.0-flash"

DB_PATH = "data/telegram_summary.db"
SESSIONS_DIR = "data/sessions"
IMAGES_DIR = "data/images"
CHROMA_PATH = "data/chroma"                     # ChromaDB 로컬 저장 경로

# /chat 설정 (SQLite 키워드 검색, gpt-4.1-mini 기반, 월 ~8000~9000원 예산)
CHAT_DEFAULT_DAYS = 14              # 질문에 시간 표현 없으면 기본 14일
CHAT_MSG_COUNT_LIMIT = 300          # 메시지 건수 상한
CHAT_CHAR_BUDGET = 250_000          # 총 글자수 상한 (~75K 토큰)
CHAT_PER_CHANNEL_MAX = 15_000       # 한 채널이 예산 독점 방지
CHAT_MSG_TRUNCATE = 600             # 개별 메시지 truncate 상한

MAX_IMAGES_PER_CHANNEL_PER_DAY = 3
MESSAGE_DELAY = 0.5      # 채널 간 딜레이 (초)
IMAGE_DELAY = 1.5        # 이미지 다운로드 간 딜레이 (초)
MAX_CHARS_PER_CHANNEL = 5000          # 일일 요약: 채널당 LLM 입력 (50채널 ≈ 75K 토큰)
MAX_CHARS_PER_CHANNEL_WEEKLY = 2500   # 주말 요약: 채널당 글자수 (5일치 종합)

TELEGRAM_MAX_LEN = 4096  # 텔레그램 메시지 최대 길이

COLLECT_HOURS = list(range(24))  # 자동 수집 시간 (1시간 간격, 0~23시)
AUTO_SUMMARY_HOUR = 19          # 자동 한국 일별 요약 시간 (저녁 7시, 월~금)
AUTO_US_SUMMARY_HOUR = 7        # 자동 미국 일별 요약 시간 (아침 7시, 화~토)
WEEKEND_SUMMARY_HOUR = 6        # 주말 종합 요약 시간 (월요일 오전 6시, 토+일 정리)
