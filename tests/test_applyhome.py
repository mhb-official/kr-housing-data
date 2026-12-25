from datetime import date

import httpx
import pytest

from kr_housing_data.applyhome import ApplyhomeClient, NoticeKind, month_range
from kr_housing_data.applyhome.client import notice_from_row
from kr_housing_data.errors import ApiError

from .conftest import load


def empty(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"page": 1, "perPage": 200, "totalCount": 0, "matchCount": 0, "data": []})


def routes(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("getAPTLttotPblancDetail"):
        return httpx.Response(200, json=load("applyhome_apt_detail.json"))
    if path.endswith("getAPTLttotPblancMdl"):
        return httpx.Response(200, json=load("applyhome_apt_model.json"))
    if path.endswith("getAPTLttotPblancCmpet"):
        return httpx.Response(200, json=load("applyhome_apt_competition.json"))
    return empty(request)


def test_month_range():
    assert month_range("2027-01") == (date(2027, 1, 1), date(2027, 1, 31))
    assert month_range("202402") == (date(2024, 2, 1), date(2024, 2, 29))
    with pytest.raises(ValueError):
        month_range("2027")


def test_notices_by_announcement_month_and_region(make_http):
    http, server = make_http(routes)
    client = ApplyhomeClient(http=http)
    notices = client.notices(month="2027-01", region="서울특별시", kinds=["apt"])
    assert [n.house_manage_no for n in notices] == ["2027000011"]
    n = notices[0]
    assert n.kind is NoticeKind.APT
    assert n.region == "서울"
    assert n.total_units == 320
    assert n.announced_on == date(2027, 1, 8)
    assert (n.reception_start, n.reception_end) == (date(2027, 1, 19), date(2027, 1, 21))
    assert n.winners_announced_on == date(2027, 1, 27)
    assert n.move_in == "2029-11"
    assert "houseManageNo=2027000011" in n.notice_url
    assert n.receives_on(date(2027, 1, 20))
    params = server.params(0)
    assert params["cond[RCRIT_PBLANC_DE::GTE]"] == "2027-01-01"
    assert params["serviceKey"] == "test-key-not-real"


def rank(number, residence, first, last=None):
    name = f"GNRL_RNK{number}_{residence}"
    return {f"{name}_RCPTDE": f"2027-01-{first}", f"{name}_ENDDE": f"2027-01-{last or first}"}


def span(name, first, last=None):
    return {f"{name}_BGNDE": f"2027-01-{first}", f"{name}_ENDDE": f"2027-01-{last or first}"}


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        # 거주지역마다 날이 같으면 나누지 않는다
        (
            {
                **span("SPSPLY_RCEPT", 18),
                **rank(1, "CRSPAREA", 19),
                **rank(1, "ETC_GG", 19),
                **rank(1, "ETC_AREA", 19),
                **rank(2, "CRSPAREA", 20),
                **rank(2, "ETC_AREA", 20),
                **span("RCEPT", 18, 20),
            },
            [("특별공급", 18, 18), ("1순위", 19, 19), ("2순위", 20, 20)],
        ),
        # 1순위 접수일이 거주지역마다 다르면 지역별로
        (
            {
                **rank(1, "CRSPAREA", 19),
                **rank(1, "ETC_GG", 20),
                **rank(1, "ETC_AREA", 20),
                **rank(2, "CRSPAREA", 21),
                **rank(2, "ETC_AREA", 21),
            },
            [("1순위 해당지역", 19, 19), ("1순위 기타경기·기타지역", 20, 20), ("2순위", 21, 21)],
        ),
        # 계약취소 재공급
        (
            {**span("SPSPLY_RCEPT", 18), **span("GNRL_RCEPT", 19), **span("SUBSCRPT_RCEPT", 18, 19)},
            [("특별공급", 18, 18), ("일반공급", 19, 19)],
        ),
        # 무순위·오피스텔·임대·임의공급은 나누지 않는다
        ({**span("SUBSCRPT_RCEPT", 18, 19)}, []),
        ({}, []),
    ],
)
def test_reception_stages(row, expected):
    notice = notice_from_row({"HOUSE_MANAGE_NO": "1", **row}, NoticeKind.APT)
    assert [(s.name, s.start.day, s.end.day) for s in notice.stages] == expected
    if expected:
        assert notice.reception_start.day == expected[0][1] and notice.reception_end.day == expected[-1][2]


def test_notices_by_reception_includes_older_announcements(make_http):
    http, server = make_http(routes)
    client = ApplyhomeClient(http=http)
    notices = client.notices(month="2027-01", kinds=[NoticeKind.APT], by="reception")
    assert {n.house_manage_no for n in notices} == {"2027000011", "2027000012", "2026000990"}
    assert server.params(0)["cond[RCRIT_PBLANC_DE::GTE]"] == "2026-09-03"


def test_date_condition_format_differs_by_kind(make_http):
    http, server = make_http(empty)
    ApplyhomeClient(http=http).notices(month="2027-01", kinds=["rental", "optional", "remainder"])
    sent = {
        r.url.path.rsplit("/", 1)[-1]: server.params(i)["cond[RCRIT_PBLANC_DE::GTE]"]
        for i, r in enumerate(server.requests)
    }
    assert sent == {
        "getPblPvtRentLttotPblancDetail": "20270101",
        "getOPTLttotPblancDetail": "20270101",
        "getRemndrLttotPblancDetail": "2027-01-01",
    }


def test_strict_mode_flags_empty_tables(make_http):
    http, _ = make_http(empty)
    client = ApplyhomeClient(http=http)
    with pytest.raises(ApiError, match="자료 공백"):
        client.notices(start=date(2026, 11, 1), end=date(2026, 12, 31), kinds=["apt"], strict=True)
    assert client.notices(start=date(2026, 11, 1), end=date(2026, 12, 31), kinds=["apt"]) == []


def test_house_types_convert_units(make_http):
    http, _ = make_http(routes)
    types = ApplyhomeClient(http=http).house_types("2027000011", kind="apt")
    assert [t.house_type for t in types] == ["059.9800A", "084.9904B"]
    assert types[0].exclusive_area_m2 == 59.98
    assert types[0].supply_area_m2 == 84.12
    assert types[0].top_price_won == 985_000_000
    assert types[1].top_price_won is None


def test_house_types_guess_kind_from_number(make_http):
    http, server = make_http(routes)
    ApplyhomeClient(http=http).house_types("2027910001")
    assert server.requests[0].url.path.endswith("getRemndrLttotPblancMdl")


def test_competition_rates(make_http):
    http, server = make_http(routes)
    rows = ApplyhomeClient(http=http).competition("2027000011")
    assert server.requests[0].url.host == "api.odcloud.kr"
    assert "ApplyhomeInfoCmpetRtSvc" in server.requests[0].url.path
    assert [(r.residence, r.applicants, r.rate) for r in rows] == [
        ("해당지역", 3600, 30.0),
        ("기타지역", 900, 7.5),
        ("해당지역", 69, 0.86),
    ]
    assert rows[2].rate_text == "(△11)"


def test_rental_competition_uses_rent_service(make_http):
    http, server = make_http(
        lambda _r: httpx.Response(
            200,
            json={
                "matchCount": 1,
                "data": [
                    {
                        "HOUSE_MANAGE_NO": "2027850001",
                        "HOUSE_TY": "059A",
                        "SPSPLY_KND_CODE": "SY",
                        "SPSPLY_KND_NM": "청년",
                        "SPSPLY_KND_HSHLDCO": 40,
                        "SUPLY_HSHLDCO": 300,
                        "REQ_CNT": "200",
                        "CMPET_RATE": "5.00",
                    }
                ],
            },
        )
    )
    rows = ApplyhomeClient(http=http).competition("2027850001", kind="rental")
    assert server.requests[0].url.path.endswith("getPblPvtRentLttotPblancCmpet")
    assert (rows[0].residence, rows[0].supply_units, rows[0].rate) == ("청년", 40, 5.0)


def test_winning_scores(make_http):
    http, server = make_http(
        lambda _r: httpx.Response(
            200,
            json={
                "matchCount": 1,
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
                    }
                ],
            },
        )
    )
    scores = ApplyhomeClient(http=http).winning_scores("2027000011", residence="해당지역")
    assert server.params()["cond[RESIDE_SECD::EQ]"] == "01"
    assert (scores[0].lowest, scores[0].highest, scores[0].average) == (62.0, 79.0, 66.41)
    with pytest.raises(ValueError):
        ApplyhomeClient(http=http).winning_scores("1", residence="부산")


def test_winning_scores_all_zero_means_no_data(make_http):
    row = {"HOUSE_MANAGE_NO": "1", "HOUSE_TY": "039A", "RESIDE_SENM": "기타지역"}
    body = {"matchCount": 1, "data": [{**row, "LWET_SCORE": "0", "TOP_SCORE": "0", "AVRG_SCORE": "0"}]}
    http, _ = make_http(lambda _r: httpx.Response(200, json=body))
    [score] = ApplyhomeClient(http=http).winning_scores("1")
    assert (score.lowest, score.highest, score.average) == (None, None, None)


def test_monthly_stats(make_http):
    def stats(request):
        if request.url.path.endswith("getAPTApsPrzwnerStat"):
            data = [
                {
                    "STAT_DE": "202611",
                    "SUBSCRPT_AREA_CODE": "100",
                    "SUBSCRPT_AREA_CODE_NM": "서울",
                    "RESIDE_SECD": "01",
                    "RESIDE_SECD_NM": "해당지역",
                    "AVRG_SCORE": 61.2,
                    "MED_SCORE": 60,
                    "TOP_SCORE": 84,
                    "LWET_SCORE": 41,
                },
                {"STAT_DE": "202611", "SUBSCRPT_AREA_CODE_NM": "부산", "AVRG_SCORE": 40.1},
            ]
        else:
            data = [
                {
                    "STAT_DE": "202611",
                    "SUBSCRPT_AREA_CODE_NM": "경기",
                    "AGE_30": 10,
                    "AGE_40": "20",
                    "AGE_50": 5,
                    "AGE_60": 1,
                }
            ]
        return httpx.Response(200, json={"matchCount": len(data), "data": data})

    http, server = make_http(stats)
    client = ApplyhomeClient(http=http)
    scores = client.score_stats(start_month="2026-11", end_month="2026-12", region="서울")
    assert server.params()["cond[STAT_DE::GTE]"] == "202611"
    assert server.params()["cond[STAT_DE::LTE]"] == "202612"
    assert [(s.month, s.region, s.median) for s in scores] == [("2026-11", "서울", 60.0)]
    ages = client.age_stats("winners", start_month="2026-11", region="경기")
    assert server.requests[-1].url.path.endswith("getAPTPrzwnerAreaStat")
    assert ages[0].by_age == {"30": 10, "40": 20, "50": 5, "60": 1} and ages[0].total == 36


def test_paging_follows_match_count(make_http):
    def paged(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        size = 200 if page == 1 else 5
        rows = [{"HOUSE_MANAGE_NO": f"{page}-{i}", "RCRIT_PBLANC_DE": "2027-01-02"} for i in range(size)]
        return httpx.Response(200, json={"page": page, "perPage": 200, "matchCount": 205, "data": rows})

    http, server = make_http(paged)
    rows = list(ApplyhomeClient(http=http).rows("getAPTLttotPblancDetail"))
    assert len(rows) == 205
    assert len(server.requests) == 2


def test_kind_aliases():
    assert NoticeKind.parse("무순위") is NoticeKind.REMAINDER
    assert NoticeKind.parse("APT") is NoticeKind.APT
    with pytest.raises(ValueError):
        NoticeKind.parse("없는유형")
