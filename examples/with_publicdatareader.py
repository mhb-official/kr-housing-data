"""청약 공고 주변의 아파트 실거래가를 PublicDataReader로 함께 본다.

실거래가는 PublicDataReader(https://github.com/WooilJeong/PublicDataReader)가 다루므로
이 라이브러리에는 넣지 않았다. 두 라이브러리는 같은 공공데이터포털 키를 쓸 수 있다
(국토교통부 아파트 매매 실거래가 서비스 활용신청이 따로 필요하다).

    pip install kr-housing-data PublicDataReader
    export KR_HOUSING_SERVICE_KEY="발급받은 키"
    python examples/with_publicdatareader.py 2027000011 11650 202612
"""

from __future__ import annotations

import os
import sys

from kr_housing_data import ApplyhomeClient


def main(house_manage_no: str, sigungu_code: str, year_month: str) -> None:
    from PublicDataReader import TransactionPrice  # pip install PublicDataReader

    with ApplyhomeClient() as client:
        notice = client.notice(house_manage_no)
        types = client.house_types(house_manage_no)
    if notice is None:
        raise SystemExit("공고를 찾지 못했습니다.")
    print(f"{notice.name} ({notice.address})")
    for t in types:
        if t.top_price_won and t.exclusive_area_m2:
            print(f"  분양 {t.house_type}: {t.top_price_won / t.exclusive_area_m2 / 1e4:,.0f}만원/㎡(전용)")

    api = TransactionPrice(os.environ["KR_HOUSING_SERVICE_KEY"])
    df = api.get_data(property_type="아파트", trade_type="매매", sigungu_code=sigungu_code, year_month=year_month)
    print(df.head(20))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("사용법: python examples/with_publicdatareader.py 주택관리번호 시군구코드5자리 YYYYMM")
    main(*sys.argv[1:])
