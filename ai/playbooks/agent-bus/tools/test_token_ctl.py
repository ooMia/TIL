#!/usr/bin/env python3
"""token_ctl.py 단위 · 대역(mock) 통합 테스트 (unittest, 표준 라이브러리만).

검증 범위
- merge_tokens_json_text: 단일 줄/여러 줄 BUS_TOKENS_JSON 병합, 기존 키 보존, 한 줄 출력,
  잘못된 JSON · 해시 거부
- 원격 .env 탐색: `.env.example` · `.env.bak` 을 무시하고 이름이 정확히 `.env` 인 파일만 매칭
- --save-cmd: 원문이 stdin으로만 전달되고 stdout/stderr/SSH 명령에 원문이 노출되지 않음
- --dry-run: 원격 호출 · HTTP 호출 · 파일 쓰기 미실행
- Mock HTTP 서버: HTTP 200 성공 · 401 실패
- hash 서브커맨드: 64자 sha256 hex만 반환하고 원문 미출력

실제 SSH · VM · 네트워크 없이 실행된다. 테스트의 토큰과 해시는 모두 실행 중에 만든다.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKEN_CTL = HERE / "token_ctl.py"
sys.path.insert(0, str(HERE))
import token_ctl  # noqa: E402

HEX_A = "a" * 64
HEX_B = "b" * 64
HEX_NEW = "0123456789abcdef" * 4


def _cmd_join(parts) -> str:
    """현재 OS 셸(shell=True)에서 통하는 명령 문자열로 조립한다."""
    if os.name == "nt":
        return subprocess.list2cmdline([str(p) for p in parts])
    return shlex.join([str(p) for p in parts])


IO_HELPER_SRC = (
    "import sys\n"
    "mode = sys.argv[1]\n"
    "if mode == 'save':\n"
    "    with open(sys.argv[2], 'w', encoding='utf-8', newline='') as fh:\n"
    "        fh.write(sys.stdin.read())\n"
    "elif mode == 'dump':\n"
    "    with open(sys.argv[2], 'r', encoding='utf-8') as fh:\n"
    "        sys.stdout.write(fh.read())\n"
    "else:\n"
    "    sys.exit(int(sys.argv[2]))\n"
)


class _MockAuthHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.server.requests.append((self.path, self.headers.get("Authorization")))
        if (
            self.path == "/v1/threads?limit=1"
            and self.headers.get("Authorization") == f"Bearer {self.server.expected_token}"
        ):
            body = b'{"threads": [], "count": 0}'
            self.send_response(200)
        else:
            body = b'{"error": {"code": "unauthorized", "message": "bad token"}}'
            self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 테스트 출력 정리
        pass


class _MockServer:
    def __init__(self, expected_token: str):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockAuthHandler)
        self.httpd.expected_token = expected_token
        self.httpd.requests = []
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def requests(self):
        return self.httpd.requests

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class MergeTokensJsonTextTests(unittest.TestCase):
    def _entries(self, text: str) -> dict:
        block = token_ctl._parse_tokens_block(text)[0]
        self.assertIsInstance(block, dict)
        return block

    def test_single_line_merge_preserves_other_lines_and_keys(self):
        original = (
            "# comment\n"
            f'BUS_TOKENS_JSON={{"pickle-dot":{{"sha256":"{HEX_A}","scopes":["read","write"]}}}}\n'
            "DEPLOYED_COMMIT=unknown\n"
        )
        merged = token_ctl.merge_tokens_json_text(original, "claude-code", HEX_NEW, "read,write")
        self.assertTrue(merged.startswith("# comment\n"))
        self.assertIn("DEPLOYED_COMMIT=unknown\n", merged)
        bus_lines = [ln for ln in merged.splitlines() if ln.startswith("BUS_TOKENS_JSON=")]
        self.assertEqual(len(bus_lines), 1)
        entries = json.loads(bus_lines[0].split("=", 1)[1])
        self.assertEqual(set(entries), {"pickle-dot", "claude-code"})
        self.assertEqual(entries["pickle-dot"], {"sha256": HEX_A, "scopes": ["read", "write"]})
        self.assertEqual(entries["claude-code"], {"sha256": HEX_NEW, "scopes": ["read", "write"]})
        # 한 줄 출력: BUS_TOKENS_JSON 값 안에 줄바꿈이 없어야 한다
        self.assertEqual(len(bus_lines), 1)
        self.assertNotIn("\n", bus_lines[0])

    def test_single_line_single_quoted_value(self):
        original = f"BUS_TOKENS_JSON='{{\"a\":{{\"sha256\":\"{HEX_A}\",\"scopes\":[\"read\"]}}}}'\n"
        merged = token_ctl.merge_tokens_json_text(original, "b", HEX_B, ["read", "write"])
        entries = self._entries(merged)
        self.assertEqual(set(entries), {"a", "b"})
        self.assertEqual(entries["b"]["sha256"], HEX_B)

    def test_multi_line_value_is_compacted_to_one_line(self):
        original = (
            "TUNNEL_TOKEN=<placeholder>\n"
            "BUS_TOKENS_JSON={\n"
            f'  "pickle-dot": {{"sha256": "{HEX_A}", "scopes": ["read", "write"]}},\n'
            f'  "owner": {{"sha256": "{HEX_B}", "scopes": ["read", "write", "admin"]}}\n'
            "}\n"
            "DEPLOYED_COMMIT=unknown\n"
        )
        merged = token_ctl.merge_tokens_json_text(original, "claude-code", HEX_NEW, "read,write")
        self.assertIn("TUNNEL_TOKEN=<placeholder>\n", merged)
        self.assertIn("DEPLOYED_COMMIT=unknown\n", merged)
        bus_lines = [ln for ln in merged.splitlines() if ln.startswith("BUS_TOKENS_JSON=")]
        self.assertEqual(len(bus_lines), 1)
        entries = json.loads(bus_lines[0].split("=", 1)[1])
        self.assertEqual(set(entries), {"pickle-dot", "owner", "claude-code"})
        self.assertEqual(entries["owner"], {"sha256": HEX_B, "scopes": ["read", "write", "admin"]})
        # 기존 여러 줄 블록의 잔여 줄이 남지 않아야 한다
        self.assertEqual(merged.count("BUS_TOKENS_JSON"), 1)

    def test_multi_line_single_quoted_value(self):
        original = (
            "BUS_TOKENS_JSON='{\n"
            f'  "a": {{"sha256": "{HEX_A}", "scopes": ["read"]}}\n'
            "}'\n"
        )
        merged = token_ctl.merge_tokens_json_text(original, "b", HEX_B, ["admin"])
        entries = self._entries(merged)
        self.assertEqual(entries["b"], {"sha256": HEX_B, "scopes": ["admin"]})

    def test_existing_key_is_replaced_and_others_preserved(self):
        original = (
            f'BUS_TOKENS_JSON={{"a":{{"sha256":"{HEX_A}","scopes":["read"]}},'
            f'"b":{{"sha256":"{HEX_B}","scopes":["read"]}}}}\n'
        )
        merged = token_ctl.merge_tokens_json_text(original, "a", HEX_NEW, "read,write,admin")
        entries = self._entries(merged)
        self.assertEqual(entries["a"], {"sha256": HEX_NEW, "scopes": ["read", "write", "admin"]})
        self.assertEqual(entries["b"], {"sha256": HEX_B, "scopes": ["read"]})

    def test_missing_block_appends_line_and_handles_missing_final_newline(self):
        merged = token_ctl.merge_tokens_json_text("FOO=bar", "a", HEX_NEW, ["read"])
        self.assertTrue(merged.startswith("FOO=bar\n"))
        entries = self._entries(merged)
        self.assertEqual(entries["a"]["sha256"], HEX_NEW)

    def test_empty_assignment_becomes_object(self):
        merged = token_ctl.merge_tokens_json_text("BUS_TOKENS_JSON=\n", "a", HEX_NEW, ["read"])
        self.assertEqual(set(self._entries(merged)), {"a"})

    def test_invalid_json_rejected(self):
        with self.assertRaises(ValueError):
            token_ctl.merge_tokens_json_text("BUS_TOKENS_JSON={not json}\n", "a", HEX_NEW, ["read"])

    def test_non_object_json_rejected(self):
        with self.assertRaises(ValueError):
            token_ctl.merge_tokens_json_text('BUS_TOKENS_JSON=["x"]\n', "a", HEX_NEW, ["read"])

    def test_multiple_bus_lines_rejected(self):
        original = "BUS_TOKENS_JSON={}\nBUS_TOKENS_JSON={}\n"
        with self.assertRaises(ValueError):
            token_ctl.merge_tokens_json_text(original, "a", HEX_NEW, ["read"])

    def test_invalid_new_sha256_rejected(self):
        for bad in ("abc", "z" * 64, HEX_A[:-1], HEX_A + "0", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    token_ctl.merge_tokens_json_text("", "a", bad, ["read"])

    def test_invalid_existing_entry_rejected_without_leaking_value(self):
        bad_sha = "c" * 63
        original = f'BUS_TOKENS_JSON={{"broken":{{"sha256":"{bad_sha}","scopes":["read"]}}}}\n'
        with self.assertRaises(ValueError) as ctx:
            token_ctl.merge_tokens_json_text(original, "a", HEX_NEW, ["read"])
        self.assertNotIn(bad_sha, str(ctx.exception))
        self.assertNotIn(HEX_NEW, str(ctx.exception))

    def test_invalid_name_and_scopes_rejected(self):
        for name in ("", "a b", "a/b", "a\n", ("x" * 65), "-a"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    token_ctl.merge_tokens_json_text("", name, HEX_NEW, ["read"])
        for scopes in ([], "", ["root"], "read,root"):
            with self.subTest(scopes=scopes):
                with self.assertRaises(ValueError):
                    token_ctl.merge_tokens_json_text("", "a", HEX_NEW, scopes)

    def test_scope_dedupe_and_lowercase_sha(self):
        merged = token_ctl.merge_tokens_json_text(
            "", "a", HEX_NEW.upper(), ["read", "read", "write"]
        )
        entry = self._entries(merged)["a"]
        self.assertEqual(entry, {"sha256": HEX_NEW, "scopes": ["read", "write"]})

    def test_crlf_env_keeps_crlf(self):
        original = f"FOO=bar\r\nBUS_TOKENS_JSON={{\"a\":{{\"sha256\":\"{HEX_A}\",\"scopes\":[\"read\"]}}}}\r\n"
        merged = token_ctl.merge_tokens_json_text(original, "b", HEX_B, ["read"])
        self.assertIn("\r\n", merged)
        self.assertEqual(set(self._entries(merged)), {"a", "b"})


class EnvDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "remote"
        (self.root / "app").mkdir(parents=True)
        self.env = self.root / "app" / ".env"
        self.env.write_text(
            f'BUS_TOKENS_JSON={{"a":{{"sha256":"{HEX_A}","scopes":["read"]}}}}\n', encoding="utf-8"
        )
        self.decoys = {
            ".env.example": f'BUS_TOKENS_JSON={{"ex":{{"sha256":"{HEX_B}","scopes":["read"]}}}}\n',
            ".env.bak": f'BUS_TOKENS_JSON={{"bak":{{"sha256":"{HEX_B}","scopes":["read"]}}}}\n',
            ".env.bak.old": (
                f'BUS_TOKENS_JSON={{"stamp":{{"sha256":"{HEX_B}","scopes":["read"]}}}}\n'
            ),
        }
        for name, text in self.decoys.items():
            (self.root / "app" / name).write_text(text, encoding="utf-8")

    def test_only_exact_dot_env_is_matched(self):
        hits = token_ctl.find_env_candidates([self.root])
        self.assertEqual(hits, [str(self.env)])
        self.assertEqual(token_ctl.resolve_env_file("", roots=[self.root]), str(self.env))

    def test_env_example_and_bak_are_never_candidates(self):
        for name in self.decoys:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    token_ctl.resolve_env_file(str(self.root / "app" / name))
                self.assertEqual(token_ctl._has_bus_tokens_line(self.decoys[name]), True)

    def test_dot_env_without_tokens_line_is_ignored(self):
        self.env.write_text("FOO=bar\n", encoding="utf-8")
        self.assertEqual(token_ctl.find_env_candidates([self.root]), [])
        with self.assertRaises(ValueError):
            token_ctl.resolve_env_file("", roots=[self.root])

    def test_two_candidates_raise(self):
        (self.root / "other").mkdir()
        (self.root / "other" / ".env").write_text(self.decoys[".env.bak"], encoding="utf-8")
        with self.assertRaises(ValueError):
            token_ctl.resolve_env_file("", roots=[self.root])

    def test_hidden_directory_is_pruned(self):
        hidden = self.root / ".cache"
        hidden.mkdir()
        (hidden / ".env").write_text(self.decoys[".env.example"], encoding="utf-8")
        self.assertEqual(token_ctl.resolve_env_file("", roots=[self.root]), str(self.env))

    def test_explicit_exact_dot_env_accepted(self):
        self.assertEqual(token_ctl.resolve_env_file(str(self.env)), str(self.env.resolve()))


class CliTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.remote = self.base / "remote"
        self.app = self.remote / "app"
        self.app.mkdir(parents=True)
        self.env_path = self.app / ".env"
        self.original_env = (
            "# agent-bus env (test fixture)\n"
            "TUNNEL_TOKEN=<placeholder>\n"
            "BUS_TOKENS_JSON={\n"
            f'  "pickle-dot": {{"sha256": "{HEX_A}", "scopes": ["read", "write"]}},\n'
            f'  "owner": {{"sha256": "{HEX_B}", "scopes": ["read", "write", "admin"]}}\n'
            "}\n"
            "DEPLOYED_COMMIT=unknown\n"
        )
        self.env_path.write_text(self.original_env, encoding="utf-8")
        os.chmod(self.env_path, 0o600)
        self.decoys = {
            ".env.example": f'BUS_TOKENS_JSON={{"example":{{"sha256":"{HEX_NEW}","scopes":["read"]}}}}\n',
            ".env.bak": f'BUS_TOKENS_JSON={{"bak":{{"sha256":"{HEX_NEW}","scopes":["read"]}}}}\n',
            ".env.bak.old": (
                f'BUS_TOKENS_JSON={{"stamp":{{"sha256":"{HEX_NEW}","scopes":["read"]}}}}\n'
            ),
        }
        for name, text in self.decoys.items():
            (self.app / name).write_text(text, encoding="utf-8")

        self.fakebin = self.base / "fakebin"
        self.fakebin.mkdir()
        if os.name == "nt":
            docker = self.fakebin / "docker.cmd"
            docker.write_text(
                "@echo off\r\n"
                'echo %*>>"%FAKE_DOCKER_LOG%"\r\n'
                "exit /b %FAKE_DOCKER_EXIT%\r\n",
                encoding="utf-8",
            )
        else:
            docker = self.fakebin / "docker"
            docker.write_text(
                "#!/bin/sh\n"
                'printf "%s\\n" "$*" >> "$FAKE_DOCKER_LOG"\n'
                'exit "${FAKE_DOCKER_EXIT:-0}"\n',
                encoding="utf-8",
            )
            os.chmod(docker, 0o755)
        self.docker_log = self.base / "docker.log"

        self.helper = self.base / "io_helper.py"
        self.helper.write_text(IO_HELPER_SRC, encoding="utf-8")

        self.fake_ssh = self.base / "fake_ssh.py"
        self.fake_ssh.write_text(
            "import json, os, subprocess, sys\n"
            "root, log, stdin_file = sys.argv[1:4]\n"
            "parts = sys.argv[4:]\n"
            "remote_cmd = ' '.join(parts)\n"
            "if parts and parts[0] in ('python3', 'python'):\n"
            "    parts[0] = sys.executable  # 대역 테스트는 원격 python3 대신 현재 인터프리터로\n"
            "data = sys.stdin.buffer.read()\n"
            'with open(log, "a", encoding="utf-8") as fh:\n'
            '    fh.write(json.dumps({"remote_cmd": remote_cmd, '
            '"stdin": data.decode("utf-8", "replace")}) + "\\n")\n'
            'with open(stdin_file, "w", encoding="utf-8") as fh:\n'
            '    fh.write(data.decode("utf-8", "replace"))\n'
            "env = dict(os.environ)\n"
            'env["HOME"] = root\n'
            'env["USERPROFILE"] = root\n'
            'env["PATH"] = os.environ["FAKE_BIN"] + os.pathsep + env.get("PATH", "")\n'
            'proc = subprocess.run(parts, input=data, cwd=root, env=env, capture_output=True)\n'
            "sys.stdout.buffer.write(proc.stdout)\n"
            "sys.stderr.buffer.write(proc.stderr)\n"
            "sys.exit(proc.returncode)\n",
            encoding="utf-8",
        )
        self.ssh_log = self.base / "ssh.log"
        self.ssh_stdin = self.base / "ssh_stdin.txt"
        self.ssh_cmd = _cmd_join(
            [sys.executable, self.fake_ssh, self.remote, self.ssh_log, self.ssh_stdin]
        )
        self.extra_env = {
            "FAKE_BIN": str(self.fakebin),
            "FAKE_DOCKER_LOG": str(self.docker_log),
            "FAKE_DOCKER_EXIT": "0",
        }

    def save_cmd(self, path):
        return _cmd_join([sys.executable, self.helper, "save", path])

    def read_cmd(self, path):
        return _cmd_join([sys.executable, self.helper, "dump", path])

    def fail_cmd(self, code):
        return _cmd_join([sys.executable, self.helper, "fail", code])

    def run_cli(self, args, input_text=None, extra_env=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("BUS_")}
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["no_proxy"] = "127.0.0.1,localhost"
        env.update(self.extra_env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(TOKEN_CTL), *args],
            input=input_text,
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )

    def assert_no_secrets(self, proc, token=None, digest=None):
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if token:
            self.assertNotIn(token, combined)
        if digest:
            self.assertNotIn(digest, combined)
        # 64자 hex 문자열은 add 출력 어디에도 나오면 안 된다
        self.assertIsNone(re.search(r"\b[0-9a-f]{64}\b", combined), combined)

    def read_bus_entries(self):
        text = self.env_path.read_text(encoding="utf-8")
        bus_lines = [ln for ln in text.splitlines() if ln.startswith("BUS_TOKENS_JSON=")]
        self.assertEqual(len(bus_lines), 1)
        return json.loads(bus_lines[0].split("=", 1)[1]), bus_lines[0], text

    def saved_token(self, path):
        content = Path(path).read_text(encoding="utf-8")
        self.assertTrue(content.endswith("\n"))
        token = content[:-1]
        self.assertTrue(token)
        return token


class AddCommandTests(CliTestBase):
    def test_generated_token_saved_via_stdin_and_merged_remotely(self):
        saved = self.base / "saved.txt"
        proc = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read,write",
                "--ssh-cmd", self.ssh_cmd,
                "--save-cmd", self.save_cmd(saved),
            ]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("saved: yes", proc.stdout)
        self.assertIn("remote compose: ok", proc.stdout)
        self.assertIn("verify: skipped", proc.stdout)

        token = self.saved_token(saved)
        digest = hashlib.sha256(token.encode()).hexdigest()
        self.assertGreaterEqual(len(token), 40)
        self.assert_no_secrets(proc, token, digest)

        entries, bus_line, text = self.read_bus_entries()
        self.assertEqual(set(entries), {"pickle-dot", "owner", "claude-code"})
        self.assertEqual(entries["pickle-dot"], {"sha256": HEX_A, "scopes": ["read", "write"]})
        self.assertEqual(entries["claude-code"], {"sha256": digest, "scopes": ["read", "write"]})
        self.assertEqual(len(bus_line.splitlines()), 1)
        # 다른 줄 보존
        self.assertIn("# agent-bus env (test fixture)\n", text)
        self.assertIn("TUNNEL_TOKEN=<placeholder>\n", text)
        self.assertIn("DEPLOYED_COMMIT=unknown\n", text)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.env_path.stat().st_mode), 0o600)

        # 타임스탬프 백업이 원본 내용 그대로 남는다
        backups = [
            p for p in self.app.iterdir()
            if p.name.startswith(".env.bak.") and re.fullmatch(r"\.env\.bak\.\d{8}_\d{6}(\.\d+)?", p.name)
        ]
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), self.original_env)
        # .env.example / .env.bak 고정 이름은 손대지 않는다
        for name, text in self.decoys.items():
            self.assertEqual((self.app / name).read_text(encoding="utf-8"), text)
        # 임시 파일이 남지 않는다
        self.assertEqual([p.name for p in self.app.glob(".env.*.tmp")], [])

        # SSH 호출: 원격 명령 인자는 python3 - 뿐이고 stdin에 원문 토큰이 없다
        invocations = [json.loads(line) for line in self.ssh_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(invocations), 1)
        self.assertEqual(invocations[0]["remote_cmd"], "python3 -")
        self.assertNotIn(token, invocations[0]["stdin"])
        self.assertNotIn(token, self.ssh_stdin.read_text(encoding="utf-8"))

        # docker compose 재기동 호출 확인
        docker_calls = self.docker_log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(docker_calls), 1)
        for part in ("compose", "--project-directory", str(self.app), "up", "-d",
                     "--force-recreate", "agent-bus"):
            self.assertIn(part, docker_calls[0])

    def test_existing_token_stdin_and_save_cmd_contract(self):
        token = "T" * 43
        saved = self.base / "saved.txt"
        proc = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read",
                "--token-stdin",
                "--save-cmd", self.save_cmd(saved),
                "--no-verify",
            ],
            input_text=token + "\n",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        digest = hashlib.sha256(token.encode()).hexdigest()
        self.assert_no_secrets(proc, token, digest)
        # save-cmd는 토큰 + 줄바꿈 1개를 stdin으로 정확히 받는다
        self.assertEqual(saved.read_text(encoding="utf-8"), token + "\n")
        self.assertIn("remote: skipped", proc.stdout)

    def test_read_cmd_token_source(self):
        token = "R" * 43
        token_file = self.base / "existing_token.txt"
        token_file.write_text(token + "\n", encoding="utf-8")
        saved = self.base / "saved.txt"
        proc = self.run_cli(
            [
                "add",
                "--name", "reader",
                "--scopes", "read",
                "--read-cmd", f"cat {shlex.quote(str(token_file))}",
                "--save-cmd", self.save_cmd(saved),
                "--no-verify",
            ]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        digest = hashlib.sha256(token.encode()).hexdigest()
        self.assert_no_secrets(proc, token, digest)
        self.assertEqual(saved.read_text(encoding="utf-8"), token + "\n")

    def test_explicit_env_file_and_reject_decoy_path(self):
        proc = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read",
                "--token-stdin",
                "--ssh-cmd", self.ssh_cmd,
                "--env-file", str(self.env_path),
                "--no-verify",
            ],
            input_text="S" * 43,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(str(self.env_path), proc.stdout)

        # 원래 내용으로 되돌린 뒤 .env.example을 지정하면 사용법 오류로 멈춰야 한다
        self.env_path.write_text(self.original_env, encoding="utf-8")
        before_logins = self.ssh_log.read_text(encoding="utf-8")
        bad = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read",
                "--token-stdin",
                "--ssh-cmd", self.ssh_cmd,
                "--env-file", str(self.app / ".env.example"),
                "--no-verify",
            ],
            input_text="S" * 43,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn(".env", bad.stderr)
        self.assertEqual(self.ssh_log.read_text(encoding="utf-8"), before_logins)
        self.assertEqual((self.app / ".env.example").read_text(encoding="utf-8"), self.decoys[".env.example"])

    def test_dry_run_makes_no_calls_or_writes(self):
        saved = self.base / "dry_saved.txt"
        with _MockServer("unused") as server:
            proc = self.run_cli(
                [
                    "add",
                    "--name", "claude-code",
                    "--scopes", "read,write",
                    "--ssh-cmd", self.ssh_cmd,
                    "--save-cmd", self.save_cmd(saved),
                    "--bus-url", server.url,
                    "--dry-run",
                ]
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(server.requests, [])
        self.assertIn("[dry-run]", proc.stdout)
        self.assertFalse(saved.exists())
        self.assertFalse(self.ssh_log.exists())
        self.assertFalse(self.docker_log.exists())
        self.assertEqual(self.env_path.read_text(encoding="utf-8"), self.original_env)
        self.assert_no_secrets(proc)
        self.assertIn("Bearer <redacted>", proc.stdout)

    def test_verify_http_200_success(self):
        token = "V" * 43
        digest = hashlib.sha256(token.encode()).hexdigest()
        with _MockServer(token) as server:
            proc = self.run_cli(
                [
                    "add",
                    "--name", "claude-code",
                    "--scopes", "read",
                    "--token-stdin",
                    "--bus-url", server.url,
                ],
                input_text=token + "\n",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("verify: ok (HTTP 200)", proc.stdout)
            self.assertEqual(len(server.requests), 1)
            self.assertEqual(server.requests[0], ("/v1/threads?limit=1", f"Bearer {token}"))
        self.assert_no_secrets(proc, token, digest)

    def test_verify_http_401_fails_without_leaking_secrets(self):
        token = "W" * 43
        digest = hashlib.sha256(token.encode()).hexdigest()
        with _MockServer("expected-other-token") as server:
            proc = self.run_cli(
                [
                    "add",
                    "--name", "claude-code",
                    "--scopes", "read",
                    "--token-stdin",
                    "--bus-url", server.url,
                ],
                input_text=token + "\n",
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("verify: failed (HTTP 401)", proc.stderr)
            self.assertEqual(len(server.requests), 1)
        self.assert_no_secrets(proc, token, digest)

    def test_new_token_without_save_cmd_is_refused(self):
        proc = self.run_cli(
            ["add", "--name", "claude-code", "--scopes", "read", "--ssh-cmd", self.ssh_cmd]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--save-cmd", proc.stderr)
        self.assertFalse(self.ssh_log.exists())
        self.assertEqual(self.env_path.read_text(encoding="utf-8"), self.original_env)

    def test_save_cmd_failure_aborts_before_remote(self):
        token = "X" * 43
        digest = hashlib.sha256(token.encode()).hexdigest()
        proc = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read",
                "--token-stdin",
                "--save-cmd", self.fail_cmd(3),
                "--ssh-cmd", self.ssh_cmd,
                "--no-verify",
            ],
            input_text=token + "\n",
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("save-cmd 실패", proc.stderr)
        self.assertFalse(self.ssh_log.exists())
        self.assert_no_secrets(proc, token, digest)

    def test_remote_compose_failure_reported_without_secrets(self):
        token = "Y" * 43
        digest = hashlib.sha256(token.encode()).hexdigest()
        proc = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read",
                "--token-stdin",
                "--ssh-cmd", self.ssh_cmd,
                "--no-verify",
            ],
            input_text=token + "\n",
            extra_env={"FAKE_DOCKER_EXIT": "1"},
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("docker compose 실패", proc.stderr)
        self.assert_no_secrets(proc, token, digest)

    def test_read_cmd_failure_exit_code(self):
        proc = self.run_cli(
            [
                "add",
                "--name", "claude-code",
                "--scopes", "read",
                "--read-cmd", self.fail_cmd(5),
                "--no-verify",
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("read-cmd 실패", proc.stderr)


class HashCommandTests(unittest.TestCase):
    def run_hash(self, args, input_text=None, env_extra=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("BUS_")}
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(TOKEN_CTL), "hash", *args],
            input=input_text,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )

    def test_hash_from_stdin_prints_only_sha256(self):
        token = "hash-me-token-value"
        digest = hashlib.sha256(token.encode()).hexdigest()
        proc = self.run_hash([], input_text=token + "\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, digest + "\n")
        self.assertEqual(proc.stderr, "")
        self.assertNotIn(token, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout.strip(), r"^[0-9a-f]{64}$")

    def test_hash_token_stdin_without_newline(self):
        token = "no-newline-token"
        digest = hashlib.sha256(token.encode()).hexdigest()
        proc = self.run_hash(["--token-stdin"], input_text=token)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, digest + "\n")
        self.assertNotIn(token, proc.stdout + proc.stderr)

    def test_hash_from_read_cmd(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = "from-read-cmd"
            token_file = Path(tmp) / "tok"
            token_file.write_text(token + "\n", encoding="utf-8")
            helper = Path(tmp) / "io_helper.py"
            helper.write_text(IO_HELPER_SRC, encoding="utf-8")
            digest = hashlib.sha256(token.encode()).hexdigest()
            read_cmd = _cmd_join([sys.executable, helper, "dump", token_file])
            proc = self.run_hash(["--read-cmd", read_cmd])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, digest + "\n")
            self.assertNotIn(token, proc.stdout + proc.stderr)

    def test_hash_empty_stdin_fails_without_output(self):
        proc = self.run_hash([], input_text="")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")

    def test_hash_rejects_multiline_input(self):
        proc = self.run_hash([], input_text="a\nb\n")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")

    def test_add_never_prints_hash_or_token(self):
        proc = subprocess.run(
            [
                sys.executable,
                str(TOKEN_CTL),
                "add",
                "--name", "hashcheck",
                "--scopes", "read",
                "--token-stdin",
                "--no-verify",
            ],
            input="only-for-hash-check",
            capture_output=True,
            text=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("BUS_")},
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        digest = hashlib.sha256(b"only-for-hash-check").hexdigest()
        self.assertNotIn(digest, proc.stdout + proc.stderr)
        self.assertNotIn("only-for-hash-check", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
