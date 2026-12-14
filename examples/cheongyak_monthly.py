"""한 달 동안 접수하는 청약 공고와 주택형별 분양가를 정리한다.

export KR_HOUSING_SERVICE_KEY="발급받은 키"
python examples/cheongyak_monthly.py 2027-01 서울
"""

from __future__ import annotations

import sys

from kr_housing_data import ApplyhomeClient


def main(month: str, region: str | None) -> None:
    with ApplyhomeClient() as client:
        notices = client.notices(month=month, region=region, by="reception")
        print(f"{month} 접수 공고 {len(notices)}건" + (f" ({region})" if region else ""))
        for notice in notices:
            print(f"\n[{notice.kind.value}] {notice.name} · {notice.total_units or '?'}세대")
            print(f"  접수 {notice.reception_start} ~ {notice.reception_end}")
            print(f"  당첨자 발표 {notice.winners_announced_on}")
            for house_type in client.house_types(notice.house_manage_no, notice.kind):
                price = f"{house_type.top_price_won / 1e8:.2f}억" if house_type.top_price_won else "-"
                print(f"  {house_type.house_type:>12}  전용 {house_type.exclusive_area_m2 or 0:6.2f}㎡  최고가 {price}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "2027-01", sys.argv[2] if len(sys.argv) > 2 else None)
