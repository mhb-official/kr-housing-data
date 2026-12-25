"""LH 분양·임대 공고 자료형."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any


class NoticeType(str, Enum):
    """LH 공고유형(``UPP_AIS_TP_CD``)."""

    LAND = "01"  #: 토지
    SALE = "05"  #: 분양주택
    RENTAL = "06"  #: 임대주택
    WELFARE = "13"  #: 주거복지
    COMMERCIAL = "22"  #: 상가
    NEWLYWED = "39"  #: 신혼희망타운

    @classmethod
    def parse(cls, value: NoticeType | str) -> NoticeType:
        if isinstance(value, NoticeType):
            return value
        raw = str(value).strip().lower()
        for item in cls:
            if raw in {item.value, item.name.lower(), *_TYPE_ALIASES[item]}:
                return item
        raise ValueError(f"알 수 없는 LH 공고유형: {value!r}")


_TYPE_ALIASES: dict[NoticeType, tuple[str, ...]] = {
    NoticeType.LAND: ("토지",),
    NoticeType.SALE: ("분양", "분양주택"),
    NoticeType.RENTAL: ("임대", "임대주택"),
    NoticeType.WELFARE: ("주거복지",),
    NoticeType.COMMERCIAL: ("상가",),
    NoticeType.NEWLYWED: ("신혼희망타운", "신혼희망"),
}


#: 아직 접수가 끝나지 않은 상태
OPEN_STATUSES = ("공고중", "정정공고중", "접수중")


@dataclass(frozen=True)
class LhNotice:
    """LH 공고 한 건(``lhLeaseNoticeInfo1`` 목록 행)."""

    pan_id: str  #: 공고 아이디
    name: str  #: 공고명
    type: NoticeType | None
    type_name: str  #: 공고유형명
    detail_type_code: str  #: 세부유형 코드(``AIS_TP_CD``)
    detail_type_name: str  #: 세부유형명(국민임대, 행복주택 …)
    region: (
        str  #: 지역명(시·도 짧은 이름으로 맞춘다. LH가 묶어 둔 광주·전남은 ``"광주·전남"``, 여러 시·도면 ``"서울 외"``)
    )
    status: str  #: 공고중·접수중·접수마감·정정공고중 …
    posted_on: date | None  #: 공고 게시일
    closes_on: date | None  #: 공고 마감일
    announced_on: date | None  #: 모집공고일(토지·상가는 없음)
    detail_url: str
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES


@dataclass(frozen=True)
class LhAttachment:
    name: str
    kind: str  #: 공고문(PDF), 정정공고문(PDF) …
    url: str
    file_id: str


@dataclass(frozen=True)
class LhNoticeDetail:
    """공고 상세(``getLeaseNoticeDtlInfo1``). 첨부 파일과 청약 접수 기간만 정리하고 나머지는 ``raw``에 둔다."""

    pan_id: str
    attachments: list[LhAttachment]
    reception_start: date | None
    reception_end: date | None
    raw: dict[str, Any] = field(repr=False, compare=False)

    def notice_pdf(self) -> LhAttachment | None:
        """모집공고문 PDF 하나(정정공고문보다 원 공고문, 이름에 "공고"가 든 것 우선)."""
        pdfs = [a for a in self.attachments if a.name.lower().endswith(".pdf")]
        if not pdfs:
            return None
        return min(
            pdfs,
            key=lambda a: (
                "공고문" not in a.kind or "공고" not in a.name,
                "공고" not in a.name,
                "공고문" not in a.kind,
            ),
        )
