"""``krhousing`` 명령줄 도구.

예::

    krhousing cheongyak --region 서울 --month 2027-01
    krhousing competition 2027000011
    krhousing lh --month 2027-01 --type 임대 --region 경기
    krhousing onbid --region 서울 --month 2027-01 --limit 20
    krhousing notify --seen seen.json --region 서울     # 새 공고를 텔레그램·디스코드·슬랙으로
    krhousing notify --seen seen.json --remind --place 강남구 --max-area 84   # 접수·발표 하루 전에도
    krhousing cheongyak --region 서울 --month 2027-01 --ics 청약.ics          # 달력 파일
    krhousing score --birth 1990-05-01 --married 2019-03-02 --dependents 2 --account-since 2014-06-10

서비스 키는 ``--service-key`` 또는 환경변수 ``KR_HOUSING_SERVICE_KEY``로 넣는다.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import __version__
from ._output import plain, render
from .applyhome import ApplyhomeClient, NoticeKind, month_range
from .cache import FileCache
from .conditions import filter_notices, matches_place
from .errors import KrHousingError
from .lh import LhClient, NoticeType
from .notify import (
    NotifyError,
    build_event_messages,
    build_messages,
    channels_from_env,
    format_house_types,
    send,
)
from .onbid import OnbidClient
from .schedule import ScheduleEvent, to_calendar, today_kst, upcoming_events
from .score import (
    ANNOUNCE_LOOKBACK_DAYS,
    MAX_RECENT_MONTHS,
    CheongyakScore,
    NoticeMatch,
    calculate_score,
    compare_with_winners,
    homeless_months,
    match_recent_notices,
    months_ago,
    months_between,
    summarize_by_notice,
    summarize_by_region,
)
from .seen import SeenStore, item_key

SOURCE_LABELS = {"cheongyak": "청약홈", "lh": "LH", "onbid": "온비드"}
ONBID_NOTIFY_LIMIT = 500
MAX_REMIND_DAYS = 14


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("1 이상이어야 합니다.")
    return number


def _remind_days(value: str) -> int:
    number = int(value)
    if not 0 <= number <= MAX_REMIND_DAYS:
        raise argparse.ArgumentTypeError(f"0~{MAX_REMIND_DAYS}일로 적어 주세요.")
    return number


def _add_conditions(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--place",
        action="append",
        metavar="글자",
        help="주소·이름에 든 글자(강남구, 고덕동 …). 여러 번 주면 하나라도 맞는 것. LH는 주소가 없어 공고명에서만 찾음",
    )
    parser.add_argument("--min-area", type=float, metavar="㎡", help="청약: 전용면적 하한")
    parser.add_argument("--max-area", type=float, metavar="㎡", help="청약: 전용면적 상한(84는 84.99㎡도 포함)")
    parser.add_argument("--max-price", type=int, metavar="원", help="청약: 분양 최고가 상한")


def _conditions(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "places": args.place or [],
        "min_area": args.min_area,
        "max_area": args.max_area,
        "max_price": args.max_price,
    }


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"날짜는 YYYY-MM-DD로 적어 주세요: {value}") from None


def _period(args: argparse.Namespace) -> tuple[date, date]:
    if getattr(args, "month", None):
        return month_range(args.month)
    if getattr(args, "start", None):
        return args.start, args.end or today_kst()
    raise SystemExit("--month 또는 --start를 주세요.")


def _flat(obj: Any) -> dict[str, Any]:
    """자료형 하나를 표 한 줄로. 안에 든 ``item``은 펼치고, 계산 속성(property)도 넣는다."""
    row = {f.name: getattr(obj, f.name) for f in dataclasses.fields(obj) if f.name != "raw"}
    inner = row.pop("item", None)
    if dataclasses.is_dataclass(inner):
        row = {**_flat(inner), **row}
    for name in dir(type(obj)):
        if isinstance(getattr(type(obj), name), property):
            row[name] = getattr(obj, name)
    return row


COLUMNS: dict[str, list[tuple[str, str]]] = {
    "cheongyak": [
        ("house_manage_no", "주택관리번호"),
        ("kind", "유형"),
        ("region", "지역"),
        ("name", "주택명"),
        ("total_units", "세대수"),
        ("announced_on", "모집공고일"),
        ("reception_start", "접수시작"),
        ("reception_end", "접수마감"),
        ("winners_announced_on", "당첨자발표"),
    ],
    "types": [
        ("house_type", "주택형"),
        ("exclusive_area_m2", "전용㎡"),
        ("supply_area_m2", "공급㎡"),
        ("general_units", "일반"),
        ("special_units", "특공"),
        ("top_price_won", "최고가(원)"),
    ],
    "competition": [
        ("house_type", "주택형"),
        ("rank", "순위"),
        ("residence", "거주지역"),
        ("supply_units", "공급"),
        ("applicants", "접수"),
        ("rate", "경쟁률"),
        ("rate_text", "원문"),
    ],
    "scores": [
        ("house_type", "주택형"),
        ("residence", "거주지역"),
        ("lowest", "최저"),
        ("highest", "최고"),
        ("average", "평균"),
    ],
    "lh": [
        ("pan_id", "공고ID"),
        ("type_name", "유형"),
        ("detail_type_name", "세부유형"),
        ("region", "지역"),
        ("name", "공고명"),
        ("status", "상태"),
        ("posted_on", "게시일"),
        ("closes_on", "마감일"),
    ],
    "onbid": [
        ("cltr_mng_no", "물건관리번호"),
        ("location", "소재지"),
        ("usage", "용도"),
        ("name", "물건명"),
        ("appraised_won", "감정가(원)"),
        ("min_bid_text", "최저입찰가"),
        ("min_bid_ratio", "최저가율%"),
        ("failed_count", "유찰"),
        ("bid_end", "입찰마감"),
        ("status", "상태"),
    ],
    "onbid-results": [
        ("cltr_mng_no", "물건관리번호"),
        ("location", "소재지"),
        ("name", "물건명"),
        ("appraised_won", "감정가(원)"),
        ("winning_bid_won", "낙찰가(원)"),
        ("winning_ratio", "낙찰가율%"),
        ("valid_bidders", "유효입찰"),
        ("opened_at", "개찰일시"),
    ],
}


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--service-key",
        help="공공데이터포털 서비스 키. 셸 기록과 프로세스 목록에 남으니 환경변수 KR_HOUSING_SERVICE_KEY를 권장",
    )
    common.add_argument("--format", choices=("table", "json", "csv"), default="table", help="출력 형식")
    common.add_argument("--cache-dir", help="응답을 저장해 둘 디렉터리(1시간 동안 다시 쓴다)")

    parser = argparse.ArgumentParser(prog="krhousing", description="한국 청약·공매 공공데이터 조회")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    c = sub.add_parser("cheongyak", parents=[common], help="청약홈 분양 공고 목록")
    c.add_argument("--month", help="YYYY-MM")
    c.add_argument("--start", type=_date)
    c.add_argument("--end", type=_date)
    c.add_argument("--region", help="시·도(서울, 경기도 …)")
    c.add_argument(
        "--kind", action="append", help="공고 유형(apt, remainder, officetel, rental, optional). 여러 번 가능"
    )
    c.add_argument(
        "--by",
        choices=("announced", "reception"),
        default="announced",
        help="announced: 모집공고일 기준, reception: 접수 기간 기준",
    )
    _add_conditions(c)

    t = sub.add_parser("types", parents=[common], help="청약홈 공고의 주택형별 공급·분양가")
    t.add_argument("house_manage_no")
    t.add_argument("--kind")

    k = sub.add_parser("competition", parents=[common], help="청약홈 주택형별 경쟁률")
    k.add_argument("house_manage_no")
    k.add_argument("--kind", default="apt")
    k.add_argument("--cancel-resupply", action="store_true", help="계약취소 재공급 공고")

    s = sub.add_parser("scores", parents=[common], help="청약홈 주택형별 당첨 가점")
    s.add_argument("house_manage_no")
    s.add_argument("--residence", choices=("해당지역", "기타경기", "기타지역"))

    lh = sub.add_parser("lh", parents=[common], help="LH 분양·임대 공고")
    lh.add_argument("--month")
    lh.add_argument("--start", type=_date)
    lh.add_argument("--end", type=_date)
    lh.add_argument("--type", action="append", help="토지·분양·임대·주거복지·상가·신혼희망타운")
    lh.add_argument("--region")
    lh.add_argument("--status", help="공고중·접수중·접수마감·정정공고중")
    lh.add_argument("--name", help="공고명에 든 글자")

    o = sub.add_parser("onbid", parents=[common], help="온비드 부동산 공매 물건")
    o.add_argument("--month", help="입찰 기간(YYYY-MM)")
    o.add_argument("--start", type=_date)
    o.add_argument("--end", type=_date)
    o.add_argument("--region")
    o.add_argument("--sigungu")
    o.add_argument("--type", action="append", help="재산유형(압류재산, 국유재산 …)")
    o.add_argument("--usage", help="용도(주거용건물, 토지, 상가용및업무용건물 …)")
    o.add_argument("--usage-detail", help="세부 용도(아파트, 다세대주택, 근린생활시설 …)")
    o.add_argument("--max-price", type=int, help="최저입찰가 상한(원)")
    o.add_argument("--limit", type=_positive_int, default=100)

    r = sub.add_parser("onbid-results", parents=[common], help="온비드 부동산 입찰 결과")
    r.add_argument("--month", help="개찰일(YYYY-MM)")
    r.add_argument("--start", type=_date)
    r.add_argument("--end", type=_date)
    r.add_argument("--region")
    r.add_argument("--limit", type=_positive_int, default=100)

    for dated in (c, lh):
        dated.add_argument("--ics", metavar="FILE", help="접수·발표 일정을 달력 앱에서 여는 파일(.ics)로도 저장")

    for listing in (c, lh, o, r):
        listing.add_argument(
            "--only-new",
            metavar="FILE",
            help="이 파일에 기록해 둔 것 말고 새로 올라온 항목만 보여 주고, 본 것으로 기록한다(알림·정기 실행용)",
        )

    n = sub.add_parser(
        "notify",
        help="새로 올라온 공고를 텔레그램·디스코드·슬랙으로 보내기",
        description=(
            "새로 올라온 청약홈·LH·온비드 항목을 메시지로 보낸다. 보낼 곳은 환경변수 "
            "TELEGRAM_BOT_TOKEN+TELEGRAM_CHAT_ID, DISCORD_WEBHOOK_URL, SLACK_WEBHOOK_URL로 정한다. "
            "하나도 없으면 화면에 출력한다. 처음 실행하면 지금 있는 항목은 기록만 하고 시작 안내 한 건만 보낸다."
        ),
    )
    n.add_argument("--seen", required=True, metavar="FILE", help="이미 보낸 항목을 기록하는 JSON 파일")
    n.add_argument(
        "--source",
        action="append",
        choices=tuple(SOURCE_LABELS),
        help="볼 곳. 여러 번 가능(기본: cheongyak, lh)",
    )
    n.add_argument("--region", help="시·도(서울, 경기 …). 모든 곳에 적용")
    n.add_argument("--days", type=_positive_int, default=7, help="청약·LH: 최근 며칠 안에 올라온 공고를 볼지(기본 7)")
    n.add_argument("--kind", action="append", help="청약 공고 유형(apt, remainder, officetel, rental, optional)")
    n.add_argument("--lh-type", action="append", help="LH 공고유형(분양, 임대 …)")
    n.add_argument("--onbid-type", action="append", help="온비드 재산유형(압류재산, 국유재산 …)")
    n.add_argument("--onbid-usage", help="온비드 용도(주거용건물, 토지, 상가용및업무용건물 …)")
    n.add_argument("--onbid-usage-detail", help="온비드 세부 용도(아파트, 다세대주택 …)")
    n.add_argument("--onbid-max-price", type=int, help="온비드 최저입찰가 상한(원)")
    _add_conditions(n)
    n.add_argument(
        "--remind",
        type=_remind_days,
        nargs="?",
        const=1,
        metavar="일",
        help="청약 접수일(특별공급·1순위·2순위)과 당첨자 발표일, LH 접수 마감을 며칠 전부터 한 번 더 알림"
        f"(숫자를 빼면 하루 전, 최대 {MAX_REMIND_DAYS})",
    )
    n.add_argument("--max-items", type=_positive_int, default=30, help="한 번에 자세히 보낼 최대 건수(넘으면 건수만)")
    n.add_argument("--send-first-run", action="store_true", help="처음 실행에도 지금 있는 항목을 모두 보낸다")
    n.add_argument("--dry-run", action="store_true", help="보내지 않고 화면에만 출력하며, 기록도 남기지 않는다")
    n.add_argument("--service-key", help="공공데이터포털 서비스 키(환경변수 KR_HOUSING_SERVICE_KEY 권장)")
    n.add_argument("--cache-dir", help=argparse.SUPPRESS)

    g = sub.add_parser(
        "score",
        parents=[common],
        help="청약 가점 계산(84점 만점), 공고의 과거 당첨 가점과 비교",
        description="민영주택 가점제 점수를 계산합니다. 참고용이니 신청 전에 청약홈·모집공고문으로 확인하세요.",
    )
    g.add_argument("--dependents", type=int, required=True, help="부양가족 수(본인 제외)")
    g.add_argument("--homeless-months", type=int, help="무주택기간(개월). 아니면 --birth로 계산")
    g.add_argument("--birth", type=_date, help="생년월일. 무주택기간을 30세(또는 그 전 혼인신고일)부터 센다")
    g.add_argument("--married", type=_date, help="혼인신고일")
    g.add_argument("--homeless-since", type=_date, help="주택을 가졌던 적이 있으면 마지막으로 무주택자가 된 날")
    g.add_argument("--account-months", type=int, help="청약통장 가입기간(개월)")
    g.add_argument("--account-since", type=_date, help="청약통장 최초 가입일")
    g.add_argument("--spouse-account-months", type=int, help="배우자 청약통장 가입기간(개월)")
    g.add_argument("--spouse-account-since", type=_date, help="배우자 청약통장 최초 가입일")
    g.add_argument("--on", type=_date, help="기준일(입주자모집공고일). 기본은 오늘")
    g.add_argument("--house", metavar="HOUSE_MANAGE_NO", help="이 공고의 주택형별 당첨 가점과 비교(서비스 키 필요)")
    g.add_argument("--residence", choices=("해당지역", "기타경기", "기타지역"), help="비교할 거주지역")
    g.add_argument(
        "--recent",
        type=_positive_int,
        metavar="개월",
        help="최근 몇 개월(최대 12) 안에 당첨자를 발표한 단지 중 내 가점이 닿는 곳을 지역별로 찾기(서비스 키 필요)",
    )
    g.add_argument("--region", help="--recent로 볼 시·도(비우면 전국)")
    g.add_argument("--all", action="store_true", help="--recent에서 내 가점이 닿지 않는 단지도 함께 보기")
    g.add_argument("--limit", type=_positive_int, default=30, help="--recent 표에 보일 최대 단지 수(기본 30)")
    return parser


def run(args: argparse.Namespace) -> list[Any]:
    options: dict[str, Any] = {"service_key": args.service_key}
    if args.cache_dir:
        options["cache"] = FileCache(args.cache_dir)
    cmd = args.command
    if cmd in {"cheongyak", "types", "competition", "scores"}:
        with ApplyhomeClient(**options) as client:
            if cmd == "cheongyak":
                start, end = _period(args)
                kinds = [NoticeKind.parse(k) for k in args.kind] if args.kind else None
                found = client.notices(start=start, end=end, kinds=kinds, region=args.region, by=args.by)
                return [fit.notice for fit in filter_notices(client, found, **_conditions(args))]
            if cmd == "types":
                return client.house_types(args.house_manage_no, args.kind)
            if cmd == "competition":
                return client.competition(args.house_manage_no, args.kind, cancel_resupply=args.cancel_resupply)
            return client.winning_scores(args.house_manage_no, residence=args.residence)
    if cmd == "lh":
        start, end = _period(args)
        types = [NoticeType.parse(t) for t in args.type] if args.type else None
        with LhClient(**options) as client:
            return client.notices(start, end, types=types, region=args.region, status=args.status, name=args.name)
    with OnbidClient(**options) as client:
        if cmd == "onbid":
            bid_start: date | None = None
            bid_end: date | None = None
            if args.month or args.start:
                bid_start, bid_end = _period(args)
            return client.items(
                region=args.region,
                sigungu=args.sigungu,
                property_types=args.type,
                bid_start=bid_start,
                bid_end=bid_end,
                usage=args.usage,
                usage_detail=args.usage_detail,
                max_price=args.max_price,
                limit=args.limit,
            )
        start, end = _period(args)
        return client.bid_results(start, end, region=args.region, limit=args.limit)


@dataclasses.dataclass
class _Collected:
    fresh: list[Any] = dataclasses.field(default_factory=list)  #: 처음 보는 항목
    events: list[ScheduleEvent] = dataclasses.field(default_factory=list)  #: 아직 알리지 않은 다가오는 일정
    notes: dict[str, str] = dataclasses.field(default_factory=dict)  #: 항목 키 → 맞는 주택형 한 줄
    errors: list[str] = dataclasses.field(default_factory=list)


def _event_key(event: ScheduleEvent) -> str:
    return event.key


def _collect(args: argparse.Namespace, store: SeenStore) -> _Collected:
    """notify가 볼 곳마다 새 항목과 다가오는 일정을 모은다. 한 곳이 실패해도 나머지는 계속한다."""
    options: dict[str, Any] = {"service_key": args.service_key}
    if args.cache_dir:
        options["cache"] = FileCache(args.cache_dir)
    today = today_kst()
    since = today - timedelta(days=args.days)
    # 접수·발표는 공고가 올라온 지 한참 뒤에 있다. 일정을 볼 때는 더 앞의 공고부터 받는다.
    first = since if args.remind is None else min(since, today - timedelta(days=ANNOUNCE_LOOKBACK_DAYS))
    places = args.place or []
    out = _Collected()

    def due(items: list[Any]) -> list[ScheduleEvent]:
        if args.remind is None:
            return []
        return store.new(upcoming_events(items, today=today, days=args.remind), _event_key)

    for source in dict.fromkeys(args.source or ["cheongyak", "lh"]):
        try:
            if source == "cheongyak":
                kinds = [NoticeKind.parse(k) for k in args.kind] if args.kind else None
                with ApplyhomeClient(**options) as applyhome:
                    # 모집공고일이 며칠 뒤로 잡혀 먼저 올라오는 공고도 잡도록 끝을 조금 넉넉히 둔다.
                    found = applyhome.notices(
                        start=first,
                        end=today + timedelta(days=max(7, args.remind or 0)),
                        kinds=kinds,
                        region=args.region,
                    )
                    fresh = store.new(n for n in found if n.announced_on and n.announced_on >= since)
                    events = due(found)
                    # 보낼 공고만 주택형을 조회한다.
                    wanted = {item_key(n): n for n in [*fresh, *(e.item for e in events)]}
                    fits = {
                        item_key(fit.notice): fit
                        for fit in filter_notices(applyhome, wanted.values(), **_conditions(args))
                    }
                out.fresh += [n for n in fresh if item_key(n) in fits]
                out.events += [e for e in events if item_key(e.item) in fits]
                out.notes.update({k: format_house_types(f.house_types) for k, f in fits.items() if f.house_types})
            elif source == "lh":
                types = [NoticeType.parse(t) for t in args.lh_type] if args.lh_type else None
                with LhClient(**options) as lh:
                    posted = lh.notices(since, today, types=types, region=args.region)
                    # 몇 달 전에 올라와 이제 마감하는 공고가 많아, 일정은 열려 있는 공고 전부에서 찾는다.
                    still_open = [] if args.remind is None else lh.open_notices(types=types, region=args.region)
                out.fresh += store.new(n for n in posted if matches_place(n, places))
                out.events += due([n for n in still_open if matches_place(n, places)])
            else:
                # 새로 나온 공매 물건은 입찰이 앞으로 30일 안에 열리는 것들 사이에 있다.
                with OnbidClient(**options) as onbid:
                    lots = onbid.items(
                        region=args.region,
                        property_types=args.onbid_type,
                        bid_start=today,
                        bid_end=today + timedelta(days=30),
                        usage=args.onbid_usage,
                        usage_detail=args.onbid_usage_detail,
                        max_price=args.onbid_max_price,
                        limit=ONBID_NOTIFY_LIMIT + 1,
                    )
                if len(lots) > ONBID_NOTIFY_LIMIT:
                    lots = lots[:ONBID_NOTIFY_LIMIT]
                    print(
                        f"알림: 온비드 물건이 {ONBID_NOTIFY_LIMIT}건을 넘어 앞 {ONBID_NOTIFY_LIMIT}건만 봤습니다. "
                        "--region, --onbid-usage, --onbid-max-price로 조건을 좁혀 주세요.",
                        file=sys.stderr,
                    )
                out.fresh += store.new(lot for lot in lots if matches_place(lot, places))
        except (KrHousingError, ValueError) as exc:
            out.errors.append(f"{SOURCE_LABELS[source]}: {exc}")
    return out


def _check_notify(args: argparse.Namespace) -> None:
    """볼 곳과 맞지 않아 아무 효과가 없는 조건을 조용히 넘기지 않는다."""
    sources = set(args.source or ["cheongyak", "lh"])
    if "cheongyak" not in sources and any(v is not None for v in (args.min_area, args.max_area, args.max_price)):
        raise ValueError("--min-area, --max-area, --max-price는 청약홈 공고에만 쓸 수 있습니다(--source cheongyak).")
    if args.remind is not None and sources == {"onbid"}:
        raise ValueError("--remind는 청약홈과 LH 공고에만 쓸 수 있습니다.")


def notify(args: argparse.Namespace) -> int:
    try:
        _check_notify(args)
        first_run = not Path(args.seen).expanduser().exists()
        store = SeenStore(args.seen)
        channels = [] if args.dry_run else channels_from_env()
    except (KrHousingError, ValueError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    found = _collect(args, store)
    fresh, events = found.fresh, found.events
    for error in found.errors:
        print(f"오류({error})", file=sys.stderr)
    if found.errors and not (fresh or events):
        return 1
    skip_first = first_run and not args.send_first_run

    def texts(limit: int) -> list[str]:
        messages: list[str] = []
        if skip_first:
            skipped = f"지금 올라와 있는 {len(fresh)}건은 건너뛰고, " if fresh else ""
            messages.append(f"kr-housing-data 알림을 시작했습니다. {skipped}다음 실행부터 새로 올라온 것만 보냅니다.")
        # 다가오는 일정은 놓치면 안 되므로 처음 실행에도 보낸다.
        if events:
            messages += build_event_messages(
                events, today=today_kst(), limit=limit, max_items=args.max_items, notes=found.notes
            )
        # 방금 일정으로 자세히 적은 공고는 새 공고로 또 적지 않는다.
        detailed = {item_key(e.item) for e in sorted(events, key=lambda e: e.on)[: args.max_items]}
        posted = [item for item in fresh if item_key(item) not in detailed]
        if posted and not skip_first:
            messages += build_messages(posted, limit=limit, max_items=args.max_items, notes=found.notes)
        return messages

    if not fresh and not events and not skip_first:
        print("새로 올라온 항목이 없습니다." if args.remind is None else "새로 올라온 항목과 다가오는 일정이 없습니다.")
    try:
        if not channels:
            for text in texts(4000):
                print(text, end="\n\n")
        for channel in channels:
            if messages := texts(channel.limit):
                send(channel, messages)
        if not args.dry_run:
            store.mark(fresh)
            store.mark(events, _event_key)
    except (NotifyError, OSError) as exc:
        # 보내지 못했으면 기록하지 않는다. 다음 실행에서 다시 보낸다.
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    return 1 if found.errors else 0


SCORE_COLUMNS = [("item", "항목"), ("value", "입력"), ("points", "점수"), ("max", "상한")]
COMPARE_COLUMNS = [
    ("house_type", "주택형"),
    ("residence", "거주지역"),
    ("my_score", "내 가점"),
    ("lowest", "최저"),
    ("average", "평균"),
    ("highest", "최고"),
    ("margin", "최저와 차이"),
    ("position", "위치"),
]

NOTICE_COLUMNS = [
    ("region", "지역"),
    ("name", "단지"),
    ("winners_announced_on", "당첨 발표"),
    ("types", "닿는 주택형"),
    ("lowest_local", "해당지역 최저"),
    ("lowest_gyeonggi", "기타경기 최저"),
    ("lowest_other", "기타지역 최저"),
    ("house_manage_no", "주택관리번호"),
]
REGION_COLUMNS = [("region", "지역"), ("notices", "비교한 단지"), ("reachable", "닿는 단지")]
MATCH_COLUMNS = [
    ("region", "지역"),
    ("name", "단지"),
    ("winners_announced_on", "당첨 발표"),
    ("house_type", "주택형"),
    ("residence", "거주지역"),
    ("lowest", "최저"),
    ("average", "평균"),
    ("margin", "최저와 차이"),
    ("house_manage_no", "주택관리번호"),
]


def _print_recent(args: argparse.Namespace, result: CheongyakScore, matches: list[NoticeMatch]) -> None:
    place = args.region or "전국"
    end = args.on or today_kst()
    print(f"\n최근 {args.recent}개월 {place} APT 당첨 가점과 비교 (내 가점 {result.total}점)")
    print(f"당첨자 발표일 {months_ago(end, args.recent)} ~ {end} · 최대 {MAX_RECENT_MONTHS}개월까지 볼 수 있습니다.\n")
    if not matches:
        print("비교할 당첨 가점 자료가 없습니다. 기간을 늘리거나 지역을 바꿔 보세요.")
        return
    print(render([dataclasses.asdict(r) for r in summarize_by_region(matches)], REGION_COLUMNS, "table"))
    shown = [s for s in summarize_by_notice(matches) if args.all or s.reachable_types]
    print()
    if shown:
        rows = [
            {**dataclasses.asdict(s), "types": f"{s.house_types}개 중 {s.reachable_types}개"}
            for s in shown[: args.limit]
        ]
        print(render(rows, NOTICE_COLUMNS, "table"))
        if len(shown) > args.limit:
            print(f"… 외 {len(shown) - args.limit}곳. --limit이나 --region으로 조절하세요.")
        print("\n주택형별 점수는 --house 주택관리번호로 볼 수 있습니다.", end="")
    else:
        print("최저 당첨 가점에 닿는 단지가 없습니다. --all을 주면 모두 볼 수 있습니다.")
    print(
        "\n해당지역은 그 지역에 사는 사람, 기타지역은 다른 지역에 사는 사람의 당첨 가점입니다."
        "\n추첨제 물량은 들어 있지 않습니다."
        "\n지난 결과일 뿐 다음 당첨을 보장하지 않습니다. 최저 가점과 같으면 동점이라 통장 가입기간으로 갈립니다."
    )


def _months(months: int | None, since: date | None, on: date, name: str, *, required: bool) -> int:
    if months is not None and since is not None:
        raise ValueError(f"--{name}-months와 --{name}-since 중 하나만 주세요.")
    if since is not None:
        return months_between(since, on)
    if months is None:
        if required:
            raise ValueError(f"--{name}-months 또는 --{name}-since를 주세요.")
        return 0
    return months


def score(args: argparse.Namespace) -> int:
    try:
        on = args.on or today_kst()
        if args.homeless_months is not None and args.birth is not None:
            raise ValueError("--homeless-months와 --birth 중 하나만 주세요.")
        if args.homeless_months is not None:
            homeless: int | None = args.homeless_months
        elif args.birth is not None:
            homeless = homeless_months(
                birth=args.birth, on=on, married_on=args.married, homeless_since=args.homeless_since
            )
        else:
            raise ValueError("--homeless-months 또는 --birth를 주세요.")
        result = calculate_score(
            dependents=args.dependents,
            account_months=_months(args.account_months, args.account_since, on, "account", required=True),
            homeless_months=homeless,
            spouse_account_months=_months(
                args.spouse_account_months, args.spouse_account_since, on, "spouse-account", required=False
            ),
        )
        if args.house and args.recent:
            raise ValueError("--house와 --recent 중 하나만 주세요.")
        if not args.recent and (args.region or args.all):
            raise ValueError("--region과 --all은 --recent와 함께 씁니다.")
        comparisons = []
        matches: list[NoticeMatch] = []
        if args.house or args.recent:
            options: dict[str, Any] = {"service_key": args.service_key}
            if args.cache_dir:
                options["cache"] = FileCache(args.cache_dir)
            with ApplyhomeClient(**options) as client:
                if args.house:
                    winners = client.winning_scores(args.house, residence=args.residence)
                    comparisons = compare_with_winners(result, winners)
                else:
                    matches = match_recent_notices(
                        client, result, months=args.recent, region=args.region, residence=args.residence, until=on
                    )
    except (KrHousingError, ValueError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    if args.format == "json":
        data: dict[str, Any] = {"score": result, "comparison": comparisons}
        if args.recent:
            shown = matches if args.all else [m for m in matches if m.reachable]
            data = {"score": result, "regions": summarize_by_region(matches), "matches": shown}
        print(json.dumps(plain(data), ensure_ascii=False, indent=2))
        return 0

    def ym(months: int | None) -> str:
        return "시작 전" if months is None else f"{months // 12}년 {months % 12}개월"

    account_value = ym(result.account_months)
    if result.spouse_account_months:
        bonus = f"+{result.spouse_bonus}점" if result.spouse_bonus else "이미 17점이라 +0점"
        account_value += f" (배우자 {ym(result.spouse_account_months)}, {bonus})"
    rows = [
        {"item": "무주택기간", "value": ym(result.homeless_months), "points": result.homeless_points, "max": 32},
        {"item": "부양가족", "value": f"{result.dependents}명", "points": result.dependents_points, "max": 35},
        {"item": "청약통장 가입기간", "value": account_value, "points": result.account_points, "max": 17},
        {"item": "합계", "value": "", "points": result.total, "max": 84},
    ]
    if args.format == "csv" and args.house:
        print(render([dataclasses.asdict(c) for c in comparisons], COMPARE_COLUMNS, "csv"))
        return 0
    if args.format == "csv" and args.recent:
        shown = matches if args.all else [m for m in matches if m.reachable]
        print(render([dataclasses.asdict(m) for m in shown], MATCH_COLUMNS, "csv"))
        return 0
    print(render(rows, SCORE_COLUMNS, args.format))
    if args.recent:
        _print_recent(args, result, matches)
    if args.house and args.format == "table":
        print()
        if comparisons:
            print(render([dataclasses.asdict(c) for c in comparisons], COMPARE_COLUMNS, "table"))
            print("\n지난 공고의 결과일 뿐 다음 당첨을 보장하지 않습니다. 동점이면 통장 가입기간이 긴 사람이 뽑힙니다.")
        else:
            print("이 공고의 당첨 가점 자료가 없습니다(당첨자 발표 전이거나 가점제 주택형이 없음).")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "notify":
        return notify(args)
    if args.command == "score":
        return score(args)
    try:
        results = run(args)
        if getattr(args, "ics", None):
            calendar = to_calendar(results)
            with open(Path(args.ics).expanduser(), "w", encoding="utf-8", newline="") as fh:
                fh.write(calendar)
            print(f"달력 파일을 저장했습니다: {args.ics} (공고 {len(results)}건)", file=sys.stderr)
        if getattr(args, "only_new", None):
            results = SeenStore(args.only_new).filter_new(results)
    except (KrHousingError, ValueError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    print(render([_flat(r) for r in results], COLUMNS[args.command], args.format))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
