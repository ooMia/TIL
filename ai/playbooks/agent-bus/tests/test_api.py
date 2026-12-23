"""REST API, auth/scope, storage and idempotency tests for agent-bus."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import unittest

from support import ROOT, TestServer

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.auth import Authenticator, hash_token  # noqa: E402


class ServerTestCase(unittest.TestCase):
    server_kwargs: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.srv = TestServer(**cls.server_kwargs)

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def create_thread(self, token=None, **body):
        body.setdefault("title", "테스트 스레드")
        status, headers, payload = self.srv.json_request(
            "POST", "/v1/threads", token=self.srv.writer_token if token is None else token, body=body
        )
        return status, headers, payload


class HealthAndAuthTests(ServerTestCase):
    def test_healthz_is_public(self):
        status, headers, payload = self.srv.json_request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"ok": True})
        self.assertIn("application/json", headers["content-type"])

    def test_missing_or_bad_authorization_returns_401(self):
        cases = [
            {},
            {"Authorization": "Bearer "},
            {"Authorization": "Basic dXNlcjpwYXNz"},
            {"Authorization": "Bearer definitely-not-a-valid-token"},
            {"Authorization": "not-bearer-at-all"},
        ]
        for headers in cases:
            with self.subTest(headers=headers):
                status, resp_headers, payload = self.srv.json_request(
                    "GET", "/v1/threads", headers=headers
                )
                self.assertEqual(status, 401)
                self.assertEqual(payload["error"]["code"], "unauthorized")
                self.assertIn("Bearer", resp_headers.get("www-authenticate", ""))

    def test_unauthenticated_write_is_401_not_403(self):
        status, _, payload = self.srv.json_request("POST", "/v1/threads", body={"title": "x"})
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"]["code"], "unauthorized")

    def test_unknown_v1_path_requires_auth_then_404s(self):
        status, _, _ = self.srv.json_request("GET", "/v1/nope")
        self.assertEqual(status, 401)
        status, _, payload = self.srv.json_request("GET", "/v1/nope", token=self.srv.reader_token)
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")

    def test_read_only_token_can_read_but_gets_403_on_writes(self):
        status, _, payload = self.srv.json_request("GET", "/v1/threads", token=self.srv.reader_token)
        self.assertEqual(status, 200)
        self.assertIn("threads", payload)

        status, _, payload = self.create_thread(token=self.srv.reader_token, title="reader cannot create")
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "forbidden")

        # Write scope is also required for messages and PATCH.
        status, _, thread = self.create_thread(title="scope check thread")
        self.assertEqual(status, 201)
        status, _, payload = self.srv.json_request(
            "POST",
            f"/v1/threads/{thread['id']}/messages",
            token=self.srv.reader_token,
            body={"kind": "status", "body": "nope"},
        )
        self.assertEqual(status, 403)
        status, _, payload = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.reader_token, body={"status": "ready"}
        )
        self.assertEqual(status, 403)

    def test_hash_token_authenticator(self):
        token = "hash-check-" + os.urandom(8).hex()
        auth = Authenticator(entries={"pickle-dot": {"sha256": hash_token(token), "scopes": ["read", "write"]}})
        principal = auth.authenticate(f"Bearer {token}")
        self.assertIsNotNone(principal)
        self.assertEqual(principal.name, "pickle-dot")
        self.assertTrue(principal.has("read"))
        self.assertTrue(principal.has("write"))
        self.assertFalse(principal.has("admin"))
        # scheme is case-insensitive, wrong token is rejected
        self.assertIsNotNone(auth.authenticate(f"bearer {token}"))
        self.assertIsNone(auth.authenticate("Bearer " + token + "x"))
        self.assertIsNone(auth.authenticate("Bearer " + hash_token(token)))
        # only the hash is stored, never the token itself
        self.assertNotIn(token, json.dumps(auth.__dict__, default=str))

    def test_plain_token_fallback_and_config_validation(self):
        auth = Authenticator(plain_token="dev-only-token-xyz", plain_subject="local-dev")
        principal = auth.authenticate("Bearer dev-only-token-xyz")
        self.assertIsNotNone(principal)
        self.assertEqual(principal.name, "local-dev")
        self.assertTrue(principal.has("admin"))
        self.assertIsNone(auth.authenticate("Bearer wrong"))

        env = {
            "BUS_TOKENS_JSON": json.dumps({"a": {"sha256": hash_token("tok-a"), "scopes": ["read"]}}),
            "BUS_AUTH_TOKEN": "plain-fallback",
            "BUS_AUTH_SUBJECT": "dev-subject",
        }
        from_env = Authenticator.from_env(env)
        self.assertEqual(from_env.authenticate("Bearer tok-a").name, "a")
        self.assertEqual(from_env.authenticate("Bearer plain-fallback").name, "dev-subject")

        with self.assertRaises(ValueError):
            Authenticator(entries={"a": {"sha256": "not-a-hash", "scopes": ["read"]}})
        with self.assertRaises(ValueError):
            Authenticator(entries={"a": {"sha256": hash_token("x"), "scopes": ["root"]}})
        with self.assertRaises(ValueError):
            Authenticator.from_env({"BUS_TOKENS_JSON": "{not json"})

    def test_plaintext_token_is_not_persisted_in_db(self):
        token = self.srv.writer_token
        status, _, thread = self.create_thread(token=token, title="persistence check")
        self.assertEqual(status, 201)
        status, _, message = self.srv.json_request(
            "POST",
            f"/v1/threads/{thread['id']}/messages",
            token=token,
            body={"kind": "status", "body": "token must not be stored"},
        )
        self.assertEqual(status, 201)

        conn = sqlite3.connect(self.srv.db_path)
        try:
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            dump = "\n".join(conn.iterdump())
            raw = b""
            for suffix in ("", "-wal", "-shm"):
                path = self.srv.db_path + suffix
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        raw += fh.read()
        finally:
            conn.close()
        self.assertEqual(journal_mode.lower(), "wal")
        for secret in (self.srv.admin_token, self.srv.writer_token, self.srv.reader_token):
            self.assertNotIn(secret, dump)
            self.assertNotIn(secret.encode("utf-8"), raw)


class ThreadAndMessageTests(ServerTestCase):
    def test_create_thread_records_authenticated_creator(self):
        status, _, thread = self.create_thread(
            token=self.srv.writer_token, title="  핸드오프 스레드  ", repo="example-org/TIL", external_ref="issue#1"
        )
        self.assertEqual(status, 201)
        self.assertRegex(thread["id"], r"^thr_[0-9a-f]{12}$")
        self.assertEqual(thread["title"], "핸드오프 스레드")
        self.assertEqual(thread["repo"], "example-org/TIL")
        self.assertEqual(thread["external_ref"], "issue#1")
        self.assertEqual(thread["status"], "open")
        self.assertEqual(thread["created_by"], "writer-agent")
        self.assertEqual(thread["created_at"], thread["updated_at"])

        # created_by always comes from the token, even if a body tries to override it.
        status, _, payload = self.create_thread(token=self.srv.admin_token, title="admin thread", created_by="spoof")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_body")

    def test_thread_title_validation(self):
        for bad_body in ({}, {"title": ""}, {"title": "   "}, {"title": 5}, {"title": "x" * 201}, {"repo": 3, "title": "ok"}):
            with self.subTest(body=bad_body):
                status, _, payload = self.srv.json_request(
                    "POST", "/v1/threads", token=self.srv.writer_token, body=bad_body
                )
                self.assertEqual(status, 400)
                self.assertIn("error", payload)

    def test_invalid_json_and_methods(self):
        status, _, payload = self.srv.json_request(
            "POST", "/v1/threads", token=self.srv.writer_token, body=b"{not json"
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_json")
        status, headers, payload = self.srv.json_request("DELETE", "/v1/threads", token=self.srv.admin_token)
        self.assertEqual(status, 405)
        self.assertEqual(payload["error"]["code"], "method_not_allowed")
        self.assertIn("GET, POST", headers.get("allow", ""))

    def test_get_thread_returns_thread_and_messages_in_order(self):
        status, _, thread = self.create_thread(title="detail thread")
        self.assertEqual(status, 201)
        for idx, kind in enumerate(("handoff", "status", "done")):
            status, _, msg = self.srv.json_request(
                "POST",
                f"/v1/threads/{thread['id']}/messages",
                token=self.srv.writer_token,
                body={"kind": kind, "body": f"message {idx}"},
            )
            self.assertEqual(status, 201)
            self.assertEqual(msg["kind"], kind)
            self.assertEqual(msg["author"], "writer-agent")
            self.assertEqual(msg["thread_id"], thread["id"])

        status, _, detail = self.srv.json_request("GET", f"/v1/threads/{thread['id']}", token=self.srv.reader_token)
        self.assertEqual(status, 200)
        self.assertEqual(detail["thread"]["id"], thread["id"])
        self.assertEqual([m["body"] for m in detail["messages"]], ["message 0", "message 1", "message 2"])
        self.assertEqual([m["kind"] for m in detail["messages"]], ["handoff", "status", "done"])

    def test_invalid_kind_and_status_return_400(self):
        status, _, thread = self.create_thread(title="validation thread")
        self.assertEqual(status, 201)

        bad_kinds = ["bogus", "", None, 1]
        for kind in bad_kinds:
            with self.subTest(kind=kind):
                body = {"kind": kind, "body": "x"} if kind is not None else {"body": "x"}
                status, _, payload = self.srv.json_request(
                    "POST", f"/v1/threads/{thread['id']}/messages", token=self.srv.writer_token, body=body
                )
                self.assertEqual(status, 400)
                self.assertIn(payload["error"]["code"], ("invalid_kind", "invalid_body"))

        for body in ({"kind": "status", "body": ""}, {"kind": "status", "body": "   "}, {"kind": "status"}, {"kind": "status", "body": 7}):
            with self.subTest(body=body):
                status, _, payload = self.srv.json_request(
                    "POST", f"/v1/threads/{thread['id']}/messages", token=self.srv.writer_token, body=body
                )
                self.assertEqual(status, 400)

        bad_statuses = ["bogus", "OPEN", "", None, 3]
        for status_value in bad_statuses:
            with self.subTest(status=status_value):
                body = {"status": status_value}
                status, _, payload = self.srv.json_request(
                    "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body=body
                )
                self.assertEqual(status, 400)
                self.assertEqual(payload["error"]["code"], "invalid_status")

        # unknown fields are rejected per the schema (additionalProperties: false)
        status, _, payload = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body={"status": "open", "extra": 1}
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_body")

    def test_unknown_thread_returns_404(self):
        missing = "thr_000000000000"
        status, _, payload = self.srv.json_request("GET", f"/v1/threads/{missing}", token=self.srv.reader_token)
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "thread_not_found")
        status, _, payload = self.srv.json_request(
            "POST", f"/v1/threads/{missing}/messages", token=self.srv.writer_token, body={"kind": "status", "body": "x"}
        )
        self.assertEqual(status, 404)
        status, _, payload = self.srv.json_request(
            "PATCH", f"/v1/threads/{missing}", token=self.srv.writer_token, body={"status": "ready"}
        )
        self.assertEqual(status, 404)

    def test_waiting_owner_filter(self):
        # Create three threads and move one to waiting_owner, one to ready.
        _, _, t1 = self.create_thread(title="waiting owner thread")
        _, _, t2 = self.create_thread(title="ready thread")
        _, _, t3 = self.create_thread(title="open thread")
        for thread_id, new_status in ((t1["id"], "waiting_owner"), (t2["id"], "ready")):
            status, _, updated = self.srv.json_request(
                "PATCH", f"/v1/threads/{thread_id}", token=self.srv.writer_token, body={"status": new_status}
            )
            self.assertEqual(status, 200)
            self.assertEqual(updated["status"], new_status)

        status, _, payload = self.srv.json_request(
            "GET", "/v1/threads?status=waiting_owner", token=self.srv.reader_token
        )
        self.assertEqual(status, 200)
        ids = [t["id"] for t in payload["threads"]]
        self.assertIn(t1["id"], ids)
        self.assertNotIn(t2["id"], ids)
        self.assertNotIn(t3["id"], ids)
        self.assertTrue(all(t["status"] == "waiting_owner" for t in payload["threads"]))
        self.assertEqual(payload["count"], len(payload["threads"]))

        status, _, payload = self.srv.json_request(
            "GET", "/v1/threads?status=nonsense", token=self.srv.reader_token
        )
        self.assertEqual(status, 400)
        status, _, payload = self.srv.json_request("GET", "/v1/threads?limit=0", token=self.srv.reader_token)
        self.assertEqual(status, 400)
        status, _, payload = self.srv.json_request("GET", "/v1/threads?limit=abc", token=self.srv.reader_token)
        self.assertEqual(status, 400)

        # limit is honoured
        status, _, payload = self.srv.json_request("GET", "/v1/threads?limit=1", token=self.srv.reader_token)
        self.assertEqual(status, 200)
        self.assertLessEqual(len(payload["threads"]), 1)

    def test_reopening_closed_thread_requires_admin_scope(self):
        status, _, thread = self.create_thread(title="close me")
        self.assertEqual(status, 201)
        status, _, updated = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body={"status": "closed"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["status"], "closed")

        # same-status PATCH is an idempotent no-op even for a writer
        status, _, updated = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body={"status": "closed"}
        )
        self.assertEqual(status, 200)

        status, _, payload = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body={"status": "open"}
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "forbidden")

        status, _, updated = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.admin_token, body={"status": "open"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["status"], "open")
        self.assertEqual(updated["created_by"], "writer-agent")

    def test_idempotency_key_duplicate_returns_existing_record_200(self):
        status, _, thread = self.create_thread(title="idempotency thread")
        self.assertEqual(status, 201)
        path = f"/v1/threads/{thread['id']}/messages"
        body = {"kind": "action_owner", "body": "확인 부탁드립니다", "idempotency_key": "check-key-1"}

        status, headers, first = self.srv.json_request("POST", path, token=self.srv.writer_token, body=body)
        self.assertEqual(status, 201)
        self.assertNotIn("idempotent-replayed", headers)

        status, headers, second = self.srv.json_request("POST", path, token=self.srv.writer_token, body=body)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("idempotent-replayed"), "true")
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["created_at"], first["created_at"])

        # Same key but different body still returns the original record.
        status, _, third = self.srv.json_request(
            "POST", path, token=self.srv.writer_token, body={"kind": "status", "body": "different", "idempotency_key": "check-key-1"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(third["id"], first["id"])
        self.assertEqual(third["body"], first["body"])

        # A different key creates a new message.
        status, _, fourth = self.srv.json_request(
            "POST", path, token=self.srv.writer_token, body={"kind": "status", "body": "second", "idempotency_key": "check-key-2"}
        )
        self.assertEqual(status, 201)
        self.assertNotEqual(fourth["id"], first["id"])

        status, _, detail = self.srv.json_request("GET", f"/v1/threads/{thread['id']}", token=self.srv.reader_token)
        self.assertEqual(len(detail["messages"]), 2)

        # Exactly one message.created event for the duplicated key.
        status, _, events = self.srv.json_request("GET", "/v1/events?since_id=0&limit=200", token=self.srv.reader_token)
        created = [e for e in events["events"] if e["type"] == "message.created" and e["thread_id"] == thread["id"]]
        self.assertEqual(len(created), 2)
        self.assertEqual(len({e["id"] for e in events["events"]}), len(events["events"]))

        # Invalid idempotency_key values are rejected.
        for bad_key in ("", "   ", "k" * 129, 12):
            status, _, payload = self.srv.json_request(
                "POST", path, token=self.srv.writer_token, body={"kind": "status", "body": "x", "idempotency_key": bad_key}
            )
            self.assertEqual(status, 400)


class EventCursorTests(ServerTestCase):
    def test_since_id_cursor_polling(self):
        status, _, thread = self.create_thread(title="cursor thread")
        self.assertEqual(status, 201)
        for i in range(4):
            status, _, _ = self.srv.json_request(
                "POST",
                f"/v1/threads/{thread['id']}/messages",
                token=self.srv.writer_token,
                body={"kind": "status", "body": f"cursor message {i}"},
            )
            self.assertEqual(status, 201)

        # Walk the whole log in pages of 2.
        seen: list[int] = []
        cursor = 0
        page_sizes: list[int] = []
        for _ in range(50):
            status, _, payload = self.srv.json_request(
                "GET", f"/v1/events?since_id={cursor}&limit=2", token=self.srv.reader_token
            )
            self.assertEqual(status, 200)
            self.assertEqual(set(payload.keys()), {"events", "next_since_id", "has_more"})
            events = payload["events"]
            page_sizes.append(len(events))
            for event in events:
                self.assertGreater(event["id"], cursor)
                seen.append(event["id"])
                cursor = event["id"]
            self.assertEqual(payload["next_since_id"], cursor)
            if not payload["has_more"]:
                break
        self.assertEqual(seen, sorted(set(seen)))
        self.assertEqual(len(seen), 5)  # thread.created + 4 messages
        self.assertEqual(page_sizes[0], 2)
        self.assertTrue(all(size <= 2 for size in page_sizes))

        # Polling with the last cursor returns nothing and keeps the cursor.
        status, _, payload = self.srv.json_request("GET", f"/v1/events?since_id={cursor}", token=self.srv.reader_token)
        self.assertEqual(payload["events"], [])
        self.assertEqual(payload["next_since_id"], cursor)
        self.assertFalse(payload["has_more"])

        # Event payload shape
        status, _, first_page = self.srv.json_request("GET", "/v1/events?since_id=0&limit=1", token=self.srv.reader_token)
        event = first_page["events"][0]
        self.assertEqual(event["type"], "thread.created")
        self.assertEqual(event["thread_id"], thread["id"])
        self.assertEqual(event["actor"], "writer-agent")
        self.assertIn("thread", event["data"])
        self.assertEqual(event["data"]["thread"]["id"], thread["id"])

        # thread_id filter
        _, _, other = self.create_thread(title="other thread")
        status, _, filtered = self.srv.json_request(
            "GET", f"/v1/events?since_id=0&thread_id={other['id']}", token=self.srv.reader_token
        )
        self.assertEqual(status, 200)
        self.assertTrue(filtered["events"])
        self.assertTrue(all(e["thread_id"] == other["id"] for e in filtered["events"]))

        # invalid cursor parameters
        for qs in ("since_id=-1", "since_id=abc", "limit=0", "limit=9999", "since_id=1.5"):
            with self.subTest(qs=qs):
                status, _, _ = self.srv.json_request("GET", f"/v1/events?{qs}", token=self.srv.reader_token)
                self.assertEqual(status, 400)

    def test_status_change_emits_event_with_from_and_to(self):
        status, _, thread = self.create_thread(title="status event thread")
        self.assertEqual(status, 201)
        status, _, _ = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body={"status": "waiting_owner"}
        )
        self.assertEqual(status, 200)
        # no-op status change does not emit an extra event
        status, _, _ = self.srv.json_request(
            "PATCH", f"/v1/threads/{thread['id']}", token=self.srv.writer_token, body={"status": "waiting_owner"}
        )
        self.assertEqual(status, 200)
        _, _, events = self.srv.json_request(
            "GET", f"/v1/events?since_id=0&thread_id={thread['id']}", token=self.srv.reader_token
        )
        changed = [e for e in events["events"] if e["type"] == "thread.status_changed"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["data"]["from"], "open")
        self.assertEqual(changed[0]["data"]["to"], "waiting_owner")
        self.assertEqual(changed[0]["data"]["thread"]["status"], "waiting_owner")


if __name__ == "__main__":
    unittest.main()
