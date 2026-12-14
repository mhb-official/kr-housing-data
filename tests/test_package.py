import kr_housing_data


def test_version_is_exposed():
    assert kr_housing_data.__version__ == "0.1.0"
