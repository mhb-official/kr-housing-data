"""새 공고 알림: 청약홈·LH·온비드에서 새로 올라온 항목을 메시지로 만들어 텔레그램·디스코드·슬랙으로 보낸다.

명령줄에서는 ``krhousing notify``로 쓴다. 보낼 곳은 환경변수로 정한다.

- 텔레그램: ``TELEGRAM_BOT_TOKEN``과 ``TELEGRAM_CHAT_ID``
- 디스코드: ``DISCORD_WEBHOOK_URL``
- 슬랙: ``SLACK_WEBHOOK_URL``

토큰과 웹훅 주소는 비밀이다. 보내다 실패해도 오류 문구에는 주소·토큰을 넣지 않는다.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import httpx

from .errors import KrHousingError
from .schedule import ScheduleEvent, reception_spans
from .seen import item_key


class NotifyError(KrHousingError):
    """알림을 보내지 못했다."""


# ── 메시지 만들기 ────────────────────────────────────────────────────────────


def _md(value: date | datetime | None) -> str:
    if value is None:
        return "?"
    return f"{value.month}/{value.day}"


def _span(start: date | datetime | None, end: date | datetime | None) -> str:
    if start is None and end is None:
        return ""
    if start is not None and end is not None and _md(start) == _md(end):
        return _md(start)
    return f"{_md(start)}~{_md(end)}"


def _won(value: int | None) -> str:
    if value is None:
        return "비공개"
    if value >= 100_000_000:
        eok = value / 100_000_000
        return f"{eok:.1f}억".replace(".0억", "억")
    if value >= 10_000:
        return f"{value // 10_000:,}만"
    return f"{value:,}원"


def _type_name(text: str) -> str:
    """주택형 원문을 짧게: ``084.9904B`` → ``84.99B``."""
    found = re.match(r"0*(\d+)(?:\.(\d+))?(.*)", text)
    if not found:
        return text
    whole, decimals, tail = found.groups()
    decimals = (decimals or "")[:2].rstrip("0")
    return f"{whole}.{decimals}{tail}" if decimals else f"{whole}{tail}"


def format_house_types(house_types: Sequence[Any], *, limit: int = 4) -> str:
    """조건에 맞는 주택형을 한 줄로: ``맞는 주택형 59.98A 9.8억, 84.99B 12억 외 2개``."""
    shown = []
    for t in house_types[:limit]:
        name = _type_name(t.house_type)
        shown.append(f"{name} {_won(t.top_price_won)}" if t.top_price_won is not None else name)
    more = f" 외 {len(house_types) - limit}개" if len(house_types) > limit else ""
    return f"맞는 주택형 {', '.join(shown)}{more}" if shown else ""


WEEKDAYS = "월화수목금토일"


def _when(day: date, today: date) -> str:
    gap = (day - today).days
    word = {0: "오늘", 1: "내일"}.get(gap, f"{gap}일 뒤")
    return f"{word}({_md(day)} {WEEKDAYS[day.weekday()]})"


def format_event(event: ScheduleEvent, today: date) -> str:
    """일정 한 건: ``▶ 내일(1/20 수) 1순위 접수일`` 아래에 공고 내용을 붙인다."""
    return f"▶ {_when(event.on, today)} {event.label}\n{format_item(event.item)}"


def _stages(item: Any) -> str:
    """접수 단계별 날짜: ``특별공급 1/19, 1순위 1/20, 2순위 1/21``. 전체 기간과 같은 한 단계면 이름만."""
    named = [span for span in reception_spans(item) if span[0]]
    if len(named) == 1 and named[0][1:] == (item.reception_start, item.reception_end):
        return named[0][0]
    return ", ".join(f"{name} {_span(first, last)}" for name, first, last in named)


def format_item(item: Any) -> str:
    """항목 한 건을 몇 줄짜리 메시지 덩어리로 만든다."""
    if hasattr(item, "house_manage_no") and hasattr(item, "reception_start"):
        head = f"[청약] {item.region} · {item.name}"
        kind = item.house_secd_name or item.kind.value
        head += f" ({kind}, {item.total_units}세대)" if item.total_units else f" ({kind})"
        parts = []
        if item.reception_start or item.reception_end:
            stages = _stages(item)
            whole = f"접수 {_span(item.reception_start, item.reception_end)}"
            parts.append(f"{whole} ({stages})" if stages else whole)
        if item.winners_announced_on:
            parts.append(f"발표 {_md(item.winners_announced_on)}")
        lines = [head]
        if parts:
            lines.append("  " + " · ".join(parts))
        if item.notice_url:
            lines.append("  " + item.notice_url)
        return "\n".join(lines)
    if hasattr(item, "pan_id"):
        kind = item.detail_type_name or item.type_name
        head = f"[LH {kind}] {item.region} · {item.name}" if kind else f"[LH] {item.region} · {item.name}"
        parts = [p for p in (item.status, f"마감 {item.closes_on.isoformat()}" if item.closes_on else "") if p]
        lines = [head]
        if parts:
            lines.append("  " + " · ".join(parts))
        if item.detail_url:
            lines.append("  " + item.detail_url)
        return "\n".join(lines)
    if hasattr(item, "cltr_mng_no") and hasattr(item, "min_bid_won"):
        usage = item.usage.split(" > ")[-1] if item.usage else ""
        head = f"[공매] {item.location}" + (f" · {usage}" if usage else "")
        price = f"최저 {_won(item.min_bid_won)}"
        if item.min_bid_ratio is not None:
            price += f" (감정가의 {item.min_bid_ratio:g}%)"
        parts = [price]
        if item.failed_count:
            parts.append(f"유찰 {item.failed_count}회")
        if item.bid_start or item.bid_end:
            parts.append(f"입찰 {_span(item.bid_start, item.bid_end)}")
        return "\n".join([head, "  " + " · ".join(parts), f"  {item.name} ({item.cltr_mng_no})"])
    raise TypeError(f"알림 메시지로 만들 수 없는 항목입니다: {type(item).__name__}")


SOURCE_ORDER = ("청약", "LH", "공매")


def source_of(item: Any) -> str:
    """항목이 어디서 왔는지: ``"청약"``, ``"LH"``, ``"공매"``."""
    if hasattr(item, "house_manage_no") and hasattr(item, "reception_start"):
        return "청약"
    if hasattr(item, "pan_id"):
        return "LH"
    if hasattr(item, "cltr_mng_no"):
        return "공매"
    raise TypeError(f"알림 메시지로 만들 수 없는 항목입니다: {type(item).__name__}")


def _pick(groups: dict[str, list[Any]], max_items: int) -> dict[str, list[Any]]:
    """곳마다 돌아가며 하나씩 골라 ``max_items``를 채운다. 한 곳이 많아도 다른 곳이 묻히지 않는다."""
    picked: dict[str, list[Any]] = {name: [] for name in groups}
    total = 0
    depth = 0
    while total < max_items and any(len(items) > depth for items in groups.values()):
        for name, items in groups.items():
            if depth < len(items) and total < max_items:
                picked[name].append(items[depth])
                total += 1
        depth += 1
    return picked


def _with_note(block: str, item: Any, notes: Mapping[str, str] | None) -> str:
    note = notes.get(item_key(item), "") if notes else ""
    return f"{block}\n  {note}" if note else block


def _split(header: str, blocks: Iterable[str], limit: int) -> list[str]:
    """머리글과 덩어리들을 ``limit`` 글자를 넘지 않는 메시지들로 나눈다."""
    messages: list[str] = []
    current = header
    for block in blocks:
        if len(block) + 2 > limit:
            block = block[: limit - 3] + "…"
        if len(current) + 2 + len(block) > limit:
            messages.append(current)
            current = block
        else:
            current = f"{current}\n\n{block}"
    messages.append(current)
    return messages


def build_event_messages(
    events: Sequence[ScheduleEvent],
    *,
    today: date,
    limit: int,
    max_items: int = 30,
    notes: Mapping[str, str] | None = None,
) -> list[str]:
    """다가오는 일정을 메시지로. ``max_items``를 넘으면 가까운 것부터 자세히 적고, 나머지도 한 줄씩은 적는다."""
    ordered = sorted(events, key=lambda e: e.on)
    blocks = [_with_note(format_event(e, today), e.item, notes) for e in ordered[:max_items]]
    # 마감을 놓치면 안 되므로 넘친 일정도 건수로 줄이지 않는다.
    blocks += [f"▶ {_when(e.on, today)} {e.label} · {e.item.region} · {e.item.name}" for e in ordered[max_items:]]
    return _split(f"다가오는 청약 일정 {len(ordered)}건", blocks, limit)


def build_messages(
    items: Sequence[Any],
    *,
    limit: int,
    max_items: int = 30,
    title: str = "새로 올라온 공고",
    notes: Mapping[str, str] | None = None,
) -> list[str]:
    """항목들을 ``limit`` 글자를 넘지 않는 메시지 여러 개로 나눈다.

    청약·LH·공매 순서로 묶고, 첫 줄에 곳별 건수를 적는다. ``max_items``를 넘으면 곳마다 고르게 골라 자세히 적고,
    나머지는 곳별 건수만 적는다. ``notes``는 ``{item_key(항목): 덧붙일 한 줄}``.
    """
    groups: dict[str, list[Any]] = {}
    for name in SOURCE_ORDER:
        members = [item for item in items if source_of(item) == name]
        if members:
            groups[name] = members
    picked = _pick(groups, max_items)
    header = f"{title} {len(items)}건"
    if len(groups) > 1:
        header += " (" + " · ".join(f"{name} {len(members)}" for name, members in groups.items()) + ")"
    blocks: list[str] = []
    for name, members in groups.items():
        blocks += [_with_note(format_item(item), item, notes) for item in picked[name]]
        if len(members) > len(picked[name]):
            blocks.append(f"… {name} 외 {len(members) - len(picked[name])}건")
    return _split(header, blocks, limit)


# ── 보내기 ──────────────────────────────────────────────────────────────────


@dataclass
class Channel:
    """메시지를 보낼 곳 한 군데."""

    name: str
    limit: int  #: 메시지 하나의 최대 글자 수(서비스 한도보다 조금 작게 잡는다)

    def payload(self, text: str) -> tuple[str, dict[str, Any]]:  # pragma: no cover - 하위 클래스가 정한다
        raise NotImplementedError


@dataclass
class Telegram(Channel):
    token: str = field(default="", repr=False)
    chat_id: str = ""

    def payload(self, text: str) -> tuple[str, dict[str, Any]]:
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        return url, {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}


SUPPRESS_EMBEDS = 1 << 2  # 디스코드 메시지 플래그: 링크 미리보기 카드를 붙이지 않는다


@dataclass
class Discord(Channel):
    webhook_url: str = field(default="", repr=False)

    def payload(self, text: str) -> tuple[str, dict[str, Any]]:
        # 공고명에 @everyone 같은 글자가 있어도 아무도 부르지 않게 막는다.
        return self.webhook_url, {"content": text, "allowed_mentions": {"parse": []}, "flags": SUPPRESS_EMBEDS}


@dataclass
class Slack(Channel):
    webhook_url: str = field(default="", repr=False)

    def payload(self, text: str) -> tuple[str, dict[str, Any]]:
        # 슬랙은 <, >, &를 서식으로 읽는다(<!channel> 등). 글자 그대로 보이게 바꾼다.
        escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return self.webhook_url, {"text": escaped, "unfurl_links": False, "unfurl_media": False}


def channels_from_env(env: Mapping[str, str] | None = None) -> list[Channel]:
    """환경변수에 설정된 보낼 곳들. 하나도 없으면 빈 목록."""
    env = os.environ if env is None else env
    found: list[Channel] = []
    token, chat_id = env.get("TELEGRAM_BOT_TOKEN", "").strip(), env.get("TELEGRAM_CHAT_ID", "").strip()
    if token or chat_id:
        if not (token and chat_id):
            raise NotifyError("텔레그램은 TELEGRAM_BOT_TOKEN과 TELEGRAM_CHAT_ID를 함께 설정해야 합니다.")
        found.append(Telegram("텔레그램", 4000, token=token, chat_id=chat_id))
    for name in ("DISCORD_WEBHOOK_URL", "SLACK_WEBHOOK_URL"):
        value = env.get(name, "").strip()
        if value and not value.startswith(("https://", "http://")):
            raise NotifyError(f"{name}이 웹훅 주소가 아닙니다. https://로 시작하는 주소 전체를 넣어 주세요.")
    if url := env.get("DISCORD_WEBHOOK_URL", "").strip():
        found.append(Discord("디스코드", 1900, webhook_url=url))
    if url := env.get("SLACK_WEBHOOK_URL", "").strip():
        found.append(Slack("슬랙", 3500, webhook_url=url))
    return found


def _reason(response: httpx.Response) -> str:
    """서비스가 준 짧은 실패 이유(텔레그램 description, 디스코드 message, 슬랙 본문). 주소가 섞이면 버린다."""
    try:
        body = response.json()
        text = str(body.get("description") or body.get("message") or "") if isinstance(body, dict) else ""
    except ValueError:
        text = response.text
    text = " ".join(text.split())[:120]
    return "" if "http" in text.lower() or "hooks." in text.lower() else text


def send(
    channel: Channel,
    messages: Iterable[str],
    *,
    client: httpx.Client | None = None,
    pause: float = 1.0,
) -> None:
    """메시지들을 차례로 보낸다. 실패하면 :class:`NotifyError`(주소·토큰은 문구에 넣지 않는다)."""
    own = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        for i, text in enumerate(messages):
            if i and pause:
                time.sleep(pause)  # 웹훅 호출 한도(디스코드 초당 몇 건 등)를 넘지 않게
            url, body = channel.payload(text)
            try:
                response = http.post(url, json=body)
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                raise NotifyError(f"{channel.name}로 보내지 못했습니다: {type(exc).__name__}") from None
            if response.status_code >= 400:
                reason = _reason(response)
                detail = f" ({reason})" if reason else ""
                raise NotifyError(f"{channel.name}로 보내지 못했습니다: HTTP {response.status_code}{detail}")
    finally:
        if own:
            http.close()
