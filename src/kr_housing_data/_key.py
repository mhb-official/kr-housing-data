"""서비스 키 찾기."""

from __future__ import annotations

import os
from urllib.parse import unquote

from .errors import ServiceKeyError

#: 키를 찾아보는 환경변수 이름(앞에서부터).
ENV_NAMES = ("KR_HOUSING_SERVICE_KEY", "DATA_GO_KR_SERVICE_KEY")


def resolve_service_key(service_key: str | None = None) -> str:
    """인자 → 환경변수 순서로 키를 찾는다.

    공공데이터포털은 "인코딩 키"와 "디코딩 키"를 함께 보여 준다. 어느 쪽을 넣어도 되도록
    한 번 풀어서(디코딩 키로) 쓴다. 요청할 때 httpx가 다시 인코딩한다.
    """
    key = (service_key or "").strip()
    if not key:
        for name in ENV_NAMES:
            key = os.environ.get(name, "").strip()
            if key:
                break
    if not key:
        raise ServiceKeyError(
            "공공데이터포털 서비스 키가 없습니다. service_key 인자나 "
            f"환경변수 {ENV_NAMES[0]}에 넣어 주세요. 키는 https://www.data.go.kr 에서 활용신청을 하면 받습니다. "
            "(No data.go.kr service key: pass service_key= or set "
            f"{ENV_NAMES[0]}.)"
        )
    return unquote(key) if "%" in key else key
