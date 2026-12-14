"""감정가 대비 최저입찰가가 낮은(여러 번 유찰된) 공매 물건을 찾는다.

export KR_HOUSING_SERVICE_KEY="발급받은 키"
python examples/onbid_discount.py 서울 70
"""

from __future__ import annotations

import sys
from datetime import date, timedelta

from kr_housing_data import OnbidClient


def main(region: str, max_ratio: float) -> None:
    today = date.today()
    with OnbidClient() as client:
        items = client.items(region=region, bid_start=today, bid_end=today + timedelta(days=30), limit=500)
    cheap = sorted(
        (i for i in items if i.min_bid_ratio and i.min_bid_ratio <= max_ratio), key=lambda i: i.min_bid_ratio or 100
    )
    print(f"{region} 앞으로 30일 입찰 물건 {len(items)}건 중 최저가율 {max_ratio}% 이하 {len(cheap)}건")
    for item in cheap[:30]:
        print(
            f"{item.min_bid_ratio:5.1f}%  유찰 {item.failed_count or 0}회  {item.usage:<20} {item.location}  "
            f"감정가 {item.appraised_won or 0:,}원 → 최저 {item.min_bid_text}"
        )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "서울", float(sys.argv[2]) if len(sys.argv) > 2 else 70)
