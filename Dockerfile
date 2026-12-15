# MCP 서버(stdio)를 컨테이너로 띄운다. Glama 같은 목록 사이트의 자동 검사에도 쓴다.
#   docker build -t kr-housing-data .
#   docker run -i --rm -e KR_HOUSING_SERVICE_KEY=발급받은키 kr-housing-data
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[mcp]" && useradd --create-home --uid 10001 app

USER app
ENTRYPOINT ["kr-housing-data"]
