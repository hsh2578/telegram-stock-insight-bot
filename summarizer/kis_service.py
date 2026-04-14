"""KIS API sync 함수를 async로 감싸고 캐시 + 병렬 호출 지원.

주 용도:
- bot handlers (/stock, /chat, /summary) 에서 non-blocking 호출
- 같은 종목 반복 조회 시 5분 인메모리 캐시
- 병렬 fetch (현재가 + 수급 + 일봉)
"""

import asyncio
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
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


# ============================================
# 지수 / 시장 수급 / 환율 (신규)
# ============================================
async def get_kr_index(market: str) -> dict:
    key = ("kr_index", market.upper())
    return await _cached_call(key, CACHE_TTL_PRICE, kis_api.get_kr_index, market)


async def get_kr_sector_index(sector: str) -> dict:
    key = ("kr_sector", sector)
    return await _cached_call(key, CACHE_TTL_PRICE, kis_api.get_kr_sector_index, sector)


async def get_market_investor_flow(market: str = "KOSPI") -> dict:
    key = ("mkt_flow", market.upper())
    return await _cached_call(key, CACHE_TTL_TREND, kis_api.get_market_investor_flow, market)


async def get_foreign_institution_top(market: str = "KOSPI", top_n: int = 10) -> dict:
    key = ("fi_top", market.upper(), top_n)
    return await _cached_call(key, CACHE_TTL_TREND, kis_api.get_foreign_institution_top, market, top_n)


async def get_us_index(index: str) -> dict:
    key = ("us_index", index.upper())
    return await _cached_call(key, CACHE_TTL_PRICE, kis_api.get_us_index, index)


async def get_usd_krw_rate() -> dict:
    key = ("fx_usdkrw",)
    return await _cached_call(key, CACHE_TTL_PRICE, kis_api.get_usd_krw_rate)


# ============================================
# 시장 스냅샷: 요약 프롬프트에 사전 주입할 확정 수치
# ============================================
async def build_kr_market_snapshot() -> str:
    """한국장 요약용 시장 스냅샷. 지수·시장 수급·환율·주요 업종 등락률·외국인 상위.

    반환: 프롬프트 앞에 붙일 한국어 텍스트 블록.
    Tool이 실패한 항목은 생략(절대 지어내지 않음).
    실패 시 어느 API가 실패했는지 로그에 명시 (이전엔 silent였음).
    """
    targets = [
        ("KOSPI", get_kr_index("KOSPI")),
        ("KOSDAQ", get_kr_index("KOSDAQ")),
        ("KOSPI_flow", get_market_investor_flow("KOSPI")),
        ("KOSDAQ_flow", get_market_investor_flow("KOSDAQ")),
        ("USD/KRW", get_usd_krw_rate()),
        ("반도체", get_kr_sector_index("반도체")),
        ("자동차", get_kr_sector_index("자동차")),
        ("은행", get_kr_sector_index("은행")),
        ("바이오", get_kr_sector_index("바이오")),
        ("외국인_상위", get_foreign_institution_top("KOSPI", 10)),
    ]
    results = await asyncio.gather(*(t[1] for t in targets), return_exceptions=True)
    by_name = dict(zip([t[0] for t in targets], results))

    # 실패 진단 로그
    fail_summary = []
    for name, r in by_name.items():
        if isinstance(r, Exception):
            fail_summary.append(f"{name}=Exc({type(r).__name__}:{r})")
        elif isinstance(r, dict) and r.get("error"):
            fail_summary.append(f"{name}=err({r.get('error')})")
    if fail_summary:
        logger.warning(f"[KIS KR 스냅샷] 실패 항목 {len(fail_summary)}/10: {'; '.join(fail_summary)}")

    kospi = by_name["KOSPI"]
    kosdaq = by_name["KOSDAQ"]
    kospi_flow = by_name["KOSPI_flow"]
    kosdaq_flow = by_name["KOSDAQ_flow"]
    fx = by_name["USD/KRW"]
    semi = by_name["반도체"]
    auto = by_name["자동차"]
    bank = by_name["은행"]
    bio = by_name["바이오"]
    fi_top = by_name["외국인_상위"]

    lines: list[str] = ["📊 KIS 실시간 확정 시장 데이터 (반드시 아래 수치만 사용)"]

    def _ok(d) -> bool:
        return isinstance(d, dict) and not d.get("error")

    if _ok(kospi):
        lines.append(
            f"- KOSPI: {kospi['현재가']} ({kospi['등락률']:+.2f}%, 전일대비 {kospi['전일대비']:+.2f})"
        )
    if _ok(kosdaq):
        lines.append(
            f"- KOSDAQ: {kosdaq['현재가']} ({kosdaq['등락률']:+.2f}%, 전일대비 {kosdaq['전일대비']:+.2f})"
        )

    # 시장 수급: KIS 모의투자는 모두 0으로 반환 → 0이면 "데이터 없음"으로 간주
    def _flow_has_data(flow) -> bool:
        if not _ok(flow):
            return False
        return any(
            int(flow.get(k, 0) or 0) != 0
            for k in ("외국인_순매수_백만원", "기관_순매수_백만원", "개인_순매수_백만원")
        )

    if _flow_has_data(kospi_flow):
        lines.append(
            f"- KOSPI 수급(백만원): 외국인 {kospi_flow['외국인_순매수_백만원']:+,}, "
            f"기관 {kospi_flow['기관_순매수_백만원']:+,}, "
            f"개인 {kospi_flow['개인_순매수_백만원']:+,}"
        )
    if _flow_has_data(kosdaq_flow):
        lines.append(
            f"- KOSDAQ 수급(백만원): 외국인 {kosdaq_flow['외국인_순매수_백만원']:+,}, "
            f"기관 {kosdaq_flow['기관_순매수_백만원']:+,}, "
            f"개인 {kosdaq_flow['개인_순매수_백만원']:+,}"
        )

    if _ok(fx) and float(fx.get("환율") or 0) > 0:
        lines.append(f"- USD/KRW: {fx['환율']}")

    # 업종: 0값(미지원)은 제외
    sector_parts = []
    for s in (semi, auto, bank, bio):
        if _ok(s) and float(s.get("현재가") or 0) > 0:
            sector_parts.append(f"{s['업종명']} {s['등락률']:+.2f}%")
    if sector_parts:
        lines.append("- 업종 등락률: " + ", ".join(sector_parts))

    if _ok(fi_top) and fi_top.get("상위_종목"):
        top5 = fi_top["상위_종목"][:5]
        names = ", ".join(f"{x['종목명']}({x['등락률']:+.2f}%)" for x in top5 if x.get("종목명"))
        if names:
            lines.append(f"- 외국인/기관 순매수 상위: {names}")

    if len(lines) == 1:
        return ""  # 아무것도 못 가져옴
    return "\n".join(lines) + "\n"


async def build_us_market_snapshot() -> str:
    """미국장 요약용 시장 스냅샷. 나스닥/S&P/다우 + USD/KRW.

    KIS 모의투자는 DJI(다우) 조회가 간헐적으로 0 반환 → current>0 가드로 차단.
    0값이 프롬프트에 들어가면 LLM이 "다우 0.0 (0.00%)" 같은 환각 서술 생성.
    """
    nasdaq, sp500, dow, fx = await asyncio.gather(
        get_us_index("NASDAQ"),
        get_us_index("SP500"),
        get_us_index("DOW"),
        get_usd_krw_rate(),
        return_exceptions=True,
    )

    lines: list[str] = ["📊 KIS 실시간 확정 시장 데이터 (반드시 아래 수치만 사용)"]

    def _ok_index(d) -> bool:
        """지수 응답 정상 + 현재가 > 0 확인 (KIS 0값 방지)."""
        if not isinstance(d, dict):
            return False
        if d.get("error"):
            return False
        try:
            return float(d.get("현재가") or 0) > 0
        except (TypeError, ValueError):
            return False

    def _ok(d) -> bool:
        return isinstance(d, dict) and not d.get("error")

    if _ok_index(nasdaq):
        lines.append(
            f"- 나스닥: {nasdaq['현재가']} ({nasdaq['등락률']:+.2f}%, 전일대비 {nasdaq['전일대비']:+.2f})"
        )
    if _ok_index(sp500):
        lines.append(
            f"- S&P500: {sp500['현재가']} ({sp500['등락률']:+.2f}%, 전일대비 {sp500['전일대비']:+.2f})"
        )
    if _ok_index(dow):
        lines.append(
            f"- 다우: {dow['현재가']} ({dow['등락률']:+.2f}%, 전일대비 {dow['전일대비']:+.2f})"
        )
    if _ok(fx):
        lines.append(f"- USD/KRW: {fx['환율']}")

    if len(lines) == 1:
        return ""
    return "\n".join(lines) + "\n"


# ============================================
# 채널 메시지 → 자주 언급된 종목 추출 → KIS 사전 조회 블록
# (LLM Tool Calling이 종종 호출 안 하는 종목 환각을 사전 차단)
# ============================================
_US_TICKER_RE = re.compile(r"\(([A-Z]{2,5})\)")
_US_TICKER_BLACKLIST = {
    # 통화·국가
    "KOSPI", "KOSDAQ", "USD", "KRW", "EUR", "JPY", "CNY", "USA", "EU", "UK",
    # 매크로 지표
    "GDP", "CPI", "PPI", "PCE", "FOMC", "FED", "ECB", "ETF", "BOJ", "BOK",
    "QE", "QT", "ISM", "FRED", "CPI",
    # 산업·기술 약어
    "AI", "IT", "OS", "EV", "SUV", "API", "ML", "VR", "AR", "IPO", "MA",
    "HBM", "EUV", "DRAM", "NAND", "PCB", "OLED", "LCD", "LED", "SSD", "HDD",
    "RAM", "USB", "GPU", "CPU", "TPU", "ASIC", "FPGA", "SOC", "MCU",
    # 재무 지표
    "PER", "PBR", "EPS", "ROE", "ROA", "BPS", "DPS", "EBIT", "EBITDA",
    "DCF", "IRR", "ROI", "WACC", "CAGR",
    # 직책·일반
    "OK", "NO", "YES", "CEO", "CFO", "COO", "CTO", "CMO", "CIO", "CPO",
    "ETC", "BUY", "SELL", "HOLD", "VC", "PE", "IR", "PR", "HR", "RND",
    # 기술적 분석 지표
    "RSI", "MACD", "EMA", "SMA", "WMA", "OBV", "ADX", "ATR", "DMI",
    "BB", "KDJ", "STO", "CCI", "ICH", "VWAP", "TWAP", "PSAR",
    # 원자재·자원 약어
    "WTI", "OPEC", "LNG", "LPG", "REE",
    # 거래·주문 용어
    "ASK", "BID", "TWAP", "VWAP", "TWA", "DMA", "OTC",
}


def _count_kr_stock_mentions(messages: list[dict]) -> "Counter[tuple[str, str]]":
    """채널 메시지 본문에서 stock_master에 등록된 종목명 등장 횟수 카운트.

    - 길이 ≤ 3인 짧은 별칭(SK, LG, SM 등)은 단어 경계 체크 (substring 부풀림 방지)
    - 길이 ≥ 4인 종목명은 일반 substring 카운트 (한글 단어경계는 까다로워서 4자+ 는 충분히 specific)
    - 종목코드 6자리 직접 매칭도 추가

    Returns: Counter[(종목명, 종목코드)] = 멘션 횟수
    """
    from collections import Counter
    from utils.stock_resolver import _load, resolve_stock_code

    data = _load()
    name_to_check: list[str] = []
    name_to_check.extend(data.get("stocks", {}).keys())
    name_to_check.extend(data.get("aliases", {}).keys())
    code_pattern = re.compile(r"\b(\d{6})\b")

    all_text = " ".join((m.get("text") or "") for m in messages)

    counter: "Counter[tuple[str, str]]" = Counter()
    for name in name_to_check:
        if len(name) < 2:
            continue

        if len(name) <= 3:
            # 짧은 별칭: 한글/영문/숫자 경계 체크 → "SK"가 "SK하이닉스" 안에서 카운트되지 않게
            pattern = re.compile(
                r"(?<![가-힣A-Za-z0-9])" + re.escape(name) + r"(?![가-힣A-Za-z0-9])"
            )
            cnt = len(pattern.findall(all_text))
        else:
            cnt = all_text.count(name)

        if cnt <= 0:
            continue
        code, canonical = resolve_stock_code(name)
        if not code:
            continue
        key_name = canonical or name
        counter[(key_name, code)] += cnt

    # 코드 직접 매칭
    for m in code_pattern.findall(all_text):
        canonical = next(
            (n for n, c in data.get("stocks", {}).items() if c == m),
            None,
        )
        if canonical:
            counter[(canonical, m)] += 1
    return counter


def _count_us_ticker_mentions(messages: list[dict]) -> "Counter[str]":
    """채널 메시지에서 (NVDA), (AAPL) 같은 미국 ticker 패턴 추출."""
    from collections import Counter

    counter: "Counter[str]" = Counter()
    for m in messages:
        text = m.get("text") or ""
        for ticker in _US_TICKER_RE.findall(text):
            if ticker in _US_TICKER_BLACKLIST:
                continue
            counter[ticker] += 1
    return counter


async def build_top_kr_stocks_snapshot(
    messages: list[dict], top_n: int = 7
) -> str:
    """한국 채널에서 가장 자주 언급된 종목 N개 KIS 실시간 시세·수급 블록.

    LLM Tool Calling 미작동 시 환각 차단용 사전 주입.
    """
    counter = _count_kr_stock_mentions(messages)
    if not counter:
        return ""
    top = counter.most_common(top_n)

    # 병렬 조회: 각 종목당 시세 + 5일 수급
    fetches = []
    for (_, code), _ in top:
        fetches.append(get_current_price(code))
        fetches.append(get_investor_trend(code, days=5))
    results = await asyncio.gather(*fetches, return_exceptions=True)

    lines: list[str] = ["📌 채널 주목 한국 종목 KIS 실시간 (사용 가능한 수치만)"]
    for i, ((name, code), mention) in enumerate(top):
        price = results[i * 2]
        trend = results[i * 2 + 1]

        if not isinstance(price, dict) or price.get("error"):
            continue
        cur = price.get("현재가") or 0
        if not cur:
            continue

        chg_pct = price.get("등락률") or 0
        chg_abs = price.get("전일대비") or 0
        per = price.get("PER") or 0
        mcap = price.get("시가총액") or 0

        parts = [f"{cur:,}원 ({chg_pct:+.2f}%, 전일비 {chg_abs:+,})"]
        if per and per > 0:
            parts.append(f"PER {per:.1f}")
        if mcap and mcap > 0:
            # KIS hts_avls 단위 = 억원 → 조원으로 환산 (1조 = 10,000억)
            parts.append(f"시총 {mcap / 10_000:.1f}조")

        # 5일 누적 수급 (백만원 → 억원으로 환산: ÷100)
        if isinstance(trend, dict) and not trend.get("error"):
            f5 = (trend.get("외국인_순매수") or 0) // 100
            o5 = (trend.get("기관_순매수") or 0) // 100
            parts.append(f"5일 외인 {f5:+,}억, 기관 {o5:+,}억")

        lines.append(f"- {name}({code}) 채널{mention}회: " + ", ".join(parts))

    if len(lines) == 1:
        return ""
    return "\n".join(lines) + "\n"


async def _fetch_us_price_with_fallback(ticker: str) -> dict:
    """NAS 시도 → 실패/0값이면 NYS 재시도 (META, JPM 같은 NYSE 종목 대응)."""
    nas = await get_us_current_price(ticker, "NAS")
    if isinstance(nas, dict) and not nas.get("error"):
        cur = nas.get("현재가") or 0
        try:
            if float(cur) > 0:
                return nas
        except (TypeError, ValueError):
            pass
    # NAS 실패/0값 → NYS 재시도
    nys = await get_us_current_price(ticker, "NYS")
    if isinstance(nys, dict) and not nys.get("error"):
        cur = nys.get("현재가") or 0
        try:
            if float(cur) > 0:
                return nys
        except (TypeError, ValueError):
            pass
    return nas if isinstance(nas, dict) else {"error": "NAS/NYS 모두 실패"}


async def build_top_us_stocks_snapshot(
    messages: list[dict], top_n: int = 7
) -> str:
    """미국 채널에서 가장 자주 언급된 ticker N개 KIS 실시간 시세 블록.

    LLM Tool Calling 미작동 시 환각 차단용 사전 주입.
    NAS 실패 시 NYS 자동 재시도 (META, JPM 등 NYSE 종목).
    """
    counter = _count_us_ticker_mentions(messages)
    if not counter:
        return ""
    top = counter.most_common(top_n)

    fetches = [_fetch_us_price_with_fallback(ticker) for ticker, _ in top]
    results = await asyncio.gather(*fetches, return_exceptions=True)

    lines: list[str] = ["📌 채널 주목 미국 종목 KIS 실시간 (사용 가능한 수치만)"]
    MIN_VOL = 500_000  # 거래량 50만주 미만 → 잘못 매칭된 ticker일 가능성 (LEO/IND/FCF 같은)
    for (ticker, mention), data in zip(top, results):
        if not isinstance(data, dict) or data.get("error"):
            continue
        cur = data.get("현재가") or 0
        if not cur:
            continue
        vol = data.get("거래량") or 0
        if vol < MIN_VOL:
            # 거래량 너무 적은 ticker는 잘못 매칭됐을 가능성 큼 (대형주 보장)
            continue
        chg_pct = data.get("등락률") or 0
        chg_abs = data.get("전일대비") or 0
        parts = [f"${cur:,.2f} ({chg_pct:+.2f}%, 전일비 {chg_abs:+.2f})", f"거래량 {vol:,}"]
        lines.append(f"- {ticker} 채널{mention}회: " + ", ".join(parts))

    if len(lines) == 1:
        return ""
    return "\n".join(lines) + "\n"


# ============================================
# 날짜·요일 헬퍼: LLM이 요일 계산 틀리는 문제 해결
# ============================================
_KST = timezone(timedelta(hours=9))
_WEEKDAY_KR = ["월", "화", "수", "목", "금", "토", "일"]


def build_date_context(days_ahead: int = 7) -> str:
    """현재 시각 + 앞으로 N일 날짜·요일 표를 프롬프트에 주입.

    LLM이 날짜-요일 매칭을 틀리는 문제를 방지.
    예:
        📅 날짜 참조표 (요일 계산은 반드시 아래 표만 사용)
        현재: 2026-04-13 월요일 03:00 KST
        내일 이후:
        - 2026-04-14 (화)
        - 2026-04-15 (수)
        ...
    "이번 주 주요 일정" 섹션은 반드시 이 표에 있는 날짜만 사용.
    """
    now = datetime.now(_KST)
    today_wd = _WEEKDAY_KR[now.weekday()]
    lines = [
        "📅 날짜 참조표 (요일 계산은 반드시 아래 표만 사용. 직접 계산하지 말 것)",
        f"현재: {now.strftime('%Y-%m-%d')} {today_wd}요일 {now.strftime('%H:%M')} KST",
        "앞으로 7일:",
    ]
    for i in range(1, days_ahead + 1):
        d = now + timedelta(days=i)
        wd = _WEEKDAY_KR[d.weekday()]
        lines.append(f"- {d.strftime('%Y-%m-%d')} ({wd})")
    lines.append("")
    lines.append("⚠️ '이번 주 주요 일정' 섹션은 반드시 (1) 위 날짜 중 하나 + (2) 채널 데이터에 명시된 이벤트, 두 조건 모두 만족 시에만 포함. 요일 표기는 위 표대로.")
    return "\n".join(lines) + "\n"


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
