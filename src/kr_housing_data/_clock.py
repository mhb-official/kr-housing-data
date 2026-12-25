"""한국 날짜로 오늘.

서버(GitHub Actions, Docker 등)의 시계는 대개 UTC라서, ``date.today()``는 한국 시각 오전 9시까지 어제를 준다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def today_kst() -> date:
    """한국 날짜로 오늘. 컴퓨터의 시간대가 달라도 맞다."""
    return datetime.now(KST).date()
