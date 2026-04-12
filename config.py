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

# OpenAI API (2차 폴백, 유료 - 선택적)
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = "gpt-4o-mini"  # 저비용 고품질 ($0.15/$0.60 per 1M tokens)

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

# RAG 설정 (/chat 벡터 검색)
EMBEDDING_MODEL = "text-embedding-3-small"      # OpenAI: $0.02/1M tokens, 1536 dim
EMBEDDING_BATCH_SIZE = 100                      # 한 번에 임베딩할 메시지 수
EMBEDDING_MAX_CHARS = 8000                      # 메시지 임베딩 전 truncate 기준
CHAT_RAG_DAYS = 30                              # /chat 벡터 검색 범위 (일) - 한 달 풀
CHAT_TOP_K = 50                                 # 최종 LLM에 전달할 메시지 수
CHAT_RECENT_DAYS = 0                            # recent 블록 미사용 (RAG + 시간 감쇠가 처리)

# 시간 감쇠 재랭킹 (텔레그램 신선도 우선 원칙)
# 페널티 = CHAT_AGE_PENALTY_WEIGHT × (1 - exp(-나이일수 / CHAT_AGE_HALF_LIFE_DAYS))
CHAT_AGE_HALF_LIFE_DAYS = 7.0                   # 반감기 (일) - 1주일 지나면 페널티 63% 도달
CHAT_AGE_PENALTY_WEIGHT = 0.3                   # 최대 나이 페널티 (거리 스케일)
CHAT_RERANK_CANDIDATE_MULT = 4                  # 재랭킹 후보 풀 배수 (top_k × 4 = 200개 fetch)

MAX_IMAGES_PER_CHANNEL_PER_DAY = 3
MESSAGE_DELAY = 0.5      # 채널 간 딜레이 (초)
IMAGE_DELAY = 1.5        # 이미지 다운로드 간 딜레이 (초)
MAX_CHARS_PER_CHANNEL = 3000        # 일일 요약: 채널당 LLM 입력 최대 (최신 메시지 우선 유지)
MAX_CHARS_PER_CHANNEL_WEEKLY = 800  # 주간 요약: 채널당 글자수 (7일×23채널 = 약 13만자 이내)

TELEGRAM_MAX_LEN = 4096  # 텔레그램 메시지 최대 길이

COLLECT_HOURS = list(range(24))  # 자동 수집 시간 (1시간 간격, 0~23시)
AUTO_SUMMARY_HOUR = 19          # 자동 한국 일별 요약 시간 (저녁 7시, 월~금)
AUTO_US_SUMMARY_HOUR = 7        # 자동 미국 일별 요약 시간 (아침 7시, 화~토)
WEEKEND_SUMMARY_HOUR = 6        # 주말 종합 요약 시간 (월요일 오전 6시, 토+일 정리)
