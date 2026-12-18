from datetime import date, datetime

from kr_housing_data import _parse as p
from kr_housing_data.regions import normalize_sido


def test_dates_in_many_shapes():
    assert p.to_date("2026-11-20") == date(2026, 11, 20)
    assert p.to_date("20261120") == date(2026, 11, 20)
    assert p.to_date("2026.11.20") == date(2026, 11, 20)
    assert p.to_date("202611201000") == date(2026, 11, 20)
    assert p.to_date("") is None
    assert p.to_date(None) is None
    assert p.to_date("2026-13-40") is None


def test_datetimes_and_ranges():
    assert p.to_datetime("202611201030") == datetime(2026, 11, 20, 10, 30)
    assert p.to_datetime("2026-11-20 10:30") == datetime(2026, 11, 20, 10, 30)
    assert p.all_dates("2026.09.14 10:00 ~ 2026.09.15 17:00") == [date(2026, 9, 14), date(2026, 9, 15)]


def test_numbers_and_units():
    assert p.to_int("1,024") == 1024
    assert p.to_int("320세대") == 320
    assert p.to_int("") is None
    assert p.manwon_to_won("98,500") == 985_000_000
    assert p.manwon_to_won("0") is None
    assert p.area_from_house_type("084.9904A") == 84.9904
    assert p.area_from_house_type("") is None
    assert p.flag("Y") is True and p.flag("n") is False and p.flag("") is None


def test_sido_names():
    assert normalize_sido("서울특별시") == "서울"
    assert normalize_sido("경기도 화성시 동탄") == "경기"
    assert normalize_sido("Seoul") == "서울"
    assert normalize_sido("전라북도") == "전북"
    assert normalize_sido("어딘가") == ""


def test_merged_gwangju_jeonnam_region():
    from kr_housing_data.regions import normalize_sido, same_sido

    assert normalize_sido("전남광주통합특별시") == "광주·전남"
    assert normalize_sido("전남광주통합특별시 북구 …") == "광주·전남"
    assert normalize_sido("광주광역시") == "광주"
    assert normalize_sido("전라남도 여수시") == "전남"
    assert same_sido("광주", "전남광주통합특별시") and same_sido("전남", "광주·전남")
    assert not same_sido("서울", "광주·전남")
    assert not same_sido("광주", "전남")


def test_date_edge_cases():
    from datetime import date, datetime

    from kr_housing_data._parse import to_date, to_datetime

    assert to_date("202611") is None
    assert to_date("2026-12-5") == date(2026, 12, 5)
    assert to_datetime("2026-12-5 10:00:00") == datetime(2026, 12, 5, 10, 0)
    assert to_datetime("2026.9.5 9:30") == datetime(2026, 9, 5, 9, 30)
    assert to_datetime("202611201000") == datetime(2026, 11, 20, 10, 0)
    assert to_datetime("2026-11-20") == datetime(2026, 11, 20)


def test_text_unescapes_html_entities():
    from kr_housing_data import _parse as p

    url = "https://example.invalid/a.do?houseManageNo=1&amp;pblancNo=2"
    assert p.text(f" {url} ") == "https://example.invalid/a.do?houseManageNo=1&pblancNo=2"
    assert p.text("A&amp;B 아파트") == "A&B 아파트"
    assert p.text("R&D") == "R&D"
