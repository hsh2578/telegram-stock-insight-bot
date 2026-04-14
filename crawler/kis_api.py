from __future__ import annotations
"""한국투자증권 OpenAPI 래퍼 (sync 버전).

기능:
- OAuth 토큰 발급 + 파일 캐시 (23시간 TTL)
- Rate limiter (18 req/sec)
- 국내 주식 현재가 / 수급 / 일봉
- 해외 주식 (미국) 현재가 / 일봉
- 재무 7개 엔드포인트 (손익/대차/재무비율/수익성/안정성/성장성/기타)

⚠️ 중요:
- 반환 dict의 키는 모두 **한글** 입니다 (PER, 시가총액, 현재가 등).
  영문 키(per, stck_prpr 등)로 접근하면 KeyError 또는 0 반환됩니다.
- 이 모듈은 sync. async 래퍼는 summarizer/kis_service.py 참조.

출처: "주식 ai 리서치 리포트 에이전트" 프로젝트의 kis_api.py 를 이식하고
하드코딩 키 제거, 캐시 경로 조정, 프로젝트 logger 연동으로 수정.
"""

import os
import json
import threading
import time
import requests
from datetime import datetime, timedelta

import config
from utils.logger import logger


session = requests.Session()


# ============================================
# Rate Limiter
# ============================================
class _RateLimiter:
    def __init__(self, max_per_sec: int):
        self.min_interval = 1.0 / max_per_sec
        self.lock = threading.Lock()
        self.last = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            gap = self.last + self.min_interval - now
            if gap > 0:
                time.sleep(gap)
            self.last = time.monotonic()


_limiter = _RateLimiter(config.KIS_RATE_LIMIT_PER_SEC)


# ============================================
# 토큰 관리 (파일 캐시 + 메모리 캐시)
# ============================================
_token: str | None = None
_token_expires_at: datetime | None = None
_token_lock = threading.Lock()


def _load_token_cache() -> bool:
    """파일에서 토큰 캐시 로드. 만료되지 않았으면 전역에 주입하고 True."""
    global _token, _token_expires_at
    path = config.KIS_TOKEN_CACHE_PATH
    if not os.path.exists(path):
        return False
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        expires = datetime.fromisoformat(data["expires_at"])
        if datetime.now() < expires - timedelta(minutes=10):
            _token = data["token"]
            _token_expires_at = expires
            return True
    except Exception as e:
        logger.warning(f"KIS 토큰 캐시 로드 실패: {e}")
    return False


def _save_token_cache(token: str, expires_at: datetime) -> None:
    path = config.KIS_TOKEN_CACHE_PATH
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(
                {"token": token, "expires_at": expires_at.isoformat()},
                f,
            )
    except Exception as e:
        logger.warning(f"KIS 토큰 캐시 저장 실패: {e}")


def get_access_token() -> str:
    """KIS OAuth 액세스 토큰. 유효하면 캐시 반환, 아니면 새로 발급."""
    global _token, _token_expires_at

    if not config.KIS_APP_KEY or not config.KIS_APP_SECRET:
        raise RuntimeError("KIS_APP_KEY/KIS_APP_SECRET이 .env에 설정되지 않았습니다")

    with _token_lock:
        now = datetime.now()
        if _token and _token_expires_at and now < _token_expires_at - timedelta(minutes=5):
            return _token

        # 파일 캐시 시도
        if _load_token_cache() and _token:
            return _token

        # 새 토큰 발급
        resp = session.post(
            f"{config.KIS_BASE_URL}/oauth2/tokenP",
            headers={"Content-Type": "application/json"},
            json={
                "grant_type": "client_credentials",
                "appkey": config.KIS_APP_KEY,
                "appsecret": config.KIS_APP_SECRET,
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        _token = data["access_token"]
        _token_expires_at = now + timedelta(hours=23)
        _save_token_cache(_token, _token_expires_at)
        logger.info("KIS 토큰 발급 완료")
        return _token


def _make_headers(tr_id: str) -> dict:
    return {
        "Content-Type": "application/json; charset=utf-8",
        "authorization": f"Bearer {get_access_token()}",
        "appkey": config.KIS_APP_KEY,
        "appsecret": config.KIS_APP_SECRET,
        "tr_id": tr_id,
        "custtype": "P",
    }


def _api_get(url: str, tr_id: str, params: dict) -> dict:
    _limiter.wait()
    resp = session.get(url, headers=_make_headers(tr_id), params=params, timeout=10)
    resp.raise_for_status()
    return resp.json()


# ============================================
# 값 변환 헬퍼
# ============================================
def _safe_int(v, default: int = 0) -> int:
    try:
        return int(v)
    except (ValueError, TypeError):
        return default


def _safe_float(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (ValueError, TypeError):
        return default


# ============================================
# 1. 국내 주식 현재가 조회
# ============================================
def get_current_price(code: str) -> dict:
    """종목 현재가 및 기본 시세 조회 (한글 키로 반환)."""
    code6 = str(code).zfill(6)
    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/inquire-price"
    tr_id = "FHKST01010100"
    params = {
        "FID_COND_MRKT_DIV_CODE": "J",
        "FID_INPUT_ISCD": code6,
    }
    data = _api_get(url, tr_id, params)
    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    output = data.get("output", {})
    return {
        "종목코드": code6,
        "종목명": output.get("hts_kor_isnm", ""),
        "현재가": _safe_int(output.get("stck_prpr")),
        "전일대비": _safe_int(output.get("prdy_vrss")),
        "등락률": _safe_float(output.get("prdy_ctrt")),
        "거래량": _safe_int(output.get("acml_vol")),
        "거래대금": _safe_int(output.get("acml_tr_pbmn")),
        "시가": _safe_int(output.get("stck_oprc")),
        "고가": _safe_int(output.get("stck_hgpr")),
        "저가": _safe_int(output.get("stck_lwpr")),
        "52주최고": _safe_int(output.get("stck_dryy_hgpr")),
        "52주최저": _safe_int(output.get("stck_dryy_lwpr")),
        "시가총액": _safe_int(output.get("hts_avls")),  # 단위: 억
        "PER": _safe_float(output.get("per")),
        "PBR": _safe_float(output.get("pbr")),
        "EPS": _safe_float(output.get("eps")),
        "BPS": _safe_float(output.get("bps")),
    }


# ============================================
# 2. 투자자별 매매동향
# ============================================
def get_investor_trend(code: str, days: int = 10) -> dict:
    """외국인/기관/개인 순매수 동향 (최근 N일, 한글 키)."""
    code6 = str(code).zfill(6)
    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/inquire-investor"
    tr_id = "FHKST01010900"
    params = {
        "FID_COND_MRKT_DIV_CODE": "J",
        "FID_INPUT_ISCD": code6,
    }
    data = _api_get(url, tr_id, params)
    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    items = data.get("output", [])
    if not items:
        return {"error": "데이터 없음"}

    recent = items[:days]
    foreign_net = 0       # 단위: 백만원 (거래대금 기준)
    institution_net = 0
    individual_net = 0
    detail: list[dict] = []

    for item in recent:
        # 거래대금(백만원) 사용. 수량(qty)이 아니라 _tr_pbmn 필드를 써야 "+1억원" 같은 의미 있는 수치.
        f_amt = _safe_int(item.get("frgn_ntby_tr_pbmn"))
        i_amt = _safe_int(item.get("orgn_ntby_tr_pbmn"))
        p_amt = _safe_int(item.get("prsn_ntby_tr_pbmn"))

        foreign_net += f_amt
        institution_net += i_amt
        individual_net += p_amt

        detail.append({
            "날짜": item.get("stck_bsop_date", ""),
            "외국인_백만원": f_amt,
            "기관_백만원": i_amt,
            "개인_백만원": p_amt,
        })

    return {
        "기간": f"최근 {len(recent)}일",
        "단위": "백만원",
        "외국인_순매수": foreign_net,
        "기관_순매수": institution_net,
        "개인_순매수": individual_net,
        "detail": detail,
    }


# ============================================
# 3. 기간별 시세 (일봉)
# ============================================
def get_daily_price(code: str, days: int = 60) -> list[dict]:
    """최근 N일간 일봉 OHLCV (한글 키)."""
    code6 = str(code).zfill(6)
    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
    tr_id = "FHKST03010100"

    end_date = datetime.now().strftime("%Y%m%d")
    start_date = (datetime.now() - timedelta(days=days * 2)).strftime("%Y%m%d")

    params = {
        "FID_COND_MRKT_DIV_CODE": "J",
        "FID_INPUT_ISCD": code6,
        "FID_INPUT_DATE_1": start_date,
        "FID_INPUT_DATE_2": end_date,
        "FID_PERIOD_DIV_CODE": "D",
        "FID_ORG_ADJ_PRC": "1",
    }
    data = _api_get(url, tr_id, params)
    if data.get("rt_cd") != "0":
        return []

    items = data.get("output2", [])
    result: list[dict] = []
    for item in items[:days]:
        result.append({
            "날짜": item.get("stck_bsop_date", ""),
            "시가": _safe_int(item.get("stck_oprc")),
            "고가": _safe_int(item.get("stck_hgpr")),
            "저가": _safe_int(item.get("stck_lwpr")),
            "종가": _safe_int(item.get("stck_clpr")),
            "거래량": _safe_int(item.get("acml_vol")),
        })
    return result


# ============================================
# 3-2. 국내 지수 (KOSPI / KOSDAQ)
# ============================================
_KR_INDEX_CODE = {
    "KOSPI": "0001",
    "코스피": "0001",
    "KOSDAQ": "1001",
    "코스닥": "1001",
    "KOSPI200": "2001",
    "코스피200": "2001",
}


def get_kr_index(market: str) -> dict:
    """국내 지수 현재가.

    market: "KOSPI", "KOSDAQ", "KOSPI200" (대소문자·한글 허용)
    """
    key = market.upper().strip()
    code = _KR_INDEX_CODE.get(key) or _KR_INDEX_CODE.get(market.strip())
    if not code:
        return {"error": f"알 수 없는 지수명: {market} (허용: KOSPI, KOSDAQ, KOSPI200)"}

    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/inquire-index-price"
    tr_id = "FHPUP02100000"
    params = {
        "FID_COND_MRKT_DIV_CODE": "U",
        "FID_INPUT_ISCD": code,
    }
    data = _api_get(url, tr_id, params)
    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    output = data.get("output", {})
    return {
        "지수명": market,
        "지수코드": code,
        "현재가": _safe_float(output.get("bstp_nmix_prpr")),
        "전일대비": _safe_float(output.get("bstp_nmix_prdy_vrss")),
        "등락률": _safe_float(output.get("bstp_nmix_prdy_ctrt")),
        "거래량": _safe_int(output.get("acml_vol")),
        "시가": _safe_float(output.get("bstp_nmix_oprc")),
        "고가": _safe_float(output.get("bstp_nmix_hgpr")),
        "저가": _safe_float(output.get("bstp_nmix_lwpr")),
    }


# ============================================
# 3-3. 업종별 지수 (반도체, 자동차 등)
# ============================================
# KIS 업종 코드 (잘 쓰이는 것들, FID_COND_MRKT_DIV_CODE=U)
_KR_SECTOR_CODE = {
    "제조업": "2101",
    "전기전자": "2201",
    "반도체": "2207",
    "운수장비": "2202",
    "자동차": "2202",
    "화학": "2203",
    "철강금속": "2205",
    "의료정밀": "2206",
    "건설": "2208",
    "유통": "2303",
    "운수창고": "2301",
    "통신": "2302",
    "금융": "2401",
    "은행": "2402",
    "증권": "2403",
    "보험": "2404",
    "서비스업": "2501",
    "바이오": "2601",
    "의약품": "2601",
    "게임": "2602",
}


def get_kr_sector_index(sector: str) -> dict:
    """업종별 지수 현재가·등락률.

    sector: "반도체", "자동차", "은행", "바이오" 등 (한글 기준)
    """
    code = _KR_SECTOR_CODE.get(sector.strip())
    if not code:
        return {
            "error": f"알 수 없는 업종: {sector}",
            "허용_업종": list(_KR_SECTOR_CODE.keys()),
        }

    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/inquire-index-price"
    tr_id = "FHPUP02100000"
    params = {
        "FID_COND_MRKT_DIV_CODE": "U",
        "FID_INPUT_ISCD": code,
    }
    data = _api_get(url, tr_id, params)
    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    output = data.get("output", {})
    return {
        "업종명": sector,
        "업종코드": code,
        "현재가": _safe_float(output.get("bstp_nmix_prpr")),
        "전일대비": _safe_float(output.get("bstp_nmix_prdy_vrss")),
        "등락률": _safe_float(output.get("bstp_nmix_prdy_ctrt")),
    }


# ============================================
# 3-4. 시장 전체 투자자별 매매동향 (KOSPI/KOSDAQ 외국인·기관·개인)
# ============================================
def get_market_investor_flow(market: str = "KOSPI") -> dict:
    """KOSPI/KOSDAQ 전체 시장의 외국인/기관/개인 순매수 금액 (당일).

    market: "KOSPI" 또는 "KOSDAQ"
    단위: 백만원
    """
    key = market.upper().strip()
    if key in ("KOSPI", "코스피"):
        market_code = "0001"
    elif key in ("KOSDAQ", "코스닥"):
        market_code = "1001"
    else:
        return {"error": f"알 수 없는 시장: {market} (허용: KOSPI, KOSDAQ)"}

    # 시장별 투자자매매동향 (일별)
    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/inquire-investor-daily-by-market"
    tr_id = "FHPTJ04040000"
    today_str = datetime.now().strftime("%Y%m%d")
    params = {
        "FID_COND_MRKT_DIV_CODE": "U",
        "FID_INPUT_ISCD": market_code,
        "FID_INPUT_ISCD_1": "KSP" if market_code == "0001" else "KSQ",
        "FID_INPUT_ISCD_2": "Y",
        "FID_INPUT_DATE_1": today_str,
        "FID_INPUT_DATE_2": today_str,
    }
    try:
        data = _api_get(url, tr_id, params)
    except Exception as e:
        return {"error": f"KIS 호출 실패: {e}"}

    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    items = data.get("output", [])
    if not items:
        return {"error": "데이터 없음 (장 시간 외일 수 있음)"}

    # output[0] = 가장 최근일
    latest = items[0] if isinstance(items, list) else items
    return {
        "시장": market,
        "일자": latest.get("stck_bsop_date", ""),
        "외국인_순매수_백만원": _safe_int(latest.get("frgn_ntby_tr_pbmn")),
        "기관_순매수_백만원": _safe_int(latest.get("orgn_ntby_tr_pbmn")),
        "개인_순매수_백만원": _safe_int(latest.get("prsn_ntby_tr_pbmn")),
    }


# ============================================
# 3-5. 외국인/기관 순매수 상위 종목
# ============================================
def get_foreign_institution_top(market: str = "KOSPI", top_n: int = 10) -> dict:
    """외국인·기관 순매수 상위 종목 (당일).

    market: "KOSPI" / "KOSDAQ"
    """
    key = market.upper().strip()
    if key in ("KOSPI", "코스피"):
        market_div = "0000"  # 전체 시장
    elif key in ("KOSDAQ", "코스닥"):
        market_div = "1001"
    else:
        market_div = "0000"

    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/quotations/foreign-institution-total"
    tr_id = "FHPTJ04400000"
    params = {
        "FID_COND_MRKT_DIV_CODE": "V",
        "FID_COND_SCR_DIV_CODE": "16449",
        "FID_INPUT_ISCD": market_div,
        "FID_DIV_CLS_CODE": "0",
        "FID_RANK_SORT_CLS_CODE": "0",  # 순매수
        "FID_ETC_CLS_CODE": "0",
    }
    try:
        data = _api_get(url, tr_id, params)
    except Exception as e:
        return {"error": f"KIS 호출 실패: {e}"}

    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    items = data.get("output", [])
    result = []
    for item in items[:top_n]:
        result.append({
            "종목코드": item.get("mksc_shrn_iscd", ""),
            "종목명": item.get("hts_kor_isnm", ""),
            "현재가": _safe_int(item.get("stck_prpr")),
            "등락률": _safe_float(item.get("prdy_ctrt")),
            "외국인_순매수": _safe_int(item.get("frgn_ntby_qty")),
            "기관_순매수": _safe_int(item.get("orgn_ntby_qty")),
        })

    return {"시장": market, "상위_종목": result}


# ============================================
# 4. 해외 주식 현재가 (미국)
# ============================================
def get_us_current_price(ticker: str, excd: str = "NAS") -> dict:
    """미국 주식 현재가 (excd: NAS=나스닥, NYS=뉴욕, AMS=아멕스)."""
    url = f"{config.KIS_BASE_URL}/uapi/overseas-price/v1/quotations/price"
    tr_id = "HHDFS00000300"
    params = {
        "AUTH": "",
        "EXCD": excd,
        "SYMB": ticker.upper(),
    }
    data = _api_get(url, tr_id, params)
    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    output = data.get("output", {})
    return {
        "티커": ticker.upper(),
        "거래소": excd,
        "종목명": output.get("rsym", ""),
        "현재가": _safe_float(output.get("last")),
        "전일대비": _safe_float(output.get("diff")),
        "등락률": _safe_float(output.get("rate")),
        "거래량": _safe_int(output.get("tvol")),
        "시가": _safe_float(output.get("open")),
        "고가": _safe_float(output.get("high")),
        "저가": _safe_float(output.get("low")),
        "52주최고": _safe_float(output.get("h52p")),
        "52주최저": _safe_float(output.get("l52p")),
        "PER": _safe_float(output.get("perx")),
        "PBR": _safe_float(output.get("pbrx")),
        "EPS": _safe_float(output.get("epsx")),
        "BPS": _safe_float(output.get("bpsx")),
    }


# ============================================
# 4-2. 미국 지수 (나스닥 / S&P500 / 다우)
# ============================================
_US_INDEX_SYMBOL = {
    "NASDAQ": "COMP",
    "나스닥": "COMP",
    "SP500": "SPX",
    "S&P500": "SPX",
    "S&P": "SPX",
    "DOW": "DJI",
    "다우": "DJI",
}


def get_us_index(index: str) -> dict:
    """미국 지수 현재가.

    index: "NASDAQ" / "SP500" / "DOW" (대소문자·한글 허용)
    """
    key = index.upper().strip().replace(" ", "")
    symbol = _US_INDEX_SYMBOL.get(key) or _US_INDEX_SYMBOL.get(index.strip())
    if not symbol:
        return {"error": f"알 수 없는 지수: {index} (허용: NASDAQ, SP500, DOW)"}

    url = f"{config.KIS_BASE_URL}/uapi/overseas-price/v1/quotations/inquire-daily-chartprice"
    tr_id = "FHKST03030100"
    today = datetime.now().strftime("%Y%m%d")
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y%m%d")
    params = {
        "FID_COND_MRKT_DIV_CODE": "N",
        "FID_INPUT_ISCD": symbol,
        "FID_INPUT_DATE_1": week_ago,
        "FID_INPUT_DATE_2": today,
        "FID_PERIOD_DIV_CODE": "D",
    }
    try:
        data = _api_get(url, tr_id, params)
    except Exception as e:
        return {"error": f"KIS 호출 실패: {e}"}

    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    output1 = data.get("output1", {})
    output2 = data.get("output2", [])
    # output2는 최근일부터. 최근일 종가·전일비
    latest = output2[0] if output2 else {}
    prev_close = _safe_float(output2[1].get("ovrs_nmix_prpr")) if len(output2) >= 2 else 0.0
    current = _safe_float(latest.get("ovrs_nmix_prpr"))
    diff = current - prev_close if prev_close else 0.0
    pct = (diff / prev_close * 100) if prev_close else 0.0

    return {
        "지수": index,
        "심볼": symbol,
        "현재가": current,
        "전일대비": round(diff, 2),
        "등락률": round(pct, 2),
        "고가": _safe_float(latest.get("ovrs_nmix_hgpr")),
        "저가": _safe_float(latest.get("ovrs_nmix_lwpr")),
        "일자": latest.get("stck_bsop_date", ""),
    }


# ============================================
# 4-3. USD/KRW 환율
# ============================================
def get_usd_krw_rate() -> dict:
    """USD/KRW 환율 (해외주식 환율 조회).

    주의: KIS 환율 엔드포인트는 해외주식 매매용. 데이터가 없으면 error.
    """
    url = f"{config.KIS_BASE_URL}/uapi/overseas-stock/v1/trading/inquire-exchange-rate"
    tr_id = "VTRP6500R"  # 실전/모의 분리 가능. 없으면 error 반환
    params = {
        "CANO": "",
        "ACNT_PRDT_CD": "",
        "OVRS_EXCG_CD": "NASD",
    }
    try:
        data = _api_get(url, tr_id, params)
    except Exception as e:
        return {"error": f"KIS 환율 조회 실패 (미지원일 수 있음): {e}"}

    if data.get("rt_cd") != "0":
        return {"error": data.get("msg1", "조회 실패")}

    output = data.get("output", [])
    for item in output if isinstance(output, list) else [output]:
        if item.get("crcy_cd") in ("USD", "US"):
            return {
                "통화쌍": "USD/KRW",
                "환율": _safe_float(item.get("frst_bltn_exrt")),
            }
    return {"error": "USD 환율 항목 없음"}


# ============================================
# 5. 재무 데이터 (국내주식, 연간/분기)
# ============================================
def _fetch_finance(path: str, tr_id: str, code: str, period: str = "0") -> list[dict]:
    """KIS 재무 API 공통 호출. period: '0'=연간, '1'=분기."""
    url = f"{config.KIS_BASE_URL}/uapi/domestic-stock/v1/finance/{path}"
    params = {
        "FID_DIV_CLS_CODE": period,
        "fid_cond_mrkt_div_code": "J",
        "fid_input_iscd": str(code).zfill(6),
    }
    try:
        data = _api_get(url, tr_id, params)
    except Exception as e:
        logger.warning(f"KIS 재무 조회 실패 ({path}): {e}")
        return []

    if data.get("rt_cd") != "0":
        return []
    out = data.get("output", [])
    if isinstance(out, dict):
        out = [out]
    return out


def get_income_statement(code: str, period: str = "0") -> list[dict]:
    """손익계산서. 필드: stac_yymm, sale_account, bsop_prti, thtr_ntin 등."""
    return _fetch_finance("income-statement", "FHKST66430200", code, period)


def get_balance_sheet(code: str, period: str = "0") -> list[dict]:
    """대차대조표. 필드: total_aset, total_lblt, total_cptl 등."""
    return _fetch_finance("balance-sheet", "FHKST66430100", code, period)


def get_financial_ratio(code: str, period: str = "0") -> list[dict]:
    """재무비율 (매출성장률, ROE, EPS, BPS, 부채비율 등)."""
    return _fetch_finance("financial-ratio", "FHKST66430300", code, period)


def get_profit_ratio(code: str, period: str = "0") -> list[dict]:
    """수익성비율 (ROA, ROE, NPM, 매출총이익률)."""
    return _fetch_finance("profit-ratio", "FHKST66430400", code, period)


def get_stability_ratio(code: str, period: str = "0") -> list[dict]:
    """안정성비율 (부채비율, 차입금의존도, 유동비율, 당좌비율)."""
    return _fetch_finance("stability-ratio", "FHKST66430600", code, period)


def get_growth_ratio(code: str, period: str = "0") -> list[dict]:
    """성장성비율 (매출/영업이익/자기자본/총자산 증가율)."""
    return _fetch_finance("growth-ratio", "FHKST66430800", code, period)


def get_other_major_ratios(code: str, period: str = "0") -> list[dict]:
    """기타주요비율 (EBITDA, EV/EBITDA, 배당성향)."""
    return _fetch_finance("other-major-ratios", "FHKST66430500", code, period)


def get_all_financials(code: str, period: str = "0") -> dict:
    """재무 7개 엔드포인트를 한 번에 호출."""
    return {
        "손익계산서": get_income_statement(code, period),
        "대차대조표": get_balance_sheet(code, period),
        "재무비율": get_financial_ratio(code, period),
        "수익성": get_profit_ratio(code, period),
        "안정성": get_stability_ratio(code, period),
        "성장성": get_growth_ratio(code, period),
        "기타": get_other_major_ratios(code, period),
    }
