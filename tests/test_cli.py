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
        # 명령이 끝나면 클라이언트를 닫으므로, main()을 여러 번 부르는 테스트를 위해 매번 새로 만든다.
        servers = []

        def factory(**_kw):
            http, server = make_http(handler)
            servers.append(server)
            return cls(http=http)

        monkeypatch.setattr(cli, name, factory)
        return servers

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


@pytest.mark.parametrize(
    ("command", "args"),
    [
        ("cheongyak", ["--month", "2027-01"]),
        ("types", ["1"]),
        ("competition", ["1"]),
        ("scores", ["1"]),
        ("lh", ["--month", "2027-01"]),
        ("onbid", []),
        ("onbid-results", ["--month", "2027-01"]),
    ],
)
def test_api_failure_exits_1_on_stderr(fake_clients, capsys, command, args):
    def denied(_request):
        return httpx.Response(403, json={"msg": "offline failure"})

    fake_clients("ApplyhomeClient", ApplyhomeClient, denied)
    fake_clients("LhClient", LhClient, denied)
    fake_clients("OnbidClient", OnbidClient, denied)
    assert cli.main([command, *args]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err


@pytest.mark.parametrize("command", ["lh", "onbid", "onbid-results"])
def test_only_new_second_run_is_empty(fake_clients, capsys, tmp_path, command):
    fake_clients("LhClient", LhClient, lh_routes)
    fake_clients("OnbidClient", OnbidClient, lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    args = [command, "--month", "2027-01", "--format", "json", "--only-new", str(tmp_path / "seen.json")]
    if command == "onbid":
        args.remove("--month")
        args.remove("2027-01")
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == []


@pytest.mark.parametrize("value", ["0", "-1"])
def test_limit_must_be_positive(capsys, value):
    with pytest.raises(SystemExit) as info:
        cli.main(["onbid", "--limit", value])
    assert info.value.code == 2


def test_unwritable_only_new_file_is_a_short_error(fake_clients, capsys, tmp_path):
    fake_clients("LhClient", LhClient, lh_routes)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert cli.main(["lh", "--month", "2027-01", "--only-new", str(blocker / "seen.json")]) == 1
    assert capsys.readouterr().err.startswith("오류:")
