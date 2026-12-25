# kr-housing-data

<!-- mcp-name: io.github.mhb-official/kr-housing-data -->

[![CI](https://github.com/mhb-official/kr-housing-data/actions/workflows/ci.yml/badge.svg)](https://github.com/mhb-official/kr-housing-data/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/kr-housing-data.svg)](https://pypi.org/project/kr-housing-data/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**한국 청약·공매 공공데이터를 파이썬에서 바로 쓰는 라이브러리**입니다. [English](README.en.md)

공공데이터포털(data.go.kr)의 청약홈·LH·온비드 OpenAPI를 감싸서, 응답을 정리된 자료형으로 돌려줍니다.

- **청약홈(한국부동산원)**: 분양 공고, 주택형별 분양가, 경쟁률, 특별공급 신청 현황, 당첨 가점, 월별 당첨자 통계
- **LH(한국토지주택공사)**: 분양·임대 공고 목록, 첨부 공고문, 청약 접수 기간
- **온비드(한국자산관리공사)**: 부동산 공매 물건, 물건 상세, 입찰 결과(낙찰가·낙찰가율)
- **청약 가점 계산**: 무주택기간·부양가족·통장 가입기간으로 84점 만점 가점을 계산하고, 최근 어느 지역·단지의 최저 당첨 가점에 닿는지 비교
- **새 공고 알림**: 새로 올라온 청약·LH·공매 공고를 텔레그램·디스코드·슬랙으로. 특별공급·1순위·2순위 접수일과 당첨자 발표일 하루 전에 한 번 더 알려 줍니다. GitHub Actions 템플릿을 넣으면 서버 없이 돌아갑니다
- **내 조건으로 고르기**: 구·동 이름, 전용면적, 분양가 상한. 접수·발표 일정은 휴대폰 달력 파일(.ics)로도 저장
- **MCP 서버**: Claude·Codex 같은 AI 도구에서 위 데이터를 바로 조회. "이번 주에 마감하는 서울 아파트"처럼 물어볼 수 있습니다

같은 API를 쓰는 개인 도구가 많지만, 다들 페이지 넘김·날짜 형식·오류 처리를 처음부터 다시 짭니다.
이 라이브러리는 그 반복을 없애려고 만들었습니다.

## 무엇을 맞춰 주나

| 문제 | 이 라이브러리 |
|---|---|
| 날짜가 `2026-11-20`, `20261120`, `2026.11.20`, `202611201000` 등 제각각 | 모두 `datetime.date` / `datetime` |
| 청약홈 분양가는 만원 단위 문자열(`"98,500"`) | 원 단위 `int` (`985_000_000`) |
| 주택형 `"084.9904A"`에 면적이 섞여 있음 | `exclusive_area_m2=84.9904` |
| 특별공급·1순위·2순위 접수일이 거주지역별로 열 몇 개 칸에 흩어져 있음 | `stages`에 단계별 기간으로 정리. 1순위 날짜가 지역마다 다르면 나눠 줌 |
| 시·도 이름이 `서울` / `서울특별시` / 주소 문자열로 다름 | 짧은 이름(`서울`)으로 통일 |
| LH·온비드는 광주·전남을 `전남광주통합특별시`로 묶음(온비드는 옛 이름을 받지 않음) | `"광주·전남"`으로 맞추고, 광주·전남으로 찾으면 통합 이름으로 보냄 |
| 서비스마다 다른 페이지 넘김 | 자동으로 끝까지 |
| 일시적 오류(429, 5xx, 연결 끊김) | 지수 백오프로 재시도 |
| 키 오류 모양이 게이트웨이마다 다름(odcloud 401 JSON, apis.data.go.kr 403 JSON) | `ServiceKeyError` 예외 |
| 서비스 키가 요청 주소에 실려 오류 문구로 샘 | 예외 문구에 주소·키를 넣지 않음 |

원래 응답 행은 모든 자료형의 `raw`에 그대로 남아 있습니다.

## 설치

```bash
pip install kr-housing-data
pip install "kr-housing-data[pandas]"  # DataFrame 변환까지
```

파이썬 3.10 이상, 의존성은 `httpx` 하나입니다.

## 서비스 키

[공공데이터포털](https://www.data.go.kr)에서 쓸 서비스마다 **활용신청**을 하고 키를 받습니다.
한 계정의 키 하나로 아래 서비스를 모두 쓸 수 있습니다(서비스별 승인은 따로 받아야 합니다).

| 영역 | 서비스 내용 | 포털 번호 | 이 라이브러리 |
|---|---|---|---|
| 청약홈 | 분양정보(공고·주택형) | [15098547](https://www.data.go.kr/data/15098547/openapi.do) | `notices`, `notice`, `house_types` |
| 청약홈 | 경쟁률·특별공급 신청현황·당첨 가점 | [15098905](https://www.data.go.kr/data/15098905/openapi.do) | `competition`, `special_supply_status`, `winning_scores` |
| 청약홈 | 청약 신청·당첨자 월별 통계 | [15110812](https://www.data.go.kr/data/15110812/openapi.do) | `score_stats`, `age_stats` |
| LH | 분양임대공고문 목록 | [15058530](https://www.data.go.kr/data/15058530/openapi.do) | `notices`, `open_notices` |
| LH | 공고별 상세정보 | [15057999](https://www.data.go.kr/data/15057999/openapi.do) | `detail` |
| 온비드 | 부동산 물건목록 | [15157207](https://www.data.go.kr/data/15157207/openapi.do) | `items` |
| 온비드 | 부동산 물건상세 | [15157247](https://www.data.go.kr/data/15157247/openapi.do) | `detail` |
| 온비드 | 물건 입찰결과목록 | [15157252](https://www.data.go.kr/data/15157252/openapi.do) | `bid_results` |

키는 환경변수나 인자로 넣습니다. "인코딩 키"와 "디코딩 키" 어느 쪽이든 됩니다.

```bash
export KR_HOUSING_SERVICE_KEY="발급받은 키"
```

```python
from kr_housing_data import ApplyhomeClient
client = ApplyhomeClient(service_key="발급받은 키")  # 또는 환경변수
```

## 빠른 시작

### 청약홈

```python
from kr_housing_data import ApplyhomeClient

with ApplyhomeClient() as client:
    # 2027년 1월에 모집공고가 난 서울 공고(모든 유형)
    notices = client.notices(month="2027-01", region="서울")
    for n in notices:
        print(n.house_manage_no, n.kind.value, n.name, n.total_units, n.reception_start, n.reception_end)

    # 접수 기간이 1월과 겹치는 APT·무순위 공고
    open_now = client.notices(month="2027-01", kinds=["apt", "무순위"], by="reception")

    first = notices[0]
    for t in client.house_types(first.house_manage_no):     # 주택형별 세대수·분양 최고가(원)
        print(t.house_type, t.exclusive_area_m2, t.general_units, t.top_price_won)
    for row in client.competition(first.house_manage_no):   # 순위·거주지역별 경쟁률
        print(row.house_type, row.rank, row.residence, row.applicants, row.rate)
    for s in client.winning_scores(first.house_manage_no):  # 주택형별 최저·최고·평균 당첨 가점
        print(s.house_type, s.residence, s.lowest, s.highest, s.average)

    # 월별 지역별 가점제 당첨자 가점 통계
    stats = client.score_stats(start_month="2026-01", end_month="2026-12", region="서울")
```

공고 유형(`kinds`): `apt`(APT), `remainder`(무순위·잔여세대·계약취소 재공급), `officetel`(오피스텔·도시형),
`rental`(공공지원 민간임대), `optional`(임의공급). 한글 별칭(`"무순위"`, `"오피스텔"` 등)도 받습니다.

### 청약 가점 계산

```python
from datetime import date
from kr_housing_data import ApplyhomeClient, calculate_score, compare_with_winners, homeless_months

on = date(2027, 1, 8)  # 입주자모집공고일
score = calculate_score(
    dependents=2,                       # 부양가족 수(본인 제외)
    account_months=150,                 # 청약통장 가입기간(개월)
    homeless_months=homeless_months(birth=date(1990, 5, 1), married_on=date(2019, 3, 2), on=on),
    spouse_account_months=50,           # 배우자 통장(50%를 최대 3점으로 더함)
)
print(score.total, score.homeless_points, score.dependents_points, score.account_points)   # 48 16 15 17

with ApplyhomeClient() as client:       # 지난 공고의 주택형별 당첨 가점과 비교
    for row in compare_with_winners(score, client.winning_scores("2027000011", residence="해당지역")):
        print(row.house_type, row.lowest, row.average, row.margin, row.position)   # 위치: 최저 미만·최저 이상 …
```

단지를 정하지 않았으면 최근 당첨자를 발표한 단지 전체와 비교합니다.

```python
from kr_housing_data import match_recent_notices, summarize_by_notice, summarize_by_region

with ApplyhomeClient() as client:
    matches = match_recent_notices(client, score, months=3)      # region="서울"로 좁힐 수 있음
for r in summarize_by_region(matches):
    print(r.region, r.notices, r.reachable)                      # 지역별 비교한 단지 수, 닿는 단지 수
for n in summarize_by_notice(matches):
    print(n.region, n.name, n.reachable_types, n.lowest_local, n.lowest_other)
```

기간은 당첨자 발표일 기준 **1~12개월**입니다. 더 오래된 당첨 가점은 지금과 차이가 커서 막아 두었고, 넘기면 오류로 알려 줍니다.
명령줄에서는 `krhousing score … --recent 3 --region 서울`입니다. "해당지역"은 그 지역에 사는 사람, "기타지역"은 다른 지역에
사는 사람의 당첨 가점이니 내가 사는 곳에 맞는 칸을 보세요. 추첨제 물량은 들어 있지 않고, 지난 결과라 다음 당첨을 보장하지 않습니다.

점수표는 「주택공급에 관한 규칙」 별표 1(2024. 12. 18. 개정)을 따릅니다. 무주택기간은 30세가 된 날(그 전에 혼인했으면
혼인신고일, 집을 팔았으면 마지막으로 무주택자가 된 날)부터 셉니다. 30세 전 미혼이면 기간이 아직 시작되지 않은 것으로 보고 0점으로 계산합니다(점수표에는 따로 없는 경우입니다). 부양가족 인정 요건,
미성년 기간 가입 인정 한도, 소형·저가주택 예외는 계산하지 않으니 **참고용**으로 쓰고 신청 전에는 청약홈과 모집공고문으로 확인하세요.

### LH

```python
from datetime import date
from kr_housing_data import LhClient

with LhClient() as client:
    notices = client.notices(date(2027, 1, 1), date(2027, 1, 31), types=["임대"], region="경기")
    for n in notices:
        print(n.pan_id, n.detail_type_name, n.name, n.status, n.closes_on)
    detail = client.detail(notices[0])
    print(detail.reception_start, detail.reception_end, detail.notice_pdf())
```

공고유형: `토지`, `분양`, `임대`, `주거복지`, `상가`, `신혼희망타운`(또는 `NoticeType` 열거형).

### 온비드 공매

```python
from datetime import date
from kr_housing_data import OnbidClient

with OnbidClient() as client:
    items = client.items(region="서울", bid_start=date(2027, 1, 1), bid_end=date(2027, 1, 31),
                         property_types=["압류재산"], limit=50)
    for item in items:
        print(item.cltr_mng_no, item.location, item.usage, item.appraised_won, item.min_bid_won,
              item.min_bid_ratio, item.failed_count, item.bid_end)

    detail = client.detail(items[0].cltr_mng_no, items[0].pbct_cdtn_no)
    results = client.bid_results(date(2027, 1, 1), date(2027, 1, 31), region="서울")  # 낙찰가·낙찰가율
```

### pandas

```python
from kr_housing_data import ApplyhomeClient, to_dataframe

df = to_dataframe(ApplyhomeClient().notices(month="2027-01"))
```

### 캐시

```python
from kr_housing_data import ApplyhomeClient, FileCache, MemoryCache

client = ApplyhomeClient(cache=MemoryCache(ttl=600))             # 프로세스 안에서 10분
client = ApplyhomeClient(cache=FileCache("~/.cache/krhousing"))  # 파일로 1시간
```

캐시 열쇠에는 서비스 키가 들어가지 않습니다.

## 명령줄 도구

```bash
krhousing cheongyak --region 서울 --month 2027-01
krhousing cheongyak --month 2027-01 --kind apt --kind remainder --by reception --format csv > jan.csv
krhousing types 2027000011
krhousing competition 2027000011
krhousing scores 2027000011 --residence 해당지역
krhousing score --birth 1990-05-01 --married 2019-03-02 --dependents 2 --account-since 2014-06-10
krhousing score --homeless-months 100 --dependents 3 --account-months 130 --house 2027000011 --residence 해당지역
krhousing score --homeless-months 100 --dependents 3 --account-months 130 --recent 3 --region 서울
krhousing lh --month 2027-01 --type 임대 --region 경기
krhousing onbid --region 서울 --month 2027-01 --type 압류재산 --limit 20
krhousing onbid-results --month 2027-01 --region 서울 --format json
```

모든 명령은 `--format table|json|csv`, `--service-key`, `--cache-dir`를 받습니다.

### 내 조건에 맞는 공고, 달력 파일

`cheongyak`과 `notify`는 구·동 이름, 전용면적, 분양가로 좁힐 수 있습니다.

```bash
krhousing cheongyak --month 2027-01 --region 서울 --place 강남구 --place 송파구 --min-area 59 --max-area 84 --max-price 1500000000
krhousing cheongyak --month 2027-01 --region 서울 --ics 청약.ics      # 접수일·당첨자 발표일을 달력 파일로(lh도 가능)
```

- `--place`는 주소와 이름에서 글자를 찾습니다. 여러 번 주면 하나라도 맞는 공고가 나오고, `--place "부산 강서구"`처럼 띄어 적으면 둘 다 맞아야 합니다.
- `--max-area 84`는 84.99㎡까지 포함합니다. 면적과 분양가는 한 주택형이 함께 만족해야 합니다.
- 분양가는 주택형별 **최고가** 기준입니다. 공고에 주소·면적·분양가 자료가 비어 있으면 놓치지 않도록 남겨 둡니다.

파이썬에서는 `filter_notices`, `to_calendar`를 씁니다.

```python
from kr_housing_data import ApplyhomeClient, filter_notices, to_calendar

with ApplyhomeClient() as client:
    found = client.notices(month="2027-01", region="서울")
    fits = filter_notices(client, found, places=["강남구"], max_area=84, max_price=1_500_000_000)
for fit in fits:
    print(fit.notice.name, [t.house_type for t in fit.house_types])   # 조건에 맞는 주택형
if fits:
    with open("청약.ics", "w", encoding="utf-8", newline="") as f:
        f.write(to_calendar(fit.notice for fit in fits))
```

### 새로 올라온 것만 보기

알림 봇이나 정기 실행(cron)에서는 지난번 이후 새로 나온 공고만 필요할 때가 많습니다.
목록 명령(`cheongyak`, `lh`, `onbid`, `onbid-results`)에 `--only-new 파일`을 주면, 그 파일에 기록해 둔 것을 빼고 보여 주고 이번에 본 것을 기록합니다.

```bash
krhousing lh --month 2027-01 --type 임대 --only-new ~/.krhousing/seen.json
```

파이썬에서는 `SeenStore`를 씁니다. 같은 공고는 다시 불러도 같은 키(`item_key()`)로 알아봅니다.

```python
from kr_housing_data import ApplyhomeClient, SeenStore

seen = SeenStore("~/.krhousing/seen.json")
with ApplyhomeClient() as client:
    for notice in seen.filter_new(client.notices(month="2027-01", region="서울")):
        print(notice.name)   # 처음 보는 공고만
```

### 새 공고 알림 받기 (텔레그램·디스코드·슬랙)

`krhousing notify`는 새로 올라온 공고를 메시지로 보냅니다. 서버가 없어도 GitHub Actions로 하루 두 번 돌릴 수 있습니다.

1. 내 GitHub 저장소(비공개 추천)에 [`examples/github-actions/krhousing-alert.yml`](examples/github-actions/krhousing-alert.yml)을
   `.github/workflows/krhousing-alert.yml`로 넣습니다. 파일 안의 `--region 서울` 같은 조건을 원하는 대로 바꿉니다.
2. 저장소 Settings → Secrets and variables → Actions에 비밀값을 넣습니다.

   | 비밀값 | 내용 |
   |---|---|
   | `KR_HOUSING_SERVICE_KEY` | 공공데이터포털 서비스 키(필수) |
   | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | 텔레그램으로 받을 때. 봇은 @BotFather에서 만듭니다 |
   | `DISCORD_WEBHOOK_URL` | 디스코드 채널 설정 → 연동 → 웹후크 주소 |
   | `SLACK_WEBHOOK_URL` | 슬랙 Incoming Webhook 주소 |

3. Actions 탭에서 워크플로를 한 번 직접 실행합니다. "알림을 시작했습니다" 메시지가 오면 설정이 끝난 것입니다.

처음 실행은 지금 올라와 있는 공고를 기록만 합니다. 그다음부터 새로 올라온 것만 이렇게 옵니다.

```text
새로 올라온 공고 2건

[청약] 서울 · 가상동 예시아파트 (APT, 320세대)
  접수 1/19~1/21 (특별공급 1/19, 1순위 1/20, 2순위 1/21) · 발표 1/27
  https://www.applyhome.co.kr/...

[LH 국민임대] 경기 · 가상지구 국민임대주택 예비입주자 모집
  접수중 · 마감 2027-01-30
  https://apply.lh.or.kr/...
```

`--remind`를 붙이면 접수일과 당첨자 발표일 하루 전에 한 번 더 알려 줍니다. `--remind 3`이면 사흘 전부터입니다(최대 14일).
APT는 특별공급·1순위·2순위 접수일을 따로 알리고, 1순위 날짜가 거주지역마다 다르면 지역도 적습니다.
같은 일정은 한 번만 보내고, 날짜가 바뀌면 다시 알립니다. 처음 실행에도 가까운 일정은 보냅니다.

```text
다가오는 청약 일정 1건

▶ 내일(1/20 수) 1순위 접수일
[청약] 서울 · 가상동 예시아파트 (APT, 320세대)
  접수 1/19~1/21 (특별공급 1/19, 1순위 1/20, 2순위 1/21) · 발표 1/27
  https://www.applyhome.co.kr/...
  맞는 주택형 59.98A 9.8억
```

내 컴퓨터나 서버의 cron에서도 같은 명령을 씁니다. 보낼 곳 환경변수가 없으면 화면에 출력합니다.

```bash
krhousing notify --seen ~/.krhousing/alert.json --region 서울 --source cheongyak --source lh --dry-run
krhousing notify --seen ~/.krhousing/alert.json --source cheongyak --remind --region 서울 --place 강남구 --max-area 84
krhousing notify --seen ~/.krhousing/onbid.json --source onbid --region 서울 --onbid-usage 주거용건물 --onbid-max-price 300000000
```

- LH는 목록에 주소와 접수 시작일이 없습니다. `--place`는 공고명에서만 찾고, 일정은 접수 마감만 알립니다. `--min-area`·`--max-area`·`--max-price`는 청약홈 공고에만 적용됩니다.
- 일정 알림은 참고용입니다. 정정 공고로 날짜가 바뀔 수 있으니 접수 전에 모집공고문을 확인하세요.
- 보내기에 실패하면 기록하지 않습니다. 다음 실행에서 다시 보냅니다.
- 한 번에 30건까지 자세히 보내고, 넘는 것은 건수만 적습니다(`--max-items`). 청약·LH·공매에서 고르게 골라 한쪽이 많아도 다른 쪽이 묻히지 않습니다.
- 공매는 물건이 많습니다. 조건 없이 서울 전체를 보면 500건을 넘으니 `--onbid-usage 주거용건물`(용도), `--onbid-usage-detail 아파트`(세부 용도), `--onbid-max-price`로 좁혀 쓰세요.
- 토큰·웹훅 주소는 오류 문구에 나오지 않습니다. 디스코드·슬랙에서 공고 제목이 `@everyone` 같은 호출을 하지 못하게 막습니다.

## MCP 서버 (AI 도구에서 쓰기)

Claude, Codex 같은 AI 도구가 이 라이브러리를 직접 부르도록 [MCP](https://modelcontextprotocol.io) 서버를 함께 드립니다.

```bash
pip install "kr-housing-data[mcp]"
krhousing-mcp   # stdio로 실행
```

| 도구 | 하는 일 |
|---|---|
| `search_cheongyak` | 월·시도로 청약 공고 찾기. 구·동, 전용면적, 분양가로 좁히기 |
| `get_upcoming_schedule` | 앞으로 며칠 안의 접수일·마감일·당첨자 발표일(청약홈·LH), 오늘 접수 중인 공고 |
| `get_house_types` | 주택형별 세대수·면적·분양가 |
| `get_competition` | 주택형·순위·거주지역별 경쟁률 |
| `get_special_supply` | 특별공급 유형별 신청 건수 |
| `get_winners` | 주택형별 당첨 가점(최저·최고·평균) |
| `get_winner_stats` | 월별·지역별 당첨 가점 통계 |
| `calculate_cheongyak_score` | 내 청약 가점 계산, 공고의 당첨 가점과 비교 |
| `find_notices_for_score` | 내 가점이 최근 어느 지역·단지의 최저 당첨 가점에 닿는지 찾기 |
| `search_lh_notices` | LH 분양·임대 공고 찾기 |
| `search_onbid` | 온비드 공매 물건 찾기 |
| `get_onbid_item` | 공매 물건 상세 |
| `get_onbid_results` | 공매 입찰 결과 |

연결한 뒤 "이번 주에 접수 마감하는 서울 아파트 알려 줘", "강남구에 84㎡ 이하 15억 아래 공고 있어?"처럼 물어보면 됩니다.

모든 도구는 읽기 전용입니다. 서비스 키는 환경변수 `KR_HOUSING_SERVICE_KEY`로만 받고, 없으면 신청 방법을 알려 주는 오류를 냅니다.

**Claude Desktop** — `claude_desktop_config.json`

```json
{
  "mcpServers": {
    "kr-housing-data": {
      "command": "krhousing-mcp",
      "env": { "KR_HOUSING_SERVICE_KEY": "발급받은 키" }
    }
  }
}
```

`krhousing-mcp`를 못 찾으면 `command`에 전체 경로(`which krhousing-mcp`)를 적어 주세요.
[uv](https://docs.astral.sh/uv/)가 있으면 설치 없이 `"command": "uvx", "args": ["--from", "kr-housing-data[mcp]", "kr-housing-data"]`로도 됩니다(`kr-housing-data`는 `krhousing-mcp`와 같은 명령입니다).
공식 [MCP Registry](https://registry.modelcontextprotocol.io)에는 `io.github.mhb-official/kr-housing-data`로 올라가 있습니다.

**Docker** — 저장소의 `Dockerfile`로 이미지를 만들어 띄울 수도 있습니다.

```bash
docker build -t kr-housing-data .
docker run -i --rm -e KR_HOUSING_SERVICE_KEY=발급받은키 kr-housing-data
```

**Glama에서 미리 보기** — [Glama](https://glama.ai/mcp/servers/mhb-official/kr-housing-data)에서 도구 목록과 품질 점수를 보고, [MCP Inspector](https://glama.ai/mcp/inspector)로 설치 없이 써 볼 수 있습니다.

**Claude Code**

```bash
claude mcp add kr-housing-data -e KR_HOUSING_SERVICE_KEY=발급받은키 -- krhousing-mcp
```

**Codex** — `~/.codex/config.toml`

```toml
[mcp_servers.kr-housing-data]
command = "krhousing-mcp"
env = { KR_HOUSING_SERVICE_KEY = "발급받은 키" }
```

## 국토부 실거래가와 함께 쓰기

실거래가는 이미 [PublicDataReader](https://github.com/WooilJeong/PublicDataReader)가 잘 다루므로
이 라이브러리에 넣지 않았습니다. 함께 쓰는 예시는 [examples/with_publicdatareader.py](examples/with_publicdatareader.py)에 있습니다.

## 알아 둘 점

- **청약홈 날짜 조건 형식**: APT·무순위·오피스텔은 `2026-11-20`, 민간임대·임의공급은 `20261120`을 받습니다.
  서버가 날짜를 글자로 비교해서, 형식이 틀리면 오류 없이 0건이 오거나, 너무 많이 오거나, 일부가 빠집니다.
  라이브러리가 유형별로 맞춰 보냅니다.
- **청약홈 자료 공백**: 가끔 표 하나가 통째로 빈 채로 옵니다. `notices(..., strict=True)`를 주면
  31일 넘는 기간에 APT·무순위가 0건일 때 `ApiError`를 던집니다.
- **LH 날짜 조건**: 포털 설명과 달리 실제로 걸리는 이름은 `PAN_ST_DT`·`PAN_ED_DT`입니다.
  조건이 무시되면 최근 2개월이 조용히 오므로, 응답에 되돌아온 조건으로 확인하고 다르면 예외를 던집니다.
- **광주·전남 통합 이름**: LH와 온비드는 광주·전남을 `전남광주통합특별시` 하나로 다룹니다(LH 지역코드 `12`).
  온비드는 지역 조건으로 이 이름만 받고 `광주광역시`·`전라남도`는 오류를 냅니다. 그래서 두 곳 모두 광주나 전남으로 찾으면
  두 지역이 함께 나오고, 결과의 `region`·`sido`는 `"광주·전남"`입니다.
- **온비드 최저입찰가**: "비공개"로 오는 물건이 있습니다. 그때 `min_bid_won`은 `None`이고 원문은 `min_bid_text`에 있습니다.

## 개발 상태

현재 버전은 0.4.1입니다. 공개 API(클래스·메서드 이름)는 1.0 전까지 바뀔 수 있고, 바뀌면 [CHANGELOG](CHANGELOG.md)에 적습니다.

2026-12-15에 실제 API로 서비스마다 한 번씩 불러 확인했습니다([scripts/live_check.py](scripts/live_check.py)).

| 확인됨 | 아직 실제 응답으로 확인하지 못함 |
|---|---|
| 청약홈 공고·주택형·경쟁률·특별공급 현황·당첨 가점·월별 가점 통계(`score_stats`), LH 공고 목록·상세, 온비드 물건 목록(시·도 조건 포함)·상세·입찰 결과 | 청약홈 연령대별 통계(`age_stats`): 공공데이터포털 명세를 보고 만들었습니다 |

응답이 설명과 다르면 [이슈](https://github.com/mhb-official/kr-housing-data/issues)로 알려 주세요.

테스트는 가짜 응답으로만 돕니다. CI는 실제 API를 부르지 않습니다.

## 기여

[CONTRIBUTING.md](CONTRIBUTING.md)를 보세요. 버그 제보, 새 API 추가, 문서 개선 모두 환영합니다.

## 라이선스

[MIT](LICENSE). 데이터 자체의 이용 조건은 공공데이터포털의 각 서비스 이용허락범위를 따릅니다.
이 라이브러리는 각 기관과 관계없는 비공식 도구입니다.
