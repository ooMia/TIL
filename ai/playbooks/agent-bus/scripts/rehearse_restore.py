#!/usr/bin/env python3
"""백업 파일로 실제 서버를 띄워 복구할 수 있는지 확인한다. 운영 DB와 원본 백업은 바꾸지 않는다.

사용: python3 scripts/rehearse_restore.py BACKUP.sqlite3
확인: quick_check, 외래 키, 스레드별 메시지 수, healthz 200, 무인증 401, 새 스레드 쓰기 201, 원본 해시 불변
종료 코드: 0 통과, 1 확인 실패, 2 사용법 오류 또는 읽을 수 없는 파일
"""
from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.auth import Authenticator, hash_token  # noqa: E402
from app.db import BusStore  # noqa: E402
from app.server import BusServer, ServerConfig  # noqa: E402


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect(path: Path) -> tuple[dict[str, int], list[str]]:
    """(스레드별 메시지 수, 문제 목록). immutable 로 열어 -wal·-shm 파일도 만들지 않는다."""
    problems: list[str] = []
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        check = db.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            problems.append(f"quick_check: {check}")
        broken = len(db.execute("PRAGMA foreign_key_check").fetchall())
        if broken:
            problems.append(f"외래 키 오류 {broken}건")
        counts = {row[0]: 0 for row in db.execute("SELECT id FROM threads")}
        counts.update(db.execute("SELECT thread_id, COUNT(*) FROM messages GROUP BY thread_id").fetchall())
    return counts, problems


def request(port: int, method: str, path: str, token: str | None = None, body: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def rehearse(backup: Path) -> tuple[dict[str, int], list[str]]:
    before = sha256(backup)
    counts, problems = inspect(backup)
    if problems:
        return counts, problems
    with tempfile.TemporaryDirectory(prefix="agent-bus-restore-") as folder:
        copy = str(Path(folder) / "bus.sqlite3")
        shutil.copyfile(backup, copy)
        token = secrets.token_urlsafe(24)  # 이 실행에서만 쓰고 출력하지 않는다.
        auth = Authenticator(
            entries={"rehearsal": {"sha256": hash_token(token), "scopes": ["read", "write", "admin"]}}
        )
        config = ServerConfig(db_path=copy, host="127.0.0.1", port=0)
        server = BusServer(("127.0.0.1", 0), BusStore(copy), auth, config)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            for name, want, got in (
                ("healthz", 200, request(port, "GET", "/healthz")[0]),
                ("무인증 읽기", 401, request(port, "GET", "/v1/threads")[0]),
                ("쓰기", 201, request(port, "POST", "/v1/threads", token, {"title": "restore rehearsal"})[0]),
            ):
                if got != want:
                    problems.append(f"{name}: 기대 {want}, 실제 {got}")
            for thread_id, want in counts.items():
                status, raw = request(port, "GET", f"/v1/threads/{thread_id}", token)
                got = len(json.loads(raw).get("messages", [])) if status == 200 else None
                if got != want:
                    problems.append(f"스레드 {thread_id}: 메시지 기대 {want}, 실제 {got} (HTTP {status})")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    if sha256(backup) != before:
        problems.append("원본 백업 파일이 바뀌었다")
    return counts, problems


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if len(argv) != 1:
        print("사용법: rehearse_restore.py BACKUP.sqlite3", file=sys.stderr)
        return 2
    try:
        counts, problems = rehearse(Path(argv[0]))
    except (OSError, sqlite3.DatabaseError) as exc:
        print(f"백업을 읽을 수 없다: {exc}", file=sys.stderr)
        return 2
    for problem in problems:
        print(f"실패: {problem}", file=sys.stderr)
    print(f"{'FAIL' if problems else 'OK'} threads={len(counts)} messages={sum(counts.values())}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
