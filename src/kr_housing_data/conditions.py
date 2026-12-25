"""내 조건에 맞는 공고만 고르기: 구·동 이름, 전용면적, 분양가 상한.

::

    from kr_housing_data import ApplyhomeClient, filter_notices

    with ApplyhomeClient() as client:
        found = client.notices(month="2027-01", region="서울")
        for fit in filter_notices(client, found, places=["강남구", "송파구"], min_area=59, max_area=84):
            print(fit.notice.name, [t.house_type for t in fit.house_types])
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from .applyhome import ApplyhomeClient
from .applyhome.models import CheongyakNotice, HouseType
from .regions import SIDO_ALIASES, same_sido

#: 다른 시·군·구 이름 속에 그대로 들어 있는 이름. "서구"를 찾는데 "강서구"가 걸리지 않게 긴 이름을 먼저 지운다.
_LONGER_NAMES = {
    "남구": ("강남구", "동남구"),
    "동구": ("강동구", "남동구", "성동구", "일산동구"),
    "북구": ("강북구", "서북구", "성북구"),
    "서구": ("강서구", "달서구", "일산서구"),
    "양구": ("계양구", "덕양구"),
    "양주": ("남양주",),
    "양주시": ("남양주시",),
}
_SIDO_NAMES = frozenset(name for short, names in SIDO_ALIASES.items() for name in (short, *names))


@dataclass(frozen=True)
class NoticeFit:
    """조건에 맞는 공고와, 그 공고에서 조건에 맞는 주택형."""

    notice: CheongyakNotice
    #: 면적·분양가 조건에 맞는 주택형. 그 조건을 주지 않았거나 공고에 주택형 자료가 없으면 비어 있다.
    house_types: tuple[HouseType, ...] = ()


def _has_word(word: str, text: str, region: str) -> bool:
    if word in _SIDO_NAMES and same_sido(word, region):
        return True
    for longer in _LONGER_NAMES.get(word, ()):
        text = text.replace(longer, " ")
    return word in text


def matches_place(item: Any, places: Sequence[str] | str) -> bool:
    """주소나 이름에 ``places`` 중 하나라도 들어 있는지. ``places``가 비어 있으면 늘 참.

    ``"서울 강남구"``처럼 띄어 적으면 낱말이 모두 들어 있어야 한다. 시·도는 ``"경남"``과 ``"경상남도"``를 같게 본다.
    청약은 공급위치와 주택명, 공매는 소재지와 물건명에서 찾는다. LH 목록에는 주소가 없어 공고명에서만 찾는다.
    청약 공고에 공급위치가 비어 있으면 놓치지 않도록 맞는 것으로 본다.
    """
    if isinstance(places, str):  # 목록이 아니라 글자를 주면 한 글자씩 나뉘어 거의 다 맞아 버린다
        places = [places]
    wanted = [place.split() for place in places if place.strip()]
    if not wanted:
        return True
    if hasattr(item, "house_manage_no") and not item.address:
        return True
    address = str(getattr(item, "address", "") or getattr(item, "location", "") or "")
    region = str(getattr(item, "region", "") or address)
    text = f"{address} {item.name}"
    return any(all(_has_word(word, text, region) for word in words) for words in wanted)


def _area_ok(area: float | None, low: float | None, high: float | None) -> bool:
    if area is None:
        return True
    if low is not None and area < low:
        return False
    if high is None:
        return True
    # 흔히 "84"라고 부르는 주택형은 84.99㎡까지다. 상한을 정수로 주면 소수점 아래는 버리고 견준다.
    return (math.floor(area) if float(high).is_integer() else area) <= high


def fitting_types(
    types: Iterable[HouseType],
    *,
    min_area: float | None = None,
    max_area: float | None = None,
    max_price: int | None = None,
) -> list[HouseType]:
    """면적과 분양 최고가 조건을 함께 만족하는 주택형. 값이 없는 칸은 맞는 것으로 본다."""
    return [
        t
        for t in types
        if _area_ok(t.exclusive_area_m2, min_area, max_area)
        and (max_price is None or t.top_price_won is None or t.top_price_won <= max_price)
    ]


def filter_notices(
    client: ApplyhomeClient,
    notices: Iterable[CheongyakNotice],
    *,
    places: Sequence[str] | str = (),
    min_area: float | None = None,
    max_area: float | None = None,
    max_price: int | None = None,
) -> list[NoticeFit]:
    """청약 공고 중 조건에 맞는 것만 남긴다.

    :param places: 공급위치·주택명에서 찾을 글자(``"강남구"``, ``"고덕동"``). 하나라도 있으면 맞다.
    :param min_area: 전용면적 하한(㎡).
    :param max_area: 전용면적 상한(㎡). 정수면 소수점 아래는 버리고 견준다(84는 84.99㎡도 포함).
    :param max_price: 분양 최고가 상한(원).

    면적과 분양가는 한 주택형이 함께 만족해야 한다. 자료가 비어 있어 판단할 수 없으면 놓치지 않도록 남긴다.
    면적·분양가 조건이 있을 때만 주택형을 추가로 조회한다.
    """
    if min_area is not None and max_area is not None and min_area > max_area:
        raise ValueError("전용면적 하한이 상한보다 큽니다.")
    near = [n for n in notices if matches_place(n, places)]
    if min_area is None and max_area is None and max_price is None:
        return [NoticeFit(n) for n in near]
    types = client.house_types_many(near)
    fits: list[NoticeFit] = []
    for notice in near:
        own = types[notice.house_manage_no]
        matched = fitting_types(own, min_area=min_area, max_area=max_area, max_price=max_price)
        if matched or not own:
            fits.append(NoticeFit(notice, tuple(matched)))
    return fits
