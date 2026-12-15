"""이미 본 공고·물건을 기억해 두고, 다음 조회에서 새로 올라온 것만 고른다.

알림 봇이나 정기 실행 스크립트에서 "지난번 이후 새로 나온 것"만 보내고 싶을 때 쓴다::

    from kr_housing_data import ApplyhomeClient, SeenStore

    seen = SeenStore("~/.krhousing/seen.json")
    with ApplyhomeClient() as client:
        fresh = seen.filter_new(client.notices(month="2027-01", region="서울"))
    for notice in fresh:
        print(notice.name)          # 처음 보는 공고만

명령줄에서는 ``--only-new 파일`` 옵션으로 같은 일을 한다. 파일은 JSON이고, 항목마다 처음 본 시각을 남긴다.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")

FORMAT_VERSION = 1


def item_key(item: Any) -> str:
    """공고·물건 한 건을 가리키는 키. 같은 공고는 다시 불러도 같은 키가 나온다.

    - 청약홈 공고: ``applyhome:주택관리번호:공고번호``
    - LH 공고: ``lh:공고아이디``
    - 온비드 물건: ``onbid:물건관리번호:공매조건번호`` (같은 물건이 다시 공매에 나오면 새 항목으로 본다)
    - 온비드 입찰 결과: ``onbid-result:물건관리번호:공매조건번호``
    """
    if hasattr(item, "house_manage_no") and hasattr(item, "pblanc_no"):
        return f"applyhome:{item.house_manage_no}:{item.pblanc_no}"
    if hasattr(item, "pan_id"):
        return f"lh:{item.pan_id}"
    if hasattr(item, "cltr_mng_no") and hasattr(item, "pbct_cdtn_no"):
        return f"onbid:{item.cltr_mng_no}:{item.pbct_cdtn_no}"
    inner = getattr(item, "item", None)
    if inner is not None and hasattr(item, "opened_at"):
        return f"onbid-result:{inner.cltr_mng_no}:{inner.pbct_cdtn_no}"
    raise TypeError(f"키를 정할 수 없는 항목입니다: {type(item).__name__}. key= 함수를 넘겨 주세요.")


class SeenStore:
    """본 항목의 키를 JSON 파일에 남긴다.

    :param path: 기록 파일. 없으면 처음 쓸 때 만든다(``~`` 사용 가능).
    :param max_keys: 이 수를 넘으면 가장 먼저 본 것부터 잊는다.
    """

    def __init__(self, path: str | os.PathLike[str], *, max_keys: int = 20_000) -> None:
        self.path = Path(path).expanduser()
        self.max_keys = max_keys
        self._seen: dict[str, str] = self._load()

    def _load(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"본 항목 기록 파일을 읽지 못했습니다: {self.path} ({exc})") from exc
        keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(keys, dict):
            raise ValueError(f"본 항목 기록 파일 형식이 아닙니다: {self.path}")
        return {str(k): str(v) for k, v in keys.items()}

    def __contains__(self, key: object) -> bool:
        return key in self._seen

    def __len__(self) -> int:
        return len(self._seen)

    def new(self, items: Iterable[T], key: Callable[[T], str] = item_key) -> list[T]:
        """아직 보지 않은 항목만 돌려준다(기록은 바꾸지 않는다). 같은 조회 안의 중복도 하나만 남긴다."""
        fresh: list[T] = []
        picked: set[str] = set()
        for item in items:
            k = key(item)
            if k not in self._seen and k not in picked:
                picked.add(k)
                fresh.append(item)
        return fresh

    def mark(self, items: Iterable[T], key: Callable[[T], str] = item_key) -> None:
        """항목들을 본 것으로 기록하고 파일에 쓴다."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for item in items:
            self._seen.setdefault(key(item), now)
        if len(self._seen) > self.max_keys:
            oldest = sorted(self._seen.items(), key=lambda kv: kv[1])[: len(self._seen) - self.max_keys]
            for k, _ in oldest:
                del self._seen[k]
        self._save()

    def filter_new(self, items: Iterable[T], key: Callable[[T], str] = item_key) -> list[T]:
        """새 항목만 골라 돌려주고, 그 항목들을 본 것으로 기록한다."""
        fresh = self.new(items, key)
        self.mark(fresh, key)
        return fresh

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"version": FORMAT_VERSION, "keys": self._seen}, ensure_ascii=False, indent=0)
        # 중간에 멈춰도 기록 파일이 깨지지 않게 임시 파일에 쓴 뒤 바꿔 끼운다.
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(body)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
