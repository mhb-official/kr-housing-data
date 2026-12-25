import json
from datetime import date

import httpx
import pytest

from kr_housing_data import cli
from kr_housing_data.applyhome import ApplyhomeClient
from kr_housing_data.lh import LhClient
from kr_housing_data.notify import (
    Discord,
    NotifyError,
    Slack,
    Telegram,
    build_messages,
    channels_from_env,
    format_item,
    send,
)
from kr_housing_data.onbid import OnbidClient

from .conftest import load
from .test_applyhome import routes as applyhome_routes
from .test_lh import routes as lh_routes

SECRET_TOKEN = "123456:secret-token-not-real"
SECRET_HOOK = "https://hooks.example.invalid/services/SECRET/PATH"


def lh_echo(request: httpx.Request) -> httpx.Response:
    """LH는 받은 날짜 조건을 응답에 되돌려 준다. 요청한 기간을 그대로 넣는다."""
    if request.url.path.endswith("getLeaseNoticeDtlInfo1"):
        return lh_routes(request)
    body = load("lh_list.json")
    body[0]["dsSch"][0].update(PAN_ST_DT=request.url.params["PAN_ST_DT"], PAN_ED_DT=request.url.params["PAN_ED_DT"])
    return httpx.Response(200, json=body)


class FakeToday(date):
    @classmethod
    def today(cls):
        return cls(2027, 1, 14)


@pytest.fixture
def clients(monkeypatch, make_http):
    """notify가 만드는 클라이언트를 가짜 서버에 붙이고, 날짜를 2027-01-14로 고정한다."""
    monkeypatch.setattr(cli, "today_kst", FakeToday.today)
    handlers = {
        "ApplyhomeClient": (ApplyhomeClient, applyhome_routes),
        "LhClient": (LhClient, lh_echo),
        "OnbidClient": (OnbidClient, lambda _r: httpx.Response(200, json=load("onbid_list.json"))),
    }
    servers: dict[str, list] = {name: [] for name in handlers}

    def install(name, handler=None):
        cls, default = handlers[name]

        def factory(**_kw):
            http, server = make_http(handler or default)
            servers[name].append(server)
            return cls(http=http)

        monkeypatch.setattr(cli, name, factory)

    for name in handlers:
        install(name)
    servers["install"] = install  # type: ignore[assignment]
    return servers


@pytest.fixture
def outbox(monkeypatch):
    """보낸 메시지를 실제로 보내지 않고 모은다."""
    sent: list[tuple[str, list[str]]] = []

    def fake_send(channel, messages, **_kw):
        sent.append((channel.name, list(messages)))

    monkeypatch.setattr(cli, "send", fake_send)
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "DISCORD_WEBHOOK_URL", "SLACK_WEBHOOK_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", SECRET_HOOK)
    return sent


def notices(make_http):
    http, _ = make_http(applyhome_routes)
    return ApplyhomeClient(http=http).notices(month="2027-01", kinds=["apt"])


# ── 메시지 ──────────────────────────────────────────────────────────────────


def test_format_cheongyak(make_http):
    text = format_item(notices(make_http)[0])
    assert text.startswith("[청약] 서울 · ")
    assert "320세대" in text and "접수 1/19~1/21" in text and "발표 1/27" in text


def test_format_lh(make_http):
    http, _ = make_http(lh_routes)
    item = LhClient(http=http).notices(date(2027, 1, 1), date(2027, 1, 31))[0]
    text = format_item(item)
    assert text.startswith("[LH 국민임대] 경기 · 가상지구")
    assert "접수중" in text and "마감 2027-01-30" in text
    assert "https://apply.lh.or.kr/example?panId=0000060001" in text


def test_format_onbid(make_http):
    http, _ = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    item = OnbidClient(http=http).items(limit=1)[0]
    text = format_item(item)
    assert text.startswith("[공매] 서울 가상구 가상동")
    assert "최저 " in text and item.cltr_mng_no in text


def test_format_unknown_type():
    with pytest.raises(TypeError):
        format_item(object())


def test_build_messages_respects_limit_and_cap(make_http):
    items = notices(make_http) * 10
    messages = build_messages(items, limit=300, max_items=5)
    assert all(len(m) <= 300 for m in messages)
    joined = "\n".join(messages)
    assert joined.startswith(f"새로 올라온 공고 {len(items)}건")
    assert joined.count("[청약]") == 5 and f"외 {len(items) - 5}건" in joined


def test_build_messages_cuts_a_block_longer_than_limit(make_http):
    messages = build_messages(notices(make_http)[:1], limit=60)
    assert all(len(m) <= 60 for m in messages)


# ── 보낼 곳 ─────────────────────────────────────────────────────────────────


def test_channels_from_env():
    assert channels_from_env({}) == []
    found = channels_from_env(
        {
            "TELEGRAM_BOT_TOKEN": SECRET_TOKEN,
            "TELEGRAM_CHAT_ID": "42",
            "DISCORD_WEBHOOK_URL": SECRET_HOOK,
            "SLACK_WEBHOOK_URL": SECRET_HOOK,
        }
    )
    assert [type(c) for c in found] == [Telegram, Discord, Slack]


def test_half_telegram_config_is_an_error():
    with pytest.raises(NotifyError, match="TELEGRAM_CHAT_ID"):
        channels_from_env({"TELEGRAM_BOT_TOKEN": SECRET_TOKEN})


def mock_client(handler):
    calls: list[httpx.Request] = []

    def record(request):
        calls.append(request)
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(record)), calls


def test_send_payloads():
    client, calls = mock_client(lambda _r: httpx.Response(200, json={"ok": True}))
    send(Telegram("텔레그램", 4000, token=SECRET_TOKEN, chat_id="42"), ["a", "b"], client=client, pause=0)
    send(Discord("디스코드", 1900, webhook_url=SECRET_HOOK), ["@everyone 공고"], client=client, pause=0)
    send(Slack("슬랙", 3500, webhook_url=SECRET_HOOK), ["<!channel> A&B"], client=client, pause=0)
    assert len(calls) == 4
    assert calls[0].url.path == f"/bot{SECRET_TOKEN}/sendMessage"
    assert json.loads(calls[0].content) == {"chat_id": "42", "text": "a", "disable_web_page_preview": True}
    discord = json.loads(calls[2].content)
    assert discord["allowed_mentions"] == {"parse": []}
    assert discord["flags"] == 4  # 링크 미리보기 카드 끄기
    slack = json.loads(calls[3].content)
    assert slack["text"] == "&lt;!channel&gt; A&amp;B"
    assert slack["unfurl_links"] is False and slack["unfurl_media"] is False


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"ok": False, "description": "Unauthorized"}),
        httpx.Response(404, json={"message": "Unknown Webhook"}),
        httpx.Response(403, text="invalid_token"),
        httpx.Response(400, text=f"bad request for {SECRET_HOOK}"),
    ],
)
def test_send_failure_hides_secrets(response):
    client, _ = mock_client(lambda _r: response)
    for channel in (
        Telegram("텔레그램", 4000, token=SECRET_TOKEN, chat_id="42"),
        Discord("디스코드", 1900, webhook_url=SECRET_HOOK),
    ):
        with pytest.raises(NotifyError) as info:
            send(channel, ["x"], client=client, pause=0)
        message = str(info.value)
        assert f"HTTP {response.status_code}" in message
        assert "secret" not in message.lower() and "hooks." not in message
        assert info.value.__cause__ is None


def test_send_network_error_hides_url():
    def boom(request):
        raise httpx.ConnectError(f"failed to connect to {request.url}", request=request)

    client, _ = mock_client(boom)
    with pytest.raises(NotifyError) as info:
        send(Telegram("텔레그램", 4000, token=SECRET_TOKEN, chat_id="42"), ["x"], client=client, pause=0)
    assert "ConnectError" in str(info.value) and SECRET_TOKEN not in str(info.value)


# ── 명령줄 ──────────────────────────────────────────────────────────────────


def test_first_run_sends_only_a_start_notice(clients, outbox, tmp_path, capsys):
    seen = tmp_path / "seen.json"
    assert cli.main(["notify", "--seen", str(seen)]) == 0
    assert len(outbox) == 1
    name, messages = outbox[0]
    assert name == "디스코드" and len(messages) == 1
    assert "알림을 시작했습니다" in messages[0] and "건너뛰고" in messages[0]
    assert seen.exists()

    # 다음 실행: 새로 올라온 것이 없으면 아무것도 보내지 않는다.
    assert cli.main(["notify", "--seen", str(seen)]) == 0
    assert len(outbox) == 1
    assert "새로 올라온 항목이 없습니다" in capsys.readouterr().out


def test_first_run_with_nothing_posted_skips_the_count(clients, outbox, tmp_path):
    clients["install"]("OnbidClient", lambda _r: httpx.Response(200, json={"resultCode": "03", "resultMsg": "NODATA"}))
    assert cli.main(["notify", "--seen", str(tmp_path / "seen.json"), "--source", "onbid"]) == 0
    message = outbox[0][1][0]
    assert "알림을 시작했습니다" in message and "0건" not in message and "건너뛰고" not in message


def test_new_items_are_sent_then_remembered(clients, outbox, tmp_path):
    seen = tmp_path / "seen.json"
    cli.main(["notify", "--seen", str(seen), "--source", "cheongyak"])
    data = json.loads(seen.read_text("utf-8"))
    dropped = "applyhome:2027000012:2027000012"
    assert dropped in data["keys"]
    del data["keys"][dropped]
    seen.write_text(json.dumps(data), "utf-8")

    assert cli.main(["notify", "--seen", str(seen), "--source", "cheongyak"]) == 0
    messages = outbox[-1][1]
    assert messages[0].startswith("새로 올라온 공고 1건")
    assert "경기 예시마을" in messages[0]
    assert dropped in json.loads(seen.read_text("utf-8"))["keys"]


def test_send_first_run_sends_everything(clients, outbox, tmp_path):
    assert cli.main(["notify", "--seen", str(tmp_path / "s.json"), "--send-first-run", "--source", "lh"]) == 0
    assert outbox[0][1][0].startswith("새로 올라온 공고 ")
    assert "[LH " in outbox[0][1][0]


def test_failed_send_is_not_remembered(clients, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "today_kst", FakeToday.today)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", SECRET_HOOK)

    def failing_send(channel, messages, **_kw):
        raise NotifyError("디스코드로 보내지 못했습니다: HTTP 404")

    monkeypatch.setattr(cli, "send", failing_send)
    seen = tmp_path / "seen.json"
    assert cli.main(["notify", "--seen", str(seen)]) == 1
    assert "HTTP 404" in capsys.readouterr().err
    assert not seen.exists()


def test_dry_run_prints_and_keeps_no_record(clients, outbox, tmp_path, capsys):
    seen = tmp_path / "seen.json"
    assert cli.main(["notify", "--seen", str(seen), "--dry-run", "--send-first-run", "--source", "onbid"]) == 0
    assert outbox == []
    assert "[공매]" in capsys.readouterr().out
    assert not seen.exists()


def test_without_channels_prints_to_stdout(clients, outbox, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    assert cli.main(["notify", "--seen", str(tmp_path / "s.json"), "--send-first-run", "--source", "cheongyak"]) == 0
    assert outbox == []
    assert "[청약]" in capsys.readouterr().out


def test_one_source_failing_still_sends_the_others(clients, outbox, tmp_path, capsys):
    clients["install"]("LhClient", lambda _r: httpx.Response(500, text="down"))
    seen = tmp_path / "seen.json"
    code = cli.main(["notify", "--seen", str(seen), "--send-first-run"])
    assert code == 1
    assert "오류(LH:" in capsys.readouterr().err
    assert "[청약]" in outbox[0][1][0]
    assert seen.exists()


def test_service_key_never_printed(clients, outbox, tmp_path, capsys):
    cli.main(["notify", "--seen", str(tmp_path / "s.json"), "--send-first-run", "--service-key", "sk-should-not-leak"])
    out = capsys.readouterr()
    assert "sk-should-not-leak" not in out.out + out.err
    assert all("sk-should-not-leak" not in m for _, ms in outbox for m in ms)


def test_half_telegram_config_fails_before_calling_apis(clients, outbox, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", SECRET_TOKEN)
    assert cli.main(["notify", "--seen", str(tmp_path / "s.json")]) == 1
    err = capsys.readouterr().err
    assert "TELEGRAM_CHAT_ID" in err and SECRET_TOKEN not in err
    assert clients["ApplyhomeClient"] == [] and outbox == []


def test_all_sources_failing_exits_1(clients, outbox, tmp_path):
    for name in ("ApplyhomeClient", "LhClient"):
        clients["install"](name, lambda _r: httpx.Response(500, text="down"))
    assert cli.main(["notify", "--seen", str(tmp_path / "s.json")]) == 1
    assert outbox == []


def test_mixed_sources_are_grouped_and_picked_fairly(make_http):
    http, _ = make_http(lh_routes)
    lh = LhClient(http=http).notices(date(2027, 1, 1), date(2027, 1, 31))[:1]
    http, _ = make_http(lambda _r: httpx.Response(200, json=load("onbid_list.json")))
    onbid = OnbidClient(http=http).items(limit=1) * 40
    items = onbid + lh + notices(make_http)[:1]  # 공매가 앞에 몰려 있어도
    text = "\n".join(build_messages(items, limit=4000, max_items=6))
    assert text.startswith(f"새로 올라온 공고 {len(items)}건 (청약 1 · LH 1 · 공매 40)")
    assert text.index("[청약]") < text.index("[LH ") < text.index("[공매]")
    assert text.count("[공매]") == 4 and "… 공매 외 36건" in text


def test_onbid_over_limit_is_reported(clients, outbox, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "ONBID_NOTIFY_LIMIT", 0)
    cli.main(["notify", "--seen", str(tmp_path / "s.json"), "--source", "onbid", "--dry-run", "--send-first-run"])
    assert "앞 0건만 봤습니다" in capsys.readouterr().err


SECRET_ENV = {
    "TELEGRAM_BOT_TOKEN": "111:TOPSECRET",
    "TELEGRAM_CHAT_ID": "5",
    "DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/1/TOPSECRET",
    "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/T/B/TOPSECRET",
}


def test_tokens_stay_out_of_logs_and_repr(caplog):
    caplog.set_level("DEBUG")
    client = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})))
    for channel in channels_from_env(SECRET_ENV):
        send(channel, ["공고"], client=client, pause=0)
        assert "TOPSECRET" not in repr(channel)
    assert caplog.text.count("HTTP Request: POST") == 3 and "TOPSECRET" not in caplog.text


@pytest.mark.parametrize("name", ["DISCORD_WEBHOOK_URL", "SLACK_WEBHOOK_URL"])
def test_malformed_webhook_address(name):
    with pytest.raises(NotifyError, match=name) as info:
        channels_from_env({name: "discord.com/api/webhooks/1/TOPSECRET"})
    assert "TOPSECRET" not in str(info.value)
    (channel,) = channels_from_env({name: "https://example.com:TOPSECRET/x"})
    with pytest.raises(NotifyError) as info:
        send(channel, ["공고"], pause=0)
    assert "TOPSECRET" not in str(info.value)
