# 기여 안내

고마워요! 버그 제보, 새 API 추가, 문서 개선 모두 환영합니다.

## 개발 환경

```bash
git clone https://github.com/mhb-official/kr-housing-data.git
cd kr-housing-data
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,pandas,mcp]"
.venv/bin/pytest
```

PR을 보내기 전에 아래가 모두 통과해야 합니다. CI도 같은 것을 돌립니다.

```bash
.venv/bin/ruff check src tests examples scripts
.venv/bin/ruff format --check src tests examples scripts
.venv/bin/mypy
.venv/bin/pytest
```

## 지켜 주세요

- **테스트는 가짜 응답으로만** 씁니다. `tests/conftest.py`가 실제 네트워크 요청을 막습니다.
  새 API를 다룰 때는 실제 응답 모양을 본떠 `tests/fixtures/`에 가짜 데이터를 만들어 주세요.
  실제 응답을 붙일 때는 개인정보·키·주소에 실린 키가 없는지 꼭 확인해 주세요.
- **서비스 키를 커밋하지 마세요.** 키는 환경변수 `KR_HOUSING_SERVICE_KEY`로만 씁니다.
- **예외 문구에 요청 주소를 넣지 마세요.** 주소에 서비스 키가 실립니다.
- API의 까다로운 점(날짜 형식, 조용히 무시되는 조건 등)을 찾으면 그 모듈의 설명 문자열에 적어 주세요.

## 실제 API로 점검하기

관리자는 자기 키로 가끔 `scripts/live_check.py`를 돌려, 서비스마다 한 번씩 실제로 불러 봅니다.
키는 화면과 셸 기록에 남지 않게 입력받습니다(zsh 기준).

```bash
read -rs "KR_HOUSING_SERVICE_KEY?서비스 키: " && export KR_HOUSING_SERVICE_KEY && .venv/bin/python scripts/live_check.py; unset KR_HOUSING_SERVICE_KEY
```

출력에는 건수, 정리된 값 몇 개, 응답에 없던 칸 이름만 나옵니다. CI에서는 돌리지 않습니다.

## API가 바뀌었을 때

공공데이터 API는 예고 없이 바뀌기도 합니다. 응답이 이상하면 이슈에 아래를 적어 주세요.

- 쓴 메서드와 인자
- 오류 문구(키가 들어 있지 않은지 확인)
- 가능하면 응답 일부(개인정보·키 제외)

## 배포

관리자만 합니다. [docs/RELEASING.md](docs/RELEASING.md)를 보세요.

## 문서 문체

한국어 문서는 짧은 문장과 쉬운 낱말로 씁니다. 영어 README도 같은 내용을 담도록 함께 고쳐 주세요.
