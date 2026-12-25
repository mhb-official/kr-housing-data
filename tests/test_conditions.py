import dataclasses
from datetime import date

import pytest

from kr_housing_data import cli, filter_notices
from kr_housing_data.applyhome import ApplyhomeClient
from kr_housing_data.applyhome.client import house_type_from_row
from kr_housing_data.conditions import fitting_types, matches_place
from kr_housing_data.lh import LhClient

from .test_applyhome import routes
from .test_notify import lh_echo


@pytest.fixture
def client(make_http):
    http, server = make_http(routes)
    c = ApplyhomeClient(http=http)
    c.server = server  # type: ignore[attr-defined]
    return c


def names(fits):
    return [f.notice.house_manage_no for f in fits]


def types_called(server) -> list[dict]:
    return [server.params(i) for i, r in enumerate(server.requests) if r.url.path.endswith("Mdl")]


def test_place_matches_address_or_name(client):
    found = client.notices(month="2027-01", kinds=["apt"])
    assert names(filter_notices(client, found, places=["가상구"])) == ["2027000011"]
    assert names(filter_notices(client, found, places=["없는구", "예시마을"])) == ["2027000012"]
    assert names(filter_notices(client, found, places=[" "])) == [n.house_manage_no for n in found]
    assert types_called(client.server) == []  # 면적·분양가 조건이 없으면 주택형을 부르지 않는다


@pytest.mark.parametrize(
    ("place", "region", "address", "expected"),
    [
        ("서울 강남구", "서울", "서울특별시 강남구 역삼동 1", True),  # 시·도와 함께 적어도 찾는다
        ("서울시 강남구", "서울", "서울특별시 강남구 역삼동 1", True),
        ("부산 강서구", "서울", "서울특별시 강서구 마곡동 1", False),
        ("경상남도 창원시", "경남", "경남 창원시 성산구 1", True),
        ("경남 창원시", "경남", "경상남도 창원시 성산구 1", True),
        ("성남시 분당구", "경기", "경기도 성남시 분당구 1", True),
        ("서구", "서울", "서울특별시 강서구 마곡동 1", False),  # 다른 구 이름의 일부는 아니다
        ("서구", "인천", "인천광역시 서구 검암동 1", True),
        ("남구", "서울", "서울특별시 강남구 역삼동 1", False),
        ("동구", "서울", "서울특별시 성동구 성수동 1", False),
        ("북구", "서울", "서울특별시 성북구 길음동 1", False),
        ("양주시", "경기", "경기도 남양주시 다산동 1", False),
        ("양주시", "경기", "경기도 양주시 옥정동 1", True),
        ("고덕", "경기", "경기도 평택시 고덕동 1", True),
    ],
)
def test_place_names(client, place, region, address, expected):
    notice = client.notices(month="2027-01", kinds=["apt"])[0]
    notice = dataclasses.replace(notice, name="가상 아파트", region=region, address=address)
    assert matches_place(notice, [place]) is expected


def test_a_single_place_can_be_plain_text(client):
    notice = client.notices(month="2027-01", kinds=["apt"])[0]
    notice = dataclasses.replace(notice, name="가상 아파트", region="경기", address="경기도 남양주시 구리로 1")
    assert not matches_place(notice, "강남구")  # 한 글자씩 나누면 "남"과 "구"가 걸린다
    assert matches_place(notice, "남양주시")


def test_notice_without_address_is_kept(client):
    notice = client.notices(month="2027-01", kinds=["apt"])[0]
    assert matches_place(dataclasses.replace(notice, address=""), ["없는구"])


def test_lh_place_looks_at_the_name(make_http):
    http, _ = make_http(lh_echo)
    posted = LhClient(http=http).notices(date(2027, 1, 1), date(2027, 1, 14))
    assert [n.name for n in posted if matches_place(n, ["국민임대"])] == ["가상지구 국민임대주택 예비입주자 모집"]


@pytest.mark.parametrize(
    ("conditions", "expected"),
    [
        ({"max_area": 84}, ["059.9800A", "084.9904B"]),  # 84는 84.99㎡도 포함
        ({"max_area": 84.5}, ["059.9800A"]),
        ({"min_area": 60}, ["084.9904B"]),
        ({"max_price": 985_000_000}, ["059.9800A", "084.9904B"]),  # 분양가를 모르면 남긴다
        ({"max_price": 900_000_000}, ["084.9904B"]),
        ({"max_area": 60, "max_price": 900_000_000}, []),  # 한 주택형이 함께 만족해야 한다
    ],
)
def test_fitting_types(client, conditions, expected):
    types = client.house_types("2027000011", kind="apt")
    assert [t.house_type for t in fitting_types(types, **conditions)] == expected


def test_filter_by_type_keeps_notices_without_type_data(client):
    found = client.notices(month="2027-01", kinds=["apt"], region="서울")
    fits = filter_notices(client, found, max_area=60)
    assert [t.house_type for t in fits[0].house_types] == ["059.9800A"]
    assert filter_notices(client, found, min_area=100) == []
    empty = dataclasses.replace(found[0], house_manage_no="2027000099")
    client.house_types_many = lambda _n: {"2027000099": []}
    assert filter_notices(client, [empty], min_area=100)[0].house_types == ()


def test_reversed_area_range_is_an_error(client):
    with pytest.raises(ValueError, match="하한이 상한보다"):
        filter_notices(client, [], min_area=85, max_area=59)


def test_house_types_many_uses_one_request_when_there_are_many(client):
    notice = client.notices(month="2027-01", kinds=["apt"])[0]
    many = [dataclasses.replace(notice, house_manage_no=f"20270000{n}") for n in range(11, 18)]
    found = client.house_types_many(many)
    calls = types_called(client.server)
    assert [c["cond[HOUSE_MANAGE_NO::GTE]"] for c in calls] == ["2027000011"]
    assert len(found["2027000011"]) == 2 and found["2027000017"] == []


def test_exclusive_area_column_wins_over_the_name():
    row = {"HOUSE_MANAGE_NO": "2027950001", "TP": "119OA", "EXCLUSE_AR": "84.9800", "SUPLY_AMOUNT": "77,890"}
    assert house_type_from_row(row).exclusive_area_m2 == 84.98
    assert house_type_from_row({**row, "EXCLUSE_AR": None}).exclusive_area_m2 == 119.0


def test_cli_cheongyak_conditions_and_calendar(monkeypatch, make_http, tmp_path, capsys):
    monkeypatch.setattr(cli, "ApplyhomeClient", lambda **_kw: ApplyhomeClient(http=make_http(routes)[0]))
    out = tmp_path / "청약.ics"
    args = ["cheongyak", "--month", "2027-01", "--kind", "apt", "--place", "가상구", "--format", "json"]
    assert cli.main([*args, "--ics", str(out)]) == 0
    printed = capsys.readouterr()
    assert "2027000011" in printed.out and "2027000012" not in printed.out
    assert "공고 1건" in printed.err
    assert out.read_bytes().count(b"BEGIN:VEVENT\r\n") == 4
    assert cli.main([*args, "--min-area", "200", "--ics", str(tmp_path / "none.ics")]) == 1
    assert "일정이 없습니다" in capsys.readouterr().err
    assert not (tmp_path / "none.ics").exists()
