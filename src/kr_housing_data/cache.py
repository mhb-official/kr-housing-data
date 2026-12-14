"""선택형 응답 캐시.

같은 요청을 짧은 시간에 여러 번 하지 않도록 응답 본문을 저장한다. 캐시 키에는 서비스 키가
들어가지 않는다(키를 바꿔도 같은 자료로 본다).
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Protocol


class Cache(Protocol):
    def get(self, key: str) -> Any | None: ...

    def set(self, key: str, value: Any) -> None: ...


def cache_key(url: str, params: dict[str, Any]) -> str:
    payload = json.dumps([url, sorted((str(k), str(v)) for k, v in params.items())], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class MemoryCache:
    """프로세스 안에서만 쓰는 캐시.

    ``ttl`` 초가 지나면 버리고(None이면 버리지 않는다), ``max_items``를 넘으면 가장 오래된 것부터 버린다.
    MCP 서버처럼 오래 켜 두는 프로그램에서도 메모리가 끝없이 늘지 않게 한다.
    """

    def __init__(self, ttl: float | None = 600, max_items: int = 256) -> None:
        self.ttl = ttl
        self.max_items = max_items
        self._items: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        item = self._items.get(key)
        if item is None:
            return None
        stored, value = item
        if self.ttl is not None and time.time() - stored > self.ttl:
            del self._items[key]
            return None
        return value

    def set(self, key: str, value: Any) -> None:
        self._items.pop(key, None)
        self._items[key] = (time.time(), value)
        while len(self._items) > self.max_items:
            del self._items[next(iter(self._items))]

    def clear(self) -> None:
        self._items.clear()


class FileCache:
    """디렉터리에 JSON 파일로 저장하는 캐시. 명령줄 도구를 여러 번 돌릴 때 쓸모 있다."""

    def __init__(self, directory: str | Path, ttl: float | None = 3600) -> None:
        self.directory = Path(directory).expanduser()
        self.ttl = ttl

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        try:
            stat = path.stat()
        except FileNotFoundError:
            return None
        if self.ttl is not None and time.time() - stat.st_mtime > self.ttl:
            return None
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None

    def set(self, key: str, value: Any) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self._path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
        tmp.replace(self._path(key))
