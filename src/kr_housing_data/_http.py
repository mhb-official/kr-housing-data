"""공공데이터포털 요청: 재시도, 캐시, 오류 해석.

공공데이터포털은 같은 포털 안에서도 응답 모양이 제각각이다.

- ``api.odcloud.kr``: JSON. 실패하면 ``{"code": -4, "msg": "..."}``와 4xx 상태.
- ``apis.data.go.kr``: 서비스마다 JSON 또는 XML. 게이트웨이가 키를 거부하면 상태 200에
  ``<OpenAPI_ServiceResponse>`` XML을 돌려준다.

여기서는 본문을 JSON이든 XML이든 파이썬 dict/list로 바꾸고, 실패 신호를 예외로 바꾼다.
"""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

import httpx

from . import __version__
from .cache import Cache, cache_key
from .errors import ApiError, RateLimitError, ServiceKeyError

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
#: 서버가 Retry-After로 아무리 길게 기다리라 해도 이 초 넘게는 기다리지 않는다(멈춘 것처럼 보이지 않게).
MAX_RETRY_AFTER = 60.0


def retry_after_seconds(response: httpx.Response) -> float | None:
    """``Retry-After`` 헤더(초 단위 숫자)를 읽는다. 없거나 날짜 형식·잘못된 값이면 ``None``."""
    value = response.headers.get("Retry-After", "").strip()
    try:
        seconds = float(value)
    except ValueError:
        return None
    if seconds != seconds or seconds < 0:  # NaN·음수
        return None
    return min(seconds, MAX_RETRY_AFTER)


#: 주소에 실리는 비밀값: 서비스 키, 텔레그램 봇 토큰, 디스코드·슬랙 웹훅
_SECRETS_IN_TEXT = re.compile(
    r"(?i)(servicekey=)[^&\s\"'>]+|(api\.telegram\.org/bot)[^/\s\"'>]+|(/api/webhooks/|hooks\.slack\.com/)[^\s\"'>]+"
)


def redact(text: str) -> str:
    """문장 안의 ``serviceKey=…`` 값과 알림 주소의 토큰을 가린다."""
    return _SECRETS_IN_TEXT.sub(lambda m: f"{m[1] or m[2] or m[3]}***", text)


class _RedactKeyFilter(logging.Filter):
    """httpx·httpcore 로그에 찍히는 요청 주소에서 서비스 키와 알림 토큰을 가린다.

    httpx는 INFO 수준에서 ``HTTP Request: GET https://…?serviceKey=…``를 남긴다. MCP SDK처럼 로그를
    INFO로 켜는 프로그램 안에서 쓰면 키가 로그 파일에 그대로 쌓이므로, 기록을 만들 때 가린다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True


_REDACT_FILTER = _RedactKeyFilter()
for _name in ("httpx", "httpcore"):
    _logger = logging.getLogger(_name)
    if not any(isinstance(f, _RedactKeyFilter) for f in _logger.filters):
        _logger.addFilter(_REDACT_FILTER)
_KEY_ERRORS = {
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
    "SERVICE_ACCESS_DENIED_ERROR",
    "UNREGISTERED_IP_ERROR",
    "DEADLINE_HAS_EXPIRED_ERROR",
}
_LIMIT_ERRORS = {
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_PER_SECOND_EXCEEDS_ERROR",
}


def xml_to_obj(element: ET.Element) -> Any:
    """XML 요소를 dict로. 같은 이름의 자식이 여럿이면 list로 묶는다. 잎은 문자열."""
    children = list(element)
    if not children:
        return (element.text or "").strip()
    result: dict[str, Any] = {}
    for child in children:
        value = xml_to_obj(child)
        if child.tag in result:
            existing = result[child.tag]
            if not isinstance(existing, list):
                result[child.tag] = [existing]
            result[child.tag].append(value)
        else:
            result[child.tag] = value
    return result


def parse_body(response: httpx.Response) -> Any:
    text = response.text.lstrip("\ufeff").strip()
    if not text:
        raise ApiError("API가 빈 응답을 돌려줬습니다.", status_code=response.status_code)
    if text[0] in "{[":
        try:
            return response.json()
        except ValueError:
            raise ApiError("API 응답(JSON)을 해석하지 못했습니다.", status_code=response.status_code) from None
    if text[0] == "<":
        # 공공 API 응답에는 DOCTYPE이 없다. 개체 확장 공격(XML 폭탄·외부 개체)을 파서 버전과 상관없이 막는다.
        # 앞부분만 보면 긴 주석 뒤에 숨긴 DOCTYPE을 놓치므로 본문 전체를 본다.
        upper = text.upper()
        if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
            raise ApiError("API 응답(XML)에 허용하지 않는 DOCTYPE/ENTITY가 있습니다.", status_code=response.status_code)
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            raise ApiError("API 응답(XML)을 해석하지 못했습니다.", status_code=response.status_code) from None
        return {root.tag: xml_to_obj(root)}
    raise ApiError("API 응답 형식을 알 수 없습니다.", status_code=response.status_code)


#: 게이트웨이 사유 코드(``returnReasonCode``) → 종류
_KEY_REASONS = {"20", "21", "30", "31", "32", "33"}
_LIMIT_REASONS = {"22", "23"}
#: 초당 한도(잠깐 뒤 다시 하면 되는 것). 일일 한도(22)는 재시도해도 소용없다.
PER_SECOND_LIMIT_CODES = frozenset({"23"})


def _gateway_error(body: Any) -> None:
    """``OpenAPI_ServiceResponse``(게이트웨이 오류)를 예외로.

    실제 응답(2026-12 확인)은 JSON이고 HTTP 403이며, ``errMsg``에 영어 코드
    (``SERVICE_KEY_IS_NOT_REGISTERED_ERROR``), ``returnAuthMsg``에 한글 문구(``등록되지 않은 서비스키``),
    ``returnReasonCode``에 숫자 코드(``30``)가 온다. 서비스에 따라 XML로 오기도 해서 세 칸을 모두 본다.
    """
    if not isinstance(body, dict) or "OpenAPI_ServiceResponse" not in body:
        return
    header = (body["OpenAPI_ServiceResponse"] or {}).get("cmmMsgHeader") or {}
    texts = {str(header.get(name) or "").strip() for name in ("errMsg", "returnAuthMsg")} - {""}
    reason = str(header.get("returnReasonCode") or "").strip()
    label = " / ".join(sorted(texts)) or "UNKNOWN"
    if texts & _KEY_ERRORS or reason in _KEY_REASONS:
        raise ServiceKeyError(
            f"공공데이터포털이 서비스 키를 거부했습니다({label}). 키와 서비스별 활용신청 승인 여부를 확인하세요."
        )
    if texts & _LIMIT_ERRORS or reason in _LIMIT_REASONS:
        raise RateLimitError(f"호출 한도를 넘었습니다({label}).", code=reason or None)
    raise ApiError(f"공공데이터포털 오류({label}).", code=reason or None)


class HttpClient:
    """재시도·캐시를 갖춘 GET 전용 클라이언트."""

    def __init__(
        self,
        service_key: str,
        *,
        key_param: str = "serviceKey",
        timeout: float = 20.0,
        max_retries: int = 3,
        backoff: float = 0.5,
        cache: Cache | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = service_key
        self.key_param = key_param
        self.max_retries = max_retries
        self.backoff = backoff
        self.cache = cache
        self._sleep = sleep
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": f"kr-housing-data/{__version__}", "Accept": "application/json, application/xml"},
        )

    def close(self) -> None:
        self._client.close()

    def get(
        self,
        url: str,
        params: dict[str, Any],
        *,
        key_param: str | None = None,
        label: str = "",
        validate: Callable[[Any], object] | None = None,
    ) -> Any:
        """GET 요청. ``validate``는 본문 안의 오류(결과 코드 등)를 검사해 예외를 던지는 함수로,
        통과한 본문만 캐시에 넣는다(오류 응답이 캐시에 남아 키를 바꿔도 계속 실패하는 일을 막는다)."""
        key = None
        if self.cache is not None:
            key = cache_key(url, params)
            cached = self.cache.get(key)
            if cached is not None:
                return cached
        query = {(key_param or self.key_param): self._key, **params}
        label = label or url.rsplit("/", 1)[-1]
        last_error: Exception | None = None
        server_wait: float | None = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                wait = self.backoff * (2 ** (attempt - 1))
                if server_wait is not None:
                    wait = max(wait, server_wait)
                self._sleep(wait)
            server_wait = None
            try:
                response = self._client.get(url, params=query)
            except httpx.TransportError as exc:
                # 예외 문구에 주소(=키)가 섞이지 않도록 종류 이름만 남긴다.
                last_error = ApiError(f"요청 실패({label}): {type(exc).__name__}")
                continue
            except httpx.HTTPError as exc:
                # 깨진 압축 본문(DecodingError) 등. 재시도해도 같으므로 바로 알린다.
                raise ApiError(f"응답을 읽지 못했습니다({label}): {type(exc).__name__}") from None
            if response.status_code in RETRY_STATUSES:
                cls = RateLimitError if response.status_code == 429 else ApiError
                last_error = cls(f"API 응답 {response.status_code}({label})", status_code=response.status_code)
                server_wait = retry_after_seconds(response)
                continue
            try:
                body = self._check(response, label)
                if validate is not None:
                    validate(body)
            except RateLimitError as exc:
                if exc.code in PER_SECOND_LIMIT_CODES:
                    last_error = exc
                    continue
                raise
            if self.cache is not None and key is not None:
                self.cache.set(key, body)
            return body
        assert last_error is not None
        raise last_error

    def _check(self, response: httpx.Response, label: str) -> Any:
        status = response.status_code
        try:
            body = parse_body(response)
        except ApiError:
            if status in (401, 403):
                raise ServiceKeyError(f"서비스 키가 거부됐습니다({label}, HTTP {status}).") from None
            if status != 200:
                raise ApiError(f"API 응답 {status}({label})", status_code=status) from None
            raise
        _gateway_error(body)
        if status in (401, 403):
            raise ServiceKeyError(
                f"서비스 키가 거부됐습니다({label}, HTTP {status}): {_message(body)} "
                "키와 서비스별 활용신청 승인 여부를 확인하세요."
            )
        if status != 200:
            raise ApiError(f"API 응답 {status}({label}): {_message(body)}", status_code=status)
        return body


def _message(body: Any) -> str:
    if isinstance(body, dict):
        for name in ("msg", "message", "resultMsg", "errMsg"):
            if body.get(name):
                return str(body[name])[:200]
    return ""
