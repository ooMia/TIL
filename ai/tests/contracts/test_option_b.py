# -*- coding: utf-8 -*-
"""T4 오프라인 계약 테스트 — 옵션 B(비지원 OS 즉시 실패) 7묶음 × 4항목 = 28검사.

설계 정본 §6(옵션 B 검증 계약)의 필수 4항목을 묶음마다 하나씩 검사한다.
  B-1 즉시 종료: 파일 쓰기·원격 실행·하위 프로세스보다 먼저 종료
  B-2 고정 코드: 종료 코드 3 (도구 부재 준수 묶음 tts-voice-spec 은 2)
  B-3 안내 출력: 지원 OS/도구 목록 + 필요한 조치 1줄 이상(stderr, 비밀값 0)
  B-4 부작용 0: 파일 스냅샷 동일, 원격·명령 기록 대역 호출 0회

현재 상태(설계 §6 기준): 준수 1(`tts-voice-spec`) · 보완 대상 6
(`agent-bus`·`docker-windows-config`·`gcp-finops`·`windows-cloud-bootstrap` 미준수,
`mcp-web-stack`·`one-gateway-recovery` 부분 준수).

보완 대상 6묶음의 검사는 **계약 자체를 단언**하고 `@unittest.expectedFailure` 로 표시한다.
가드가 구현되면 해당 검사는 "unexpected success"로 드러나며 표식을 제거하면 된다.
지금 통과하는 항목(B-4 드라이런 부작용 0 등)은 표식을 달지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import unittest

from harness import (
    BASH,
    PLAYBOOKS,
    PYTHON,
    ContractTestCase,
    canary,
    snapshot_tree,
    write_wav,
)

P = PLAYBOOKS
WindowsUnsupported = unittest.expectedFailure  # 의미 표시용 별칭


# ---------------------------------------------------------------------------
# 도우미
# ---------------------------------------------------------------------------
def _grow_fixture(box):
    """grow-root-disk.sh 격리 fixture (K-4 와 같은 구조)."""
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
    devd.mkdir(parents=True, exist_ok=True)
    with (devd / "sda").open("wb") as fh:
        fh.write(b"\x00" * 512 + b"EFI PART" + b"\x00" * 20000)
    box.shim("findmnt", 'case "$*" in *SOURCE*) echo /dev/sda1 ;; *) echo ext4 ;; esac')
    box.shim("lsblk", 'case "$*" in *PKNAME*) echo sda ;; *) printf "sda disk\\nsda1 part\\nsda15 part\\n" ;; esac')
    box.shim("id", "echo 0")
    box.shim("sleep", ":")
    box.shim("df", "echo df")
    box.shim("resize2fs", 'echo "resize2fs $*"')
    box.shim("parted", "exit 0")
    env = box.env(
        {
            "GROW_SYS": str(sysd),
            "GROW_DEV": str(devd),
            "PATH": os.pathsep.join([str(box.shimbin), "/usr/bin", "/bin"]),
        }
    )
    return env, sysd


def _calls_without(box, allowed=()):
    return [line for line in box.calls() if line.split("\t", 1)[0] not in set(allowed)]


# ===========================================================================
# 1. agent-bus — 미준수 → 보완 (ps1 $IsWindows·bash 셸 OS 확인 → 3)
# ===========================================================================
class AgentBusOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "agent-bus"
    OPTION_B_STATUS = "noncompliant"
    sandbox_name = "ob-agent-bus"

    DIR = P / "agent-bus"
    OPS = DIR / "scripts" / "agent-bus-ops.sh"
    PS1 = DIR / "scripts" / "daily-backup.ps1"

    def _run(self, box):
        env_file = box.work / ".env"
        env_file.write_text(
            'BUS_TOKENS_JSON={"a":{"sha256":"%s","scopes":["read"]}}\n' % ("d" * 64), encoding="utf-8"
        )
        os.chmod(env_file, 0o600)
        box.shim("uname", 'printf "Darwin\\n"')
        box.reset_calls()
        return box.bash(
            self.OPS,
            "--dry-run",
            "add-token",
            "demo",
            "read",
            extra_env={"AGENT_BUS_DIR": str(box.work), "AGENT_BUS_ENV_FILE": str(env_file)},
        )

    @unittest.expectedFailure
    def test_b1_immediate_exit_before_effect(self):
        box = self.make_sandbox()
        proc = self._run(box)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        # ps1 쪽도 파일·원격 작업보다 먼저 OS 를 확인해야 한다
        src = self.PS1.read_text(encoding="utf-8")
        self.assertRegex(src, r"(?i)\$IsWindows")

    @unittest.expectedFailure
    def test_b2_fixed_exit_code(self):
        box = self.make_sandbox()
        proc = self._run(box)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_b3_guidance_message(self):
        box = self.make_sandbox()
        proc = self._run(box)
        text = proc.stderr + proc.stdout
        self.assertIn("Linux", text)
        self.assertTrue(any(word in text for word in ("지원", "필요", "대신", "WSL", "설치")), text)

    def test_b4_no_side_effects(self):
        box = self.make_sandbox()
        env_file = box.work / ".env"
        env_file.write_text(
            'BUS_TOKENS_JSON={"a":{"sha256":"%s","scopes":["read"]}}\n' % ("d" * 64), encoding="utf-8"
        )
        before = snapshot_tree(box.work)
        proc = self._run(box)
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)


# ===========================================================================
# 2. docker-windows-config — 미준수 → 보완 (sys.platform != win32 즉시 3)
# ===========================================================================
class DockerWindowsConfigOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "docker-windows-config"
    OPTION_B_STATUS = "noncompliant"
    sandbox_name = "ob-docker-win"

    SCRIPT = P / "docker-windows-config" / "scripts" / "apply_docker_config.py"

    def _fixture(self, box):
        settings = box.work / "settings-store.json"
        settings.write_text('{"UseResourceSaver": true}\n', encoding="utf-8")
        patch = box.work / "patch.json"
        patch.write_text('{"UseResourceSaver": false}', encoding="utf-8")
        return settings, patch

    @unittest.expectedFailure
    def test_b1_immediate_exit_before_file_access(self):
        box = self.make_sandbox()
        # 없는 settings 경로를 줘도 파일 검사보다 OS 가드가 먼저다(비 Windows)
        patch = box.work / "patch.json"
        patch.write_text('{"UseResourceSaver": false}', encoding="utf-8")
        proc = box.py(
            self.SCRIPT,
            "--settings-path",
            box.work / "does-not-exist.json",
            "--patch-json",
            patch,
            "--dry-run",
        )
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_b2_fixed_exit_code(self):
        box = self.make_sandbox()
        settings, patch = self._fixture(box)
        proc = box.py(self.SCRIPT, "--settings-path", settings, "--patch-json", patch, "--dry-run")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_b3_guidance_message(self):
        box = self.make_sandbox()
        settings, patch = self._fixture(box)
        proc = box.py(self.SCRIPT, "--settings-path", settings, "--patch-json", patch, "--dry-run")
        text = proc.stderr + proc.stdout
        self.assertIn("Windows", text)
        self.assertTrue(any(word in text for word in ("WSL", "11", "지원", "작업 관리자")), text)

    def test_b4_no_side_effects(self):
        box = self.make_sandbox()
        settings, patch = self._fixture(box)
        before = snapshot_tree(box.work)
        proc = box.py(self.SCRIPT, "--settings-path", settings, "--patch-json", patch, "--dry-run")
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertEqual(box.calls(), [])
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)


# ===========================================================================
# 3. gcp-finops — 미준수 → 보완 (uname -s != Linux → 3)
# ===========================================================================
class GcpFinopsOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "gcp-finops"
    OPTION_B_STATUS = "noncompliant"
    sandbox_name = "ob-gcp"

    SCRIPT = P / "gcp-finops" / "scripts" / "audit-vm-finops.sh"

    def _shims(self, box):
        box.shim("uname", 'printf "Darwin\\n"')
        box.shim("hostname", 'printf "mock-host\\n"')
        box.shim("date", 'printf "2026-12-22T07:30:00Z\\n"')
        box.shim("df", 'printf "Filesystem 1024-blocks Used Available Capacity Mounted on\\n/dev/sda1 100 81 19 81%% /\\n"')
        box.shim(
            "free",
            'printf " total used free\\nMem: 1948 972 617\\nSwap: 4095 716 3379\\n"',
        )
        box.shim("ps", 'printf " 1 systemd 0::/x\\n"')
        box.shim("docker", "exit 0")
        box.reset_calls()

    @unittest.expectedFailure
    def test_b1_immediate_exit_before_subprocesses(self):
        box = self.make_sandbox()
        self._shims(box)
        proc = box.bash(self.SCRIPT, "--json")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])

    @unittest.expectedFailure
    def test_b2_fixed_exit_code(self):
        box = self.make_sandbox()
        self._shims(box)
        proc = box.bash(self.SCRIPT, "--json")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_b3_guidance_message(self):
        box = self.make_sandbox()
        self._shims(box)
        proc = box.bash(self.SCRIPT, "--json")
        text = proc.stderr + proc.stdout
        self.assertIn("Linux", text)
        self.assertTrue(any(word in text for word in ("지원", "필요", "대신", "VM", "설치")), text)

    @unittest.expectedFailure
    def test_b4_no_side_effects(self):
        box = self.make_sandbox()
        self._shims(box)
        before = snapshot_tree(box.work)
        proc = box.bash(self.SCRIPT, "--json", extra_env={"GCP_ACCESS_TOKEN": box.env_canary})
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)


# ===========================================================================
# 4. mcp-web-stack — 부분 준수 → 보완 (전 모듈 Linux·distro 확인 → 3)
# ===========================================================================
class McpWebStackOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "mcp-web-stack"
    OPTION_B_STATUS = "partial"
    sandbox_name = "ob-mcp-web"

    SCAFFOLD = P / "mcp-web-stack" / "scaffold.sh"

    def _run(self, box):
        box.shim("uname", 'printf "Darwin\\n"')
        box.shim("apt-get", "exit 0")
        box.shim("dnf", "exit 0")
        box.shim("docker", "exit 0")
        box.reset_calls()
        return box.bash(self.SCAFFOLD, "--dry-run", "--modules", "swap", extra_env={"SWAPFILE": str(box.work / "swapfile")})

    @unittest.expectedFailure
    def test_b1_immediate_exit_before_effect(self):
        box = self.make_sandbox()
        proc = self._run(box)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])

    @unittest.expectedFailure
    def test_b2_fixed_exit_code(self):
        box = self.make_sandbox()
        proc = self._run(box)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_b3_guidance_message(self):
        box = self.make_sandbox()
        proc = self._run(box)
        text = proc.stderr + proc.stdout
        self.assertIn("Linux", text)
        self.assertTrue(any(word in text for word in ("지원", "distro", "Ubuntu", "Debian", "Rocky")), text)

    def test_b4_no_side_effects(self):
        box = self.make_sandbox()
        before = snapshot_tree(box.work)
        proc = self._run(box)
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertFalse((box.work / "swapfile").exists())
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)


# ===========================================================================
# 5. one-gateway-recovery — 부분 준수 → 보완 (지원 OS 안내 + 생략 대신 3)
# ===========================================================================
class OneGatewayRecoveryOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "one-gateway-recovery"
    OPTION_B_STATUS = "partial"
    sandbox_name = "ob-one-gateway"

    DIR = P / "one-gateway-recovery"
    GROW = DIR / "scripts" / "grow-root-disk.sh"
    VALIDATE = DIR / "scripts" / "validate_gateway.py"

    def _run_grow(self, box):
        env, _sysd = _grow_fixture(box)
        box.shim("uname", 'printf "Darwin\\n"')
        box.reset_calls()
        return box.run([BASH, str(self.GROW)], env=env)

    @unittest.expectedFailure
    def test_b1_immediate_exit_before_subprocesses(self):
        box = self.make_sandbox()
        proc = self._run_grow(box)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])
        # validate_gateway 도 비지원 OS 에서 생략 대신 3 이어야 한다
        proc2 = box.py(self.VALIDATE, "--json")
        self.assertEqual(proc2.returncode, 3, proc2.stdout + proc2.stderr)

    @unittest.expectedFailure
    def test_b2_fixed_exit_code(self):
        box = self.make_sandbox()
        proc = self._run_grow(box)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_b3_guidance_message(self):
        box = self.make_sandbox()
        proc = self._run_grow(box)
        text = proc.stderr + proc.stdout
        self.assertIn("Linux", text)
        self.assertTrue(any(word in text for word in ("지원", "필요", "대신", "VM", "Ubuntu", "Debian")), text)

    @unittest.expectedFailure
    def test_b4_no_side_effects(self):
        box = self.make_sandbox()
        env, sysd = _grow_fixture(box)
        box.shim("uname", 'printf "Darwin\\n"')
        box.reset_calls()
        before = snapshot_tree(sysd)
        proc = box.run([BASH, str(self.GROW)], env=env)
        self.assertEqual(snapshot_tree(sysd), before)
        self.assertEqual(_calls_without(box, allowed=("uname",)), [])
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)


# ===========================================================================
# 6. windows-cloud-bootstrap — 미준수 → 보완 (비Windows pwsh 즉시 3)
# ===========================================================================
class WindowsCloudBootstrapOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "windows-cloud-bootstrap"
    OPTION_B_STATUS = "noncompliant"
    sandbox_name = "ob-win-bootstrap"

    PS1 = P / "windows-cloud-bootstrap" / "scripts" / "bootstrap_windows_deploy.ps1"

    # pwsh 가 없는 환경이라 실행 대신 정적 계약으로 검사한다(설계 §7 표).
    _GUARD_RE = re.compile(
        r"(?im)^\s*(?:if\s*\(\s*-\s*not\s+\$IsWindows\s*\)|if\s*\(\s*\$IsWindows\s*\)|"
        r"if\s*\(\s*\$PSVersionTable\.(?:Platform|PSEdition|OS)\b)"
    )
    _FIRST_EFFECT_RE = re.compile(r"(?m)^\s*(?:New-Item|takeown|icacls|Invoke-NativeCapture|Write-Section 'Step 1)")

    def _src(self):
        return self.PS1.read_text(encoding="utf-8")

    @unittest.expectedFailure
    def test_b1_immediate_exit_guard_present(self):
        src = self._src()
        self.assertIsNotNone(self._GUARD_RE.search(src), "비지원 OS 가드가 ps1 에 없다")
        m_guard = self._GUARD_RE.search(src)
        m_eff = self._FIRST_EFFECT_RE.search(src)
        self.assertTrue(m_eff is None or m_guard.start() < m_eff.start(), "가드가 첫 부작용보다 뒤에 있다")

    @unittest.expectedFailure
    def test_b2_fixed_exit_code(self):
        src = self._src()
        self.assertRegex(
            src,
            r"(?is)\$IsWindows.{0,400}?(?:exit\s+3|throw[^\n]*\n[^\n]*exit\s+3)",
            "비Windows 가드가 종료 코드 3 으로 끝나지 않는다",
        )

    @unittest.expectedFailure
    def test_b3_guidance_message(self):
        src = self._src()
        self.assertRegex(
            src,
            r"(?is)\$IsWindows.{0,400}?(?:Windows PowerShell|PowerShell 5\.1|PowerShell 7|Windows 11)",
            "지원 OS·조치 안내 문구가 없다",
        )

    @unittest.expectedFailure
    def test_b4_no_side_effects(self):
        src = self._src()
        m_guard = self._GUARD_RE.search(src)
        self.assertIsNotNone(m_guard, "가드가 없으면 부작용 0 을 보장할 수 없다")
        m_eff = self._FIRST_EFFECT_RE.search(src)
        self.assertTrue(m_eff is None or m_guard.start() < m_eff.start())


# ===========================================================================
# 7. tts-voice-spec — 준수 (도구 부재 → 2): 회귀 방지 4항목
# ===========================================================================
class TtsVoiceSpecOptionB(ContractTestCase, unittest.TestCase):
    OPTION_B_ID = "tts-voice-spec"
    OPTION_B_STATUS = "compliant"
    sandbox_name = "ob-tts-voice"

    DIR = P / "tts-voice-spec" / "scripts"
    PREPARE = DIR / "prepare_and_split.py"
    EXPECTED_CODE = 2  # 설계 §6: 도구 부재 ToolError → 2

    def _run(self, box):
        raw = write_wav(box.work / "raw.wav", seconds=5.0, sample_rate=44100, quiet_sec=0.2)
        box.reset_calls()
        return box.py(
            self.PREPARE,
            "--input",
            raw,
            "--speaker",
            "speaker_01",
            "--out-dir",
            box.work / "out",
            extra_env={"PATH": str(box.shimbin), "HF_TOKEN": box.env_canary},
        )

    def test_b1_immediate_exit_before_processing(self):
        box = self.make_sandbox()
        proc = self._run(box)
        self.assertEqual(proc.returncode, self.EXPECTED_CODE, proc.stdout + proc.stderr)
        out = box.work / "out"
        # 분할·변환 산출물(.wav/metadata)이 하나도 만들어지지 않는다
        self.assertEqual(list(out.rglob("*.wav")) if out.exists() else [], [])
        self.assertFalse((out / "metadata.csv").exists())

    def test_b2_fixed_exit_code(self):
        box = self.make_sandbox()
        proc = self._run(box)
        self.assertEqual(proc.returncode, self.EXPECTED_CODE, proc.stdout + proc.stderr)

    def test_b3_guidance_message(self):
        box = self.make_sandbox()
        proc = self._run(box)
        text = proc.stderr + proc.stdout
        self.assertIn("ffprobe", text)
        self.assertNotIn(box.env_canary, text)
        self.assertTrue(len(text.strip().splitlines()) >= 1)

    def test_b4_no_side_effects(self):
        box = self.make_sandbox()
        raw = write_wav(box.work / "raw.wav", seconds=5.0, sample_rate=44100, quiet_sec=0.2)
        self.assertTrue(raw.exists())
        before = snapshot_tree(box.work)
        proc = self._run(box)
        self.assertEqual(snapshot_tree(box.work), before)
        self.assertEqual(box.calls(), [])
        self.assertNotIn(box.env_canary, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
