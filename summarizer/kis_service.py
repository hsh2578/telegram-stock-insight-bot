"""KIS API sync 함수를 async로 감싸고 캐시 + 병렬 호출 지원.

주 용도:
- bot handlers (/stock, /chat, /summary) 에서 non-blocking 호출
- 같은 종목 반복 조회 시 5분 인메모리 캐시
- 병렬 fetch (현재가 + 수급 + 일봉)
"""

import asyncio
import time
from datetime import datetime
from typing import Any

from crawler import kis_api
from utils.logger import logger


# ============================================
# 인메모리 캐시 (키 = (func_name, args), 값 = (ts, result))
# ============================================
_cache: dict[tuple, tuple[float, Any]] = {}
_cache_lock = asyncio.Lock()

# TTL 설정 (초)
CACHE_TTL_PRICE = 300       # 5분 - 현재가
CACHE_TTL_TREND = 1800      # 30분 - 수급 (일 단위 집계라 짧을 필요 없음)
CACHE_TTL_DAILY = 3600      # 1시간 - 일봉
CACHE_TTL_FINANCE = 86400   # 24시간 - 재무 (분기 단위 변동)


async def _run_sync(func, *args, **kwargs) -> Any:
    """sync 함수를 executor에서 실행."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: func(*args, **kwargs))


async def _cached_call(key: tuple, ttl: int, func, *args, **kwargs) -> Any:
    """캐시가 있고 TTL 안이면 반환, 없으면 sync 호출 후 캐시."""
    now = time.time()
    async with _cache_lock:
        cached = _cache.get(key)
        if cached and (now - cached[0]) < ttl:
            return cached[1]

    # 캐시 miss: sync 호출
    try:
        result = await _run_sync(func, *args, **kwargs)
    except Exception as e:
        logger.warning(f"KIS 호출 실패 {key[0]}{args}: {e}")
        return {"error": str(e)}

    async with _cache_lock:
        _cache[key] = (now, result)

    return result


# ============================================
# 공개 async 함수
# ============================================
async def get_current_price(code: str) -> dict:
    """현재가 + 기본 시세 (캐시 TTL 5분)."""
    key = ("price", code)
    return await _cached_call(key, CACHE_TTL_PRICE, kis_api.get_current_price, code)


async def get_investor_trend(code: str, days: int = 10) -> dict:
    """수급 동향 (캐시 TTL 30분)."""
    key = ("trend", code, days)
    return await _cached_call(key, CACHE_TTL_TREND, kis_api.get_investor_trend, code, days)


async def get_daily_price(code: str, days: int = 60) -> list[dict]:
    """일봉 OHLCV (캐시 TTL 1시간)."""
    key = ("daily", code, days)
    result = await _cached_call(key, CACHE_TTL_DAILY, kis_api.get_daily_price, code, days)
    return result if isinstance(result, list) else []


async def get_us_current_price(ticker: str, excd: str = "NAS") -> dict:
    """미국 주식 현재가 (캐시 TTL 5분)."""
    key = ("us_price", ticker, excd)
    return await _cached_call(key, CACHE_TTL_PRICE, kis_api.get_us_current_price, ticker, excd)


async def get_all_financials(code: str, period: str = "0") -> dict:
    """재무 7개 (캐시 TTL 24시간)."""
    key = ("finance", code, period)
    return await _cached_call(key, CACHE_TTL_FINANCE, kis_api.get_all_financials, code, period)


# ============================================
# 고수준 조합 함수: "종목 스냅샷"
# ============================================
async def get_stock_snapshot(code: str, days_trend: int = 10, days_daily: int = 60) -> dict:
    """단일 종목 스냅샷 (현재가 + 수급 + 일봉 병렬 조회).

    Returns:
        {
            "code": "005930",
            "price": {...} | {"error": ...},
            "trend": {...} | {"error": ...},
            "daily": [...] | [],
            "error": str | None  # 전부 실패했을 때
        }
    """
    price, trend, daily = await asyncio.gather(
        get_current_price(code),
        get_investor_trend(code, days_trend),
        get_daily_price(code, days_daily),
        return_exceptions=True,
    )

    def _normalize_result(r: Any) -> Any:
        """Exception 이면 error dict 로 변환."""
        if isinstance(r, Exception):
            return {"error": str(r)}
        return r

    result = {
        "code": code,
        "price": _normalize_result(price),
        "trend": _normalize_result(trend),
        "daily": _normalize_result(daily),
    }

    # 전부 에러면 error 플래그
    has_price = isinstance(result["price"], dict) and not result["price"].get("error")
    has_trend = isinstance(result["trend"], dict) and not result["trend"].get("error")
    has_daily = isinstance(result["daily"], list) and len(result["daily"]) > 0

    if not has_price and not has_trend and not has_daily:
        result["error"] = "KIS 데이터를 전혀 가져오지 못했습니다"

    return result


async def clear_cache() -> int:
    """캐시 전체 삭제. 디버깅용. 삭제된 엔트리 수 반환."""
    async with _cache_lock:
        n = len(_cache)
        _cache.clear()
    return n
