# agent-bus — Python 3.12 stdlib + SQLite (no third-party dependencies)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BUS_HOST=0.0.0.0 \
    BUS_PORT=8080 \
    BUS_DB_PATH=/data/bus.sqlite3

# Unprivileged runtime user (uid/gid 10001)
RUN groupadd --system --gid 10001 bus \
 && useradd --system --uid 10001 --gid bus --home-dir /app --shell /usr/sbin/nologin bus \
 && mkdir -p /app /data \
 && chown -R bus:bus /app /data

WORKDIR /app
COPY --chown=bus:bus app ./app
COPY --chown=bus:bus schemas ./schemas
COPY --chown=bus:bus client ./client

USER bus
EXPOSE 8080
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python3", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)"]

CMD ["python3", "-m", "app.server"]
