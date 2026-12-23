"""Tests for client/bus_cli.py against a live ephemeral server."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from support import ROOT, TestServer

CLI = str(ROOT / "client" / "bus_cli.py")


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = TestServer(keepalive=0.4, poll=0.02)

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def run_cli(self, *args, token=None, env_extra=None, stdin_text=None):
        env = dict(os.environ)
        env["BUS_URL"] = self.srv.base_url
        env.pop("BUS_TOKEN", None)
        if token is not None:
            env["BUS_TOKEN"] = token
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, CLI, *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    def test_full_cli_flow(self):
        # create-thread (token via BUS_TOKEN env)
        proc = self.run_cli("create-thread", "--title", "CLI 스레드", "--repo", "example-org/TIL", "--external-ref", "cli#1", token=self.srv.writer_token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        thread = json.loads(proc.stdout)
        thread_id = thread["id"]
        self.assertTrue(thread_id.startswith("thr_"))
        self.assertEqual(thread["created_by"], "writer-agent")
        self.assertEqual(thread["repo"], "example-org/TIL")

        # post (body from stdin via '-')
        proc = self.run_cli(
            "post", thread_id, "--kind", "handoff", "--body", "-", "--idempotency-key", "cli-key-1",
            token=self.srv.writer_token, stdin_text="표준입력 본문\n",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        message = json.loads(proc.stdout)
        self.assertEqual(message["body"], "표준입력 본문\n")
        self.assertEqual(message["kind"], "handoff")
        self.assertEqual(message["idempotency_key"], "cli-key-1")

        # same idempotency key -> exit 0, same message id (HTTP 200 replay)
        proc = self.run_cli(
            "post", thread_id, "--kind", "handoff", "--body", "다른 본문", "--idempotency-key", "cli-key-1",
            token=self.srv.writer_token,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["id"], message["id"])

        # set-status -> waiting_owner
        proc = self.run_cli("set-status", thread_id, "waiting_owner", token=self.srv.writer_token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "waiting_owner")

        # list --status waiting_owner includes the thread
        proc = self.run_cli("list", "--status", "waiting_owner", token=self.srv.reader_token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        listing = json.loads(proc.stdout)
        self.assertIn(thread_id, [t["id"] for t in listing["threads"]])

        # poll --since-id 0 returns the thread's events in order
        proc = self.run_cli("poll", "--since-id", "0", "--limit", "100", "--thread-id", thread_id, token=self.srv.reader_token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        polled = json.loads(proc.stdout)
        self.assertEqual({e["type"] for e in polled["events"]}, {"thread.created", "message.created", "thread.status_changed"})
        ids = [e["id"] for e in polled["events"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(polled["next_since_id"], ids[-1])

        # poll --ndjson prints one JSON object per line
        proc = self.run_cli("poll", "--since-id", "0", "--limit", "100", "--thread-id", thread_id, "--ndjson", token=self.srv.reader_token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual([e["id"] for e in lines], ids)

        # stream --since-id <first event> --max-events 1 --json
        first_id = ids[0]
        proc = self.run_cli(
            "stream", "--since-id", str(first_id), "--max-events", "1", "--json",
            token=self.srv.reader_token,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        streamed = json.loads(proc.stdout.strip().splitlines()[0])
        self.assertEqual(streamed["id"], ids[1])
        self.assertEqual(streamed["thread_id"], thread_id)

        # stream human-readable line
        proc = self.run_cli("stream", "--since-id", str(first_id), "--max-events", "1", token=self.srv.reader_token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"[{ids[1]}]", proc.stdout)

    def test_token_from_stdin(self):
        proc = self.run_cli(
            "--token", "-", "list", "--limit", "1", stdin_text=self.srv.reader_token + "\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIn("threads", payload)

    def test_errors_exit_nonzero_with_message(self):
        # missing token -> exit 2 (usage error)
        proc = self.run_cli("list")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("token", proc.stderr.lower())

        # bad token -> HTTP 401 from server
        proc = self.run_cli("list", token="not-a-valid-token")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("401", proc.stderr)

        # read-only token cannot create -> 403
        proc = self.run_cli("create-thread", "--title", "nope", token=self.srv.reader_token)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("403", proc.stderr)

        # invalid kind is rejected by argparse (exit 2)
        proc = self.run_cli("post", "thr_000000000000", "--kind", "bogus", "--body", "x", token=self.srv.writer_token)
        self.assertEqual(proc.returncode, 2)

        # unknown thread -> 404
        proc = self.run_cli("set-status", "thr_000000000000", "ready", token=self.srv.writer_token)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("404", proc.stderr)

        # wrong base URL -> connection error
        proc = self.run_cli("--url", "http://127.0.0.1:1", "list", token=self.srv.reader_token)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("connection error", proc.stderr)


if __name__ == "__main__":
    unittest.main()
