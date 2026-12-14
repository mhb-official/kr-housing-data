"""실제 공공데이터포털 API를 서비스마다 한 번씩 불러, 라이브러리가 응답을 제대로 읽는지 점검한다.

CI에서는 돌리지 않는다. 관리자가 자기 키로 가끔 돌린다. 키는 환경변수로만 받고, 출력에는
키·요청 주소를 넣지 않는다(건수, 정리된 값 몇 개, 응답에 없던 칸 이름만 찍는다).

    read -rs "KR_HOUSING_SERVICE_KEY?서비스 키: " && export KR_HOUSING_SERVICE_KEY
    python scripts/live_check.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from kr_housing_data import ApplyhomeClient, LhClient, OnbidClient, __version__
from kr_housing_data.errors import KrHousingError

results: list[tuple[str, str]] = []


def check(label: str, run: Callable[[], Any], expect: tuple[str, ...] = ()) -> Any:
    """``run``을 한 번 부르고 결과를 한 줄로 찍는다. ``expect``는 원래 응답 행에 있어야 할 칸 이름."""
    try:
        value = run()
    except KrHousingError as exc:
        print(f"[FAIL] {label}: {type(exc).__name__}: {exc}")
        results.append((label, "FAIL"))
        return None
    except Exception as exc:  # 예상 못 한 해석 오류. 문구에 키가 실릴 일은 없지만 종류와 문구만 찍는다.
        print(f"[FAIL] {label}: {type(exc).__name__}: {str(exc)[:200]}")
        results.append((label, "FAIL"))
        return None
    rows = value if isinstance(value, list) else ([value] if value is not None else [])
    if not rows:
        print(f"[EMPTY] {label}: 0건 (조건에 맞는 자료가 없거나, 조건이 무시됐을 수 있음)")
        results.append((label, "EMPTY"))
        return value
    raw = getattr(rows[0], "raw", None) or getattr(getattr(rows[0], "item", None), "raw", {}) or {}
    missing = [name for name in expect if name not in raw]
    status = "WARN" if missing else "OK"
    print(f"[{status}] {label}: {len(rows)}건")
    print(f"        첫 행: {summary(rows[0])}")
    if missing:
        print(f"        응답에 없던 칸: {', '.join(missing)}")
    results.append((label, status))
    return value


def summary(obj: Any) -> str:
    fields = getattr(obj, "__dataclass_fields__", {})
    parts = []
    for name in fields:
        if name == "raw":
            continue
        value = getattr(obj, name)
        if name == "item":
            parts.append(f"item=({summary(value)})")
        elif value not in (None, "", [], {}):
            parts.append(f"{name}={value!r}"[:60])
        if len(parts) >= 8:
            break
    return ", ".join(parts)


def main() -> int:
    today = date.today()
    print(f"kr-housing-data {__version__} 실제 호출 점검 ({today})\n")

    print("── 청약홈")
    applyhome = ApplyhomeClient()
    notices = (
        check(
            "분양정보 APT 공고(최근 60일)",
            lambda: applyhome.notices(start=today - timedelta(days=60), end=today, kinds=["apt"]),
            ("HOUSE_MANAGE_NO", "HOUSE_NM", "RCRIT_PBLANC_DE", "SUBSCRPT_AREA_CODE_NM", "TOT_SUPLY_HSHLDCO"),
        )
        or []
    )
    if notices:
        first = notices[0]
        check(
            "주택형",
            lambda: applyhome.house_types(first.house_manage_no, "apt"),
            ("HOUSE_TY", "SUPLY_HSHLDCO", "LTTOT_TOP_AMOUNT"),
        )
    received = [n for n in notices if n.reception_end and n.reception_end < today]
    if received:
        target = received[-1]
        check(
            f"경쟁률({target.house_manage_no})",
            lambda: applyhome.competition(target.house_manage_no),
            ("HOUSE_TY", "SUBSCRPT_RANK_CODE", "RESIDE_SENM", "REQ_CNT", "CMPET_RATE"),
        )
        check(
            f"특별공급 신청현황({target.house_manage_no})",
            lambda: applyhome.special_supply_status(target.house_manage_no),
            ("HOUSE_TY", "SPSPLY_HSHLDCO"),
        )
    else:
        print("[SKIP] 경쟁률·특별공급: 접수가 끝난 공고가 없음")
    announced = [n for n in notices if n.winners_announced_on and n.winners_announced_on < today]
    if announced:
        target2 = announced[-1]
        check(
            f"당첨 가점({target2.house_manage_no})",
            lambda: applyhome.winning_scores(target2.house_manage_no),
            ("HOUSE_TY", "RESIDE_SENM", "LWET_SCORE", "TOP_SCORE", "AVRG_SCORE"),
        )
    else:
        print("[SKIP] 당첨 가점: 당첨자 발표가 지난 공고가 없음")
    start_month = (today.replace(day=1) - timedelta(days=150)).strftime("%Y-%m")
    check(
        f"월별 당첨 가점 통계({start_month}~)",
        lambda: applyhome.score_stats(start_month=start_month),
        ("STAT_DE", "SUBSCRPT_AREA_CODE_NM", "AVRG_SCORE"),
    )
    check(
        f"연령대별 당첨자 통계(전국, {start_month}~)",
        lambda: applyhome.age_stats("winners", start_month=start_month),
        ("STAT_DE",),
    )
    check(
        f"연령대별 신청자 통계(지역별, {start_month}~)",
        lambda: applyhome.age_stats("applicants", start_month=start_month, by_region=True),
        ("STAT_DE",),
    )

    print("\n── LH")
    lh = LhClient()
    lh_notices = (
        check(
            "분양·임대 공고(최근 30일)",
            lambda: lh.notices(today - timedelta(days=30), today),
            ("PAN_ID", "PAN_NM", "UPP_AIS_TP_CD", "CNP_CD_NM", "PAN_SS", "SPL_INF_TP_CD"),
        )
        or []
    )
    if lh_notices:
        check("공고 상세", lambda: lh.detail(lh_notices[0]))

    print("\n── 온비드")
    onbid = OnbidClient()
    items = (
        check(
            "부동산 물건목록(전국 5건)",
            lambda: onbid.items(limit=5),
            (
                "cltrMngNo",
                "pbctCdtnNo",
                "onbidCltrNm",
                "lctnSdnm",
                "apslEvlAmt",
                "lowstBidPrcIndctCont",
                "cltrBidBgngDt",
                "cltrBidEndDt",
            ),
        )
        or []
    )
    seoul = check("부동산 물건목록(서울 5건, 시도 조건 확인)", lambda: onbid.items(region="서울", limit=5)) or []
    if items and not seoul:
        print("        주의: 전국은 있는데 서울이 0건입니다. lctnSdnm 값 형식(서울 / 서울특별시)을 확인해야 합니다.")
    elif seoul and any(i.sido != "서울" for i in seoul):
        print("        주의: 서울 조건인데 다른 시도 물건이 섞였습니다. 조건이 무시됐을 수 있습니다.")
    if items:
        check("물건 상세", lambda: onbid.detail(items[0].cltr_mng_no, items[0].pbct_cdtn_no), ("cltrMngNo", "zadrNm"))
    check(
        "입찰결과(최근 14일, 5건)",
        lambda: onbid.bid_results(today - timedelta(days=14), today, limit=5),
        ("cltrMngNo", "scfbAmt", "cltrOpbdDt"),
    )

    print("\n── 요약")
    for label, status in results:
        print(f"  {status:5} {label}")
    return 1 if any(status == "FAIL" for _, status in results) else 0


if __name__ == "__main__":
    sys.exit(main())
