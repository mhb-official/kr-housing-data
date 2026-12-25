import dataclasses
import json
from datetime import date, datetime, timezone

import pytest

from kr_housing_data import _clock, cli, schedule, to_calendar, today_kst, upcoming_events
from kr_housing_data.applyhome import ReceptionStage
from kr_housing_data.lh import LhClient
from kr_housing_data.notify import _type_name, build_event_messages, format_house_types

from .test_notify import clients, lh_echo, notices, outbox  # noqa: F401 - pytest fixture

SEOUL = "2027000011"  # 특별공급 1/19, 1순위 1/20, 2순위 1/21, 발표 1/27


def on(monkeypatch, day: date) -> None:
    monkeypatch.setattr(cli, "today_kst", lambda: day)


def seen_file(tmp_path, *keys):
    path = tmp_path / "seen.json"
    path.write_text(json.dumps({"version": 1, "keys": {k: "2027-01-01T00:00:00+00:00" for k in keys}}))
    return path


def test_today_is_korean_even_on_a_utc_server(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 18, 15, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(_clock, "datetime", Clock)
    assert today_kst() == date(2027, 1, 19)


def test_upcoming_events_window(make_http):
    found = notices(make_http)

    def labels(day, days=1):
        return [(e.item.house_manage_no, e.label) for e in upcoming_events(found, today=day, days=days)]

    assert labels(date(2027, 1, 17)) == []
    assert labels(date(2027, 1, 18)) == [(SEOUL, "특별공급 접수일")]
    assert labels(date(2027, 1, 19)) == [(SEOUL, "특별공급 접수일"), (SEOUL, "1순위 접수일")]
    assert labels(date(2027, 1, 21)) == [(SEOUL, "2순위 접수일")]
    assert labels(date(2027, 1, 22), 0) == []
    assert (SEOUL, "당첨자 발표") in labels(date(2027, 1, 26))
    with pytest.raises(ValueError):
        upcoming_events(found, today=date(2027, 1, 1), days=-1)


def stage(name, first, last=None):
    return ReceptionStage(name, date(2027, 1, first), date(2027, 1, last or first))


@pytest.mark.parametrize(
    ("first", "last", "stages", "expected"),
    [
        # 단계를 나누지 않는 공고(무순위·오피스텔 등)
        (18, 18, [], [(18, "접수일", ("start", "end"))]),
        (18, 19, [], [(18, "접수 시작", ("start",)), (19, "접수 마감", ("end",))]),
        # 국민주택처럼 1순위를 여러 날 받는 공고
        (
            18,
            22,
            [stage("1순위", 18, 20), stage("2순위", 21, 22)],
            [
                (18, "1순위 접수 시작", ("start",)),
                (20, "1순위 접수 마감", ("end",)),
                (21, "2순위 접수 시작", ("start",)),
                (22, "2순위 접수 마감", ("end",)),
            ],
        ),
        # 같은 날 받는 단계는 한 줄로
        (
            18,
            18,
            [stage("특별공급", 18), stage("일반공급", 18)],
            [(18, "특별공급·일반공급 접수일", ("start", "end"))],
        ),
        # 단계가 전체 기간을 다 덮지 못하면 남는 날도 빠뜨리지 않는다
        (
            18,
            20,
            [stage("특별공급", 18)],
            [(18, "특별공급 접수일, 접수 시작", ("start", "end")), (20, "접수 마감", ("end",))],
        ),
    ],
)
def test_reception_events(make_http, first, last, stages, expected):
    notice = dataclasses.replace(
        notices(make_http)[0],
        reception_start=date(2027, 1, first),
        reception_end=date(2027, 1, last),
        stages=tuple(stages),
        winners_announced_on=None,
    )
    assert [(e.on.day, e.label, e.kinds) for e in schedule.events_of(notice)] == expected


def test_receiving_on_skips_days_between_stages(make_http):
    notice = dataclasses.replace(
        notices(make_http)[0],
        reception_start=date(2027, 1, 15),
        reception_end=date(2027, 1, 19),
        stages=(stage("특별공급", 15), stage("1순위", 18), stage("2순위", 19)),
    )
    assert [day for day in range(14, 21) if schedule.receiving_on(notice, date(2027, 1, day))] == [15, 18, 19]


def test_today_defaults_to_korea(make_http, monkeypatch):
    monkeypatch.setattr(schedule, "today_kst", lambda: date(2027, 1, 20))
    assert [e.label for e in upcoming_events(notices(make_http), days=0)] == ["1순위 접수일"]


def test_lh_has_only_a_deadline(make_http):
    posted = LhClient(http=make_http(lh_echo)[0]).notices(date(2027, 1, 1), date(2027, 1, 14))
    events = upcoming_events(posted, today=date(2027, 1, 29))
    assert [(e.label, e.on) for e in events] == [("접수 마감", date(2027, 1, 30))]
    assert "[LH 마감]" in to_calendar(posted)


def test_unknown_type_is_an_error():
    with pytest.raises(TypeError):
        upcoming_events([object()], today=date(2027, 1, 1))
    with pytest.raises(TypeError):
        to_calendar([object()])


def test_event_message_text_and_cap(make_http):
    events = upcoming_events(notices(make_http), today=date(2027, 1, 18), days=14)
    text = "\n".join(build_event_messages(events, today=date(2027, 1, 18), limit=1900, max_items=1))
    assert "▶ 내일(1/19 화) 특별공급 접수일\n[청약] 서울" in text
    assert "접수 1/19~1/21 (특별공급 1/19, 1순위 1/20, 2순위 1/21) · 발표 1/27" in text
    assert text.count("▶") == len(events) and text.count("https://") == 1  # 넘친 일정도 한 줄씩은 남는다
    assert all(len(m) <= 300 for m in build_event_messages(events, today=date(2027, 1, 18), limit=300))


def test_calendar_follows_the_format(make_http):
    notice = dataclasses.replace(notices(make_http)[0], name="쉼표, 세미콜론; 이름이 아주 긴 아파트 " * 4)
    body = to_calendar([notice]).encode()
    assert body.startswith(b"BEGIN:VCALENDAR\r\n") and body.endswith(b"END:VCALENDAR\r\n")
    assert all(len(line) <= 75 for line in body.split(b"\r\n"))
    text = body.decode().replace("\r\n ", "")
    assert (
        "DTSTART;VALUE=DATE:20270120\r\nDTEND;VALUE=DATE:20270121\r\nSUMMARY:[1순위 접수] 서울" in text
    )  # 끝은 다음 날
    assert "쉼표\\, 세미콜론\\;" in text
    uids = [line for line in text.split("\r\n") if line.startswith("UID:")]
    assert len(set(uids)) == 4  # 특별공급, 1순위, 2순위, 발표
    assert uids == [x for x in to_calendar([notice]).replace("\r\n ", "").split("\r\n") if x.startswith("UID:")]


def test_format_house_types_shortens(make_http):
    from kr_housing_data.applyhome import ApplyhomeClient

    from .test_applyhome import routes

    types = ApplyhomeClient(http=make_http(routes)[0]).house_types(SEOUL, kind="apt")
    assert format_house_types(types) == "맞는 주택형 59.98A 9.8억, 84.99B"
    assert format_house_types(types, limit=1).endswith("외 1개")
    assert format_house_types([]) == ""


ARGS = ["notify", "--source", "cheongyak", "--kind", "apt", "--remind"]


def test_reminder_is_sent_once(clients, outbox, monkeypatch, tmp_path):  # noqa: F811
    path = seen_file(tmp_path, "applyhome:x:y")
    args = [*ARGS, "--seen", str(path), "--region", "서울", "--days", "1"]
    for day, expected in [
        (17, []),
        (18, ["특별공급 접수일"]),
        (18, []),
        (19, ["1순위 접수일"]),
        (20, ["2순위 접수일"]),
        (21, []),
        (26, ["당첨자 발표"]),
    ]:
        outbox.clear()
        on(monkeypatch, date(2027, 1, day))
        assert cli.main(args) == 0
        text = "\n".join(m for _, ms in outbox for m in ms)
        found = [line.split(") ")[1] for line in text.splitlines() if line.startswith("▶")]
        assert found == expected
        assert "새로 올라온 공고" not in text


def test_first_run_starts_and_reminds(clients, outbox, monkeypatch, tmp_path):  # noqa: F811
    on(monkeypatch, date(2027, 1, 18))
    assert cli.main([*ARGS, "--seen", str(tmp_path / "s.json")]) == 0
    messages = outbox[0][1]
    assert "알림을 시작했습니다" in messages[0] and "다가오는 청약 일정 1건" in messages[1]


def test_failed_reminder_is_sent_again(clients, outbox, monkeypatch, tmp_path):  # noqa: F811
    on(monkeypatch, date(2027, 1, 18))
    path = seen_file(tmp_path, "applyhome:x:y")
    before = path.read_text()

    def broken(*_a, **_kw):
        raise cli.NotifyError("보내지 못했습니다")

    monkeypatch.setattr(cli, "send", broken)
    assert cli.main([*ARGS, "--seen", str(path)]) == 1
    assert path.read_text() == before


def test_conditions_apply_to_new_items_and_reminders(clients, outbox, monkeypatch, tmp_path, capsys):  # noqa: F811
    on(monkeypatch, date(2027, 1, 18))
    path = seen_file(tmp_path, "applyhome:x:y")
    args = [*ARGS, "--seen", str(path), "--days", "30", "--dry-run"]
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    for extra, wanted in [
        (["--place", "가상구", "--max-area", "60"], True),
        (["--place", "없는구"], False),
        (["--place", "가상구", "--min-area", "100"], False),
    ]:
        assert cli.main([*args, *extra]) == 0
        out = capsys.readouterr().out
        assert ("가상동 예시아파트" in out) is wanted
        assert ("맞는 주택형 59.98A 9.8억" in out) is wanted
        assert ("내일(1/19 화) 특별공급 접수일" in out) is wanted
        assert out.count("가상동 예시아파트") == int(wanted)  # 새 공고와 일정에 두 번 적지 않는다


@pytest.mark.parametrize(
    ("raw", "short"), [("084.9904B", "84.99B"), ("059.0000A", "59A"), ("119OA", "119OA"), ("49", "49"), ("A형", "A형")]
)
def test_type_name(raw, short):
    assert _type_name(raw) == short


def test_lh_reminder_finds_notices_posted_long_ago(clients, outbox, monkeypatch, tmp_path):  # noqa: F811
    on(monkeypatch, date(2027, 1, 29))
    monkeypatch.setattr("kr_housing_data.lh.client.today_kst", lambda: date(2027, 1, 29))
    args = ["notify", "--source", "lh", "--remind", "--days", "1", "--seen", str(seen_file(tmp_path, "lh:x"))]
    assert cli.main(args) == 0
    server = clients["LhClient"][-1]
    asked = [server.params(i) for i in range(len(server.requests))]
    assert [(q["PAN_ST_DT"], q.get("PAN_SS")) for q in asked] == [
        ("20270128", None),  # 새 공고
        ("20240130", "공고중"),
        ("20240130", "정정공고중"),
        ("20240130", "접수중"),
    ]


def test_lh_reminder_skips_closed_notices(clients, outbox, monkeypatch, tmp_path):  # noqa: F811
    path = seen_file(tmp_path, "lh:0000060001", "lh:0000050002")  # 새 공고는 없다
    args = ["notify", "--source", "lh", "--remind", "--days", "1", "--seen", str(path)]
    on(monkeypatch, date(2027, 1, 19))  # 접수마감 공고의 마감일은 1/20
    assert cli.main(args) == 0
    assert outbox == []
    on(monkeypatch, date(2027, 1, 29))
    assert cli.main(args) == 0
    assert "내일(1/30 토) 접수 마감" in outbox[0][1][0]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--source", "onbid", "--remind"], "--remind"),
        (["--source", "lh", "--max-price", "1"], "청약홈 공고에만"),
    ],
)
def test_options_without_effect_are_errors(clients, outbox, tmp_path, capsys, extra, message):  # noqa: F811
    assert cli.main(["notify", "--seen", str(tmp_path / "s.json"), *extra]) == 1
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("value", ["15", "-1"])
def test_remind_range(tmp_path, value):
    with pytest.raises(SystemExit):
        cli.main(["notify", "--seen", str(tmp_path / "s.json"), f"--remind={value}"])
