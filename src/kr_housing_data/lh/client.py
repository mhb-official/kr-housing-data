"""LH(한국토지주택공사) 분양임대공고 OpenAPI 클라이언트.

- 분양임대공고문 조회(공공데이터포털 15058530): ``lhLeaseNoticeInfo1/lhLeaseNoticeInfo1``
- 분양임대공고별 상세정보 조회(15057999): ``lhLeaseNoticeDtlInfo1/getLeaseNoticeDtlInfo1``

까다로운 점:

- 포털 웹 표에는 날짜 조건이 ``PAN_NT_ST_DT``·``CLSG_DT``로 나오지만 실제로 걸리는 이름은
  ``PAN_ST_DT``·``PAN_ED_DT``(YYYYMMDD)다. 틀리면 오류 없이 최근 2개월이 온다.
  그래서 응답의 ``dsSch``(되돌아온 조건)로 조건이 걸렸는지 확인한다.
- 응답은 최상위가 배열이고, 그 안의 dict 묶음(``dsSch``, ``resHeader``, ``dsList``)을 합쳐 읽는다.
- ``SS_CODE``가 ``Y``가 아니면 실패다.
- 상세 주소(``DTL_URL``) 앞에 공백이 붙어 오기도 한다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from .. import _parse as p
from .._clock import today_kst
from .._http import HttpClient
from .._key import resolve_service_key
from ..cache import Cache
from ..errors import ApiError
from ..regions import MERGED_GWANGJU_JEONNAM, normalize_sido
from .models import OPEN_STATUSES, LhAttachment, LhNotice, LhNoticeDetail, NoticeType

BASE_URL = "https://apis.data.go.kr/B552555"
LIST_OPERATION = "lhLeaseNoticeInfo1/lhLeaseNoticeInfo1"
DETAIL_OPERATION = "lhLeaseNoticeDtlInfo1/getLeaseNoticeDtlInfo1"
PAGE_SIZE = 100
MAX_PAGES = 50
#: 아직 접수가 끝나지 않은 공고를 찾을 때 거슬러 올라가는 게시일. 예비입주자 상시모집은 2년 넘게 열려 있기도 하다.
OPEN_LOOKBACK_DAYS = 3 * 365
#: 시·도 짧은 이름 → LH 지역코드(``CNP_CD``). 광주·전남은 LH가 한 코드(12)로 묶는다.
REGION_CODES = {
    "서울": "11",
    "광주": "12",
    "전남": "12",
    MERGED_GWANGJU_JEONNAM: "12",  # 전남광주통합특별시
    "부산": "26",
    "대구": "27",
    "인천": "28",
    "대전": "30",
    "울산": "31",
    "세종": "36110",
    "경기": "41",
    "충북": "43",
    "충남": "44",
    "경북": "47",
    "경남": "48",
    "제주": "50",
    "강원": "51",
    "전북": "52",
}
_FILE_ID = re.compile(r"fileid=(\d+)")


def _merge(body: Any, operation: str) -> dict[str, Any]:
    parts = body if isinstance(body, list) else [body]
    merged: dict[str, Any] = {}
    for part in parts:
        if isinstance(part, dict):
            merged.update(part)
    header = (merged.get("resHeader") or [{}])[0]
    if header.get("SS_CODE") != "Y":
        raise ApiError(
            f"LH API가 실패를 돌려줬습니다({operation}): {header.get('SS_CODE')}", code=str(header.get("SS_CODE"))
        )
    return merged


def _lh_region(name: str) -> str:
    # LH는 광주·전남을 한 코드(12)로 묶고 이름을 ``전남광주통합특별시``로 준다(2026-12-15 실제 응답 확인).
    short = normalize_sido(name) or name
    # "서울특별시 외"는 여러 시·도에서 함께 모집하는 공고다. "서울"로 줄이면 서울 공고로 잘못 읽힌다.
    return f"{short} 외" if name.endswith(" 외") and not short.endswith(" 외") else short


def notice_from_row(row: dict[str, Any]) -> LhNotice:
    try:
        kind: NoticeType | None = NoticeType(p.text(row.get("UPP_AIS_TP_CD")))
    except ValueError:
        kind = None
    region = p.text(row.get("CNP_CD_NM"))
    return LhNotice(
        pan_id=p.text(row.get("PAN_ID")),
        name=p.text(row.get("PAN_NM")),
        type=kind,
        type_name=p.text(row.get("UPP_AIS_TP_NM")),
        detail_type_code=p.text(row.get("AIS_TP_CD")),
        detail_type_name=p.text(row.get("AIS_TP_CD_NM")),
        region=_lh_region(region),
        status=p.text(row.get("PAN_SS")),
        posted_on=p.to_date(row.get("PAN_NT_ST_DT")),
        closes_on=p.to_date(row.get("CLSG_DT")),
        announced_on=p.to_date(row.get("PAN_DT")),
        detail_url=p.text(row.get("DTL_URL")),
        raw=dict(row),
    )


def reception_window(merged: dict[str, Any]) -> tuple[date | None, date | None]:
    """상세 응답 ``dsSplScdl``의 청약 접수 기간(가장 이른 시작일, 가장 늦은 종료일).

    분양은 ``ACP_DTTM``("2026.09.14 10:00 ~ 2026.09.15 17:00"), 잔여세대 매각은
    ``SBSC_ACP_ST_DT``~``SBSC_ACP_CLSG_DT``에 있다. 사전청약 당첨자 전용 접수는 다른 접수가 있으면 뺀다.
    """
    windows: list[tuple[date, date, bool]] = []
    for row in merged.get("dsSplScdl") or []:
        if not isinstance(row, dict):
            continue
        days = p.all_dates(row.get("ACP_DTTM")) or [
            d for key in ("SBSC_ACP_ST_DT", "SBSC_ACP_CLSG_DT") for d in p.all_dates(row.get(key))
        ]
        if days:
            pre = "사전청약" in p.text(row.get("HS_SBSC_ACP_TRG_CD_NM"))
            windows.append((min(days), max(days), pre))
    if any(not pre for *_, pre in windows):
        windows = [w for w in windows if not w[2]]
    if not windows:
        return None, None
    return min(w[0] for w in windows), max(w[1] for w in windows)


class LhClient:
    """LH 분양·임대 공고 조회.

    >>> client = LhClient()
    >>> notices = client.notices(date(2027, 1, 1), date(2027, 1, 31), types=["임대"], region="경기")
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
        # 키 변수 이름은 운영에서 검증된 대로 대문자 ServiceKey로 보낸다(_call 참고).
        self._http = http or HttpClient(
            resolve_service_key(service_key), timeout=timeout, max_retries=max_retries, cache=cache
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> LhClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _call(self, operation: str, params: dict[str, Any]) -> dict[str, Any]:
        body = self._http.get(
            f"{BASE_URL}/{operation}",
            params,
            key_param="ServiceKey",
            label=operation,
            validate=lambda b: _merge(b, operation),
        )
        return _merge(body, operation)

    def notices(
        self,
        start: date,
        end: date | None = None,
        *,
        types: Iterable[NoticeType | str] | None = None,
        region: str | None = None,
        status: str | None = None,
        name: str | None = None,
    ) -> list[LhNotice]:
        """게시일이 ``start``~``end``인 공고.

        :param types: 공고유형(``"분양"``, ``"임대"``, ``NoticeType.RENTAL`` …). 비우면 전체.
        :param region: 시·도. LH 지역코드로 바꿔 서버에서 거른다.
        :param status: 공고중·접수중·접수마감·상담요청·정정공고중.
        :param name: 공고명에 든 글자.
        """
        end = end or today_kst()
        base: dict[str, Any] = {"PAN_ST_DT": start.strftime("%Y%m%d"), "PAN_ED_DT": end.strftime("%Y%m%d")}
        if region:
            sido = normalize_sido(region)
            if sido not in REGION_CODES:
                raise ValueError(f"알 수 없는 시·도: {region!r}")
            base["CNP_CD"] = REGION_CODES[sido]
        if status:
            base["PAN_SS"] = status
        if name:
            base["PAN_NM"] = name
        type_codes: list[str | None] = [NoticeType.parse(t).value for t in types] if types else [None]
        seen: dict[str, LhNotice] = {}
        for code in type_codes:
            params = dict(base, **({"UPP_AIS_TP_CD": code} if code else {}))
            for row in self._list_rows(params):
                notice = notice_from_row(row)
                if notice.pan_id:
                    seen.setdefault(notice.pan_id, notice)
        return sorted(seen.values(), key=lambda n: (n.posted_on or date.min, n.pan_id), reverse=True)

    def open_notices(
        self,
        *,
        types: Iterable[NoticeType | str] | None = None,
        region: str | None = None,
        name: str | None = None,
    ) -> list[LhNotice]:
        """아직 접수가 끝나지 않은 공고(공고중·정정공고중·접수중). 인자는 :meth:`notices`와 같다.

        상시모집처럼 오래전에 올라와 아직 열려 있는 공고가 있어, 게시일이 아니라 상태로 찾는다.
        """
        kinds = list(types) if types else None
        today = today_kst()
        start = today - timedelta(days=OPEN_LOOKBACK_DAYS)
        found: dict[str, LhNotice] = {}
        for status in OPEN_STATUSES:
            for notice in self.notices(start, today, types=kinds, region=region, status=status, name=name):
                if notice.is_open:
                    found.setdefault(notice.pan_id, notice)
        return sorted(found.values(), key=lambda n: (n.posted_on or date.min, n.pan_id), reverse=True)

    def _list_rows(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        total = 0
        for page in range(1, MAX_PAGES + 1):
            merged = self._call(LIST_OPERATION, {"PG_SZ": PAGE_SIZE, "PAGE": page, **params})
            echoed = (merged.get("dsSch") or [{}])[0]
            for name in ("PAN_ST_DT", "PAN_ED_DT"):
                if name in echoed and p.text(echoed.get(name)) != params[name]:
                    raise ApiError("LH API가 날짜 조건을 받지 않았습니다(조건 이름이 바뀌었을 수 있습니다).")
            page_rows = [row for row in merged.get("dsList") or [] if isinstance(row, dict)]
            rows += page_rows
            if page_rows:
                total = p.to_int(page_rows[0].get("ALL_CNT")) or len(rows)
            if not page_rows or len(rows) >= total:
                return rows
        raise ApiError(f"LH 공고 목록이 {MAX_PAGES}쪽을 넘습니다. 기간을 줄여 주세요.")

    def detail(self, notice: LhNotice) -> LhNoticeDetail:
        """공고 상세: 첨부 파일과 청약 접수 기간."""
        raw = notice.raw
        merged = self._call(
            DETAIL_OPERATION,
            {
                "SPL_INF_TP_CD": raw.get("SPL_INF_TP_CD"),
                "CCR_CNNT_SYS_DS_CD": raw.get("CCR_CNNT_SYS_DS_CD"),
                "PAN_ID": notice.pan_id,
                "UPP_AIS_TP_CD": raw.get("UPP_AIS_TP_CD"),
                "AIS_TP_CD": raw.get("AIS_TP_CD"),
            },
        )
        files = []
        for row in merged.get("dsAhflInfo") or []:
            if not isinstance(row, dict):
                continue
            url = p.text(row.get("AHFL_URL"))
            match = _FILE_ID.search(url)
            files.append(
                LhAttachment(
                    name=p.text(row.get("CMN_AHFL_NM")),
                    kind=p.text(row.get("SL_PAN_AHFL_DS_CD_NM")),
                    url=url,
                    file_id=match.group(1) if match else "",
                )
            )
        start, end = reception_window(merged)
        if end is None:
            end = notice.closes_on
        return LhNoticeDetail(
            pan_id=notice.pan_id, attachments=files, reception_start=start, reception_end=end, raw=merged
        )
