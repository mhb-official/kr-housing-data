import json

import httpx
import pytest

from kr_housing_data import cli
from kr_housing_data.applyhome import ApplyhomeClient
from kr_housing_data.lh import LhClient
from kr_housing_data.onbid import OnbidClient

from .conftest import load
from .test_applyhome import routes as applyhome_routes
from .test_lh import routes as lh_routes


@pytest.fixture
def fake_clients(monkeypatch, make_http):
    def install(name, cls, handler):
        http, server = make_http(handler)
        monkeypatch.setattr(cli, name, lambda **_kw: cls(http=http))
        return server

    return install


def test_cheongyak_table(fake_clients, capsys):
    fake_clients("ApplyhomeClient", ApplyhomeClient, applyhome_routes)
    assert cli.main(["cheongyak", "--month", "2027-01", "--region", "서울", "--kind", "apt"]) == 0
    out = capsys.readouterr().out
    assert "주택관리번호" in out and "가상동 예시아파트" in out and "경기 예시마을" not in out


def test_cheongyak_json(fake_clients, capsys):
    fake_clients("ApplyhomeClient", ApplyhomeClient, applyhome_routes)
    cli.main(["cheongyak", "--month", "2027-01", "--kind", "apt", "--format", "json"])
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["announced_on"] == "2027-01-08"
    assert "raw" not in rows[0]


def test_competition_csv(fake_clients, capsys):
    fake_clients("ApplyhomeClient", ApplyhomeClient, applyhome_routes)
    cli.main(["competition", "2027000011", "--format", "csv"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("house_type,rank,residence")
    assert lines[1] == "059.9800A,1,해당지역,120,3600,30.0,30.00"


def test_lh(fake_clients, capsys):
    fake_clients("LhClient", LhClient, lh_routes)
    assert cli.main(["lh", "--month", "2027-01", "--type", "임대"]) == 0
    assert "국민임대" in capsys.readouterr().out


def test_onbid_shows_location_property(fake_clients, capsys):
    fake_clients("OnbidClient", OnbidClient, lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    cli.main(["onbid", "--region", "서울", "--format", "json"])
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["location"] == "서울 가상구 가상동"


def test_errors_are_short(monkeypatch, capsys):
    monkeypatch.delenv("KR_HOUSING_SERVICE_KEY", raising=False)
    monkeypatch.delenv("DATA_GO_KR_SERVICE_KEY", raising=False)
    assert cli.main(["cheongyak", "--month", "2027-01"]) == 1
    assert "서비스 키" in capsys.readouterr().err


def test_bad_month(fake_clients, capsys):
    fake_clients("ApplyhomeClient", ApplyhomeClient, applyhome_routes)
    assert cli.main(["cheongyak", "--month", "2027"]) == 1
