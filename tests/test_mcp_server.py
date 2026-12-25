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

from kr_housing_data import mcp_server  # noqa: E402
from kr_housing_data.applyhome import ApplyhomeClient  # noqa: E402
from kr_housing_data.lh import LhClient  # noqa: E402
from kr_housing_data.mcp_server import KEY_HELP, build_server  # noqa: E402
from kr_housing_data.onbid import OnbidClient  # noqa: E402

from .conftest import load  # noqa: E402
from .test_applyhome import routes as applyhome_routes  # noqa: E402
from .test_lh import routes as lh_routes  # noqa: E402
from .test_notify import lh_echo  # noqa: E402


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
    assert {"search_cheongyak", "get_upcoming_schedule", "get_winners", "search_lh_notices", "search_onbid"} <= set(
        tools
    )
    assert all(t.annotations and t.annotations.read_only_hint for t in tools.values())


def test_search_cheongyak(server):
    data = payload(call(server, "search_cheongyak", {"month": "2027-01", "region": "서울", "kind": "apt"}))
    assert data["count"] == 1
    item = data["items"][0]
    assert item["house_manage_no"] == "2027000011"
    assert item["announced_on"] == "2027-01-08"
    assert item["kind"] == "apt"
    assert "raw" not in item and "house_types" not in item
    assert item["stages"] == [
        {"name": "특별공급", "start": "2027-01-19", "end": "2027-01-19"},
        {"name": "1순위", "start": "2027-01-20", "end": "2027-01-20"},
        {"name": "2순위", "start": "2027-01-21", "end": "2027-01-21"},
    ]


def test_search_cheongyak_with_conditions(server):
    base = {"month": "2027-01", "kind": "apt"}
    by_place = payload(call(server, "search_cheongyak", {**base, "places": ["없는구", "서울 가상구"]}))
    assert [i["house_manage_no"] for i in by_place["items"]] == ["2027000011"]
    assert "house_types" not in by_place["items"][0]

    small = payload(call(server, "search_cheongyak", {**base, "places": ["가상구"], "max_area": 60}))
    item = small["items"][0]
    assert item["name"] == "가상동 예시아파트"
    assert [(t["house_type"], t["top_price_won"]) for t in item["house_types"]] == [("059.9800A", 985_000_000)]
    assert set(item["house_types"][0]) == set(mcp_server.HOUSE_TYPE_FIELDS)
    assert item["builder"] == "가상건설(주)"  # 다른 칸은 그대로다

    none = payload(call(server, "search_cheongyak", {**base, "places": ["가상구"], "min_area": 100}))
    assert none["count"] == 0 and none["total"] == 0
    reversed_range = call(server, "search_cheongyak", {**base, "min_area": 85, "max_area": 59})
    assert reversed_range.is_error and "하한이 상한보다" in reversed_range.content[0].text


@pytest.fixture
def scheduled(make_http, monkeypatch):
    """2027-01-19(특별공급 접수일)에 일정을 묻는 서버. ``lh``와 ``applyhome``의 응답을 바꿔 끼울 수 있다."""
    for module in ("mcp_server", "lh.client"):
        monkeypatch.setattr(f"kr_housing_data.{module}.today_kst", lambda: date(2027, 1, 19))

    def make(applyhome=applyhome_routes, lh=lh_echo):
        return build_server(
            applyhome=lambda: ApplyhomeClient(http=make_http(applyhome)[0]),
            lh=lambda: LhClient(http=make_http(lh)[0]),
        )

    return make


def titles(data):
    return [(i["source"], i["name"], [(e["days_left"], e["label"]) for e in i["events"]]) for i in data["items"]]


SEOUL_APT = "가상동 예시아파트"
LH_RENTAL = "가상지구 국민임대주택 예비입주자 모집"


def test_upcoming_schedule_covers_both_sources(scheduled):
    data = payload(call(scheduled(), "get_upcoming_schedule", {"days": 11, "kind": "", "source": ""}))
    assert (data["today"], data["until"], data["errors"]) == ("2027-01-19", "2027-01-30", [])
    assert titles(data) == [
        (
            "cheongyak",
            SEOUL_APT,
            [(0, "특별공급 접수일"), (1, "1순위 접수일"), (2, "2순위 접수일"), (8, "당첨자 발표")],
        ),
        ("cheongyak", "경기 예시마을", [(7, "특별공급 접수일"), (8, "1순위 접수일")]),
        ("lh", LH_RENTAL, [(11, "접수 마감")]),
    ]
    item = data["items"][0]
    assert item["events"][1] == {"date": "2027-01-20", "days_left": 1, "label": "1순위 접수일"}
    assert item["house_manage_no"] == "2027000011" and item["stages"][1]["name"] == "1순위"
    assert not {"raw", "house_types", "builder"} & set(item)
    assert [i.get("receiving_today") for i in data["items"]] == [True, False, True]
    assert data["count"] == data["total"] == 3 and not data["truncated"]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"days": 0}, [(SEOUL_APT, ["특별공급 접수일"]), (LH_RENTAL, ["접수 마감"])]),
        ({"days": 8, "event": "winners"}, [(SEOUL_APT, ["당첨자 발표"])]),
        ({"days": 7, "event": "start", "region": "경기"}, [("경기 예시마을", ["특별공급 접수일"])]),
        # 한쪽에만 있는 조건을 주면 그쪽만 본다
        ({"days": 11, "event": "end", "lh_type": "임대"}, [(LH_RENTAL, ["접수 마감"])]),
        ({"days": 1, "kind": "apt"}, [(SEOUL_APT, ["특별공급 접수일", "1순위 접수일"])]),
        ({"days": 11, "source": "lh"}, [(LH_RENTAL, ["접수 마감"])]),
        ({"days": 11, "source": "lh", "places": ["없는지구"]}, []),
        ({"days": 1, "places": ["가상구"]}, [(SEOUL_APT, ["특별공급 접수일", "1순위 접수일"])]),
    ],
)
def test_upcoming_schedule_conditions(scheduled, arguments, expected):
    data = payload(call(scheduled(), "get_upcoming_schedule", arguments))
    assert [(i["name"], [e["label"] for e in i["events"]]) for i in data["items"]] == expected


def test_upcoming_schedule_with_house_types_and_limit(scheduled):
    fits = payload(call(scheduled(), "get_upcoming_schedule", {"days": 1, "max_area": 60}))
    assert [(i["name"], [t["house_type"] for t in i["house_types"]]) for i in fits["items"]] == [
        (SEOUL_APT, ["059.9800A"])
    ]
    assert payload(call(scheduled(), "get_upcoming_schedule", {"days": 1, "min_area": 100}))["items"] == []
    first = payload(call(scheduled(), "get_upcoming_schedule", {"days": 11, "limit": 1}))
    assert (first["count"], first["total"], first["truncated"]) == (1, 3, True)
    assert first["items"][0]["name"] == SEOUL_APT  # 가까운 일정부터 남긴다


def long_reception(request):
    """1순위를 1/18부터 2/5까지 받는 국민주택."""
    response = applyhome_routes(request)
    body = json.loads(response.content)
    if request.url.path.endswith("getAPTLttotPblancDetail"):
        row = {k: v for k, v in body["data"][0].items() if "RCEPT" not in k and "RNK" not in k}
        row |= {"GNRL_RNK1_CRSPAREA_RCPTDE": "2027-01-18", "GNRL_RNK1_CRSPAREA_ENDDE": "2027-02-05"}
        row |= {"GNRL_RNK2_CRSPAREA_RCPTDE": "2027-02-08", "GNRL_RNK2_CRSPAREA_ENDDE": "2027-02-08"}
        body["data"] = [row | {"PRZWNER_PRESNATN_DE": "2027-02-20"}]
    return httpx.Response(200, json=body)


def test_upcoming_schedule_shows_what_is_open_now(scheduled):
    ask = {"days": 7, "source": "cheongyak"}
    data = payload(call(scheduled(applyhome=long_reception), "get_upcoming_schedule", ask))
    assert titles(data) == [("cheongyak", SEOUL_APT, [(17, "1순위 접수 마감")])]
    assert data["items"][0]["receiving_today"] is True
    ending = payload(call(scheduled(applyhome=long_reception), "get_upcoming_schedule", {**ask, "event": "end"}))
    assert ending["items"] == []  # 마감일을 물으면 기간 안의 마감만


def test_upcoming_schedule_shows_lh_notices_open_now(scheduled):
    ask = {"days": 0, "source": "lh"}
    data = payload(call(scheduled(), "get_upcoming_schedule", ask))
    assert titles(data) == [("lh", LH_RENTAL, [(11, "접수 마감")])]  # 접수중이면 마감이 멀어도 나온다
    assert payload(call(scheduled(), "get_upcoming_schedule", {**ask, "event": "end"}))["items"] == []


def lh_of_type(code):
    def handler(request):
        response = lh_echo(request)
        body = json.loads(response.content)
        body[1]["dsList"][0]["UPP_AIS_TP_CD"] = code
        return httpx.Response(200, json=body)

    return handler


def test_upcoming_schedule_leaves_out_lh_land_and_shops(scheduled):
    for code, shown in [("01", False), ("22", False), ("13", True), ("39", True), ("99", True)]:
        data = payload(call(scheduled(lh=lh_of_type(code)), "get_upcoming_schedule", {"days": 11, "source": "lh"}))
        assert bool(data["items"]) is shown, code
    shops = payload(call(scheduled(lh=lh_of_type("22")), "get_upcoming_schedule", {"days": 11, "lh_type": "상가"}))
    assert [i["name"] for i in shops["items"]] == [LH_RENTAL]


def down(_request):
    return httpx.Response(500, text="down")


def test_upcoming_schedule_reports_a_source_that_failed(scheduled):
    data = payload(call(scheduled(lh=down), "get_upcoming_schedule", {"days": 0}))
    assert [i["name"] for i in data["items"]] == [SEOUL_APT]
    assert len(data["errors"]) == 1 and data["errors"][0].startswith("LH: ")

    both = call(scheduled(applyhome=down, lh=down), "get_upcoming_schedule", {})
    assert both.is_error and "청약홈: " in both.content[0].text and "LH: " in both.content[0].text
    only = call(scheduled(lh=down), "get_upcoming_schedule", {"source": "lh"})
    assert only.is_error


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"days": 366}, "0~365"),
        ({"days": -1}, "0~365"),
        ({"event": "마감"}, "start, end, winners"),
        ({"source": "onbid"}, "cheongyak"),
        ({"source": "lh", "kind": "apt"}, "청약홈 공고에만"),
        ({"source": "lh", "max_price": 1}, "청약홈 공고에만"),
        ({"source": "cheongyak", "lh_type": "임대"}, "LH 공고에만"),
        ({"kind": "없는유형"}, "알 수 없는 공고 유형"),
        ({"lh_type": "없는유형"}, "알 수 없는 LH 공고유형"),
    ],
)
def test_upcoming_schedule_bad_input(scheduled, arguments, message):
    result = call(scheduled(), "get_upcoming_schedule", arguments)
    assert result.is_error and message in result.content[0].text


def test_upcoming_schedule_without_a_key(monkeypatch):
    monkeypatch.delenv("KR_HOUSING_SERVICE_KEY", raising=False)
    monkeypatch.delenv("DATA_GO_KR_SERVICE_KEY", raising=False)
    result = call(build_server(), "get_upcoming_schedule", {})
    assert result.is_error
    assert result.content[0].text.count("활용신청") == 1


def test_rejected_key_is_not_called_missing(make_http):
    refuse = make_http(lambda _r: httpx.Response(401, json={"code": -401, "msg": "등록되지 않은 인증키 입니다."}))[0]
    result = call(
        build_server(applyhome=lambda: ApplyhomeClient(http=refuse)), "search_cheongyak", {"month": "2027-01"}
    )
    text = result.content[0].text
    assert result.is_error and "거부됐습니다" in text and "활용신청" in text and "키가 없습니다" not in text


def test_default_dates_are_korean(server, monkeypatch):
    monkeypatch.setattr("kr_housing_data.mcp_server.today_kst", lambda: date(2027, 1, 31))
    assert payload(call(server, "search_lh_notices", {"start": "2027-01-01"}))["count"] == 2
    args = {"dependents": 0, "account_since": "2026-01-31", "homeless_months": 12}
    score = payload(call(server, "calculate_cheongyak_score", args))["score"]
    assert score["account_months"] == 12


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

    monkeypatch.setattr(score_module, "today_kst", lambda: UNTIL)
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
