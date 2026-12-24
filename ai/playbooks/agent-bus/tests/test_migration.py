"""Schema migration tests (PRAGMA user_version) on databases built with the pre-versioning layout."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

from support import ROOT  # noqa: F401 - puts the app package on sys.path
from app import db

# Verbatim layout of app/db.py before user_version was introduced (main 3649add).
OLD_SCHEMA = """
CREATE TABLE threads (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, repo TEXT, external_ref TEXT,
    status TEXT NOT NULL CHECK (status IN ('open', 'waiting_owner', 'ready', 'closed')),
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('handoff', 'action_owner', 'status', 'done', 'blocked')),
    body TEXT NOT NULL, author TEXT NOT NULL, idempotency_key TEXT, created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_messages_idempotency ON messages(thread_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX idx_messages_thread ON messages(thread_id);
CREATE TABLE events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, thread_id TEXT,
    actor TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX idx_events_thread ON events(thread_id, seq);
"""
OLD_COLUMNS = "rowid, id, thread_id, kind, body, author, idempotency_key, created_at"
T = "2026-12-23T00:00:00.000Z"
THREAD = "thr_000000000001"


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="test-bus-migration-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "test-old.sqlite3")
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(OLD_SCHEMA)
            conn.execute("INSERT INTO threads VALUES (?, 't', NULL, NULL, 'open', 'a', ?, ?)", (THREAD, T, T))
            # Descending ids and a rowid gap: order must come from rowid, not from the primary key.
            for n in range(20):
                conn.execute(
                    f"INSERT INTO messages ({OLD_COLUMNS}) VALUES (?, ?, ?, 'status', ?, 'a', ?, ?)",
                    (n * 3 + 1, f"msg_{99 - n:012x}", THREAD, f"본문 {n}", f"k{n}" if n % 2 else None, T),
                )
                conn.execute(
                    "INSERT INTO events (type, thread_id, actor, payload, created_at)"
                    " VALUES ('message.created', ?, 'a', '{}', ?)",
                    (THREAD, T),
                )
            conn.commit()

    def query(self, sql: str) -> list:
        with closing(sqlite3.connect(self.path)) as conn:
            return conn.execute(sql).fetchall()

    def snapshot(self) -> tuple:
        with closing(sqlite3.connect(self.path)) as conn:
            return (
                list(conn.iterdump()),
                conn.execute("SELECT rowid, id FROM messages ORDER BY rowid").fetchall(),
                conn.execute("PRAGMA user_version").fetchone(),
                conn.execute("PRAGMA schema_version").fetchone(),
            )

    def test_old_database_keeps_every_row_and_accepts_decisions(self):
        messages = self.query(f"SELECT {OLD_COLUMNS} FROM messages ORDER BY rowid")
        events = self.query("SELECT * FROM events ORDER BY seq")
        self.assertEqual((len(messages), len(events)), (20, 20))

        store = db.BusStore(self.path)

        self.assertEqual(self.query("PRAGMA user_version"), [(db.SCHEMA_VERSION,)])
        self.assertEqual(self.query(f"SELECT {OLD_COLUMNS} FROM messages ORDER BY rowid"), messages)
        self.assertEqual(self.query("SELECT * FROM events ORDER BY seq"), events)
        self.assertEqual(self.query("SELECT COUNT(*) FROM messages WHERE source_url IS NOT NULL"), [(0,)])
        self.assertEqual(self.query("PRAGMA foreign_key_check"), [])
        self.assertEqual(self.query("PRAGMA integrity_check"), [("ok",)])
        self.assertEqual([m["body"] for m in store.get_thread(THREAD)[1]], [f"본문 {n}" for n in range(20)])

        replay, created = store.add_message(THREAD, kind="status", body="x", idempotency_key="k1", actor="a")
        self.assertEqual((created, replay["body"]), (False, "본문 1"))
        message, created = store.add_message(
            THREAD, kind="decision", body="d", source_url="https://example.com/1", idempotency_key=None, actor="a"
        )
        self.assertTrue(created)
        self.assertEqual(store.get_thread(THREAD)[1][-1], message)

    def test_migrated_layout_equals_a_fresh_one(self):
        db.BusStore(self.path)
        fresh = os.path.join(self.tmp.name, "test-fresh.sqlite3")
        db.BusStore(fresh)
        for table in ("threads", "messages", "events"):
            for pragma in ("table_info", "foreign_key_list"):
                with self.subTest(table=table, pragma=pragma), closing(sqlite3.connect(fresh)) as conn:
                    sql = f"PRAGMA {pragma}({table})"
                    self.assertEqual(self.query(sql), conn.execute(sql).fetchall())
        names = "SELECT type, name FROM sqlite_master ORDER BY type, name"
        with closing(sqlite3.connect(fresh)) as conn:
            self.assertEqual(self.query(names), conn.execute(names).fetchall())

    def test_second_run_is_a_noop(self):
        db.BusStore(self.path)
        before = self.snapshot()
        with mock.patch.object(db, "_migrate", side_effect=AssertionError("must not run")):
            db.BusStore(self.path)
        self.assertEqual(self.snapshot(), before)

    def test_failure_rolls_back_and_a_retry_succeeds(self):
        before = self.snapshot()
        # The failing statement runs after the old table was already dropped and replaced.
        broken = db._INDEX_SQL + ("CREATE INDEX test_broken ON no_such_table(x)",)
        with mock.patch.object(db, "_INDEX_SQL", broken):
            with self.assertRaises(sqlite3.OperationalError):
                db.BusStore(self.path)
        self.assertEqual(self.snapshot(), before)
        db.BusStore(self.path)
        self.assertEqual(self.query("SELECT COUNT(*) FROM messages"), [(20,)])

    def test_newer_database_is_refused_unchanged(self):
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, "newer"):
            db.BusStore(self.path)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
