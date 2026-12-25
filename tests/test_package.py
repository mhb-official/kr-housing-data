import kr_housing_data


def test_version_is_exposed():
    from importlib.metadata import version

    assert kr_housing_data.__version__ == version("kr-housing-data")


def test_server_json_matches_package_version():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "bump_version.py"
    spec = importlib.util.spec_from_file_location("bump_version", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert set(module.versions().values()) == {kr_housing_data.__version__}


def test_alert_template_installs_this_minor_version():
    import re
    from pathlib import Path

    template = Path(__file__).resolve().parent.parent / "examples" / "github-actions" / "krhousing-alert.yml"
    major, minor = (int(x) for x in kr_housing_data.__version__.split(".")[:2])
    found = re.search(r"kr-housing-data>=(\d+)\.(\d+)(?:\.\d+)?,<(\d+)\.(\d+)", template.read_text("utf-8"))
    assert found, "알림 템플릿에 설치 버전 범위가 없습니다"
    assert tuple(map(int, found.groups())) == (major, minor, major, minor + 1)
