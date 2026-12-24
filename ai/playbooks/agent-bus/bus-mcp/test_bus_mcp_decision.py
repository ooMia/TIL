"""bus-mcp: `decision` kind, source_url argument and by_owner pass-through (real agent-bus upstream)."""
from __future__ import annotations

import secrets
import unittest

import test_bus_mcp as base
from app.auth import Authenticator, hash_token

URL = "https://example.com/org/repo/issues/1#issuecomment-1"


class DecisionToolTests(base.McpTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.owner = "t-" + secrets.token_urlsafe(24)
        self.agent = "t-" + secrets.token_urlsafe(24)
        self.bus.server.auth = Authenticator(entries={
            "owner": {"sha256": hash_token(self.owner), "scopes": ["read", "write"]},
            "test-agent": {"sha256": hash_token(self.agent), "scopes": ["read", "write"]},
        })
        _, data, *_ = self.call_tool("bus_create_thread", {"title": "test-thread"}, token=self.agent)
        self.thread_id = data["thread"]["id"]

    def args(self, **extra) -> dict:
        return {"thread_id": self.thread_id, "kind": "decision", "body": "결정", **extra}

    def test_schema_offers_decision_and_source_url(self) -> None:
        _, _, payload, _ = self.rpc("tools/list", {}, token=self.agent)
        post = next(t for t in payload["result"]["tools"] if t["name"] == "bus_post")["inputSchema"]
        self.assertIn("decision", post["properties"]["kind"]["enum"])
        self.assertIn("source_url", post["properties"])
        self.assertNotIn("by_owner", post["properties"])

    def test_invalid_arguments_are_rejected(self) -> None:
        cases = ({}, {"source_url": None}, {"source_url": "http://example.com"}, {"source_url": 1},
                 {"source_url": "https://example.com/" + "a" * 512}, {"source_url": URL, "by_owner": True})
        for extra in cases:
            with self.subTest(extra=extra):
                _, _, payload, _ = self.rpc(
                    "tools/call", {"name": "bus_post", "arguments": self.args(**extra)}, token=self.agent
                )
                self.assertEqual(payload["error"]["code"], -32602)
        # Passes the shape check here, refused by the full rule upstream.
        result, data, *_ = self.call_tool(
            "bus_post", self.args(source_url="https://a@example.com/"), token=self.agent, expect_ok=False
        )
        self.assertTrue(result["isError"])
        self.assertEqual(data["error"]["code"], "invalid_source")

    def test_by_owner_and_source_url_reach_every_tool(self) -> None:
        for token, want in ((self.owner, True), (self.agent, False)):
            _, data, *_ = self.call_tool("bus_post", self.args(source_url=URL), token=token)
            self.assertIs(data["message"]["by_owner"], want)
            self.assertEqual(data["message"]["source_url"], URL)
        _, thread, *_ = self.call_tool("bus_thread", {"thread_id": self.thread_id}, token=self.agent)
        self.assertEqual([m["by_owner"] for m in thread["messages"]], [True, False])
        _, inbox, *_ = self.call_tool("bus_inbox", {"since_id": 1}, token=self.agent)
        self.assertEqual([(e["message"]["by_owner"], e["message"]["source_url"]) for e in inbox["events"]],
                         [(True, URL), (False, URL)])

    def test_longest_source_url_fits_the_output_cap(self) -> None:
        url = "https://example.com/" + "a" * (512 - len("https://example.com/"))
        extra = {"source_url": url, "body": "가" * 5000, "idempotency_key": "k" * 128}
        _, data, *_ = self.call_tool("bus_post", self.args(**extra), token=self.agent)  # call_tool checks <= 2,000
        self.assertEqual(data["message"]["source_url"], url)
        self.assertTrue(data["message"]["body"]["untrusted"]["truncated"])


# Importing the base module's TestCase must not re-run its own tests here.
def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(DecisionToolTests)


if __name__ == "__main__":
    unittest.main()
