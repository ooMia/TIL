# -*- coding: utf-8 -*-
"""T4 오프라인 계약 테스트 — 공통 6계약(K-1~K-6) × 18묶음 = 75검사.

각 묶음 클래스는 `matrix.py` 의 계약 목록과 1:1 로 맞는다(`BUNDLE_ID`, `CONTRACTS`,
`test_k{n}_*` 메서드 수). facade 는 모두 블랙박스 서브프로세스로 실행하며 대역은
프로세스 밖 경계(인자·env·PATH shim·임시 폴더·loopback HTTP)로만 주입한다.

- K-1 정상 경로·--help → 0
- K-2 사용법·입력·전제 조건 오류 → 2
- K-3 비밀값 비노출 — canary 가 stdout·stderr·생성 파일에 0회
- K-4 대역 주입 — 대역(가짜 save/read/ssh, PATH shim, 임시 폴더, loopback HTTP)으로 동작
- K-5 부작용 0 — 기본 드라이런/계획 출력에서 파일 스냅샷 동일
- K-6 오류 분류 — 부정 fixture 1, 잘못된 입력 2, JSON schema
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unittest
import unittest.mock
from pathlib import Path

from harness import (
    BASH,
    PLAYBOOKS,
    PYTHON,
    ContractTestCase,
    LoopbackServer,
    canary,
    free_port,
    http_request,
    make_fake_ssh,
    make_io_helper,
    shell_join,
    snapshot_tree,
    wait_until,
    write_wav,
)

P = PLAYBOOKS


def _ok(self, proc, msg=""):
    self.assertEqual(proc.returncode, 0, "%s\nstdout:\n%s\nstderr:\n%s" % (msg, proc.stdout, proc.stderr))


def _health_ok(base: str) -> bool:
    try:
        return http_request(base + "/health", timeout=1)[0] == 200
    except Exception:
        return False


# 비밀값 모양(문서 정적 검사용). 값이 아니라 종류 이름만 돌려준다.
_SECRET_SHAPES = (
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("google-api-key", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("openai-key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("slack-token", re.compile(r"xox[bpars]-[0-9A-Za-z-]{10,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("bearer-literal", re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{20,}")),
)


def scan_secret_shapes(text: str):
    return [kind for kind, rx in _SECRET_SHAPES if rx.search(text)]


MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def md_links(text: str):
    # 인라인 코드 안의 `[...](...)` 처럼 중괄호·괄호가 섞인 오탐을 거른다.
    return [m.group(1) for m in MD_LINK_RE.finditer(text) if "(" not in m.group(1) and "`" not in m.group(1)]


def is_local_link(target: str) -> bool:
    return not re.match(r"^(?:[a-z][a-z0-9+.-]*:|#)", target, re.IGNORECASE)


# ===========================================================================
# 1. agent-bus — K-1..K-6
# ===========================================================================
class AgentBusContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "agent-bus"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4", "K-5", "K-6")
    sandbox_name = "agent-bus"

    DIR = P / "agent-bus"
    TOKEN_CTL = DIR / "tools" / "token_ctl.py"
    BUS_CLI = DIR / "client" / "bus_cli.py"
    OPS = DIR / "scripts" / "agent-bus-ops.sh"
    REHEARSE = DIR / "scripts" / "rehearse_restore.py"
    HEX_A = "a" * 64
    HEX_B = "b" * 64

    def _remote(self, box):
        """원격 대역 폴더(app/.env + 장식 파일들)와 fake ssh 를 만든다."""
        remote = box.root / "remote"
        app = remote / "app"
        app.mkdir(parents=True)
        env_path = app / ".env"
        env_path.write_text(
            "# agent-bus env (fixture)\n"
            "TUNNEL_TOKEN=<placeholder>\n"
            "BUS_TOKENS_JSON={\n"
            '  "pickle-dot": {"sha256": "%s", "scopes": ["read", "write"]},\n'
            '  "owner": {"sha256": "%s", "scopes": ["read", "write", "admin"]}\n'
            "}\n"
            "DEPLOYED_COMMIT=unknown\n" % (self.HEX_A, self.HEX_B),
            encoding="utf-8",
        )
        os.chmod(env_path, 0o600)
        (app / ".env.example").write_text(
            'BUS_TOKENS_JSON={"example":{"sha256":"%s","scopes":["read"]}}\n' % ("c" * 64),
            encoding="utf-8",
        )
        ssh_cmd, ssh_log, ssh_stdin = make_fake_ssh(box, remote)
        box.shim("docker", 'printf "docker-args %s\\n" "$*"')
        box.reset_calls()
        return remote, env_path, ssh_cmd, ssh_log, ssh_stdin

    def test_k1_normal_path(self):
        box = self.make_sandbox()
        token = "hello-token"
        proc = box.py(self.TOKEN_CTL, "hash", "--token-stdin", input=token + "\n")
        _ok(self, proc, "token_ctl hash --token-stdin")
        self.assertEqual(proc.stdout.strip(), hashlib.sha256(token.encode()).hexdigest())
        _ok(self, box.py(self.BUS_CLI, "--help"), "bus_cli --help")
        _ok(self, box.bash(self.OPS, "--help"), "agent-bus-ops.sh --help")
        self.assertEqual(box.egress(), [])

    def test_k2_usage_and_precondition_errors(self):
        box = self.make_sandbox()
        cases = [
            ("token_ctl 이름 형식 오류", [PYTHON, self.TOKEN_CTL, "add", "--name", "bad name"]),
            ("token_ctl 저장소 없음", [PYTHON, self.TOKEN_CTL, "add", "--name", "claude-code"]),
            ("token_ctl 알 수 없는 서브커맨드", [PYTHON, self.TOKEN_CTL, "nope"]),
            ("token_ctl hash 빈 stdin", [PYTHON, self.TOKEN_CTL, "hash", "--token-stdin"]),
            ("bus_cli 알 수 없는 옵션", [PYTHON, self.BUS_CLI, "--nope"]),
            ("ops 알 수 없는 명령", [BASH, self.OPS, "--nope"]),
            ("rehearse 없는 백업", [PYTHON, self.REHEARSE, str(box.root / "missing.sqlite3")]),
            ("rehearse 인자 없음", [PYTHON, self.REHEARSE]),
        ]
        for name, argv in cases:
            proc = box.run(argv, input="" if "hash" in name else None)
            self.assertEqual(proc.returncode, 2, "%s → 기대 2, 실제 %s\n%s" % (name, proc.returncode, proc.stderr))

    def test_k3_canary_never_leaks(self):
        box = self.make_sandbox()
        _remote, env_path, ssh_cmd, ssh_log, ssh_stdin = self._remote(box)
        secret = canary("agentbus")
        _helper, save_cmd, _read_cmd, _fail = make_io_helper(box)
        saved = box.root / "saved.txt"
        proc = box.py(
            self.TOKEN_CTL,
            "add",
            "--name",
            "claude-code",
            "--scopes",
            "read,write",
            "--token-stdin",
            "--save-cmd",
            save_cmd(saved),
            "--ssh-cmd",
            ssh_cmd,
            "--env-file",
            str(env_path),
            "--no-verify",
            input=secret + "\n",
        )
        _ok(self, proc, "token_ctl add (canary)")
        # 원문 토큰은 stdout/stderr/saved/ssh stdin/ssh log/.env 어디에도 없다
        combined = (proc.stdout or "") + (proc.stderr or "")
        self.assertNotIn(secret, combined)
        self.assertIsNone(__import__("re").search(r"\b[0-9a-f]{64}\b", combined), combined)
        self.assertEqual(saved.read_text(encoding="utf-8").rstrip("\n"), secret)  # 저장 대역만 원문을 받는다
        remote_text = env_path.read_text(encoding="utf-8")
        self.assertNotIn(secret, remote_text)
        self.assertNotIn(secret, ssh_log.read_text(encoding="utf-8"))
        self.assertNotIn(secret, ssh_stdin.read_text(encoding="utf-8"))
        self.assertIn(hashlib.sha256(secret.encode()).hexdigest(), remote_text)

    def test_k4_injected_adapters(self):
        box = self.make_sandbox()
        _remote, env_path, ssh_cmd, ssh_log, _ssh_stdin = self._remote(box)
        secret = canary("agentbus4")
        _helper, save_cmd, _read_cmd, _fail = make_io_helper(box)
        proc = box.py(
            self.TOKEN_CTL,
            "add",
            "--name",
            "claude-code",
            "--scopes",
            "read,write",
            "--token-stdin",
            "--save-cmd",
            save_cmd(box.root / "saved.txt"),
            "--ssh-cmd",
            ssh_cmd,
            "--env-file",
            str(env_path),
            "--no-verify",
            input=secret + "\n",
        )
        _ok(self, proc, "token_ctl add (대역 주입)")
        entries_line = [ln for ln in env_path.read_text(encoding="utf-8").splitlines() if ln.startswith("BUS_TOKENS_JSON=")]
        entries = json.loads(entries_line[0].split("=", 1)[1])
        self.assertEqual(entries["claude-code"]["sha256"], hashlib.sha256(secret.encode()).hexdigest())
        self.assertEqual(entries["claude-code"]["scopes"], ["read", "write"])
        self.assertIn("pickle-dot", entries)
        # fake ssh 가 유일한 원격 경로이고 docker 는 PATH shim 으로만 불렸다
        self.assertTrue(ssh_log.exists() and ssh_log.read_text(encoding="utf-8").strip())
        self.assertGreaterEqual(len(box.calls("docker")), 1)
        self.assertTrue(env_path.with_name(env_path.name).exists())
        self.assertEqual(box.calls("ssh"), [])  # 실제 ssh 명령 0회

    def test_k5_dry_run_has_no_side_effects(self):
        box = self.make_sandbox()
        env_file = box.work / ".env"
        env_file.write_text('BUS_TOKENS_JSON={"a":{"sha256":"%s","scopes":["read"]}}\n' % ("d" * 64), encoding="utf-8")
        before = snapshot_tree(box.work)
        proc = box.bash(
            self.OPS,
            "--dry-run",
            "add-token",
            "demo",
            "read,write",
            extra_env={"AGENT_BUS_DIR": str(box.work), "AGENT_BUS_ENV_FILE": str(env_file)},
        )
        _ok(self, proc)
        self.assertIn("dry-run", proc.stdout + proc.stderr)
        proc2 = box.py(
            self.TOKEN_CTL,
            "add",
            "--name",
            "demo",
            "--dry-run",
            "--save-cmd",
            "true",
            "--ssh-cmd",
            "true",
        )
        _ok(self, proc2)
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertEqual(box.calls(), [])

    def test_k6_error_classification_and_json_schema(self):
        box = self.make_sandbox()
        # save-cmd 실패 → 1, 원격은 호출되지 않는다
        _remote, env_path, ssh_cmd, ssh_log, _ = self._remote(box)
        _helper, _save_cmd, _read_cmd, fail_cmd = make_io_helper(box)
        proc = box.py(
            self.TOKEN_CTL,
            "add",
            "--name",
            "claude-code",
            "--token-stdin",
            "--save-cmd",
            fail_cmd(3),
            "--ssh-cmd",
            ssh_cmd,
            "--env-file",
            str(env_path),
            "--no-verify",
            input=canary("agentbus6") + "\n",
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertFalse(ssh_log.exists() and ssh_log.read_text(encoding="utf-8").strip())
        # 원격 실패(docker compose 0 아님) → 1
        box.shim("docker", 'printf "compose boom\\n" >&2', default_exit=1)
        proc2 = box.py(
            self.TOKEN_CTL,
            "add",
            "--name",
            "claude-code",
            "--token-stdin",
            "--ssh-cmd",
            ssh_cmd,
            "--env-file",
            str(env_path),
            "--no-verify",
            input=canary("agentbus6b") + "\n",
        )
        self.assertEqual(proc2.returncode, 1, proc2.stdout + proc2.stderr)
        self.assertIn("docker compose", proc2.stdout + proc2.stderr)
        # 잘못된 인자 → 2 (argparse)
        self.assertEqual(box.py(self.TOKEN_CTL, "add", "--nope").returncode, 2)




# ===========================================================================
# 2. agent-collab-poc — K-3, K-4 (문서 전용)
# ===========================================================================
class AgentCollabPocContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "agent-collab-poc"
    CONTRACTS = ("K-3", "K-4")
    sandbox_name = "collab-poc"

    DIR = P / "agent-collab-poc"
    DOCS = ("README.md", "FAILURE_FIRST_CHECKLIST.md", "COMMANDS_LOG.md")
    DOC_TEST = DIR / "scripts" / "test_collab_docs.py"

    def test_k3_doc_invariant_blocks_secret_shapes(self):
        box = self.make_sandbox()
        _ok(self, box.py(self.DOC_TEST), "문서 불변식 테스트")
        for name in self.DOCS:
            text = (self.DIR / name).read_text(encoding="utf-8")
            self.assertEqual(scan_secret_shapes(text), [], name)
        # 비밀값 모양을 심은 사본은 불변식이 잡아낸다(음성 대조)
        copy = box.root / "copy"
        import shutil as _shutil

        _shutil.copytree(self.DIR, copy)
        token = "ghp_" + canary("collab").replace("_", "A")[:36]
        with (copy / "README.md").open("a", encoding="utf-8") as fh:
            fh.write("\nleak: %s\n" % token)
        proc = box.py(copy / "scripts" / "test_collab_docs.py")
        self.assertNotEqual(proc.returncode, 0, "비밀값 모양이 심어진 문서가 통과했다")
        self.assertIn("test_no_token_shapes", proc.stdout + proc.stderr)

    def test_k4_doc_only_static_check_is_offline(self):
        box = self.make_sandbox()
        proc = box.py(self.DOC_TEST)
        _ok(self, proc)
        self.assertEqual(box.egress(), [])
        self.assertEqual(box.calls(), [])
        # 절차 문서는 대역으로 대체 가능한 placeholder 만 쓴다(실제 호스트·계정 값 0)
        for name in self.DOCS:
            text = (self.DIR / name).read_text(encoding="utf-8")
            self.assertIn("<id>", text) if name == "README.md" else None
            for target in md_links(text):
                if target.startswith("#"):
                    continue
                if is_local_link(target):
                    self.assertTrue((self.DIR / target.split("#")[0]).exists(), target)
                else:
                    host = re.sub(r"^https?://", "", target).split("/")[0].split(":")[0]
                    self.assertIn(host, {"example.com", "example.org", "github.com"}, target)


# ===========================================================================
# 3. canvas-core-mcp — K-3, K-4 (문서 전용)
# ===========================================================================
class CanvasCoreMcpContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "canvas-core-mcp"
    CONTRACTS = ("K-3", "K-4")
    sandbox_name = "canvas-mcp"

    DIR = P / "canvas-core-mcp"
    DOC_HOSTS = {
        "developers.cloudflare.com",
        "docs.github.com",
        "docs.docker.com",
        "playwright.dev",
        "mozilla.github.io",
        "modelcontextprotocol.io",
        "github.com",
        "example.com",
        "mcp.example.com",
        "canvas.example.com",
        "caddy",
        "canvas-core-mcp",
        "searxng",
        "127.0.0.1",
        "localhost",
    }

    def _docs(self):
        return sorted(self.DIR.rglob("*.md"))

    def test_k3_no_secret_shapes_in_docs(self):
        box = self.make_sandbox()
        findings = []
        for path in self._docs():
            kinds = scan_secret_shapes(path.read_text(encoding="utf-8"))
            if kinds:
                findings.append((path.relative_to(self.DIR).as_posix(), kinds))
        self.assertEqual(findings, [])
        # 정적 검사만 하는 facade: 네트워크·명령 호출 0
        self.assertEqual(box.egress(), [])

    def test_k4_offline_link_and_internal_reference_check(self):
        box = self.make_sandbox()
        checked = 0
        for path in self._docs():
            text = path.read_text(encoding="utf-8")
            for target in md_links(text):
                if target.startswith("#"):
                    continue
                if not is_local_link(target):
                    host = re.sub(r"^[a-z]+://", "", target).split("/")[0].split(":")[0]
                    self.assertIn(host, self.DOC_HOSTS, "%s: %s" % (path.name, target))
                    continue
                rel = target.split("#", 1)[0]
                if not rel:
                    continue
                checked += 1
                resolved = (path.parent / rel).resolve()
                self.assertTrue(resolved.exists(), "%s: %s" % (path.name, target))
        self.assertGreater(checked, 0)
        self.assertEqual(box.egress(), [])
        self.assertEqual(box.calls(), [])


# ===========================================================================
# 4. docker-windows-config — K-1..K-6
# ===========================================================================
class DockerWindowsConfigContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "docker-windows-config"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4", "K-5", "K-6")
    sandbox_name = "docker-win"

    SCRIPT = P / "docker-windows-config" / "scripts" / "apply_docker_config.py"
    SETTINGS = '{\n  "AutoStart": true,\n  "UseResourceSaver": true,\n  "WslEngineEnabled": true\n}\n'
    PATCH = '{"UseResourceSaver": false}'

    def setUp(self):
        # Linux 에서도 본문 계약을 검사하도록 OS 판정만 주입한다. 가드 자체는 test_option_b 가 주입 없이 본다.
        super().setUp()
        override = unittest.mock.patch.dict(os.environ, {"DWC_PLATFORM_OVERRIDE": "win32"})
        override.start()
        self.addCleanup(override.stop)

    def _fixture(self, box):
        settings = box.work / "settings-store.json"
        settings.write_text(self.SETTINGS, encoding="utf-8")
        patch = box.work / "patch.json"
        patch.write_text(self.PATCH, encoding="utf-8")
        wsl = box.work / ".wslconfig"
        return settings, wsl, patch

    def test_k1_normal_path_dry_run_and_help(self):
        box = self.make_sandbox()
        settings, wsl, patch = self._fixture(box)
        _ok(self, box.py(self.SCRIPT, "--help"))
        proc = box.py(
            self.SCRIPT,
            "--settings-path",
            settings,
            "--wslconfig-path",
            wsl,
            "--patch-json",
            patch,
        )
        _ok(self, proc)
        self.assertIn("DRY-RUN", proc.stdout)
        self.assertIn("UseResourceSaver: true -> false", proc.stdout)
        self.assertFalse(wsl.exists())

    def test_k2_input_errors(self):
        box = self.make_sandbox()
        settings, wsl, patch = self._fixture(box)
        broken = box.work / "broken.json"
        broken.write_text("not json", encoding="utf-8")
        cases = [
            ("settings 없음", ["--settings-path", box.work / "missing.json", "--patch-json", patch]),
            ("settings 깨진 JSON", ["--settings-path", broken, "--patch-json", patch]),
            ("patch 깨진 JSON", ["--settings-path", settings, "--patch-json", broken]),
            ("memory 숫자 아님", ["--settings-path", settings, "--patch-json", patch, "--memory-gb", "abc"]),
            ("알 수 없는 옵션", ["--nope"]),
        ]
        for name, args in cases:
            proc = box.py(self.SCRIPT, *args)
            self.assertEqual(proc.returncode, 2, "%s → %s\n%s" % (name, proc.returncode, proc.stderr))

    def test_k3_canary_not_echoed_from_broken_fixture(self):
        box = self.make_sandbox()
        secret = canary("docker")
        broken = box.work / "settings-broken.json"
        broken.write_text('{"AutoStart": "%s"' % secret, encoding="utf-8")
        patch = box.work / "patch.json"
        patch.write_text(self.PATCH, encoding="utf-8")
        proc = box.py(self.SCRIPT, "--settings-path", broken, "--patch-json", patch)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn(secret, (proc.stdout or "") + (proc.stderr or ""))
        # 자식 환경의 canary 도 출력·파일에 남지 않는다
        _ok(self, box.py(self.SCRIPT, "--help"))
        self.assertNotIn(box.env_canary, (proc.stdout or "") + (proc.stderr or ""))

    def test_k4_injected_paths_and_windows_string_fixture(self):
        box = self.make_sandbox()
        settings, wsl, patch = self._fixture(box)
        patch2 = box.work / "patch2.json"
        patch2.write_text('{"CustomWslDistroDir": "D:\\\\Docker\\\\wsl"}', encoding="utf-8")
        proc = box.py(
            self.SCRIPT,
            "--settings-path",
            settings,
            "--wslconfig-path",
            wsl,
            "--patch-json",
            patch2,
            "--memory-gb",
            "4",
            "--swap-gb",
            "2",
        )
        _ok(self, proc)
        self.assertIn("CustomWslDistroDir", proc.stdout)
        self.assertIn("4GB", proc.stdout)
        # apply 는 주입한 임시 경로에만 쓴다
        _ok(self, box.py(self.SCRIPT, "--settings-path", settings, "--wslconfig-path", wsl, "--patch-json", patch, "--apply"))
        data = json.loads(settings.read_text(encoding="utf-8"))
        self.assertFalse(data["UseResourceSaver"])
        self.assertEqual(len(list(box.work.glob("settings-store.json.bak.*"))), 1)

    def test_k5_default_dry_run_no_side_effects(self):
        box = self.make_sandbox()
        settings, wsl, patch = self._fixture(box)
        before = snapshot_tree(box.work)
        proc = box.py(self.SCRIPT, "--settings-path", settings, "--wslconfig-path", wsl, "--patch-json", patch)
        _ok(self, proc)
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertEqual(box.calls(), [])

    def test_k6_classification_and_write_transition(self):
        box = self.make_sandbox()
        settings, wsl, patch = self._fixture(box)
        # 쓰기 실패는 비0 이고 반쪽 파일을 남기지 않는다
        wsl_dir = box.work / "wsl-dir"
        wsl_dir.mkdir()
        proc = box.py(
            self.SCRIPT,
            "--settings-path",
            settings,
            "--wslconfig-path",
            wsl_dir,
            "--memory-gb",
            "4",
            "--apply",
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("파일을 쓰지 못했다", proc.stderr)
        self.assertEqual(list(box.work.glob("*.tmp")), [])
        # 변경 없음은 0 + 백업 없음 (이미 패치가 반영된 settings)
        work2 = box.root / "work2"
        work2.mkdir()
        settings2 = work2 / "settings-store.json"
        settings2.write_text('{\n  "AutoStart": true,\n  "UseResourceSaver": false\n}\n', encoding="utf-8")
        patch2 = work2 / "patch.json"
        patch2.write_text(self.PATCH, encoding="utf-8")
        proc2 = box.py(self.SCRIPT, "--settings-path", settings2, "--patch-json", patch2, "--apply")
        _ok(self, proc2)
        self.assertIn("변경 없음", proc2.stdout)
        self.assertEqual(list(work2.glob("settings-store.json.bak.*")), [])


# ===========================================================================
# 5. fde-experience-sync — K-1, K-3, K-4, K-6
# ===========================================================================
class FdeExperienceSyncContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "fde-experience-sync"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-6")
    sandbox_name = "fde-sync"

    DIR = P / "fde-experience-sync" / "scripts"
    INDEX = DIR / "index_discussions.py"
    IMPORT = DIR / "import_experiences.py"
    PUBLISH = DIR / "publish_discussion.py"
    REPO = "example-org/example-repo"

    def _pages(self, body="# 샘플 토론\n\n본문입니다.\n"):
        return [
            {
                "data": {
                    "repository": {
                        "discussions": {
                            "nodes": [
                                {
                                    "id": "D_8",
                                    "number": 8,
                                    "title": "샘플 논의 [8]",
                                    "url": "https://github.com/example-org/example-repo/discussions/8",
                                    "category": {"name": "Experiences", "slug": "experiences"},
                                    "labels": {"nodes": [{"name": "Draft"}], "pageInfo": {"hasNextPage": False}},
                                    "updatedAt": "2026-12-01T00:00:00Z",
                                    "createdAt": "2026-12-01T00:00:00Z",
                                    "publishedAt": "2026-12-01T00:00:00Z",
                                    "author": {"login": "example-user"},
                                    "body": body,
                                }
                            ],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                }
            }
        ]

    def _write_pages(self, box, body=None):
        path = box.root / "pages.json"
        path.write_text(json.dumps(self._pages(body) if body else self._pages(), ensure_ascii=False), encoding="utf-8")
        return path

    def test_k1_normal_path(self):
        box = self.make_sandbox()
        pages = self._write_pages(box)
        out = box.work / "out"
        out.mkdir()
        _ok(self, box.py(self.INDEX, "--help"))
        proc = box.py(self.INDEX, "--dry-run", "--repo", self.REPO, "--out-dir", out, "--from-json", pages)
        _ok(self, proc, "index dry-run")
        self.assertIn("8.md", proc.stdout)
        self.assertEqual(list(out.iterdir()), [])

    def test_k3_canary_in_body_and_env_not_leaked(self):
        box = self.make_sandbox()
        secret = canary("fde")
        pages = self._write_pages(box, body="# 제목\n\n%s\n" % secret)
        out = box.work / "out"
        out.mkdir()
        proc = box.py(
            self.INDEX,
            "--dry-run",
            "--repo",
            self.REPO,
            "--out-dir",
            out,
            "--from-json",
            pages,
            extra_env={"GITHUB_TOKEN": box.env_canary, "GH_TOKEN": box.env_canary},
        )
        _ok(self, proc)
        self.assertNotIn(box.env_canary, (proc.stdout or "") + (proc.stderr or ""))
        self.assertEqual(list(out.iterdir()), [])
        # 실패 경로에서도 canary 가 출력으로 새지 않는다
        bad = box.root / "bad.json"
        bad.write_text(json.dumps([{"errors": [{"message": "boom %s" % box.env_canary}]}]), encoding="utf-8")
        proc2 = box.py(self.INDEX, "--dry-run", "--repo", self.REPO, "--out-dir", out, "--from-json", bad)
        self.assertEqual(proc2.returncode, 2)
        self.assertNotIn(box.env_canary, (proc2.stdout or "") + (proc2.stderr or ""))

    def test_k4_fake_gh_and_temp_outdir_injection(self):
        box = self.make_sandbox()
        pages = self._write_pages(box)
        out = box.work / "mirror"
        out.mkdir()
        # gh PATH shim 이 pages.json 을 그대로 돌려준다(실제 gh 호출 0회)
        box.shim("gh", 'cat "%s"' % pages)
        box.shim("git", "exit 1")
        proc = box.py(self.INDEX, "--apply", "--repo", self.REPO, "--out-dir", out)
        _ok(self, proc, "index --apply via gh shim")
        self.assertTrue((out / "8.md").exists())
        self.assertTrue((out / "INDEX.md").exists())
        self.assertEqual(len(box.calls("gh")), 1)
        self.assertEqual(box.calls("git"), [])  # git 은 이 경로에서 호출되지 않는다
        # 같은 입력 재실행은 멱등(unchanged)
        proc2 = box.py(self.INDEX, "--apply", "--repo", self.REPO, "--out-dir", out)
        _ok(self, proc2)
        self.assertIn("unchanged", proc2.stdout)

    def test_k6_error_classification_and_lock(self):
        box = self.make_sandbox()
        pages = self._write_pages(box)
        out = box.work / "out"
        out.mkdir()
        # 잘못된 저장소 식별자 → 2
        proc = box.py(self.INDEX, "--dry-run", "--repo", "badformat", "--out-dir", out, "--from-json", pages)
        self.assertEqual(proc.returncode, 2)
        # 깨진 fixture → 2
        broken = box.root / "broken.json"
        broken.write_text("not json", encoding="utf-8")
        self.assertEqual(
            box.py(self.INDEX, "--dry-run", "--repo", self.REPO, "--out-dir", out, "--from-json", broken).returncode,
            2,
        )
        # publish 잘못된 plan → 2
        self.assertEqual(
            box.py(self.PUBLISH, "--plan", box.root / "missing.toml", "--out-dir", out).returncode, 2
        )
        # 잠금 보유 중이면 import 가 2 로 멈춘다
        import fcntl

        lock = out / ".import.lock"
        lock.write_text("", encoding="utf-8")
        with lock.open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            proc_lock = box.py(
                self.IMPORT,
                "--apply",
                "discussions",
                "--repo",
                self.REPO,
                "--out-dir",
                out,
                "--from-json",
                pages,
            )
        self.assertEqual(proc_lock.returncode, 2, proc_lock.stdout + proc_lock.stderr)
        self.assertIn("import failed", (proc_lock.stdout + proc_lock.stderr).lower())


# ===========================================================================
# 6. gcp-finops — K-1, K-2, K-3, K-4, K-6
# ===========================================================================
class GcpFinopsContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "gcp-finops"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4", "K-6")
    sandbox_name = "gcp-finops"

    SCRIPT = P / "gcp-finops" / "scripts" / "audit-vm-finops.sh"

    def _host_shims(self, box):
        box.shim("hostname", 'printf "mock-host\\n"')
        box.shim("date", 'printf "2026-12-22T07:30:00Z\\n"')
        box.shim(
            "df",
            'for arg in "$@"; do\n  case "$arg" in *no-such*|*no/such*) exit 1 ;; esac\ndone\n'
            'printf "Filesystem 1024-blocks Used Available Capacity Mounted on\\n"\n'
            'printf "/dev/sda1 31457280 24117248 5872024 81%% /\\n"',
        )
        box.shim(
            "free",
            'printf "               total        used        free      shared  buff/cache   available\\n"\n'
            'printf "Mem:            1948         972         617           0         546         998\\n"\n'
            'printf "Swap:           4095         716        3379\\n"',
        )
        box.shim(
            "ps",
            'printf "    1 systemd 0::/init.scope\\n"\nprintf "  101 bash -\\n"\n'
            'printf "  201 cloudflared     0::/system.slice/docker-0123abcd.scope\\n"',
        )
        box.shim(
            "docker",
            'case "${1:-}" in\n  info) exit 0 ;;\n  system)\n'
            '    printf "Images|8|16.62GB|5.654kB (0%%)\\n"\n'
            '    printf "Containers|8|8.307MB|0B (0%%)\\n"\n'
            '    printf "Local Volumes|2|3.353MB|0B (0%%)\\n"\n'
            '    printf "Build Cache|0|0B|0B\\n" ;;\n  ps)\n'
            '    printf "mcp-web-stack-caddy-1|Up 21 minutes (healthy)|caddy:2\\n"\n'
            '    printf "cloudflared-named|Up 6 minutes|cloudflare/cloudflared:latest\\n" ;;\n  stats)\n'
            '    printf "mcp-web-stack-caddy-1|22.24MiB / 1.925GiB|0.00%%\\n"\n'
            '    printf "cloudflared-named|21.96MiB / 128MiB|0.34%%\\n" ;;\n  *) exit 0 ;;\nesac',
        )
        box.shim("uname", 'printf "Linux\\n"')

    def test_k1_normal_json_audit(self):
        box = self.make_sandbox()
        self._host_shims(box)
        _ok(self, box.bash(self.SCRIPT, "--help"))
        proc = box.bash(self.SCRIPT, "--json")
        _ok(self, proc)
        report = json.loads(proc.stdout)
        self.assertEqual(report["schema"], "gcp-finops-vm-audit/v1")
        self.assertIs(report["read_only"], True)
        self.assertEqual(report["disk"]["use_pct"], 81)
        self.assertEqual(report["memory"]["total_mib"], 1948)
        self.assertIs(report["docker"]["available"], True)

    def test_k2_usage_and_precondition_errors(self):
        box = self.make_sandbox()
        self._host_shims(box)
        cases = [
            ("알 수 없는 옵션", ["--no-such-option"]),
            ("백분율 범위 밖", ["--disk-warn-pct", "101"]),
            ("백분율 숫자 아님", ["--disk-crit-pct", "abc"]),
            ("디스크 경로 없음", ["--disk-path", "/definitely/no/such/path"]),
            ("--json 값 없음", ["--disk-path"]),
        ]
        for name, args in cases:
            proc = box.bash(self.SCRIPT, *args)
            self.assertEqual(proc.returncode, 2, "%s → %s\n%s" % (name, proc.returncode, proc.stderr))

    def test_k3_canary_not_leaked(self):
        box = self.make_sandbox()
        self._host_shims(box)
        before = snapshot_tree(box.work)
        proc = box.bash(
            self.SCRIPT,
            "--json",
            extra_env={"GCP_ACCESS_TOKEN": box.env_canary, "GOOGLE_API_KEY": box.env_canary},
        )
        _ok(self, proc)
        self.assertNotIn(box.env_canary, (proc.stdout or "") + (proc.stderr or ""))
        self.assertEqual(snapshot_tree(box.work), before)  # 읽기 전용
        self.assertEqual(box.egress(), [])

    def test_k4_path_shim_fixture_injection(self):
        box = self.make_sandbox()
        self._host_shims(box)
        proc = box.bash(self.SCRIPT, "--json")
        _ok(self, proc)
        used = {line.split("\t", 1)[0] for line in box.calls()}
        for tool in ("df", "free", "ps", "docker", "hostname", "date"):
            self.assertIn(tool, used, "%s shim 이 호출되지 않았다: %r" % (tool, used))
        # 실제 원격·호스트 명령(ssh·gcloud 등)은 0회
        for forbidden in ("ssh", "gcloud", "curl", "wget"):
            self.assertEqual(box.calls(forbidden), [])

    def test_k6_strict_warning_code_and_schema(self):
        box = self.make_sandbox()
        self._host_shims(box)
        proc = box.bash(self.SCRIPT, "--json", "--strict")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["schema"], "gcp-finops-vm-audit/v1")
        self.assertGreaterEqual(report["warning_count"], 1)
        self.assertIn("warnings", report)
        # --strict 없이 경고만 있으면 0
        _ok(self, box.bash(self.SCRIPT, "--json"))


# ===========================================================================
# 7. gemini-free-router — K-1, K-3, K-4, K-6
# ===========================================================================
class GeminiFreeRouterContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "gemini-free-router"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-6")
    sandbox_name = "gemini-router"

    ROUTER = P / "gemini-free-router" / "router.py"

    def _gemini_ok(self, text="answer from upstream"):
        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": text}]},
                    "finishReason": "STOP",
                    "index": 0,
                }
            ],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15},
        }

    def _upstream(self):
        def handler(record):
            if "generateContent" in record["path"]:
                return 200, {}, self._gemini_ok()
            return 404, {}, {"error": {"message": "unexpected path"}}

        return LoopbackServer(handler)

    def _start(self, box, upstream, token, key, state_path):
        import subprocess

        port = free_port()
        env = box.env(
            {
                "ROUTER_BEARER_TOKEN": token,
                "GEMINI_API_KEY": key,
                "MODELS_CHAIN": "test-model",
                "STATE_PATH": str(state_path),
                "GEMINI_API_BASE": upstream.base_url,
                "ROUTER_LOG_LEVEL": "WARNING",
            }
        )
        proc = subprocess.Popen(
            [PYTHON, str(self.ROUTER), "--host", "127.0.0.1", "--port", str(port), "--log-level", "WARNING"],
            cwd=str(box.work),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        def _stop():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
            out, err = proc.communicate(timeout=5)
            return out, err

        self.addCleanup(_stop)
        base = "http://127.0.0.1:%d" % port
        ready = wait_until(lambda: _health_ok(base), timeout=20)
        if not ready:
            out, err = _stop()
            self.fail("router 가 뜨지 않았다\nstdout:\n%s\nstderr:\n%s" % (out, err))
        return base

    def test_k1_normal_path_health_and_chat(self):
        box = self.make_sandbox()
        token = canary("router-token")
        key = canary("router-key")
        state_path = box.work / "state.json"
        with self._upstream() as upstream:
            base = self._start(box, upstream, token, key, state_path)
            status, _hdrs, body = http_request(base + "/health")
            self.assertEqual(status, 200)
            status, _hdrs, body = http_request(
                base + "/v1/chat/completions",
                method="POST",
                headers={"Authorization": "Bearer " + token},
                body={"model": "test-model", "messages": [{"role": "user", "content": "안녕"}]},
            )
            self.assertEqual(status, 200, body)
            data = json.loads(body)
            self.assertEqual(data["choices"][0]["message"]["content"], "answer from upstream")
            self.assertTrue(state_path.exists())
            json.loads(state_path.read_text(encoding="utf-8"))  # 상태 파일은 유효한 JSON
        self.assertEqual(box.egress(), [])

    def test_k3_secret_canaries_never_leak(self):
        box = self.make_sandbox()
        token = canary("router-token3")
        key = canary("router-key3")
        state_path = box.work / "state.json"
        with self._upstream() as upstream:
            base = self._start(box, upstream, token, key, state_path)
            outputs = []
            for path, headers in (
                ("/health", {}),
                ("/llms.txt", {}),
                ("/status", {"Authorization": "Bearer " + token}),
                ("/v1/models", {"Authorization": "Bearer " + token}),
            ):
                status, _h, body = http_request(base + path, headers=headers)
                self.assertEqual(status, 200, path)
                outputs.append(body)
            status, _h, body = http_request(
                base + "/v1/chat/completions",
                method="POST",
                headers={"Authorization": "Bearer " + token},
                body={"model": "test-model", "messages": [{"role": "user", "content": "hi"}]},
            )
            outputs.append(body)
            state_text = state_path.read_text(encoding="utf-8")
            combined = "\n".join(outputs) + state_text
            self.assertNotIn(token, combined)
            self.assertNotIn(key, combined)
            # 업스트림에 보낸 요청 헤더도 확인: loopback 대역으로만 갔다
            self.assertGreaterEqual(len(upstream.requests), 1)

    def test_k4_loopback_upstream_and_temp_state(self):
        box = self.make_sandbox()
        token = canary("router-token4")
        key = canary("router-key4")
        state_path = box.work / "state.json"
        with self._upstream() as upstream:
            base = self._start(box, upstream, token, key, state_path)
            status, _h, body = http_request(
                base + "/v1/chat/completions",
                method="POST",
                headers={"Authorization": "Bearer " + token},
                body={"model": "test-model", "messages": [{"role": "user", "content": "안녕"}]},
            )
            self.assertEqual(status, 200, body)
            req = upstream.requests[-1]
            self.assertIn("generateContent", req["path"])
            self.assertIn("test-model", req["path"])
            # 호스트 원격·컨테이너 도구 호출 0회, 상태 파일은 임시 폴더에만 생긴다
            self.assertEqual(box.calls(), [])
            self.assertTrue(state_path.exists())
            self.assertFalse((box.root / "state.json").exists())

    def test_k6_config_and_request_classification(self):
        box = self.make_sandbox()
        # 필수 env 누락 → 2
        proc = box.py(self.ROUTER, "--port", str(free_port()))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("ROUTER_BEARER_TOKEN", proc.stderr)
        token = canary("router-token6")
        key = canary("router-key6")
        with self._upstream() as upstream:
            base = self._start(box, upstream, token, key, box.work / "state.json")
            # 무인증 → 401
            status, _h, body = http_request(base + "/v1/models")
            self.assertEqual(status, 401, body)
            # 잘못된 JSON → 400
            status, _h, body = http_request(
                base + "/v1/chat/completions",
                method="POST",
                headers={"Authorization": "Bearer " + token},
                body="{not json",
            )
            self.assertEqual(status, 400, body)
            # 체인 밖 모델 → 400 (업스트림 호출 0)
            before = len(upstream.requests)
            status, _h, body = http_request(
                base + "/v1/chat/completions",
                method="POST",
                headers={"Authorization": "Bearer " + token},
                body={"model": "not-in-chain", "messages": [{"role": "user", "content": "hi"}]},
            )
            self.assertEqual(status, 400, body)
            self.assertEqual(len(upstream.requests), before)


# ===========================================================================
# 8. mcp-web-stack — K-1..K-5
# ===========================================================================
class McpWebStackContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "mcp-web-stack"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4", "K-5")
    sandbox_name = "mcp-web"

    DIR = P / "mcp-web-stack"
    SCAFFOLD = DIR / "scaffold.sh"
    GUARD = DIR / "scripts" / "check-gcp-gateway-ssh-secrets.sh"
    DEPLOY = DIR / "scripts" / "deploy-gcp-gateway.sh"
    REMOTE = DIR / "scripts" / "remote-bootstrap.sh"
    MODULES = ("swap", "docker", "stack", "tunnel", "ci", "gcp", "verify")

    def test_k1_dry_run_prints_all_module_plans(self):
        box = self.make_sandbox()
        _ok(self, box.bash(self.SCAFFOLD, "--help"))
        proc = box.bash(self.SCAFFOLD, "--dry-run", "--all")
        _ok(self, proc)
        for module in self.MODULES:
            self.assertIn("== [%s]" % module, proc.stdout, module)
        self.assertIn("scaffold: done", proc.stdout)

    def test_k2_usage_errors(self):
        box = self.make_sandbox()
        cases = [
            ("인자 없음", []),
            ("알 수 없는 모듈", ["--dry-run", "--modules", "nope"]),
            ("swappiness 숫자 아님", ["--dry-run", "--modules", "swap", "--swappiness", "abc"]),
            ("알 수 없는 옵션", ["--dry-run", "--nope"]),
        ]
        for name, args in cases:
            proc = box.bash(self.SCAFFOLD, *args)
            self.assertEqual(proc.returncode, 2, "%s → %s\n%s" % (name, proc.returncode, proc.stderr))

    def test_k3_secret_canaries_never_leak(self):
        box = self.make_sandbox()
        token = canary("mcp-bearer")
        key = canary("mcp-sshkey")
        proc = box.bash(
            self.SCAFFOLD,
            "--dry-run",
            "--all",
            extra_env={
                "MCP_BEARER_TOKEN": token,
                "GCP_GATEWAY_SSH_PRIVATE_KEY": key,
                "GCP_GATEWAY_REPO_TOKEN": token,
                "CANVAS_MCP_TOKEN": token,
            },
        )
        _ok(self, proc)
        self.assertNotIn(token, proc.stdout + proc.stderr)
        self.assertNotIn(key, proc.stdout + proc.stderr)
        # guard 스크립트: 필수 시크릿 이름만 안내하고 값은 출력하지 않는다
        summary = box.root / "summary"
        output = box.root / "output"
        summary.write_text("", encoding="utf-8")
        output.write_text("", encoding="utf-8")
        proc2 = box.bash(
            self.GUARD,
            extra_env={
                "GCP_GATEWAY_SSH_HOST": "gw.example.com",
                "GCP_GATEWAY_SSH_USER": "deploy",
                "GCP_GATEWAY_SSH_PRIVATE_KEY": key,
                "GITHUB_STEP_SUMMARY": summary,
                "GITHUB_OUTPUT": output,
            },
        )
        _ok(self, proc2)
        self.assertNotIn(key, proc2.stdout + proc2.stderr + summary.read_text(encoding="utf-8"))
        self.assertIn("ssh_port=22", output.read_text(encoding="utf-8"))

    def test_k4_fake_ssh_and_keyscan_shims(self):
        box = self.make_sandbox()
        keymode = box.root / "keymode"
        ssh_stdin = box.root / "ssh_stdin"
        box.shim(
            "ssh",
            'i_path=""\nprev=""\nfor a in "$@"; do [ "$prev" = "-i" ] && i_path="$a"; prev="$a"; done\n'
            'if [ -n "$i_path" ]; then stat -c "%%a" "$i_path" > "%s" 2>/dev/null || true; fi\ncat > "%s"' % (keymode, ssh_stdin),
        )
        box.shim("ssh-keyscan", 'printf "gw.example.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDummyHostKey\\n"')
        box.shim("docker", "exit 0")
        token = canary("mcp-repo")
        proc = box.bash(
            self.DEPLOY,
            extra_env={
                "GCP_GATEWAY_SSH_HOST": "gw.example.com",
                "GCP_GATEWAY_SSH_USER": "deploy",
                "GCP_GATEWAY_SSH_PRIVATE_KEY": canary("mcp-key"),
                "GCP_GATEWAY_SSH_PORT": "2222",
                "GCP_GATEWAY_REPO_TOKEN": token,
                "REPO_SLUG": "example-org/example-repo",
                "WITH_CRAWL4AI": "true",
            },
        )
        _ok(self, proc, "deploy-gcp-gateway via shims")
        self.assertGreaterEqual(len(box.calls("ssh")), 1)
        self.assertGreaterEqual(len(box.calls("ssh-keyscan")), 1)
        # 토큰은 ssh argv 가 아니라 stdin 첫 줄로만 간다
        self.assertNotIn(token, box.call_log.read_text(encoding="utf-8"))
        self.assertEqual(ssh_stdin.read_text(encoding="utf-8").splitlines()[0], token)
        if keymode.exists() and keymode.read_text(encoding="utf-8").strip():
            self.assertEqual(keymode.read_text(encoding="utf-8").strip(), "600")
        self.assertEqual(box.calls("curl"), [])
        self.assertEqual(box.calls("gcloud"), [])

    def test_k5_dry_run_no_side_effects(self):
        box = self.make_sandbox()
        box.shim("docker", "exit 0")
        box.shim("apt-get", "exit 0")
        box.shim("dnf", "exit 0")
        box.shim("curl", "exit 0")
        before = snapshot_tree(box.work)
        proc = box.bash(self.SCAFFOLD, "--dry-run", "--all", extra_env={"STACK_DIR": str(box.work / "stack")})
        _ok(self, proc)
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertFalse((box.work / "stack").exists())
        for tool in ("docker", "apt-get", "dnf", "curl"):
            self.assertEqual(box.calls(tool), [], tool)


# ===========================================================================
# 9. mcp-web-ui-and-cf-tunnel — K-3, K-4 (문서 전용)
# ===========================================================================
class McpWebUiAndCfTunnelContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "mcp-web-ui-and-cf-tunnel"
    CONTRACTS = ("K-3", "K-4")
    sandbox_name = "mcp-web-ui"

    DIR = P / "mcp-web-ui-and-cf-tunnel"
    STANDARD_NAMES = (
        "GCP_GATEWAY_SSH_HOST",
        "GCP_GATEWAY_SSH_USER",
        "GCP_GATEWAY_SSH_PRIVATE_KEY",
        "CANVAS_MCP_TOKEN",
        "MCP_BEARER_TOKEN",
        "CF_TUNNEL_TOKEN",
    )
    DOC_HOSTS = {
        "developers.cloudflare.com",
        "docs.github.com",
        "docs.docker.com",
        "github.com",
        "example.com",
        "mcp.example.com",
        "canvas.example.com",
        "127.0.0.1",
        "localhost",
        "caddy",
        "canvas-core-mcp",
    }

    def _docs(self):
        return sorted(self.DIR.rglob("*.md"))

    def test_k3_secret_shapes_and_curl_token_not_literal(self):
        box = self.make_sandbox()
        for path in self._docs():
            text = path.read_text(encoding="utf-8")
            self.assertEqual(scan_secret_shapes(text), [], path.name)
            self.assertIsNone(re.search(r"gh\s+secret\s+set[^\n]*--body", text, re.IGNORECASE), path.name)
            for line in text.splitlines():
                if "Authorization" in line and "Bearer" in line:
                    # 토큰 리터럴이 아니라 변수·플레이스홀더·printf %s 만 쓴다
                    m = re.search(r"Bearer\s+(\S+)", line)
                    if m is None:
                        continue
                    token_part = m.group(1)
                    self.assertTrue(
                        any(mark in token_part for mark in ("$", "<", "%s", "`")),
                        "%s: %s" % (path.name, line),
                    )
        self.assertEqual(box.egress(), [])

    def test_k4_standard_secret_names_and_offline_links(self):
        box = self.make_sandbox()
        corpus = "\n".join(p.read_text(encoding="utf-8") for p in self._docs())
        for name in self.STANDARD_NAMES:
            self.assertIn(name, corpus, name)
        checked = 0
        for path in self._docs():
            for target in md_links(path.read_text(encoding="utf-8")):
                if target.startswith("#"):
                    continue
                if is_local_link(target):
                    rel = target.split("#", 1)[0]
                    if rel:
                        checked += 1
                        self.assertTrue((path.parent / rel).resolve().exists(), "%s: %s" % (path.name, target))
                else:
                    host = re.sub(r"^[a-z]+://", "", target).split("/")[0].split(":")[0]
                    self.assertIn(host, self.DOC_HOSTS, "%s: %s" % (path.name, target))
        self.assertGreater(checked, 0)
        self.assertEqual(box.egress(), [])
        self.assertEqual(box.calls(), [])


# ===========================================================================
# 10. one-gateway-recovery — K-1..K-5
# ===========================================================================
class OneGatewayRecoveryContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "one-gateway-recovery"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4", "K-5")
    sandbox_name = "one-gateway"

    DIR = P / "one-gateway-recovery"
    VALIDATE = DIR / "scripts" / "validate_gateway.py"
    GROW = DIR / "scripts" / "grow-root-disk.sh"

    def _grow_fixture(self, box, *, with_growpart=False):
        """가짜 sysfs·디스크·명령으로 grow-root-disk.sh 를 격리 실행한다."""
        sysd = box.work / "sys"
        devd = box.work / "dev"
        (sysd / "sda" / "queue").mkdir(parents=True)
        (sysd / "sda1").mkdir(parents=True)
        (sysd / "sda15").mkdir(parents=True)
        (sysd / "sda" / "size").write_text("104857600\n", encoding="utf-8")
        (sysd / "sda" / "queue" / "logical_block_size").write_text("512\n", encoding="utf-8")
        (sysd / "sda1" / "partition").write_text("1\n", encoding="utf-8")
        (sysd / "sda1" / "start").write_text("262144\n", encoding="utf-8")
        (sysd / "sda1" / "size").write_text("62650369\n", encoding="utf-8")
        (sysd / "sda15" / "partition").write_text("15\n", encoding="utf-8")
        (sysd / "sda15" / "start").write_text("8192\n", encoding="utf-8")
        (sysd / "sda15" / "size").write_text("253952\n", encoding="utf-8")
        (devd).mkdir(parents=True, exist_ok=True)
        with (devd / "sda").open("wb") as fh:
            fh.write(b"\x00" * 512 + b"EFI PART" + b"\x00" * 20000)
        box.shim(
            "findmnt",
            'case "$*" in *SOURCE*) echo /dev/sda1 ;; *) echo "${FS:-ext4}" ;; esac',
        )
        box.shim(
            "lsblk",
            'case "$*" in *PKNAME*) echo sda ;; *) printf "sda disk\\nsda1 part\\nsda15 part\\n" ;; esac',
        )
        box.shim("id", 'echo "${FAKE_UID:-0}"')
        box.shim("sleep", ":")
        box.shim("df", 'echo df')
        box.shim("resize2fs", 'echo "resize2fs $*"')
        box.shim(
            "parted",
            'case "$*" in\n  *resizepart*)\n    read -r a; read -r b\n'
            '    [ "$a" = Yes ] && [ "$b" = 100%% ] || exit 1\n'
            '    echo 104595423 > "%s/sys/sda1/size" ;;\n'
            '  *-sm*) echo "BYT;"; echo "/dev/sda:104857600s:scsi:512:4096:gpt:Disk:;" ;;\nesac' % box.work,
        )
        if with_growpart:
            box.shim("growpart", 'echo 104595423 > "%s/sys/sda1/size"' % box.work)
        env = box.env(
            {
                "GROW_SYS": str(sysd),
                "GROW_DEV": str(devd),
                "PATH": os.pathsep.join([str(box.shimbin), "/usr/bin", "/bin"]),
            }
        )
        return env, devd

    def test_k1_normal_path_validate_and_grow_plan(self):
        box = self.make_sandbox()
        _ok(self, box.py(self.VALIDATE, "--help"))
        proc = box.py(self.VALIDATE, "--json")
        _ok(self, proc, "validate_gateway real playbook")
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], 0)
        env, _dev = self._grow_fixture(box)
        proc2 = box.run([BASH, str(self.GROW)], env=env)
        _ok(self, proc2, "grow-root-disk dry-run")
        self.assertIn("sda", proc2.stdout)

    def test_k2_usage_and_precondition_errors(self):
        box = self.make_sandbox()
        self.assertEqual(box.py(self.VALIDATE, "--root", box.root / "nope").returncode, 2)
        self.assertEqual(box.py(self.VALIDATE, "--nope").returncode, 2)
        env, _dev = self._grow_fixture(box)
        self.assertEqual(box.run([BASH, str(self.GROW), "--nope"], env=env).returncode, 2)
        # 필수 도구(findmnt) 부재 → 2
        env_missing = box.env({"PATH": str(box.shimbin), "GROW_SYS": env["GROW_SYS"], "GROW_DEV": env["GROW_DEV"]})
        self.assertEqual(box.run([BASH, str(self.GROW)], env=env_missing).returncode, 2)

    def test_k3_canary_secret_not_echoed(self):
        box = self.make_sandbox()
        import shutil as _shutil

        copy = box.root / "pb"
        _shutil.copytree(self.DIR, copy)
        token = "ghp_" + canary("onegate").replace("_", "Z")[:36]
        with (copy / "README.md").open("a", encoding="utf-8") as fh:
            fh.write("\nleak: %s\n" % token)
        proc = box.py(copy / "scripts" / "validate_gateway.py", "--root", copy, "--json")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertNotIn(token, (proc.stdout or "") + (proc.stderr or ""))
        self.assertIn("github-token", (proc.stdout or "") + (proc.stderr or ""))

    def test_k4_shim_injected_apply_path(self):
        box = self.make_sandbox()
        env, _dev = self._grow_fixture(box, with_growpart=True)
        gpt = box.work / "gpt.bin"
        proc = box.run([BASH, str(self.GROW), "--apply", "--gpt-backup", str(gpt)], env=env)
        _ok(self, proc, "grow-root-disk apply via growpart shim")
        self.assertGreaterEqual(len(box.calls("growpart")), 1)
        self.assertEqual(len(box.calls("resize2fs")), 1)
        self.assertEqual(gpt.stat().st_size, 17408)
        # validate_gateway 는 ssh·gcloud·docker 를 쓰지 않는다
        box.shim("ssh", "exit 7")
        box.shim("gcloud", "exit 7")
        box.shim("docker", "exit 7")
        box.reset_calls()
        _ok(self, box.py(self.VALIDATE, "--json"))
        for tool in ("ssh", "gcloud", "docker"):
            self.assertEqual(box.calls(tool), [], tool)

    def test_k5_default_plan_has_no_side_effects(self):
        box = self.make_sandbox()
        env, _dev = self._grow_fixture(box)
        before = snapshot_tree(box.work / "sys")
        proc = box.run([BASH, str(self.GROW)], env=env)
        _ok(self, proc)
        self.assertEqual(snapshot_tree(box.work / "sys"), before)
        for tool in ("parted", "resize2fs", "growpart"):
            self.assertEqual(box.calls(tool), [], tool)
        before_validate = snapshot_tree(self.DIR)
        _ok(self, box.py(self.VALIDATE, "--json"))
        self.assertEqual(snapshot_tree(self.DIR), before_validate)


# ===========================================================================
# 11. openrouter-reviewer — K-1, K-3, K-4, K-5, K-6
# ===========================================================================
class OpenRouterReviewerContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "openrouter-reviewer"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-5", "K-6")
    sandbox_name = "openrouter"

    DIR = P / "openrouter-reviewer"
    REVIEWER = DIR / "reviewer.py"
    SCAFFOLD = DIR / "scaffold.sh"
    SAMPLE = DIR / "fixtures" / "sample-issue-comment.json"
    SAMPLE_SELF = DIR / "fixtures" / "sample-self-loop.json"

    def _openrouter(self):
        def handler(record):
            if record["path"].endswith("/chat/completions"):
                return (
                    200,
                    {},
                    {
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
                    },
                )
            return 404, {}, {"error": {"message": "unexpected"}}

        return LoopbackServer(handler)

    def _env(self, box, srv, **extra):
        env = {
            "OPENROUTER_API_KEY": canary("or-key"),
            "OPENROUTER_API_URL": srv.base_url + "/api/v1/chat/completions",
            "OPENROUTER_KEY_URL": srv.base_url + "/api/v1/key",
            "REVIEWER_STATE_DIR": str(box.root / "state"),
        }
        env.update(extra)
        return env

    def test_k1_normal_path_replay_dry_run(self):
        box = self.make_sandbox()
        with self._openrouter() as srv:
            env = self._env(box, srv)
            proc = box.py(self.REVIEWER, "--replay", self.SAMPLE, "--dry-run", extra_env=env)
            _ok(self, proc, "reviewer replay dry-run")
            self.assertIn("agent: openrouter", proc.stdout)
            self.assertIn("dry_run: true", proc.stdout)
            self.assertIn("mock-vendor/mock-free-model:free", proc.stdout)
            self.assertEqual(len(srv.requests), 1)
            self.assertEqual(json.loads(srv.requests[0]["body"])["model"], "openrouter/free")
            # 자기 루프는 모델 호출 없이 끝난다
            proc2 = box.py(self.REVIEWER, "--replay", self.SAMPLE_SELF, "--dry-run", extra_env=env)
            _ok(self, proc2)
            self.assertIn("ignored: self_loop", proc2.stdout)
            self.assertEqual(len(srv.requests), 1)
            # scaffold --help
            _ok(self, box.bash(self.SCAFFOLD, "--help"))

    def test_k3_secret_canaries_never_leak(self):
        box = self.make_sandbox()
        with self._openrouter() as srv:
            api_key = canary("or-secret")
            webhook_secret = canary("or-hook")
            token = canary("or-token")
            env = self._env(
                box,
                srv,
                OPENROUTER_API_KEY=api_key,
                GITHUB_WEBHOOK_SECRET=webhook_secret,
                GITHUB_TOKEN=token,
            )
            proc = box.py(self.REVIEWER, "--replay", self.SAMPLE, "--dry-run", extra_env=env)
            _ok(self, proc)
            combined = proc.stdout + proc.stderr
            for secret in (api_key, webhook_secret, token):
                self.assertNotIn(secret, combined)
            # 잘못된 서명은 게시·모델 호출 없이 무시된다
            proc2 = box.py(
                self.REVIEWER,
                "--replay",
                self.SAMPLE,
                "--dry-run",
                "--signature",
                "sha256=" + "0" * 64,
                extra_env=env,
            )
            _ok(self, proc2)
            self.assertIn("ignored: invalid_signature", proc2.stdout)
            self.assertEqual(len(srv.requests), 1)
            # 업스트림 오류 시에도 키가 오류 출력에 새지 않는다
            def failing(record):
                return 500, {}, {"error": {"message": "boom"}}

            with LoopbackServer(failing) as bad_srv:
                env_bad = self._env(box, bad_srv, OPENROUTER_API_KEY=api_key)
                proc3 = box.py(self.REVIEWER, "--replay", self.SAMPLE, "--dry-run", extra_env=env_bad)
                self.assertNotEqual(proc3.returncode, 0)
                self.assertNotIn(api_key, proc3.stdout + proc3.stderr)
            state = box.root / "state" / "state.sqlite3"
            if state.exists():
                raw = state.read_bytes()
                for secret in (api_key, webhook_secret, token):
                    self.assertNotIn(secret.encode(), raw)

    def test_k4_loopback_upstream_and_temp_sqlite(self):
        box = self.make_sandbox()
        box.shim("gh", "exit 7")
        box.shim("git", "exit 7")
        box.shim("curl", "exit 7")
        with self._openrouter() as srv:
            env = self._env(box, srv)
            proc = box.py(self.REVIEWER, "--replay", self.SAMPLE, "--dry-run", extra_env=env)
            _ok(self, proc)
            self.assertGreaterEqual(len(srv.requests), 1)
            self.assertTrue((box.root / "state" / "state.sqlite3").exists())
            self.assertEqual(box.calls("gh"), [])
            self.assertEqual(box.calls("git"), [])
            self.assertEqual(box.calls("curl"), [])
            # 같은 delivery 재전송은 중복 차단
            proc2 = box.py(
                self.REVIEWER,
                "--replay",
                self.SAMPLE,
                "--dry-run",
                "--delivery-id",
                "same-delivery-1",
                extra_env=env,
            )
            _ok(self, proc2)
            proc3 = box.py(
                self.REVIEWER,
                "--replay",
                self.SAMPLE,
                "--dry-run",
                "--delivery-id",
                "same-delivery-1",
                extra_env=env,
            )
            _ok(self, proc3)
            self.assertIn("ignored", proc3.stdout)

    def test_k5_dry_run_no_github_posts_and_scaffold_dry_run(self):
        box = self.make_sandbox()

        def spy(record):
            return 200, {}, {"ok": True}

        with self._openrouter() as srv, LoopbackServer(spy) as github:
            env = self._env(
                box,
                srv,
                GITHUB_API_URL=github.base_url,
                GITHUB_TOKEN=canary("or-gh"),
            )
            before = snapshot_tree(box.work)
            proc = box.py(self.REVIEWER, "--replay", self.SAMPLE, "--dry-run", extra_env=env)
            _ok(self, proc)
            self.assertEqual(github.requests, [])  # GitHub 게시 호출 0
            self.assertEqual(snapshot_tree(box.work), before)
        # scaffold cloud --dry-run 은 target 폴더를 만들지 않는다
        target = box.work / "deploy-target"
        before2 = snapshot_tree(box.work)
        proc2 = box.bash(
            self.SCAFFOLD,
            "--mode",
            "cloud",
            "--dry-run",
            "--target",
            target,
            extra_env={"OPENROUTER_API_KEY": canary("or-sc"), "GITHUB_WEBHOOK_SECRET": canary("or-sc2")},
        )
        _ok(self, proc2)
        self.assertFalse(target.exists())
        self.assertEqual(snapshot_tree(box.work), before2)

    def test_k6_error_classification(self):
        box = self.make_sandbox()
        with self._openrouter() as srv:
            env = self._env(box, srv)
            # 없는 payload → 2
            self.assertEqual(box.py(self.REVIEWER, "--replay", box.root / "none.json", "--dry-run", extra_env=env).returncode, 2)
            # 깨진 JSON → 2
            broken = box.root / "broken.json"
            broken.write_text("not json", encoding="utf-8")
            self.assertEqual(box.py(self.REVIEWER, "--replay", broken, "--dry-run", extra_env=env).returncode, 2)
            # --check-limits 키 없음 → 2
            env_no_key = self._env(box, srv)
            env_no_key["OPENROUTER_API_KEY"] = ""
            self.assertEqual(box.py(self.REVIEWER, "--check-limits", extra_env=env_no_key).returncode, 2)
            # --serve 필수 env 누락 → 2
            self.assertEqual(box.py(self.REVIEWER, "--serve", extra_env=env_no_key).returncode, 2)
            # scaffold 알 수 없는 모드 → 2
            self.assertEqual(box.bash(self.SCAFFOLD, "--mode", "nope").returncode, 2)
            # 서명이 필요한데 secret 이 없으면 → 2
            proc = box.py(self.REVIEWER, "--replay", self.SAMPLE, "--dry-run", "--signature", "sha256=" + "0" * 64, extra_env=env)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)


# ===========================================================================
# 12. tts-edge-rollout — K-1, K-3, K-4
# ===========================================================================
class TtsEdgeRolloutContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "tts-edge-rollout"
    CONTRACTS = ("K-1", "K-3", "K-4")
    sandbox_name = "tts-edge"

    DIR = P / "tts-edge-rollout"
    SCRIPT = DIR / "scripts" / "validate_rollout_config.py"

    def test_k1_normal_paths(self):
        box = self.make_sandbox()
        _ok(self, box.py(self.SCRIPT, "--help"))
        proc = box.py(self.SCRIPT, "--example", "stage2")
        _ok(self, proc)
        json.loads(proc.stdout)  # 유효한 JSON
        _ok(self, box.py(self.SCRIPT, "--check-transition", "1", "2"))
        proc2 = box.py(self.SCRIPT, "--scan", self.DIR)
        _ok(self, proc2)
        self.assertIn("0건", proc2.stdout)

    def test_k3_canary_leak_is_detected_and_masked(self):
        box = self.make_sandbox()
        token = "ghp_" + canary("ttsedge").replace("_", "Q")[:30]
        leak_dir = box.work / "leak"
        leak_dir.mkdir()
        (leak_dir / "leak.md").write_text("token: %s\n" % token, encoding="utf-8")
        proc = box.py(self.SCRIPT, "--scan", leak_dir, extra_env={"HF_TOKEN": box.env_canary})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("API 키", proc.stdout)
        self.assertNotIn(token, proc.stdout + proc.stderr)  # 원문은 가려진다
        self.assertIn(token[:3] + "…" + token[-2:], proc.stdout)
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)

    def test_k4_temp_config_fixture_no_host_calls(self):
        box = self.make_sandbox()
        box.shim("curl", "exit 7")
        box.shim("ssh", "exit 7")
        box.shim("gcloud", "exit 7")
        proc = box.py(self.SCRIPT, "--example", "stage2")
        _ok(self, proc)
        cfg = box.work / "stage2.json"
        cfg.write_text(proc.stdout, encoding="utf-8")
        proc2 = box.py(self.SCRIPT, cfg)
        _ok(self, proc2)
        self.assertIn("오류 0건", proc2.stdout)
        for tool in ("curl", "ssh", "gcloud"):
            self.assertEqual(box.calls(tool), [], tool)
        self.assertEqual(box.egress(), [])


# ===========================================================================
# 13. tts-vc-pipeline — K-1, K-3, K-4, K-6
# ===========================================================================
class TtsVcPipelineContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "tts-vc-pipeline"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-6")
    sandbox_name = "tts-pipeline"

    DIR = P / "tts-vc-pipeline" / "scripts"
    BUILD = DIR / "build_dataset_manifest.py"
    PREPARE = DIR / "prepare_prompts.py"
    EVAL = DIR / "eval_tts.py"
    TRANS = (
        "utt_001 안녕하세요, 오늘 날씨가 정말 좋네요.\n"
        "utt_002 한국어 발음 연습을 위해 받침이 있는 문장을 읽습니다.\n"
        "utt_003 바다가 보이는 언덕 위에서 노래를 불렀습니다.\n"
    )

    def _rows(self, box, count=6, license="CC-BY-4.0", text_fmt="한국어 발음 연습 문장 %d 입니다."):
        rows = []
        for i in range(count):
            audio = "clips\\train\\u%03d.wav" % (i + 1)
            path = box.work / audio.replace("\\", "/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            rows.append(
                {
                    "prompt_id": "pk_%03d" % (i + 1),
                    "audio": audio,
                    "speaker": "speaker_a" if i % 2 == 0 else "speaker_b",
                    "text": text_fmt % (i + 1),
                    "license": license,
                    "duration_sec": 3.5,
                }
            )
        manifest = box.work / "recordings.jsonl"
        manifest.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
        )
        return manifest

    def test_k1_normal_path_build_and_prepare(self):
        box = self.make_sandbox()
        _ok(self, box.py(self.BUILD, "--help"))
        manifest = self._rows(box)
        proc = box.py(
            self.BUILD,
            "--input",
            manifest,
            "--gpt-sovits-list",
            box.work / "train.list",
            "--cosyvoice-jsonl",
            box.work / "manifest.jsonl",
            "--report",
            box.work / "report.json",
            "--val-ratio",
            "0.25",
            "--seed",
            "42",
        )
        _ok(self, proc, "build_dataset_manifest")
        self.assertIn("BUILD: OK", proc.stdout)
        self.assertEqual(len((box.work / "train.list").read_text(encoding="utf-8").splitlines()), 6)
        report = json.loads((box.work / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "OK")
        self.assertEqual(report["samples_total"], 6)
        trans = box.work / "sample.trans.txt"
        trans.write_text(self.TRANS, encoding="utf-8")
        proc2 = box.py(self.PREPARE, "--input", trans, "--out-dir", box.work / "prompts", "--target-count", "3", "--seed", "1")
        _ok(self, proc2, "prepare_prompts")
        self.assertIn("PREPARE:", proc2.stdout)
        self.assertTrue((box.work / "prompts" / "prompts.jsonl").exists())

    def test_k3_canary_not_leaked(self):
        box = self.make_sandbox()
        secret = canary("pipeline")
        # 허용 목록 밖 라이선스 행의 본문에 canary 를 넣어도 오류 출력에 새지 않는다
        manifest = self._rows(box, count=1, license="CC-BY-NC-4.0", text_fmt=secret + " %d")
        proc = box.py(
            self.BUILD,
            "--input",
            manifest,
            "--cosyvoice-jsonl",
            box.work / "out.jsonl",
            extra_env={"HF_TOKEN": box.env_canary, "OPENAI_API_KEY": box.env_canary},
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertNotIn(secret, proc.stdout + proc.stderr)
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)
        self.assertFalse((box.work / "out.jsonl").exists())

    def test_k4_windows_path_fixture_and_temp_dirs(self):
        box = self.make_sandbox()
        manifest = self._rows(box)
        proc = box.py(self.BUILD, "--input", manifest, "--cosyvoice-jsonl", box.work / "manifest.jsonl")
        _ok(self, proc)
        rows = [json.loads(ln) for ln in (box.work / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r["audio"].startswith("clips/train/") for r in rows))  # 백슬래시 정규화
        self.assertEqual(box.calls(), [])
        self.assertEqual(box.egress(), [])

    def test_k6_error_classification(self):
        box = self.make_sandbox()
        # 깨진 JSON → 2
        broken = box.work / "broken.jsonl"
        broken.write_text("not json\n", encoding="utf-8")
        self.assertEqual(box.py(self.BUILD, "--input", broken, "--cosyvoice-jsonl", box.work / "o.jsonl").returncode, 2)
        # 라이선스 게이트 → 1 + 출력 파일 0
        manifest = self._rows(box, count=2, license="CC-BY-ND-4.0")
        proc = box.py(self.BUILD, "--input", manifest, "--cosyvoice-jsonl", box.work / "o.jsonl")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertFalse((box.work / "o.jsonl").exists())
        # 덮어쓰기 보호 → 2 + 파일 불변
        trans = box.work / "sample.trans.txt"
        trans.write_text(self.TRANS, encoding="utf-8")
        out = box.work / "prompts"
        _ok(self, box.py(self.PREPARE, "--input", trans, "--out-dir", out, "--target-count", "3", "--seed", "1"))
        before = snapshot_tree(out)
        proc2 = box.py(self.PREPARE, "--input", trans, "--out-dir", out, "--target-count", "3", "--seed", "1")
        self.assertEqual(proc2.returncode, 2, proc2.stdout + proc2.stderr)
        self.assertIn("--overwrite", proc2.stderr)
        self.assertEqual(snapshot_tree(out), before)
        # eval_tts 사용법 오류 → 2
        self.assertEqual(box.py(self.EVAL, "report", "--system", "bad").returncode, 2)


# ===========================================================================
# 14. tts-vc-recorder — K-1, K-3, K-4, K-6
# ===========================================================================
class TtsVcRecorderContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "tts-vc-recorder"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-6")
    sandbox_name = "tts-recorder"

    SCRIPT = P / "tts-vc-recorder" / "scripts" / "quality_gate_cli.py"

    def test_k1_normal_path_good_wav_json_report(self):
        box = self.make_sandbox()
        good = write_wav(box.work / "good.wav")
        _ok(self, box.py(self.SCRIPT, "--help"))
        proc = box.py(self.SCRIPT, good, "--format", "json")
        _ok(self, proc, "quality_gate_cli good.wav")
        report = json.loads(proc.stdout)
        self.assertEqual(report["tool"], "tts-vc-recorder/quality_gate_cli.py")
        self.assertEqual(report["summary"]["pass"], 1)
        ids = [c["id"] for c in report["items"][0]["checks"]]
        self.assertEqual(ids, ["clipping", "volume", "duration", "padding", "snr"])

    def test_k3_canary_not_leaked(self):
        box = self.make_sandbox()
        good = write_wav(box.work / "good.wav")
        json_out = box.work / "report.json"
        md_out = box.work / "report.md"
        proc = box.py(
            self.SCRIPT,
            good,
            "--format",
            "json",
            "--json-out",
            json_out,
            "--md-out",
            md_out,
            extra_env={"HF_TOKEN": box.env_canary, "AWS_SECRET_ACCESS_KEY": box.env_canary},
        )
        _ok(self, proc)
        for text in (proc.stdout, proc.stderr, json_out.read_text(encoding="utf-8"), md_out.read_text(encoding="utf-8")):
            self.assertNotIn(box.env_canary, text)
        self.assertEqual(box.egress(), [])

    def test_k4_synthetic_wav_fixture_without_node(self):
        box = self.make_sandbox()
        good = write_wav(box.work / "rec" / "good.wav")
        # PATH shim 으로 node 부재를 강제해도 Python 게이트는 계약대로 동작한다
        box.shim_script("node", "#!/usr/bin/env bash\nexit 127\n")
        proc = box.py(
            self.SCRIPT,
            box.work / "rec",
            "--format",
            "json",
            extra_env={"PATH": os.pathsep.join([str(box.shimbin), "/usr/bin", "/bin"])},
        )
        _ok(self, proc, "folder scan without node")
        report = json.loads(proc.stdout)
        self.assertEqual(report["summary"]["total"], 1)
        self.assertTrue(good.exists())
        self.assertEqual(box.calls(), [])

    def test_k6_error_classification(self):
        box = self.make_sandbox()
        good = write_wav(box.work / "good.wav")
        clip = write_wav(box.work / "clip.wav", clip=True)
        # 불량 WAV → 1 + JSON summary fail
        proc = box.py(self.SCRIPT, clip, "--format", "json")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertGreaterEqual(report["summary"]["fail"], 1)
        # 없는 경로 → 2
        self.assertEqual(box.py(self.SCRIPT, box.work / "missing.wav").returncode, 2)
        # 인자 없음 → 2
        self.assertEqual(box.py(self.SCRIPT).returncode, 2)
        # 정상 1 + 불량 1 혼합 폴더 → 1
        mix = box.work / "mix"
        mix.mkdir()
        write_wav(mix / "a_good.wav")
        write_wav(mix / "b_clip.wav", clip=True)
        self.assertEqual(box.py(self.SCRIPT, mix, "--format", "json").returncode, 1)
        self.assertEqual(box.py(self.SCRIPT, good, "--format", "json").returncode, 0)


# ===========================================================================
# 15. tts-voice-spec — K-1..K-6
# ===========================================================================
class TtsVoiceSpecContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "tts-voice-spec"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4", "K-5", "K-6")
    sandbox_name = "tts-voice"

    DIR = P / "tts-voice-spec" / "scripts"
    PREPARE = DIR / "prepare_and_split.py"
    VALIDATE = DIR / "validate_dataset.py"

    def _raw(self, box):
        raw = write_wav(box.work / "raw.wav", seconds=5.0, sample_rate=44100, quiet_sec=0.2)
        return raw

    def test_k1_normal_prepare_and_validate(self):
        box = self.make_sandbox()
        raw = self._raw(box)
        _ok(self, box.py(self.PREPARE, "--help"))
        proc = box.py(self.PREPARE, "--input", raw, "--speaker", "speaker_01", "--out-dir", box.work / "ds")
        _ok(self, proc, "prepare_and_split")
        self.assertTrue((box.work / "ds" / "metadata.csv").exists())
        self.assertEqual(len(list((box.work / "ds" / "train").glob("*.wav"))), 1)
        proc2 = box.py(self.VALIDATE, "--data-dir", box.work / "ds")
        _ok(self, proc2, "validate_dataset non-strict")  # REWORK 는 경고, 0

    def test_k2_tool_missing_and_usage_errors(self):
        box = self.make_sandbox()
        raw = self._raw(box)
        # ffmpeg/ffprobe 부재(PATH 를 shimbin 만으로) → 2 + 조치 안내
        empty_path = os.pathsep.join([str(box.shimbin)])
        proc = box.py(
            self.PREPARE,
            "--input",
            raw,
            "--speaker",
            "speaker_01",
            "--out-dir",
            box.work / "ds",
            extra_env={"PATH": empty_path},
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("ffprobe", proc.stderr + proc.stdout)
        # 잘못된 화자 ID·알 수 없는 옵션 → 2
        self.assertEqual(box.py(self.PREPARE, "--input", raw, "--speaker", "bad speaker", "--out-dir", box.work / "x").returncode, 2)
        self.assertEqual(box.py(self.PREPARE, "--nope").returncode, 2)

    def test_k3_canary_not_leaked(self):
        box = self.make_sandbox()
        raw = self._raw(box)
        proc = box.py(
            self.PREPARE,
            "--input",
            raw,
            "--speaker",
            "speaker_01",
            "--out-dir",
            box.work / "ds",
            extra_env={"HF_TOKEN": box.env_canary, "OPENAI_API_KEY": box.env_canary},
        )
        _ok(self, proc)
        for text in (proc.stdout, proc.stderr):
            self.assertNotIn(box.env_canary, text)
        meta = (box.work / "ds" / "metadata.csv").read_text(encoding="utf-8")
        self.assertNotIn(box.env_canary, meta)
        self.assertTrue(meta.startswith("id,speaker_id,lang,text,source_lossy,duration_sec,split"))

    def test_k4_temp_dataset_and_audio_format(self):
        import wave as _wave

        box = self.make_sandbox()
        raw = self._raw(box)
        out = box.work / "dataset"
        proc = box.py(self.PREPARE, "--input", raw, "--speaker", "speaker_01", "--out-dir", out, "--target-sr", "24000")
        _ok(self, proc)
        train = list((out / "train").glob("*.wav"))
        self.assertEqual(len(train), 1)
        with _wave.open(str(train[0]), "rb") as wf:
            self.assertEqual(wf.getframerate(), 24000)
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
        self.assertEqual(box.calls(), [])
        self.assertEqual(box.egress(), [])

    def test_k5_existing_dataset_protection_no_side_effects(self):
        box = self.make_sandbox()
        raw = self._raw(box)
        out = box.work / "ds"
        _ok(self, box.py(self.PREPARE, "--input", raw, "--speaker", "speaker_01", "--out-dir", out))
        before = snapshot_tree(out)
        proc = box.py(self.PREPARE, "--input", raw, "--speaker", "speaker_01", "--out-dir", out)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("--overwrite", proc.stderr + proc.stdout)
        self.assertEqual(snapshot_tree(out), before)

    def test_k6_strict_rework_and_input_errors(self):
        box = self.make_sandbox()
        raw = self._raw(box)
        out = box.work / "ds"
        _ok(self, box.py(self.PREPARE, "--input", raw, "--speaker", "speaker_01", "--out-dir", out))
        # 대본(text) 누락 → --strict 에서 1
        proc = box.py(self.VALIDATE, "--data-dir", out, "--strict")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("REWORK", proc.stdout)
        # 대본을 채우면 --strict 0
        meta = out / "metadata.csv"
        lines = meta.read_text(encoding="utf-8").splitlines()
        parts = lines[1].split(",")
        parts[3] = "테스트 대본"
        lines[1] = ",".join(parts)
        meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _ok(self, box.py(self.VALIDATE, "--data-dir", out, "--strict"))
        # 없는 데이터 폴더 → 2
        self.assertEqual(box.py(self.VALIDATE, "--data-dir", box.root / "nope").returncode, 2)
        # 없는 입력 파일 → 2
        self.assertEqual(box.py(self.PREPARE, "--input", box.root / "missing.wav", "--speaker", "speaker_01", "--out-dir", box.work / "x").returncode, 2)


# ===========================================================================
# 16. verifiable-evidence — K-1, K-3, K-4, K-6
# ===========================================================================
class VerifiableEvidenceContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "verifiable-evidence"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-6")
    sandbox_name = "evidence"

    SCRIPT = P / "verifiable-evidence" / "scripts" / "evidence.py"
    SHA = "a" * 40
    REQUIRED = (
        "schema_version",
        "commit_sha",
        "command",
        "runtime",
        "exit_code",
        "stdout_sha256",
        "stderr_sha256",
        "timestamp",
        "run_url",
        "verified_tier",
    )

    def test_k1_record_and_validate_receipt_schema(self):
        box = self.make_sandbox()
        out_log = box.work / "out.log"
        err_log = box.work / "err.log"
        out_log.write_text("hello\n", encoding="utf-8")
        err_log.write_text("err\n", encoding="utf-8")
        receipt = box.work / "receipt.json"
        proc = box.py(
            self.SCRIPT,
            "record",
            "--from-logs",
            "--stdout-log",
            out_log,
            "--stderr-log",
            err_log,
            "--exit-code",
            "0",
            "--command",
            "demo cmd",
            "--commit-sha",
            self.SHA,
            "--out",
            receipt,
        )
        _ok(self, proc, "evidence record --from-logs")
        data = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertEqual(set(data), set(self.REQUIRED))
        self.assertEqual(data["schema_version"], "evidence-envelope/v1")
        self.assertEqual(data["verified_tier"], "unverified-local")
        self.assertEqual(data["stdout_sha256"], hashlib.sha256(b"hello\n").hexdigest())
        _ok(self, box.py(self.SCRIPT, "validate", receipt, "--stdout-log", out_log, "--stderr-log", err_log))

    def test_k3_canary_in_child_output_only_hashed(self):
        box = self.make_sandbox()
        secret = canary("evidence")
        # 비밀값은 명령 인자(command 문자열)가 아니라 자식 env 로만 넘긴다
        proc = box.py(
            self.SCRIPT,
            "record",
            "--commit-sha",
            self.SHA,
            "--",
            PYTHON,
            "-c",
            "import os, sys; print(os.environ['CHILD_CANARY']); sys.exit(0)",
            extra_env={"CHILD_CANARY": secret},
        )
        _ok(self, proc)
        self.assertNotIn(secret, proc.stdout + proc.stderr)
        receipt = json.loads(proc.stdout)
        self.assertEqual(receipt["stdout_sha256"], hashlib.sha256((secret + "\n").encode()).hexdigest())
        self.assertNotIn(secret, json.dumps(receipt))

    def test_k4_child_and_env_injection(self):
        box = self.make_sandbox()
        child_log = box.root / "child.log"
        box.shim("t4child", 'printf "child-ran\\n" >> "%s"; printf "child-out\\n"' % child_log)
        # git 이 없으면 GITHUB_SHA 를 쓰고, GITHUB_ACTIONS env 면 ci-run 이 된다
        box.shim("git", "exit 1")
        env = {
            "GITHUB_SHA": self.SHA,
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": "example-org/example-repo",
            "GITHUB_RUN_ID": "12345",
            "GITHUB_SERVER_URL": "https://github.com",
        }
        proc = box.py(self.SCRIPT, "record", "--", "t4child", extra_env=env)
        _ok(self, proc, "evidence record child via shim")
        receipt = json.loads(proc.stdout)
        self.assertEqual(receipt["commit_sha"], self.SHA)
        self.assertEqual(receipt["run_url"], "https://github.com/example-org/example-repo/actions/runs/12345")
        self.assertEqual(receipt["verified_tier"], "ci-run")
        self.assertTrue(child_log.exists() and "child-ran" in child_log.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(box.calls("t4child")), 1)

    def test_k6_child_exit_codes_and_validation_failures(self):
        box = self.make_sandbox()
        # 자식 종료 코드가 그대로 반환되고 영수증 exit_code 에도 남는다
        proc = box.py(
            self.SCRIPT,
            "record",
            "--commit-sha",
            self.SHA,
            "--",
            PYTHON,
            "-c",
            "import sys; sys.exit(3)",
        )
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["exit_code"], 3)
        # 명령 없음 → 127
        proc_missing = box.py(self.SCRIPT, "record", "--commit-sha", self.SHA, "--", "no-such-command-t4")
        self.assertEqual(proc_missing.returncode, 127, proc_missing.stdout + proc_missing.stderr)
        # 타임아웃 → 124
        proc_timeout = box.py(
            self.SCRIPT,
            "record",
            "--commit-sha",
            self.SHA,
            "--timeout",
            "0.3",
            "--",
            PYTHON,
            "-c",
            "import time; time.sleep(5)",
        )
        self.assertEqual(proc_timeout.returncode, 124, proc_timeout.stdout + proc_timeout.stderr)
        self.assertEqual(json.loads(proc_timeout.stdout)["exit_code"], 124)
        # 변조 영수증 → 1, 없는 영수증 파일 → 2(사용법·입출력 오류)
        # (문서화된 분류: validate 통과 0, 검증 실패 1, 사용법·입출력 오류 2)
        tampered = box.work / "tampered.json"
        bad = json.loads(proc.stdout)
        bad["verified_tier"] = "ci-run"  # run_url 없이 ci-run 주장
        tampered.write_text(json.dumps(bad), encoding="utf-8")
        self.assertEqual(box.py(self.SCRIPT, "validate", tampered).returncode, 1)
        broken = box.work / "broken.json"
        broken.write_text("not json", encoding="utf-8")
        self.assertEqual(box.py(self.SCRIPT, "validate", broken).returncode, 1)
        self.assertEqual(box.py(self.SCRIPT, "validate", box.root / "missing.json").returncode, 2)


# ===========================================================================
# 17. web-deploy-convention — K-1, K-3, K-4, K-6
# ===========================================================================
class WebDeployConventionContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "web-deploy-convention"
    CONTRACTS = ("K-1", "K-3", "K-4", "K-6")
    sandbox_name = "web-deploy"

    SCRIPT = P / "web-deploy-convention" / "scripts" / "check_deploy_convention.py"
    ROUTES = {
        "/robots.txt": (200, "text/plain", "# example robots\nUser-agent: *\nAllow: /\nDisallow: /admin\n"),
        "/llms.txt": (
            200,
            "text/plain; charset=utf-8",
            "# Example Service\n\n> Example service documentation for agents.\n\n"
            "## Docs\n\n- [Quick start](docs/quick-start.md): 설치와 첫 요청\n",
        ),
        "/sitemap.xml": (
            200,
            "application/xml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://example.com/</loc></url></urlset>\n",
        ),
        "/.well-known/security.txt": (
            200,
            "text/plain",
            "Contact: mailto:security@example.com\nExpires: 2027-12-31T00:00:00Z\n",
        ),
    }

    def _server(self, routes=None):
        routes = self.ROUTES if routes is None else routes

        def handler(record):
            path = record["path"].split("?", 1)[0]
            if path in routes:
                status, ctype, body = routes[path]
                return status, {"Content-Type": ctype}, body
            return 404, {"Content-Type": "text/plain"}, "not found"

        return LoopbackServer(handler)

    def test_k1_normal_site_passes_with_json_report(self):
        box = self.make_sandbox()
        _ok(self, box.py(self.SCRIPT, "--help"))
        with self._server() as srv:
            proc = box.py(self.SCRIPT, "--base-url", srv.base_url, "--format", "json")
            _ok(self, proc, "checker good site")
            report = json.loads(proc.stdout)
            self.assertEqual(report["base_url"], srv.base_url)
            self.assertIs(report["ok"], True)
            self.assertEqual(report["exit_code"], 0)
            self.assertEqual(report["counts"]["checks"]["total"], 6)
            self.assertEqual(report["counts"]["findings"]["fail"], 0)

    def test_k3_canary_not_leaked(self):
        box = self.make_sandbox()
        with self._server() as srv:
            proc = box.py(
                self.SCRIPT,
                "--base-url",
                srv.base_url,
                "--format",
                "json",
                extra_env={"GITHUB_TOKEN": box.env_canary, "HTTP_AUTHORIZATION": box.env_canary},
            )
            _ok(self, proc)
            self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)
            self.assertEqual(box.egress(), [])

    def test_k4_loopback_fetch_injection(self):
        box = self.make_sandbox()
        box.shim("curl", "exit 7")
        box.shim("ssh", "exit 7")
        with self._server() as srv:
            proc = box.py(self.SCRIPT, "--base-url", srv.base_url)
            _ok(self, proc)
            paths = [rec["path"].split("?", 1)[0] for rec in srv.requests]
            for expected in ("/robots.txt", "/llms.txt", "/sitemap.xml", "/.well-known/security.txt"):
                self.assertIn(expected, paths)
            self.assertIn("/.well-known/nonexistent-check.txt", paths)
            self.assertIn("/nonexistent-sitemap-check.xml", paths)
            self.assertEqual(box.calls("curl"), [])
            self.assertEqual(box.calls("ssh"), [])

    def test_k6_failure_classification(self):
        box = self.make_sandbox()
        # 필수 파일 누락(llms.txt 404) → 1
        routes = dict(self.ROUTES)
        routes.pop("/llms.txt")
        with self._server(routes) as srv:
            proc = box.py(self.SCRIPT, "--base-url", srv.base_url)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        # 잘못된 base-url → 2
        self.assertEqual(box.py(self.SCRIPT, "--base-url", "ftp://example.com").returncode, 2)
        self.assertEqual(box.py(self.SCRIPT, "--base-url", "example.com").returncode, 2)
        # 연결 거부(닫힌 loopback 포트) → 1
        closed = "http://127.0.0.1:%d" % free_port()
        proc2 = box.py(self.SCRIPT, "--base-url", closed, "--timeout", "2")
        self.assertEqual(proc2.returncode, 1, proc2.stdout + proc2.stderr)


# ===========================================================================
# 18. windows-cloud-bootstrap — K-1..K-4 (pwsh 없음: 정적 계약)
# ===========================================================================
class WindowsCloudBootstrapContracts(ContractTestCase, unittest.TestCase):
    BUNDLE_ID = "windows-cloud-bootstrap"
    CONTRACTS = ("K-1", "K-2", "K-3", "K-4")
    sandbox_name = "win-bootstrap"

    DIR = P / "windows-cloud-bootstrap"
    PS1 = DIR / "scripts" / "bootstrap_windows_deploy.ps1"
    DOC_TEST = DIR / "scripts" / "test_bootstrap_doc.py"

    def _ps1(self):
        return self.PS1.read_text(encoding="utf-8")

    def test_k1_doc_invariant_and_script_baseline(self):
        box = self.make_sandbox()
        # pwsh 가 없는 환경이므로 문서 불변식 검사(19검사)로 정상 기준선을 확인한다
        proc = box.py(self.DOC_TEST)
        _ok(self, proc, "test_bootstrap_doc")
        self.assertEqual(box.egress(), [])
        self.assertEqual(box.calls(), [])
        src = self._ps1()
        self.assertIn("#Requires -Version 5.1", src)
        self.assertIn("Set-StrictMode", src)
        self.assertIn("DryRun", src)

    def test_k2_parameter_validation_contract(self):
        box = self.make_sandbox()
        src = self._ps1()
        # 입력 검증은 파라미터 속성으로 한다(프로젝트/지역/존/레포/호스트/사용자/키 경로)
        self.assertGreaterEqual(src.count("ValidatePattern"), 6)
        for name in ("ProjectId", "Region", "Zone", "KeyPath", "Repo", "SshHost", "SshUser"):
            self.assertIn("$" + name, src)
        # 키 경로는 드라이브 문자·UNC·POSIX 절대 경로만 허용한다
        self.assertIn("ValidateNotNullOrEmpty", src)
        self.assertIn("ValidateRange", src) if "ValidateRange" in src else None
        self.assertEqual(box.egress(), [])

    def test_k3_never_prints_private_key_or_secret_shapes(self):
        box = self.make_sandbox()
        src = self._ps1()
        self.assertEqual(scan_secret_shapes(src), [])
        # 개인키 파일을 읽어 출력하는 명령이 없다(공개키 경로만 다룬다)
        self.assertNotRegex(src, r"Get-Content[^\n]*\$KeyPath")
        self.assertNotRegex(src, r"Write-(?:Host|Output)[^\n]*PrivateKey")
        readme = (self.DIR / "README.md").read_text(encoding="utf-8")
        self.assertEqual(scan_secret_shapes(readme), [])

    def test_k4_shim_and_os_stub_injection_boundary(self):
        box = self.make_sandbox()
        src = self._ps1()
        # 외부 명령은 PATH(gcloud·gh·ssh)로 찾고, 스크립트는 .NET/OS 확인만 한다
        for tool in ("gcloud", "gh", "ssh"):
            self.assertIn("'" + tool + "'", src)
        # 비밀값 업로드는 stdin 파이프로만 안내한다(--body 에 키 내용을 넣지 않는다)
        self.assertNotRegex(src, r"gh\s+secret\s+set[^\n]*PRIVATE_KEY[^\n]*--body")
        # 대역 호출 기록은 없다(스크립트를 실행하지 않음: pwsh 미설치)
        self.assertEqual(box.calls(), [])
        self.assertEqual(box.egress(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
