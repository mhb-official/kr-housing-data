# 보안 정책 (Security Policy)

## 취약점 알리기

보안 문제는 공개 이슈에 적지 말고, 이 저장소의 **Security → Report a vulnerability**(GitHub 비공개 취약점 제보)로 알려 주세요.
확인하는 대로 답하고, 고친 버전을 낸 뒤 제보 내용을 공개합니다.

Please report security issues privately via **Security → Report a vulnerability** on this repository, not in public issues.

## 서비스 키를 지키는 방법

- 키는 환경변수 `KR_HOUSING_SERVICE_KEY`로 넣는 것을 권합니다. `--service-key` 인자는 셸 기록과 프로세스 목록에 남습니다.
- 라이브러리는 예외 문구에 요청 주소를 넣지 않고, httpx 로그에 찍히는 요청 주소의 `serviceKey` 값과 텔레그램·디스코드·슬랙 토큰을 가립니다.
- 이슈에 오류 문구나 응답을 붙일 때도 키가 들어 있지 않은지 한 번 더 확인해 주세요. 키가 새었다면 공공데이터포털에서 재발급하세요.

## 지원 버전

1.0 전까지는 가장 최근 0.x 버전만 보안 수정을 받습니다.
