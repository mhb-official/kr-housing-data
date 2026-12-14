import kr_housing_data


def test_version_is_exposed():
    from importlib.metadata import version

    assert kr_housing_data.__version__ == version("kr-housing-data")
