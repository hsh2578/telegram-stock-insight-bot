from __future__ import annotations
import asyncio
import time
from utils.logger import logger

_last_call: float = 0.0
_calls_this_minute: int = 0
_minute_start: float = time.time()
_daily_calls: int = 0
_day_start: float = time.time()
_lock: asyncio.Lock | None = None  # 동시 요청 race condition 방지

MAX_PER_MIN = 15
MAX_PER_DAY = 1500
MIN_DELAY = 3.0  # 최소 호출 간격 (초)


def _get_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


async def acquire() -> None:
    global _last_call, _calls_this_minute, _minute_start, _daily_calls, _day_start

    async with _get_lock():
        now = time.time()

        # 일별 리셋
        if now - _day_start >= 86400:
            _daily_calls = 0
            _day_start = now

        # 분별 리셋
        if now - _minute_start >= 60:
            _calls_this_minute = 0
            _minute_start = now

        # 일일 한도 초과
        if _daily_calls >= MAX_PER_DAY:
            raise RuntimeError("API 일일 한도(1500회)를 초과했습니다.")

        # 분당 한도 초과 시 대기
        if _calls_this_minute >= MAX_PER_MIN:
            wait = 60 - (now - _minute_start)
            logger.warning(f"분당 한도 도달, {wait:.1f}초 대기...")
            await asyncio.sleep(wait)
            _calls_this_minute = 0
            _minute_start = time.time()

        # 최소 간격 보장
        elapsed = time.time() - _last_call
        if elapsed < MIN_DELAY:
            await asyncio.sleep(MIN_DELAY - elapsed)

        _last_call = time.time()
        _calls_this_minute += 1
        _daily_calls += 1


def get_status() -> dict:
    return {
        "daily_calls": _daily_calls,
        "daily_limit": MAX_PER_DAY,
        "minute_calls": _calls_this_minute,
        "minute_limit": MAX_PER_MIN,
    }
