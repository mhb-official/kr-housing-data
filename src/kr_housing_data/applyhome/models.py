"""청약홈 자료형."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any


class NoticeKind(str, Enum):
    """청약홈 공고 유형. 값은 이 라이브러리가 정한 이름이다."""

    APT = "apt"  #: APT 분양(민영·국민)
    REMAINDER = "remainder"  #: 무순위·잔여세대·계약취소 재공급
    OFFICETEL = "officetel"  #: 오피스텔·도시형생활주택·(공공지원)민간임대 일부
    RENTAL = "rental"  #: 공공지원 민간임대
    OPTIONAL = "optional"  #: 임의공급

    @classmethod
    def parse(cls, value: NoticeKind | str) -> NoticeKind:
        if isinstance(value, NoticeKind):
            return value
        raw = str(value).strip().lower()
        for kind in cls:
            if raw == kind.value or raw in _KIND_ALIASES.get(kind, ()):
                return kind
        raise ValueError(f"알 수 없는 공고 유형: {value!r} (가능: {', '.join(k.value for k in cls)})")


_KIND_ALIASES: dict[NoticeKind, tuple[str, ...]] = {
    NoticeKind.APT: ("아파트", "분양", "민영", "국민"),
    NoticeKind.REMAINDER: ("무순위", "잔여세대", "줍줍", "remndr", "취소후재공급"),
    NoticeKind.OFFICETEL: ("오피스텔", "도시형", "urbty"),
    NoticeKind.RENTAL: ("민간임대", "공공지원민간임대", "rent"),
    NoticeKind.OPTIONAL: ("임의공급", "opt"),
}


@dataclass(frozen=True)
class ReceptionStage:
    """접수 단계 하나와 그 기간."""

    #: ``특별공급``, ``1순위``, ``2순위``, ``일반공급``. 거주지역마다 날이 다르면 ``1순위 해당지역``처럼 나눈다.
    name: str
    start: date
    end: date


@dataclass(frozen=True)
class CheongyakNotice:
    """분양 공고 한 건(``ApplyhomeInfoDetailSvc``의 상세 행).

    날짜는 ``date``, 세대수는 int로 맞췄다. 원래 행은 ``raw``에 그대로 있다.
    """

    house_manage_no: str  #: 주택관리번호
    pblanc_no: str  #: 공고번호
    name: str  #: 주택명
    kind: NoticeKind
    house_secd: str  #: 주택구분코드(01 APT, 04 무순위, 06 계약취소 재공급, 10 신혼희망타운 …)
    house_secd_name: str
    house_detail_secd_name: str  #: 민영·국민 등
    region: str  #: 공급지역 시·도 짧은 이름(서울, 경기 …)
    address: str  #: 공급위치
    total_units: int | None  #: 공급규모(세대)
    announced_on: date | None  #: 모집공고일
    reception_start: date | None  #: 청약 접수 시작일(특별공급 포함 가장 이른 날)
    reception_end: date | None  #: 청약 접수 마지막 날
    special_reception_start: date | None
    special_reception_end: date | None
    winners_announced_on: date | None  #: 당첨자 발표일
    contract_start: date | None
    contract_end: date | None
    move_in: str  #: 입주예정월(YYYY-MM). 원문이 월까지만 있다.
    builder: str  #: 시공사
    developer: str  #: 사업주체
    homepage: str
    notice_url: str  #: 청약홈 공고 상세 주소
    raw: dict[str, Any] = field(repr=False, compare=False)
    #: 특별공급·1순위·2순위처럼 나눠 받는 접수 기간. APT의 ``reception_end``는 2순위 마지막 날이라, 1순위로 넣을
    #: 사람은 여기서 자기 날짜를 봐야 한다. 나누지 않는 유형(오피스텔·임의공급 등)은 비어 있다.
    stages: tuple[ReceptionStage, ...] = ()

    def receives_on(self, day: date) -> bool:
        return bool(self.reception_start and self.reception_end and self.reception_start <= day <= self.reception_end)


@dataclass(frozen=True)
class HouseType:
    """공고의 주택형 한 줄(``…Mdl`` 행)."""

    house_manage_no: str
    model_no: str
    house_type: str  #: 주택형 원문(``084.9904A``)
    exclusive_area_m2: float | None  #: 전용면적(㎡). 전용면적 칸이 없는 유형은 주택형에서 읽는다
    supply_area_m2: float | None  #: 공급면적(㎡)
    general_units: int | None  #: 일반공급 세대수
    special_units: int | None  #: 특별공급 세대수
    top_price_won: int | None  #: 분양 최고가(원). API는 만원 단위로 준다.
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True)
class CompetitionRow:
    """경쟁률 한 줄(주택형 × 순위 × 거주지역)."""

    house_manage_no: str
    model_no: str
    house_type: str
    rank: int | None  #: 1·2순위. 무순위·임의공급은 None
    residence: str  #: 해당지역·기타경기·기타지역·거주자우선 등
    supply_units: int | None
    applicants: int | None  #: 접수 건수
    rate: float | None  #: 접수 ÷ 공급. 원문 표기가 이상하면 다시 계산한다.
    rate_text: str  #: 원문 경쟁률 표기(``"12.34"``, ``"(△11)"`` 등)
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True)
class SpecialSupplyStatus:
    """APT 특별공급 신청 현황(주택형 한 줄). 지역별(해당·기타경기·기타지역) 건수를 더했다."""

    house_manage_no: str
    house_type: str
    supply_units: int | None
    multi_child: int
    newlywed: int
    first_life: int
    youth: int
    old_parent: int
    newborn: int
    institution: int
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def applicants(self) -> int:
        return (
            self.multi_child
            + self.newlywed
            + self.first_life
            + self.youth
            + self.old_parent
            + self.newborn
            + self.institution
        )

    @property
    def rate(self) -> float | None:
        return round(self.applicants / self.supply_units, 2) if self.supply_units else None


@dataclass(frozen=True)
class WinningScore:
    """주택형별 당첨 가점(``getAptLttotPblancScore``). 가점제로 뽑은 주택형만 값이 있다."""

    house_manage_no: str
    pblanc_no: str
    model_no: str
    house_type: str
    residence: str  #: 해당지역·기타경기·기타지역
    lowest: float | None  #: 최저 당첨 가점
    highest: float | None  #: 최고 당첨 가점
    average: float | None  #: 평균 당첨 가점
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True)
class RegionScoreStat:
    """월별·지역별 가점제 당첨자 가점 통계(``ApplyhomeStatSvc/getAPTApsPrzwnerStat``)."""

    month: str  #: 제공 연월(YYYY-MM)
    region: str
    residence: str
    average: float | None
    median: float | None
    highest: float | None
    lowest: float | None
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True)
class AgeGroupStat:
    """월별 연령대별 청약 신청자·당첨자 수(``ApplyhomeStatSvc``).

    ``by_age``의 열쇠는 API 칸 이름의 숫자 부분이다(``AGE_30`` → ``"30"``).
    칸이 가리키는 정확한 연령 구간(예: 30대 이하)은 공공데이터포털 설명을 따른다.
    """

    month: str
    region: str  #: 지역별 통계면 시·도, 전국 연령별 통계면 빈 문자열
    measure: str  #: ``"applicants"`` 또는 ``"winners"``
    by_age: dict[str, int]
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def total(self) -> int:
        return sum(self.by_age.values())
