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

# OpenRouter 텍스트 모델 폴백 체인 (Weekly Tokens 순, 텍스트+Vision 통합)
OPENROUTER_TEXT_MODELS = [
    "stepfun/step-3.5-flash:free",                     # 1.46T
    "openrouter/hunter-alpha",                          # 1.08T  (Vision)
    "arcee-ai/trinity-large-preview:free",              # 456B
    "nvidia/nemotron-3-super-120b-a12b:free",           # 358B
    "openrouter/healer-alpha",                          # 346B   (Vision)
    "z-ai/glm-4.5-air:free",                           # 51B
    "nvidia/nemotron-3-nano-30b-a3b:free",              # 35.7B
    "arcee-ai/trinity-mini:free",                       # 12.4B
    "nvidia/nemotron-nano-12b-v2-vl:free",              # 9.34B  (Vision)
    "nvidia/nemotron-nano-9b-v2:free",                  # 6.03B
    "qwen/qwen3-coder:free",                           # 1.56B
    "meta-llama/llama-3.3-70b-instruct:free",           # 1.14B
    "openai/gpt-oss-120b:free",                         # 730M
    "liquid/lfm-2.5-1.2b-thinking:free",                # 448M
    "mistralai/mistral-small-3.1-24b-instruct:free",    # 447M   (Vision)
    "google/gemma-3-27b-it:free",                       # 390M   (Vision)
]

# OpenRouter 이미지(Vision) 전용 모델 (이미지 포함 요청 시 사용)
OPENROUTER_VISION_MODELS = [
    "openrouter/hunter-alpha",                          # 1.08T
    "openrouter/healer-alpha",                          # 346B
    "nvidia/nemotron-nano-12b-v2-vl:free",              # 9.34B
    "mistralai/mistral-small-3.1-24b-instruct:free",    # 447M
    "google/gemma-3-27b-it:free",                       # 390M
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

COLLECT_HOURS = [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22]  # 자동 수집 시간 (2시간 간격)
AUTO_SUMMARY_HOUR = 19          # 자동 일별 요약 시간 (저녁 7시)
