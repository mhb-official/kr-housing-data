import json
from dataclasses import dataclass

import pytest

from kr_housing_data import SeenStore, cli, item_key
from kr_housing_data.applyhome import ApplyhomeClient

from .test_applyhome import routes as applyhome_routes


@dataclass
class Notice:
    house_manage_no: str
    pblanc_no: str


@dataclass
class Lh:
    pan_id: str


@dataclass
class Item:
    cltr_mng_no: str
    pbct_cdtn_no: str


@dataclass
class Result:
    item: Item
    opened_at: object = None


def test_item_key_per_type():
    assert item_key(Notice("2027000001", "2027000001")) == "applyhome:2027000001:2027000001"
    assert item_key(Lh("LN-1")) == "lh:LN-1"
    assert item_key(Item("2026-0100-1", "77")) == "onbid:2026-0100-1:77"
    assert item_key(Result(Item("2026-0100-1", "77"))) == "onbid-result:2026-0100-1:77"
    with pytest.raises(TypeError):
        item_key(object())


def test_filter_new_remembers_across_instances(tmp_path):
    path = tmp_path / "state" / "seen.json"
    first = SeenStore(path).filter_new([Lh("a"), Lh("b"), Lh("a")])
    assert [n.pan_id for n in first] == ["a", "b"]
    second = SeenStore(path).filter_new([Lh("b"), Lh("c")])
    assert [n.pan_id for n in second] == ["c"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1 and set(data["keys"]) == {"lh:a", "lh:b", "lh:c"}
    assert not list(path.parent.glob("*.tmp"))


def test_new_does_not_record(tmp_path):
    store = SeenStore(tmp_path / "seen.json")
    assert store.new([Lh("a")]) == [Lh("a")]
    assert len(store) == 0 and not (tmp_path / "seen.json").exists()


def test_max_keys_forgets_oldest(tmp_path):
    store = SeenStore(tmp_path / "seen.json", max_keys=2)
    store.mark([Lh("a")])
    store._seen["lh:a"] = "2000-01-01T00:00:00+00:00"
    store.mark([Lh("b"), Lh("c")])
    assert "lh:a" not in store and len(store) == 2


def test_corrupt_file_is_reported(tmp_path):
    path = tmp_path / "seen.json"
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="기록 파일"):
        SeenStore(path)


def test_custom_key(tmp_path):
    store = SeenStore(tmp_path / "seen.json")
    assert store.filter_new(["x", "y"], key=str) == ["x", "y"]
    assert store.filter_new(["x", "z"], key=str) == ["z"]


def test_cli_only_new(monkeypatch, make_http, capsys, tmp_path):
    monkeypatch.setattr(cli, "ApplyhomeClient", lambda **_kw: ApplyhomeClient(http=make_http(applyhome_routes)[0]))
    state = str(tmp_path / "seen.json")
    args = ["cheongyak", "--month", "2027-01", "--kind", "apt", "--format", "json", "--only-new", state]
    assert cli.main(args) == 0
    assert len(json.loads(capsys.readouterr().out)) > 0
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_failed_save_keeps_old_file_and_removes_temp(monkeypatch, tmp_path):
    import kr_housing_data.seen as seen_module

    path = tmp_path / "seen.json"
    SeenStore(path).mark([Lh("a")])
    original = path.read_bytes()

    def fail_replace(_source, _destination):
        raise OSError("disk failure")

    monkeypatch.setattr(seen_module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="disk failure"):
        SeenStore(path).mark([Lh("b")])
    monkeypatch.undo()

    assert path.read_bytes() == original
    assert "lh:a" in SeenStore(path) and "lh:b" not in SeenStore(path)
    assert [p.name for p in tmp_path.iterdir()] == ["seen.json"]
