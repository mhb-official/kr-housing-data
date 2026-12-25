from datetime import date

import httpx
import pytest

from kr_housing_data.errors import ApiError
from kr_housing_data.lh import LhClient, NoticeType

from .conftest import load


def routes(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("getLeaseNoticeDtlInfo1"):
        return httpx.Response(200, json=load("lh_detail.json"))
    return httpx.Response(200, json=load("lh_list.json"))


def test_notices_parse_and_filter_params(make_http):
    http, server = make_http(routes)
    notices = LhClient(http=http).notices(date(2027, 1, 1), date(2027, 1, 31), types=["임대"], region="경기도")
    params = server.params()
    assert params["PAN_ST_DT"] == "20270101" and params["PAN_ED_DT"] == "20270131"
    assert params["UPP_AIS_TP_CD"] == "06" and params["CNP_CD"] == "41"
    assert params["ServiceKey"] == "test-key-not-real"
    first = notices[0]
    assert first.pan_id == "0000060001"
    assert first.type is NoticeType.RENTAL
    assert first.region == "경기"
    assert first.posted_on == date(2027, 1, 12) and first.closes_on == date(2027, 1, 30)
    assert first.detail_url.startswith("https://")
    assert first.is_open and not notices[1].is_open


def test_open_notices_are_found_by_status(make_http, monkeypatch):
    monkeypatch.setattr("kr_housing_data.lh.client.today_kst", lambda: date(2027, 1, 14))

    def echo(request):
        body = load("lh_list.json")
        body[0]["dsSch"][0].update({k: request.url.params[k] for k in ("PAN_ST_DT", "PAN_ED_DT")})
        return httpx.Response(200, json=body)

    http, server = make_http(echo)
    found = LhClient(http=http).open_notices(types=iter(["임대", "분양"]), region="경기")
    assert [n.pan_id for n in found] == ["0000060001"]  # 접수마감은 빼고, 여러 번 나와도 하나로
    asked = [server.params(i) for i in range(len(server.requests))]
    assert [(q["PAN_SS"], q["UPP_AIS_TP_CD"]) for q in asked] == [
        (status, code) for status in ("공고중", "정정공고중", "접수중") for code in ("06", "05")
    ]
    assert {(q["PAN_ST_DT"], q["PAN_ED_DT"], q["CNP_CD"]) for q in asked} == {("20240115", "20270114", "41")}


def test_date_condition_echo_is_checked(make_http):
    def ignored(_request):
        body = load("lh_list.json")
        body[0]["dsSch"][0]["PAN_ST_DT"] = "20261101"
        return httpx.Response(200, json=body)

    http, _ = make_http(ignored)
    with pytest.raises(ApiError, match="날짜 조건"):
        LhClient(http=http).notices(date(2027, 1, 1), date(2027, 1, 31))


def test_failure_code(make_http):
    http, _ = make_http(lambda _r: httpx.Response(200, json=[{"resHeader": [{"SS_CODE": "N"}]}]))
    with pytest.raises(ApiError):
        LhClient(http=http).notices(date(2027, 1, 1))


def test_detail_attachments_and_reception(make_http):
    http, server = make_http(routes)
    client = LhClient(http=http)
    notice = client.notices(date(2027, 1, 1), date(2027, 1, 31))[0]
    detail = client.detail(notice)
    assert server.params()["SPL_INF_TP_CD"] == "063"
    assert [a.file_id for a in detail.attachments] == ["61234567", "61234568", "61234569"]
    assert detail.notice_pdf().name == "가상지구 모집공고문.pdf"
    # 사전청약 당첨자 전용 접수는 빠진다.
    assert (detail.reception_start, detail.reception_end) == (date(2027, 1, 20), date(2027, 1, 22))


def test_unknown_region():
    with pytest.raises(ValueError):
        LhClient(service_key="x").notices(date(2027, 1, 1), region="화성")


def test_merged_gwangju_jeonnam_region():
    from kr_housing_data.lh.client import notice_from_row

    assert notice_from_row({"PAN_ID": "1", "CNP_CD_NM": "전남광주통합특별시"}).region == "광주·전남"
    assert notice_from_row({"PAN_ID": "2", "CNP_CD_NM": "전라남도"}).region == "전남"
    assert notice_from_row({"PAN_ID": "3", "CNP_CD_NM": "서울특별시 외"}).region == "서울 외"
    assert notice_from_row({"PAN_ID": "4", "CNP_CD_NM": "전국"}).region == "전국"


@pytest.mark.parametrize("region", ["광주", "전남", "광주·전남", "전남광주통합특별시"])
def test_gwangju_jeonnam_region_code(make_http, region):
    http, server = make_http(routes)
    LhClient(http=http).notices(date(2027, 1, 1), date(2027, 1, 31), region=region)
    assert server.params()["CNP_CD"] == "12"
