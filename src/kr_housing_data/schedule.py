"""다가오는 청약 일정: 특별공급·1순위·2순위 접수일, 접수 시작·마감, 당첨자 발표. 달력(.ics) 파일로도 만든다.

::

    from kr_housing_data import ApplyhomeClient, to_calendar, upcoming_events

    with ApplyhomeClient() as client:
        found = client.notices(month="2027-01", region="서울")
    for event in upcoming_events(found, days=1):            # 오늘과 내일의 일정
        print(event.on, event.label, event.item.name)
    open("청약.ics", "w", encoding="utf-8", newline="").write(to_calendar(found))
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from ._clock import today_kst
from .seen import item_key

#: 일정의 종류. 하루만 받는 접수일은 시작과 마감 둘 다다.
EVENT_KINDS = ("start", "end", "winners")


@dataclass(frozen=True)
class ScheduleEvent:
    """공고 하나의 하루 일정."""

    item: Any  #: 청약홈 공고 또는 LH 공고
    label: str  #: 그날 있는 일(``1순위 접수일``, ``접수 시작``, ``접수 마감``, ``당첨자 발표`` …)
    on: date
    kinds: tuple[str, ...]  #: ``start``(접수를 받기 시작), ``end``(접수가 끝남), ``winners``(당첨자 발표)

    @property
    def key(self) -> str:
        """같은 일정을 두 번 알리지 않기 위한 키. 날짜가 바뀌면 새 일정으로 본다."""
        part = "winners" if "winners" in self.kinds else "reception"
        return f"event:{part}:{self.on.isoformat()}:{item_key(self.item)}"


def _is_cheongyak(item: Any) -> bool:
    return hasattr(item, "reception_start") and hasattr(item, "house_manage_no")


def reception_spans(item: Any) -> list[tuple[str, date, date]]:
    """청약 공고의 접수 기간들 ``(단계 이름, 첫날, 마지막 날)``. 기간이 같은 단계는 이름을 묶는다.

    단계를 나누지 않는 공고는 이름이 빈 한 줄이다. 단계가 전체 접수 기간을 다 덮지 못하면 전체 기간도 넣는다.
    """
    named: dict[tuple[date, date], list[str]] = {}
    for stage in item.stages:
        named.setdefault((stage.start, stage.end), []).append(stage.name)
    spans = [("·".join(names), first, last) for (first, last), names in sorted(named.items())]
    first, last = item.reception_start, item.reception_end
    if first and last and (not spans or (first, last) != (min(s[1] for s in spans), max(s[2] for s in spans))):
        spans.append(("", first, last))
    return spans


def receiving_on(item: Any, day: date) -> bool:
    """청약 공고가 그날 접수를 받는지. 특별공급과 1순위 사이처럼 비는 날은 받지 않는 것으로 본다."""
    return any(first <= day <= last for _, first, last in reception_spans(item))


def _reception_events(item: Any) -> Iterator[ScheduleEvent]:
    days: dict[date, list[tuple[str, tuple[str, ...]]]] = {}
    for name, first, last in reception_spans(item):
        if first == last:
            marks: list[tuple[date, str, tuple[str, ...]]] = [(first, "접수일", ("start", "end"))]
        else:
            marks = [(first, "접수 시작", ("start",)), (last, "접수 마감", ("end",))]
        for day, what, kinds in marks:
            days.setdefault(day, []).append((f"{name} {what}".strip(), kinds))
    for day, found in days.items():
        kinds = tuple(k for k in EVENT_KINDS if any(k in of_mark for _, of_mark in found))
        yield ScheduleEvent(item, ", ".join(label for label, _ in found), day, kinds)


def events_of(item: Any) -> list[ScheduleEvent]:
    """공고의 일정 전부를 날짜 순으로. LH 목록에는 접수 시작일이 없어 마감만 나온다."""
    if _is_cheongyak(item):
        found = list(_reception_events(item))
        if item.winners_announced_on:
            found.append(ScheduleEvent(item, "당첨자 발표", item.winners_announced_on, ("winners",)))
        return sorted(found, key=lambda e: e.on)
    if hasattr(item, "pan_id"):
        return [ScheduleEvent(item, "접수 마감", item.closes_on, ("end",))] if item.closes_on else []
    raise TypeError(f"일정을 만들 수 없는 항목입니다: {type(item).__name__}")


def upcoming_events(items: Iterable[Any], *, today: date | None = None, days: int = 1) -> list[ScheduleEvent]:
    """``today``부터 ``days``일 뒤까지의 일정을 날짜 순으로. ``days=1``이면 오늘과 내일.

    :param today: 기준일. 비우면 한국 날짜로 오늘.
    """
    if days < 0:
        raise ValueError("days는 0 이상이어야 합니다.")
    first = today or today_kst()
    last = first + timedelta(days=days)
    return sorted((e for item in items for e in events_of(item) if first <= e.on <= last), key=lambda e: e.on)


# ── 달력 파일(iCalendar, RFC 5545) ───────────────────────────────────────────


def _escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return text.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")


def _fold(line: str) -> str:
    """한 줄은 75바이트까지. 넘으면 글자 중간이 끊기지 않게 나누고 이어지는 줄은 빈칸으로 시작한다."""
    parts: list[str] = []
    current, size = "", 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += ch
        size += width
    return "\r\n".join([*parts, current])


def _calendar_entries(item: Any) -> Iterator[tuple[str, str, date, date]]:
    """(UID용 이름, 제목, 첫날, 마지막 날)."""
    if _is_cheongyak(item):
        for i, (name, first, last) in enumerate(reception_spans(item), 1):
            yield f"reception{i}", f"[{name or '청약'} 접수] {item.region} {item.name}", first, last
        if item.winners_announced_on:
            day = item.winners_announced_on
            yield "winners", f"[당첨 발표] {item.region} {item.name}", day, day
    elif hasattr(item, "pan_id"):
        if item.closes_on:
            yield "closes", f"[LH 마감] {item.region} {item.name}", item.closes_on, item.closes_on
    else:
        raise TypeError(f"일정을 만들 수 없는 항목입니다: {type(item).__name__}")


def to_calendar(items: Iterable[Any], *, name: str = "청약 일정") -> str:
    """청약홈·LH 공고의 일정을 달력 앱에서 여는 ``.ics`` 내용으로. 일정이 하나도 없으면 ``ValueError``.

    같은 공고는 다시 만들어도 UID가 같아, 달력 앱이 새 일정을 더하지 않고 고칠 수 있다.
    파일로 쓸 때는 줄바꿈이 바뀌지 않게 ``newline=""``로 연다.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//kr-housing-data//KO", "CALSCALE:GREGORIAN"]
    lines.append(f"X-WR-CALNAME:{_escape(name)}")
    count = 0
    for item in items:
        url = str(getattr(item, "notice_url", "") or getattr(item, "detail_url", "") or "")
        place = str(getattr(item, "address", "") or "")
        for part, title, first, last in _calendar_entries(item):
            count += 1
            lines += [
                "BEGIN:VEVENT",
                f"UID:{item_key(item).replace(':', '-')}-{part}@kr-housing-data",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{first:%Y%m%d}",
                f"DTEND;VALUE=DATE:{last + timedelta(days=1):%Y%m%d}",  # 끝나는 날의 다음 날을 적는 규칙이다
                f"SUMMARY:{_escape(title)}",
            ]
            if place:
                lines.append(f"LOCATION:{_escape(place)}")
            if url.startswith(("http://", "https://")) and not any(ch.isspace() for ch in url):
                lines += [f"DESCRIPTION:{_escape(url)}", f"URL:{url}"]
            lines += ["TRANSP:TRANSPARENT", "END:VEVENT"]
    if not count:
        raise ValueError("달력에 넣을 일정이 없습니다.")
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)
