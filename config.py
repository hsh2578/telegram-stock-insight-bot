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
ALLOWED_USER_ID = int(_require("ALLOWED_USER_ID"))
GEMINI_API_KEY = _require("GEMINI_API_KEY")

OPENROUTER_API_KEY = _require("OPENROUTER_API_KEY")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# OpenRouter 텍스트 모델 폴백 체인 (빠른 순서, 모두 무료)
OPENROUTER_TEXT_MODELS = [
    "stepfun/step-3.5-flash:free",               # 256K ctx, 한국어 강점, 빠름
    "arcee-ai/trinity-large-preview:free",        # 131K ctx
    "arcee-ai/trinity-mini:free",                 # 131K ctx
    "nvidia/nemotron-3-nano-30b-a3b:free",        # 30B, 256K ctx
    "nvidia/nemotron-3-super-120b-a12b:free",     # 120B, 느림 - 최후 폴백
]

# OpenRouter 이미지(Vision) 모델 폴백 체인 (무료 + Vision 확인된 모델)
OPENROUTER_VISION_MODELS = [
    "openrouter/hunter-alpha",                          # 1M ctx, Vision
    "openrouter/healer-alpha",                          # 262K ctx, Vision
    "nvidia/nemotron-nano-12b-v2-vl:free",              # 128K ctx, 전용 VL 모델
    "mistralai/mistral-small-3.1-24b-instruct:free",    # 128K ctx, Vision
    "google/gemma-3-27b-it:free",                       # 131K ctx, Vision
]

# Gemini (최종 폴백)
GEMINI_MODEL = "gemini-2.0-flash"

DB_PATH = "data/telegram_summary.db"
SESSIONS_DIR = "data/sessions"
IMAGES_DIR = "data/images"

MAX_IMAGES_PER_CHANNEL_PER_DAY = 3
MESSAGE_DELAY = 0.5      # 채널 간 딜레이 (초)
IMAGE_DELAY = 1.5        # 이미지 다운로드 간 딜레이 (초)
MAX_CHARS_PER_CHANNEL = 3000        # 일일 요약: 채널당 LLM 입력 최대 글자수
MAX_CHARS_PER_CHANNEL_WEEKLY = 800  # 주간 요약: 채널당 글자수 (7일×23채널 = 약 13만자 이내)

TELEGRAM_MAX_LEN = 4096  # 텔레그램 메시지 최대 길이

COLLECT_HOURS = [0, 4, 8, 12, 16, 18, 20]  # 자동 수집 시간
AUTO_SUMMARY_HOUR = 19          # 자동 일별 요약 시간 (저녁 7시)
