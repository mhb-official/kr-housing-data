# 변경 기록 (Changelog)

이 문서는 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/) 형식을 따르고,
버전은 [유의적 버전](https://semver.org/lang/ko/)을 따릅니다. 1.0 전까지는 작은 버전(0.x)에서도 공개 API가 바뀔 수 있습니다.

## [Unreleased]

## [0.1.0] - 2026-12-28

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
- 공통: 날짜·금액(원)·면적(㎡)·시도 이름 정리, 자동 페이지 넘김, 재시도, `MemoryCache`·`FileCache`
- `to_records`, `to_dataframe`(pandas)
- MCP 서버 `krhousing-mcp`(`pip install "kr-housing-data[mcp]"`, 도구 10개, 모두 읽기 전용)
- 명령줄 도구 `krhousing`(`cheongyak`, `types`, `competition`, `scores`, `lh`, `onbid`, `onbid-results`)

### 알려진 한계
- 온비드와 청약홈 당첨 가점·월별 통계는 공공데이터포털 명세를 보고 만들었고, 실제 응답으로 계속 확인하고 있습니다.
- 온비드 소재지 조건(`lctnSdnm`)에는 시·도 정식 이름(예: `서울특별시`)을 보냅니다.

[Unreleased]: https://github.com/mhb-official/kr-housing-data/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mhb-official/kr-housing-data/releases/tag/v0.1.0
