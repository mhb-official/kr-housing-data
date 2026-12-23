"""최근 공고와 내 가점 비교(match_recent_notices, krhousing score --recent, find_notices_for_score)."""

import json
from datetime import date

import httpx
import pytest

from kr_housing_data import cli
from kr_housing_data.applyhome import ApplyhomeClient
from kr_housing_data.applyhome.client import BULK_SCORES_FROM
from kr_housing_data.score import (
    NoticeMatch,
    match_recent_notices,
    months_ago,
    summarize_by_notice,
    summarize_by_region,
)

UNTIL = date(2026, 12, 23)


def notice(no, name, region, announced, winners):
    return {
        "HOUSE_MANAGE_NO": no,
        "PBLANC_NO": no,
        "HOUSE_NM": name,
        "HOUSE_SECD": "01",
        "HOUSE_SECD_NM": "APT",
        "SUBSCRPT_AREA_CODE_NM": region,
        "RCRIT_PBLANC_DE": announced,
        "PRZWNER_PRESNATN_DE": winners,
    }


def winner(no, house_type, lowest, average, highest, residence="해당지역"):
    return {
        "HOUSE_MANAGE_NO": no,
        "HOUSE_TY": house_type,
        "RESIDE_SENM": residence,
        "LWET_SCORE": lowest,
        "AVRG_SCORE": average,
        "TOP_SCORE": highest,
    }


NOTICES = [
    notice("2026000401", "가상 서울단지", "서울", "2026-11-02", "2026-11-25"),
    notice("2026000402", "가상 경기단지", "경기", "2026-10-20", "2026-11-10"),
    notice("2026000403", "가상 부산단지", "부산", "2026-10-01", "2026-10-20"),
    notice("2026000300", "너무 오래된 단지", "서울", "2026-08-20", "2026-09-10"),
    notice("2026000500", "발표 전 단지", "서울", "2026-12-18", "2027-01-05"),
]
WINNERS = [
    winner("2026000401", "059A", "62", "66.4", "79"),
    winner("2026000401", "084A", "50", "55", "60"),
    winner("2026000401", "084A", "0", "0", "0", "기타지역"),
    winner("2026000402", "084B", "40", "45", "52"),
    winner("2026000403", "084C", "-", "-", "-"),
    winner("2026000300", "084D", "10", "12", "15"),
    winner("2026000999", "084E", "10", "12", "15"),  # 찾는 공고가 아님
]


def routes(request: httpx.Request) -> httpx.Response:
    params = dict(request.url.params)
    if request.url.path.endswith("getAPTLttotPblancDetail"):
        since = params["cond[RCRIT_PBLANC_DE::GTE]"]
        data = [row for row in NOTICES if row["RCRIT_PBLANC_DE"] >= since]
    elif request.url.path.endswith("getAptLttotPblancScore"):
        data = WINNERS
        if number := params.get("cond[HOUSE_MANAGE_NO::EQ]"):
            data = [row for row in data if row["HOUSE_MANAGE_NO"] == number]
        if number := params.get("cond[HOUSE_MANAGE_NO::GTE]"):
            data = [row for row in data if row["HOUSE_MANAGE_NO"] >= number]
    else:
        raise AssertionError(request.url.path)
    return httpx.Response(200, json={"matchCount": len(data), "data": data})


def test_months_ago():
    assert months_ago(date(2026, 12, 23), 3) == date(2026, 9, 23)
    assert months_ago(date(2026, 1, 15), 2) == date(2025, 11, 15)
    assert months_ago(date(2026, 5, 31), 3) == date(2026, 2, 28)
    assert months_ago(date(2026, 12, 1), 12) == date(2025, 12, 1)


def test_match_recent_notices(make_http):
    http, _ = make_http(routes)
    matches = match_recent_notices(ApplyhomeClient(http=http), 50, until=UNTIL)
    # 닿는 것이 앞, 그 안에서는 최근 발표가 앞. 발표 전·오래된 공고와 점수가 없는 줄은 빠진다.
    assert [(m.name, m.house_type, m.margin, m.reachable) for m in matches] == [
        ("가상 서울단지", "084A", 0, True),
        ("가상 경기단지", "084B", 10, True),
        ("가상 서울단지", "059A", -12, False),
    ]
    assert matches[0].winners_announced_on == date(2026, 11, 25)
    # 서울 단지는 한 주택형만 닿아도 닿는 단지로 세고, 두 번 세지 않는다
    assert [(r.region, r.notices, r.reachable) for r in summarize_by_region(matches)] == [
        ("경기", 1, 1),
        ("서울", 1, 1),
    ]


def test_summarize_by_notice_takes_the_lowest_per_residence():
    def match(house_type, residence, lowest):
        return NoticeMatch(
            region="경기", name="가상단지", house_manage_no="1", address="", winners_announced_on=UNTIL,
            house_type=house_type, residence=residence, my_score=50, lowest=lowest, average=None, highest=None,
            margin=50 - lowest, position="", reachable=lowest <= 50, notice_url="",
        )  # fmt: skip

    rows = [match("059A", "해당지역", 60), match("084A", "해당지역", 45), match("084A", "기타경기", 55)]
    [summary] = summarize_by_notice(rows)
    assert (summary.house_types, summary.reachable_types) == (2, 1)
    assert (summary.lowest_local, summary.lowest_gyeonggi, summary.lowest_other) == (45, 55, None)


def test_region_and_months_narrow_the_search(make_http):
    http, _ = make_http(routes)
    client = ApplyhomeClient(http=http)
    assert {m.region for m in match_recent_notices(client, 84, region="경기도", until=UNTIL)} == {"경기"}
    longer = match_recent_notices(client, 84, months=4, until=UNTIL)
    assert "너무 오래된 단지" in {m.name for m in longer}
    assert match_recent_notices(client, 84, region="제주", until=UNTIL) == []


@pytest.mark.parametrize(("score", "months"), [(85, 3), (-1, 3), (50, 0), (50, 13)])
def test_out_of_range_is_rejected_before_calling(make_http, score, months):
    http, server = make_http(routes)
    with pytest.raises(ValueError):
        match_recent_notices(ApplyhomeClient(http=http), score, months=months, until=UNTIL)
    assert not server.requests


def test_winning_scores_many_uses_one_bulk_request(make_http):
    http, server = make_http(routes)
    numbers = ["2026000401", "2026000402", "2026000403", "2026000500", "2026000501", "2026000502"]
    assert len(numbers) > BULK_SCORES_FROM
    found = ApplyhomeClient(http=http).winning_scores_many(numbers, residence="해당지역")
    assert len(server.requests) == 1
    assert server.params()["cond[HOUSE_MANAGE_NO::GTE]"] == "2026000401"
    assert server.params()["cond[RESIDE_SECD::EQ]"] == "01"
    assert set(found) == set(numbers) and found["2026000501"] == []
    assert [s.house_type for s in found["2026000402"]] == ["084B"]
    assert ApplyhomeClient(http=http).winning_scores_many([]) == {}


@pytest.fixture
def fake_cli(monkeypatch, make_http):
    monkeypatch.setattr(cli, "ApplyhomeClient", lambda **_kw: ApplyhomeClient(http=make_http(routes)[0]))


# 무주택 8년 4개월 18점 + 부양가족 3명 20점 + 통장 10년 10개월 12점 = 50점
ARGS = ["score", "--homeless-months", "100", "--dependents", "3", "--account-months", "130", "--on", "2026-12-23"]


def test_cli_recent_table(fake_cli, capsys):
    assert cli.main([*ARGS, "--recent", "3"]) == 0
    out = capsys.readouterr().out
    assert "당첨자 발표일 2026-09-23 ~ 2026-12-23 · 최대 12개월" in out
    assert "최근 3개월 전국" in out and "내 가점 50점" in out
    assert "가상 경기단지" in out and "2개 중 1개" in out and "가상 부산단지" not in out
    assert cli.main([*ARGS, "--recent", "3", "--limit", "1"]) == 0
    assert "… 외 1곳" in capsys.readouterr().out
    # 45점이면 서울단지는 닿지 않는다: --all일 때만 보인다
    lower = [a if a != "130" else "71" for a in ARGS]
    assert cli.main([*lower, "--recent", "3"]) == 0
    assert "가상 서울단지" not in capsys.readouterr().out
    assert cli.main([*lower, "--recent", "3", "--all"]) == 0
    assert "2개 중 0개" in capsys.readouterr().out


def test_cli_recent_json_and_csv(fake_cli, capsys):
    assert cli.main([*ARGS, "--recent", "3", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["score"]["total"] == 50 and len(data["regions"]) == 2 and len(data["matches"]) == 2
    assert cli.main([*ARGS, "--recent", "3", "--all", "--format", "csv"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 4


def test_cli_recent_without_matches(fake_cli, capsys):
    assert cli.main([*ARGS, "--recent", "3", "--region", "제주"]) == 0
    assert "비교할 당첨 가점 자료가 없습니다" in capsys.readouterr().out
    low = ["score", "--homeless-months", "0", "--dependents", "0", "--account-months", "0", "--on", "2026-12-23"]
    assert cli.main([*low, "--recent", "3"]) == 0
    assert "닿는 단지가 없습니다" in capsys.readouterr().out


def test_cli_recent_says_the_longest_period(fake_cli, capsys):
    assert cli.main([*ARGS, "--recent", "24"]) == 1
    err = capsys.readouterr().err
    assert "1~12개월" in err and "24" in err


@pytest.mark.parametrize(
    "extra", [["--recent", "3", "--house", "1"], ["--region", "서울"], ["--all"], ["--recent", "13"]]
)
def test_cli_recent_bad_options(fake_cli, capsys, extra):
    assert cli.main([*ARGS, *extra]) == 1
    assert "오류:" in capsys.readouterr().err
