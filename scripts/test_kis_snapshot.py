"""KIS 사전 주입 데이터가 실제로 수집되는지 테스트.

각 KIS API 개별 호출 + 전체 스냅샷 빌더 실행 → 어떤 게 성공하고 실패하는지 표시.
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from summarizer.kis_service import (
    get_kr_index,
    get_us_index,
    get_market_investor_flow,
    get_kr_sector_index,
    get_foreign_institution_top,
    get_usd_krw_rate,
    build_kr_market_snapshot,
    build_us_market_snapshot,
)


def _show(name, result, max_len=120):
    if isinstance(result, Exception):
        print(f"  ❌ {name}: Exception({type(result).__name__}: {result})")
        return False
    if isinstance(result, dict):
        if result.get("error"):
            print(f"  ❌ {name}: error={result['error']}")
            return False
        s = str(result)
        if len(s) > max_len:
            s = s[:max_len] + "..."
        print(f"  ✅ {name}: {s}")
        return True
    print(f"  ❓ {name}: {type(result).__name__} = {result}")
    return False


async def main():
    print("=" * 70)
    print("[1] 한국 지수 / 수급 / 환율 / 업종 개별 호출")
    print("=" * 70)
    targets = [
        ("KOSPI 지수", get_kr_index("KOSPI")),
        ("KOSDAQ 지수", get_kr_index("KOSDAQ")),
        ("KOSPI 시장 수급", get_market_investor_flow("KOSPI")),
        ("KOSDAQ 시장 수급", get_market_investor_flow("KOSDAQ")),
        ("USD/KRW 환율", get_usd_krw_rate()),
        ("반도체 업종", get_kr_sector_index("반도체")),
        ("자동차 업종", get_kr_sector_index("자동차")),
        ("은행 업종", get_kr_sector_index("은행")),
        ("바이오 업종", get_kr_sector_index("바이오")),
        ("외국인/기관 순매수 상위", get_foreign_institution_top("KOSPI", 5)),
    ]
    results = await asyncio.gather(*(t[1] for t in targets), return_exceptions=True)
    kr_ok = sum(_show(name, r) for (name, _), r in zip(targets, results))
    print(f"\n  → 한국 KIS: {kr_ok}/{len(targets)} 성공")

    print()
    print("=" * 70)
    print("[2] 미국 지수 개별 호출")
    print("=" * 70)
    us_targets = [
        ("NASDAQ", get_us_index("NASDAQ")),
        ("S&P500", get_us_index("SP500")),
        ("DOW (DJI)", get_us_index("DOW")),
    ]
    us_results = await asyncio.gather(*(t[1] for t in us_targets), return_exceptions=True)
    us_ok = sum(_show(name, r) for (name, _), r in zip(us_targets, us_results))
    print(f"\n  → 미국 KIS: {us_ok}/{len(us_targets)} 성공")

    print()
    print("=" * 70)
    print("[3] build_kr_market_snapshot() 실행 결과")
    print("=" * 70)
    kr_snap = await build_kr_market_snapshot()
    if kr_snap:
        print(kr_snap)
    else:
        print("(빈 문자열 반환 — 모든 호출 실패)")

    print()
    print("=" * 70)
    print("[4] build_us_market_snapshot() 실행 결과")
    print("=" * 70)
    us_snap = await build_us_market_snapshot()
    if us_snap:
        print(us_snap)
    else:
        print("(빈 문자열 반환 — 모든 호출 실패)")


if __name__ == "__main__":
    asyncio.run(main())
