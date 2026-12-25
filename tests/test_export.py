from datetime import date

import httpx

from kr_housing_data import to_dataframe, to_records
from kr_housing_data.applyhome import ApplyhomeClient
from kr_housing_data.onbid import OnbidClient

from .conftest import load
from .test_applyhome import routes


def test_records_and_dataframe(make_http):
    http, _ = make_http(routes)
    notices = ApplyhomeClient(http=http).notices(month="2027-01", kinds=["apt"])
    records = to_records(notices)
    assert records[0]["kind"] == "apt"
    assert records[0]["announced_on"] == date(2027, 1, 8)
    assert "raw" not in records[0]
    assert "raw" in to_records(notices, include_raw=True)[0]
    frame = to_dataframe(notices)
    assert len(frame.drop_duplicates()) == len(frame)  # 접수 단계 칸이 있어도 중복을 지울 수 있다
    assert frame["stages"].iloc[0][0].name == "특별공급"
    assert list(frame["house_manage_no"]) == ["2027000011", "2027000012"]


def test_nested_item_is_flattened(make_http):
    http, _ = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    records = to_records(OnbidClient(http=http).items())
    assert records[0]["location"] == "서울 가상구 가상동"
    assert records[0]["appraised_won"] == 512_000_000
