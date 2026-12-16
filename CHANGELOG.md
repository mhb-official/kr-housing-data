# 변경 기록 (Changelog)

이 문서는 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/) 형식을 따르고,
버전은 [유의적 버전](https://semver.org/lang/ko/)을 따릅니다. 1.0 전까지는 작은 버전(0.x)에서도 공개 API가 바뀔 수 있습니다.

## [Unreleased]

### 고침
- 429·5xx로 재시도할 때 서버가 준 `Retry-After`(초)를 지킵니다. 전에는 무시하고 0.5초 만에 다시 불렀습니다. 너무 긴 값은 60초로 자릅니다.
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

[Unreleased]: https://github.com/mhb-official/kr-housing-data/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/mhb-official/kr-housing-data/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/mhb-official/kr-housing-data/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/mhb-official/kr-housing-data/releases/tag/v0.1.0
