import json
from datetime import date

import httpx
import pytest

from kr_housing_data import cli
from kr_housing_data.applyhome import ApplyhomeClient
from kr_housing_data.applyhome.models import WinningScore
from kr_housing_data.score import (
    MAX_TOTAL,
    account_points,
    calculate_score,
    compare_with_winners,
    dependents_points,
    homeless_months,
    homeless_points,
    months_between,
)

WINNERS_BODY = {
    "matchCount": 2,
    "data": [
        {
            "HOUSE_MANAGE_NO": "2027000011",
            "PBLANC_NO": "2027000011",
            "MODEL_NO": "01",
            "HOUSE_TY": "059.9800A",
            "RESIDE_SECD": "01",
            "RESIDE_SENM": "해당지역",
            "LWET_SCORE": "62",
            "TOP_SCORE": "79",
            "AVRG_SCORE": "66.41",
        },
        {
            "HOUSE_MANAGE_NO": "2027000011",
            "PBLANC_NO": "2027000011",
            "MODEL_NO": "02",
            "HOUSE_TY": "084.9900A",
            "RESIDE_SECD": "01",
            "RESIDE_SENM": "해당지역",
            "LWET_SCORE": "45",
            "TOP_SCORE": "58",
            "AVRG_SCORE": "50.2",
        },
    ],
}


def winners_route(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=WINNERS_BODY)


@pytest.mark.parametrize(
    ("months", "points"),
    [(None, 0), (0, 2), (11, 2), (12, 4), (23, 4), (24, 6), (8 * 12, 18), (14 * 12 + 11, 30), (15 * 12, 32), (400, 32)],
)
def test_homeless_points(months, points):
    assert homeless_points(months) == points


@pytest.mark.parametrize(("count", "points"), [(0, 5), (1, 10), (3, 20), (5, 30), (6, 35), (9, 35)])
def test_dependents_points(count, points):
    assert dependents_points(count) == points


@pytest.mark.parametrize(
    ("months", "points"),
    [(0, 1), (5, 1), (6, 2), (11, 2), (12, 3), (24, 4), (36, 5), (9 * 12, 11), (14 * 12 + 11, 16), (15 * 12, 17)],
)
def test_account_points(months, points):
    assert account_points(months) == points


def test_full_marks_is_84():
    score = calculate_score(dependents=6, account_months=15 * 12, homeless_months=15 * 12)
    assert score.total == MAX_TOTAL == 84


def test_spouse_bonus_is_half_period_capped_at_3_and_total_17():
    # 본인 10년(12점) + 배우자 4년의 절반 2년(4점 → 3점)
    score = calculate_score(dependents=2, account_months=120, homeless_months=60, spouse_account_months=48)
    assert (score.account_points, score.spouse_bonus) == (15, 3)
    # 배우자 10개월의 절반 5개월은 6개월 미만이라 1점
    assert (
        calculate_score(dependents=0, account_months=0, homeless_months=0, spouse_account_months=10).spouse_bonus == 1
    )
    # 본인 15년(17점)이면 더해도 17점
    full = calculate_score(dependents=0, account_months=200, homeless_months=0, spouse_account_months=100)
    assert (full.account_points, full.spouse_bonus) == (17, 0)
    # 배우자가 가입하지 않았으면 0점
    assert calculate_score(dependents=0, account_months=0, homeless_months=0).spouse_bonus == 0


def test_negative_inputs_are_rejected():
    with pytest.raises(ValueError):
        calculate_score(dependents=-1, account_months=0, homeless_months=0)
    with pytest.raises(ValueError):
        calculate_score(dependents=0, account_months=-1, homeless_months=0)
    with pytest.raises(ValueError):
        calculate_score(dependents=0, account_months=0, homeless_months=-1)
    with pytest.raises(ValueError):
        calculate_score(dependents=0, account_months=0, homeless_months=0, spouse_account_months=-1)


def test_months_between():
    assert months_between(date(2020, 1, 15), date(2021, 1, 15)) == 12
    assert months_between(date(2020, 1, 15), date(2021, 1, 14)) == 11
    assert months_between(date(2020, 1, 31), date(2020, 2, 29)) == 0
    assert months_between(date(2021, 1, 1), date(2020, 1, 1)) == 0


def test_homeless_months_starts_at_30_or_earlier_marriage():
    on = date(2026, 12, 22)
    assert homeless_months(birth=date(1990, 5, 1), on=on) == 6 * 12 + 7  # 2020-05-01부터
    # 30세 전 혼인: 혼인신고일부터
    assert homeless_months(birth=date(1990, 5, 1), on=on, married_on=date(2019, 3, 2)) == 7 * 12 + 9
    # 30세 뒤 혼인: 그대로 30세부터
    assert homeless_months(birth=date(1990, 5, 1), on=on, married_on=date(2022, 1, 1)) == 6 * 12 + 7
    # 집을 판 뒤 무주택이 된 날이 더 늦으면 그날부터
    assert homeless_months(birth=date(1990, 5, 1), on=on, homeless_since=date(2025, 1, 10)) == 23
    # 30세 전 미혼: 아직 시작되지 않음 → 0점
    assert homeless_months(birth=date(2000, 1, 1), on=on) is None
    assert homeless_points(homeless_months(birth=date(2000, 1, 1), on=on)) == 0
    # 2월 29일생은 평년이면 3월 1일에 30세
    assert homeless_months(birth=date(1996, 2, 29), on=date(2026, 2, 28)) is None
    assert homeless_months(birth=date(1996, 2, 29), on=date(2026, 3, 1)) == 0


def winning(lowest, average, highest):
    return WinningScore("1", "1", "01", "084A", "해당지역", lowest, highest, average, raw={})


@pytest.mark.parametrize(
    ("row", "position", "margin"),
    [
        (winning(40, 45, 50), "최고 이상", 10),
        (winning(40, 48, 60), "평균 이상", 10),
        (winning(50, 55, 60), "최저 이상", 0),
        (winning(55.5, 60, 70), "최저 미만", -5.5),
        (winning(None, None, None), "자료 없음", None),
    ],
)
def test_compare_with_winners(row, position, margin):
    [result] = compare_with_winners(50, [row])
    assert (result.position, result.margin, result.my_score) == (position, margin, 50)


def test_cli_score_table(capsys):
    args = ["score", "--birth", "1990-05-01", "--married", "2019-03-02", "--dependents", "2"]
    args += ["--account-since", "2014-06-10", "--spouse-account-months", "50", "--on", "2026-12-22"]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "7년 9개월" in out and "배우자 4년 2개월, +3점" in out
    assert out.strip().splitlines()[-1].split()[:3] == ["합계", "48", "84"]


def test_cli_score_json_and_errors(capsys):
    assert (
        cli.main(["score", "--homeless-months", "30", "--dependents", "0", "--account-months", "3", "--format", "json"])
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data["score"]["total"] == 6 + 5 + 1 and data["comparison"] == []
    assert cli.main(["score", "--dependents", "1", "--account-months", "5"]) == 1
    assert "--homeless-months 또는 --birth" in capsys.readouterr().err
    assert cli.main(["score", "--dependents", "1", "--homeless-months", "5"]) == 1
    assert "--account-months 또는 --account-since" in capsys.readouterr().err
    both = [
        "score",
        "--dependents",
        "1",
        "--homeless-months",
        "5",
        "--account-months",
        "5",
        "--account-since",
        "2020-01-01",
    ]
    assert cli.main(both) == 1


def test_cli_score_compares_with_a_notice(monkeypatch, make_http, capsys):
    http, server = make_http(winners_route)
    monkeypatch.setattr(cli, "ApplyhomeClient", lambda **_kw: ApplyhomeClient(http=http))
    args = ["score", "--homeless-months", "100", "--dependents", "3", "--account-months", "130"]
    assert cli.main([*args, "--house", "2027000011", "--residence", "해당지역"]) == 0
    out = capsys.readouterr().out
    assert server.params()["cond[RESIDE_SECD::EQ]"] == "01"
    # 18 + 20 + 12 = 50점: 59㎡는 최저 62점에 못 미치고, 84㎡는 최저 45점 이상(평균 50.2 미만)
    assert "최저 미만" in out and "최저 이상" in out and "다음 당첨을 보장하지 않습니다" in out


def test_cli_score_with_no_winner_data(monkeypatch, make_http, capsys):
    http, _ = make_http(lambda _r: httpx.Response(200, json={"matchCount": 0, "data": []}))
    monkeypatch.setattr(cli, "ApplyhomeClient", lambda **_kw: ApplyhomeClient(http=http))
    args = ["score", "--homeless-months", "1", "--dependents", "0", "--account-months", "1", "--house", "1"]
    assert cli.main(args) == 0
    assert "당첨 가점 자료가 없습니다" in capsys.readouterr().out
