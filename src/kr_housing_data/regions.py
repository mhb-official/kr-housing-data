"""시·도 이름 맞추기.

청약홈은 ``서울``·``경기``처럼 짧은 이름을, LH는 ``서울특별시``·``경기도``를, 온비드는 주소 문자열을 준다.
사용자가 어느 쪽으로 적어도 같은 지역으로 보도록 짧은 이름으로 맞춘다.
"""

from __future__ import annotations

#: 짧은 이름 → 함께 쓰이는 이름들
SIDO_ALIASES: dict[str, tuple[str, ...]] = {
    "서울": ("서울특별시", "서울시", "seoul"),
    "부산": ("부산광역시", "부산시", "busan"),
    "대구": ("대구광역시", "대구시", "daegu"),
    "인천": ("인천광역시", "인천시", "incheon"),
    "광주": ("광주광역시", "gwangju"),
    "대전": ("대전광역시", "대전시", "daejeon"),
    "울산": ("울산광역시", "울산시", "ulsan"),
    "세종": ("세종특별자치시", "세종시", "sejong"),
    "경기": ("경기도", "gyeonggi"),
    "강원": ("강원특별자치도", "강원도", "gangwon"),
    "충북": ("충청북도", "chungbuk"),
    "충남": ("충청남도", "chungnam"),
    "전북": ("전북특별자치도", "전라북도", "jeonbuk"),
    "전남": ("전라남도", "jeonnam"),
    "경북": ("경상북도", "gyeongbuk"),
    "경남": ("경상남도", "gyeongnam"),
    "제주": ("제주특별자치도", "제주도", "jeju"),
}

#: 광주와 전남을 함께 가리키는 이름(LH ``CNP_CD_NM``의 ``전남광주통합특별시`` 등)을 맞춘 짧은 이름
MERGED_GWANGJU_JEONNAM = "광주·전남"
_MERGED_PARTS = frozenset({"광주", "전남"})

_LOOKUP: dict[str, str] = {}
for _short, _names in SIDO_ALIASES.items():
    _LOOKUP[_short] = _short
    for _name in _names:
        _LOOKUP[_name.lower()] = _short


def normalize_sido(value: str | None) -> str:
    """시·도 이름 또는 주소 → 짧은 이름(``"서울"``). 모르면 빈 문자열.

    주소가 들어오면 첫 낱말로 판단한다(``"경기도 화성시 …"`` → ``"경기"``).
    """
    raw = (value or "").strip()
    if not raw:
        return ""
    first = raw.split()[0].lower()
    if first == MERGED_GWANGJU_JEONNAM or ("광주" in first and "전남" in first):
        return MERGED_GWANGJU_JEONNAM
    if first in _LOOKUP:
        return _LOOKUP[first]
    for name, short in _LOOKUP.items():
        if first.startswith(name):
            return short
    return ""


def same_sido(a: str | None, b: str | None) -> bool:
    """두 이름이 같은 시·도인지. ``"광주·전남"``은 광주와 전남 모두와 같다고 본다."""
    left, right = normalize_sido(a), normalize_sido(b)
    if not left or not right:
        return False
    if MERGED_GWANGJU_JEONNAM in (left, right):
        return {left, right} <= _MERGED_PARTS | {MERGED_GWANGJU_JEONNAM}
    return left == right
