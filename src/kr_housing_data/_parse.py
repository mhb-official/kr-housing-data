"""응답 값 정리: 날짜·금액·면적·숫자.

공공데이터 API는 같은 뜻의 값을 서비스마다 다른 모양으로 준다.

- 날짜: ``2026-11-20``, ``20261120``, ``2026.11.20``, ``202611201000``(일시)
- 금액: 청약홈은 만원 단위 문자열(``"75,400"``), 온비드는 원 단위
- 면적: ``"084.9904A"``처럼 주택형 글자에 면적이 섞여 온다

라이브러리 밖으로 내보낼 때는 날짜는 ``datetime.date``, 금액은 **원**(int), 면적은 **㎡**(float)로 맞춘다.
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any

_DIGITS = re.compile(r"\D")
_DATETIME_SEP = re.compile(
    r"((?:19|20)\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\.?[\sT]+(\d{1,2}):(\d{2})(?::(\d{2}))?"
)
_DATE_IN_TEXT = re.compile(r"(20\d{2}|19\d{2})[.\-/]?\s*(\d{1,2})[.\-/]?\s*(\d{1,2})")
_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
_TYPE_AREA = re.compile(r"0*(\d+(?:\.\d+)?)")

MANWON = 10_000


def text(value: Any) -> str:
    """앞뒤 공백을 지운 문자열. 청약홈·LH는 주소와 이름에 ``&amp;`` 같은 HTML 표기를 그대로 담아 주므로 푼다."""
    if value is None:
        return ""
    raw = str(value).strip()
    return html.unescape(raw) if "&" in raw else raw


def to_date(value: Any) -> date | None:
    """여러 날짜 표기를 ``date``로. 해석하지 못하면 None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = text(value)
    if not raw:
        return None
    if raw.isdigit():
        # 숫자만 있으면 YYYYMMDD(뒤에 시각이 붙을 수 있음)만 날짜로 본다. ``202611``처럼 일이 없으면 None.
        if len(raw) not in (8, 12, 14):
            return None
        try:
            return date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
        except ValueError:
            return None
    match = _DATE_IN_TEXT.search(raw)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    return None


def to_datetime(value: Any) -> datetime | None:
    """``202611201000``, ``2026-11-20 10:00``, ``2026.11.20 10:00:00`` → ``datetime``."""
    if isinstance(value, datetime):
        return value
    raw = text(value)
    match = _DATETIME_SEP.search(raw)
    if match:
        # 구분자가 있는 표기는 칸마다 따로 읽는다(``2026-12-5 9:30``처럼 0을 채우지 않은 값도).
        y, mo, d, h, mi, sec = (int(g) if g else 0 for g in match.groups())
        try:
            return datetime(y, mo, d, h, mi, sec)
        except ValueError:
            return None
    digits = _DIGITS.sub("", raw)
    if raw.isdigit() and len(digits) >= 12:
        try:
            return datetime(
                int(digits[:4]),
                int(digits[4:6]),
                int(digits[6:8]),
                int(digits[8:10]),
                int(digits[10:12]),
                int(digits[12:14] or 0),
            )
        except ValueError:
            return None
    day = to_date(raw)
    return datetime(day.year, day.month, day.day) if day else None


def all_dates(value: Any) -> list[date]:
    """문장 안의 날짜를 모두 꺼낸다(예: ``"2026.09.14 10:00 ~ 2026.09.15 17:00"``)."""
    found = []
    for y, m, d in _DATE_IN_TEXT.findall(text(value)):
        try:
            found.append(date(int(y), int(m), int(d)))
        except ValueError:
            continue
    return found


def to_int(value: Any) -> int | None:
    """``"1,234"``, ``"1234세대"``, ``1234.0`` → 1234. 숫자가 없으면 None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    match = _NUMBER.search(text(value))
    if not match:
        return None
    return int(float(match.group(0).replace(",", "")))


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _NUMBER.search(text(value))
    return float(match.group(0).replace(",", "")) if match else None


def manwon_to_won(value: Any) -> int | None:
    """만원 단위 값 → 원. 0이나 빈 값은 None(청약홈은 값이 없을 때 0을 주기도 한다)."""
    amount = to_int(value)
    return amount * MANWON if amount else None


def won(value: Any) -> int | None:
    amount = to_int(value)
    return amount if amount else None


def area_from_house_type(house_type: Any) -> float | None:
    """주택형 ``"084.9904A"`` → 84.9904(㎡). 숫자가 없으면 None."""
    match = _TYPE_AREA.match(text(house_type))
    return float(match.group(1)) if match else None


def flag(value: Any) -> bool | None:
    raw = text(value).upper()
    if raw in {"Y", "YES", "TRUE", "1"}:
        return True
    if raw in {"N", "NO", "FALSE", "0"}:
        return False
    return None
