"""결과를 dict 목록이나 pandas DataFrame으로 바꾸기."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from enum import Enum
from typing import TYPE_CHECKING, Any

from ._output import plain

if TYPE_CHECKING:  # pragma: no cover
    import pandas as pd


def to_records(items: Iterable[Any], *, include_raw: bool = False) -> list[dict[str, Any]]:
    """자료형 목록 → dict 목록. 안에 든 ``item``은 펼치고, 계산 속성도 넣는다.

    날짜는 ``date`` 그대로 둔다(JSON으로 쓰려면 :func:`kr_housing_data._output.plain`을 쓴다).
    """
    return [_record(item, include_raw) for item in items]


def _record(obj: Any, include_raw: bool, *, unpack: bool = True) -> dict[str, Any]:
    row: dict[str, Any] = {}
    for f in dataclasses.fields(obj):
        value = getattr(obj, f.name)
        if f.name == "raw" and not include_raw:
            continue
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            row.update(_record(value, include_raw, unpack=unpack))
        elif unpack and isinstance(value, tuple) and value and all(dataclasses.is_dataclass(v) for v in value):
            row[f.name] = [_record(v, include_raw) for v in value]
        elif f.name != "raw":
            row[f.name] = value.value if isinstance(value, Enum) else value
        else:
            row["raw"] = value
    for name in dir(type(obj)):
        if isinstance(getattr(type(obj), name), property):
            row[name] = getattr(obj, name)
    return row


def to_dataframe(items: Iterable[Any], *, include_raw: bool = False) -> pd.DataFrame:
    """자료형 목록 → pandas DataFrame. ``pip install "kr-housing-data[pandas]"``가 필요하다."""
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover
        raise ImportError('pandas가 필요합니다: pip install "kr-housing-data[pandas]"') from exc
    # 접수 단계(stages)는 자료형 그대로 둔다. dict 목록으로 풀면 drop_duplicates 같은 함수가 오류를 낸다.
    return pd.DataFrame([_record(item, include_raw, unpack=False) for item in items])


__all__ = ["plain", "to_dataframe", "to_records"]
