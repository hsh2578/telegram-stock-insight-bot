from datetime import date, timedelta


def parse_summary_args(args: list[str]) -> tuple[date, date]:
    """
    /summary 인수 파싱
    - /summary 2026-03-05          → (2026-03-05, 2026-03-05)
    - /summary 2026-03-01 2026-03-11 → (2026-03-01, 2026-03-11)
    """
    if not args:
        today = date.today()
        return today, today

    if len(args) == 1:
        d = date.fromisoformat(args[0])
        return d, d

    start = date.fromisoformat(args[0])
    end = date.fromisoformat(args[1])
    if start > end:
        start, end = end, start
    return start, end


def date_range(start: date, end: date) -> list[date]:
    """시작일부터 종료일까지 날짜 리스트 반환"""
    days = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days
