from datetime import date, datetime

import httpx
import pytest

from kr_housing_data.errors import ApiError, ServiceKeyError
from kr_housing_data.onbid import OnbidClient, PropertyType

from .conftest import load


def test_items_parse_units_and_params(make_http):
    http, server = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    items = OnbidClient(http=http).items(
        region="서울",
        bid_start=date(2027, 1, 1),
        bid_end=date(2027, 1, 31),
        property_types=["압류재산"],
        min_price=100_000_000,
    )
    params = server.params()
    assert params["lctnSdnm"] == "서울특별시"
    assert params["prptDivCd"] == "0007"
    assert params["pvctTrgtYn"] == "N"
    assert params["bidPrdYmdStart"] == "20270101" and params["bidPrdYmdEnd"] == "20270131"
    assert params["lowstBidPrcStart"] == "100000000"
    assert params["resultType"] == "json"
    first, second = items
    assert first.sido == "서울" and first.location == "서울 가상구 가상동"
    assert first.usage == "부동산 > 토지 > 대지"
    assert first.appraised_won == 512_000_000 and first.min_bid_won == 409_600_000
    assert first.min_bid_ratio == 80.0
    assert first.bid_start == datetime(2027, 1, 11, 10, 0)
    assert first.land_m2 == 132.5 and first.failed_count == 2
    assert second.min_bid_won is None and second.min_bid_text == "비공개"
    assert second.appraised_won is None


def test_default_property_types_exclude_unused_goods(make_http):
    http, server = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    OnbidClient(http=http).items()
    sent = server.params()["prptDivCd"].split(",")
    assert PropertyType.UNUSED_GOODS.value not in sent
    assert len(sent) == 9


def test_single_item_and_no_data(make_http):
    single = {"header": {"resultCode": "00"}, "body": {"items": {"item": {"cltrMngNo": "A"}}, "totalCount": 1}}
    http, _ = make_http(lambda _r: httpx.Response(200, json=single))
    assert [i.cltr_mng_no for i in OnbidClient(http=http).items()] == ["A"]
    nodata = {"header": {"resultCode": "03", "resultMsg": "NODATA_ERROR"}, "body": {}}
    http, _ = make_http(lambda _r: httpx.Response(200, json=nodata))
    assert OnbidClient(http=http).items() == []


def test_error_codes(make_http):
    bad_key = {"header": {"resultCode": "30", "resultMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR"}}
    http, _ = make_http(lambda _r: httpx.Response(200, json=bad_key))
    with pytest.raises(ServiceKeyError):
        OnbidClient(http=http).items()
    bad_param = {"header": {"resultCode": "11", "resultMsg": "NO_MANDATORY_REQUEST_PARAMETERS_ERROR"}}
    http, _ = make_http(lambda _r: httpx.Response(200, json=bad_param))
    with pytest.raises(ApiError, match="11"):
        OnbidClient(http=http).items()


def test_xml_response_is_supported(make_http):
    xml = (
        "<response><header><resultCode>00</resultCode><resultMsg>NORMAL_CODE</resultMsg></header>"
        "<body><items><item><cltrMngNo>X-1</cltrMngNo><apslEvlAmt>1000</apslEvlAmt></item></items>"
        "<totalCount>1</totalCount></body></response>"
    )
    http, _ = make_http(lambda _r: httpx.Response(200, text=xml))
    items = OnbidClient(http=http).items()
    assert items[0].cltr_mng_no == "X-1" and items[0].appraised_won == 1000


def test_limit_and_paging(make_http):
    def paged(request):
        page = int(request.url.params["pageNo"])
        rows = [{"cltrMngNo": f"{page}-{i}"} for i in range(100)]
        return httpx.Response(
            200, json={"header": {"resultCode": "00"}, "body": {"items": {"item": rows}, "totalCount": 250}}
        )

    http, server = make_http(paged)
    assert len(OnbidClient(http=http).items(limit=150)) == 150
    assert len(server.requests) == 2


def test_detail_and_bid_results(make_http):
    def routes(request):
        if request.url.path.endswith("getRlstDtlInf2"):
            row = {
                "cltrMngNo": "2026-01234-001",
                "zadrNm": "서울특별시 가상구 가상동 12-3",
                "cltrRadr": "서울특별시 가상구 가상로 1",
                "utlzPscdCont": "나대지",
                "potoUrlList": [{"urlAdr": "https://example.test/1.jpg"}],
            }
        else:
            row = {
                "cltrMngNo": "2026-01234-001",
                "apslEvlAmt": 512000000,
                "scfbAmt": "455,000,000",
                "cltrOpbdDt": "202701140900",
                "apslPrcCtrsScfbPrcRto": "88.87",
                "vldBddrNope": "7",
            }
        return httpx.Response(
            200, json={"header": {"resultCode": "00"}, "body": {"items": {"item": [row]}, "totalCount": 1}}
        )

    http, server = make_http(routes)
    client = OnbidClient(http=http)
    detail = client.detail("2026-01234-001", "1234567")
    assert server.params()["pbctCdtnNo"] == "1234567"
    assert detail.road_address.endswith("가상로 1") and detail.photo_urls == ["https://example.test/1.jpg"]
    results = client.bid_results(date(2027, 1, 14))
    params = server.params()
    assert params["cltrTypeCd"] == "0001" and params["opbdDtStart"] == params["opbdDtEnd"] == "20270114"
    assert results[0].winning_bid_won == 455_000_000 and results[0].winning_ratio == 88.87
    assert results[0].valid_bidders == 7 and results[0].opened_at == datetime(2027, 1, 14, 9, 0)


@pytest.mark.parametrize("region", ["광주", "광주광역시", "전남", "전라남도", "광주·전남", "전남광주통합특별시"])
def test_gwangju_jeonnam_uses_merged_name(make_http, region):
    http, server = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    OnbidClient(http=http).items(region=region, limit=1)
    assert server.params()["lctnSdnm"] == "전남광주통합특별시"


@pytest.mark.parametrize("limit", [0, -5])
def test_non_positive_limit_returns_nothing(make_http, limit):
    http, server = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    assert OnbidClient(http=http).items(limit=limit) == []
    assert server.requests == []


def test_key_error_body_is_not_cached(make_http):
    from kr_housing_data.cache import MemoryCache

    denied = {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED"}}
    bodies = iter([denied, load("onbid_list.json")])
    http, server = make_http(lambda _r: httpx.Response(200, json=next(bodies)), cache=MemoryCache())
    client = OnbidClient(http=http)
    with pytest.raises(ServiceKeyError):
        client.items(limit=1)
    assert len(client.items(limit=1)) == 1
    assert len(server.requests) == 2


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"resultCode": "99", "resultMsg": "UNKNOWN_ERROR"}, "99 UNKNOWN_ERROR"),
        ({"response": {"header": {}, "error": {"errCode": "10", "errMsg": "INVALID PARAM"}}}, "10 INVALID PARAM"),
        ({"response": {"header": {}, "body": {}}}, "받은 칸: body, header"),
    ],
)
def test_error_without_header_code_still_says_why(make_http, body, expected):
    http, _ = make_http(lambda _r: httpx.Response(200, json=body))
    with pytest.raises(ApiError) as info:
        OnbidClient(http=http).items(limit=1)
    assert expected in str(info.value)


def test_top_level_no_data_code_is_empty(make_http):
    http, _ = make_http(lambda _r: httpx.Response(200, json={"resultCode": "03", "resultMsg": "NODATA_ERROR"}))
    assert OnbidClient(http=http).items(limit=1) == []


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"usage": "주거용건물"}, {"cltrUsgMclsCtgrNm": "주거용건물"}),
        ({"usage": "부동산"}, {"cltrUsgLclsCtgrNm": "부동산"}),
        (
            {"usage": "주거용건물", "usage_detail": "아파트"},
            {"cltrUsgMclsCtgrNm": "주거용건물", "cltrUsgSclsCtgrNm": "아파트"},
        ),
    ],
)
def test_usage_goes_to_middle_class(make_http, kwargs, expected):
    # 실제 API: 대분류는 "부동산" 하나뿐이고, 주거용건물·토지는 중분류(2026-12 확인).
    http, server = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    OnbidClient(http=http).items(limit=1, **kwargs)
    params = server.params()
    for name, value in expected.items():
        assert params[name] == value
    for name in {"cltrUsgLclsCtgrNm", "cltrUsgMclsCtgrNm", "cltrUsgSclsCtgrNm"} - set(expected):
        assert name not in params
