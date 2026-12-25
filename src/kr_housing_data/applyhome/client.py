"""청약홈(한국부동산원) OpenAPI 클라이언트.

- 분양정보 조회(공공데이터포털 15098547): ``ApplyhomeInfoDetailSvc``
- 경쟁률·특별공급 신청현황(15098905): ``ApplyhomeInfoCmpetRtSvc``

두 서비스 모두 ``api.odcloud.kr``에 있고, 조건은 ``cond[필드::연산자]`` 모양으로 건다.
운영하며 알게 된 까다로운 점:

- 날짜 조건 형식이 서비스마다 다르다. APT·무순위·오피스텔은 ``2026-11-20``,
  민간임대·임의공급은 ``20261120``이다. 서버가 글자로 비교하므로, 틀린 형식을 주면 오류 없이
  0건이 오거나, 너무 많이 오거나, 일부가 빠진다.
- 가끔 표 하나가 통째로 비어(``totalCount`` 0) 온다. 긴 기간인데 APT가 0건이면 의심해야 한다.
  :meth:`ApplyhomeClient.notices`의 ``strict``가 이 경우를 예외로 바꾼다.
- 신혼희망타운(주택구분 10)과 일부 공공주택지구 본청약은 청약홈이 아니라 LH·SH가 접수한다.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .. import _parse as p
from .._clock import today_kst
from .._http import HttpClient
from .._key import resolve_service_key
from ..cache import Cache
from ..errors import ApiError
from ..regions import normalize_sido, same_sido
from .models import (
    AgeGroupStat,
    CheongyakNotice,
    CompetitionRow,
    HouseType,
    NoticeKind,
    ReceptionStage,
    RegionScoreStat,
    SpecialSupplyStatus,
    WinningScore,
)

DETAIL_URL = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1"
COMPETITION_URL = "https://api.odcloud.kr/api/ApplyhomeInfoCmpetRtSvc/v1"
#: 청약 신청·당첨자 정보(15110812)
STAT_URL = "https://api.odcloud.kr/api/ApplyhomeStatSvc/v1"
NOTICE_PAGE_URL = "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do"
PAGE_SIZE = 200
MAX_PAGES = 50
#: 모집공고일이 접수 시작일보다 이만큼 앞선 공고까지 본다(접수일 기준 조회 때).
RECEPTION_LOOKBACK_DAYS = 120


@dataclass(frozen=True)
class _Service:
    detail: str
    model: str
    competition: str | None
    dashed_dates: bool


_SERVICES: dict[NoticeKind, _Service] = {
    NoticeKind.APT: _Service("getAPTLttotPblancDetail", "getAPTLttotPblancMdl", "getAPTLttotPblancCmpet", True),
    NoticeKind.REMAINDER: _Service(
        "getRemndrLttotPblancDetail", "getRemndrLttotPblancMdl", "getRemndrLttotPblancCmpet", True
    ),
    NoticeKind.OFFICETEL: _Service(
        "getUrbtyOfctlLttotPblancDetail", "getUrbtyOfctlLttotPblancMdl", "getUrbtyOfctlLttotPblancCmpet", True
    ),
    NoticeKind.RENTAL: _Service(
        "getPblPvtRentLttotPblancDetail", "getPblPvtRentLttotPblancMdl", "getPblPvtRentLttotPblancCmpet", False
    ),
    NoticeKind.OPTIONAL: _Service("getOPTLttotPblancDetail", "getOPTLttotPblancMdl", "getOPTLttotPblancCmpet", False),
}
#: 계약취소 재공급(주택구분 06)은 무순위 표에 있지만 경쟁률은 따로 있다.
CANCEL_RESUPPLY_COMPETITION = "getCancResplLttotPblancCmpet"
SPECIAL_SUPPLY_STATUS = "getAPTSpsplyReqstStus"
WINNING_SCORE = "getAptLttotPblancScore"
#: 공고가 이보다 많으면 당첨 가점을 공고마다 부르지 않고 한꺼번에 받는다.
BULK_SCORES_FROM = 5
BULK_TYPES_FROM = 5
#: 거주지역 코드(가점 조회 조건)
RESIDENCE_CODES = {"해당지역": "01", "기타지역": "02", "기타경기": "03"}

#: 접수일이 들어 있는 칸(시작, 끝). 유형마다 쓰는 칸이 다르다.
RECEPTION_FIELDS = (
    ("SPSPLY_RCEPT_BGNDE", "SPSPLY_RCEPT_ENDDE"),
    ("GNRL_RNK1_CRSPAREA_RCPTDE", "GNRL_RNK1_CRSPAREA_ENDDE"),
    ("GNRL_RNK1_ETC_GG_RCPTDE", "GNRL_RNK1_ETC_GG_ENDDE"),
    ("GNRL_RNK1_ETC_AREA_RCPTDE", "GNRL_RNK1_ETC_AREA_ENDDE"),
    ("GNRL_RNK2_CRSPAREA_RCPTDE", "GNRL_RNK2_CRSPAREA_ENDDE"),
    ("GNRL_RNK2_ETC_GG_RCPTDE", "GNRL_RNK2_ETC_GG_ENDDE"),
    ("GNRL_RNK2_ETC_AREA_RCPTDE", "GNRL_RNK2_ETC_AREA_ENDDE"),
    ("GNRL_RCEPT_BGNDE", "GNRL_RCEPT_ENDDE"),
    ("SUBSCRPT_RCEPT_BGNDE", "SUBSCRPT_RCEPT_ENDDE"),
    ("RCEPT_BGNDE", "RCEPT_ENDDE"),
)
#: 순위별 접수일을 나눠 적는 거주지역(이름, 칸 이름)
_RESIDENCES = (("해당지역", "CRSPAREA"), ("기타경기", "ETC_GG"), ("기타지역", "ETC_AREA"))
_SPECIAL_AREAS = ("CRSPAREA", "CTPRVN", "ETC_AREA")
_CANCEL_RESUPPLY_COUNTS = (
    "INSTT_RECOMEND_REQ_CNT",
    "MNYCH_REQ_CNT",
    "NWWDS_REQ_CNT",
    "LFE_FRST_REQ_CNT",
    "OLD_PARNTS_SUPORT_REQ_CNT",
    "NORMAL_REQ_CNT",
)
#: 주택관리번호 5~6번째 자리 → 유형. 유형을 모를 때 먼저 찾아볼 표를 고른다.
_NUMBER_KINDS = {
    "00": NoticeKind.APT,
    "82": NoticeKind.APT,
    "91": NoticeKind.REMAINDER,
    "93": NoticeKind.REMAINDER,
    "94": NoticeKind.OPTIONAL,
    "95": NoticeKind.OFFICETEL,
    "85": NoticeKind.RENTAL,
}


def month_range(month: str) -> tuple[date, date]:
    """``"2027-01"``·``"202701"`` → (1일, 말일)."""
    digits = "".join(ch for ch in month if ch.isdigit())
    if len(digits) != 6:
        raise ValueError(f"월은 YYYY-MM 형식으로 적어 주세요: {month!r}")
    year, mon = int(digits[:4]), int(digits[4:])
    return date(year, mon, 1), date(year, mon, monthrange(year, mon)[1])


def _reception_span(
    row: dict[str, Any], fields: Iterable[tuple[str, str]] = RECEPTION_FIELDS
) -> tuple[date | None, date | None]:
    days = [d for pair in fields for d in (p.to_date(row.get(pair[0])), p.to_date(row.get(pair[1]))) if d]
    return (min(days), max(days)) if days else (None, None)


def _stages(row: dict[str, Any]) -> tuple[ReceptionStage, ...]:
    """특별공급 → 1순위 → 2순위 → 일반공급 순서의 접수 기간. 거주지역마다 날이 다를 때만 지역별로 나눈다."""
    found: list[ReceptionStage] = []

    def add(name: str, columns: Iterable[tuple[str, str, str]]) -> None:
        spans: dict[tuple[date, date], list[str]] = {}
        for residence, first, last in columns:
            start, end = _reception_span(row, [(first, last)])
            if start and end:
                spans.setdefault((start, end), []).append(residence)
        for (start, end), residences in sorted(spans.items()):
            label = f"{name} {'·'.join(residences)}" if len(spans) > 1 else name
            found.append(ReceptionStage(label, start, end))

    add("특별공급", [("", "SPSPLY_RCEPT_BGNDE", "SPSPLY_RCEPT_ENDDE")])
    for rank in (1, 2):
        add(
            f"{rank}순위",
            [(name, f"GNRL_RNK{rank}_{code}_RCPTDE", f"GNRL_RNK{rank}_{code}_ENDDE") for name, code in _RESIDENCES],
        )
    add("일반공급", [("", "GNRL_RCEPT_BGNDE", "GNRL_RCEPT_ENDDE")])
    return tuple(found)


def notice_from_row(row: dict[str, Any], kind: NoticeKind) -> CheongyakNotice:
    start, end = _reception_span(row)
    move_in = p.text(row.get("MVN_PREARNGE_YM"))
    if len(move_in) == 6 and move_in.isdigit():
        move_in = f"{move_in[:4]}-{move_in[4:]}"
    number = p.text(row.get("HOUSE_MANAGE_NO"))
    pblanc = p.text(row.get("PBLANC_NO")) or number
    url = p.text(row.get("PBLANC_URL")) or (
        f"{NOTICE_PAGE_URL}?houseManageNo={number}&pblancNo={pblanc}" if number else ""
    )
    region_name = p.text(row.get("SUBSCRPT_AREA_CODE_NM"))
    return CheongyakNotice(
        house_manage_no=number,
        pblanc_no=pblanc,
        name=p.text(row.get("HOUSE_NM")),
        kind=kind,
        house_secd=p.text(row.get("HOUSE_SECD")),
        house_secd_name=p.text(row.get("HOUSE_SECD_NM")),
        house_detail_secd_name=p.text(row.get("HOUSE_DTL_SECD_NM")),
        region=normalize_sido(region_name) or region_name,
        address=p.text(row.get("HSSPLY_ADRES")),
        total_units=p.to_int(row.get("TOT_SUPLY_HSHLDCO")),
        announced_on=p.to_date(row.get("RCRIT_PBLANC_DE")),
        reception_start=start,
        reception_end=end,
        special_reception_start=p.to_date(row.get("SPSPLY_RCEPT_BGNDE")),
        special_reception_end=p.to_date(row.get("SPSPLY_RCEPT_ENDDE")),
        winners_announced_on=p.to_date(row.get("PRZWNER_PRESNATN_DE")),
        contract_start=p.to_date(row.get("CNTRCT_CNCLS_BGNDE")),
        contract_end=p.to_date(row.get("CNTRCT_CNCLS_ENDDE")),
        move_in=move_in,
        builder=p.text(row.get("CNSTRCT_ENTRPS_NM")),
        developer=p.text(row.get("BSNS_MBY_NM")),
        homepage=p.text(row.get("HMPG_ADRES")),
        notice_url=url,
        raw=dict(row),
        stages=_stages(row),
    )


def house_type_from_row(row: dict[str, Any]) -> HouseType:
    house_type = p.text(row.get("HOUSE_TY") or row.get("TP"))
    return HouseType(
        house_manage_no=p.text(row.get("HOUSE_MANAGE_NO")),
        model_no=p.text(row.get("MODEL_NO")),
        house_type=house_type,
        # 오피스텔·임대는 전용면적 칸이 따로 있다. 이름("119OA")에는 소수점 아래가 없거나 숫자가 아예 없기도 하다.
        exclusive_area_m2=p.to_float(row.get("EXCLUSE_AR")) or p.area_from_house_type(house_type),
        supply_area_m2=p.to_float(row.get("SUPLY_AR")),
        general_units=p.to_int(row.get("SUPLY_HSHLDCO")),
        special_units=p.to_int(row.get("SPSPLY_HSHLDCO")),
        top_price_won=p.manwon_to_won(row.get("LTTOT_TOP_AMOUNT") or row.get("SUPLY_AMOUNT")),
        raw=dict(row),
    )


def competition_from_row(row: dict[str, Any]) -> CompetitionRow:
    supply = p.to_int(row.get("SPSPLY_KND_HSHLDCO") or row.get("SUPLY_HSHLDCO"))
    if "REQ_CNT" in row:
        applicants = p.to_int(row.get("REQ_CNT"))
    elif any(key in row for key in _CANCEL_RESUPPLY_COUNTS):
        applicants = sum(p.to_int(row.get(key)) or 0 for key in _CANCEL_RESUPPLY_COUNTS)
    else:
        applicants = None
    rate_text = p.text(row.get("CMPET_RATE"))
    # 원문은 "(△11)"(미달 11세대)처럼 오기도 한다. 그때는 접수 ÷ 공급으로 다시 계산한다.
    if rate_text and not rate_text.startswith("(") and p.to_float(rate_text) is not None:
        rate: float | None = p.to_float(rate_text)
    else:
        rate = round(applicants / supply, 2) if supply and applicants is not None else None
    residence = p.text(row.get("RESIDE_SENM") or row.get("RESIDNT_PRIOR_SENM") or row.get("SPSPLY_KND_NM"))
    return CompetitionRow(
        house_manage_no=p.text(row.get("HOUSE_MANAGE_NO")),
        model_no=p.text(row.get("MODEL_NO")),
        house_type=p.text(row.get("HOUSE_TY")),
        rank=p.to_int(row.get("SUBSCRPT_RANK_CODE")),
        residence=residence,
        supply_units=supply,
        applicants=applicants,
        rate=rate,
        rate_text=rate_text,
        raw=dict(row),
    )


def special_status_from_row(row: dict[str, Any]) -> SpecialSupplyStatus:
    def total(name: str) -> int:
        return sum(p.to_int(row.get(f"{area}_{name}_CNT")) or 0 for area in _SPECIAL_AREAS)

    return SpecialSupplyStatus(
        house_manage_no=p.text(row.get("HOUSE_MANAGE_NO")),
        house_type=p.text(row.get("HOUSE_TY")),
        supply_units=p.to_int(row.get("SPSPLY_HSHLDCO")),
        multi_child=total("MNYCH"),
        newlywed=total("NWWDS_NMTW"),
        first_life=total("LFE_FRST"),
        youth=total("YGMN"),
        old_parent=total("OPS"),
        newborn=total("NWBB_NWBBSHR"),
        institution=p.to_int(row.get("INSTT_RECOMEND_DCSN_CNT")) or 0,
        raw=dict(row),
    )


def _residence_cond(residence: str | None) -> dict[str, str]:
    if not residence:
        return {}
    if residence not in RESIDENCE_CODES:
        raise ValueError(f"residence는 {', '.join(RESIDENCE_CODES)} 중 하나입니다.")
    return {"RESIDE_SECD::EQ": RESIDENCE_CODES[residence]}


def winning_score_from_row(row: dict[str, Any]) -> WinningScore:
    scores = [p.to_float(row.get(name)) for name in ("LWET_SCORE", "TOP_SCORE", "AVRG_SCORE")]
    # 가점제 당첨자가 없는 거주지역은 세 값이 모두 0으로 온다. 가점은 최소 6점이라 0은 "자료 없음"이다.
    lowest, highest, average = (None, None, None) if all(not v for v in scores) else scores
    return WinningScore(
        house_manage_no=p.text(row.get("HOUSE_MANAGE_NO")),
        pblanc_no=p.text(row.get("PBLANC_NO")),
        model_no=p.text(row.get("MODEL_NO")),
        house_type=p.text(row.get("HOUSE_TY")),
        residence=p.text(row.get("RESIDE_SENM")),
        lowest=lowest,
        highest=highest,
        average=average,
        raw=dict(row),
    )


def _stat_month(value: Any) -> str:
    digits = "".join(ch for ch in p.text(value) if ch.isdigit())
    return f"{digits[:4]}-{digits[4:6]}" if len(digits) >= 6 else p.text(value)


def _stat_region(row: dict[str, Any]) -> str:
    name = p.text(row.get("SUBSCRPT_AREA_CODE_NM"))
    return normalize_sido(name) or name


def region_score_from_row(row: dict[str, Any]) -> RegionScoreStat:
    return RegionScoreStat(
        month=_stat_month(row.get("STAT_DE")),
        region=_stat_region(row),
        residence=p.text(row.get("RESIDE_SECD_NM")),
        average=p.to_float(row.get("AVRG_SCORE")),
        median=p.to_float(row.get("MED_SCORE")),
        highest=p.to_float(row.get("TOP_SCORE")),
        lowest=p.to_float(row.get("LWET_SCORE")),
        raw=dict(row),
    )


def age_stat_from_row(row: dict[str, Any], measure: str) -> AgeGroupStat:
    ages = {key[4:]: p.to_int(value) or 0 for key, value in row.items() if str(key).startswith("AGE_")}
    return AgeGroupStat(
        month=_stat_month(row.get("STAT_DE")),
        region=_stat_region(row),
        measure=measure,
        by_age=dict(sorted(ages.items())),
        raw=dict(row),
    )


def _month_digits(month: str) -> str:
    start, _ = month_range(month)
    return start.strftime("%Y%m")


def _data(body: Any, operation: str) -> list[Any]:
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise ApiError(f"청약홈 응답에 data가 없습니다({operation}).")
    return data


def _month_cond(start_month: str, end_month: str | None) -> dict[str, str]:
    cond = {"STAT_DE::GTE": _month_digits(start_month)}
    if end_month:
        cond["STAT_DE::LTE"] = _month_digits(end_month)
    return cond


def _filter_region(stats: list[Any], region: str | None) -> list[Any]:
    if not region:
        return stats
    sido = normalize_sido(region)
    if not sido:
        raise ValueError(f"알 수 없는 시·도: {region!r}")
    return [s for s in stats if same_sido(s.region, sido)]


class ApplyhomeClient:
    """청약홈 분양정보·경쟁률 조회.

    >>> client = ApplyhomeClient()                      # 환경변수 KR_HOUSING_SERVICE_KEY 사용
    >>> notices = client.notices(month="2027-01", region="서울")
    """

    def __init__(
        self,
        service_key: str | None = None,
        *,
        cache: Cache | None = None,
        timeout: float = 20.0,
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

    def __enter__(self) -> ApplyhomeClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── 저수준 ────────────────────────────────────────────────
    def rows(
        self, operation: str, conditions: dict[str, str] | None = None, *, base_url: str = DETAIL_URL
    ) -> Iterator[dict[str, Any]]:
        """``operation``의 모든 행을 쪽을 넘기며 돌려준다. ``conditions``는 ``{"필드::연산자": 값}``."""
        page = 1
        seen = 0
        while True:
            params: dict[str, Any] = {"page": page, "perPage": PAGE_SIZE}
            params.update({f"cond[{name}]": value for name, value in (conditions or {}).items()})
            body = self._http.get(
                f"{base_url}/{operation}", params, label=operation, validate=lambda b: _data(b, operation)
            )
            data = _data(body, operation)
            for row in data:
                if isinstance(row, dict):
                    yield row
            seen += len(data)
            total = p.to_int(body.get("matchCount"))
            if total is None:
                total = p.to_int(body.get("totalCount"))
            if not data or len(data) < PAGE_SIZE or (total is not None and seen >= total):
                return
            if page >= MAX_PAGES:
                raise ApiError(f"청약홈 {operation} 결과가 {MAX_PAGES}쪽을 넘습니다. 기간을 줄여 주세요.")
            page += 1

    # ── 공고 ─────────────────────────────────────────────────
    def notices(
        self,
        *,
        month: str | None = None,
        start: date | None = None,
        end: date | None = None,
        kinds: Iterable[NoticeKind | str] | None = None,
        region: str | None = None,
        by: str = "announced",
        strict: bool = False,
    ) -> list[CheongyakNotice]:
        """기간 안의 공고 목록.

        :param month: ``"2027-01"``. 주면 ``start``·``end``를 그 달로 정한다.
        :param kinds: 공고 유형. 비우면 모든 유형.
        :param region: 공급지역 시·도(``"서울"``, ``"경기도"`` 모두 가능).
        :param by: ``"announced"``는 모집공고일, ``"reception"``은 접수 기간이 기간과 겹치는 공고.
        :param strict: 31일 넘는 기간인데 APT·무순위가 0건이면 자료 공백으로 보고 예외를 던진다.
        """
        if month:
            start, end = month_range(month)
        if start is None:
            raise ValueError("month 또는 start를 주세요.")
        end = end or today_kst()
        if by not in {"announced", "reception"}:
            raise ValueError("by는 'announced' 또는 'reception'입니다.")
        wanted = [NoticeKind.parse(k) for k in kinds] if kinds else list(NoticeKind)
        sido = normalize_sido(region) if region else ""
        if region and not sido:
            raise ValueError(f"알 수 없는 시·도: {region!r}")
        since = start - timedelta(days=RECEPTION_LOOKBACK_DAYS) if by == "reception" else start
        found: list[CheongyakNotice] = []
        counts: dict[NoticeKind, int] = {}
        for kind in wanted:
            service = _SERVICES[kind]
            value = since.isoformat() if service.dashed_dates else since.strftime("%Y%m%d")
            rows = list(self.rows(service.detail, {"RCRIT_PBLANC_DE::GTE": value}))
            counts[kind] = len(rows)
            for row in rows:
                notice = notice_from_row(row, kind)
                if sido and not same_sido(notice.region, sido):
                    continue
                if by == "announced":
                    if not (notice.announced_on and start <= notice.announced_on <= end):
                        continue
                elif not (
                    notice.reception_start
                    and notice.reception_end
                    and notice.reception_start <= end
                    and notice.reception_end >= start
                ):
                    continue
                found.append(notice)
        if strict and (end - start).days >= 31:
            empty = [k.value for k in (NoticeKind.APT, NoticeKind.REMAINDER) if k in counts and not counts[k]]
            if empty:
                raise ApiError(f"청약홈 자료 공백이 의심됩니다({', '.join(empty)} 0건).")
        found.sort(key=lambda n: (n.announced_on or date.min, n.house_manage_no))
        return found

    def notice(self, house_manage_no: str, kind: NoticeKind | str | None = None) -> CheongyakNotice | None:
        """주택관리번호로 공고 한 건. 유형을 모르면 번호로 짐작해 차례로 찾는다."""
        for k in self._kinds_for(house_manage_no, kind):
            rows = list(self.rows(_SERVICES[k].detail, {"HOUSE_MANAGE_NO::EQ": house_manage_no}))
            if rows:
                return notice_from_row(rows[0], k)
        return None

    def house_types(self, house_manage_no: str, kind: NoticeKind | str | None = None) -> list[HouseType]:
        """공고의 주택형별 공급 세대수·분양 최고가."""
        for k in self._kinds_for(house_manage_no, kind):
            rows = list(self.rows(_SERVICES[k].model, {"HOUSE_MANAGE_NO::EQ": house_manage_no}))
            if rows:
                return [house_type_from_row(row) for row in rows]
        return []

    def house_types_many(self, notices: Iterable[CheongyakNotice]) -> dict[str, list[HouseType]]:
        """여러 공고의 주택형을 ``{주택관리번호: [HouseType, …]}``로. 자료가 없는 공고는 빈 목록이다.

        한 유형의 공고가 많으면 하나씩 부르지 않고, 가장 작은 번호 이후를 한꺼번에 받아 골라낸다.
        """
        numbers: dict[NoticeKind, set[str]] = {}
        for notice in notices:
            numbers.setdefault(notice.kind, set()).add(notice.house_manage_no)
        found: dict[str, list[HouseType]] = {number: [] for group in numbers.values() for number in group}
        for kind, group in numbers.items():
            if len(group) <= BULK_TYPES_FROM:
                for number in sorted(group):
                    found[number] = self.house_types(number, kind)
                continue
            for row in self.rows(_SERVICES[kind].model, {"HOUSE_MANAGE_NO::GTE": min(group)}):
                house_type = house_type_from_row(row)
                if house_type.house_manage_no in group:
                    found[house_type.house_manage_no].append(house_type)
        return found

    # ── 경쟁률 ───────────────────────────────────────────────
    def competition(
        self, house_manage_no: str, kind: NoticeKind | str = NoticeKind.APT, *, cancel_resupply: bool = False
    ) -> list[CompetitionRow]:
        """주택형별 경쟁률. 접수 전이면 빈 목록이다.

        :param cancel_resupply: 계약취소 재공급(주택구분 06) 공고면 True.
        """
        k = NoticeKind.parse(kind)
        operation = CANCEL_RESUPPLY_COMPETITION if cancel_resupply else _SERVICES[k].competition
        if operation is None:
            raise ValueError(f"{k.value} 공고는 청약홈 경쟁률 API가 없습니다.")
        rows = self.rows(operation, {"HOUSE_MANAGE_NO::EQ": house_manage_no}, base_url=COMPETITION_URL)
        return [competition_from_row(row) for row in rows]

    def winning_scores(self, house_manage_no: str, *, residence: str | None = None) -> list[WinningScore]:
        """APT 주택형별 최저·최고·평균 당첨 가점. 당첨자 발표 전이면 빈 목록이다.

        :param residence: ``"해당지역"``·``"기타경기"``·``"기타지역"`` 중 하나로 좁힌다.
        """
        cond = {"HOUSE_MANAGE_NO::EQ": house_manage_no, **_residence_cond(residence)}
        return [winning_score_from_row(row) for row in self.rows(WINNING_SCORE, cond, base_url=COMPETITION_URL)]

    def winning_scores_many(
        self, house_manage_nos: Iterable[str], *, residence: str | None = None
    ) -> dict[str, list[WinningScore]]:
        """여러 공고의 당첨 가점을 ``{주택관리번호: [WinningScore, …]}``로. 자료가 없는 공고는 빈 목록이다.

        공고가 많으면 하나씩 부르지 않고, 가장 작은 번호 이후를 한꺼번에 받아 골라낸다.
        """
        numbers = sorted(set(house_manage_nos))
        found: dict[str, list[WinningScore]] = {number: [] for number in numbers}
        if len(numbers) <= BULK_SCORES_FROM:
            for number in numbers:
                found[number] = self.winning_scores(number, residence=residence)
            return found
        cond = {"HOUSE_MANAGE_NO::GTE": numbers[0], **_residence_cond(residence)}
        for row in self.rows(WINNING_SCORE, cond, base_url=COMPETITION_URL):
            score = winning_score_from_row(row)
            if score.house_manage_no in found:
                found[score.house_manage_no].append(score)
        return found

    # ── 월별 통계 ────────────────────────────────────────────
    def score_stats(
        self, *, start_month: str, end_month: str | None = None, region: str | None = None
    ) -> list[RegionScoreStat]:
        """월별·지역별 가점제 당첨자 가점(평균·중위·최고·최저)."""
        rows = self.rows("getAPTApsPrzwnerStat", _month_cond(start_month, end_month), base_url=STAT_URL)
        stats = [region_score_from_row(row) for row in rows]
        return _filter_region(stats, region)

    def age_stats(
        self,
        measure: str = "winners",
        *,
        start_month: str,
        end_month: str | None = None,
        by_region: bool = False,
        region: str | None = None,
    ) -> list[AgeGroupStat]:
        """월별 연령대별 신청자(``"applicants"``)·당첨자(``"winners"``) 수.

        :param by_region: True면 지역별 표(``…AreaStat``), False면 전국 연령별 표(``…AgeStat``).
        """
        names = {
            ("applicants", False): "getAPTReqstAgeStat",
            ("applicants", True): "getAPTReqstAreaStat",
            ("winners", False): "getAPTPrzwnerAgeStat",
            ("winners", True): "getAPTPrzwnerAreaStat",
        }
        if measure not in {"applicants", "winners"}:
            raise ValueError("measure는 'applicants' 또는 'winners'입니다.")
        by_region = by_region or bool(region)
        rows = self.rows(names[(measure, by_region)], _month_cond(start_month, end_month), base_url=STAT_URL)
        return _filter_region([age_stat_from_row(row, measure) for row in rows], region)

    def special_supply_status(self, house_manage_no: str) -> list[SpecialSupplyStatus]:
        """APT 특별공급 유형별 신청 건수."""
        rows = self.rows(SPECIAL_SUPPLY_STATUS, {"HOUSE_MANAGE_NO::EQ": house_manage_no}, base_url=COMPETITION_URL)
        return [special_status_from_row(row) for row in rows]

    @staticmethod
    def _kinds_for(house_manage_no: str, kind: NoticeKind | str | None) -> list[NoticeKind]:
        if kind is not None:
            return [NoticeKind.parse(kind)]
        first = _NUMBER_KINDS.get(str(house_manage_no)[4:6])
        return ([first] if first else []) + [k for k in NoticeKind if k != first]
