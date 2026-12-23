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
from datetime import date
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
except ImportError as exc:  # pragma: no cover
    raise ImportError('MCP 서버를 쓰려면 설치가 필요합니다: pip install "kr-housing-data[mcp]"') from exc

from . import __version__
from ._output import plain
from .applyhome import ApplyhomeClient, NoticeKind, month_range
from .cache import MemoryCache
from .errors import KrHousingError, ServiceKeyError
from .export import to_records
from .lh import LhClient, NoticeType
from .onbid import OnbidClient
from .score import (
    MAX_RECENT_MONTHS,
    calculate_score,
    compare_with_winners,
    match_recent_notices,
    months_between,
    summarize_by_notice,
    summarize_by_region,
)
from .score import homeless_months as count_homeless_months

KEY_HELP = (
    "공공데이터포털 서비스 키가 없습니다. https://www.data.go.kr 에서 회원가입 후 쓸 서비스마다 "
    "'활용신청'을 하고(청약홈 15098547·15098905·15110812, LH 15058530·15057999, "
    "온비드 15157207·15157247·15157252), 받은 키를 MCP 설정의 환경변수 KR_HOUSING_SERVICE_KEY에 넣어 주세요. "
    "(No data.go.kr service key. Request access at data.go.kr and set KR_HOUSING_SERVICE_KEY in the MCP config.)"
)
INSTRUCTIONS = (
    "한국 공공 주택 데이터 조회 도구입니다. 청약홈(분양 공고·경쟁률·당첨 가점), LH(분양·임대 공고), "
    "온비드(부동산 공매 물건·입찰 결과)를 다룹니다. 금액은 원, 면적은 ㎡, 날짜는 YYYY-MM-DD, 월은 YYYY-MM입니다. "
    '시·도는 서울·경기 같은 짧은 이름이며, 광주·전남은 "광주·전남" 하나로 묶여 나옵니다. '
    "청약 공고를 찾은 뒤 house_manage_no로 주택형·경쟁률·당첨 가점을 더 물어볼 수 있습니다. "
    "calculate_cheongyak_score로 사용자의 청약 가점을 계산하고 공고의 과거 당첨 가점과 비교할 수 있습니다. "
    "find_notices_for_score는 그 가점이 최근 어느 지역, 어느 단지의 최저 당첨 가점에 닿았는지 찾습니다."
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
DEFAULT_LIMIT = 100


def _period(month: str | None, start: str | None, end: str | None) -> tuple[date, date]:
    if month:
        return month_range(month)
    if start:
        return date.fromisoformat(start), date.fromisoformat(end) if end else date.today()
    raise ValueError("month(YYYY-MM) 또는 start(YYYY-MM-DD)를 주세요.")


def _result(items: Iterable[Any], limit: int | None = None, *, partial: bool = False) -> dict[str, Any]:
    """``partial``: 클라이언트가 이미 ``limit + 1``건까지만 받아 온 경우. 그때 잘렸으면 전체 건수를 모르므로 None."""
    records = plain(to_records(list(items)))
    total: int | None = len(records)
    if limit is not None:
        records = records[: max(limit, 0)]
    truncated = total is not None and len(records) < total
    if partial and truncated:
        total = None
    return {"count": len(records), "total": total, "truncated": truncated, "items": records}


def build_server(
    *,
    applyhome: Callable[[], ApplyhomeClient] | None = None,
    lh: Callable[[], LhClient] | None = None,
    onbid: Callable[[], OnbidClient] | None = None,
) -> MCPServer:
    """MCP 서버를 만든다. 테스트에서는 클라이언트를 만드는 함수를 바꿔 넣는다."""
    cache = MemoryCache(ttl=600)

    def use(
        factory: Callable[[], Any] | None,
        cls: type,
        work: Callable[[Any], Iterable[Any]],
        limit: int | None = None,
        *,
        partial: bool = False,
    ) -> dict[str, Any]:
        """클라이언트를 열어 ``work``를 돌리고, 오류는 AI가 읽을 수 있는 문구(ToolError)로 바꾼다."""
        try:
            client = factory() if factory else cls(cache=cache)
        except ServiceKeyError:
            raise ToolError(KEY_HELP) from None
        try:
            with client:
                return _result(work(client), limit, partial=partial)
        except ServiceKeyError as exc:
            raise ToolError(f"{exc} {KEY_HELP}") from None
        except (KrHousingError, ValueError) as exc:
            raise ToolError(str(exc)) from None

    server = MCPServer(name="kr-housing-data", version=__version__, instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    def search_cheongyak(
        month: str,
        region: str | None = None,
        kind: str | None = None,
        by: str = "announced",
        limit: int = DEFAULT_LIMIT,
    ) -> dict[str, Any]:
        """청약홈 분양 공고를 찾습니다.

        month: 조회할 달(YYYY-MM). region: 시·도(서울, 경기 …). kind: apt(APT), remainder(무순위·잔여세대),
        officetel(오피스텔·도시형), rental(공공지원 민간임대), optional(임의공급) 중 하나, 비우면 전체.
        by: announced(모집공고일이 그 달) 또는 reception(접수 기간이 그 달과 겹침).
        """
        return use(
            applyhome,
            ApplyhomeClient,
            lambda c: c.notices(month=month, region=region, kinds=[NoticeKind.parse(kind)] if kind else None, by=by),
            limit,
        )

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
            base = date.fromisoformat(on) if on else date.today()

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
