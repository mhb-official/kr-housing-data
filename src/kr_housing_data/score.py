"""청약 가점 계산과 과거 당첨 가점 비교.

민영주택 가점제 점수(84점 만점)를 「주택공급에 관한 규칙」 별표 1(가점제 적용기준, 2024. 12. 18. 개정)에 따라 계산한다.

- 무주택기간 32점: 1년 미만 2점, 1년마다 2점씩 올라 15년 이상 32점
- 부양가족 수 35점: 0명 5점, 1명마다 5점씩 올라 6명 이상 35점
- 주택청약종합저축 가입기간 17점: 6개월 미만 1점, 6개월~1년 2점, 1년 이상은 (햇수 + 2)점, 15년 이상 17점.
  배우자가 가입했으면 배우자 가입기간의 50%를 같은 표로 점수화해(최대 3점) 더할 수 있다. 합은 17점을 넘지 않는다.

무주택기간은 신청자가 30세가 된 날부터 센다. 30세 전에 혼인했으면 혼인신고일부터, 주택을 가졌던 적이 있으면
마지막으로 무주택자가 된 날부터 센다. 아직 시작되지 않았으면(30세 전이고 미혼) 0점으로 계산한다.

여기서 나온 점수는 참고용이다. 부양가족 인정(직계존속 3년 이상 같은 세대 등), 미성년 기간 가입기간 인정 한도,
주택 소유 판단 예외는 계산하지 않으니, 실제 신청 전에는 청약홈과 입주자모집공고문으로 확인해야 한다.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from ._clock import today_kst
from .applyhome import ApplyhomeClient, NoticeKind
from .applyhome.models import WinningScore

MAX_HOMELESS = 32
MAX_DEPENDENTS = 35
MAX_ACCOUNT = 17
MAX_SPOUSE_BONUS = 3
MAX_TOTAL = MAX_HOMELESS + MAX_DEPENDENTS + MAX_ACCOUNT  # 84


def months_between(start: date, end: date) -> int:
    """``start``부터 ``end``까지 꽉 찬 개월 수. ``end``가 앞이면 0."""
    if end < start:
        return 0
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return max(months, 0)


def _thirtieth_birthday(birth: date) -> date:
    try:
        return birth.replace(year=birth.year + 30)
    except ValueError:  # 2월 29일생: 평년에는 3월 1일에 30세가 된다
        return date(birth.year + 30, 3, 1)


def homeless_months(
    *,
    birth: date,
    on: date,
    married_on: date | None = None,
    homeless_since: date | None = None,
) -> int | None:
    """무주택기간(개월). 아직 시작되지 않았으면(30세 전이고 미혼) ``None``.

    :param birth: 신청자 생년월일
    :param on: 기준일(입주자모집공고일)
    :param married_on: 혼인신고일. 30세 전에 혼인했으면 이날부터 센다.
    :param homeless_since: 신청자나 배우자가 주택을 가졌던 적이 있으면, 마지막으로 무주택자가 된 날
    """
    start = _thirtieth_birthday(birth)
    if married_on is not None and married_on < start:
        start = married_on
    if homeless_since is not None and homeless_since > start:
        start = homeless_since
    if on < start:
        return None
    return months_between(start, on)


def homeless_points(months: int | None) -> int:
    """무주택기간 점수(2~32). ``None``(무주택기간이 아직 시작되지 않음)은 0점."""
    if months is None:
        return 0
    if months < 0:
        raise ValueError("무주택기간은 0개월 이상이어야 합니다.")
    return min(2 + 2 * (months // 12), MAX_HOMELESS)


def dependents_points(count: int) -> int:
    """부양가족 수 점수(5~35). 본인은 세지 않는다."""
    if count < 0:
        raise ValueError("부양가족 수는 0명 이상이어야 합니다.")
    return min(5 + 5 * count, MAX_DEPENDENTS)


def account_points(months: float) -> int:
    """주택청약종합저축 가입기간 점수(1~17)."""
    if months < 0:
        raise ValueError("가입기간은 0개월 이상이어야 합니다.")
    if months < 6:
        return 1
    if months < 12:
        return 2
    return min(int(months // 12) + 2, MAX_ACCOUNT)


@dataclass(frozen=True)
class CheongyakScore:
    """청약 가점 계산 결과."""

    homeless_months: int | None  #: 무주택기간(개월). None이면 아직 시작되지 않음
    dependents: int  #: 부양가족 수
    account_months: int  #: 본인 가입기간(개월)
    spouse_account_months: int  #: 배우자 가입기간(개월). 0이면 가입하지 않음
    homeless_points: int  #: 무주택기간 점수(최대 32)
    dependents_points: int  #: 부양가족 점수(최대 35)
    account_points: int  #: 가입기간 점수(배우자 합산 포함, 최대 17)
    spouse_bonus: int  #: 가입기간 점수 중 배우자 몫(최대 3)
    total: int  #: 합계(최대 84)


def calculate_score(
    *,
    dependents: int,
    account_months: int,
    homeless_months: int | None,
    spouse_account_months: int = 0,
) -> CheongyakScore:
    """청약 가점을 계산한다.

    :param dependents: 부양가족 수(본인 제외)
    :param account_months: 본인 주택청약종합저축 가입기간(개월, 최초 가입일부터)
    :param homeless_months: 무주택기간(개월). 아직 시작되지 않았으면 ``None``.
        생년월일로 세려면 :func:`homeless_months`를 쓴다.
    :param spouse_account_months: 배우자 가입기간(개월). 가입하지 않았으면 0.
    """
    own = account_points(account_months)
    bonus = 0
    if spouse_account_months < 0:
        raise ValueError("배우자 가입기간은 0개월 이상이어야 합니다.")
    if spouse_account_months > 0:
        bonus = min(account_points(spouse_account_months / 2), MAX_SPOUSE_BONUS)
        bonus = min(bonus, MAX_ACCOUNT - own)
    homeless = homeless_points(homeless_months)
    family = dependents_points(dependents)
    account = own + bonus
    return CheongyakScore(
        homeless_months=homeless_months,
        dependents=dependents,
        account_months=account_months,
        spouse_account_months=spouse_account_months,
        homeless_points=homeless,
        dependents_points=family,
        account_points=account,
        spouse_bonus=bonus,
        total=homeless + family + account,
    )


@dataclass(frozen=True)
class ScoreComparison:
    """내 가점과 한 주택형의 과거 당첨 가점 비교."""

    house_type: str
    residence: str  #: 해당지역·기타경기·기타지역
    my_score: int
    lowest: float | None  #: 최저 당첨 가점
    average: float | None  #: 평균 당첨 가점
    highest: float | None  #: 최고 당첨 가점
    margin: float | None  #: 내 가점 - 최저 당첨 가점. 0 이상이면 최저 당첨 가점에 닿는다
    position: str  #: 최고 이상, 평균 이상, 최저 이상, 최저 미만, 자료 없음


def _position(score: int, row: WinningScore) -> str:
    if row.lowest is None:
        return "자료 없음"
    if row.highest is not None and score >= row.highest:
        return "최고 이상"
    if row.average is not None and score >= row.average:
        return "평균 이상"
    if score >= row.lowest:
        return "최저 이상"
    return "최저 미만"


def compare_with_winners(score: CheongyakScore | int, winners: Iterable[WinningScore]) -> list[ScoreComparison]:
    """내 가점을 주택형별 과거 당첨 가점(:meth:`ApplyhomeClient.winning_scores`)과 비교한다.

    동점이면 가입기간이 긴 사람이 당첨되고, 같은 공고라도 해당지역·기타지역에 따라 컷이 다르다.
    지난 공고의 결과일 뿐이어서 다음 공고의 당첨을 보장하지 않는다.
    """
    total = score.total if isinstance(score, CheongyakScore) else int(score)
    return [
        ScoreComparison(
            house_type=row.house_type,
            residence=row.residence,
            my_score=total,
            lowest=row.lowest,
            average=row.average,
            highest=row.highest,
            margin=None if row.lowest is None else round(total - row.lowest, 2),
            position=_position(total, row),
        )
        for row in winners
    ]


# ── 최근 공고와 비교 ─────────────────────────────────────────────────────────

#: 모집공고부터 당첨자 발표까지 걸리는 날을 넉넉히 잡은 값. 발표일로 고르려고 공고를 이만큼 앞서부터 찾는다.
ANNOUNCE_LOOKBACK_DAYS = 90
#: 한 번에 볼 수 있는 최대 기간. 당첨 가점은 시장에 따라 달라져 오래되면 참고가 안 되고, 받을 자료도 많아진다.
MAX_RECENT_MONTHS = 12


@dataclass(frozen=True)
class NoticeMatch:
    """최근 공고의 한 주택형·거주지역과 내 가점 비교."""

    region: str  #: 공급지역 시·도
    name: str  #: 주택명
    house_manage_no: str
    address: str
    winners_announced_on: date  #: 당첨자 발표일
    house_type: str
    residence: str  #: 해당지역(그 지역 거주자)·기타경기·기타지역(다른 지역 거주자)
    my_score: int
    lowest: float  #: 최저 당첨 가점
    average: float | None
    highest: float | None
    margin: float  #: 내 가점 - 최저 당첨 가점
    position: str
    reachable: bool  #: 내 가점이 최저 당첨 가점 이상인가(같으면 동점이라 가입기간으로 갈린다)
    notice_url: str


@dataclass(frozen=True)
class NoticeSummary:
    """단지 하나를 한 줄로 묶은 비교. 최저 가점은 그 단지 주택형 가운데 가장 낮은 값이다."""

    region: str
    name: str
    house_manage_no: str
    winners_announced_on: date
    house_types: int  #: 당첨 가점이 있는 주택형 수
    reachable_types: int  #: 그중 내 가점이 최저 당첨 가점에 닿는 주택형 수
    lowest_local: float | None  #: 해당지역(그 지역 거주자) 최저 가점
    lowest_gyeonggi: float | None  #: 기타경기 최저 가점
    lowest_other: float | None  #: 기타지역(다른 지역 거주자) 최저 가점
    notice_url: str


@dataclass(frozen=True)
class RegionMatch:
    """시·도별로 내 가점이 닿는 단지 수."""

    region: str
    notices: int  #: 당첨 가점이 있어 비교한 단지 수
    reachable: int  #: 그중 한 주택형이라도 최저 당첨 가점에 닿는 단지 수


def months_ago(day: date, months: int) -> date:
    """``months``개월 전 같은 날. 그 달에 없는 날이면 말일."""
    index = day.year * 12 + day.month - 1 - months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def match_recent_notices(
    client: ApplyhomeClient,
    score: CheongyakScore | int,
    *,
    months: int = 3,
    region: str | None = None,
    residence: str | None = None,
    until: date | None = None,
) -> list[NoticeMatch]:
    """최근 ``months``개월 안에 당첨자를 발표한 APT 공고와 내 가점을 비교한다.

    가점제 당첨자가 있는 주택형만 나온다. 최저 당첨 가점에 닿는 것이 앞에, 그 안에서는 최근 발표가 앞에 온다.

    :param months: 1~12. 넘으면 ``ValueError``.
    :param region: 공급지역 시·도. 비우면 전국.
    :param residence: ``"해당지역"``·``"기타경기"``·``"기타지역"``. 비우면 모두.
    :param until: 기간의 끝(기본 오늘)
    """
    total = score.total if isinstance(score, CheongyakScore) else int(score)
    if not 0 <= total <= MAX_TOTAL:
        raise ValueError(f"가점은 0~{MAX_TOTAL}점입니다.")
    if not 1 <= months <= MAX_RECENT_MONTHS:
        raise ValueError(
            f"기간은 1~{MAX_RECENT_MONTHS}개월까지 볼 수 있습니다(받은 값: {months}). "
            "더 오래된 당첨 가점은 지금과 차이가 커서 비교하지 않습니다."
        )
    end = until or today_kst()
    start = months_ago(end, months)
    notices = {
        n.house_manage_no: n
        for n in client.notices(
            start=start - timedelta(days=ANNOUNCE_LOOKBACK_DAYS), end=end, kinds=[NoticeKind.APT], region=region
        )
        if n.winners_announced_on and start <= n.winners_announced_on <= end
    }
    matches: list[NoticeMatch] = []
    for number, rows in client.winning_scores_many(notices, residence=residence).items():
        notice = notices[number]
        for row in compare_with_winners(total, rows):
            if row.lowest is None or row.margin is None or notice.winners_announced_on is None:
                continue
            matches.append(
                NoticeMatch(
                    region=notice.region,
                    name=notice.name,
                    house_manage_no=number,
                    address=notice.address,
                    winners_announced_on=notice.winners_announced_on,
                    house_type=row.house_type,
                    residence=row.residence,
                    my_score=total,
                    lowest=row.lowest,
                    average=row.average,
                    highest=row.highest,
                    margin=row.margin,
                    position=row.position,
                    reachable=row.margin >= 0,
                    notice_url=notice.notice_url,
                )
            )
    matches.sort(key=lambda m: (not m.reachable, -m.winners_announced_on.toordinal(), m.house_manage_no, m.house_type))
    return matches


def summarize_by_notice(matches: Iterable[NoticeMatch]) -> list[NoticeSummary]:
    """:func:`match_recent_notices` 결과를 단지마다 한 줄로 묶는다. 닿는 단지, 최근 발표 순."""
    groups: dict[str, list[NoticeMatch]] = {}
    for match in matches:
        groups.setdefault(match.house_manage_no, []).append(match)

    def lowest(rows: list[NoticeMatch], residence: str) -> float | None:
        return min((row.lowest for row in rows if row.residence == residence), default=None)

    summaries = [
        NoticeSummary(
            region=rows[0].region,
            name=rows[0].name,
            house_manage_no=number,
            winners_announced_on=rows[0].winners_announced_on,
            house_types=len({row.house_type for row in rows}),
            reachable_types=len({row.house_type for row in rows if row.reachable}),
            lowest_local=lowest(rows, "해당지역"),
            lowest_gyeonggi=lowest(rows, "기타경기"),
            lowest_other=lowest(rows, "기타지역"),
            notice_url=rows[0].notice_url,
        )
        for number, rows in groups.items()
    ]
    return sorted(
        summaries, key=lambda s: (not s.reachable_types, -s.winners_announced_on.toordinal(), s.house_manage_no)
    )


def summarize_by_region(matches: Iterable[NoticeMatch]) -> list[RegionMatch]:
    """:func:`match_recent_notices` 결과를 시·도별 단지 수로 묶는다. 닿는 단지가 많은 곳이 앞에 온다."""
    seen: dict[str, dict[str, bool]] = {}
    for match in matches:
        region = seen.setdefault(match.region, {})
        region[match.house_manage_no] = region.get(match.house_manage_no, False) or match.reachable
    rows = [RegionMatch(region, len(notices), sum(notices.values())) for region, notices in seen.items()]
    return sorted(rows, key=lambda r: (-r.reachable, -r.notices, r.region))
