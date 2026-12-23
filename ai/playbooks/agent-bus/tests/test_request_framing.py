"""Connection reuse safety: refused or malformed requests must never affect the next request."""
from __future__ import annotations

import re
import socket
import time
import unittest

from support import TestServer

from app import server as server_module

SMUGGLED = b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n"


class RequestFramingTest(unittest.TestCase):
    def setUp(self):
        self.srv = TestServer()
        self.addCleanup(self.srv.close)

    def raw(self, data: bytes, *, half_close: bool = False) -> tuple[list[str], bytes, bool]:
        """Send bytes on one connection; return (statuses, response bytes, server closed)."""
        with socket.create_connection(("127.0.0.1", self.srv.port), timeout=3) as conn:
            conn.sendall(data)
            if half_close:
                conn.shutdown(socket.SHUT_WR)
            out, closed = b"", False
            try:
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        closed = True
                        break
                    out += chunk
            except TimeoutError:
                pass
        return [s.decode() for s in re.findall(rb"HTTP/1\.1 (\d{3})", out)], out, closed

    def req(self, line: str, body: bytes = b"", *, token: str | None = None, extra: str = "", length: bool = True) -> bytes:
        head = f"{line} HTTP/1.1\r\nHost: x\r\n{extra}"
        if token:
            head += f"Authorization: Bearer {token}\r\n"
        if length:
            head += f"Content-Length: {len(body)}\r\n"
        return head.encode() + b"\r\n" + body

    def assert_refused_and_closed(self, data: bytes, status: str):
        statuses, out, closed = self.raw(data)
        self.assertEqual(statuses, [status], "only the refused request may be answered")
        self.assertTrue(closed)
        self.assertIn(b"Connection: close", out)

    def test_unread_body_is_never_parsed_as_a_request(self):
        r = self.srv.reader_token
        w = self.srv.writer_token
        for name, line, token, status in (
            ("401 POST", "POST /v1/threads", None, "401"),
            ("403 POST", "POST /v1/threads", r, "403"),
            ("403 PATCH", "PATCH /v1/threads/thr_x", r, "403"),
            ("404", "POST /nope", None, "404"),
            ("405", "PUT /v1/threads", w, "405"),
            ("405 public", "POST /healthz", None, "405"),
            ("GET with body", "GET /healthz", None, "200"),
            ("GET list with body", "GET /v1/threads", r, "200"),
        ):
            with self.subTest(name):
                self.assert_refused_and_closed(self.req(line, SMUGGLED, token=token), status)

    def test_chunked_and_conflicting_lengths_are_refused(self):
        chunked = b"%x\r\n%s\r\n0\r\n\r\n" % (len(SMUGGLED), SMUGGLED)
        self.assert_refused_and_closed(
            self.req("POST /v1/threads", chunked, token=self.srv.writer_token, extra="Transfer-Encoding: chunked\r\n", length=False), "411")
        self.assert_refused_and_closed(
            self.req("POST /v1/threads", SMUGGLED, token=self.srv.writer_token, extra="Content-Length: 0\r\n"), "400")
        for bad in ("-1", "+5", "1_0", "abc", ""):
            with self.subTest(bad):
                self.assert_refused_and_closed(
                    self.req("POST /v1/threads", SMUGGLED, extra=f"Content-Length: {bad}\r\n", length=False), "400")

    def test_oversized_body_is_refused_and_closed(self):
        body = b"x" * (self.srv.config.max_body_bytes + 1)
        self.assert_refused_and_closed(self.req("POST /v1/threads", body, token=self.srv.writer_token), "413")

    def test_keepalive_still_works_for_fully_read_requests(self):
        ok = self.req("POST /v1/threads", b'{"title":"a"}', token=self.srv.writer_token)
        invalid = self.req("POST /v1/threads", b'{"title":""}', token=self.srv.writer_token)
        unauth = self.req("GET /v1/threads", length=False)
        statuses, _, closed = self.raw(ok + invalid + unauth + SMUGGLED)
        self.assertEqual(statuses, ["201", "400", "401", "200"])
        self.assertFalse(closed)

    def test_incomplete_and_slow_bodies_do_not_hold_the_connection(self):
        head = f"POST /v1/threads HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {self.srv.writer_token}\r\nContent-Length: 50\r\n\r\n".encode()
        statuses, _, closed = self.raw(head + b"{", half_close=True)
        self.assertEqual((statuses, closed), (["400"], True))
        old = server_module.BODY_READ_SECONDS
        server_module.BODY_READ_SECONDS = 0.3
        self.addCleanup(setattr, server_module, "BODY_READ_SECONDS", old)
        started = time.monotonic()
        statuses, _, closed = self.raw(head + b"{")
        self.assertEqual((statuses, closed), (["408"], True))
        self.assertLess(time.monotonic() - started, 2.5)

    def test_out_of_range_cursor_is_rejected(self):
        big = str(2**63)
        for path, headers in ((f"/v1/events?since_id={big}", {}), (f"/v1/stream?since_id={big}", {}), ("/v1/stream", {"Last-Event-ID": big})):
            with self.subTest(path=path, headers=headers):
                status, _, payload = self.srv.json_request("GET", path, token=self.srv.reader_token, headers=headers)
                self.assertEqual((status, payload["error"]["code"]), (400, "invalid_parameter"))


if __name__ == "__main__":
    unittest.main()