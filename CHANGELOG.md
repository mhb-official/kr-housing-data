# 변경 기록 (Changelog)

이 문서는 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/) 형식을 따르고,
버전은 [유의적 버전](https://semver.org/lang/ko/)을 따릅니다. 1.0 전까지는 작은 버전(0.x)에서도 공개 API가 바뀔 수 있습니다.

## [Unreleased]

## [0.4.1] - 2026-12-25

### 추가
- MCP 도구 `get_upcoming_schedule`: 앞으로 며칠 안에 접수일·마감일·당첨자 발표일이 있는 청약홈·LH 공고와 오늘 접수 중인 공고를 찾습니다. "이번 주에 마감하는 서울 아파트"처럼 물어볼 수 있습니다.
- MCP 도구 `search_cheongyak`에 구·동 이름(`places`), 전용면적(`min_area`·`max_area`), 분양 최고가(`max_price`) 조건. 면적·분양가 조건을 주면 맞는 주택형도 함께 돌려줍니다.
- `krhousing notify --remind [일]`: 청약 접수일과 당첨자 발표일, LH 접수 마감을 하루 전(최대 14일 전)에 한 번 더 알립니다. APT는 특별공급·1순위·2순위 접수일을 따로 알립니다. 같은 일정은 한 번만 보내고, 날짜가 바뀌면 다시 알립니다. 파이썬에서는 `upcoming_events`를 씁니다.
- 내 조건으로 고르기: `cheongyak`과 `notify`에 `--place`(구·동 이름), `--min-area`·`--max-area`(전용면적), `--max-price`(분양 최고가). 알림에는 맞는 주택형을 함께 적습니다. 파이썬에서는 `filter_notices`를 씁니다.
- 달력 파일: `cheongyak`과 `lh`의 `--ics 파일`, 파이썬의 `to_calendar`.
- `CheongyakNotice.stages`: 특별공급·1순위·2순위(계약취소 재공급은 특별공급·일반공급) 접수 기간. 1순위 날짜가 거주지역마다 다르면 지역별로 나눕니다. `reception_end`는 2순위까지 끝나는 날이라 1순위 마감일과 다릅니다.
- `LhClient.open_notices`: 게시일과 상관없이 아직 접수가 끝나지 않은 LH 공고.
- `ApplyhomeClient.house_types_many`: 여러 공고의 주택형을 몇 번의 요청으로 한꺼번에 받습니다.

### 바뀜
- `krhousing notify` 메시지의 접수 기간 옆에 특별공급·1순위·2순위 날짜를 함께 적습니다.

### 고침
- 보안: 파이썬 프로그램이 INFO 로그를 켠 채 알림을 보내면 httpx 로그에 텔레그램 봇 토큰과 디스코드·슬랙 웹훅 주소가 남던 문제. 이제 가리고, `Channel`을 출력해도 토큰이 보이지 않습니다.
- 웹훅 주소 형식이 틀리면 파이썬 오류로 멈추지 않고 무엇이 잘못됐는지 알려 줍니다.
- MCP 서버: 키가 거부됐을 때 "키가 없습니다"라는 말이 함께 나오지 않습니다.
- LH가 "서울특별시 외"로 적는 여러 시·도 공고의 `region`을 "서울"이 아니라 "서울 외"로 돌려줍니다.
- 오피스텔·임대 주택형의 `exclusive_area_m2`를 이름이 아니라 전용면적 칸에서 읽습니다. 소수점 아래가 빠지거나 비어 있던 값이 채워집니다.
- 날짜를 비웠을 때의 "오늘"을 한국 날짜로 셉니다. 시계가 UTC인 서버나 Docker에서는 한국 시각 오전 9시까지 하루 전으로 계산됐습니다.

## [0.4.0] - 2026-12-23

### 추가
- 청약 가점 계산: `calculate_score`, `homeless_months`, `compare_with_winners`. 「주택공급에 관한 규칙」 별표 1(2024. 12. 18. 개정)의 점수표로 무주택기간·부양가족·청약통장 가입기간(배우자 50%, 최대 3점 합산) 가점을 계산하고, 공고의 주택형별 과거 당첨 가점과 비교합니다.
- `krhousing score` 명령과 MCP 도구 `calculate_cheongyak_score`.
- 내 가점이 최근 어느 지역·단지의 최저 당첨 가점에 닿는지 찾기: `match_recent_notices`, `summarize_by_region`, `summarize_by_notice`, 명령줄 `krhousing score --recent 개월 [--region 시·도]`, MCP 도구 `find_notices_for_score`. 최근 1~12개월 안에 당첨자를 발표한 APT를 봅니다.
- `ApplyhomeClient.winning_scores_many`: 여러 공고의 당첨 가점을 몇 번의 요청으로 한꺼번에 받습니다.

### 고침
- `winning_scores`: 가점제 당첨자가 없는 거주지역에 청약홈이 주는 0점(최저·최고·평균 모두 0)을 `None`(자료 없음)으로 바꿉니다.
- README의 청약홈 날짜 조건 설명을 바로잡았습니다. 형식이 틀리면 늘 0건이 아니라, 너무 많이 오거나 일부가 빠지기도 합니다.
- GitHub Actions 알림 예제: 공공 API가 잠깐 막혀 실패하면 5분 뒤 한 번 더 시도합니다.

## [0.3.1] - 2026-12-19

### 고침
- `krhousing notify`: 디스코드·슬랙에서 공고 링크마다 미리보기 카드가 붙던 것을 끕니다(LH 링크는 모두 같은 "LH청약플러스" 카드라 화면만 차지했습니다).
- 처음 실행에서 건너뛴 공고가 없으면 "0건은 건너뛰고"를 빼고 알립니다.

## [0.3.0] - 2026-12-19

### 추가
- `krhousing notify`: 새로 올라온 청약홈·LH·온비드 항목을 텔레그램·디스코드·슬랙으로 보냅니다. 보낼 곳은 환경변수로 정하고, 없으면 화면에 출력합니다.
  - 처음 실행은 지금 있는 항목을 기록만 하고 "알림을 시작했습니다" 한 건만 보냅니다(`--send-first-run`으로 바꿀 수 있음).
  - 보내기에 실패하면 기록하지 않아 다음 실행에서 다시 보냅니다. 한 곳(예: LH)이 실패해도 나머지는 보내고 종료 코드 1로 알립니다.
  - 메시지는 서비스 글자 한도에 맞춰 나눕니다. 첫 줄에 곳별 건수(청약·LH·공매)를 적고, `--max-items`(기본 30)를 넘으면 곳마다 고르게 골라 자세히 적어 공매가 많아도 청약 공고가 묻히지 않습니다.
  - 온비드 물건이 500건을 넘으면 앞 500건만 보고, 조건을 좁히라고 알립니다.
  - 토큰·웹훅 주소는 오류 문구에 넣지 않습니다. 디스코드는 멘션을 막고, 슬랙은 `<`·`>`·`&`를 글자로 보냅니다.
- `examples/github-actions/krhousing-alert.yml`: 서버 없이 GitHub Actions로 하루 두 번 알림을 보내는 워크플로 템플릿. 보낸 목록은 Actions 캐시에 둡니다.
- 파이썬에서 쓸 수 있는 `kr_housing_data.notify` 모듈(`format_item`, `build_messages`, `channels_from_env`, `send`).

### 고침
- 온비드 `usage`(명령줄 `--usage`, MCP `usage`)가 "주거용건물"·"토지"로 찾으면 0건이나 오류를 내던 것을 고쳤습니다. 실제 응답에서 대분류는 모두 "부동산"이고 주거용건물·토지는 중분류여서, 이제 중분류 조건으로 보냅니다(`"부동산"`을 주면 대분류). 세부 용도(아파트·다세대주택 등)로 거르는 `usage_detail`(`--usage-detail`)도 더했습니다.
- 온비드 실패 응답에 `header` 결과 코드가 없으면 오류 문구가 비어 있던 것을 고쳤습니다. 응답 안의 결과 코드·문구를 찾아 적고, 못 찾으면 받은 칸 이름을 적습니다.

## [0.2.1] - 2026-12-17

### 고침
- 429·5xx로 재시도할 때 서버가 준 `Retry-After`(초)를 지킵니다. 전에는 무시하고 0.5초 만에 다시 불렀습니다. 너무 긴 값은 60초로 자릅니다.
- 본문 안에 실린 오류(온비드 `resultCode`, LH `SS_CODE`, 청약홈 `data` 없음)까지 통과한 응답만 캐시에 넣습니다. 전에는 키 거부·한도 초과 응답이 캐시에 남아, 키를 바꿔도 캐시 기간(MCP 10분, 명령줄 1시간) 동안 같은 오류가 났습니다.
- 초당 호출 한도(사유 코드 23)는 잠깐 기다렸다 재시도합니다. 일일 한도(22)는 그대로 바로 알립니다.
- `MemoryCache`를 잠금으로 보호합니다. MCP 서버가 도구를 여러 스레드에서 돌릴 때 `KeyError`·`RuntimeError`가 날 수 있었습니다.
- `FileCache`가 고정된 임시 파일 이름을 써서 동시에 실행하면 실패하던 것을 고쳤습니다. 캐시 쓰기·읽기 실패(권한, 폴더 자리에 파일 등)는 이제 결과를 막지 않습니다.
- MCP `search_onbid`·`get_onbid_results`가 잘린 결과를 `truncated: false`로 알리던 것을 고쳤습니다. 잘렸으면 `truncated: true`, `total: null`(전체 건수 모름)입니다.
- 온비드 `limit`이 0 이하인데 1건이 나오던 것을 고쳤습니다. 명령줄 `--limit`은 1 이상만 받습니다.
- 깨진 압축 본문 같은 httpx 오류를 `ApiError`로 감싸고, 명령줄은 파일 권한 오류(`--only-new`, `--cache-dir`)를 짧은 `오류:` 문구와 종료 코드 1로 알립니다.
- 날짜: `202611`처럼 일이 없는 숫자를 엉뚱한 날짜로 읽지 않고, `2026-12-5 9:30`처럼 0을 채우지 않은 일시도 시각까지 읽습니다. UTF-8 BOM으로 시작하는 응답도 읽습니다.
- XML 응답의 DOCTYPE 검사가 앞 2,048자만 봐서, 긴 주석 뒤에 숨긴 DOCTYPE을 놓치던 것을 본문 전체 검사로 고쳤습니다.

### 문서
- 영문 README를 다듬었습니다. 첫 줄에 MCP 서버를 밝히고, 청약(무순위·임의공급 등) 용어를 외국 개발자도 알 수 있게 풀었습니다. 예비 환경변수 `DATA_GO_KR_SERVICE_KEY`도 적었습니다.
- MCP 도구 설명에 월 형식, 빈 `end`의 뜻, 광주·전남 묶음, 상세 조회 ID를 어디서 가져오는지 적었습니다.
- `server.json`·`pyproject.toml` 설명을 Applyhome 표기로 맞추고 검색어를 더했습니다.

### 테스트
- 재시도 소진(키 비노출, 실패 응답 캐시 안 함), 재시도하지 않는 오류 응답, 기록 파일 저장 실패, 명령줄 API 오류 종료 코드, LH·온비드 `--only-new`, MCP 도구 인자 오류 테스트를 더했습니다.

## [0.2.0] - 2026-12-15

### 추가
- `SeenStore`·`item_key()`: 이미 본 공고·물건을 JSON 파일에 기록해 두고 새로 올라온 것만 고릅니다. 명령줄 목록 명령에는 `--only-new 파일` 옵션을 더했습니다.
- `Dockerfile`: MCP 서버를 컨테이너로 띄웁니다. 루트가 아닌 사용자로 실행합니다. CI가 이미지를 빌드하고 MCP initialize 응답까지 확인합니다.
- 배포 워크플로가 PyPI 다음에 공식 MCP Registry도 갱신합니다(GitHub OIDC). `scripts/bump_version.py`로 `__init__.py`와 `server.json`의 버전을 함께 바꾸고 맞는지 검사합니다.

### 고침
- `광주·전남`(또는 `전남광주통합특별시`)으로 LH 공고를 찾으면 "알 수 없는 시·도" 오류가 나던 문제를 고쳤습니다. 이제 LH 지역코드 12로 찾습니다.
- 온비드에서 `광주`·`전남`으로 찾으면 오류가 나던 문제를 고쳤습니다. 온비드는 지역 조건으로 `전남광주통합특별시`만 받습니다(`광주광역시`·`전라남도`는 오류). 그래서 광주나 전남으로 찾으면 두 지역 물건이 함께 나옵니다.
- 청약홈 공고·통계의 지역 조건이 `광주·전남`으로 맞춰진 행과도 맞도록 `same_sido()`로 비교합니다.

## [0.1.1] - 2026-12-15

### 바뀜
- 시·도 이름 `전남광주통합특별시`(LH가 광주·전남을 묶어 주는 이름)를 `"광주·전남"`으로 맞춥니다. 전에는 `"전남"`으로 바뀌어 `광주`로 찾을 때 빠졌습니다. `same_sido()`는 `"광주·전남"`을 광주·전남 모두와 같다고 봅니다.

### 추가
- 실제 API 점검: 청약홈 월별 가점 통계(`score_stats`)를 실제 응답으로 확인했습니다. 점검 스크립트에 연령대별 통계(`age_stats`)를 더했습니다.
- 공식 MCP Registry 등록용 `server.json`과 README의 `mcp-name` 표시
- `kr-housing-data` 명령(= `krhousing-mcp`). `uvx --from "kr-housing-data[mcp]" kr-housing-data`로 설치 없이 MCP 서버를 띄울 수 있습니다.

## [0.1.0] - 2026-12-15

첫 공개 버전입니다.

### 추가
- 청약홈 `ApplyhomeClient`
  - 분양 공고 목록 `notices`(모집공고일·접수 기간 기준, 유형·시도 필터), 한 건 조회 `notice`
  - 주택형별 공급 세대수·분양 최고가 `house_types`
  - 경쟁률 `competition`(APT, 무순위·잔여세대, 계약취소 재공급, 오피스텔·도시형, 공공지원 민간임대, 임의공급)
  - APT 특별공급 신청 현황 `special_supply_status`
  - 주택형별 당첨 가점 `winning_scores`
  - 월별 가점제 당첨자 가점 통계 `score_stats`, 연령대별 신청자·당첨자 통계 `age_stats`
- LH `LhClient`: 분양·임대 공고 목록 `notices`, 첨부 공고문·접수 기간 `detail`
- 온비드 `OnbidClient`: 부동산 공매 물건 `items`, 물건 상세 `detail`, 입찰 결과 `bid_results`
- 공통: 날짜·금액(원)·면적(㎡)·시도 이름 정리, 자동 페이지 넘김, 재시도, `MemoryCache`(크기 제한)·`FileCache`
- 보안: httpx 로그에 찍히는 요청 주소의 서비스 키를 가림, DOCTYPE·ENTITY가 든 XML 응답 거부, 워크플로 액션을 커밋 SHA로 고정
- `to_records`, `to_dataframe`(pandas)
- MCP 서버 `krhousing-mcp`(`pip install "kr-housing-data[mcp]"`, 도구 10개, 모두 읽기 전용)
- 명령줄 도구 `krhousing`(`cheongyak`, `types`, `competition`, `scores`, `lh`, `onbid`, `onbid-results`)

### 확인
- 2026-12-14 실제 API로 서비스마다 한 번씩 불러 확인했습니다. 청약홈 월별 통계(`score_stats`, `age_stats`)만 아직 실제 응답으로 확인하지 못했습니다.
- `apis.data.go.kr`의 키 오류는 JSON·HTTP 403으로 오며 `errMsg`에 영어 코드, `returnAuthMsg`에 한글 문구가 담깁니다. 둘 다 `ServiceKeyError`로 바꿉니다.

[Unreleased]: https://github.com/mhb-official/kr-housing-data/compare/v0.4.1...HEAD
[0.4.1]: https://github.com/mhb-official/kr-housing-data/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/mhb-official/kr-housing-data/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/mhb-official/kr-housing-data/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/mhb-official/kr-housing-data/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/mhb-official/kr-housing-data/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/mhb-official/kr-housing-data/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/mhb-official/kr-housing-data/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/mhb-official/kr-housing-data/releases/tag/v0.1.0
