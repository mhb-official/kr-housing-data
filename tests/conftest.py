from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from kr_housing_data._http import HttpClient

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_KEY = "test-key-not-real"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text("utf-8"))


class Recorder:
    """가짜 서버. 요청을 기록하고 handler가 돌려준 응답을 준다."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def params(self, index: int = -1) -> dict[str, str]:
        query = parse_qs(self.requests[index].url.query.decode(), keep_blank_values=True)
        return {k: v[0] for k, v in query.items()}


@pytest.fixture
def make_http() -> Callable[..., tuple[HttpClient, Recorder]]:
    def factory(handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any) -> tuple[HttpClient, Recorder]:
        recorder = Recorder(handler)
        kwargs.setdefault("sleep", lambda _: None)
        http = HttpClient(FAKE_KEY, transport=httpx.MockTransport(recorder), **kwargs)
        return http, recorder

    return factory


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """테스트는 실제 API를 부르지 않는다. 가짜 전송(MockTransport)을 쓰지 않은 요청은 실패시킨다."""

    def refuse(self: Any, request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"테스트에서 실제 네트워크 요청이 나갔습니다: {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
