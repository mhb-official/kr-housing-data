"""라이브러리 예외.

요청 주소에는 서비스 키가 실리므로, 예외 문구에는 주소·키를 절대 넣지 않는다.
"""

from __future__ import annotations


class KrHousingError(Exception):
    """이 라이브러리가 던지는 모든 예외의 부모."""


class ServiceKeyError(KrHousingError):
    """서비스 키가 없거나 공공데이터포털이 키를 거부했다."""


class ApiError(KrHousingError):
    """API가 실패 응답을 돌려줬거나 응답을 해석하지 못했다."""

    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class RateLimitError(ApiError):
    """호출 한도를 넘었다(HTTP 429 또는 LIMITED_NUMBER_OF_SERVICE_REQUESTS)."""
