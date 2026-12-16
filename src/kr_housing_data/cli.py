"""``krhousing`` 명령줄 도구.

예::

    krhousing cheongyak --region 서울 --month 2027-01
    krhousing competition 2027000011
    krhousing lh --month 2027-01 --type 임대 --region 경기
    krhousing onbid --region 서울 --month 2027-01 --limit 20

서비스 키는 ``--service-key`` 또는 환경변수 ``KR_HOUSING_SERVICE_KEY``로 넣는다.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

from . import __version__
from ._output import render
from .applyhome import ApplyhomeClient, NoticeKind, month_range
from .cache import FileCache
from .errors import KrHousingError
from .lh import LhClient, NoticeType
from .onbid import OnbidClient
from .seen import SeenStore


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("1 이상이어야 합니다.")
    return number


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"날짜는 YYYY-MM-DD로 적어 주세요: {value}") from None


def _period(args: argparse.Namespace) -> tuple[date, date]:
    if getattr(args, "month", None):
        return month_range(args.month)
    if getattr(args, "start", None):
        return args.start, args.end or date.today()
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
    o.add_argument("--usage", help="용도 대분류(토지, 주거용건물 …)")
    o.add_argument("--max-price", type=int, help="최저입찰가 상한(원)")
    o.add_argument("--limit", type=_positive_int, default=100)

    r = sub.add_parser("onbid-results", parents=[common], help="온비드 부동산 입찰 결과")
    r.add_argument("--month", help="개찰일(YYYY-MM)")
    r.add_argument("--start", type=_date)
    r.add_argument("--end", type=_date)
    r.add_argument("--region")
    r.add_argument("--limit", type=_positive_int, default=100)

    for listing in (c, lh, o, r):
        listing.add_argument(
            "--only-new",
            metavar="FILE",
            help="이 파일에 기록해 둔 것 말고 새로 올라온 항목만 보여 주고, 본 것으로 기록한다(알림·정기 실행용)",
        )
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
                return client.notices(start=start, end=end, kinds=kinds, region=args.region, by=args.by)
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
                max_price=args.max_price,
                limit=args.limit,
            )
        start, end = _period(args)
        return client.bid_results(start, end, region=args.region, limit=args.limit)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        results = run(args)
        if getattr(args, "only_new", None):
            results = SeenStore(args.only_new).filter_new(results)
    except (KrHousingError, ValueError, OSError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    print(render([_flat(r) for r in results], COLUMNS[args.command], args.format))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
