# -*- coding: utf-8 -*-
"""T4 오프라인 계약 테스트 공용 하네스.

원칙(설계 정본 `drafts/track4-offline-contract-tests.md` §4·§8, D-T4-3·D-T4-4):
- facade 는 블랙박스 서브프로세스로 실행하고 종료 코드·출력만 단언한다.
- 대역 주입은 프로세스 밖 경계(CLI 인자·env·PATH shim·loopback HTTP·임시 폴더)로 한다.
- 네트워크: HTTP(S)_PROXY/ALL_PROXY 를 닫힌 loopback 포트(127.0.0.1:9)로 돌리고
  NO_PROXY=127.0.0.1,localhost,::1 로 loopback 만 허용한다. 자식 Python 프로세스에는
  guard/sitecustomize.py 감사 훅이 함께 걸려 비-loopback socket.connect/getaddrinfo 를
  차단하고 `T4_EGRESS_LOG` 에 기록한다.
- PATH 앞단 shim 디렉터리의 shim 은 호출을 `T4_CALL_LOG` 에 기록한다(실제 원격 명령 대체).
- 모든 테스트는 끝날 때 egress 로그가 비어 있음을 확인한다(테스트가 스스로 만든 loopback 외
  통신 0건).

이 하네스는 POSIX(Linux·macOS)를 전제로 한다. Windows 에서의 실행은 확인 안 함이다.
"""
from __future__ import annotations

import contextlib
import hashlib
import http.server
import ipaddress
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
import array
import random
from pathlib import Path

CONTRACTS_DIR = Path(__file__).resolve().parent
GUARD_DIR = CONTRACTS_DIR / "guard"
AI_DIR = CONTRACTS_DIR.parents[1]
REPO_ROOT = AI_DIR.parent
PLAYBOOKS = AI_DIR / "playbooks"

PYTHON = sys.executable
BASH = shutil.which("bash") or "bash"

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
NO_PROXY_VALUE = "127.0.0.1,localhost,::1"
CLOSED_PORT_PROXY = "http://127.0.0.1:9"

# 호스트 env 에서 지워 샌드박스가 오염되지 않게 하는 변수 접두사
_SCRUB_PREFIXES = (
    "BUS_",
    "ROUTER_",
    "GEMINI_",
    "OPENROUTER_",
    "GITHUB_",
    "GCP_",
    "CF_",
    "REVIEWER_",
    "MCP_",
    "CANVAS_",
    "T4_",
    "HTTP_",
    "HTTPS_",
    "ALL_",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


def canary(label: str = "T4") -> str:
    """비밀값 대역 표식. 어디에도 그대로 나오면 안 된다."""
    import secrets

    return "NOT_A_SECRET_%s_%s" % (label.replace("-", "_"), secrets.token_hex(8))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot_tree(path: Path) -> dict:
    """폴더(또는 파일)의 상대 경로 → sha256 사전. 부작용 0 검사에 쓴다."""
    path = Path(path)
    if path.is_file():
        return {path.name: sha256_file(path)}
    out = {}
    if not path.exists():
        return out
    for item in sorted(path.rglob("*")):
        if item.is_file() and not item.is_symlink():
            out[item.relative_to(path).as_posix()] = sha256_file(item)
    return out


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LoopbackServer:
    """127.0.0.1 임시 포트 HTTP 대역. handler(record) -> (status, headers, body)."""

    def __init__(self, handler):
        self.handler = handler
        self.requests = []
        self._lock = threading.Lock()
        owner = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # 조용히
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                record = {
                    "method": self.command,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": raw,
                }
                with owner._lock:
                    owner.requests.append(record)
                try:
                    result = owner.handler(record)
                except Exception as exc:  # 가드 오류를 500 으로 돌려준다
                    result = (500, {}, ("handler error: %r" % (exc,)).encode("utf-8"))
                status, headers, body = result
                if isinstance(body, dict):
                    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                    headers = dict(headers or {})
                    headers.setdefault("Content-Type", "application/json; charset=utf-8")
                elif isinstance(body, str):
                    data = body.encode("utf-8")
                else:
                    data = bytes(body or b"")
                self.send_response(status)
                for key, value in (headers or {}).items():
                    self.send_header(key, str(value))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = _serve
            do_POST = _serve
            do_PUT = _serve
            do_HEAD = _serve

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self.base_url = "http://127.0.0.1:%d" % self.port
        self._thread = threading.Thread(
            target=lambda: self._server.serve_forever(poll_interval=0.05), daemon=True
        )
        self._thread.start()

    def close(self):
        with contextlib.suppress(Exception):
            self._server.shutdown()
        with contextlib.suppress(Exception):
            self._server.server_close()
        self._thread.join(timeout=2)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_request(url: str, method: str = "GET", headers=None, body=None, timeout: float = 5.0):
    """테스트 프로세스에서 loopback 서버로 보내는 요청. (status, headers, text)."""
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = bytes(body)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8", "replace")


def wait_until(predicate, timeout: float = 15.0, interval: float = 0.1):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            ok = predicate()
            if ok:
                return True
        except Exception as exc:  # noqa: BLE001 - 대기 중 예외는 마지막 상태로 남긴다
            last = exc
        time.sleep(interval)
    if last is not None:
        return False
    return False


def write_wav(
    path: Path,
    seconds: float = 5.0,
    sample_rate: int = 24000,
    tone_amp: float = 0.3,
    quiet_sec: float = 0.4,
    noise_amp: float = 0.0004,
    clip: bool = False,
):
    """합성 WAV: 양끝 quiet_sec 구간의 저수준 잡음 + 가운데 220Hz 톤 (표준 라이브러리만)."""
    n = int(seconds * sample_rate)
    q = int(quiet_sec * sample_rate)
    rng = random.Random(7)
    buf = array.array("h")
    for i in range(n):
        base = (rng.random() * 2 - 1) * noise_amp
        if q <= i < n - q:
            v = tone_amp * math.sin(2 * math.pi * 220 * i / sample_rate) + base
        else:
            v = base
        if clip and i == q + 500:
            v = 1.0
        buf.append(int(max(-1.0, min(1.0, v)) * 32767))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(buf.tobytes())
    return path


class Sandbox:
    """격리된 임시 폴더 + env + PATH shim + egress/call 기록."""

    def __init__(self, name: str = "sandbox"):
        self._tmp = tempfile.TemporaryDirectory(prefix="t4c-%s-" % name)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.work = self.root / "work"
        self.work.mkdir()
        self.shimbin = self.root / "shimbin"
        self.shimbin.mkdir()
        self.bindir = self.root / "bindir"
        self.bindir.mkdir()
        self.tmpdir = self.root / "tmp"
        self.tmpdir.mkdir()
        self.call_log = self.root / "calls.log"
        self.call_log.write_text("", encoding="utf-8")
        self.egress_log = self.root / "egress.log"
        self.egress_log.write_text("", encoding="utf-8")
        self.env_canary = canary(name)

    # -- 생명주기 -----------------------------------------------------------
    def cleanup(self):
        self._tmp.cleanup()

    # -- 환경 ---------------------------------------------------------------
    def env(self, extra=None, *, shim_path: bool = True, base_path: str | None = None) -> dict:
        env = {}
        for key, value in os.environ.items():
            if key.startswith(_SCRUB_PREFIXES) or key in ("NO_PROXY", "no_proxy"):
                continue
            env[key] = value
        env.update(
            {
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "TMPDIR": str(self.tmpdir),
                "T4_EGRESS_LOG": str(self.egress_log),
                "T4_CALL_LOG": str(self.call_log),
                "T4_CANARY": self.env_canary,
                "HTTP_PROXY": CLOSED_PORT_PROXY,
                "HTTPS_PROXY": CLOSED_PORT_PROXY,
                "ALL_PROXY": CLOSED_PORT_PROXY,
                "http_proxy": CLOSED_PORT_PROXY,
                "https_proxy": CLOSED_PORT_PROXY,
                "all_proxy": CLOSED_PORT_PROXY,
                "NO_PROXY": NO_PROXY_VALUE,
                "no_proxy": NO_PROXY_VALUE,
                "PYTHONPATH": str(GUARD_DIR)
                + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONUTF8": "1",
            }
        )
        if base_path is not None:
            env["PATH"] = base_path
        else:
            parts = [str(self.shimbin), env.get("PATH", os.defpath)]
            env["PATH"] = os.pathsep.join(p for p in parts if p)
        if not shim_path:
            env["PATH"] = base_path if base_path is not None else os.environ.get("PATH", os.defpath)
        if extra:
            for key, value in extra.items():
                if value is None:
                    env.pop(key, None)
                else:
                    env[key] = str(value)
        return env

    # -- PATH shim ----------------------------------------------------------
    def shim(self, name: str, body: str = "", *, default_exit: int = 0):
        """shimbin/<name> 에 호출 기록 + body 를 실행하는 bash shim 을 만든다."""
        script = (
            "#!/usr/bin/env bash\n"
            'printf \'%s\\t%s\\n\' "' + name + '" "$*" >> "' + str(self.call_log) + '"\n'
            + body
            + "\n"
            + "exit ${SHIM_EXIT:-" + str(default_exit) + "}\n"
        )
        path = self.shimbin / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
        return path

    def shim_script(self, name: str, script: str):
        path = self.shimbin / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)
        return path

    def calls(self, name: str | None = None) -> list:
        lines = [
            ln for ln in self.call_log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()
        ]
        if name is None:
            return lines
        return [ln for ln in lines if ln.split("\t", 1)[0] == name]

    def reset_calls(self):
        self.call_log.write_text("", encoding="utf-8")

    def egress(self) -> list:
        return [
            ln for ln in self.egress_log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()
        ]

    # -- 실행 ---------------------------------------------------------------
    def run(
        self,
        argv,
        *,
        env=None,
        extra_env=None,
        cwd=None,
        input=None,
        timeout: float = 120.0,
    ):
        merged = self.env(extra_env) if env is None else env
        return subprocess.run(
            [str(a) for a in argv],
            input=input,
            cwd=str(cwd or self.work),
            env=merged,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    def py(self, script, *args, **kwargs):
        return self.run([PYTHON, str(script), *args], **kwargs)

    def bash(self, script, *args, **kwargs):
        return self.run([BASH, str(script), *args], **kwargs)

    def bash_c(self, code: str, **kwargs):
        return self.run([BASH, "-c", code], **kwargs)

    def py_c(self, code: str, **kwargs):
        return self.run([PYTHON, "-c", code], **kwargs)

    # -- 단언 도우미 ---------------------------------------------------------
    def assert_no_canary(self, proc, *values):
        """proc.stdout/stderr 와 샌드박스에 새로 만들어진 파일 어디에도 canary 가 없어야 한다."""
        values = tuple(v for v in values if v)
        haystack = (proc.stdout or "") + "\n" + (proc.stderr or "")
        for value in values:
            for part in (value, value[:12]):
                if part and part in haystack:
                    raise AssertionError("canary 값이 출력에 나타났다: %r" % (part,))
            for path in self.work.rglob("*"):
                if path.is_file() and path.stat().st_size <= 2_000_000:
                    try:
                        text = path.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if value in text:
                        raise AssertionError("canary 값이 생성 파일에 나타났다: %s" % path.name)


class ContractTestCase:
    """unittest.TestCase 공통 베이스 믹스인: 샌드박스 생성·egress 0건 확인·정리."""

    sandbox_name = "contract"

    def make_sandbox(self, name: str | None = None) -> Sandbox:
        box = Sandbox(name or self.sandbox_name)
        self._sandboxes = getattr(self, "_sandboxes", [])
        self._sandboxes.append(box)
        return box

    def tearDown(self):
        for box in getattr(self, "_sandboxes", []):
            try:
                egress = box.egress()
                if egress:
                    self.fail("비-loopback 네트워크 시도가 기록됐다: %r" % (egress,))
            finally:
                box.cleanup()
        super().tearDown()


# ---------------------------------------------------------------------------
# 대역 도우미 (프로세스 밖 경계)
# ---------------------------------------------------------------------------
SUPPORT_DIR = CONTRACTS_DIR / "support"


def shell_join(parts) -> str:
    import shlex

    return shlex.join([str(p) for p in parts])


def make_io_helper(box: Sandbox):
    """--save-cmd / --read-cmd 대역(파일 입출력). (helper_path, save_cmd, read_cmd, fail_cmd)."""
    helper = SUPPORT_DIR / "io_helper.py"
    base = [PYTHON, str(helper)]
    return (
        helper,
        lambda path: shell_join(base + ["save", path]),
        lambda path: shell_join(base + ["dump", path]),
        lambda code: shell_join(base + ["fail", code]),
    )


def make_fake_ssh(box: Sandbox, remote: Path):
    """--ssh-cmd 대역: stdin 기록 후 원격 명령을 현재 인터프리터로 대신 실행한다."""
    remote.mkdir(parents=True, exist_ok=True)
    fake = SUPPORT_DIR / "fake_ssh.py"
    log = box.root / "ssh.log"
    stdin_file = box.root / "ssh_stdin.txt"
    cmd = shell_join([PYTHON, str(fake), str(remote), str(log), str(stdin_file)])
    return cmd, log, stdin_file

