"""SQLite (WAL) persistence for agent-bus.

Single file database: threads, messages, and a monotonically increasing event log.
Every mutation appends an event in the same transaction, which is what `/v1/events`
(cursor polling) and `/v1/stream` (SSE) read from.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone

from .errors import BusError

THREAD_STATUSES = ("open", "waiting_owner", "ready", "closed")
MESSAGE_KINDS = ("handoff", "action_owner", "status", "done", "blocked", "decision")
EVENT_TYPES = ("thread.created", "thread.status_changed", "message.created")

MAX_TITLE_LEN = 200
MAX_BODY_LEN = 32768
MAX_REF_LEN = 256
MAX_SOURCE_URL_LEN = 512
MAX_IDEMPOTENCY_KEY_LEN = 128

# PRAGMA user_version of the current table layout.
#   0  before versioning: messages without source_url, five message kinds
#   1  messages.source_url and the `decision` kind
SCHEMA_VERSION = 1

_THREADS_SQL = """
CREATE TABLE IF NOT EXISTS threads (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    repo TEXT,
    external_ref TEXT,
    status TEXT NOT NULL CHECK (status IN ('open', 'waiting_owner', 'ready', 'closed')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

_MESSAGES_SQL = """
CREATE TABLE {name} (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('handoff', 'action_owner', 'status', 'done', 'blocked', 'decision')),
    body TEXT NOT NULL,
    author TEXT NOT NULL,
    source_url TEXT CHECK (kind <> 'decision' OR source_url IS NOT NULL),
    idempotency_key TEXT,
    created_at TEXT NOT NULL
)
"""

_EVENTS_SQL = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    thread_id TEXT,
    actor TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""

_INDEX_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_idempotency"
    " ON messages(thread_id, idempotency_key) WHERE idempotency_key IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id)",
    "CREATE INDEX IF NOT EXISTS idx_events_thread ON events(thread_id, seq)",
)


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring the database to SCHEMA_VERSION. Must run inside one write transaction.

    SQLite cannot alter a CHECK constraint, so `messages` is rebuilt. rowid is copied
    because it defines the message order within a thread.
    """
    # Re-read under the write lock: another process may have migrated in the meantime.
    if _checked_version(conn) == SCHEMA_VERSION:
        return
    conn.execute(_THREADS_SQL)
    conn.execute(_EVENTS_SQL)
    old = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'messages'").fetchone()
    if old is None:
        conn.execute(_MESSAGES_SQL.format(name="messages"))
    else:
        columns = "id, thread_id, kind, body, author, idempotency_key, created_at"
        before = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        conn.execute(_MESSAGES_SQL.format(name="messages_new"))
        conn.execute(
            f"INSERT INTO messages_new (rowid, {columns}) SELECT rowid, {columns} FROM messages ORDER BY rowid"
        )
        after = conn.execute("SELECT COUNT(*) FROM messages_new").fetchone()[0]
        if after != before:
            raise RuntimeError(f"messages migration copied {after} of {before} rows")
        conn.execute("DROP TABLE messages")
        conn.execute("ALTER TABLE messages_new RENAME TO messages")
    for statement in _INDEX_SQL:
        conn.execute(statement)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _checked_version(conn: sqlite3.Connection) -> int:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError(f"database schema version {version} is newer than this server supports ({SCHEMA_VERSION})")
    return version


def utc_now() -> str:
    """UTC timestamp in ISO-8601 with millisecond precision and a trailing Z."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _thread_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "repo": row["repo"],
        "external_ref": row["external_ref"],
        "status": row["status"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _message_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "thread_id": row["thread_id"],
        "kind": row["kind"],
        "body": row["body"],
        "author": row["author"],
        "source_url": row["source_url"],
        "idempotency_key": row["idempotency_key"],
        "created_at": row["created_at"],
    }


def _event_from_row(row: sqlite3.Row) -> dict:
    return {
        "id": row["seq"],
        "type": row["type"],
        "thread_id": row["thread_id"],
        "actor": row["actor"],
        "created_at": row["created_at"],
        "data": json.loads(row["payload"]),
    }


class BusStore:
    """Repository over a single SQLite file in WAL mode."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        os.makedirs(parent, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            current = _checked_version(conn) == SCHEMA_VERSION
        finally:
            conn.close()
        if not current:
            self._write(_migrate)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _write(self, fn):
        """Run fn(conn) inside BEGIN IMMEDIATE, retrying briefly on lock contention."""
        last_err: sqlite3.OperationalError | None = None
        for attempt in range(6):
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                result = fn(conn)
                conn.execute("COMMIT")
                return result
            except sqlite3.OperationalError as exc:
                self._rollback(conn)
                text = str(exc).lower()
                if ("locked" in text or "busy" in text) and attempt < 5:
                    last_err = exc
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise
            except Exception:
                self._rollback(conn)
                raise
            finally:
                conn.close()
        assert last_err is not None
        raise last_err

    @staticmethod
    def _rollback(conn: sqlite3.Connection) -> None:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    def _read(self, fn):
        conn = self._connect()
        try:
            return fn(conn)
        finally:
            conn.close()

    def _insert_event(self, conn, event_type: str, thread_id: str | None, actor: str, data: dict, created_at: str) -> dict:
        cur = conn.execute(
            "INSERT INTO events (type, thread_id, actor, payload, created_at) VALUES (?, ?, ?, ?, ?)",
            (event_type, thread_id, actor, json.dumps(data, ensure_ascii=False, separators=(",", ":")), created_at),
        )
        return {
            "id": int(cur.lastrowid),
            "type": event_type,
            "thread_id": thread_id,
            "actor": actor,
            "created_at": created_at,
            "data": data,
        }

    # -- threads ----------------------------------------------------------- #

    def create_thread(self, *, title: str, repo: str | None, external_ref: str | None, actor: str) -> tuple[dict, dict]:
        now = utc_now()
        thread_id = "thr_" + secrets.token_hex(6)

        def op(conn: sqlite3.Connection):
            conn.execute(
                "INSERT INTO threads (id, title, repo, external_ref, status, created_by, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (thread_id, title, repo, external_ref, "open", actor, now, now),
            )
            thread = {
                "id": thread_id,
                "title": title,
                "repo": repo,
                "external_ref": external_ref,
                "status": "open",
                "created_by": actor,
                "created_at": now,
                "updated_at": now,
            }
            event = self._insert_event(conn, "thread.created", thread_id, actor, {"thread": thread}, now)
            return thread, event

        return self._write(op)

    def list_threads(self, *, status: str | None = None, limit: int = 50) -> list[dict]:
        def op(conn: sqlite3.Connection):
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM threads ORDER BY updated_at DESC, rowid DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM threads WHERE status = ? ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            return [_thread_from_row(r) for r in rows]

        return self._read(op)

    def get_thread(self, thread_id: str) -> tuple[dict, list[dict]]:
        def op(conn: sqlite3.Connection):
            row = conn.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)).fetchone()
            if row is None:
                raise BusError(404, "thread_not_found", f"thread {thread_id!r} was not found")
            rows = conn.execute(
                "SELECT * FROM messages WHERE thread_id = ? ORDER BY rowid ASC", (thread_id,)
            ).fetchall()
            return _thread_from_row(row), [_message_from_row(r) for r in rows]

        return self._read(op)

    def update_thread_status(self, thread_id: str, status: str, *, actor: str, allow_reopen: bool = False) -> tuple[dict, dict | None]:
        now = utc_now()

        def op(conn: sqlite3.Connection):
            row = conn.execute("SELECT * FROM threads WHERE id = ?", (thread_id,)).fetchone()
            if row is None:
                raise BusError(404, "thread_not_found", f"thread {thread_id!r} was not found")
            current = row["status"]
            if current == "closed" and status != "closed" and not allow_reopen:
                raise BusError(403, "forbidden", "admin scope is required to reopen a closed thread")
            if current == status:
                return _thread_from_row(row), None
            conn.execute("UPDATE threads SET status = ?, updated_at = ? WHERE id = ?", (status, now, thread_id))
            thread = _thread_from_row(row)
            thread["status"] = status
            thread["updated_at"] = now
            event = self._insert_event(
                conn,
                "thread.status_changed",
                thread_id,
                actor,
                {"thread": thread, "from": current, "to": status},
                now,
            )
            return thread, event

        return self._write(op)

    # -- messages ---------------------------------------------------------- #

    def add_message(self, thread_id: str, *, kind: str, body: str, idempotency_key: str | None, actor: str, source_url: str | None = None) -> tuple[dict, bool]:
        """Insert a message. Returns (message, created); created=False means an idempotent replay."""
        now = utc_now()

        def op(conn: sqlite3.Connection):
            exists = conn.execute("SELECT 1 FROM threads WHERE id = ?", (thread_id,)).fetchone()
            if exists is None:
                raise BusError(404, "thread_not_found", f"thread {thread_id!r} was not found")
            if idempotency_key is not None:
                existing = conn.execute(
                    "SELECT * FROM messages WHERE thread_id = ? AND idempotency_key = ?",
                    (thread_id, idempotency_key),
                ).fetchone()
                if existing is not None:
                    return _message_from_row(existing), False
            message_id = "msg_" + secrets.token_hex(6)
            conn.execute(
                "INSERT INTO messages (id, thread_id, kind, body, author, source_url, idempotency_key, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (message_id, thread_id, kind, body, actor, source_url, idempotency_key, now),
            )
            conn.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id))
            message = {
                "id": message_id,
                "thread_id": thread_id,
                "kind": kind,
                "body": body,
                "author": actor,
                "source_url": source_url,
                "idempotency_key": idempotency_key,
                "created_at": now,
            }
            self._insert_event(conn, "message.created", thread_id, actor, {"message": message}, now)
            return message, True

        return self._write(op)

    # -- events ------------------------------------------------------------ #

    def list_events(self, *, since_id: int = 0, limit: int = 50, thread_id: str | None = None) -> tuple[list[dict], int, bool]:
        """Return (events, next_since_id, has_more) for events with seq > since_id."""

        def op(conn: sqlite3.Connection):
            if thread_id is None:
                rows = conn.execute(
                    "SELECT * FROM events WHERE seq > ? ORDER BY seq ASC LIMIT ?", (since_id, limit + 1)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM events WHERE seq > ? AND thread_id = ? ORDER BY seq ASC LIMIT ?",
                    (since_id, thread_id, limit + 1),
                ).fetchall()
            has_more = len(rows) > limit
            events = [_event_from_row(r) for r in rows[:limit]]
            next_since = events[-1]["id"] if events else since_id
            return events, next_since, has_more

        return self._read(op)

    def events_after(self, since_id: int, *, limit: int = 200, thread_id: str | None = None) -> list[dict]:
        events, _, _ = self.list_events(since_id=since_id, limit=limit, thread_id=thread_id)
        return events
