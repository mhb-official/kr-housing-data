import httpx
import pytest

from kr_housing_data._key import resolve_service_key
from kr_housing_data.cache import FileCache, MemoryCache
from kr_housing_data.errors import ApiError, RateLimitError, ServiceKeyError

GATEWAY_KEY_ERROR = """<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>
<returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg><returnReasonCode>30</returnReasonCode>
</cmmMsgHeader></OpenAPI_ServiceResponse>"""


def test_retries_then_succeeds(make_http):
    calls = {"n": 0}

    def flaky(_request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"ok": True})

    waits = []
    http, _ = make_http(flaky, sleep=waits.append, backoff=1.0)
    assert http.get("https://example.test/a", {}) == {"ok": True}
    assert waits == [1.0, 2.0]


def test_gives_up_after_max_retries(make_http):
    http, server = make_http(lambda _r: httpx.Response(429, text="slow down"), max_retries=2)
    with pytest.raises(RateLimitError):
        http.get("https://example.test/a", {})
    assert len(server.requests) == 3


def test_transport_error_message_hides_key(make_http):
    def boom(request):
        raise httpx.ConnectError("failed", request=request)

    http, _ = make_http(boom, max_retries=0)
    with pytest.raises(ApiError) as info:
        http.get("https://example.test/a", {"q": 1})
    assert "test-key-not-real" not in str(info.value)
    assert "ConnectError" in str(info.value)


def test_gateway_json_key_error_as_seen_live(make_http):
    # 2026-12-14 apis.data.go.kr(LH·온비드)에 잘못된 키로 요청했을 때 실제로 온 응답 그대로.
    body = {
        "OpenAPI_ServiceResponse": {
            "cmmMsgHeader": {
                "errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                "returnAuthMsg": "등록되지 않은 서비스키",
                "returnReasonCode": "30",
            }
        }
    }
    http, _ = make_http(lambda _r: httpx.Response(403, json=body))
    with pytest.raises(ServiceKeyError, match="등록되지 않은 서비스키"):
        http.get("https://example.test/a", {})


def test_gateway_limit_error(make_http):
    body = {"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "SERVICE ERROR", "returnReasonCode": "22"}}}
    http, _ = make_http(lambda _r: httpx.Response(200, json=body))
    with pytest.raises(RateLimitError):
        http.get("https://example.test/a", {})


def test_gateway_xml_key_error(make_http):
    http, _ = make_http(lambda _r: httpx.Response(200, text=GATEWAY_KEY_ERROR))
    with pytest.raises(ServiceKeyError):
        http.get("https://example.test/a", {})


def test_odcloud_401(make_http):
    http, _ = make_http(lambda _r: httpx.Response(401, json={"code": -4, "msg": "등록되지 않은 인증키 입니다."}))
    with pytest.raises(ServiceKeyError) as info:
        http.get("https://example.test/a", {})
    assert "등록되지 않은" in str(info.value)


def test_xml_body_becomes_dict(make_http):
    xml = "<response><body><items><item><a>1</a></item><item><a>2</a></item></items></body></response>"
    http, _ = make_http(lambda _r: httpx.Response(200, text=xml))
    body = http.get("https://example.test/a", {})
    assert body == {"response": {"body": {"items": {"item": [{"a": "1"}, {"a": "2"}]}}}}


def test_memory_cache_skips_second_request(make_http):
    http, server = make_http(lambda _r: httpx.Response(200, json={"n": 1}), cache=MemoryCache())
    http.get("https://example.test/a", {"x": 1})
    http.get("https://example.test/a", {"x": 1})
    http.get("https://example.test/a", {"x": 2})
    assert len(server.requests) == 2


def test_file_cache_round_trip(tmp_path):
    cache = FileCache(tmp_path, ttl=None)
    assert cache.get("k") is None
    cache.set("k", {"한글": [1, 2]})
    assert cache.get("k") == {"한글": [1, 2]}


def test_service_key_from_env(monkeypatch):
    monkeypatch.delenv("KR_HOUSING_SERVICE_KEY", raising=False)
    monkeypatch.delenv("DATA_GO_KR_SERVICE_KEY", raising=False)
    with pytest.raises(ServiceKeyError):
        resolve_service_key()
    monkeypatch.setenv("DATA_GO_KR_SERVICE_KEY", "abc%2Bdef%3D%3D")
    assert resolve_service_key() == "abc+def=="
    assert resolve_service_key("direct") == "direct"


def test_real_network_is_blocked_in_tests():
    from kr_housing_data._http import HttpClient

    http = HttpClient("k", max_retries=0, sleep=lambda _s: None)
    with pytest.raises(AssertionError, match="실제 네트워크"):
        http.get("https://api.odcloud.kr/api/x", {})


def test_service_key_is_redacted_from_httpx_logs(make_http, caplog):
    import logging

    http, _ = make_http(lambda _r: httpx.Response(200, json={"ok": True}))
    with caplog.at_level(logging.INFO, logger="httpx"):
        http.get("https://example.test/a", {"page": 1})
        http.get("https://example.test/b", {"page": 1}, key_param="ServiceKey")
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "HTTP Request" in text
    assert "test-key-not-real" not in text
    assert "serviceKey=***" in text and "ServiceKey=***" in text


def test_redact():
    from kr_housing_data._http import redact

    assert redact("GET https://x/y?serviceKey=abc%2B1&page=2") == "GET https://x/y?serviceKey=***&page=2"
    for url, shown in [
        ("https://api.telegram.org/bot111:TOKEN/sendMessage", "https://api.telegram.org/bot***/sendMessage"),
        ("https://discord.com/api/webhooks/1/TOKEN", "https://discord.com/api/webhooks/***"),
        ("https://hooks.slack.com/services/T/B/TOKEN", "https://hooks.slack.com/***"),
    ]:
        assert redact(f'POST {url} "HTTP/1.1 200 OK"') == f'POST {shown} "HTTP/1.1 200 OK"'


def test_xml_with_doctype_is_rejected(make_http):
    bomb = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><r>&a;</r>'
    http, _ = make_http(lambda _r: httpx.Response(200, text=bomb))
    with pytest.raises(ApiError, match="DOCTYPE"):
        http.get("https://example.test/a", {})


def test_memory_cache_is_bounded():
    cache = MemoryCache(ttl=None, max_items=3)
    for i in range(5):
        cache.set(str(i), i)
    assert [cache.get(str(i)) for i in range(5)] == [None, None, 2, 3, 4]


def test_doctype_after_long_comment_is_rejected(make_http):
    xml = "<!--" + "x" * 2100 + "--><!DOCTYPE r><r>ok</r>"
    http, _ = make_http(lambda _r: httpx.Response(200, text=xml))
    with pytest.raises(ApiError, match="DOCTYPE"):
        http.get("https://example.test/a", {})


@pytest.mark.parametrize(
    ("header", "expected"),
    [("7", 7.0), ("0", 0.5), ("999", 60.0), ("Wed, 21 Oct 2026 07:28:00 GMT", 0.5), ("nan", 0.5), ("-3", 0.5)],
)
@pytest.mark.parametrize("status", [429, 503])
def test_retry_after_is_respected_and_capped(make_http, status, header, expected):
    waits: list[float] = []

    def handler(request):
        if not waits:
            return httpx.Response(status, headers={"Retry-After": header})
        return httpx.Response(200, json={"ok": True})

    http, server = make_http(handler, sleep=waits.append, backoff=0.5)
    assert http.get("https://example.test/a", {}) == {"ok": True}
    assert waits == [expected]
    assert len(server.requests) == 2


def test_retry_after_applies_only_to_the_next_wait(make_http):
    waits: list[float] = []
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(503), httpx.Response(200, json={"ok": 1})]
    )
    http, _ = make_http(lambda _r: next(responses), sleep=waits.append, backoff=0.5)
    assert http.get("https://example.test/a", {}) == {"ok": 1}
    assert waits == [7.0, 1.0]


@pytest.mark.parametrize("failure", ["transport", 429, 503])
def test_retry_exhaustion_keeps_error_hides_key_and_does_not_cache(make_http, failure):
    waits: list[float] = []
    cache = MemoryCache()

    def handler(request):
        if failure == "transport":
            raise httpx.ReadTimeout("serviceKey=test-key-not-real", request=request)
        return httpx.Response(failure, text="busy")

    http, server = make_http(handler, max_retries=2, backoff=1, sleep=waits.append, cache=cache)
    expected = RateLimitError if failure == 429 else ApiError
    for _ in range(2):
        with pytest.raises(expected) as info:
            http.get("https://example.test/a", {})
        assert "test-key-not-real" not in str(info.value)
        assert info.value.status_code == (None if failure == "transport" else failure)
    assert waits == [1, 2, 1, 2]
    assert len(server.requests) == 6


@pytest.mark.parametrize(
    ("status", "text", "error", "match"),
    [
        (401, "<html>denied</html>", ServiceKeyError, "HTTP 401"),
        (403, "{broken", ServiceKeyError, "HTTP 403"),
        (400, "bad request", ApiError, "400"),
        (200, "", ApiError, "빈 응답"),
        (200, "{broken", ApiError, "JSON"),
        (200, "<broken>", ApiError, "XML"),
        (200, "not JSON or XML", ApiError, "형식"),
        (
            200,
            "<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>22</returnReasonCode>"
            "</cmmMsgHeader></OpenAPI_ServiceResponse>",
            RateLimitError,
            "한도",
        ),
    ],
)
def test_nonretryable_response_errors(make_http, status, text, error, match):
    http, server = make_http(lambda _r: httpx.Response(status, text=text))
    with pytest.raises(error, match=match):
        http.get("https://example.test/a", {})
    assert len(server.requests) == 1


def test_per_second_limit_is_retried(make_http):
    limited = (
        "<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>23</returnReasonCode>"
        "</cmmMsgHeader></OpenAPI_ServiceResponse>"
    )
    responses = iter([httpx.Response(200, text=limited), httpx.Response(200, json={"ok": 1})])
    http, server = make_http(lambda _r: next(responses))
    assert http.get("https://example.test/a", {}) == {"ok": 1}
    assert len(server.requests) == 2


def test_body_errors_found_by_validate_are_not_cached(make_http):
    bodies = iter([{"result": "bad"}, {"result": "ok"}])
    http, server = make_http(lambda _r: httpx.Response(200, json=next(bodies)), cache=MemoryCache())

    def validate(body):
        if body["result"] != "ok":
            raise ApiError("bad body")

    with pytest.raises(ApiError):
        http.get("https://example.test/a", {}, validate=validate)
    assert http.get("https://example.test/a", {}, validate=validate) == {"result": "ok"}
    assert http.get("https://example.test/a", {}, validate=validate) == {"result": "ok"}
    assert len(server.requests) == 2


def test_undecodable_body_becomes_api_error(make_http):
    def handler(request):
        raise httpx.DecodingError("bad gzip serviceKey=test-key-not-real", request=request)

    http, _ = make_http(handler)
    with pytest.raises(ApiError) as info:
        http.get("https://example.test/a", {})
    assert "DecodingError" in str(info.value)
    assert "test-key-not-real" not in str(info.value)


def test_json_with_bom_is_parsed(make_http):
    http, _ = make_http(lambda _r: httpx.Response(200, content='\ufeff{"ok": 1}'.encode("utf-8")))
    assert http.get("https://example.test/a", {}) == {"ok": 1}


def test_memory_cache_is_thread_safe():
    import threading

    cache = MemoryCache(ttl=0, max_items=8)
    errors: list[BaseException] = []

    def hammer(n):
        try:
            for i in range(3000):
                cache.set(str((n * 7 + i) % 20), i)
                cache.get(str(i % 20))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=hammer, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_file_cache_write_failure_is_ignored(tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    cache = FileCache(blocker / "cache")
    cache.set("k", {"v": 1})  # 디렉터리를 만들 수 없어도 예외 없이 넘어간다
    assert cache.get("k") is None


def test_file_cache_concurrent_writes(tmp_path):
    import threading

    cache = FileCache(tmp_path)
    errors: list[BaseException] = []

    def write(n):
        try:
            for i in range(200):
                cache.set("same", {"n": n, "i": i})
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert cache.get("same") is not None
    assert not list(tmp_path.glob("*.tmp"))
