#!/usr/bin/env python3
"""reviewer.py 단위·재현 테스트(표준 라이브러리 unittest만 사용).

실행:
  python3 test_reviewer.py -v
  python3 -m unittest -v test_reviewer
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import reviewer  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
SAMPLE_ISSUE = os.path.join(FIXTURES, "sample-issue-comment.json")
SAMPLE_PR = os.path.join(FIXTURES, "sample-pr-sync.json")
SAMPLE_SELF_LOOP = os.path.join(FIXTURES, "sample-self-loop.json")


class FakeResponse:
    def __init__(self, status: int, body: bytes = b"", headers: dict = None):
        self.status = status
        self._body = body
        self.headers = headers or {}

    def getcode(self) -> int:
        return self.status

    def read(self) -> bytes:
        return self._body


def ok_json(content: str = "검토 의견입니다.", model: str = "example/free-model:free") -> FakeResponse:
    body = {
        "id": "gen-test",
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }
    return FakeResponse(200, json.dumps(body, ensure_ascii=False).encode("utf-8"))


def load_fixture(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


class SignatureTests(unittest.TestCase):
    def test_valid_signature(self):
        body = b'{"hello": "world"}'
        secret = "test-webhook-secret"
        sig = reviewer.sign_payload(secret, body)
        self.assertTrue(sig.startswith("sha256="))
        self.assertTrue(reviewer.verify_signature(secret, body, sig))

    def test_invalid_signature(self):
        body = b'{"hello": "world"}'
        secret = "test-webhook-secret"
        sig = reviewer.sign_payload(secret, body)
        self.assertFalse(reviewer.verify_signature(secret, body + b" ", sig))
        self.assertFalse(reviewer.verify_signature(secret, body, "sha256=" + "0" * 64))
        self.assertFalse(reviewer.verify_signature(secret, body, None))
        self.assertFalse(reviewer.verify_signature(secret, body, ""))
        self.assertFalse(reviewer.verify_signature("", body, sig))
        self.assertFalse(reviewer.verify_signature(secret, body, "sha1=deadbeef"))

    def test_compare_digest_used_and_non_ascii_rejected(self):
        body = b"x"
        secret = "secret"
        self.assertFalse(reviewer.verify_signature(secret, body, "sha256=비ASCII"))
        original = reviewer.hmac.compare_digest
        calls = []
        reviewer.hmac.compare_digest = lambda a, b: calls.append(1) or original(a, b)
        try:
            reviewer.verify_signature(secret, body, reviewer.sign_payload(secret, body))
        finally:
            reviewer.hmac.compare_digest = original
        self.assertEqual(len(calls), 1)


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="reviewer-test-")
        self.store = reviewer.StateStore(os.path.join(self.tmp.name, "state.sqlite3"))
        self.debounce = reviewer.DebounceQueue(self.store, window_seconds=30.0)
        self.secret = "test-webhook-secret"
        self.reviewer = reviewer.Reviewer(
            store=self.store,
            debounce=self.debounce,
            client=None,
            poster=None,
            bot_login="openrouter-reviewer[bot]",
            secret=self.secret,
            dry_run=True,
        )
        self.payload = load_fixture(SAMPLE_ISSUE)
        self.body = json.dumps(self.payload, ensure_ascii=False).encode("utf-8")
        self.sig = reviewer.sign_payload(self.secret, self.body)

    def tearDown(self):
        self.tmp.cleanup()

    def test_signature_rejected_in_ingest(self):
        bad = self.reviewer.ingest(
            "issue_comment",
            self.payload,
            delivery_id="delivery-bad-sig",
            body_bytes=self.body,
            signature_header="sha256=" + "f" * 64,
        )
        self.assertEqual(bad.status, "ignored")
        self.assertEqual(bad.reason, "invalid_signature")
        self.assertEqual(bad.http_status, 401)
        self.assertEqual(self.debounce.pending_count(), 0)

    def test_valid_signature_queues(self):
        good = self.reviewer.ingest(
            "issue_comment",
            self.payload,
            delivery_id="delivery-valid-sig",
            body_bytes=self.body,
            signature_header=self.sig,
        )
        self.assertEqual(good.status, "queued")
        self.assertEqual(good.http_status, 202)
        self.assertEqual(self.debounce.pending_count(), 1)

    def test_delivery_dedup(self):
        first = self.reviewer.ingest(
            "issue_comment",
            self.payload,
            delivery_id="delivery-dup-1",
            body_bytes=self.body,
            signature_header=self.sig,
            now=1000.0,
        )
        self.assertEqual(first.status, "queued")
        second = self.reviewer.ingest(
            "issue_comment",
            self.payload,
            delivery_id="delivery-dup-1",
            body_bytes=self.body,
            signature_header=self.sig,
            now=1001.0,
        )
        self.assertEqual(second.status, "ignored")
        self.assertEqual(second.reason, "duplicate_delivery")
        self.assertEqual(second.http_status, 200)
        self.assertTrue(self.store.seen_delivery("delivery-dup-1"))
        self.assertEqual(self.debounce.pending_count(), 1)

    def test_self_loop_ignored_immediately(self):
        self_loop_payload = load_fixture(SAMPLE_SELF_LOOP)
        body = json.dumps(self_loop_payload, ensure_ascii=False).encode("utf-8")
        result = self.reviewer.ingest(
            "issue_comment",
            self_loop_payload,
            delivery_id="delivery-self-loop",
            body_bytes=body,
            signature_header=reviewer.sign_payload(self.secret, body),
        )
        self.assertEqual(result.status, "ignored")
        self.assertEqual(result.reason, "self_loop")
        self.assertEqual(result.http_status, 200)
        self.assertEqual(self.debounce.pending_count(), 0)

    def test_unsupported_event_ignored(self):
        result = self.reviewer.ingest(
            "ping",
            {"zen": "keep it simple"},
            delivery_id="delivery-ping",
            body_bytes=b"{}",
            signature_header=reviewer.sign_payload(self.secret, b"{}"),
        )
        self.assertEqual(result.status, "ignored")
        self.assertEqual(result.reason, "unsupported_event")


class DebounceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="reviewer-debounce-")
        self.store = reviewer.StateStore(os.path.join(self.tmp.name, "state.sqlite3"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_window_is_30_seconds(self):
        self.assertEqual(reviewer.DEBOUNCE_SECONDS, 30.0)
        queue = reviewer.DebounceQueue(self.store)
        self.assertEqual(queue.window_seconds, 30.0)

    def test_thirty_second_window_merges_to_last_event(self):
        queue = reviewer.DebounceQueue(self.store, window_seconds=30.0)
        payload = load_fixture(SAMPLE_PR)
        key = "example-org/example-repo#34:" + payload["pull_request"]["head"]["sha"]
        first = dict(payload, action="opened")
        second = dict(payload, action="synchronize")
        third = dict(payload, action="edited")
        queue.enqueue(key, "pull_request", "d1", first, now=0.0)
        queue.enqueue(key, "pull_request", "d2", second, now=10.0)
        queue.enqueue(key, "pull_request", "d3", third, now=20.0)
        self.assertEqual(queue.pending_count(), 1)
        self.assertEqual(queue.pop_due(now=49.9), [])
        due = queue.pop_due(now=50.0)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0].delivery_id, "d3")
        self.assertEqual(due[0].payload["action"], "edited")
        self.assertEqual(queue.pending_count(), 0)

    def test_shortened_window_and_different_keys(self):
        queue = reviewer.DebounceQueue(self.store, window_seconds=0.2)
        payload = load_fixture(SAMPLE_PR)
        key_a = "example-org/example-repo#34:aaaa"
        key_b = "example-org/example-repo#34:bbbb"
        queue.enqueue(key_a, "pull_request", "a1", dict(payload, action="opened"), now=100.0)
        queue.enqueue(key_a, "pull_request", "a2", dict(payload, action="synchronize"), now=100.05)
        queue.enqueue(key_b, "pull_request", "b1", dict(payload, action="synchronize"), now=100.1)
        self.assertEqual(queue.pop_due(now=100.24), [])  # key_a 는 100.25, key_b 는 100.30 에 만기
        due = queue.pop_due(now=100.25)
        self.assertEqual([event.delivery_id for event in due], ["a2"])
        self.assertEqual(due[0].payload["action"], "synchronize")
        self.assertEqual(queue.pop_due(now=100.30)[0].delivery_id, "b1")

    def test_debounce_key_includes_repo_number_head_oid(self):
        pr_payload = load_fixture(SAMPLE_PR)
        self.assertEqual(
            reviewer.debounce_key("pull_request", pr_payload),
            "example-org/example-repo#34:1111111111111111111111111111111111111111",
        )
        issue_payload = load_fixture(SAMPLE_ISSUE)
        self.assertEqual(
            reviewer.debounce_key("issue_comment", issue_payload),
            "example-org/example-repo#12:nohead",
        )


class SelfLoopTests(unittest.TestCase):
    def test_fixture_self_loop_detected(self):
        payload = load_fixture(SAMPLE_SELF_LOOP)
        self.assertTrue(reviewer.is_self_loop("issue_comment", payload))

    def test_normal_comment_not_self_loop(self):
        payload = load_fixture(SAMPLE_ISSUE)
        self.assertFalse(reviewer.is_self_loop("issue_comment", payload, "openrouter-reviewer[bot]"))

    def test_agent_header_on_first_line_is_self_loop(self):
        payload = {
            "action": "created",
            "issue": {"number": 1},
            "comment": {"body": "  agent: OpenRouter\n\n본문"},
            "sender": {"login": "someone", "type": "User"},
        }
        self.assertTrue(reviewer.is_self_loop("issue_comment", payload))

    def test_agent_header_not_on_first_line_is_not_self_loop(self):
        payload = {
            "action": "created",
            "issue": {"number": 1},
            "comment": {"body": "안내\nagent: openrouter"},
            "sender": {"login": "someone", "type": "User"},
        }
        self.assertFalse(reviewer.is_self_loop("issue_comment", payload))

    def test_bot_sender_matching_bot_login_is_self_loop(self):
        payload = {
            "action": "created",
            "issue": {"number": 1},
            "comment": {"body": "일반 봇 코멘트"},
            "sender": {"login": "openrouter-reviewer[bot]", "type": "Bot"},
        }
        self.assertTrue(reviewer.is_self_loop("issue_comment", payload, "openrouter-reviewer[bot]"))
        self.assertFalse(reviewer.is_self_loop("issue_comment", payload, "other-bot[bot]"))

    def test_review_body_first_line_detected(self):
        payload = {
            "action": "submitted",
            "pull_request": {"number": 3},
            "review": {"body": "agent: openrouter\n\n리뷰"},
            "sender": {"login": "openrouter-reviewer[bot]", "type": "Bot"},
        }
        self.assertTrue(reviewer.is_self_loop("pull_request_review", payload))


class OpenRouterClientTests(unittest.TestCase):
    def test_model_field_parsed_and_comment_formatted(self):
        seen = {}

        def fake_opener(req, timeout=None):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["payload"] = json.loads(req.data.decode("utf-8"))
            return ok_json("검토 의견입니다.", "nvidia/nemotron-3.5-super-vl:free")

        client = reviewer.OpenRouterClient(
            api_key="test-dummy-key",
            url="https://openrouter.example/api/v1/chat/completions",
            opener=fake_opener,
        )
        result = client.review([{"role": "user", "content": "hi"}])
        self.assertEqual(result.model, "nvidia/nemotron-3.5-super-vl:free")
        self.assertEqual(result.content, "검토 의견입니다.")
        self.assertEqual(seen["url"], "https://openrouter.example/api/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer test-dummy-key")
        self.assertEqual(seen["payload"]["model"], "openrouter/free")

        comment = reviewer.format_comment(result.content, result.model)
        self.assertTrue(comment.startswith("agent: openrouter\n\n"))
        self.assertIn("검토 의견입니다.", comment)
        self.assertIn("nvidia/nemotron-3.5-super-vl:free", comment)
        self.assertIn("openrouter/free", comment)
        self.assertEqual(comment.count("agent: openrouter"), 1)

    def test_missing_model_falls_back_to_unknown(self):
        def fake_opener(req, timeout=None):
            body = {"choices": [{"message": {"content": "본문"}}]}
            return FakeResponse(200, json.dumps(body).encode("utf-8"))

        client = reviewer.OpenRouterClient(api_key="test-dummy-key", opener=fake_opener)
        result = client.review([{"role": "user", "content": "hi"}])
        self.assertEqual(result.model, "unknown")
        comment = reviewer.format_comment(result.content, result.model)
        self.assertIn("model: `unknown`", comment)

    def test_existing_agent_header_is_not_duplicated(self):
        comment = reviewer.format_comment("agent: openrouter\n\n본문입니다.", "example/model:free")
        self.assertEqual(comment.count("agent: openrouter"), 1)
        self.assertIn("\n\n본문입니다.\n\n---", comment)

    def test_429_honors_retry_after_then_succeeds(self):
        responses = [
            FakeResponse(429, b'{"error":{"code":429,"message":"Rate limit exceeded"}}', {"Retry-After": "0.02"}),
            ok_json("재시도 후 성공", "example/model:free"),
        ]
        calls = []
        sleeps = []

        def fake_opener(req, timeout=None):
            calls.append(1)
            return responses[len(calls) - 1]

        client = reviewer.OpenRouterClient(
            api_key="test-dummy-key",
            opener=fake_opener,
            sleep_fn=sleeps.append,
            max_retries=3,
        )
        result = client.review([{"role": "user", "content": "hi"}])
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [0.02])
        self.assertEqual(result.model, "example/model:free")

    def test_429_without_retry_after_uses_backoff(self):
        responses = [
            FakeResponse(429, b"{}"),
            ok_json("ok", "example/model:free"),
        ]
        calls = []
        sleeps = []

        def fake_opener(req, timeout=None):
            calls.append(1)
            return responses[len(calls) - 1]

        client = reviewer.OpenRouterClient(
            api_key="test-dummy-key",
            opener=fake_opener,
            sleep_fn=sleeps.append,
            base_backoff=1.0,
            max_retries=2,
        )
        client.review([{"role": "user", "content": "hi"}])
        self.assertEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[0], 1.0)
        self.assertLessEqual(sleeps[0], 1.25)

    def test_parse_retry_after_seconds_and_http_date(self):
        self.assertEqual(reviewer.parse_retry_after("7"), 7.0)
        self.assertIsNone(reviewer.parse_retry_after(None))
        self.assertIsNone(reviewer.parse_retry_after("not-a-date"))
        http_date = "Wed, 21 Oct 2015 07:28:00 GMT"
        self.assertEqual(reviewer.parse_retry_after(http_date), 0.0)

    def test_error_body_redacts_api_key(self):
        secret = "sk-or-v1-this-is-a-dummy-test-key"

        def fake_opener(req, timeout=None):
            body = json.dumps({"error": {"message": f"bad key {secret}"}}).encode("utf-8")
            return FakeResponse(401, body)

        client = reviewer.OpenRouterClient(api_key=secret, opener=fake_opener, max_retries=0)
        with self.assertRaises(reviewer.OpenRouterError) as ctx:
            client.review([{"role": "user", "content": "hi"}])
        self.assertNotIn(secret, str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))

    def test_fetch_key_limits(self):
        body = {
            "data": {
                "label": "test-key",
                "is_free_tier": True,
                "free_model_daily_requests": {"used": 3, "limit": 50, "remaining": 47},
                "usage_daily": 0,
            }
        }

        def fake_opener(req, timeout=None):
            return FakeResponse(200, json.dumps(body).encode("utf-8"))

        info = reviewer.fetch_key_limits("test-dummy-key", opener=fake_opener)
        self.assertEqual(info["is_free_tier"], True)
        self.assertEqual(info["free_model_daily_requests"]["limit"], 50)
        self.assertEqual(info["free_model_daily_requests"]["remaining"], 47)
        self.assertNotIn("test-dummy-key", json.dumps(info))


class ReplayCliTests(unittest.TestCase):
    """로컬 mock OpenRouter 서버로 `--replay --dry-run` 종단 재현을 확인한다."""

    @classmethod
    def setUpClass(cls):
        cls.requests = []

        class MockOpenRouter(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                cls.requests.append(
                    {
                        "path": self.path,
                        "authorization": self.headers.get("Authorization"),
                        "payload": json.loads(raw.decode("utf-8")),
                    }
                )
                body = {
                    "id": "gen-mock",
                    "model": "mock-vendor/mock-free-model:free",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "문서의 설치 명령을 실제 패키지 이름으로 고치는 것을 제안합니다.",
                            }
                        }
                    ],
                }
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockOpenRouter)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        type(self).requests.clear()

    def run_cli(self, args, extra_env=None):
        env = dict(os.environ)
        env["OPENROUTER_API_KEY"] = "test-dummy-key-not-real"
        env["OPENROUTER_API_URL"] = f"http://127.0.0.1:{self.port}/api/v1/chat/completions"
        env.pop("GITHUB_WEBHOOK_SECRET", None)
        env.pop("GITHUB_TOKEN", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, os.path.join(HERE, "reviewer.py")] + args,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    def test_replay_dry_run_issue_comment(self):
        proc = self.run_cli(["--replay", SAMPLE_ISSUE, "--dry-run"])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("agent: openrouter", proc.stdout)
        self.assertIn("mock-vendor/mock-free-model:free", proc.stdout)
        self.assertIn("dry_run: true", proc.stdout)
        self.assertNotIn("test-dummy-key-not-real", proc.stdout + proc.stderr)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0]["payload"]["model"], "openrouter/free")
        self.assertEqual(self.requests[0]["authorization"], "Bearer test-dummy-key-not-real")

    def test_replay_dry_run_pr_sync(self):
        proc = self.run_cli(["--replay", SAMPLE_PR, "--dry-run"])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("event: pull_request", proc.stdout)
        self.assertIn("agent: openrouter", proc.stdout)
        self.assertEqual(len(self.requests), 1)

    def test_replay_self_loop_makes_no_model_call(self):
        proc = self.run_cli(["--replay", SAMPLE_SELF_LOOP, "--dry-run"])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("ignored: self_loop", proc.stdout)
        self.assertEqual(len(self.requests), 0)

    def test_replay_signature_check(self):
        with open(SAMPLE_ISSUE, "rb") as handle:
            raw = handle.read()
        secret = "test-webhook-secret"
        good = self.run_cli(
            ["--replay", SAMPLE_ISSUE, "--dry-run", "--signature", reviewer.sign_payload(secret, raw)],
            {"GITHUB_WEBHOOK_SECRET": secret},
        )
        self.assertEqual(good.returncode, 0, msg=good.stderr)
        self.assertEqual(len(self.requests), 1)
        bad = self.run_cli(
            ["--replay", SAMPLE_ISSUE, "--dry-run", "--signature", "sha256=" + "0" * 64],
            {"GITHUB_WEBHOOK_SECRET": secret},
        )
        self.assertEqual(bad.returncode, 0, msg=bad.stderr)
        self.assertIn("ignored: invalid_signature", bad.stdout)
        self.assertEqual(len(self.requests), 1)

    def test_replay_without_api_key_fails_cleanly(self):
        proc = self.run_cli(["--replay", SAMPLE_ISSUE, "--dry-run"], {"OPENROUTER_API_KEY": ""})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("OPENROUTER_API_KEY", proc.stderr)


class HttpHandlerTests(unittest.TestCase):
    """HTTP 핸들러의 상태 코드와 JSON 응답을 확인한다(모델 호출 없음)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="reviewer-http-")
        store = reviewer.StateStore(os.path.join(self.tmp.name, "state.sqlite3"))
        self.secret = "test-webhook-secret"
        self.reviewer = reviewer.Reviewer(
            store=store,
            debounce=reviewer.DebounceQueue(store, window_seconds=30.0),
            client=None,
            poster=None,
            bot_login="openrouter-reviewer[bot]",
            secret=self.secret,
            dry_run=True,
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), reviewer.make_handler(self.reviewer))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def post_webhook(self, payload, event="issue_comment", delivery="delivery-http-1", signature=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if signature is None:
            signature = reviewer.sign_payload(self.secret, body)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/webhook",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": event,
                "X-GitHub-Delivery": delivery,
                "X-Hub-Signature-256": signature,
            },
            method="POST",
        )
        try:
            resp = urllib.request.urlopen(req, timeout=5)
            return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_healthz(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(resp.read().decode("utf-8"))["status"], "ok")

    def test_bad_signature_401(self):
        status, data = self.post_webhook(load_fixture(SAMPLE_ISSUE), signature="sha256=" + "0" * 64)
        self.assertEqual(status, 401)
        self.assertEqual(data["reason"], "invalid_signature")

    def test_valid_then_duplicate_delivery(self):
        payload = load_fixture(SAMPLE_ISSUE)
        status, data = self.post_webhook(payload, delivery="delivery-http-dup")
        self.assertEqual(status, 202)
        self.assertEqual(data["status"], "queued")
        status, data = self.post_webhook(payload, delivery="delivery-http-dup")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ignored")
        self.assertEqual(data["reason"], "duplicate_delivery")

    def test_self_loop_200_ignored(self):
        status, data = self.post_webhook(load_fixture(SAMPLE_SELF_LOOP), delivery="delivery-http-loop")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ignored")
        self.assertEqual(data["reason"], "self_loop")


if __name__ == "__main__":
    unittest.main(verbosity=2)
