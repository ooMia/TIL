# OpenRouter 무료 라우터 Webhook 리뷰어 (표준 라이브러리만 사용, pip 설치 없음)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REVIEWER_HOST=0.0.0.0 \
    REVIEWER_PORT=8080 \
    REVIEWER_STATE_DIR=/data

WORKDIR /app

RUN useradd --create-home --uid 10001 reviewer \
    && mkdir -p /data \
    && chown -R reviewer:reviewer /data

COPY reviewer.py /app/reviewer.py

USER reviewer
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"

ENTRYPOINT ["python", "/app/reviewer.py"]
CMD ["--serve", "--host", "0.0.0.0", "--port", "8080"]
