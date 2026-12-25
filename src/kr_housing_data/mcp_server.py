"""MCP 서버 ``krhousing-mcp``: 라이브러리를 AI 도구에서 바로 쓰게 하는 얇은 층.

설치와 실행::

    pip install "kr-housing-data[mcp]"
    KR_HOUSING_SERVICE_KEY="발급받은 키" krhousing-mcp     # stdio

도구는 모두 읽기 전용이다. 결과는 라이브러리 자료형을 JSON으로 바꾼 것이고, 원래 응답 행(``raw``)은 뺀다.
서비스 키는 환경변수(``KR_HOUSING_SERVICE_KEY`` 또는 ``DATA_GO_KR_SERVICE_KEY``)로만 받는다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from typing import Any, TypeVar

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
except ImportError as exc:  # pragma: no cover
    raise ImportError('MCP 서버를 쓰려면 설치가 필요합니다: pip install "kr-housing-data[mcp]"') from exc

from . import __version__
from ._clock import today_kst
from ._output import plain
from .applyhome import ApplyhomeClient, NoticeKind, month_range
from .cache import MemoryCache
from .conditions import NoticeFit, filter_notices, matches_place
from .errors import KrHousingError, ServiceKeyError
from .export import to_records
from .lh import LhClient, NoticeType
from .onbid import OnbidClient
from .schedule import EVENT_KINDS, ScheduleEvent, events_of, receiving_on
from .score import (
    ANNOUNCE_LOOKBACK_DAYS,
    MAX_RECENT_MONTHS,
    calculate_score,
    compare_with_winners,
    match_recent_notices,
    months_between,
    summarize_by_notice,
    summarize_by_region,
)
from .score import homeless_months as count_homeless_months
from .seen import item_key

T = TypeVar("T")

KEY_STEPS = (
    "https://www.data.go.kr 에서 회원가입 후 쓸 서비스마다 "
    "'활용신청'을 하고(청약홈 15098547·15098905·15110812, LH 15058530·15057999, "
    "온비드 15157207·15157247·15157252), 받은 키를 MCP 설정의 환경변수 KR_HOUSING_SERVICE_KEY에 넣어 주세요. "
    "(Request access at data.go.kr and set KR_HOUSING_SERVICE_KEY in the MCP config.)"
)
KEY_HELP = f"공공데이터포털 서비스 키가 없습니다. (No data.go.kr service key.) {KEY_STEPS}"
INSTRUCTIONS = (
    "한국 공공 주택 데이터 조회 도구입니다. 청약홈(분양 공고·경쟁률·당첨 가점), LH(분양·임대 공고), "
    "온비드(부동산 공매 물건·입찰 결과)를 다룹니다. 금액은 원, 면적은 ㎡, 날짜는 YYYY-MM-DD, 월은 YYYY-MM입니다. "
    '시·도는 서울·경기 같은 짧은 이름이며, 광주·전남은 "광주·전남" 하나로 묶여 나옵니다. '
    "청약 공고를 찾은 뒤 house_manage_no로 주택형·경쟁률·당첨 가점을 더 물어볼 수 있습니다. "
    "앞으로의 접수일·마감일·당첨자 발표일과 지금 접수 중인 공고는 get_upcoming_schedule로 찾습니다. "
    "APT는 특별공급·1순위·2순위의 접수일이 서로 다르니(stages), 사용자에게 해당하는 날짜를 골라 알려 주세요. "
    "calculate_cheongyak_score로 사용자의 청약 가점을 계산하고 공고의 과거 당첨 가점과 비교할 수 있습니다. "
    "find_notices_for_score는 그 가점이 최근 어느 지역, 어느 단지의 최저 당첨 가점에 닿았는지 찾습니다."
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
DEFAULT_LIMIT = 100
#: 일정을 미리 볼 수 있는 최대 날수. LH 상시모집은 마감이 1년 뒤이기도 하다.
MAX_SCHEDULE_DAYS = 365
#: 일정 도구가 돌려주는 칸. 여러 공고를 한꺼번에 주므로 일정과 조건을 확인하는 데 쓰는 것만 둔다.
SCHEDULE_FIELDS = (
    *("house_manage_no", "pan_id", "name", "kind", "house_secd_name", "type_name", "detail_type_name"),
    *("region", "address", "total_units", "status", "posted_on", "closes_on", "reception_start", "reception_end"),
    *("stages", "winners_announced_on", "notice_url", "detail_url"),
)
HOUSE_TYPE_FIELDS = ("house_type", "exclusive_area_m2", "top_price_won", "general_units", "special_units")


def _period(month: str | None, start: str | None, end: str | None) -> tuple[date, date]:
    if month:
        return month_range(month)
    if start:
        return date.fromisoformat(start), date.fromisoformat(end) if end else today_kst()
    raise ValueError("month(YYYY-MM) 또는 start(YYYY-MM-DD)를 주세요.")


def _result(items: Iterable[Any], limit: int | None = None, *, partial: bool = False) -> dict[str, Any]:
    """``partial``: 클라이언트가 이미 ``limit + 1``건까지만 받아 온 경우. 그때 잘렸으면 전체 건수를 모르므로 None."""
    return _page(plain(to_records(list(items))), limit, partial=partial)


def _page(records: list[dict[str, Any]], limit: int | None, *, partial: bool = False) -> dict[str, Any]:
    total: int | None = len(records)
    if limit is not None:
        records = records[: max(limit, 0)]
    truncated = total is not None and len(records) < total
    if partial and truncated:
        total = None
    return {"count": len(records), "total": total, "truncated": truncated, "items": records}


def _notice_record(fit: NoticeFit, *, by_house_type: bool) -> dict[str, Any]:
    """공고 한 건. 면적·분양가 조건이 있었으면 맞는 주택형을 ``house_types``에 넣는다."""
    record = to_records([fit.notice])[0]
    if by_house_type:
        record["house_types"] = [{name: getattr(t, name) for name in HOUSE_TYPE_FIELDS} for t in fit.house_types]
    return record


def _receiving(notice: Any, today: date) -> bool:
    """오늘 접수를 받는지. LH 목록에는 접수 시작일이 없어 상태(접수중)로 본다."""
    return notice.status == "접수중" if hasattr(notice, "pan_id") else receiving_on(notice, today)


def _upcoming(notices: Iterable[Any], *, today: date, days: int, event: str | None) -> dict[str, list[ScheduleEvent]]:
    """``{공고 키: 기간 안의 일정들}``.

    ``event``가 없으면 오늘 접수 중인데 마감이 기간 밖인 공고도 다음 일정과 함께 넣는다.
    """
    last = today + timedelta(days=days)
    found: dict[str, list[ScheduleEvent]] = {}
    for notice in notices:
        ahead = [e for e in events_of(notice) if e.on >= today]
        due = [e for e in ahead if e.on <= last and (not event or event in e.kinds)]
        if not due and not event and _receiving(notice, today):
            due = ahead[:1]
        if due:
            found[item_key(notice)] = due
    return found


def _schedule_sources(source: str | None, *, cheongyak_only: bool, lh_only: bool) -> list[str]:
    """일정을 볼 곳. 한쪽 공고에만 있는 조건을 주면 그쪽만 보고, 고른 곳과 맞지 않으면 오류로 알린다."""
    if source:
        if source not in ("cheongyak", "lh"):
            raise ValueError('source는 "cheongyak"(청약홈) 또는 "lh"입니다.')
        if source == "lh" and cheongyak_only:
            raise ValueError("kind, min_area, max_area, max_price는 청약홈 공고에만 쓸 수 있습니다.")
        if source == "cheongyak" and lh_only:
            raise ValueError("lh_type은 LH 공고에만 쓸 수 있습니다.")
        return [source]
    if cheongyak_only != lh_only:
        return ["cheongyak" if cheongyak_only else "lh"]
    return ["cheongyak", "lh"]


def build_server(
    *,
    applyhome: Callable[[], ApplyhomeClient] | None = None,
    lh: Callable[[], LhClient] | None = None,
    onbid: Callable[[], OnbidClient] | None = None,
) -> MCPServer:
    """MCP 서버를 만든다. 테스트에서는 클라이언트를 만드는 함수를 바꿔 넣는다."""
    cache = MemoryCache(ttl=600)

    def call(factory: Callable[[], Any] | None, cls: type, work: Callable[[Any], Iterable[T]]) -> list[T]:
        """클라이언트를 열어 ``work``를 돌리고, 오류는 AI가 읽을 수 있는 문구(ToolError)로 바꾼다."""
        try:
            client = factory() if factory else cls(cache=cache)
        except ServiceKeyError:
            raise ToolError(KEY_HELP) from None
        try:
            with client:
                return list(work(client))
        except ServiceKeyError as exc:
            raise ToolError(f"{exc} 키를 새로 받는 방법: {KEY_STEPS}") from None
        except (KrHousingError, ValueError) as exc:
            raise ToolError(str(exc)) from None

    def use(
        factory: Callable[[], Any] | None,
        cls: type,
        work: Callable[[Any], Iterable[Any]],
        limit: int | None = None,
        *,
        partial: bool = False,
    ) -> dict[str, Any]:
        return _result(call(factory, cls, work), limit, partial=partial)

    server = MCPServer(name="kr-housing-data", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    def search_cheongyak(
        month: str,
        region: str | None = None,
        kind: str | None = None,
        by: str = "announced",
        places: list[str] | None = None,
        min_area: float | None = None,
        max_area: float | None = None,
        max_price: int | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        """청약홈 분양 공고를 찾습니다. 앞으로의 접수 일정은 get_upcoming_schedule이 더 알맞습니다.

        month: 조회할 달(YYYY-MM). region: 시·도(서울, 경기 …). kind: apt(APT), remainder(무순위·잔여세대),
        officetel(오피스텔·도시형), rental(공공지원 민간임대), optional(임의공급) 중 하나, 비우면 전체.
        by: announced(모집공고일이 그 달) 또는 reception(접수 기간이 그 달과 겹침).
        places: 주소나 이름에서 찾을 구·동 이름 목록(예: ["강남구", "송파구"]). 하나라도 맞으면 나옵니다.
        min_area, max_area: 전용면적(㎡). max_area 84는 84.99㎡까지 포함합니다.
        max_price: 분양 최고가 상한(원). 15억 원이면 1500000000.
        면적이나 분양가 조건을 주면 맞는 주택형을 공고마다 house_types에 넣습니다. 비어 있으면 주택형 자료가 없어
        조건을 확인하지 못한 공고입니다.
        결과의 stages는 특별공급·1순위·2순위의 접수 기간이고, reception_end는 2순위까지 모두 끝나는 날입니다.
        """
        by_house_type = any(v is not None for v in (min_area, max_area, max_price))

        def work(client: ApplyhomeClient) -> list[NoticeFit]:
            found = client.notices(month=month, region=region, kinds=[NoticeKind.parse(kind)] if kind else None, by=by)
            return filter_notices(
                client, found, places=places or [], min_area=min_area, max_area=max_area, max_price=max_price
            )

        fits = call(applyhome, ApplyhomeClient, work)
        return _page(plain([_notice_record(fit, by_house_type=by_house_type) for fit in fits]), limit)

    @server.tool(annotations=READ_ONLY)
    def get_upcoming_schedule(
        days: int = 7,
        region: str | None = None,
        event: str | None = None,
        source: str | None = None,
        kind: str | None = None,
        lh_type: str | None = None,
        places: list[str] | None = None,
        min_area: float | None = None,
        max_area: float | None = None,
        max_price: int | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """오늘(한국 날짜)부터 며칠 안에 접수일·마감일·당첨자 발표일이 있는 청약홈과 LH 공고를 찾습니다.

        "이번 주에 마감하는 곳", "지금 넣을 수 있는 아파트"처럼 앞으로의 일정을 물을 때 씁니다.
        days: 오늘부터 며칠 뒤까지(0~365). 지금 접수 중인 곳만 찾을 때는 0.
        region: 시·도(서울, 경기 …). 구·동 이름은 places에 넣습니다.
        event: start(접수를 시작하는 날), end(접수를 마감하는 날), winners(당첨자 발표) 중 하나, 비우면 전부.
        하루만 받는 접수일은 start와 end 둘 다에 나옵니다.
        source: cheongyak(청약홈) 또는 lh, 비우면 둘 다. kind: 청약홈 공고 유형(search_cheongyak과 같음).
        lh_type: 토지, 분양, 임대, 주거복지, 상가, 신혼희망타운. 비우면 토지·상가를 뺀 주택 공고만 봅니다.
        places, min_area, max_area, max_price: search_cheongyak과 같은 조건. kind와 면적·분양가 조건은 청약홈에만 있어,
        source를 비우고 그 조건을 주면 청약홈만 봅니다.

        items는 공고마다 한 건이고 가까운 일정부터입니다. events는 그 공고의 일정(date, days_left, label)입니다.
        APT는 특별공급·1순위·2순위 접수일이 다르니 label과 stages를 보고 사용자에게 맞는 날짜를 알려 주세요.
        receiving_today는 오늘 접수를 받는 공고인지입니다. event를 비우면 그런 공고는 마감이 멀어도 나옵니다.
        LH 목록에는 주소와 접수 시작일이 없어, LH는 접수 마감일만 나오고 places는 공고 제목에서만 찾습니다.
        LH의 region이 "서울 외"나 "전국"이면 여러 시·도에서 함께 모집하는 공고입니다.
        truncated가 true면 먼 일정이 잘린 것이니, 조건을 좁히거나 limit을 늘려 다시 찾아 주세요.
        errors에 내용이 있으면 그 기관은 조회하지 못한 것이니, 결과가 전부가 아니라고 알려 주세요.
        하루 중 접수 시간은 자료에 없고 정정 공고로 날짜가 바뀔 수 있으니, 접수 전에 모집공고문을 확인하게 해 주세요.
        """
        today = today_kst()
        by_house_type = any(v is not None for v in (min_area, max_area, max_price))
        try:
            if not 0 <= days <= MAX_SCHEDULE_DAYS:
                raise ValueError(f"days는 0~{MAX_SCHEDULE_DAYS}입니다.")
            if event and event not in EVENT_KINDS:
                raise ValueError(f"event는 {', '.join(EVENT_KINDS)} 중 하나입니다.")
            sources = _schedule_sources(source, cheongyak_only=bool(kind) or by_house_type, lh_only=bool(lh_type))
        except ValueError as exc:
            raise ToolError(str(exc)) from None

        def row(source: str, notice: Any, record: dict[str, Any], events: list[ScheduleEvent]) -> dict[str, Any]:
            return {
                "source": source,
                "receiving_today": _receiving(notice, today),
                "events": [{"date": e.on, "days_left": (e.on - today).days, "label": e.label} for e in events],
                **{name: record[name] for name in SCHEDULE_FIELDS if name in record},
            }

        def from_applyhome(client: ApplyhomeClient) -> list[dict[str, Any]]:
            found = client.notices(
                start=today - timedelta(days=ANNOUNCE_LOOKBACK_DAYS),
                end=today + timedelta(days=days),
                kinds=[NoticeKind.parse(kind)] if kind else None,
                region=region,
            )
            events = _upcoming(found, today=today, days=days, event=event)
            fits = filter_notices(
                client,
                [n for n in found if item_key(n) in events],
                places=places or [],
                min_area=min_area,
                max_area=max_area,
                max_price=max_price,
            )
            rows = []
            for fit in fits:
                record = _notice_record(fit, by_house_type=by_house_type)
                item = row("cheongyak", fit.notice, record, events[item_key(fit.notice)])
                if by_house_type:
                    item["house_types"] = record["house_types"]
                rows.append(item)
            return rows

        def from_lh(client: LhClient) -> list[dict[str, Any]]:
            found = client.open_notices(types=[NoticeType.parse(lh_type)] if lh_type else None, region=region)
            if not lh_type:
                found = [n for n in found if n.type not in (NoticeType.LAND, NoticeType.COMMERCIAL)]
            found = [n for n in found if matches_place(n, places or [])]
            events = _upcoming(found, today=today, days=days, event=event)
            return [row("lh", n, to_records([n])[0], events[item_key(n)]) for n in found if item_key(n) in events]

        items: list[dict[str, Any]] = []
        failed: dict[str, str] = {}
        for name in sources:
            try:
                if name == "cheongyak":
                    items += call(applyhome, ApplyhomeClient, from_applyhome)
                else:
                    items += call(lh, LhClient, from_lh)
            except ToolError as exc:
                failed["청약홈" if name == "cheongyak" else "LH"] = str(exc)
        errors = [f"{label}: {reason}" for label, reason in failed.items()]
        if len(failed) == len(sources):
            # 키가 없을 때처럼 까닭이 같으면 한 번만 적는다.
            raise ToolError(" / ".join(errors) if len(set(failed.values())) > 1 else next(iter(failed.values())))
        items.sort(key=lambda item: item["events"][0]["date"])
        return {
            "today": today.isoformat(),
            "until": (today + timedelta(days=days)).isoformat(),
            "errors": errors,
            **_page(plain(items), limit),
        }

    @server.tool(annotations=READ_ONLY)
    def get_house_types(house_manage_no: str, kind: str | None = None) -> dict[str, Any]:
        """청약 공고 한 건의 주택형별 공급 세대수, 전용·공급면적(㎡), 분양 최고가(원)를 돌려줍니다.

        house_manage_no는 search_cheongyak 결과의 값입니다.
        """
        return use(applyhome, ApplyhomeClient, lambda c: c.house_types(house_manage_no, kind))

    @server.tool(annotations=READ_ONLY)
    def get_competition(house_manage_no: str, kind: str = "apt", cancel_resupply: bool = False) -> dict[str, Any]:
        """청약 공고의 주택형·순위·거주지역별 경쟁률. 접수 전이면 빈 목록입니다.

        kind: apt, remainder, officetel, rental, optional. cancel_resupply: 계약취소 재공급 공고면 true.
        """
        return use(
            applyhome, ApplyhomeClient, lambda c: c.competition(house_manage_no, kind, cancel_resupply=cancel_resupply)
        )

    @server.tool(annotations=READ_ONLY)
    def get_special_supply(house_manage_no: str) -> dict[str, Any]:
        """APT 공고의 특별공급 유형별(다자녀·신혼부부·생애최초·청년·노부모·신생아·기관추천) 신청 건수."""
        return use(applyhome, ApplyhomeClient, lambda c: c.special_supply_status(house_manage_no))

    @server.tool(annotations=READ_ONLY)
    def get_winners(house_manage_no: str, residence: str | None = None) -> dict[str, Any]:
        """APT 공고의 주택형별 당첨 가점(최저·최고·평균). 당첨자 발표 전이면 빈 목록입니다.

        residence: 해당지역, 기타경기, 기타지역 중 하나(비우면 전체).
        """
        return use(applyhome, ApplyhomeClient, lambda c: c.winning_scores(house_manage_no, residence=residence))

    @server.tool(annotations=READ_ONLY)
    def get_winner_stats(start_month: str, end_month: str | None = None, region: str | None = None) -> dict[str, Any]:
        """월별·지역별 가점제 당첨자 가점 통계(평균·중위·최고·최저). 월은 YYYY-MM.

        end_month를 비우면 start_month 이후 전부입니다. region은 시·도(서울, 경기 …).
        """
        return use(
            applyhome,
            ApplyhomeClient,
            lambda c: c.score_stats(start_month=start_month, end_month=end_month, region=region),
        )

    @server.tool(annotations=READ_ONLY)
    def calculate_cheongyak_score(
        dependents: int,
        account_months: int | None = None,
        account_since: str | None = None,
        homeless_months: int | None = None,
        birth_date: str | None = None,
        married_on: str | None = None,
        homeless_since: str | None = None,
        spouse_account_months: int | None = None,
        spouse_account_since: str | None = None,
        on: str | None = None,
        house_manage_no: str | None = None,
        residence: str | None = None,
    ) -> dict[str, Any]:
        """민영주택 청약 가점(84점 만점)을 계산하고, house_manage_no를 주면 그 공고의 주택형별 당첨 가점과 비교합니다.

        dependents: 부양가족 수(본인 제외). 청약통장은 account_months(개월) 또는 account_since(최초 가입일) 중 하나.
        무주택기간은 homeless_months(개월) 또는 birth_date(생년월일)로 줍니다. birth_date를 주면 30세가 된 날
        (30세 전에 혼인했으면 married_on 혼인신고일)부터 세고, 주택을 가졌던 적이 있으면 homeless_since(마지막으로
        무주택자가 된 날)부터 셉니다. 배우자 통장은 spouse_account_months 또는 spouse_account_since(50%를 최대 3점으로
        더함). on: 기준일(입주자모집공고일, 비우면 오늘). 날짜는 YYYY-MM-DD.
        house_manage_no: 비교할 청약 공고. residence: 해당지역, 기타경기, 기타지역 중 하나.
        결과는 참고용입니다. 주택을 가진 세대는 가점제 대상이 아니며, 부양가족 인정 요건 등은
        모집공고문으로 확인해야 합니다.
        """
        try:
            base = date.fromisoformat(on) if on else today_kst()

            def months(count: int | None, since: str | None, name: str) -> int | None:
                if count is not None and since is not None:
                    raise ValueError(f"{name}_months와 {name}_since 중 하나만 주세요.")
                return months_between(date.fromisoformat(since), base) if since is not None else count

            own = months(account_months, account_since, "account")
            if own is None:
                raise ValueError("account_months 또는 account_since를 주세요.")
            if homeless_months is not None and birth_date is not None:
                raise ValueError("homeless_months와 birth_date 중 하나만 주세요.")
            if birth_date is not None:
                homeless = count_homeless_months(
                    birth=date.fromisoformat(birth_date),
                    on=base,
                    married_on=date.fromisoformat(married_on) if married_on else None,
                    homeless_since=date.fromisoformat(homeless_since) if homeless_since else None,
                )
            elif homeless_months is not None:
                homeless = homeless_months
            else:
                raise ValueError("homeless_months 또는 birth_date를 주세요.")
            result = calculate_score(
                dependents=dependents,
                account_months=own,
                homeless_months=homeless,
                spouse_account_months=months(spouse_account_months, spouse_account_since, "spouse_account") or 0,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        answer: dict[str, Any] = {"score": plain(result), "max_score": 84}
        if house_manage_no:
            answer["comparison"] = use(
                applyhome,
                ApplyhomeClient,
                lambda c: compare_with_winners(result, c.winning_scores(house_manage_no, residence=residence)),
            )
        return answer

    @server.tool(annotations=READ_ONLY)
    def find_notices_for_score(
        score: int,
        months: int = 3,
        region: str | None = None,
        residence: str | None = None,
        include_unreachable: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        """청약 가점으로 최근 어느 지역, 어느 단지의 최저 당첨 가점에 닿았는지 찾습니다.

        score: 가점(0~84). 모르면 calculate_cheongyak_score로 먼저 계산합니다. months: 최근 몇 개월 안에 당첨자를
        발표한 APT를 볼지(1~12, 더 길게는 볼 수 없으니 그렇게 알려 주세요).
        region: 시·도(비우면 전국). residence: 해당지역(그 지역 거주자), 기타경기,
        기타지역(다른 지역 거주자) 중 하나. 사용자가 사는 곳에 맞는 줄만 해당되니 함께 알려 주세요.
        regions는 시·도별 비교한 단지 수와 닿는 단지 수, items는 단지별 닿는 주택형 수와 거주지역별 최저 가점입니다.
        주택형별 점수는 get_winners(house_manage_no)로 봅니다. 최저 가점과 같으면 동점이라 통장 가입기간으로 갈립니다.
        지난 결과일 뿐 당첨을 보장하지 않으며, 추첨제 물량은 포함하지 않습니다.
        """
        regions: list[Any] = []

        def work(client: ApplyhomeClient) -> list[Any]:
            matches = match_recent_notices(client, score, months=months, region=region, residence=residence)
            regions.extend(summarize_by_region(matches))
            return [s for s in summarize_by_notice(matches) if include_unreachable or s.reachable_types]

        result = use(applyhome, ApplyhomeClient, work, limit)
        return {
            "score": score,
            "months": months,
            "max_months": MAX_RECENT_MONTHS,
            "regions": plain(regions),
            **result,
        }

    @server.tool(annotations=READ_ONLY)
    def search_lh_notices(
        month: str | None = None,
        start: str | None = None,
        end: str | None = None,
        notice_type: str | None = None,
        region: str | None = None,
        status: str | None = None,
        limit: int = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        """LH 분양·임대 공고를 게시일로 찾습니다.

        month(YYYY-MM) 또는 start·end(YYYY-MM-DD, end를 비우면 오늘). region: 시·도(서울, 경기 …).
        notice_type: 토지, 분양, 임대, 주거복지, 상가, 신혼희망타운.
        status: 공고중, 접수중, 접수마감, 정정공고중.
        """

        def work(client: LhClient) -> list[Any]:
            first, last = _period(month, start, end)
            types = [NoticeType.parse(notice_type)] if notice_type else None
            return client.notices(first, last, types=types, region=region, status=status)

        return use(lh, LhClient, work, limit)

    @server.tool(annotations=READ_ONLY)
    def search_onbid(
        region: str | None = None,
        month: str | None = None,
        sigungu: str | None = None,
        property_type: str | None = None,
        usage: str | None = None,
        usage_detail: str | None = None,
        max_price: int | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """온비드 부동산 공매 물건을 찾습니다.

        region: 시·도. month: 입찰 기간이 걸친 달(YYYY-MM). property_type: 압류재산, 국유재산 등.
        usage: 용도(주거용건물, 토지, 상가용및업무용건물 …). usage_detail: 세부 용도(아파트, 다세대주택,
        근린생활시설 …). max_price: 최저입찰가 상한(원). sigungu: 시·군·구(예: 강남구).
        온비드는 광주·전남을 한 지역으로 다뤄서, 광주나 전남으로 찾으면 두 지역 물건이 함께 나옵니다.
        """

        def work(client: OnbidClient) -> list[Any]:
            bid_start, bid_end = month_range(month) if month else (None, None)
            return client.items(
                region=region,
                sigungu=sigungu,
                property_types=[property_type] if property_type else None,
                bid_start=bid_start,
                bid_end=bid_end,
                usage=usage,
                usage_detail=usage_detail,
                max_price=max_price,
                limit=max(limit, 0) + 1,  # 한 건 더 받아 잘렸는지(truncated) 알 수 있게 한다
            )

        return use(onbid, OnbidClient, work, limit, partial=True)

    @server.tool(annotations=READ_ONLY)
    def get_onbid_item(cltr_mng_no: str, pbct_cdtn_no: str | None = None) -> dict[str, Any]:
        """온비드 물건 한 건의 상세(주소, 이용현황, 부대조건, 사진 주소).

        cltr_mng_no·pbct_cdtn_no는 search_onbid 결과의 같은 이름 값입니다.
        """

        def work(client: OnbidClient) -> list[Any]:
            detail = client.detail(cltr_mng_no, pbct_cdtn_no)
            return [detail] if detail else []

        return use(onbid, OnbidClient, work)

    @server.tool(annotations=READ_ONLY)
    def get_onbid_results(month: str, region: str | None = None, limit: int = 50) -> dict[str, Any]:
        """개찰일이 그 달(YYYY-MM)인 부동산 공매 입찰 결과(낙찰가, 감정가 대비 낙찰가율, 유효 입찰자 수)."""

        def work(client: OnbidClient) -> list[Any]:
            first, last = month_range(month)
            return client.bid_results(first, last, region=region, limit=max(limit, 0) + 1)

        return use(onbid, OnbidClient, work, limit, partial=True)

    return server


def main() -> None:
    """``krhousing-mcp``: stdio로 MCP 서버를 띄운다."""
    server = build_server()
    # MCP SDK가 로그를 INFO로 켠다. httpx의 요청 한 줄 로그는 필요 없고(키는 _http에서 가린다), 소음만 늘린다.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    server.run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
