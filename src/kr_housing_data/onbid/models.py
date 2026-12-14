"""온비드(한국자산관리공사) 공매 자료형."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class PropertyType(str, Enum):
    """재산유형(``prptDivCd``)."""

    SEIZED = "0007"  #: 압류재산
    NATIONAL = "0010"  #: 국유재산
    OTHER_GENERAL = "0005"  #: 기타일반재산
    UNUSED_GOODS = "0004"  #: 불용품
    PUBLIC = "0002"  #: 공유재산
    FINANCIAL_COLLATERAL = "0003"  #: 금융권담보재산
    ACQUIRED = "0006"  #: 유입재산
    TRUST = "0008"  #: 수탁재산
    PUBLIC_DEVELOPMENT = "0011"  #: 공공개발재산
    BANKRUPTCY = "0013"  #: 파산자산

    @classmethod
    def parse(cls, value: PropertyType | str) -> PropertyType:
        if isinstance(value, PropertyType):
            return value
        raw = str(value).strip()
        for item in cls:
            if raw in {item.value, item.name.lower(), item.name, _NAMES[item]}:
                return item
        raise ValueError(f"알 수 없는 재산유형: {value!r}")

    @property
    def label(self) -> str:
        return _NAMES[self]


_NAMES = {
    PropertyType.SEIZED: "압류재산",
    PropertyType.NATIONAL: "국유재산",
    PropertyType.OTHER_GENERAL: "기타일반재산",
    PropertyType.UNUSED_GOODS: "불용품",
    PropertyType.PUBLIC: "공유재산",
    PropertyType.FINANCIAL_COLLATERAL: "금융권담보재산",
    PropertyType.ACQUIRED: "유입재산",
    PropertyType.TRUST: "수탁재산",
    PropertyType.PUBLIC_DEVELOPMENT: "공공개발재산",
    PropertyType.BANKRUPTCY: "파산자산",
}

#: 부동산 물건 조회 때 기본으로 묻는 재산유형(불용품 제외).
REAL_ESTATE_TYPES = tuple(t for t in PropertyType if t is not PropertyType.UNUSED_GOODS)


@dataclass(frozen=True)
class OnbidItem:
    """공매 물건 한 건(``getRlstCltrList2`` 행). 금액은 원, 면적은 ㎡."""

    cltr_mng_no: str  #: 물건관리번호
    pbct_cdtn_no: str  #: 공매조건번호(상세 조회에 함께 쓴다)
    onbid_cltr_no: str  #: 온비드 물건번호
    name: str  #: 물건명
    sido: str  #: 소재지 시·도(짧은 이름으로 맞출 수 있으면 맞춘다)
    sigungu: str
    eupmyeondong: str
    property_type: str  #: 재산유형명(압류재산 …)
    disposal: str  #: 처분방식(매각·임대)
    usage: str  #: 용도(대>중>소분류를 " > "로 이은 것)
    appraised_won: int | None  #: 감정평가금액
    min_bid_won: int | None  #: 최저입찰가. "비공개"면 None
    min_bid_text: str  #: 최저입찰가 원문 표기
    min_bid_ratio: float | None  #: 감정가 대비 최저입찰가 비율(%)
    bid_start: datetime | None
    bid_end: datetime | None
    land_m2: float | None
    building_m2: float | None
    failed_count: int | None  #: 유찰 횟수
    status: str  #: 입찰 진행 상태(입찰진행중, 낙찰, 유찰 …)
    organization: str  #: 집행기관
    thumbnail_url: str
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def location(self) -> str:
        return " ".join(part for part in (self.sido, self.sigungu, self.eupmyeondong) if part)


@dataclass(frozen=True)
class OnbidItemDetail:
    """공매 물건 상세(``getRlstDtlInf2``). 자주 쓰는 칸만 정리하고 나머지는 ``raw``에 둔다."""

    item: OnbidItem
    address: str  #: 지번 전체주소
    road_address: str  #: 도로명 전체주소
    surroundings: str  #: 위치 및 부근현황
    current_use: str  #: 이용현황
    conditions: str  #: 부대조건
    photo_urls: list[str]
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True)
class OnbidBidResult:
    """입찰 결과 한 건(``getCltrBidRsltList2`` 행)."""

    item: OnbidItem
    opened_at: datetime | None  #: 개찰 일시
    winning_bid_won: int | None  #: 낙찰가
    winning_ratio: float | None  #: 감정가 대비 낙찰가율(%)
    valid_bidders: int | None
    invalid_bidders: int | None
    raw: dict[str, Any] = field(repr=False, compare=False)
