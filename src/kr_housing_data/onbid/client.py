"""온비드(한국자산관리공사) 차세대 OpenAPI 클라이언트.

- 부동산 물건목록(공공데이터포털 15157207): ``OnbidRlstListSrvc2/getRlstCltrList2``
- 부동산 물건상세(15157247): ``OnbidRlstDtlSrvc2/getRlstDtlInf2``
- 물건 입찰결과목록(15157252): ``OnbidCltrBidRsltListSrvc2/getCltrBidRsltList2``

공통: ``pageNo``·``numOfRows``·``resultType=json``. 응답은 ``header{resultCode,resultMsg}``와
``body{items{item}, totalCount}``. ``resultCode`` ``00``이 정상, ``03``은 자료 없음이다.
``item``은 한 건이면 list가 아니라 dict로, 없으면 빈 문자열로 오기도 해서 모양을 맞춘다.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date
from typing import Any

from .. import _parse as p
from .._clock import today_kst
from .._http import HttpClient
from .._key import resolve_service_key
from ..cache import Cache
from ..errors import ApiError, RateLimitError, ServiceKeyError
from ..regions import MERGED_GWANGJU_JEONNAM, SIDO_ALIASES, normalize_sido
from .models import REAL_ESTATE_TYPES, OnbidBidResult, OnbidItem, OnbidItemDetail, PropertyType

BASE_URL = "https://apis.data.go.kr/B010003"
LIST_OPERATION = "OnbidRlstListSrvc2/getRlstCltrList2"
DETAIL_OPERATION = "OnbidRlstDtlSrvc2/getRlstDtlInf2"
BID_RESULT_OPERATION = "OnbidCltrBidRsltListSrvc2/getCltrBidRsltList2"
PAGE_SIZE = 100
MAX_PAGES = 100
_OK, _NO_DATA = "00", "03"
_KEY_CODES = {"20", "21", "30", "31", "32", "33"}
_LIMIT_CODES = {"22", "23"}
REAL_ESTATE = "0001"  #: 물건유형(``cltrTypeCd``) 부동산


def _types_param(types: Iterable[PropertyType | str] | None) -> str:
    chosen = [PropertyType.parse(t) for t in types] if types else list(REAL_ESTATE_TYPES)
    return ",".join(t.value for t in chosen)


#: 온비드가 지역 조건(``lctnSdnm``)으로 받는 이름이 시·도 공식 이름과 다른 곳.
#: 광주·전남은 ``전남광주통합특별시`` 하나로만 받고, ``광주광역시``·``전라남도``는 오류가 난다
#: (2026-12-15 실제 응답 확인).
#: 그래서 광주나 전남으로 찾으면 두 지역 물건이 함께 나온다.
ONBID_SIDO_NAMES = {
    "광주": "전남광주통합특별시",
    "전남": "전남광주통합특별시",
    MERGED_GWANGJU_JEONNAM: "전남광주통합특별시",
}


def _sido_full_name(region: str) -> str:
    sido = normalize_sido(region)
    if not sido:
        raise ValueError(f"알 수 없는 시·도: {region!r}")
    return ONBID_SIDO_NAMES.get(sido) or SIDO_ALIASES[sido][0]


def _status_anywhere(body: dict[str, Any]) -> tuple[str, str]:
    """``header``가 없거나 비어 있는 실패 응답에서 결과 코드·문구를 찾는다. 못 찾으면 응답의 칸 이름을 알려 준다."""
    code = message = ""
    stack: list[tuple[Any, int]] = [(body, 0)]
    while stack and not (code and message):
        node, depth = stack.pop()
        if not isinstance(node, dict) or depth > 3:
            continue
        for key, value in node.items():
            if isinstance(value, (dict, list)):
                stack += [(v, depth + 1) for v in (value if isinstance(value, list) else [value])]
                continue
            name = str(key).lower()
            if not code and name.endswith(("resultcode", "reasoncode", "errcode", "code")):
                code = p.text(value)[:40]
            elif not message and name.endswith(("resultmsg", "msg", "message", "errmsg")):
                message = p.text(value)[:160]
    if not code and not message:
        message = "응답에 결과 코드가 없습니다. 받은 칸: " + ", ".join(sorted(map(str, body)))[:160]
    return code, message


def _unwrap(body: Any, operation: str) -> tuple[list[dict[str, Any]], int | None]:
    """응답에서 (행 목록, 전체 건수)를 꺼낸다. JSON은 바로, XML은 ``response`` 아래에 있다."""
    if isinstance(body, dict) and "response" in body and "header" not in body:
        body = body["response"]
    if not isinstance(body, dict):
        raise ApiError(f"온비드 응답 형식이 예상과 다릅니다({operation}).")
    header = body.get("header") or {}
    code = p.text(header.get("resultCode"))
    if code == _NO_DATA:
        return [], 0
    if code != _OK:
        message = p.text(header.get("resultMsg"))
        if not code and not message:
            code, message = _status_anywhere(body)
            if code == _NO_DATA:
                return [], 0
        if code in _KEY_CODES:
            raise ServiceKeyError(f"온비드가 서비스 키를 거부했습니다({code} {message}).")
        if code in _LIMIT_CODES:
            raise RateLimitError(f"온비드 호출 한도를 넘었습니다({code} {message}).", code=code)
        raise ApiError(f"온비드 오류({operation}): {code} {message}", code=code)
    payload = body.get("body") or {}
    items = payload.get("items") if isinstance(payload, dict) else None
    item = items.get("item") if isinstance(items, dict) else items
    if isinstance(item, dict):
        rows = [item]
    elif isinstance(item, list):
        rows = [row for row in item if isinstance(row, dict)]
    else:
        rows = []
    return rows, p.to_int(payload.get("totalCount")) if isinstance(payload, dict) else None


def item_from_row(row: dict[str, Any]) -> OnbidItem:
    min_text = p.text(row.get("lowstBidPrcIndctCont"))
    sido = p.text(row.get("lctnSdnm"))
    usage = " > ".join(
        part
        for part in (
            p.text(row.get("cltrUsgLclsCtgrNm")),
            p.text(row.get("cltrUsgMclsCtgrNm")),
            p.text(row.get("cltrUsgSclsCtgrNm")),
        )
        if part
    )
    return OnbidItem(
        cltr_mng_no=p.text(row.get("cltrMngNo")),
        pbct_cdtn_no=p.text(row.get("pbctCdtnNo")),
        onbid_cltr_no=p.text(row.get("onbidCltrno")),
        name=p.text(row.get("onbidCltrNm")),
        sido=normalize_sido(sido) or sido,
        sigungu=p.text(row.get("lctnSggnm")),
        eupmyeondong=p.text(row.get("lctnEmdNm")),
        property_type=p.text(row.get("prptDivNm")),
        disposal=p.text(row.get("dspsMthodNm")),
        usage=usage,
        appraised_won=p.won(row.get("apslEvlAmt")),
        min_bid_won=p.won(min_text) if any(ch.isdigit() for ch in min_text) else None,
        min_bid_text=min_text,
        min_bid_ratio=p.to_float(row.get("apslPrcCtrsLowstBidRto")),
        bid_start=p.to_datetime(row.get("cltrBidBgngDt")),
        bid_end=p.to_datetime(row.get("cltrBidEndDt")),
        land_m2=p.to_float(row.get("landSqms")),
        building_m2=p.to_float(row.get("bldSqms")),
        failed_count=p.to_int(row.get("usbdNft")),
        status=p.text(row.get("pbctStatNm")),
        organization=p.text(row.get("orgNm") or row.get("rqstOrgNm")),
        thumbnail_url=p.text(row.get("thnlImgUrlAdr")),
        raw=dict(row),
    )


def _photo_urls(row: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    photos = row.get("potoUrlList")
    if isinstance(photos, dict):
        photos = photos.get("listItem") or list(photos.values())
    if isinstance(photos, dict):
        photos = [photos]
    for photo in photos or []:
        if isinstance(photo, str):
            urls.append(photo)
        elif isinstance(photo, dict):
            url = next((v for v in photo.values() if isinstance(v, str) and v.startswith("http")), "")
            if url:
                urls.append(url)
    return urls


class OnbidClient:
    """온비드 공매 물건·입찰결과 조회.

    >>> client = OnbidClient()
    >>> items = client.items(region="서울", bid_start=date(2027, 1, 1), bid_end=date(2027, 1, 31))
    """

    def __init__(
        self,
        service_key: str | None = None,
        *,
        cache: Cache | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        http: HttpClient | None = None,
    ) -> None:
        self._http = http or HttpClient(
            resolve_service_key(service_key),
            key_param="serviceKey",
            timeout=timeout,
            max_retries=max_retries,
            cache=cache,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> OnbidClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def rows(self, operation: str, params: dict[str, Any], *, limit: int | None = None) -> Iterator[dict[str, Any]]:
        """``operation``의 행을 쪽을 넘기며 돌려준다. ``limit``건을 채우면 멈춘다."""
        if limit is not None and limit <= 0:
            return
        count = 0
        for page in range(1, MAX_PAGES + 1):
            body = self._http.get(
                f"{BASE_URL}/{operation}",
                {"pageNo": page, "numOfRows": PAGE_SIZE, "resultType": "json", **params},
                label=operation,
                validate=lambda b: _unwrap(b, operation),
            )
            rows, total = _unwrap(body, operation)
            for row in rows:
                yield row
                count += 1
                if limit is not None and count >= limit:
                    return
            if not rows or len(rows) < PAGE_SIZE or (total is not None and count >= total):
                return
        raise ApiError(f"온비드 {operation} 결과가 {MAX_PAGES}쪽을 넘습니다. 조건을 좁혀 주세요.")

    def items(
        self,
        *,
        region: str | None = None,
        sigungu: str | None = None,
        property_types: Iterable[PropertyType | str] | None = None,
        bid_start: date | None = None,
        bid_end: date | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        name: str | None = None,
        usage: str | None = None,
        usage_detail: str | None = None,
        private_contract: bool = False,
        limit: int | None = None,
    ) -> list[OnbidItem]:
        """부동산 공매 물건 목록.

        :param region: 소재지 시·도(``"서울"``·``"서울특별시"``).
        :param property_types: 재산유형. 비우면 불용품을 뺀 전체.
        :param bid_start: 입찰 기간 검색 시작일. ``bid_end``와 함께 준다.
        :param min_price: 최저입찰가 하한(원).
        :param usage: 용도 중분류(``"주거용건물"``, ``"토지"``, ``"상가용및업무용건물"`` …). 대분류는 모두
            ``"부동산"``이라, ``"부동산"``을 주면 대분류 조건으로 보낸다.
        :param usage_detail: 용도 소분류(``"아파트"``, ``"다세대주택"``, ``"근린생활시설"`` …).
        :param private_contract: True면 수의계약 가능 물건만.
        """
        params: dict[str, Any] = {
            "prptDivCd": _types_param(property_types),
            "pvctTrgtYn": "Y" if private_contract else "N",
        }
        if region:
            params["lctnSdnm"] = _sido_full_name(region)
        if sigungu:
            params["lctnSggnm"] = sigungu
        if bid_start or bid_end:
            params["bidPrdYmdStart"] = (bid_start or bid_end or today_kst()).strftime("%Y%m%d")
            params["bidPrdYmdEnd"] = (bid_end or bid_start or today_kst()).strftime("%Y%m%d")
        if min_price is not None:
            params["lowstBidPrcStart"] = min_price
        if max_price is not None:
            params["lowstBidPrcEnd"] = max_price
        if name:
            params["onbidCltrNm"] = name
        if usage:
            # 실제 응답(2026-12 확인): 대분류는 "부동산" 하나이고, 주거용건물·토지는 중분류다.
            # 0.2.x까지는 usage를 대분류 조건으로 보내서 "주거용건물"이 0건이나 오류가 났다.
            params["cltrUsgLclsCtgrNm" if usage == "부동산" else "cltrUsgMclsCtgrNm"] = usage
        if usage_detail:
            params["cltrUsgSclsCtgrNm"] = usage_detail
        return [item_from_row(row) for row in self.rows(LIST_OPERATION, params, limit=limit)]

    def detail(self, cltr_mng_no: str, pbct_cdtn_no: str | None = None) -> OnbidItemDetail | None:
        """물건 상세. 없으면 None."""
        params: dict[str, Any] = {"cltrMngNo": cltr_mng_no}
        if pbct_cdtn_no:
            params["pbctCdtnNo"] = pbct_cdtn_no
        rows = list(self.rows(DETAIL_OPERATION, params, limit=1))
        if not rows:
            return None
        row = rows[0]
        return OnbidItemDetail(
            item=item_from_row(row),
            address=p.text(row.get("zadrNm")),
            road_address=p.text(row.get("cltrRadr")),
            surroundings=p.text(row.get("locVntyPscdCont")),
            current_use=p.text(row.get("utlzPscdCont")),
            conditions=p.text(row.get("icdlCdtnCont")),
            photo_urls=_photo_urls(row),
            raw=dict(row),
        )

    def bid_results(
        self,
        start: date,
        end: date | None = None,
        *,
        region: str | None = None,
        property_types: Iterable[PropertyType | str] | None = None,
        cltr_mng_no: str | None = None,
        limit: int | None = None,
    ) -> list[OnbidBidResult]:
        """개찰일이 ``start``~``end``인 부동산 입찰 결과(낙찰가·낙찰가율·입찰자 수)."""
        end = end or start
        params: dict[str, Any] = {
            "cltrTypeCd": REAL_ESTATE,
            "prptDivCd": _types_param(property_types),
            "opbdDtStart": start.strftime("%Y%m%d"),
            "opbdDtEnd": end.strftime("%Y%m%d"),
        }
        if region:
            params["lctnSdnm"] = _sido_full_name(region)
        if cltr_mng_no:
            params["cltrMngNo"] = cltr_mng_no
        results = []
        for row in self.rows(BID_RESULT_OPERATION, params, limit=limit):
            results.append(
                OnbidBidResult(
                    item=item_from_row(row),
                    opened_at=p.to_datetime(row.get("cltrOpbdDt")),
                    winning_bid_won=p.won(row.get("scfbAmt")),
                    winning_ratio=p.to_float(row.get("apslPrcCtrsScfbPrcRto")),
                    valid_bidders=p.to_int(row.get("vldBddrNope")),
                    invalid_bidders=p.to_int(row.get("nfctBddrNope")),
                    raw=dict(row),
                )
            )
        return results
