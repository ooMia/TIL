# bus-mcp — remote MCP (Streamable HTTP) proxy for agent-bus.
# Python 3.12 stdlib only: no third-party packages, tiny image and RSS.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BUS_UPSTREAM_URL=http://agent-bus:8080 \
    BUS_MCP_HOST=0.0.0.0 \
    BUS_MCP_PORT=8081

# Unprivileged runtime user (uid/gid 10002). No token/secret is baked into the image.
RUN groupadd --system --gid 10002 busmcp \
 && useradd --system --uid 10002 --gid busmcp --home-dir /app --shell /usr/sbin/nologin busmcp \
 && mkdir -p /app \
 && chown -R busmcp:busmcp /app

WORKDIR /app
COPY --chown=busmcp:busmcp server.py ./

USER busmcp
EXPOSE 8081

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python3", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8081/healthz', timeout=2).status == 200 else 1)"]

# Runs read-only friendly: nothing is written to disk.
CMD ["python3", "server.py"]
