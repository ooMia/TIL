"""HTTP server for agent-bus: REST JSON + SSE, Python 3.12 stdlib only.

Run with:  python3 -m app.server      (or: python3 -m app)
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import signal
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

from .auth import Authenticator, Principal
from .dashboard import render_dashboard
from .db import (
    MAX_BODY_LEN,
    MAX_IDEMPOTENCY_KEY_LEN,
    MAX_REF_LEN,
    MAX_SOURCE_URL_LEN,
    MAX_TITLE_LEN,
    MESSAGE_KINDS,
    THREAD_STATUSES,
    BusStore,
)
from .errors import BusError

logger = logging.getLogger("agent_bus")

DEFAULT_DB_PATH = "/data/bus.sqlite3"
DEFAULT_OWNER_PRINCIPAL = "owner"
MAX_CURSOR = 2**63 - 1  # SQLite INTEGER upper bound
# Same pattern as $defs.SourceUrl in schemas/bus.schema.json (tests/test_decision.py compares them).
SOURCE_URL_PATTERN = (
    r"^https://[A-Za-z0-9][A-Za-z0-9.-]*(:[0-9]{1,5})?([/?#][A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*)?$"
)
BODY_READ_SECONDS = 15.0  # total time allowed for an accepted request body to arrive
DISCARD_SECONDS = 1.0  # total time spent discarding a refused request body


@dataclass(frozen=True)
class ServerConfig:
    db_path: str = DEFAULT_DB_PATH
    host: str = "0.0.0.0"
    port: int = 8080
    sse_keepalive_seconds: float = 25.0  # < Cloudflare's 125s idle proxy timeout
    sse_poll_seconds: float = 0.25
    sse_max_seconds: float = 0.0  # 0 = stream until client disconnects or server stops
    max_body_bytes: int = 65536
    owner_principal: str = DEFAULT_OWNER_PRINCIPAL  # principal whose messages get by_owner=true

    @classmethod
    def from_env(cls, env: dict | None = None) -> "ServerConfig":
        env = os.environ if env is None else env
        return cls(
            db_path=env.get("BUS_DB_PATH", DEFAULT_DB_PATH),
            host=env.get("BUS_HOST", "0.0.0.0"),
            port=int(env.get("BUS_PORT", "8080")),
            sse_keepalive_seconds=float(env.get("BUS_SSE_KEEPALIVE_SECONDS", "25")),
            sse_poll_seconds=float(env.get("BUS_SSE_POLL_SECONDS", "0.25")),
            sse_max_seconds=float(env.get("BUS_SSE_MAX_SECONDS", "0")),
            max_body_bytes=int(env.get("BUS_MAX_BODY_BYTES", "65536")),
            owner_principal=(env.get("BUS_OWNER_PRINCIPAL") or "").strip() or DEFAULT_OWNER_PRINCIPAL,
        )


# --------------------------------------------------------------------------- #
# Request validation
# --------------------------------------------------------------------------- #

def _reject_unknown(body: dict, allowed: set[str]) -> None:
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise BusError(400, "invalid_body", f"unknown field(s): {', '.join(unknown)}")


def _optional_ref(body: dict, field: str) -> str | None:
    value = body.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise BusError(400, f"invalid_{field}", f"{field} must be a string or null")
    value = value.strip()
    if not value:
        return None
    if len(value) > MAX_REF_LEN:
        raise BusError(400, f"invalid_{field}", f"{field} must be at most {MAX_REF_LEN} characters")
    return value


def validate_create_thread(body: dict) -> dict:
    _reject_unknown(body, {"title", "repo", "external_ref"})
    title = body.get("title")
    if not isinstance(title, str) or not title.strip():
        raise BusError(400, "invalid_title", "title is required and must be a non-empty string")
    title = title.strip()
    if len(title) > MAX_TITLE_LEN:
        raise BusError(400, "invalid_title", f"title must be at most {MAX_TITLE_LEN} characters")
    return {
        "title": title,
        "repo": _optional_ref(body, "repo"),
        "external_ref": _optional_ref(body, "external_ref"),
    }


def validate_update_thread(body: dict) -> str:
    _reject_unknown(body, {"status"})
    status = body.get("status")
    if not isinstance(status, str) or status not in THREAD_STATUSES:
        raise BusError(400, "invalid_status", f"status must be one of: {', '.join(THREAD_STATUSES)}")
    return status


def _source_url(body: dict, kind: str) -> str | None:
    value = body.get("source_url")
    if value is None:
        if kind == "decision":
            raise BusError(400, "invalid_source", "kind=decision requires source_url: an https link to the original statement")
        return None
    if (
        not isinstance(value, str)
        or len(value) > MAX_SOURCE_URL_LEN
        or not re.fullmatch(SOURCE_URL_PATTERN, value)
    ):
        raise BusError(
            400,
            "invalid_source",
            f"source_url must be an https URL of at most {MAX_SOURCE_URL_LEN} characters"
            " (no userinfo; percent-encode non-ASCII characters)",
        )
    return value


def validate_create_message(body: dict) -> dict:
    _reject_unknown(body, {"kind", "body", "source_url", "idempotency_key"})
    kind = body.get("kind")
    if not isinstance(kind, str) or kind not in MESSAGE_KINDS:
        raise BusError(400, "invalid_kind", f"kind must be one of: {', '.join(MESSAGE_KINDS)}")
    text = body.get("body")
    if not isinstance(text, str) or not text.strip():
        raise BusError(400, "invalid_body", "body is required and must be a non-empty string")
    if len(text) > MAX_BODY_LEN:
        raise BusError(400, "invalid_body", f"body must be at most {MAX_BODY_LEN} characters")
    key = body.get("idempotency_key")
    if key is not None:
        if not isinstance(key, str) or not key.strip() or len(key.strip()) > MAX_IDEMPOTENCY_KEY_LEN:
            raise BusError(
                400,
                "invalid_idempotency_key",
                f"idempotency_key must be a non-empty string of at most {MAX_IDEMPOTENCY_KEY_LEN} characters",
            )
        key = key.strip()
    return {"kind": kind, "body": text, "source_url": _source_url(body, kind), "idempotency_key": key}


def present_message(message: dict, owner_principal: str) -> dict:
    """Add the computed `by_owner`. It is never stored, so it always reflects the current configuration."""
    return {**message, "source_url": message.get("source_url"), "by_owner": message["author"] == owner_principal}


def present_event(event: dict, owner_principal: str) -> dict:
    """Apply present_message to message events, including those logged before source_url existed."""
    data = event["data"]
    if "message" not in data:
        return event
    return {**event, "data": {**data, "message": present_message(data["message"], owner_principal)}}


def _single(query: dict, name: str) -> str | None:
    values = query.get(name)
    if not values:
        return None
    return values[0]


def _int_query(query: dict, name: str, *, default: int, minimum: int = 0, maximum: int | None = None) -> int:
    raw = _single(query, name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw, 10)
    except ValueError:
        raise BusError(400, "invalid_parameter", f"{name} must be an integer") from None
    if value < minimum:
        raise BusError(400, "invalid_parameter", f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise BusError(400, "invalid_parameter", f"{name} must be <= {maximum}")
    return value


def _segments(path: str) -> list[str]:
    return [unquote(seg) for seg in path.split("/") if seg]


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #

class BusRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "agent-bus/0.1"
    sys_version = ""
    server: "BusServer"
    # Socket inactivity limit. Longer than the idle keep-alive of the proxies in front
    # (Caddy 120 s, cloudflared 90 s) so that the proxy, not this server, closes idle connections.
    timeout = 130
    _unread_body = False

    def version_string(self) -> str:
        return self.server_version

    # -- logging: never log Authorization headers or tokens ----------------- #

    def log_request(self, code="-", size="-"):
        path = self.path.split("?", 1)[0]
        logger.info("%s %s -> %s", getattr(self, "command", "-"), path, code)

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        logger.debug("%s - %s", self.address_string(), format % args)

    # -- entry points ------------------------------------------------------- #

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PATCH(self):
        self._handle("PATCH")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _handle(self, method: str) -> None:
        self._unread_body = (
            self.headers.get("Transfer-Encoding") is not None
            or any(v.strip() != "0" for v in self.headers.get_all("Content-Length") or [])
        )
        try:
            self._check_framing()
            self._route(method)
        except BusError as exc:
            self._safe_error(exc)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # pragma: no cover - defensive
            logger.exception("unhandled error for %s %s", method, self.path.split("?", 1)[0])
            self._safe_error(BusError(500, "internal_error", "internal server error"))
        finally:
            self._discard_unread_body()

    # -- request framing ---------------------------------------------------- #
    #
    # Proxies reuse one connection for requests from different clients. Body bytes left
    # unread would be parsed as the start of the next client's request (request smuggling),
    # so any response sent before the body was fully read must also close the connection.

    def _check_framing(self) -> None:
        if self.headers.get("Transfer-Encoding") is not None:
            raise BusError(411, "length_required", "Transfer-Encoding is not supported; send Content-Length")
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) > 1 or any(not re.fullmatch(r"[0-9]{1,18}", v.strip()) for v in lengths):
            raise BusError(400, "invalid_request", "invalid Content-Length header")

    def end_headers(self) -> None:
        if self._unread_body and not self.close_connection:
            self.send_header("Connection", "close")  # also sets self.close_connection
        super().end_headers()

    def _discard_unread_body(self) -> None:
        """Briefly drain a refused body so closing does not reset the connection before the reply is read."""
        if not self._unread_body:
            return
        self.close_connection = True
        remaining = self.server.config.max_body_bytes
        deadline = time.monotonic() + DISCARD_SECONDS
        try:
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(remaining, 65536))
                if not chunk:
                    return
                remaining -= len(chunk)
        except (OSError, ValueError):
            pass

    def _read_body(self, length: int) -> bytes:
        deadline = time.monotonic() + BODY_READ_SECONDS
        chunks: list[bytes] = []
        remaining = length
        try:
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                self.connection.settimeout(left)
                chunk = self.rfile.read1(remaining)
                if not chunk:
                    raise BusError(400, "invalid_request", "incomplete request body")
                chunks.append(chunk)
                remaining -= len(chunk)
        except TimeoutError:
            raise BusError(408, "request_timeout", "request body did not arrive in time") from None
        finally:
            self.connection.settimeout(self.timeout)
        self._unread_body = False
        return b"".join(chunks)

    # -- response helpers --------------------------------------------------- #

    def _send_json(self, status: int, payload: object, extra_headers: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _safe_error(self, exc: BusError) -> None:
        try:
            self._send_json(exc.status, {"error": {"code": exc.code, "message": exc.message}}, exc.headers)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _method_not_allowed(self, allow: str) -> None:
        raise BusError(405, "method_not_allowed", f"method not allowed; allowed: {allow}", {"Allow": allow})

    # -- routing ------------------------------------------------------------ #

    def _route(self, method: str) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query, keep_blank_values=True)

        if path == "/healthz":
            if method != "GET":
                return self._method_not_allowed("GET")
            return self._send_json(200, {"ok": True})

        if path == "/":
            if method != "GET":
                return self._method_not_allowed("GET")
            return self._send_dashboard()

        segs = _segments(path)
        if segs and segs[0] == "v1":
            principal = self._authenticate()
            return self._route_api(method, segs, query, principal)

        raise BusError(404, "not_found", "no such resource")

    def _authenticate(self) -> Principal:
        principal = self.server.auth.authenticate(self.headers.get("Authorization"))
        if principal is None:
            raise BusError(
                401,
                "unauthorized",
                "missing or invalid bearer token",
                {"WWW-Authenticate": 'Bearer realm="agent-bus"'},
            )
        return principal

    def _route_api(self, method: str, segs: list[str], query: dict, principal: Principal) -> None:
        store = self.server.store
        owner = self.server.config.owner_principal

        if segs == ["v1", "threads"]:
            if method == "GET":
                principal.require("read")
                status = _single(query, "status")
                if status is not None and status != "" and status not in THREAD_STATUSES:
                    raise BusError(400, "invalid_status", f"status must be one of: {', '.join(THREAD_STATUSES)}")
                limit = _int_query(query, "limit", default=50, minimum=1, maximum=200)
                threads = store.list_threads(status=status or None, limit=limit)
                return self._send_json(200, {"threads": threads, "count": len(threads)})
            if method == "POST":
                principal.require("write")
                body = self._read_json_body()
                args = validate_create_thread(body)
                thread, _event = store.create_thread(actor=principal.name, **args)
                return self._send_json(201, thread)
            return self._method_not_allowed("GET, POST")

        if len(segs) == 3 and segs[:2] == ["v1", "threads"]:
            thread_id = segs[2]
            if method == "GET":
                principal.require("read")
                thread, messages = store.get_thread(thread_id)
                return self._send_json(
                    200, {"thread": thread, "messages": [present_message(m, owner) for m in messages]}
                )
            if method == "PATCH":
                principal.require("write")
                body = self._read_json_body()
                status = validate_update_thread(body)
                thread, _event = store.update_thread_status(
                    thread_id, status, actor=principal.name, allow_reopen=principal.has("admin")
                )
                return self._send_json(200, thread)
            return self._method_not_allowed("GET, PATCH")

        if len(segs) == 4 and segs[:2] == ["v1", "threads"] and segs[3] == "messages":
            thread_id = segs[2]
            if method == "POST":
                principal.require("write")
                body = self._read_json_body()
                args = validate_create_message(body)
                message, created = store.add_message(thread_id, actor=principal.name, **args)
                message = present_message(message, owner)
                if created:
                    return self._send_json(201, message)
                return self._send_json(200, message, {"Idempotent-Replayed": "true"})
            return self._method_not_allowed("POST")

        if segs == ["v1", "events"]:
            if method != "GET":
                return self._method_not_allowed("GET")
            principal.require("read")
            since_id = _int_query(query, "since_id", default=0, minimum=0, maximum=MAX_CURSOR)
            limit = _int_query(query, "limit", default=50, minimum=1, maximum=200)
            thread_id = _single(query, "thread_id") or None
            events, next_since, has_more = store.list_events(since_id=since_id, limit=limit, thread_id=thread_id)
            events = [present_event(e, owner) for e in events]
            return self._send_json(200, {"events": events, "next_since_id": next_since, "has_more": has_more})

        if segs == ["v1", "stream"]:
            if method != "GET":
                return self._method_not_allowed("GET")
            principal.require("read")
            return self._handle_stream(query)

        raise BusError(404, "not_found", "no such resource")

    # -- request body ------------------------------------------------------- #

    def _read_json_body(self) -> dict:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            raise BusError(400, "invalid_json", "request body must be JSON with a Content-Length header")
        length = int(raw_len)  # digits only: _check_framing already ran
        if length > self.server.config.max_body_bytes:
            raise BusError(413, "payload_too_large", f"request body exceeds {self.server.config.max_body_bytes} bytes")
        raw = self._read_body(length)
        if not raw:
            raise BusError(400, "invalid_json", "request body is empty")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BusError(400, "invalid_json", "request body must be valid UTF-8 JSON") from None
        if not isinstance(data, dict):
            raise BusError(400, "invalid_json", "request body must be a JSON object")
        return data

    # -- dashboard ---------------------------------------------------------- #

    def _send_dashboard(self) -> None:
        nonce = secrets.token_urlsafe(16)
        body = render_dashboard(nonce).encode("utf-8")
        csp = (
            "default-src 'none'; "
            f"script-src 'nonce-{nonce}'; "
            f"style-src 'nonce-{nonce}'; "
            "connect-src 'self'; "
            "img-src 'self' data:; "
            "base-uri 'none'; "
            "form-action 'none'; "
            "frame-ancestors 'none'"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(body)

    # -- SSE ---------------------------------------------------------------- #

    def _handle_stream(self, query: dict) -> None:
        header_id = self.headers.get("Last-Event-ID")
        source = header_id if header_id not in (None, "") else _single(query, "since_id")
        if source in (None, ""):
            since_id = 0
        else:
            try:
                since_id = int(str(source).strip(), 10)
            except ValueError:
                raise BusError(400, "invalid_parameter", "Last-Event-ID / since_id must be a non-negative integer") from None
            if not 0 <= since_id <= MAX_CURSOR:
                raise BusError(400, "invalid_parameter", f"Last-Event-ID / since_id must be between 0 and {MAX_CURSOR}")
        thread_id = _single(query, "thread_id") or None

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.close_connection = True
        self._sse_loop(since_id, thread_id)

    def _sse_loop(self, cursor: int, thread_id: str | None) -> None:
        cfg = self.server.config
        store = self.server.store
        stop_event = self.server.stop_event
        wfile = self.wfile

        def write(data: bytes) -> bool:
            try:
                wfile.write(data)
                wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
                return False

        # A comment frame establishes the stream immediately for proxies/clients.
        if not write(b": connected\n\n"):
            return
        last_write = time.monotonic()
        started = last_write

        while not stop_event.is_set():
            try:
                events = store.events_after(cursor, limit=200, thread_id=thread_id)
            except Exception:  # pragma: no cover - keep the stream alive on transient errors
                logger.exception("SSE poll failed")
                events = []
            for event in events:
                data = json.dumps(present_event(event, cfg.owner_principal), ensure_ascii=False, separators=(",", ":"))
                frame = f"event: bus_event\nid: {event['id']}\ndata: {data}\n\n".encode("utf-8")
                if not write(frame):
                    return
                cursor = event["id"]
                last_write = time.monotonic()
            now = time.monotonic()
            if cfg.sse_max_seconds > 0 and now - started >= cfg.sse_max_seconds:
                return
            if now - last_write >= cfg.sse_keepalive_seconds:
                if not write(b": ping\n\n"):
                    return
                last_write = time.monotonic()
            remaining_keepalive = cfg.sse_keepalive_seconds - (time.monotonic() - last_write)
            wait = min(cfg.sse_poll_seconds, max(0.01, remaining_keepalive))
            stop_event.wait(wait)


# --------------------------------------------------------------------------- #
# Server
# --------------------------------------------------------------------------- #

class BusServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, address, store: BusStore, auth: Authenticator, config: ServerConfig):
        self.store = store
        self.auth = auth
        self.config = config
        self.stop_event = threading.Event()
        super().__init__(address, BusRequestHandler)

    def shutdown(self) -> None:
        self.stop_event.set()
        super().shutdown()

    def server_close(self) -> None:
        self.stop_event.set()
        super().server_close()


def create_server(
    config: ServerConfig | None = None,
    auth: Authenticator | None = None,
    store: BusStore | None = None,
) -> BusServer:
    config = config or ServerConfig.from_env()
    auth = auth if auth is not None else Authenticator.from_env()
    store = store if store is not None else BusStore(config.db_path)
    return BusServer((config.host, config.port), store, auth, config)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=os.environ.get("BUS_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = ServerConfig.from_env()
    auth = Authenticator.from_env()
    if not auth.configured:
        logger.warning("No BUS_TOKENS_JSON / BUS_AUTH_TOKEN configured: every /v1 request will return 401")
    store = BusStore(config.db_path)
    server = create_server(config, auth, store)
    host, port = server.server_address[:2]
    logger.info("agent-bus listening on %s:%s (db=%s, journal=WAL)", host, port, config.db_path)

    def _terminate(signum, frame):  # pragma: no cover - signal path
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _terminate)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        logger.info("agent-bus stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
