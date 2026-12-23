from __future__ import annotations

import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from support import ROOT, TestServer

sys.path.insert(0, str(ROOT / "scripts"))
import rehearse_restore  # noqa: E402


class RehearseRestoreTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="agent-bus-rehearse-")
        self.addCleanup(tmp.cleanup)
        self.backup = Path(tmp.name) / "backup.sqlite3"
        server = TestServer()
        self.addCleanup(server.close)
        for title, messages in (("a", 2), ("b", 0)):
            status, _, thread = server.json_request(
                "POST", "/v1/threads", token=server.writer_token, body={"title": title}
            )
            self.assertEqual(status, 201)
            thread_id = thread.get("id") or thread["thread"]["id"]
            for number in range(messages):
                status, _, _ = server.json_request(
                    "POST",
                    f"/v1/threads/{thread_id}/messages",
                    token=server.writer_token,
                    body={"kind": "status", "body": f"m{number}"},
                )
                self.assertEqual(status, 201)
        with closing(sqlite3.connect(server.db_path)) as live, closing(sqlite3.connect(self.backup)) as copy:
            live.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")

    def run_cli(self, *argv: str) -> tuple[int, str]:
        output = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = rehearse_restore.main(list(argv))
        output.flush()
        return code, output.buffer.getvalue().decode("utf-8")

    def test_good_backup_passes_and_stays_unchanged(self) -> None:
        before = self.backup.read_bytes()
        code, output = self.run_cli(str(self.backup))
        self.assertEqual((code, output.strip()), (0, "OK threads=2 messages=2"))
        self.assertEqual(self.backup.read_bytes(), before)
        self.assertEqual([p.name for p in self.backup.parent.iterdir()], ["backup.sqlite3"])

    def test_orphan_message_fails(self) -> None:
        with closing(sqlite3.connect(self.backup)) as db:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("DELETE FROM threads WHERE id IN (SELECT thread_id FROM messages)")
            db.commit()
        code, output = self.run_cli(str(self.backup))
        self.assertEqual(code, 1)
        self.assertIn("외래 키 오류", output)

    def test_unreadable_files_return_two(self) -> None:
        self.backup.write_bytes(b"not a database" * 100)
        self.assertEqual(self.run_cli(str(self.backup))[0], 2)
        self.assertEqual(self.run_cli(str(self.backup.with_name("missing.sqlite3")))[0], 2)
        self.assertEqual(self.run_cli()[0], 2)


if __name__ == "__main__":
    unittest.main()
