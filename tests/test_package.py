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
