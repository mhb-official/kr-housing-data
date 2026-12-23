"""MCP 도구 호출 테스트. 실제 API 대신 가짜 응답을 쓰고, 서버에는 메모리 안에서 붙는다."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import anyio
import httpx
import pytest

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402

from kr_housing_data.applyhome import ApplyhomeClient  # noqa: E402
from kr_housing_data.lh import LhClient  # noqa: E402
from kr_housing_data.mcp_server import KEY_HELP, build_server  # noqa: E402
from kr_housing_data.onbid import OnbidClient  # noqa: E402

from .conftest import load  # noqa: E402
from .test_applyhome import routes as applyhome_routes  # noqa: E402
from .test_lh import routes as lh_routes  # noqa: E402


def call(server: Any, name: str, arguments: dict[str, Any]) -> Any:
    async def run() -> Any:
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return anyio.run(run)


def payload(result: Any) -> dict[str, Any]:
    assert not result.is_error, result.content
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


@pytest.fixture
def server(make_http):
    def factory(handler, cls):
        return lambda: cls(http=make_http(handler)[0])

    onbid_body = load("onbid_list.json")
    return build_server(
        applyhome=factory(applyhome_routes, ApplyhomeClient),
        lh=factory(lh_routes, LhClient),
        onbid=factory(lambda _r: httpx.Response(200, json=onbid_body), OnbidClient),
    )


def test_tools_are_listed_and_read_only(server):
    async def run():
        async with Client(server) as client:
            return await client.list_tools()

    tools = {t.name: t for t in anyio.run(run).tools}
    assert {"search_cheongyak", "get_competition", "get_winners", "search_lh_notices", "search_onbid"} <= set(tools)
    assert all(t.annotations and t.annotations.read_only_hint for t in tools.values())


def test_search_cheongyak(server):
    data = payload(call(server, "search_cheongyak", {"month": "2027-01", "region": "서울", "kind": "apt"}))
    assert data["count"] == 1
    item = data["items"][0]
    assert item["house_manage_no"] == "2027000011"
    assert item["announced_on"] == "2027-01-08"
    assert item["kind"] == "apt"
    assert "raw" not in item


def test_limit_truncates(server):
    data = payload(call(server, "search_cheongyak", {"month": "2027-01", "kind": "apt", "limit": 1}))
    assert data["count"] == 1 and data["total"] == 2 and data["truncated"] is True


def test_competition_and_house_types(server):
    rates = payload(call(server, "get_competition", {"house_manage_no": "2027000011"}))
    assert rates["items"][0]["rate"] == 30.0
    types = payload(call(server, "get_house_types", {"house_manage_no": "2027000011", "kind": "apt"}))
    assert types["items"][0]["top_price_won"] == 985_000_000


def test_lh_and_onbid(server):
    lh = payload(call(server, "search_lh_notices", {"month": "2027-01", "notice_type": "임대"}))
    assert lh["items"][0]["pan_id"] == "0000060001"
    onbid = payload(call(server, "search_onbid", {"region": "서울", "limit": 10}))
    assert onbid["items"][0]["location"] == "서울 가상구 가상동"
    assert onbid["items"][0]["bid_start"] == "2027-01-11T10:00:00"


def test_bad_input_is_reported_as_tool_error(server):
    result = call(server, "search_cheongyak", {"month": "2027"})
    assert result.is_error
    assert "YYYY-MM" in result.content[0].text


def test_missing_key_explains_how_to_apply(monkeypatch):
    monkeypatch.delenv("KR_HOUSING_SERVICE_KEY", raising=False)
    monkeypatch.delenv("DATA_GO_KR_SERVICE_KEY", raising=False)
    result = call(build_server(), "search_cheongyak", {"month": "2027-01"})
    assert result.is_error
    assert "활용신청" in result.content[0].text
    assert "KR_HOUSING_SERVICE_KEY" in KEY_HELP


@pytest.mark.parametrize(
    ("tool", "args", "match"),
    [
        ("search_cheongyak", {"month": "2027-01", "by": "invalid"}, "by"),
        ("search_lh_notices", {}, "month"),
        ("get_winners", {"house_manage_no": "1", "residence": "부산"}, "residence"),
        ("search_onbid", {"region": "invalid"}, "시·도"),
        ("get_onbid_results", {"month": "2027"}, "YYYY-MM"),
    ],
)
def test_bad_tool_arguments_are_tool_errors(server, tool, args, match):
    result = call(server, tool, args)
    assert result.is_error
    assert match in result.content[0].text


def test_onbid_truncation_is_reported(server):
    data = payload(call(server, "search_onbid", {"limit": 1}))
    assert data["count"] == 1
    assert data["truncated"] is True
    assert data["total"] is None


def test_calculate_cheongyak_score_without_a_notice(server):
    args = {"dependents": 2, "account_since": "2014-06-10", "birth_date": "1990-05-01", "married_on": "2019-03-02"}
    data = payload(call(server, "calculate_cheongyak_score", {**args, "on": "2026-12-22"}))
    assert data["score"]["total"] == 16 + 15 + 14 and data["max_score"] == 84 and "comparison" not in data


def test_calculate_cheongyak_score_compares_with_winners(make_http):
    from .test_score import winners_route

    server = build_server(applyhome=lambda: ApplyhomeClient(http=make_http(winners_route)[0]))
    args = {"dependents": 3, "account_months": 130, "homeless_months": 100, "house_manage_no": "2027000011"}
    data = payload(call(server, "calculate_cheongyak_score", args))
    assert data["score"]["total"] == 50
    assert [row["position"] for row in data["comparison"]["items"]] == ["최저 미만", "최저 이상"]


@pytest.mark.parametrize(
    ("args", "match"),
    [
        ({"dependents": 1, "homeless_months": 5}, "account_months 또는 account_since"),
        ({"dependents": 1, "account_months": 5}, "homeless_months 또는 birth_date"),
        ({"dependents": 1, "account_months": 5, "homeless_months": 5, "birth_date": "1990-01-01"}, "하나만"),
        ({"dependents": -1, "account_months": 5, "homeless_months": 5}, "0명 이상"),
        ({"dependents": 1, "account_since": "2020-13-01", "homeless_months": 5}, ""),
    ],
)
def test_calculate_cheongyak_score_bad_input(server, args, match):
    result = call(server, "calculate_cheongyak_score", args)
    assert result.is_error and match in result.content[0].text


def test_find_notices_for_score(make_http, monkeypatch):
    from kr_housing_data import score as score_module

    from .test_score_recent import UNTIL
    from .test_score_recent import routes as recent_routes

    class Today(date):
        @classmethod
        def today(cls):
            return UNTIL

    monkeypatch.setattr(score_module, "date", Today)
    server = build_server(applyhome=lambda: ApplyhomeClient(http=make_http(recent_routes)[0]))
    data = payload(call(server, "find_notices_for_score", {"score": 50}))
    assert [(r["region"], r["reachable"]) for r in data["regions"]] == [("경기", 1), ("서울", 1)]
    assert [(i["name"], i["house_types"], i["reachable_types"]) for i in data["items"]] == [
        ("가상 서울단지", 2, 1),
        ("가상 경기단지", 1, 1),
    ]
    everything = payload(call(server, "find_notices_for_score", {"score": 45, "include_unreachable": True, "limit": 1}))
    assert everything["total"] == 2 and everything["truncated"]
    assert everything["items"][0]["name"] == "가상 경기단지"  # 닿는 단지가 더 최근 단지보다 앞
    assert call(server, "find_notices_for_score", {"score": 90}).is_error
