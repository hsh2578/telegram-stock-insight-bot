from __future__ import annotations
"""종목명 → 종목코드 매핑 유틸.

data/stock_master.json 로드 후:
- 정확 일치
- 공백/특수문자 제거 후 일치
- 별칭 테이블
- 6자리 숫자 입력 시 그대로 반환

LLM 기반 resolver 는 일단 생략. 하드코딩 매핑으로 상위 200여 종목 커버.
"""

import json
import re
import os
from pathlib import Path

_DATA: dict | None = None


def _load() -> dict:
    global _DATA
    if _DATA is not None:
        return _DATA

    path = Path(__file__).resolve().parent.parent / "data" / "stock_master.json"
    if not path.exists():
        _DATA = {"stocks": {}, "aliases": {}}
        return _DATA

    with open(path, "r", encoding="utf-8") as f:
        _DATA = json.load(f)
    return _DATA


def _normalize(name: str) -> str:
    """공백/특수문자 제거, 대문자 통일."""
    n = re.sub(r"[\s\-\(\)\[\]\.\,]+", "", name or "")
    return n.upper()


def resolve_stock_code(query: str) -> tuple[str | None, str | None]:
    """종목명/코드 질의 → (종목코드6자리, 매핑된 정식 명칭) 반환.

    Returns:
        (code, canonical_name) 튜플. 찾으면 둘 다, 못 찾으면 (None, None).

    Examples:
        "삼성전자" → ("005930", "삼성전자")
        "005930" → ("005930", None)  # 숫자는 직접 반환
        "삼전" → ("005930", "삼성전자")  # 별칭
        "에코프로비엠" → ("247540", "에코프로비엠")
    """
    if not query:
        return None, None

    q = query.strip()

    # 1. 6자리 숫자면 그대로 반환
    if re.fullmatch(r"\d{6}", q):
        return q, None

    data = _load()
    stocks = data.get("stocks", {})
    aliases = data.get("aliases", {})

    # 2. 정확 일치
    if q in stocks:
        return stocks[q], q

    if q in aliases:
        code = aliases[q]
        # canonical 이름 역매핑
        canonical = next((n for n, c in stocks.items() if c == code), None)
        return code, canonical

    # 3. normalize 후 재시도
    qn = _normalize(q)
    for name, code in stocks.items():
        if _normalize(name) == qn:
            return code, name
    for alias, code in aliases.items():
        if _normalize(alias) == qn:
            canonical = next((n for n, c in stocks.items() if c == code), None)
            return code, canonical

    # 4. 부분 일치 (사용자가 "삼성" 이라고만 쳤을 때 등)
    # 과매칭 방지: 질의가 3자 이상일 때만
    if len(qn) >= 3:
        matches: list[tuple[str, str]] = []
        for name, code in stocks.items():
            if qn in _normalize(name):
                matches.append((code, name))
        # 정확히 1개 매칭일 때만 반환 (여러개면 모호성 있음)
        if len(matches) == 1:
            return matches[0]

    return None, None


def get_stock_master_size() -> int:
    """등록된 종목 수 (디버그용)."""
    data = _load()
    return len(data.get("stocks", {}))
