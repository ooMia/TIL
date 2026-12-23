"""Real SSE tests: GET /v1/stream replay (Last-Event-ID / since_id), live push, keepalive ping."""
from __future__ import annotations

import json
import threading
import time
import unittest

from support import TestServer, read_next_event, read_sse_frame


class SseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = TestServer(keepalive=0.4, poll=0.02)

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    # -- helpers ------------------------------------------------------------ #

    def create_thread(self, title: str = "sse thread"):
        status, _, thread = self.srv.json_request(
            "POST", "/v1/threads", token=self.srv.writer_token, body={"title": title}
        )
        self.assertEqual(status, 201)
        return thread

    def post_message(self, thread_id: str, body: str, kind: str = "status"):
        status, _, message = self.srv.json_request(
            "POST", f"/v1/threads/{thread_id}/messages", token=self.srv.writer_token, body={"kind": kind, "body": body}
        )
        self.assertEqual(status, 201)
        return message

    def all_events(self):
        status, _, payload = self.srv.json_request("GET", "/v1/events?since_id=0&limit=200", token=self.srv.reader_token)
        self.assertEqual(status, 200)
        return payload["events"]

    # -- tests -------------------------------------------------------------- #

    def test_stream_requires_authentication(self):
        conn, resp = self.srv.open_stream("/v1/stream")
        try:
            self.assertEqual(resp.status, 401)
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["error"]["code"], "unauthorized")
        finally:
            conn.close()

    def test_stream_rejects_invalid_since_id(self):
        conn, resp = self.srv.open_stream("/v1/stream?since_id=nope", token=self.srv.reader_token)
        try:
            self.assertEqual(resp.status, 400)
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["error"]["code"], "invalid_parameter")
        finally:
            conn.close()

    def test_replay_with_last_event_id_header(self):
        thread = self.create_thread("sse replay header")
        self.post_message(thread["id"], "first")
        self.post_message(thread["id"], "second")

        before = self.all_events()
        # Use the event id of thread.created as the resume point.
        resume_after = next(e["id"] for e in before if e["type"] == "thread.created" and e["thread_id"] == thread["id"])
        expected = [e for e in before if e["thread_id"] == thread["id"] and e["id"] > resume_after]
        self.assertEqual(len(expected), 2)

        conn, resp = self.srv.open_stream(
            "/v1/stream", token=self.srv.reader_token, headers={"Last-Event-ID": str(resume_after)}
        )
        try:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.getheader("Content-Type", ""))
            self.assertEqual(resp.getheader("Cache-Control"), "no-cache, no-transform")
            self.assertEqual(resp.getheader("X-Accel-Buffering"), "no")

            received = [read_next_event(resp), read_next_event(resp)]
            self.assertEqual([int(f["id"]) for f in received], [e["id"] for e in expected])
            for frame, event in zip(received, expected):
                self.assertEqual(frame["event"], "bus_event")
                self.assertEqual(frame["data"], event)
                self.assertEqual(frame["data"]["type"], "message.created")
                self.assertEqual(frame["data"]["data"]["message"]["body"], event["data"]["message"]["body"])
        finally:
            conn.close()

    def test_replay_with_since_id_query(self):
        thread = self.create_thread("sse replay query")
        self.post_message(thread["id"], "alpha")
        before = self.all_events()
        thread_events = [e for e in before if e["thread_id"] == thread["id"]]
        self.assertEqual(len(thread_events), 2)
        since = thread_events[0]["id"]

        conn, resp = self.srv.open_stream(
            f"/v1/stream?since_id={since}&thread_id={thread['id']}", token=self.srv.reader_token
        )
        try:
            self.assertEqual(resp.status, 200)
            frame = read_next_event(resp)
            self.assertEqual(int(frame["id"]), thread_events[1]["id"])
            self.assertEqual(frame["data"]["data"]["message"]["body"], "alpha")
        finally:
            conn.close()

    def test_default_stream_replays_from_the_beginning(self):
        # Ensure at least one event exists, then read the first frame without since_id.
        self.create_thread("sse replay default")
        all_events = self.all_events()
        self.assertTrue(all_events)

        conn, resp = self.srv.open_stream("/v1/stream", token=self.srv.reader_token)
        try:
            self.assertEqual(resp.status, 200)
            frame = read_next_event(resp)
            self.assertEqual(int(frame["id"]), all_events[0]["id"])
            self.assertEqual(frame["data"], all_events[0])
        finally:
            conn.close()

    def test_live_push_after_replay(self):
        thread = self.create_thread("sse live push")
        all_events = self.all_events()
        cursor = all_events[-1]["id"]  # only new events from now on

        conn, resp = self.srv.open_stream(
            "/v1/stream", token=self.srv.reader_token, headers={"Last-Event-ID": str(cursor)}, timeout=10.0
        )
        try:
            self.assertEqual(resp.status, 200)

            result: dict = {}

            def poster():
                time.sleep(0.3)
                try:
                    result["message"] = self.post_message(thread["id"], "실시간 메시지", kind="handoff")
                except Exception as exc:  # pragma: no cover - surfaced by assertion below
                    result["error"] = exc

            worker = threading.Thread(target=poster)
            worker.start()
            try:
                frame = read_next_event(resp)
            finally:
                worker.join(timeout=10)

            self.assertNotIn("error", result)
            event = frame["data"]
            self.assertEqual(event["type"], "message.created")
            self.assertEqual(event["thread_id"], thread["id"])
            self.assertEqual(event["actor"], "writer-agent")
            self.assertEqual(event["data"]["message"]["id"], result["message"]["id"])
            self.assertEqual(event["data"]["message"]["body"], "실시간 메시지")
            self.assertEqual(frame["id"], str(event["id"]))
            self.assertGreater(event["id"], cursor)
        finally:
            conn.close()

    def test_keepalive_ping_comment_arrives(self):
        # Open a stream with no new events; the server must send ": ping\n\n" periodically.
        cursor = self.all_events()[-1]["id"]
        conn, resp = self.srv.open_stream(
            "/v1/stream", token=self.srv.reader_token, headers={"Last-Event-ID": str(cursor)}, timeout=5.0
        )
        try:
            self.assertEqual(resp.status, 200)
            started = time.monotonic()
            saw_ping = False
            first = read_sse_frame(resp)
            self.assertIsNotNone(first)
            self.assertIn(": connected", first["comments"])
            while not saw_ping and time.monotonic() - started < 3.0:
                frame = read_sse_frame(resp)
                self.assertIsNotNone(frame, "stream closed before keepalive ping")
                if any(c == ": ping" for c in frame["comments"]):
                    saw_ping = True
            self.assertTrue(saw_ping, "expected a ': ping' keepalive comment frame")
        finally:
            conn.close()

    def test_client_disconnect_does_not_break_server(self):
        self.create_thread("sse disconnect")
        cursor = self.all_events()[-1]["id"]
        conn, resp = self.srv.open_stream(
            "/v1/stream", token=self.srv.reader_token, headers={"Last-Event-ID": str(cursor)}, timeout=5.0
        )
        self.assertEqual(resp.status, 200)
        frame = read_sse_frame(resp)
        self.assertIsNotNone(frame)
        conn.close()

        # Wait past one keepalive interval so the server hits the closed socket.
        time.sleep(0.8)
        status, _, payload = self.srv.json_request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"ok": True})
        status, _, payload = self.srv.json_request("GET", "/v1/threads?limit=1", token=self.srv.reader_token)
        self.assertEqual(status, 200)

    def test_sse_frame_wire_format(self):
        """Check the raw wire bytes: event/id/data lines terminated by a blank line."""
        thread = self.create_thread("sse wire format")
        self.post_message(thread["id"], "wire check")
        all_events = self.all_events()
        since = all_events[-2]["id"]

        conn, resp = self.srv.open_stream(
            "/v1/stream", token=self.srv.reader_token, headers={"Last-Event-ID": str(since)}
        )
        try:
            raw = b""
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                marker = raw.find(b"event: bus_event")
                if marker != -1 and b"\n\n" in raw[marker:]:
                    break
                chunk = resp.read1(4096)
                if not chunk:
                    break
                raw += chunk
            text = raw.decode("utf-8")
            self.assertIn(": connected\n\n", text)
            block = text.split("event: bus_event", 1)[1]
            lines = block.split("\n")
            self.assertTrue(lines[0] == "")
            self.assertTrue(lines[1].startswith("id: "))
            self.assertTrue(lines[2].startswith("data: "))
            self.assertEqual(lines[3], "")  # blank line terminates the frame
            data = json.loads(lines[2][len("data: "):])
            self.assertEqual(lines[1][len("id: "):], str(data["id"]))
            self.assertEqual(data["type"], "message.created")
            self.assertEqual(data["thread_id"], thread["id"])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
