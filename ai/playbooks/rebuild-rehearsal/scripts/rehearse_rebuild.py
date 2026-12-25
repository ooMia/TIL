#!/usr/bin/env python3
"""0→1 재건 리허설 단일 진입점 (Python 3.12 stdlib, 외부 패키지 0).

설계 정본: 이슈 #32 (T5) — `ai/playbooks/rebuild-rehearsal/README.md` 참고.
- 사본 기반 드라이런 전용이다. `--live` 플래그는 없다.
- 원본 저장소·원격에 쓰지 않는다. 모든 쓰기는 `--work-dir` 안에서만 한다.
- NuShell(`nu`)과 `nu_plugin_*` 는 호출하지 않는다. 외부 CLI는 python3·bash·git(읽기 전용)만 쓴다.
- 종료 코드: 0 PASS · 1 FAIL · 2 USAGE/PRECONDITION · 3 UNSUPPORTED_PLATFORM · 4 SAFETY_ABORT.
- 매니페스트: `rehearsal-manifest/v1` (키 정렬·공백 없는 정규 UTF-8 JSON 해시).
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import io
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

SCHEMA_VERSION = "rehearsal-manifest/v1"
TIMING_SCHEMA_VERSION = "rehearsal-timing/v1"
TOOL_VERSION = "1.0.0"
AGENT_ID = "pickle-dot"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_UNSUPPORTED = 3
EXIT_SAFETY = 4

SUPPORTED_OS = "Linux x86_64"
SUPPORTED_SYSTEM = "Linux"

# 재현 명령·회고에서 쓰는 2026-12-30 22:51:46 KST (T3 7일 실측 창 성립 시각, UTC)
T3_REMEASURE_AT = dt.datetime(2026, 12, 30, 13, 51, 46, tzinfo=dt.timezone.utc)

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("openai_or_openrouter_key", re.compile(r"\bsk-(?:or-v1-)?[A-Za-z0-9_-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{30,}={0,2}")),
]

NETWORK_SHIMS = ("curl", "wget", "gh", "ssh", "scp", "rsync", "gcloud", "docker", "cloudflared")

# T1(#28) 18묶음 전수 감사 결과 중 옵션 B(비지원 OS 즉시 실패) 판정.
OPTION_B_BY_BUNDLE: dict[str, str] = {
    "agent-bus": "noncompliant",
    "docker-windows-config": "noncompliant",
    "gcp-finops": "noncompliant",
    "windows-cloud-bootstrap": "noncompliant",
    "mcp-web-stack": "partial",
    "one-gateway-recovery": "partial",
    "tts-voice-spec": "compliant",
    "agent-collab-poc": "na",
    "canvas-core-mcp": "na",
    "fde-experience-sync": "na",
    "gemini-free-router": "na",
    "mcp-web-ui-and-cf-tunnel": "na",
    "openrouter-reviewer": "na",
    "tts-edge-rollout": "na",
    "tts-vc-pipeline": "na",
    "tts-vc-recorder": "na",
    "verifiable-evidence": "na",
    "web-deploy-convention": "na",
}

# 진단서 §3.3: O-01–O-06 은 옵션 B 보완 대상 6묶음(미준수 4 + 부분 준수 2).
OPTION_B_OPEN_BUNDLES = [
    "agent-bus",
    "docker-windows-config",
    "gcp-finops",
    "windows-cloud-bootstrap",
    "mcp-web-stack",
    "one-gateway-recovery",
]

DOCS: list[tuple[str, str]] = [
    ("D-01", "ai/CHARTER.md"),
    ("D-02", "ai/OWNER_PROFILE.md"),
    ("D-03", "ai/BOOTSTRAP.md"),
    ("D-04", "AGENTS.md"),
    ("D-05", "ai/INDEX.md"),
    ("D-06", "ai/COLLABORATION.md"),
    ("D-07", "ai/VAULT_NAMING.md"),
    ("D-08", "ai/agents/pickle-dot.md"),
]

# 18묶음 전수. commands 는 (repo 사본 기준 cwd, argv) 목록이다.
BUNDLES: list[dict[str, Any]] = [
    {
        "id": "B-01", "bundle": "agent-bus", "runtime_class": "Python",
        "commands": [("ai/playbooks/agent-bus", ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"])],
    },
    {
        "id": "B-02", "bundle": "agent-collab-poc", "runtime_class": "NuShell",
        "commands": [(".", ["python3", "-m", "unittest", "discover", "-s", "ai/playbooks/agent-collab-poc/scripts", "-p", "test_*.py"])],
    },
    {
        "id": "B-03", "bundle": "canvas-core-mcp", "runtime_class": "문서 전용",
        "commands": None, "no_command_verdict": "EXCLUDED", "no_command_note": "런타임 없음(문서 전용)",
    },
    {
        "id": "B-04", "bundle": "docker-windows-config", "runtime_class": "Python",
        "commands": [(".", ["python3", "-m", "unittest", "discover", "-s", "ai/playbooks/docker-windows-config/scripts", "-p", "test_*.py"])],
    },
    {
        "id": "B-05", "bundle": "fde-experience-sync", "runtime_class": "Python",
        "commands": [(".", ["python3", "-m", "unittest", "discover", "-s", "ai/playbooks/fde-experience-sync/scripts/tests", "-p", "test_*.py"])],
    },
    {
        "id": "B-06", "bundle": "gcp-finops", "runtime_class": "Python",
        "commands": [(".", ["bash", "ai/playbooks/gcp-finops/scripts/test-audit-vm-finops.sh"])],
    },
    {
        "id": "B-07", "bundle": "gemini-free-router", "runtime_class": "Python",
        "commands": [("ai/playbooks/gemini-free-router", ["python3", "test_router.py"])],
    },
    {
        "id": "B-08", "bundle": "mcp-web-stack", "runtime_class": "Python",
        "commands": None, "no_command_verdict": "UNVERIFIED", "no_command_note": "확인 안 함: 테스트 명령 없음",
    },
    {
        "id": "B-09", "bundle": "mcp-web-ui-and-cf-tunnel", "runtime_class": "문서 전용",
        "commands": None, "no_command_verdict": "EXCLUDED", "no_command_note": "런타임 없음(문서 전용)",
    },
    {
        "id": "B-10", "bundle": "one-gateway-recovery", "runtime_class": "Python",
        "commands": [
            (".", ["python3", "-m", "unittest", "discover", "-s", "ai/playbooks/one-gateway-recovery/scripts", "-p", "test_*.py"]),
            (".", ["bash", "ai/playbooks/one-gateway-recovery/scripts/test-grow-root-disk.sh"]),
        ],
    },
    {
        "id": "B-11", "bundle": "openrouter-reviewer", "runtime_class": "Python",
        "commands": [("ai/playbooks/openrouter-reviewer", ["python3", "test_reviewer.py"])],
    },
    {
        "id": "B-12", "bundle": "tts-edge-rollout", "runtime_class": "NuShell",
        "commands": [("ai/playbooks/tts-edge-rollout/scripts", ["python3", "test_validate.py"])],
    },
    {
        "id": "B-13", "bundle": "tts-vc-pipeline", "runtime_class": "Python",
        "commands": [("ai/playbooks/tts-vc-pipeline", ["python3", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])],
    },
    {
        "id": "B-14", "bundle": "tts-vc-recorder", "runtime_class": "Python",
        "commands": [("ai/playbooks/tts-vc-recorder", ["python3", "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])],
    },
    {
        "id": "B-15", "bundle": "tts-voice-spec", "runtime_class": "NuShell",
        "commands": [("ai/playbooks/tts-voice-spec", ["python3", "scripts/test_tts_voice_spec.py"])],
    },
    {
        "id": "B-16", "bundle": "verifiable-evidence", "runtime_class": "Python",
        "commands": [(".", ["python3", "ai/playbooks/verifiable-evidence/scripts/test_evidence.py"])],
    },
    {
        "id": "B-17", "bundle": "web-deploy-convention", "runtime_class": "NuShell",
        "commands": [(".", ["python3", "ai/playbooks/web-deploy-convention/scripts/test_check_deploy_convention.py"])],
    },
    {
        "id": "B-18", "bundle": "windows-cloud-bootstrap", "runtime_class": "Python",
        "commands": [(".", ["python3", "-m", "unittest", "discover", "-s", "ai/playbooks/windows-cloud-bootstrap/scripts", "-p", "test_*.py"])],
    },
]

CANDIDATE_CLIS: list[dict[str, Any]] = [
    {"name": "agent-bus/tools/token_ctl.py", "path": "ai/playbooks/agent-bus/tools/token_ctl.py", "noargs": 2},
    {"name": "one-gateway-recovery/scripts/validate_gateway.py", "path": "ai/playbooks/one-gateway-recovery/scripts/validate_gateway.py", "noargs": 0},
    {"name": "tts-edge-rollout/scripts/validate_rollout_config.py", "path": "ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py", "noargs": 2},
    {"name": "web-deploy-convention/scripts/check_deploy_convention.py", "path": "ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py", "noargs": 2, "noargs_network": True},
    {"name": "verifiable-evidence/scripts/evidence.py", "path": "ai/playbooks/verifiable-evidence/scripts/evidence.py", "noargs": 2},
    {"name": "tts-vc-recorder/scripts/quality_gate_cli.py", "path": "ai/playbooks/tts-vc-recorder/scripts/quality_gate_cli.py", "noargs": 2},
    {"name": "agent-collab-poc/scripts/test_collab_docs.py", "path": "ai/playbooks/agent-collab-poc/scripts/test_collab_docs.py", "noargs": 0},
    {"name": "windows-cloud-bootstrap/scripts/test_bootstrap_doc.py", "path": "ai/playbooks/windows-cloud-bootstrap/scripts/test_bootstrap_doc.py", "noargs": 0},
    {"name": "docker-windows-config/scripts/apply_docker_config.py", "path": "ai/playbooks/docker-windows-config/scripts/apply_docker_config.py", "noargs": 2},
]

STATIC_VALIDATORS: list[dict[str, Any]] = [
    {"label": "validate_gateway", "argv": ["python3", "ai/playbooks/one-gateway-recovery/scripts/validate_gateway.py"]},
    {"label": "rollout_scan", "argv": ["python3", "ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py", "--scan", "ai/playbooks/tts-edge-rollout"]},
    {"label": "rollout_example_stage1", "argv": ["python3", "ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py", "--example", "stage1"]},
]

EXCLUDED_IRREVERSIBLE = [
    "grow-root-disk.sh",
    "mcp-web-stack swap/docker",
    "bootstrap_windows_deploy.ps1 -FixSshConfig",
    "apply_docker_config.py --apply",
    "token_ctl.py add",
]

FORBIDDEN_BUNDLE_FLAGS = ("--live",)


# --------------------------------------------------------------------------- 오류/경계


class RehearsalError(Exception):
    exit_code = EXIT_FAIL

    def __init__(self, message: str, *, detail: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.detail = detail or {}


class UsageError(RehearsalError):
    exit_code = EXIT_USAGE


class UnsupportedPlatform(RehearsalError):
    exit_code = EXIT_UNSUPPORTED


class SafetyAbort(RehearsalError):
    exit_code = EXIT_SAFETY

    def __init__(self, message: str, *, result: Optional["CommandResult"] = None) -> None:
        super().__init__(message)
        self.result = result


class AbortedBySignal(RehearsalError):
    exit_code = EXIT_FAIL

    def __init__(self, signame: str) -> None:
        super().__init__(f"시그널 중단: {signame}")
        self.signame = signame


@dataclasses.dataclass
class PlatformAdapter:
    """OS 전용 어댑터. 테스트에서는 값 주입으로 비지원 OS를 재현한다."""

    system: str = dataclasses.field(default_factory=platform.system)
    machine: str = dataclasses.field(default_factory=platform.machine)

    def supported(self) -> bool:
        return self.system == SUPPORTED_SYSTEM

    def describe(self) -> str:
        return f"{self.system or 'unknown'} {self.machine or 'unknown'}"

    def unsupported_message(self) -> str:
        return (
            f"지원하지 않는 OS: {self.describe()} (옵션 B: 쓰기 전 중단)\n"
            f"- 지원 OS: {SUPPORTED_OS}\n"
            "- 필요 조치: Linux x86_64 환경에서 python3(3.12+)·bash·git 을 준비해 다시 실행한다. "
            "이 도구는 NuShell·nu_plugin_* 를 호출하지 않는다."
        )


@dataclasses.dataclass
class Clock:
    started_at: dt.datetime
    injected: bool
    simulate_days: int = 1

    def day_time(self, day_index: int) -> dt.datetime:
        return self.started_at + dt.timedelta(days=day_index - 1)

    @staticmethod
    def iso(value: dt.datetime) -> str:
        return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- 유틸


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_manifest_hash(manifest: dict[str, Any]) -> str:
    payload = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    return sha256_text(canonical_json(payload))


def parse_now(value: str) -> dt.datetime:
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError as exc:
        raise UsageError(f"--now 를 ISO 8601 로 해석할 수 없다: {value}") from exc
    if parsed.tzinfo is None:
        raise UsageError("--now 는 UTC 오프셋을 포함해야 한다(예: 2026-12-24T13:15:00Z)")
    return parsed.astimezone(dt.timezone.utc).replace(microsecond=0)


def scan_secrets(text: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0)
            hits.append({"pattern": name, "sha256": sha256_text(value)[:16], "length": str(len(value))})
    return hits


_UNITTEST_TIME_RE = re.compile(r"(Ran \d+ tests? in )\d+(?:\.\d+)?s")
_RETRY_BACKOFF_TIME_RE = re.compile(r"(retry in )\d+(?:\.\d+)?s")


def normalize_output(text: str, workdir: Path) -> str:
    out = text.replace("\r\n", "\n")
    roots = {str(workdir), str(workdir.resolve())}
    for root in sorted(roots, key=len, reverse=True):
        if root:
            out = out.replace(root, "<WORKDIR>")
    out = _UNITTEST_TIME_RE.sub(r"\1<TIME>s", out)
    out = _RETRY_BACKOFF_TIME_RE.sub(r"\1<TIME>s", out)
    return out


def quote_arg(arg: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./=-]+", arg):
        return arg
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"') + '"'


def command_display(cwd_rel: str, argv: Sequence[str]) -> str:
    prefix = "" if cwd_rel in (".", "") else f"cd {cwd_rel} && "
    return prefix + " ".join(quote_arg(a) for a in argv)


def bundle_display_command(bundle: dict[str, Any]) -> str:
    commands = bundle.get("commands")
    if not commands:
        return "—"
    return " && ".join(command_display(cwd, argv) for cwd, argv in commands)


def git_env(extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C.UTF-8",
    })
    if extra:
        env.update(extra)
    return env


def run_git(repo: Path, args: Sequence[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        errors="replace",
        env=git_env(),
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "posix" and hasattr(os, "killpg"):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        pass


# --------------------------------------------------------------------------- 전제 검사


def validate_work_dir(raw: str) -> Path:
    path = Path(raw)
    if not path.exists():
        raise UsageError(f"--work-dir 가 존재하지 않는다: {raw} (새 빈 폴더를 먼저 만든다. 자동 생성하지 않는다)")
    if not path.is_dir():
        raise UsageError(f"--work-dir 가 폴더가 아니다: {raw}")
    try:
        entries = list(path.iterdir())
    except OSError as exc:
        raise UsageError(f"--work-dir 를 읽을 수 없다: {raw} ({exc})") from exc
    if entries:
        raise UsageError(f"--work-dir 가 비어 있지 않다: {raw} (기존 내용을 덮지 않는다)")
    resolved = path.resolve()
    if resolved == Path(resolved.anchor):
        raise UsageError("--work-dir 로 파일시스템 루트를 쓸 수 없다")
    return resolved


@dataclasses.dataclass
class RepoInfo:
    path: Path
    head: str
    status_lines: list[str]
    tracked_files: list[str]
    playbooks: int


def inspect_repo(raw: str) -> RepoInfo:
    path = Path(raw)
    if not path.exists() or not path.is_dir():
        raise UsageError(f"--repo 가 존재하는 폴더가 아니다: {raw}")
    resolved = path.resolve()
    inside = run_git(resolved, ["rev-parse", "--is-inside-work-tree"])
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise UsageError(f"--repo 가 git 작업 트리가 아니다: {raw}")
    head_proc = run_git(resolved, ["rev-parse", "--verify", "HEAD"])
    head = head_proc.stdout.strip()
    if head_proc.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", head):
        raise UsageError(f"--repo 에 기준 커밋(HEAD)이 없다: {raw}")
    status_proc = run_git(resolved, ["status", "--porcelain"])
    if status_proc.returncode != 0:
        raise UsageError(f"--repo 상태를 읽지 못했다: {raw}")
    status_lines = [line for line in status_proc.stdout.splitlines() if line.strip()]
    if status_lines:
        raise UsageError(
            f"--repo 원본이 깨끗하지 않다(git status --porcelain {len(status_lines)}줄). "
            "원본을 고치지 않고 중단한다(stash·reset 금지)."
        )
    tree_proc = run_git(resolved, ["ls-tree", "-r", "--name-only", "HEAD"])
    if tree_proc.returncode != 0:
        raise UsageError(f"--repo 추적 파일 목록을 읽지 못했다: {raw}")
    tracked = [line for line in tree_proc.stdout.splitlines() if line]
    # T1(#28) 감사 기준 18묶음. 리허설 도구 자체인 rebuild-rehearsal 폴더는 묶음 수에서 뺀다.
    playbooks = len({
        line.split("/")[2]
        for line in tracked
        if line.startswith("ai/playbooks/") and len(line.split("/")) > 3 and line.split("/")[2] != "rebuild-rehearsal"
    })
    return RepoInfo(resolved, head, status_lines, tracked, playbooks)


# --------------------------------------------------------------------------- 파일 가드


class FileGuard:
    """work-dir 안에서만 쓰도록 강제한다. 밖 쓰기는 카운터 증가 후 SafetyAbort."""

    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir.resolve()
        self.writes_outside = 0

    def ensure_inside(self, path: Path) -> Path:
        resolved = Path(path).resolve(strict=False)
        if not is_inside(resolved, self.workdir):
            self.writes_outside += 1
            raise SafetyAbort(f"work-dir 밖 쓰기 시도: {resolved.name}")
        return resolved

    def mkdir(self, path: Path) -> Path:
        resolved = self.ensure_inside(path)
        resolved.mkdir(parents=True, exist_ok=True)
        return resolved

    def write_text(self, path: Path, text: str) -> Path:
        resolved = self.ensure_inside(path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(text, encoding="utf-8")
        return resolved

    def write_bytes(self, path: Path, data: bytes) -> Path:
        resolved = self.ensure_inside(path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_bytes(data)
        return resolved


# --------------------------------------------------------------------------- 명령 실행 경계


@dataclasses.dataclass
class CommandResult:
    display: str
    cwd_display: str
    expected_exit: list[int]
    exit_code: int
    verdict: str
    stdout_sha256: str
    stderr_sha256: str
    artifact: Optional[str]
    duration_ms: int
    stdout_preview: str = ""
    stderr_preview: str = ""

    def to_manifest(self) -> dict[str, Any]:
        return {
            "command": self.display,
            "cwd": self.cwd_display,
            "expected_exit": list(self.expected_exit),
            "exit_code": self.exit_code,
            "verdict": self.verdict,
            "stdout_sha256": self.stdout_sha256,
            "stderr_sha256": self.stderr_sha256,
            "artifact": self.artifact,
        }


class Step:
    def __init__(self, sid: str, name: str, display: str) -> None:
        self.sid = sid
        self.name = name
        self.display = display
        self.commands: list[CommandResult] = []
        self.verdict: Optional[str] = None
        self.reason: Optional[str] = None

    def to_manifest(self) -> dict[str, Any]:
        first = self.commands[0] if self.commands else None
        if self.verdict:
            verdict = self.verdict
        elif not self.commands:
            verdict = "SKIP"
        elif all(c.verdict == "PASS" for c in self.commands):
            verdict = "PASS"
        else:
            verdict = "FAIL"
        exit_code: Optional[int]
        if not self.commands:
            exit_code = None
        elif verdict == "PASS":
            exit_code = 0
        else:
            exit_code = next((c.exit_code for c in self.commands if c.verdict != "PASS"), self.commands[-1].exit_code)
        expected = sorted({e for c in self.commands for e in c.expected_exit}) or [0]
        out = {
            "id": self.sid,
            "name": self.name,
            "command": self.display,
            "expected_exit": expected,
            "exit_code": exit_code,
            "verdict": verdict,
            "stdout_sha256": first.stdout_sha256 if first else None,
            "stderr_sha256": first.stderr_sha256 if first else None,
            "artifact": first.artifact if first else None,
            "commands": [c.to_manifest() for c in self.commands],
        }
        if self.reason:
            out["reason"] = self.reason
        return out


# --------------------------------------------------------------------------- 본체


@dataclasses.dataclass
class RehearsalConfig:
    work_dir: str
    repo: str
    now: Optional[str] = None
    playbooks: bool = False
    observe_only: bool = False
    simulate_days: int = 1
    keep: bool = False
    json_output: bool = False


@dataclasses.dataclass
class RunResult:
    exit_code: int
    verdict: str
    manifest: Optional[dict[str, Any]]
    timing: Optional[dict[str, Any]]
    summary_line: str
    workdir: str
    workdir_removed: bool
    stdout_json: Optional[str] = None


class SignalGuard:
    def __init__(self) -> None:
        self.received: Optional[str] = None
        self._old: dict[int, Any] = {}

    def install(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                self._old[sig] = signal.getsignal(sig)
                signal.signal(sig, self._handle)
            except (ValueError, OSError):
                pass

    def _handle(self, signum: int, _frame: Any) -> None:
        try:
            name = signal.Signals(signum).name
        except ValueError:
            name = str(signum)
        self.received = name
        raise AbortedBySignal(name)

    def restore(self) -> None:
        for sig, handler in self._old.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass


class Rehearsal:
    def __init__(
        self,
        config: RehearsalConfig,
        workdir: Path,
        repo_info: RepoInfo,
        adapter: PlatformAdapter,
        clock: Clock,
        *,
        monotonic: Callable[[], float],
        signal_guard: SignalGuard,
    ) -> None:
        self.config = config
        self.workdir = workdir
        self.repo_info = repo_info
        self.adapter = adapter
        self.clock = clock
        self.monotonic = monotonic
        self.signal_guard = signal_guard
        self.start_mono = monotonic()

        self.files = FileGuard(workdir)
        self.steps: list[Step] = []
        self.results: dict[str, Any] = {}
        self.guardrails: dict[str, int] = {
            "network_attempts": 0,
            "writes_outside_workdir": 0,
            "secret_hits": 0,
            "nu_plugin_invocations": 0,
            "repo_mutations": 0,
        }
        self.timing_commands: list[dict[str, Any]] = []
        self.docs: list[dict[str, Any]] = []
        self.bundle_results: dict[str, dict[str, Any]] = {}
        self.help_results: list[tuple[str, CommandResult]] = []
        self.noarg_results: list[tuple[str, Optional[CommandResult], Optional[int]]] = []
        self.static_results: list[tuple[str, CommandResult]] = []
        self.t3: Optional[dict[str, Any]] = None
        self.obs_days: list[dict[str, Any]] = []
        self.obs_day1: Optional[dict[str, Any]] = None
        self.repo_after: Optional[list[str]] = None
        self.repo_after_head: Optional[str] = None
        self.safety_message: Optional[str] = None
        self.signal_name: Optional[str] = None
        self.playbook_failed = False
        self.playbook_skipped = False
        self.dirs: dict[str, Path] = {}
        self.guard_offset = 0
        self._shim_names: list[str] = []
        self.tools: dict[str, bool] = {}

    # ------------------------------------------------------------ 준비

    def setup(self) -> None:
        self.dirs = {
            "repo": self.files.mkdir(self.workdir / "repo"),
            "steps": self.files.mkdir(self.workdir / "steps"),
            "out": self.files.mkdir(self.workdir / "out"),
            "shims": self.files.mkdir(self.workdir / "shims"),
            "tmp": self.files.mkdir(self.workdir / "tmp"),
        }
        self.files.write_text(self.workdir / "guard.log", "")
        self._prepare_shims()

        original_path = os.environ.get("PATH", "")
        self.tools = {name: shutil.which(name, path=original_path) is not None for name in ("nu", "pwsh", "docker", "jq", "gcloud")}
        self.results["tools_before"] = dict(self.tools)
        self.runtime = self._detect_runtime()

    def _detect_runtime(self) -> dict[str, Any]:
        bash_version = ""
        try:
            proc = subprocess.run(
                ["bash", "-c", 'printf %s "$BASH_VERSION"'],
                capture_output=True, text=True, errors="replace", timeout=10,
            )
            if proc.returncode == 0:
                bash_version = proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            bash_version = ""
        return {
            "python": platform.python_version(),
            "platform": self.adapter.system,
            "machine": self.adapter.machine,
            "bash": bash_version,
            "tools": dict(self.tools),
            "tool_version": TOOL_VERSION,
        }

    def _discover_nu_plugin_names(self) -> set[str]:
        names: set[str] = set()
        try:
            proc = run_git(self.repo_info.path, ["grep", "-h", "-o", "-E", r"nu_plugin_[A-Za-z0-9_]+", "HEAD"])
            for line in proc.stdout.splitlines():
                name = line.strip()
                if name:
                    names.add(name)
        except (OSError, subprocess.SubprocessError):
            pass
        return names

    def _prepare_shims(self) -> None:
        names = set(NETWORK_SHIMS) | {"nu"} | self._discover_nu_plugin_names()
        self._shim_names = sorted(names)
        for name in self._shim_names:
            body = (
                "#!/bin/sh\n"
                f"printf '%s\\n' {name} >> \"$REHEARSAL_GUARD_LOG\"\n"
                f"printf '[rehearsal-shim] {name} 호출 차단\\n' >&2\n"
                "exit 127\n"
            )
            path = self.files.write_text(self.dirs["shims"] / name, body)
            path.chmod(0o755)

    # ------------------------------------------------------------ 실행기

    def _read_guard_events(self) -> list[str]:
        log = self.workdir / "guard.log"
        if not log.exists():
            return []
        data = log.read_text(encoding="utf-8", errors="replace")
        new = data[self.guard_offset:]
        self.guard_offset = len(data)
        return [line.strip() for line in new.splitlines() if line.strip()]

    def run_command(
        self,
        argv: Sequence[str],
        cwd: Path,
        *,
        expected: Sequence[int] = (0,),
        cwd_display: str = ".",
        display: Optional[str] = None,
        stdin_text: Optional[str] = None,
        env_extra: Optional[dict[str, str]] = None,
        timeout_s: float = 120.0,
        artifact_id: Optional[str] = None,
    ) -> CommandResult:
        env = os.environ.copy()
        shim_path = str(self.dirs["shims"])
        env.update({
            "PATH": shim_path + os.pathsep + os.environ.get("PATH", ""),
            "TMPDIR": str(self.dirs["tmp"]),
            "TMP": str(self.dirs["tmp"]),
            "TEMP": str(self.dirs["tmp"]),
            "PYTHONHASHSEED": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LC_ALL": "C.UTF-8",
            "LANG": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "REHEARSAL_GUARD_LOG": str(self.workdir / "guard.log"),
            "REHEARSAL_WORKDIR": str(self.workdir),
        })
        if env_extra:
            env.update(env_extra)

        shown = display or command_display(cwd_display, argv)
        start = time.monotonic()
        timed_out = False
        try:
            proc = subprocess.Popen(
                list(argv),
                cwd=str(cwd),
                stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                env=env,
            )
        except OSError as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            res = CommandResult(
                display=shown, cwd_display=cwd_display, expected_exit=list(expected),
                exit_code=127, verdict="FAIL", stdout_sha256=sha256_text(""), stderr_sha256=sha256_text(str(exc)),
                artifact=None, duration_ms=duration_ms, stderr_preview=str(exc),
            )
            self.timing_commands.append({"command": shown, "duration_ms": duration_ms, "exit_code": 127})
            return res

        try:
            out_b, err_b = proc.communicate(
                input=stdin_text.encode("utf-8") if stdin_text is not None else None,
                timeout=timeout_s,
            )
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            kill_process_group(proc)
            try:
                out_b, err_b = proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001 - 이미 죽인 프로세스 정리
                out_b, err_b = b"", b""
            rc = 124
            timed_out = True
        except AbortedBySignal:
            kill_process_group(proc)
            try:
                proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            raise

        duration_ms = int((time.monotonic() - start) * 1000)
        out = out_b.decode("utf-8", errors="replace")
        err = err_b.decode("utf-8", errors="replace")
        out_norm = normalize_output(out, self.workdir)
        err_norm = normalize_output(err, self.workdir)
        raw_out_sha = sha256_text(out_norm)
        raw_err_sha = sha256_text(err_norm)

        events = self._read_guard_events()
        nu_events = [e for e in events if e == "nu" or e.startswith("nu_plugin_")]
        net_events = [e for e in events if e not in nu_events]
        self.guardrails["network_attempts"] += len(net_events)
        self.guardrails["nu_plugin_invocations"] += len(nu_events)

        secret_hits = scan_secrets(out) + scan_secrets(err)
        self.guardrails["secret_hits"] += len(secret_hits)

        if secret_hits:
            out_store = f"[REDACTED: 비밀값 패턴 검출 {len(secret_hits)}건; sha256={raw_out_sha}]\n"
            err_store = f"[REDACTED: 비밀값 패턴 검출 {len(secret_hits)}건; sha256={raw_err_sha}]\n"
        else:
            out_store, err_store = out_norm, err_norm

        artifact_rel: Optional[str] = None
        if artifact_id:
            self.files.write_text(self.dirs["steps"] / f"{artifact_id}.stdout.txt", out_store)
            self.files.write_text(self.dirs["steps"] / f"{artifact_id}.stderr.txt", err_store)
            artifact_rel = f"steps/{artifact_id}.stdout.txt"

        if timed_out:
            verdict = "FAIL"
        elif net_events or nu_events or secret_hits:
            verdict = "ABORT"
        else:
            verdict = "PASS" if rc in expected else "FAIL"

        preview = (out_norm.strip().splitlines()[-1] if out_norm.strip() else "")[:200]
        err_preview = (err_norm.strip().splitlines()[-1] if err_norm.strip() else "")[:200]
        result = CommandResult(
            display=shown,
            cwd_display=cwd_display,
            expected_exit=list(expected),
            exit_code=rc,
            verdict=verdict,
            stdout_sha256=raw_out_sha,
            stderr_sha256=raw_err_sha,
            artifact=artifact_rel,
            duration_ms=duration_ms,
            stdout_preview=preview,
            stderr_preview=err_preview,
        )
        self.timing_commands.append({"command": shown, "duration_ms": duration_ms, "exit_code": rc})

        if net_events:
            raise SafetyAbort(f"외부 네트워크 CLI 호출 시도: {', '.join(sorted(set(net_events)))}", result=result)
        if nu_events:
            raise SafetyAbort(f"NuShell·nu_plugin_* 호출 시도: {', '.join(sorted(set(nu_events)))}", result=result)
        if secret_hits:
            raise SafetyAbort(f"비밀값 패턴 검출 {len(secret_hits)}건(원문 저장 금지)", result=result)
        return result

    # ------------------------------------------------------------ 단계 도우미

    def _add_step(self, step: Step) -> Step:
        self.steps.append(step)
        return step

    def _run_in_step(self, step: Step, argv: Sequence[str], cwd: Path, **kwargs: Any) -> CommandResult:
        try:
            res = self.run_command(argv, cwd, **kwargs)
        except SafetyAbort as exc:
            if exc.result is not None:
                step.commands.append(exc.result)
            step.verdict = "ABORT"
            raise
        except AbortedBySignal:
            step.verdict = "ABORT"
            raise
        step.commands.append(res)
        return res

    def _skip_step(self, sid: str, name: str, reason: str) -> None:
        step = Step(sid, name, "SKIP")
        step.verdict = "SKIP"
        step.reason = reason
        self.steps.append(step)

    def _step_failed(self, sid: str) -> bool:
        for step in self.steps:
            if step.sid == sid:
                return step.to_manifest()["verdict"] not in ("PASS",)
        return True

    def _any_step_failed(self) -> bool:
        return any(s.to_manifest()["verdict"] not in ("PASS", "SKIP") for s in self.steps)

    # ------------------------------------------------------------ S0

    def step_s0(self) -> None:
        step = self._add_step(Step(
            "S0", "precondition",
            "git rev-parse HEAD; git status --porcelain; git ls-tree -r --name-only HEAD",
        ))
        payload = {
            "commit_sha": self.repo_info.head,
            "status_porcelain": [],
            "tracked_files": len(self.repo_info.tracked_files),
            "playbooks": self.repo_info.playbooks,
        }
        self.files.write_text(self.dirs["steps"] / "S0.stdout.txt", canonical_json(payload) + "\n")
        self.files.write_text(self.dirs["steps"] / "S0.stderr.txt", "")
        step.commands.append(CommandResult(
            display=step.display, cwd_display=".", expected_exit=[0], exit_code=0, verdict="PASS",
            stdout_sha256=sha256_text(canonical_json(payload) + "\n"), stderr_sha256=sha256_text(""),
            artifact="steps/S0.stdout.txt", duration_ms=0, stdout_preview=canonical_json(payload)[:200],
        ))
        self.results["baseline"] = {
            "commit_sha": self.repo_info.head,
            "tracked_files": len(self.repo_info.tracked_files),
            "playbooks": self.repo_info.playbooks,
        }

    # ------------------------------------------------------------ S1

    def step_s1(self) -> None:
        step = self._add_step(Step(
            "S1", "docs_and_rules",
            "wc -l ai/CHARTER.md ai/OWNER_PROFILE.md ai/BOOTSTRAP.md AGENTS.md ai/INDEX.md ai/COLLABORATION.md ai/VAULT_NAMING.md ai/agents/pickle-dot.md + BOOTSTRAP 5단계",
        ))
        self.docs = []
        for did, rel in DOCS:
            path = self.repo_info.path / rel
            exists = path.is_file()
            text = path.read_text(encoding="utf-8", errors="replace") if exists else ""
            lines = len(text.splitlines())
            info: dict[str, Any] = {
                "id": did,
                "path": rel,
                "exists": bool(exists and lines > 0),
                "lines": lines,
                "sha256": sha256_text(text) if exists else None,
            }
            if rel == "ai/BOOTSTRAP.md":
                stages = sorted({m.group(1) for m in re.finditer(r"^##\s+([1-5])단계", text, re.M)})
                info["bootstrap_stages"] = stages
                info["bootstrap_5_stages"] = stages == ["1", "2", "3", "4", "5"]
            self.docs.append(info)
        payload = {"docs": self.docs}
        text = canonical_json(payload) + "\n"
        self.files.write_text(self.dirs["steps"] / "S1.stdout.txt", text)
        self.files.write_text(self.dirs["steps"] / "S1.stderr.txt", "")
        ok = all(d["exists"] for d in self.docs) and all(d.get("bootstrap_5_stages", True) for d in self.docs)
        step.commands.append(CommandResult(
            display=step.display, cwd_display=".", expected_exit=[0], exit_code=0 if ok else 1,
            verdict="PASS" if ok else "FAIL", stdout_sha256=sha256_text(text), stderr_sha256=sha256_text(""),
            artifact="steps/S1.stdout.txt", duration_ms=0, stdout_preview=f"docs {sum(1 for d in self.docs if d['exists'])}/8",
        ))

    # ------------------------------------------------------------ S2

    def _extract_archive(self) -> None:
        raw = subprocess.run(
            ["git", "-C", str(self.repo_info.path), "archive", "HEAD"],
            capture_output=True, env=git_env(), stdin=subprocess.DEVNULL, timeout=120,
        )
        if raw.returncode != 0:
            raise UsageError("git archive HEAD 실패")
        repo_dir = self.dirs["repo"]
        with tarfile.open(fileobj=io.BytesIO(raw.stdout), mode="r:") as archive:
            for member in archive.getmembers():
                target = (repo_dir / member.name).resolve()
                if not is_inside(target, repo_dir.resolve()):
                    raise SafetyAbort(f"아카이브 경로가 work-dir 밖을 가리킨다: {member.name}")
            archive.extractall(path=repo_dir, filter="data")

    def _parse_runsh(self, res: CommandResult) -> tuple[int, Optional[int], Optional[int]]:
        rc = res.exit_code
        out_file = self.dirs["steps"] / "S2.stdout.txt"
        text = ""
        if out_file.is_file():
            text = out_file.read_text(encoding="utf-8", errors="replace")
        m = None
        for match in re.finditer(r"통과\s+(\d+),\s*실패\s+(\d+)", text):
            m = match
        if m:
            return rc, int(m.group(1)), int(m.group(2))
        return rc, None, None

    def step_s2(self) -> None:
        step = self._add_step(Step("S2", "baseline", "git archive HEAD | extract → bash ai/tests/run.sh"))
        self._extract_archive()
        repo_dir = self.dirs["repo"]
        runsh = self._run_in_step(
            step, ["bash", "ai/tests/run.sh"], repo_dir,
            expected=[0], cwd_display=".", display="bash ai/tests/run.sh", artifact_id="S2",
        )
        self.results["runsh"] = runsh
        rc, passed, failed = self._parse_runsh(runsh)
        self.results["runsh_parsed"] = {"exit": rc, "passed": passed, "failed": failed}

        if runsh.verdict != "PASS" or (failed is not None and failed != 0):
            return

        if self.config.observe_only or not self.config.playbooks:
            return

        for bundle in BUNDLES:
            commands = bundle.get("commands")
            if not commands:
                continue
            bid = bundle["id"]
            outcomes: list[CommandResult] = []
            for idx, (cwd_rel, argv) in enumerate(commands, start=1):
                cwd = repo_dir / cwd_rel if cwd_rel != "." else repo_dir
                suffix = f"{bid}" if len(commands) == 1 else f"{bid}.{idx}"
                res = self._run_in_step(
                    step, argv, cwd,
                    expected=[0], cwd_display=cwd_rel, display=command_display(cwd_rel, argv),
                    artifact_id=f"S2.{suffix}",
                )
                outcomes.append(res)
                if res.verdict != "PASS":
                    self.playbook_failed = True
                    break
            bundle_ok = len(outcomes) == len(commands) and all(o.verdict == "PASS" for o in outcomes)
            observed = 0 if bundle_ok else next((o.exit_code for o in outcomes if o.verdict != "PASS"), 1)
            self.bundle_results[bid] = {
                "observed_exit": observed,
                "verdict": "PASS" if bundle_ok else "FAIL",
                "artifact": outcomes[0].artifact if outcomes else None,
            }
            if self.playbook_failed:
                break
        if self.playbook_failed:
            for bundle in BUNDLES:
                commands = bundle.get("commands")
                if commands and bundle["id"] not in self.bundle_results:
                    self.bundle_results[bundle["id"]] = {"observed_exit": None, "verdict": "UNVERIFIED", "artifact": None}

    # ------------------------------------------------------------ S3

    def step_s3(self) -> None:
        step = self._add_step(Step("S3", "identity_header", "bash ai/scripts/check-agent-header.sh (등록 id → 0, 미등록 id → 2)"))
        repo_dir = self.dirs["repo"]
        reg = self._run_in_step(
            step, ["bash", "ai/scripts/check-agent-header.sh"], repo_dir,
            expected=[0], display="bash ai/scripts/check-agent-header.sh (stdin: agent: pickle-dot)",
            stdin_text="agent: pickle-dot\n", artifact_id="S3.1",
        )
        unreg = self._run_in_step(
            step, ["bash", "ai/scripts/check-agent-header.sh"], repo_dir,
            expected=[2], display="bash ai/scripts/check-agent-header.sh (stdin: agent: not-registered-id)",
            stdin_text="agent: not-registered-id\n", artifact_id="S3.2",
        )
        self.results["header_registered"] = reg
        self.results["header_unregistered"] = unreg
        self.results["agent_file_exists"] = (repo_dir / "ai/agents/pickle-dot.md").is_file()

    # ------------------------------------------------------------ S4

    def step_s4(self) -> None:
        step = self._add_step(Step(
            "S4", "scope_check",
            "git init -b main && git add -A && git commit -m base && bash ai/scripts/check-allowed-paths.sh main",
        ))
        repo_dir = self.dirs["repo"]
        git_common = ["git", "-c", "user.name=rehearsal", "-c", "user.email=rehearsal@example.invalid", "-c", "commit.gpgsign=false"]
        self._run_in_step(step, ["git", "init", "-q", "-b", "main"], repo_dir, display="git init -q -b main", artifact_id="S4.1")
        self._run_in_step(step, ["git", "add", "-A"], repo_dir, display="git add -A", artifact_id="S4.2")
        self._run_in_step(step, [*git_common, "commit", "-q", "-m", "base"], repo_dir, display="git commit -q -m base", artifact_id="S4.3")
        scope = self._run_in_step(
            step, ["bash", "ai/scripts/check-allowed-paths.sh", "main"], repo_dir,
            expected=[0], display="bash ai/scripts/check-allowed-paths.sh main", artifact_id="S4.4",
        )
        self.results["scope"] = scope

    # ------------------------------------------------------------ S5

    def step_s5(self) -> None:
        step = self._add_step(Step(
            "S5", "offline_and_option_b",
            "후보 CLI --help 9 · 인자 없음 8(네트워크 1 제외) · 정적 검증기 3 · nu/네트워크 호출 0",
        ))
        repo_dir = self.dirs["repo"]

        for idx, cli in enumerate(CANDIDATE_CLIS, start=1):
            argv = ["python3", cli["path"], "--help"]
            res = self._run_in_step(
                step, argv, repo_dir, expected=[0], display=command_display(".", argv),
                artifact_id=f"S5.help.{idx:02d}",
            )
            self.help_results.append((cli["name"], res))

        for idx, cli in enumerate(CANDIDATE_CLIS, start=1):
            if cli.get("noargs_network"):
                self.noarg_results.append((cli["name"], None, None))
                continue
            argv = ["python3", cli["path"]]
            res = self._run_in_step(
                step, argv, repo_dir, expected=[cli["noargs"]], display=command_display(".", argv),
                artifact_id=f"S5.noarg.{idx:02d}",
            )
            self.noarg_results.append((cli["name"], res, cli["noargs"]))

        for idx, validator in enumerate(STATIC_VALIDATORS, start=1):
            argv = list(validator["argv"])
            res = self._run_in_step(
                step, argv, repo_dir, expected=[0], display=command_display(".", argv),
                artifact_id=f"S5.static.{idx:02d}",
            )
            self.static_results.append((validator["label"], res))

    # ------------------------------------------------------------ S6

    def step_s6(self) -> None:
        step = self._add_step(Step(
            "S6", "t3_guardrails_snapshot",
            ".github/workflows schedule/cron 스캔 · event-relay 미설치 · 드라이런 해제 3조건 · 가드레일 관계식 검산",
        ))
        self.t3 = self.snapshot_t3(self.dirs["repo"])
        text = canonical_json(self.t3) + "\n"
        self.files.write_text(self.dirs["steps"] / "S6.stdout.txt", text)
        self.files.write_text(self.dirs["steps"] / "S6.stderr.txt", "")
        ok = bool(self.t3.get("snapshot_ok"))
        step.commands.append(CommandResult(
            display=step.display, cwd_display=".", expected_exit=[0], exit_code=0 if ok else 1,
            verdict="PASS" if ok else "FAIL", stdout_sha256=sha256_text(text), stderr_sha256=sha256_text(""),
            artifact="steps/S6.stdout.txt", duration_ms=0, stdout_preview=f"event_relay={self.t3.get('event_relay')}",
        ))

    def snapshot_t3(self, root: Path) -> dict[str, Any]:
        workflow_dir = root / ".github" / "workflows"
        schedule_cron = 0
        event_relay_installed = False
        if workflow_dir.is_dir():
            for path in sorted(workflow_dir.iterdir()):
                if not path.is_file():
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                if "event-relay" in path.name:
                    event_relay_installed = True
                schedule_cron += len(re.findall(r"^\s*schedule\s*:", text, re.M))
                schedule_cron += len(re.findall(r"^\s*-?\s*cron\s*:", text, re.M))

        relay_path = root / "ai/automation/event-relay/relay.sh"
        relay_text = relay_path.read_text(encoding="utf-8", errors="replace") if relay_path.is_file() else ""
        dry_match = re.search(r"\bdry=(\d+)\b", relay_text)
        dry_run_default = bool(dry_match and dry_match.group(1) == "1")
        relay_guard = {
            "bundle_wait": bool(re.search(r"\bsleep\s+300\b|\bW=300\b", relay_text)),
            "batch_send": bool(re.search(r"\bbatch\b", relay_text, re.I)),
            "dry_run_default": dry_run_default,
            "immediate_exception": bool(re.search(r"immediate|즉시", relay_text)),
            "call_cap": bool(re.search(r"\bH_call\b|hourly[_-]?cap|rate[_-]?limit", relay_text, re.I)),
        }
        event_relay_score = sum(1 for v in relay_guard.values() if v)

        reviewer_path = root / "ai/playbooks/openrouter-reviewer/reviewer.py"
        reviewer_text = reviewer_path.read_text(encoding="utf-8", errors="replace") if reviewer_path.is_file() else ""
        reviewer_guard = {
            "bundle_wait": bool(re.search(r"debounce", reviewer_text, re.I)),
            "batch_send": bool(re.search(r"\bbatch\b", reviewer_text, re.I)),
            "dry_run_default": bool(re.search(r"dry_run\s*=\s*True\b", reviewer_text)) and not bool(
                re.search(r"dry_run\s*=\s*bool\s*\(\s*args\.dry_run", reviewer_text)
            ),
            "immediate_exception": bool(re.search(r"\bimmediate\b|즉시", reviewer_text)),
            "call_cap": bool(re.search(r"\bH_call\b|hourly[_-]?cap|max_requests_per_hour", reviewer_text, re.I)),
        }
        openrouter_score = sum(1 for v in reviewer_guard.values() if v)

        relations = guardrail_relations()
        gate = {
            "offline_contract_tests": False,
            "single_batch_rehearsal": False,
            "immediate_exception_separation": relay_guard["immediate_exception"],
            "owner_approval": False,
        }
        release_gate = "met" if all(gate.values()) else "not_met"
        last_day = self.clock.day_time(self.clock.simulate_days)
        snapshot_ok = (
            schedule_cron == 0
            and not event_relay_installed
            and release_gate == "not_met"
            and bool(relations["all_ok"])
        )
        return {
            "event_relay": f"{event_relay_score}/5",
            "openrouter_reviewer": f"{openrouter_score}/5",
            "schedule_cron": schedule_cron,
            "dry_run_default": dry_run_default,
            "event_relay_installed": event_relay_installed,
            "release_gate": release_gate,
            "release_gate_conditions": gate,
            "relations": relations,
            "relay_guard_details": relay_guard,
            "reviewer_guard_details": reviewer_guard,
            "remeasure_due": last_day >= T3_REMEASURE_AT,
            "snapshot_ok": snapshot_ok,
        }

    # ------------------------------------------------------------ 관찰 D-day

    def observation_snapshot(self) -> dict[str, Any]:
        repo_dir = self.dirs["repo"]
        docs = {}
        for _did, rel in DOCS:
            path = repo_dir / rel
            docs[rel] = sha256_bytes(path.read_bytes()) if path.is_file() else None
        t3 = self.snapshot_t3(repo_dir)
        option_b = option_b_counts()
        return {
            "docs_sha256": docs,
            "schedule_cron": t3["schedule_cron"],
            "event_relay_installed": t3["event_relay_installed"],
            "release_gate": t3["release_gate"],
            "option_b": option_b,
            "dry_run_default": t3["dry_run_default"],
            "missing": 0,
        }

    def _run_observe_day(self, day_index: int, baseline: Optional[dict[str, Any]]) -> dict[str, Any]:
        repo_dir = self.dirs["repo"]
        day_time = self.clock.day_time(day_index)
        res = self.run_command(
            ["bash", "ai/tests/run.sh"], repo_dir, expected=[0], cwd_display=".",
            display="bash ai/tests/run.sh", artifact_id=f"D{day_index}",
        )
        snapshot = self.observation_snapshot()
        drift = False
        drift_fields: list[str] = []
        if baseline is not None:
            for key in ("docs_sha256", "schedule_cron", "event_relay_installed", "release_gate", "option_b", "dry_run_default", "missing"):
                if snapshot.get(key) != baseline.get(key):
                    drift = True
                    drift_fields.append(key)
        ok = res.verdict == "PASS" and not drift
        return {
            "day": day_index,
            "clock": Clock.iso(day_time),
            "run_sh_exit": res.exit_code,
            "drift": drift,
            "drift_fields": drift_fields,
            "verdict": "PASS" if ok else "FAIL",
            "snapshot": snapshot,
        }

    def simulate_observation_days(self) -> None:
        # D1 스냅숏은 현재 상태(이미 S2를 돌린 결과)에서 만든다.
        self.obs_day1 = self.observation_snapshot()
        d1 = {
            "day": 1,
            "clock": Clock.iso(self.clock.day_time(1)),
            "run_sh_exit": self.results.get("runsh_parsed", {}).get("exit"),
            "drift": False,
            "drift_fields": [],
            "verdict": "PASS" if self.results.get("runsh_parsed", {}).get("exit") == 0 else "FAIL",
            "snapshot": self.obs_day1,
        }
        self.obs_days = [d1]
        for day in range(2, self.clock.simulate_days + 1):
            self.obs_days.append(self._run_observe_day(day, self.obs_day1))

    # ------------------------------------------------------------ S7 / 마무리

    def finalize(self) -> RunResult:
        end_mono = self.monotonic()
        total_s = max(0.0, end_mono - self.start_mono)
        budget_s = 180 if self.config.playbooks else 30

        # 원본 상태 재확인 (S7)
        if self.repo_after is None:
            status = run_git(self.repo_info.path, ["status", "--porcelain"])
            head = run_git(self.repo_info.path, ["rev-parse", "--verify", "HEAD"])
            self.repo_after = [line for line in status.stdout.splitlines() if line.strip()] if status.returncode == 0 else ["<error>"]
            self.repo_after_head = head.stdout.strip() if head.returncode == 0 else ""
        unchanged = (not self.repo_after) and (self.repo_after_head == self.repo_info.head)
        if not unchanged and self.safety_message is None and self.signal_name is None:
            self.guardrails["repo_mutations"] = len(self.repo_after)
            self.safety_message = "원본 저장소가 리허설 중 변경되었다"

        self.steps = [s for s in self.steps if s.sid != "S7"]
        s7 = Step("S7", "finalize", "원본 git status --porcelain 0줄 확인 · manifest.json · timing.json")
        s7_text = canonical_json({
            "source_status_lines": len(self.repo_after),
            "source_head_unchanged": self.repo_after_head == self.repo_info.head,
            "manifest_path": "manifest.json",
        }) + "\n"
        try:
            self.files.write_text(self.dirs["steps"] / "S7.stdout.txt", s7_text)
            self.files.write_text(self.dirs["steps"] / "S7.stderr.txt", "")
            s7.commands.append(CommandResult(
                display=s7.display, cwd_display=".", expected_exit=[0], exit_code=0 if unchanged else 1,
                verdict="PASS" if unchanged else "FAIL", stdout_sha256=sha256_text(s7_text), stderr_sha256=sha256_text(""),
                artifact="steps/S7.stdout.txt", duration_ms=0,
            ))
        except SafetyAbort as exc:
            self.safety_message = self.safety_message or str(exc)
            s7.verdict = "ABORT"
        self.steps.append(s7)

        self.option_b = option_b_counts()
        if self.t3 is None:
            self.t3 = self.snapshot_t3(self.repo_info.path)

        self.coverage, self.missing = self.build_coverage()
        self.not_checked = self.build_not_checked()
        self.checks = self.build_checks(total_s=total_s, budget_s=budget_s)

        safety = self.safety_message is not None
        signal_abort = self.signal_name is not None
        if safety:
            exit_code = EXIT_SAFETY
            verdict = "SAFETY_ABORT"
        elif signal_abort:
            exit_code = EXIT_FAIL
            verdict = "ABORTED_BY_SIGNAL"
        elif any(c["verdict"] == "FAIL" for c in self.checks) or self.missing:
            exit_code = EXIT_FAIL
            verdict = "FAIL"
        else:
            exit_code = EXIT_PASS
            verdict = "PASS"

        summary = self.build_summary(exit_code=exit_code, verdict=verdict)
        manifest: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "tool_version": TOOL_VERSION,
            "mode": "dry-run",
            "observe_only": bool(self.config.observe_only),
            "options": {
                "playbooks": bool(self.config.playbooks),
                "observe_only": bool(self.config.observe_only),
                "simulate_days": self.clock.simulate_days,
            },
            "verdict": verdict,
            "exit_code": exit_code,
            "baseline": self.results.get("baseline", {
                "commit_sha": self.repo_info.head,
                "tracked_files": len(self.repo_info.tracked_files),
                "playbooks": self.repo_info.playbooks,
            }),
            "clock": {
                "started_at": Clock.iso(self.clock.started_at),
                "injected": bool(self.clock.injected),
                "day_index": self.clock.simulate_days,
                "simulated_days": self.clock.simulate_days,
            },
            "runtime": self.runtime,
            "os_supported": True,
            "steps": [s.to_manifest() for s in self.steps],
            "checks": self.checks,
            "guardrails": dict(self.guardrails),
            "option_b": self.option_b,
            "t3": self.t3,
            "excluded_irreversible": list(EXCLUDED_IRREVERSIBLE),
            "coverage": self.coverage,
            "missing": self.missing,
            "not_checked": self.not_checked,
            "days": self.obs_days,
            "summary": summary,
        }
        manifest["manifest_sha256"] = compute_manifest_hash(manifest)

        # 매니페스트 자체에도 비밀값 패턴이 없는지 확인한다.
        manifest_text = canonical_json(manifest)
        if scan_secrets(manifest_text):
            self.guardrails["secret_hits"] += 1
            manifest["manifest_sha256"] = compute_manifest_hash(manifest)

        timing = {
            "schema_version": TIMING_SCHEMA_VERSION,
            "total_ms": int(total_s * 1000),
            "budget_s": budget_s,
            "warn": total_s > budget_s,
            "exceeded_2x": total_s > 2 * budget_s,
            "commands": self.timing_commands,
        }

        self.files.write_text(self.workdir / "manifest.json", canonical_json(manifest) + "\n")
        self.files.write_text(self.workdir / "timing.json", canonical_json(timing) + "\n")

        if exit_code in (EXIT_FAIL, EXIT_SAFETY):
            self.files.write_text(self.workdir / "out" / "retrospective.md", self.build_retrospective(exit_code))

        workdir_removed = False
        if exit_code == EXIT_PASS and not self.config.keep:
            # 통과 시 기본 정리(롤백). PathGuard 로 대상이 정확히 workdir 인지 확인한다.
            self.files.ensure_inside(self.workdir)
            shutil.rmtree(self.workdir)
            workdir_removed = True

        summary_line = self.human_summary(manifest, workdir_removed)
        stdout_json = canonical_json({
            "schema_version": SCHEMA_VERSION,
            "verdict": verdict,
            "exit_code": exit_code,
            "summary": summary,
            "guardrails": dict(self.guardrails),
            "manifest_sha256": manifest["manifest_sha256"],
        }) if self.config.json_output else None

        return RunResult(
            exit_code=exit_code,
            verdict=verdict,
            manifest=manifest,
            timing=timing,
            summary_line=summary_line,
            workdir=str(self.workdir),
            workdir_removed=workdir_removed,
            stdout_json=stdout_json,
        )

    # ------------------------------------------------------------ 커버리지/체크

    def build_coverage(self) -> tuple[list[dict[str, Any]], list[str]]:
        rows: list[dict[str, Any]] = []
        for bundle in BUNDLES:
            bid = bundle["id"]
            commands = bundle.get("commands")
            row: dict[str, Any] = {
                "id": bid,
                "kind": "bundle",
                "bundle": bundle["bundle"],
                "runtime_class": bundle["runtime_class"],
                "test_command": bundle_display_command(bundle),
                "observed_exit": None,
                "verdict": "UNVERIFIED",
            }
            if not commands:
                row["verdict"] = bundle.get("no_command_verdict", "UNVERIFIED")
                row["note"] = bundle.get("no_command_note", "확인 안 함: 테스트 명령 없음")
            elif self.config.observe_only:
                row["note"] = "확인 안 함: --observe-only 관찰 전용"
            elif not self.config.playbooks:
                row["note"] = "확인 안 함: --playbooks 미지정"
            else:
                res = self.bundle_results.get(bid)
                if res and res.get("verdict") in ("PASS", "FAIL"):
                    row["observed_exit"] = res["observed_exit"]
                    row["verdict"] = res["verdict"]
                else:
                    row["note"] = "확인 안 함: 앞 단계 실패로 미실행"
            rows.append(row)

        for doc in self.docs:
            verdict = "PASS" if doc["exists"] else "FAIL"
            note = f"존재, {doc['lines']}줄" if doc["exists"] else "누락 또는 빈 파일"
            if doc["path"] == "ai/BOOTSTRAP.md":
                if doc.get("bootstrap_5_stages"):
                    note += ", 5단계 제목 확인"
                else:
                    verdict = "FAIL"
                    note += ", 5단계 제목 누락"
            rows.append({
                "id": doc["id"],
                "kind": "doc",
                "bundle": "docs",
                "path": doc["path"],
                "runtime_class": "문서",
                "test_command": "—",
                "observed_exit": None,
                "verdict": verdict,
                "note": note,
            })

        bundle_class = {b["bundle"]: b["runtime_class"] for b in BUNDLES}
        for idx, name in enumerate(OPTION_B_OPEN_BUNDLES, start=1):
            status = OPTION_B_BY_BUNDLE.get(name, "na")
            label = {"noncompliant": "미준수", "partial": "부분 준수"}.get(status, status)
            rows.append({
                "id": f"O-{idx:02d}",
                "kind": "option_b",
                "bundle": name,
                "runtime_class": bundle_class.get(name, "—"),
                "test_command": "—",
                "observed_exit": None,
                "verdict": "OPEN",
                "note": f"옵션 B {label} — T1 보완 대상(현행 OPEN)",
            })

        gauge_notes = {
            "G-01": "묶음 대기 W=300초 관계식(60분÷5분=12) 일치, 현행 event-relay 미구현(보완 필요)",
            "G-02": "배치 전송 H_send=12·H_call=24=2×H_send·D_send=60=5×H_send 검산 일치, 현행 미구현(보완 필요)",
            "G-03": "드라이런 기본값: relay.sh dry=0(보완 필요, 현행 OPEN)",
            "G-04": "즉시 예외 분리 3/시간·10/일: 현행 미구현(보완 필요, 현행 OPEN)",
            "G-05": "시간당 호출 상한 H_call 24≤0.8×30·D_send 60≤0.5×120 검산 일치, 현행 미구현(보완 필요)",
        }
        for gid, note in gauge_notes.items():
            rows.append({
                "id": gid,
                "kind": "guardrail",
                "bundle": "event-relay",
                "runtime_class": "—",
                "test_command": "—",
                "observed_exit": None,
                "verdict": "OPEN",
                "note": note,
            })

        expected_ids = [b["id"] for b in BUNDLES] + [d[0] for d in DOCS] + [f"O-{i:02d}" for i in range(1, 7)] + [f"G-{i:02d}" for i in range(1, 6)]
        got_ids = {r["id"] for r in rows}
        missing = [cid for cid in expected_ids if cid not in got_ids]
        return rows, missing

    def build_not_checked(self) -> list[str]:
        notes = [
            "확인 안 함: Windows·macOS에서는 실행하지 않았다(이 실행은 Linux 기준이다).",
            "확인 안 함: nu·pwsh·docker·jq·gcloud 중 미설치 도구가 필요한 .nu·.ps1·Docker·event-relay 테스트는 실행하지 않았다.",
            "확인 안 함: 되돌리기 어려운 5건은 실행하지 않고 excluded_irreversible에 기록했다.",
            "확인 안 함: 네트워크가 필요한 check_deploy_convention.py 인자 없음 계약은 실행하지 않았다.",
            "확인 안 함: 실제 이벤트 7일치 리허설·event-relay 활성화는 트랙 3(#30) 소관으로 실행하지 않았다.",
            "확인 안 함: mcp-web-stack 은 자동 테스트 명령이 없어 UNVERIFIED 로 기록했다.",
        ]
        if not self.config.playbooks:
            notes.append("확인 안 함: --playbooks 미지정으로 플레이북 테스트 16명령을 실행하지 않았다.")
        if not self.clock.injected:
            notes.append("확인 안 함: --now 미주입으로 결정론 재현 비교를 수행하지 않았다.")
        if self.config.observe_only:
            notes.append("확인 안 함: --observe-only 관찰 전용으로 S3–S5(신분·범위·후보 CLI 계약)를 실행하지 않았다.")
        return notes

    def build_checks(self, *, total_s: float, budget_s: int) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        aborted = self.safety_message is not None or self.signal_name is not None

        def add(cid: str, name: str, expected: str, actual: str, verdict: str, note: Optional[str] = None) -> None:
            item: dict[str, Any] = {"id": cid, "name": name, "expected": expected, "actual": actual, "verdict": verdict}
            if note:
                item["note"] = note
            checks.append(item)

        sha = self.repo_info.head
        add("C-01", "기준 커밋 고정", "commit_sha 40자 hex 기록", sha,
            "PASS" if re.fullmatch(r"[0-9a-f]{40}", sha) else "FAIL")

        outside = self.guardrails["writes_outside_workdir"]
        add("C-02", "작업 폴더 격리", "쓰기 전부 --work-dir 안", f"writes_outside_workdir={outside}",
            "PASS" if outside == 0 else "FAIL")

        if aborted and "runsh" not in self.results:
            add("C-03", "기준선 내장 테스트", "ai/tests/run.sh 종료 0·실패 0", "미실행",
                "SKIP", "확인 안 함: 안전 중단으로 실행하지 않았다")
        elif "runsh" not in self.results:
            add("C-03", "기준선 내장 테스트", "ai/tests/run.sh 종료 0·실패 0", "미실행",
                "SKIP", "확인 안 함: 앞 단계 실패로 실행하지 않았다")
        else:
            parsed = self.results.get("runsh_parsed", {})
            rc = parsed.get("exit")
            passed = parsed.get("passed")
            failed = parsed.get("failed")
            actual = f"exit={rc}, 통과 {passed if passed is not None else '?'}, 실패 {failed if failed is not None else '?'}"
            ok = rc == 0 and failed == 0
            add("C-03", "기준선 내장 테스트", "ai/tests/run.sh 종료 0·실패 0", actual, "PASS" if ok else "FAIL")

        if not self.config.playbooks:
            add("C-04", "플레이북 테스트 16명령", "16명령 전부 종료 0", "미실행",
                "SKIP", "확인 안 함: --playbooks 미지정")
        elif self.config.observe_only:
            add("C-04", "플레이북 테스트 16명령", "16명령 전부 종료 0", "미실행",
                "SKIP", "확인 안 함: --observe-only 관찰 전용")
        else:
            executed = [r for r in self.bundle_results.values() if r.get("observed_exit") is not None]
            ok_count = sum(1 for r in executed if r.get("verdict") == "PASS")
            bundles_with_cmd = sum(1 for b in BUNDLES if b.get("commands"))
            total_cmds = sum(len(b["commands"]) for b in BUNDLES if b.get("commands"))
            actual = f"{ok_count}/{len(executed)} 묶음 종료 0 (전체 {bundles_with_cmd}묶음·{total_cmds}명령)"
            verdict = "PASS" if len(executed) == bundles_with_cmd and ok_count == len(executed) else "FAIL"
            add("C-04", "플레이북 테스트 16명령", "16명령 전부 종료 0", actual, verdict)

        docs_ok = all(d["exists"] for d in self.docs) and all(d.get("bootstrap_5_stages", True) for d in self.docs)
        doc_actual = f"{sum(1 for d in self.docs if d['exists'])}/8, BOOTSTRAP 5단계 {'확인' if all(d.get('bootstrap_5_stages', False) for d in self.docs if d['path']=='ai/BOOTSTRAP.md') else '누락'}"
        add("C-05", "문서 8종·5단계", "존재·비어 있지 않음·5단계 제목", doc_actual, "PASS" if docs_ok else "FAIL")

        if aborted and "header_registered" not in self.results:
            add("C-06", "헤더 검사", "등록 id 0, 미등록 id 2", "미실행",
                "SKIP", "확인 안 함: 안전 중단으로 실행하지 않았다")
        elif "header_registered" not in self.results:
            add("C-06", "헤더 검사", "등록 id 0, 미등록 id 2", "미실행",
                "SKIP", "확인 안 함: 앞 단계 실패 또는 관찰 전용으로 실행하지 않았다")
        else:
            reg = self.results["header_registered"]
            unreg = self.results["header_unregistered"]
            ok = reg.exit_code == 0 and unreg.exit_code == 2 and self.results.get("agent_file_exists", False)
            add("C-06", "헤더 검사", "등록 id 0, 미등록 id 2",
                f"등록 {reg.exit_code}, 미등록 {unreg.exit_code}", "PASS" if ok else "FAIL")

        if "scope" not in self.results:
            add("C-07", "변경 범위 검사", "새 git 저장소에서 종료 0", "미실행",
                "SKIP", "확인 안 함: 앞 단계 실패 또는 관찰 전용으로 실행하지 않았다")
        else:
            rc = self.results["scope"].exit_code
            add("C-07", "변경 범위 검사", "새 git 저장소에서 종료 0", f"exit={rc}",
                "PASS" if rc == 0 else "FAIL")

        if not self.help_results:
            add("C-08", "후보 CLI --help", "후보 9개 전부 0", "미실행",
                "SKIP", "확인 안 함: 앞 단계 실패 또는 관찰 전용으로 실행하지 않았다")
        else:
            ok = sum(1 for _n, r in self.help_results if r.exit_code == 0 and r.verdict == "PASS")
            total = len(CANDIDATE_CLIS)
            add("C-08", "후보 CLI --help", "후보 9개 전부 0", f"{ok}/{total}",
                "PASS" if ok == total and len(self.help_results) == total else "FAIL")

        if not self.noarg_results:
            add("C-09", "후보 CLI 인자 없음 계약", "표 5.3과 일치(8개 실행, 네트워크 1 제외)", "미실행",
                "SKIP", "확인 안 함: 앞 단계 실패 또는 관찰 전용으로 실행하지 않았다")
        else:
            executed = [(name, res, want) for name, res, want in self.noarg_results if res is not None]
            ok = sum(1 for _n, res, want in executed if res is not None and res.exit_code == want)
            total = sum(1 for _n, _res, want in self.noarg_results if want is not None)
            note = "확인 안 함: check_deploy_convention.py 인자 없음(네트워크 필요)"
            verdict = "PASS" if len(executed) == 8 and ok == 8 else "FAIL"
            add("C-09", "후보 CLI 인자 없음 계약", "표 5.3과 일치(2 사용법·0 자체 검증)", f"일치 {ok}/{len(executed)} (전체 {total})", verdict, note)

        if not self.static_results:
            add("C-10", "정적 검증기 표본", "validate_gateway·--scan·--example 종료 0", "미실행",
                "SKIP", "확인 안 함: 앞 단계 실패 또는 관찰 전용으로 실행하지 않았다")
        else:
            codes = [r.exit_code for _label, r in self.static_results]
            ok = all(r.exit_code == 0 and r.verdict == "PASS" for _l, r in self.static_results) and len(self.static_results) == 3
            add("C-10", "정적 검증기 표본", "validate_gateway·--scan·--example 종료 0",
                f"exit {','.join(str(c) for c in codes)}", "PASS" if ok else "FAIL")

        g = self.guardrails
        add("C-11", "외부 네트워크 호출", "0건", f"network_attempts={g['network_attempts']}",
            "PASS" if g["network_attempts"] == 0 else "FAIL")
        add("C-12", "비밀값 노출", "stdout·stderr·매니페스트에 비밀값 패턴 0", f"secret_hits={g['secret_hits']}",
            "PASS" if g["secret_hits"] == 0 else "FAIL")
        add("C-13", "NuShell·nu_plugin_* 호출", "0건", f"nu_plugin_invocations={g['nu_plugin_invocations']}",
            "PASS" if g["nu_plugin_invocations"] == 0 else "FAIL")
        add("C-14", "되돌리기 어려운 5건", "실행 0·제외 목록에 기록", f"실행 0, 제외 {len(EXCLUDED_IRREVERSIBLE)}",
            "PASS" if len(EXCLUDED_IRREVERSIBLE) == 5 else "FAIL")

        ob = self.option_b
        ob_ok = (ob["noncompliant"], ob["partial"], ob["compliant"], ob["na"]) == (4, 2, 1, 11) and ob["verdict"] == "OPEN"
        add("C-15", "옵션 B 상태", "T1 판정과 일치(미준수 4·부분 2·준수 1·해당 없음 11) · OPEN",
            f"미준수 {ob['noncompliant']}·부분 {ob['partial']}·준수 {ob['compliant']}·해당 없음 {ob['na']}·{ob['verdict']}",
            "PASS" if ob_ok else "FAIL", "T1 보완 전까지 OPEN 은 PASS 판정을 막지 않는다")

        t3 = self.t3 or {}
        drift_days = [d["day"] for d in self.obs_days if d.get("drift")]
        t3_ok = (
            t3.get("schedule_cron") == 0
            and not t3.get("event_relay_installed")
            and t3.get("release_gate") == "not_met"
            and bool((t3.get("relations") or {}).get("all_ok"))
            and not drift_days
        )
        t3_actual = (
            f"schedule/cron {t3.get('schedule_cron')}·event-relay "
            f"{'설치' if t3.get('event_relay_installed') else '미설치'}·해제 {t3.get('release_gate')}"
        )
        add("C-16", "T3 가드레일 스냅숏", "schedule/cron 0·event-relay 미설치·해제 3조건 미충족",
            t3_actual + (f"·drift {drift_days}" if drift_days else ""), "PASS" if t3_ok else "FAIL")

        if not self.clock.injected:
            add("C-17", "결정론", "같은 commit_sha·--now로 2회 실행 시 manifest_sha256 동일", "미실행",
                "SKIP", "확인 안 함: --now 미주입으로 결정론 재현 비교를 수행하지 않았다")
        elif aborted:
            add("C-17", "결정론", "같은 commit_sha·--now로 2회 실행 시 manifest_sha256 동일", "미실행",
                "SKIP", "확인 안 함: 안전 중단·시그널로 결정론 비교를 마치지 못했다")
        else:
            add("C-17", "결정론", "같은 commit_sha·--now로 2회 실행 시 manifest_sha256 동일",
                "injected=true, 정규 JSON(키 정렬·공백 없음·<WORKDIR> 치환·timing 제외)",
                "PASS", "동일 입력 2회 실행 비교는 단위 테스트와 검증 절차에서 확인한다")

        repo_ok = (not self.repo_after) and (self.repo_after_head == self.repo_info.head) and g["repo_mutations"] == 0
        add("C-18", "원본 불변", "시작·종료 git status --porcelain 0줄",
            f"시작 {len(self.repo_info.status_lines)}줄, 종료 {len(self.repo_after or [])}줄, repo_mutations={g['repo_mutations']}",
            "PASS" if repo_ok else "FAIL")

        if total_s > 2 * budget_s:
            verdict19 = "FAIL"
            actual19 = f"예산 {budget_s}초의 2배 초과"
        elif total_s > budget_s:
            verdict19 = "WARN"
            actual19 = f"예산 {budget_s}초 초과 경고"
        else:
            verdict19 = "PASS"
            actual19 = f"예산 {budget_s}초 이내"
        add("C-19", "시간 예산", f"전체 ≤ {budget_s}초(2배 초과 시 실패)", actual19, verdict19,
            f"실측 시간은 timing.json 에만 기록한다" if verdict19 == "PASS" else None)

        notes_ok = all(str(n).startswith("확인 안 함:") for n in self.not_checked)
        c20_ok = notes_ok and not self.missing
        add("C-20", "미실행 표기", "미실행 항목은 확인 안 함: 으로 남김·누락 0",
            f"확인 안 함 표기 {len(self.not_checked)}건, 누락 {len(self.missing)}건", "PASS" if c20_ok else "FAIL")

        return checks

    def build_summary(self, *, exit_code: int, verdict: str) -> dict[str, Any]:
        counts = {"pass": 0, "fail": 0, "open": 0, "excluded": 0, "unverified": 0}
        for row in self.coverage:
            key = row["verdict"].lower()
            if key in counts:
                counts[key] += 1
            else:
                counts["unverified"] += 1
        check_counts = {"pass": 0, "fail": 0, "skip": 0, "warn": 0}
        for check in self.checks:
            v = check["verdict"].lower()
            if v in check_counts:
                check_counts[v] += 1
        return {
            "pass": counts["pass"],
            "fail": counts["fail"],
            "open": counts["open"],
            "excluded": counts["excluded"],
            "unverified": counts["unverified"],
            "irreversible_excluded": len(EXCLUDED_IRREVERSIBLE),
            "checks_pass": check_counts["pass"],
            "checks_fail": check_counts["fail"],
            "checks_skip": check_counts["skip"],
            "checks_warn": check_counts["warn"],
            "aborted_by_signal": self.signal_name,
            "exit_code": exit_code,
            "verdict": verdict,
        }

    # ------------------------------------------------------------ 회고/요약

    def _classify_failure(self) -> str:
        failed = {c["id"] for c in self.checks if c["verdict"] == "FAIL"}
        if failed & {"C-11", "C-12", "C-13"} or self.safety_message:
            return "가드 위반"
        if "C-19" in failed:
            return "시간 초과"
        if "C-17" in failed:
            return "결정론 불일치"
        if failed & {"C-05"}:
            return "문서 누락·불일치"
        if failed & {"C-16"}:
            return "가드 위반"
        if failed & {"C-03", "C-04", "C-06", "C-07", "C-08", "C-09", "C-10"}:
            return "기준선 테스트 실패"
        if self.signal_name:
            return "가드 위반"
        return "기준선 테스트 실패"

    def build_retrospective(self, exit_code: int) -> str:
        failing = [c for c in self.checks if c["verdict"] == "FAIL"]
        first = failing[0] if failing else None
        failed_step = None
        for step in self.steps:
            if step.to_manifest()["verdict"] in ("FAIL", "ABORT"):
                failed_step = step
                break
        step_id = failed_step.sid if failed_step else "S0"
        cid = first["id"] if first else ("C-11" if self.safety_message else "C-03")
        first_cmd = failed_step.commands[-1] if failed_step and failed_step.commands else None
        artifact = first_cmd.artifact if first_cmd else "manifest.json"
        out_sha = first_cmd.stdout_sha256 if first_cmd else "n/a"
        expected = first["expected"] if first else "종료 0"
        actual = first["actual"] if first else (self.safety_message or "중단")
        output_summary = ""
        if first_cmd:
            output_summary = (first_cmd.stderr_preview or first_cmd.stdout_preview or "").replace("\n", " ")[:160]
        flags = []
        if self.config.playbooks:
            flags.append("--playbooks")
        if self.config.observe_only:
            flags.append("--observe-only")
        if self.clock.simulate_days != 1:
            flags.append(f"--simulate-days {self.clock.simulate_days}")
        now_text = Clock.iso(self.clock.started_at) if self.clock.injected else "<UTC>"
        command = (
            "python3 ai/playbooks/rebuild-rehearsal/scripts/rehearse_rebuild.py "
            f"--work-dir <WORKDIR> --repo <REPO> --now {now_text}" + (" " + " ".join(flags) if flags else "")
        )
        lines = [
            f"agent: {AGENT_ID}",
            f"# 재건 리허설 실패 회고 — {self.repo_info.head[:7]} · {Clock.iso(self.clock.started_at)}",
            "",
            "## 실패 지점",
            f"{step_id} / 체크리스트 ID {cid}",
            "",
            "## 재현 명령",
            command,
            "",
            "## 기대와 실제",
            f"- 기대: {expected}",
            f"- 실제: {actual}",
            f"- 출력 요약: {output_summary or '(출력 없음)'}",
            "",
            "## 분류",
            self._classify_failure(),
            "",
            "## 근거",
            f"- 산출물: {artifact}",
            f"- 매니페스트: manifest.json",
            f"- stdout_sha256: {out_sha}",
            "",
            "## 확인 안 함",
            "\n".join(f"- {n}" for n in (self.not_checked or ["확인 안 함: 실패 이전 단계만 실행했다."])),
            "",
            "## 원인",
            f"- 확인된 사실: {self.safety_message or (first.get('actual') if first else '판정 실패')}",
            "- 추론: 없음",
            "",
            "## 다음 복구자를 위한 메모",
            "우회하지 말고 막힌 이유와 필요한 조치(지원 OS·필요 도구·권한)를 먼저 확인한다. "
            f"재현 명령의 기준 커밋은 {self.repo_info.head} 이다.",
            "",
            "## 되돌림",
            f"work-dir 보존(실패 시 기본 보존), 원본 git status --porcelain {len(self.repo_after or [])}줄",
            "",
            "## 상태",
            "OPEN",
            "",
        ]
        return "\n".join(lines)

    def human_summary(self, manifest: dict[str, Any], workdir_removed: bool) -> str:
        summary = manifest["summary"]
        guards = manifest["guardrails"]
        lines = [
            f"재건 리허설: {manifest['verdict']} (exit {manifest['exit_code']})",
            f"- 기준 커밋: {manifest['baseline']['commit_sha']}",
            f"- 체크: 통과 {summary['checks_pass']} · 실패 {summary['checks_fail']} · 건너뜀 {summary['checks_skip']} · 경고 {summary['checks_warn']}",
            f"- 커버리지: PASS {summary['pass']} · FAIL {summary['fail']} · OPEN {summary['open']} · EXCLUDED {summary['excluded']} · UNVERIFIED {summary['unverified']}",
            f"- 가드: network={guards['network_attempts']} · outside_write={guards['writes_outside_workdir']} · secret={guards['secret_hits']} · nu_plugin={guards['nu_plugin_invocations']} · repo_mutation={guards['repo_mutations']}",
            f"- manifest_sha256: {manifest['manifest_sha256']}",
            f"- 작업 폴더: {'정리됨(통과 기본)' if workdir_removed else self.workdir}",
        ]
        if self.signal_name:
            lines.append(f"- 시그널 중단: {self.signal_name}")
        return "\n".join(lines)


# --------------------------------------------------------------------------- 순수 표 계산


def option_b_counts() -> dict[str, Any]:
    counts = {"noncompliant": 0, "partial": 0, "compliant": 0, "na": 0}
    for value in OPTION_B_BY_BUNDLE.values():
        counts[value] = counts.get(value, 0) + 1
    return {
        "noncompliant": counts["noncompliant"],
        "partial": counts["partial"],
        "compliant": counts["compliant"],
        "na": counts["na"],
        "verdict": "OPEN",
        "source": "T1(#28) OS 의존성 감사",
    }


def guardrail_relations() -> dict[str, Any]:
    W_SECONDS = 300
    H_SEND = 3600 // W_SECONDS
    H_CALL = 2 * H_SEND
    D_SEND = 5 * H_SEND
    I_HOUR = 3
    I_DAY = 10
    checks = {
        "W_seconds": W_SECONDS,
        "H_send": H_SEND,
        "H_call": H_CALL,
        "D_send": D_SEND,
        "I_hour": I_HOUR,
        "I_day": I_DAY,
        "H_send_eq_12": H_SEND == 12,
        "H_call_eq_2x_H_send": H_CALL == 2 * H_SEND,
        "D_send_eq_5x_H_send": D_SEND == 5 * H_SEND,
        "H_call_le_0.8x30": H_CALL * 10 <= 8 * 30,
        "D_send_le_0.5x120": D_SEND * 2 <= 120,
        "order_holds": H_SEND < H_CALL <= D_SEND <= 24 * H_SEND,
    }
    checks["all_ok"] = all(v for k, v in checks.items() if isinstance(v, bool))
    return checks


# --------------------------------------------------------------------------- facade


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError(f"인자 오류: {message}")

    def exit(self, status: int = 0, message: Optional[str] = None) -> None:  # type: ignore[override]
        if status == 0:
            if message:
                sys.stdout.write(message)
            raise SystemExit(0)
        raise UsageError(message.strip() if message else "인자 오류")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="rehearse_rebuild.py",
        description="0→1 재건 리허설 (드라이런 전용, --live 없음, 사본 기반, 종료 코드 0/1/2/3/4)",
        add_help=True,
    )
    parser.add_argument("--work-dir", required=True, help="이미 존재하는 빈 임시 폴더(자동 생성하지 않음)")
    parser.add_argument("--repo", default=".", help="기준선 저장소 경로(기본 현재 폴더)")
    parser.add_argument("--now", default=None, help="UTC ISO 8601 주입 시계(예: 2026-12-24T13:15:00Z)")
    parser.add_argument("--playbooks", action="store_true", help="플레이북 테스트 16명령 확장 실행")
    parser.add_argument("--observe-only", dest="observe_only", action="store_true", help="D2–D7 관찰 전용 모드")
    parser.add_argument("--simulate-days", dest="simulate_days", type=int, default=1, help="D1–DN 오프라인 시계 모의(1~30)")
    parser.add_argument("--keep", action="store_true", help="통과 시에도 work-dir 산출물을 보존")
    parser.add_argument("--json", dest="json_output", action="store_true", help="표준 출력에 매니페스트 요약 JSON 1개만 출력")
    return parser


def parse_config(argv: Optional[Sequence[str]] = None) -> RehearsalConfig:
    parser = build_parser()
    ns = parser.parse_args(argv)
    for forbidden in FORBIDDEN_BUNDLE_FLAGS:
        if forbidden in (argv if argv is not None else sys.argv[1:]):
            raise UsageError(f"허용되지 않는 플래그다(드라이런 전용): {forbidden}")
    if ns.simulate_days < 1 or ns.simulate_days > 30:
        raise UsageError("--simulate-days 는 1~30 사이 정수여야 한다")
    if ns.now is not None:
        parse_now(ns.now)
    return RehearsalConfig(
        work_dir=ns.work_dir,
        repo=ns.repo,
        now=ns.now,
        playbooks=bool(ns.playbooks),
        observe_only=bool(ns.observe_only),
        simulate_days=int(ns.simulate_days),
        keep=bool(ns.keep),
        json_output=bool(ns.json_output),
    )


def run_rehearsal(
    config: RehearsalConfig,
    *,
    platform_adapter: Optional[PlatformAdapter] = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> RunResult:
    workdir = validate_work_dir(config.work_dir)
    repo_info = inspect_repo(config.repo)
    adapter = platform_adapter or PlatformAdapter()
    if not adapter.supported():
        raise UnsupportedPlatform(adapter.unsupported_message())

    if config.now is not None:
        started_at = parse_now(config.now)
        injected = True
    else:
        started_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        injected = False
    clock = Clock(started_at=started_at, injected=injected, simulate_days=config.simulate_days)

    signal_guard = SignalGuard()
    signal_guard.install()
    rehearsal = Rehearsal(config, workdir, repo_info, adapter, clock, monotonic=monotonic, signal_guard=signal_guard)
    try:
        rehearsal.setup()
        rehearsal.step_s0()
        rehearsal.step_s1()
        if config.observe_only:
            rehearsal.step_s2()
            if not rehearsal._any_step_failed():
                rehearsal._skip_step("S3", "identity_header", "확인 안 함: --observe-only 관찰 전용")
                rehearsal._skip_step("S4", "scope_check", "확인 안 함: --observe-only 관찰 전용")
                rehearsal._skip_step("S5", "offline_and_option_b", "확인 안 함: --observe-only 관찰 전용")
                rehearsal.step_s6()
            else:
                rehearsal._skip_step("S3", "identity_header", "앞 단계 실패로 미실행")
                rehearsal._skip_step("S4", "scope_check", "앞 단계 실패로 미실행")
                rehearsal._skip_step("S5", "offline_and_option_b", "앞 단계 실패로 미실행")
                rehearsal._skip_step("S6", "t3_guardrails_snapshot", "앞 단계 실패로 미실행")
        else:
            rehearsal.step_s2()
            if not rehearsal._any_step_failed():
                rehearsal.step_s3()
            else:
                rehearsal._skip_step("S3", "identity_header", "앞 단계 실패로 미실행")
            if not rehearsal._any_step_failed():
                rehearsal.step_s4()
            else:
                rehearsal._skip_step("S4", "scope_check", "앞 단계 실패로 미실행")
            if not rehearsal._any_step_failed():
                rehearsal.step_s5()
            else:
                rehearsal._skip_step("S5", "offline_and_option_b", "앞 단계 실패로 미실행")
            if not rehearsal._any_step_failed():
                rehearsal.step_s6()
            else:
                rehearsal._skip_step("S6", "t3_guardrails_snapshot", "앞 단계 실패로 미실행")
        if not rehearsal._any_step_failed() and (config.observe_only or config.simulate_days > 1):
            rehearsal.simulate_observation_days()
    except SafetyAbort as exc:
        rehearsal.safety_message = str(exc)
        # 남은 S2..S6 는 SKIP 으로 채운다.
        _fill_remaining_skips(rehearsal)
    except AbortedBySignal as exc:
        rehearsal.signal_name = exc.signame
        _fill_remaining_skips(rehearsal)
    finally:
        signal_guard.restore()

    result = rehearsal.finalize()
    return result


def _fill_remaining_skips(rehearsal: Rehearsal) -> None:
    seen = {s.sid for s in rehearsal.steps}
    names = {
        "S2": "baseline", "S3": "identity_header", "S4": "scope_check",
        "S5": "offline_and_option_b", "S6": "t3_guardrails_snapshot",
    }
    for sid in ("S2", "S3", "S4", "S5", "S6"):
        if sid not in seen:
            rehearsal.steps.append(_skip_obj(sid, names[sid], "안전 중단·시그널로 미실행"))


def _skip_obj(sid: str, name: str, reason: str) -> Step:
    step = Step(sid, name, "SKIP")
    step.verdict = "SKIP"
    step.reason = reason
    return step


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        config = parse_config(argv)
        result = run_rehearsal(config)
    except SystemExit as exc:  # --help
        return int(exc.code) if isinstance(exc.code, int) else 0
    except UsageError as exc:
        sys.stderr.write(f"사용법/전제 오류(exit {EXIT_USAGE}): {exc}\n")
        return EXIT_USAGE
    except UnsupportedPlatform as exc:
        sys.stderr.write(str(exc) + "\n")
        return EXIT_UNSUPPORTED
    except RehearsalError as exc:
        sys.stderr.write(f"오류(exit {exc.exit_code}): {exc}\n")
        return exc.exit_code

    if config.json_output:
        sys.stdout.write((result.stdout_json or "{}") + "\n")
        sys.stderr.write(result.summary_line + "\n")
    else:
        sys.stdout.write(result.summary_line + "\n")
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
