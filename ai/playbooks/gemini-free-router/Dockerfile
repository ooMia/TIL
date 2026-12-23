# Gemini 무료 티어 라우터 (Python 표준 라이브러리만 사용, pip 설치 없음)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ROUTER_HOST=0.0.0.0 \
    ROUTER_PORT=8080 \
    STATE_PATH=/data/state.json

WORKDIR /app

RUN useradd --create-home --uid 10001 router \
    && mkdir -p /data \
    && chown -R router:router /data

COPY router.py /app/router.py

USER router
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"

ENTRYPOINT ["python", "/app/router.py"]
