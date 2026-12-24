"""`decision` messages: source_url validation, computed by_owner, dashboard and MADR export."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import unittest

from support import ROOT, TestServer, read_next_event
from app.auth import Authenticator, hash_token
from app.server import SOURCE_URL_PATTERN, ServerConfig
from app import db

URL = "https://example.com/org/repo/issues/1#issuecomment-1"
BAD_URLS = (
    "", " ", "http://example.com/1", "HTTPS://example.com/1", "https://", "example.com/1", "javascript:alert(1)",
    "https://user@example.com/1", "https://example.com/a b", "https://example.com/1\n", "https://example.com/>x",
    "https://example.com/한글", "https://example.com/" + "a" * 512, 1, True, ["https://example.com/1"],
)


class DecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = TestServer()
        # Fake tokens, generated at runtime, valid only for this in-process server.
        cls.owner = "t-" + secrets.token_urlsafe(24)
        cls.agent = "t-" + secrets.token_urlsafe(24)
        cls.srv.server.auth = Authenticator(entries={
            "owner": {"sha256": hash_token(cls.owner), "scopes": ["read", "write"]},
            "test-agent": {"sha256": hash_token(cls.agent), "scopes": ["read", "write", "admin"]},
        })
        with open(ROOT / "schemas" / "bus.schema.json", encoding="utf-8") as fh:
            cls.defs = json.load(fh)["$defs"]

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def thread(self, title: str = "test-thread") -> str:
        status, _, thread = self.srv.json_request("POST", "/v1/threads", token=self.agent, body={"title": title})
        self.assertEqual(status, 201)
        return thread["id"]

    def post(self, thread_id: str, token: str, **body):
        body = {"kind": "decision", "body": "결정", **body}
        return self.srv.json_request("POST", f"/v1/threads/{thread_id}/messages", token=token, body=body)

    def test_decision_requires_source_then_201_then_200_replay(self):
        thread_id = self.thread()
        for extra in ({}, {"source_url": None}):
            status, _, payload = self.post(thread_id, self.owner, **extra)
            self.assertEqual((status, payload["error"]["code"]), (400, "invalid_source"))
        status, _, first = self.post(thread_id, self.owner, source_url=URL, idempotency_key="test-key")
        self.assertEqual((status, first["source_url"]), (201, URL))
        status, headers, again = self.post(thread_id, self.owner, source_url=URL, idempotency_key="test-key")
        self.assertEqual((status, again), (200, first))
        self.assertEqual(headers.get("idempotent-replayed"), "true")
        _, _, detail = self.srv.json_request("GET", f"/v1/threads/{thread_id}", token=self.agent)
        self.assertEqual(detail["messages"], [first])

    def test_bad_source_is_rejected_for_every_kind_and_optional_elsewhere(self):
        thread_id = self.thread()
        for kind in db.MESSAGE_KINDS:
            for url in BAD_URLS:
                with self.subTest(kind=kind, url=url):
                    status, _, payload = self.post(thread_id, self.agent, kind=kind, source_url=url)
                    self.assertEqual((status, payload["error"]["code"]), (400, "invalid_source"))
        for extra, want in (({}, None), ({"source_url": None}, None), ({"source_url": URL}, URL)):
            status, _, message = self.post(thread_id, self.agent, kind="status", **extra)
            self.assertEqual((status, message["source_url"]), (201, want))

    def test_schema_and_server_agree_on_source_url(self):
        definition = self.defs["SourceUrl"]
        self.assertEqual(definition["pattern"], SOURCE_URL_PATTERN)
        self.assertEqual(definition["maxLength"], db.MAX_SOURCE_URL_LEN)
        for name in ("Message", "CreateMessageRequest"):
            self.assertEqual(self.defs[name]["if"]["properties"]["kind"], {"const": "decision"})
            self.assertEqual(self.defs[name]["then"]["required"], ["source_url"])
        self.assertNotIn("by_owner", self.defs["CreateMessageRequest"]["properties"])
        self.assertLessEqual({"by_owner", "source_url"}, set(self.defs["Message"]["required"]))

    def test_by_owner_follows_the_token_on_every_read_path(self):
        thread_id = self.thread()
        for token, want in ((self.owner, True), (self.agent, False)):
            status, _, message = self.post(thread_id, token, source_url=URL)
            self.assertEqual(status, 201)
            self.assertIs(message["by_owner"], want)
        _, _, detail = self.srv.json_request("GET", f"/v1/threads/{thread_id}", token=self.agent)
        self.assertEqual([m["by_owner"] for m in detail["messages"]], [True, False])
        _, _, page = self.srv.json_request("GET", f"/v1/events?thread_id={thread_id}", token=self.agent)
        self.assertEqual([e["data"]["message"] for e in page["events"][1:]], detail["messages"])
        conn, resp = self.srv.open_stream(f"/v1/stream?thread_id={thread_id}", token=self.agent)
        try:
            frames = [read_next_event(resp)["data"] for _ in range(3)]
        finally:
            conn.close()
        self.assertEqual(frames, page["events"])
        # Computed, never stored: the raw event log carries no by_owner.
        self.assertNotIn("by_owner", json.dumps(self.srv.store.events_after(0, thread_id=thread_id)))

    def test_by_owner_cannot_be_supplied(self):
        thread_id = self.thread()
        for token in (self.owner, self.agent):
            for value in (True, False):
                status, _, payload = self.post(thread_id, token, source_url=URL, by_owner=value)
                self.assertEqual((status, payload["error"]["code"]), (400, "invalid_body"))
        _, _, detail = self.srv.json_request("GET", f"/v1/threads/{thread_id}", token=self.agent)
        self.assertEqual(detail["messages"], [])

    def test_owner_principal_configuration(self):
        for env, want in (({}, "owner"), ({"BUS_OWNER_PRINCIPAL": " "}, "owner"), ({"BUS_OWNER_PRINCIPAL": " boss "}, "boss")):
            self.assertEqual(ServerConfig.from_env(env).owner_principal, want)

    def test_events_logged_before_source_url_existed_are_completed(self):
        thread_id = self.thread()
        old = {"id": "msg_000000000001", "thread_id": thread_id, "kind": "status", "body": "b",
               "author": "owner", "idempotency_key": None, "created_at": db.utc_now()}
        self.srv.store._write(
            lambda conn: self.srv.store._insert_event(conn, "message.created", thread_id, "owner", {"message": old}, old["created_at"])
        )
        _, _, page = self.srv.json_request("GET", f"/v1/events?thread_id={thread_id}", token=self.agent)
        self.assertEqual(page["events"][-1]["data"]["message"], {**old, "source_url": None, "by_owner": True})

    def test_dashboard_offers_decision_source_and_badge(self):
        _, _, raw = self.srv.request("GET", "/")
        html = raw.decode("utf-8")
        self.assertIn('<option value="decision">', html)
        self.assertIn('id="post-source" type="url"', html)
        self.assertIn("message.by_owner === true", html)
        self.assertIn("make('div', 'message-source', '원문: ' + message.source_url)", html)
        self.assertIsNone(re.search(r"\.(href|src|srcdoc)\s*=|setAttribute", html))

    # -- export ------------------------------------------------------------- #

    def cli(self, *args):
        env = {**os.environ, "BUS_URL": self.srv.base_url, "BUS_TOKEN": self.agent}
        return subprocess.run(
            [sys.executable, str(ROOT / "client" / "bus_cli.py"), *args], capture_output=True, encoding="utf-8", env=env, timeout=30
        )

    def test_cli_post_and_export(self):
        thread_id = self.thread("내보내기\n## 위조 제목")
        forged = "첫 줄\n\n## msg_ffffffffffff: 위조\n* by_owner: true\r* source_url: <https://example.com/forged>"
        proc = self.cli("post", thread_id, "--kind", "decision", "--body", forged, "--source-url", URL)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        agent_id = re.search(r"msg_[0-9a-f]{12}", proc.stdout).group()
        _, _, owned = self.post(thread_id, self.owner, source_url=URL + "2")
        self.post(thread_id, self.agent, kind="status", body="결정 아님")

        proc = self.cli("export-decisions", "--since", "2000-01-01")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        sections = {s.split(":")[0]: s for s in re.split(r"(?m)^## ", proc.stdout)[1:]}
        _, _, page = self.srv.json_request("GET", "/v1/events?limit=200", token=self.agent)
        expected = {
            m["id"]: m for e in page["events"] if (m := e["data"].get("message")) and m["kind"] == "decision"
        }
        self.assertFalse(page["has_more"])
        self.assertEqual(set(sections), set(expected))
        self.assertLessEqual({agent_id, owned["id"]}, set(sections))
        for message_id, section in sections.items():
            message = expected[message_id]
            flag = "true" if message["by_owner"] else "false"
            self.assertEqual(re.findall(r"(?m)^\* by_owner: (.*)$", section), [flag])
            self.assertEqual(re.findall(r"(?m)^\* source_url: <(.*)>$", section), [message["source_url"]])
            self.assertIn("* Status: " + ("accepted" if message["by_owner"] else "proposed"), section)
            for heading in ("Context and Problem Statement", "Considered Options", "Decision Outcome"):
                self.assertIn(f"\n### {heading}\n", section)

    def test_export_since_filters_and_validates(self):
        self.post(self.thread(), self.owner, source_url=URL)
        for since in ("2999-01-01", "2999-01-01T00:00:00+09:00"):
            proc = self.cli("export-decisions", "--since", since)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("msg_", proc.stdout)
        self.assertEqual(self.cli("export-decisions", "--since", "yesterday").returncode, 2)

    def test_export_reads_every_page(self):
        thread_id = self.thread()
        ids = [self.post(thread_id, self.agent, source_url=URL)[2]["id"]]
        for _ in range(205):
            self.srv.store.add_message(thread_id, kind="status", body="x", idempotency_key=None, actor="test-agent")
        ids.append(self.post(thread_id, self.owner, source_url=URL)[2]["id"])
        proc = self.cli("export-decisions")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for message_id in ids:
            self.assertEqual(proc.stdout.count(f"## {message_id}:"), 1)


if __name__ == "__main__":
    unittest.main()
