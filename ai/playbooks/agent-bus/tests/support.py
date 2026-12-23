"""Shared test helpers: an ephemeral agent-bus server and HTTP/SSE clients."""
from __future__ import annotations

import http.client
import json
import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.auth import Authenticator, hash_token  # noqa: E402
from app.db import BusStore  # noqa: E402
from app.server import BusServer, ServerConfig  # noqa: E402


class TestServer:
    """Runs the real BusServer on 127.0.0.1:<random port> with a temp SQLite file.

    Tokens are generated at runtime so no credential literal exists in the repo.
    """

    def __init__(self, *, keepalive: float = 0.5, poll: float = 0.02, max_seconds: float = 0.0):
        self.tmp = tempfile.TemporaryDirectory(prefix="agent-bus-test-")
        self.db_path = os.path.join(self.tmp.name, "bus-test.sqlite3")
        self.admin_token = "t-" + secrets.token_urlsafe(24)
        self.writer_token = "t-" + secrets.token_urlsafe(24)
        self.reader_token = "t-" + secrets.token_urlsafe(24)
        entries = {
            "admin-agent": {"sha256": hash_token(self.admin_token), "scopes": ["read", "write", "admin"]},
            "writer-agent": {"sha256": hash_token(self.writer_token), "scopes": ["read", "write"]},
            "reader-agent": {"sha256": hash_token(self.reader_token), "scopes": ["read"]},
        }
        self.auth = Authenticator(entries=entries)
        self.config = ServerConfig(
            db_path=self.db_path,
            host="127.0.0.1",
            port=0,
            sse_keepalive_seconds=keepalive,
            sse_poll_seconds=poll,
            sse_max_seconds=max_seconds,
        )
        self.store = BusStore(self.db_path)
        self.server = BusServer(("127.0.0.1", 0), self.store, self.auth, self.config)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=5)
        self.tmp.cleanup()

    # -- plain HTTP --------------------------------------------------------- #

    def request(self, method: str, path: str, *, token: str | None = None, body=None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            if isinstance(body, bytes):
                data = body
            elif isinstance(body, str):
                data = body.encode("utf-8")
            else:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        if token is not None:
            hdrs["Authorization"] = "Bearer " + token
        try:
            conn.request(method, path, body=data, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
        finally:
            conn.close()

    def json_request(self, method: str, path: str, *, token: str | None = None, body=None, headers: dict | None = None):
        status, resp_headers, raw = self.request(method, path, token=token, body=body, headers=headers)
        payload = json.loads(raw.decode("utf-8")) if raw else None
        return status, resp_headers, payload

    # -- SSE ---------------------------------------------------------------- #

    def open_stream(self, path: str = "/v1/stream", *, token: str | None = None, headers: dict | None = None, timeout: float = 5.0):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        hdrs = {"Accept": "text/event-stream"}
        if token is not None:
            hdrs["Authorization"] = "Bearer " + token
        if headers:
            hdrs.update(headers)
        conn.request("GET", path, headers=hdrs)
        resp = conn.getresponse()
        return conn, resp


def read_sse_frame(resp) -> dict | None:
    """Read one SSE frame (terminated by a blank line) from an HTTPResponse."""
    comments: list[str] = []
    event = None
    event_id = None
    data_lines: list[str] = []
    while True:
        raw = resp.readline()
        if not raw:
            return None
        line = raw.decode("utf-8").rstrip("\r\n")
        if line == "":
            data = None
            if data_lines:
                data = json.loads("\n".join(data_lines))
            return {"comments": comments, "event": event, "id": event_id, "data": data}
        if line.startswith(":"):
            comments.append(line)
            continue
        field, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if field == "event":
            event = value
        elif field == "id":
            event_id = value
        elif field == "data":
            data_lines.append(value)


def read_next_event(resp, *, max_frames: int = 50) -> dict:
    """Skip comment-only frames (ping/connected) and return the next bus_event frame."""
    for _ in range(max_frames):
        frame = read_sse_frame(resp)
        if frame is None:
            raise AssertionError("stream closed before an event arrived")
        if frame["event"] == "bus_event":
            return frame
    raise AssertionError("no bus_event frame arrived within max_frames")
