# -*- coding: utf-8 -*-
"""설계 정본과 현재 구현이 다른 지점 — 보완 대상 표식(known gaps).

설계 정본 `drafts/track4-offline-contract-tests.md` §3(오류 분류 계약)·D-T4-1·§7 이
"지금 구현은 계약과 다르고 보완한다"고 기록한 항목을 `@unittest.expectedFailure` 로 고정한다.
보완 PR 이 들어오면 이 테스트들은 "unexpected success" 로 드러나 표식을 제거한다.
"""
from __future__ import annotations

import os
import unittest

from harness import BASH, PLAYBOOKS, ContractTestCase

P = PLAYBOOKS


class DesignGapTests(ContractTestCase, unittest.TestCase):
    sandbox_name = "design-gap"

    @unittest.expectedFailure
    def test_docker_write_error_code_is_1_per_d_t4_1(self):
        """D-T4-1: 파일 백업·쓰기 오류 3 은 1 로 흡수하고 3 은 비지원 OS 전용으로 비운다."""
        box = self.make_sandbox()
        script = P / "docker-windows-config" / "scripts" / "apply_docker_config.py"
        settings = box.work / "settings-store.json"
        settings.write_text('{"UseResourceSaver": true}\n', encoding="utf-8")
        wsl_dir = box.work / "wsl-dir"
        wsl_dir.mkdir()
        proc = box.py(
            script,
            "--settings-path",
            settings,
            "--wslconfig-path",
            wsl_dir,
            "--memory-gb",
            "4",
            "--apply",
        )
        self.assertIn("파일을 쓰지 못했다", proc.stderr)
        self.assertEqual(proc.returncode, 1, proc.stderr)

    @unittest.expectedFailure
    def test_gcp_free_missing_is_precondition_error_2(self):
        """§3: 필수 도구 부재는 조용한 경고+0 이 아니라 전제 조건 오류 2 여야 한다."""
        box = self.make_sandbox()
        script = P / "gcp-finops" / "scripts" / "audit-vm-finops.sh"
        box.shim("hostname", 'printf "mock-host\\n"')
        box.shim("date", 'printf "2026-12-22T07:30:00Z\\n"')
        box.shim("df", 'printf "Filesystem 1024-blocks Used Available Capacity Mounted on\\n/dev/sda1 100 81 19 81%% /\\n"')
        box.shim("ps", 'printf " 1 systemd 0::/x\\n"')
        box.shim("uname", 'printf "Linux\\n"')
        # free shim 을 만들지 않고 PATH 에서도 실제 free 를 가린다
        env = box.env({"PATH": os.pathsep.join([str(box.shimbin), "/usr/bin", "/bin"])})
        proc = box.run([BASH, str(script), "--json"], env=env)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_mcp_scaffold_missing_option_value_is_usage_error_2(self):
        """§3·§5(8행): 사용법 오류(옵션 값 누락)는 2 로 분류한다."""
        box = self.make_sandbox()
        script = P / "mcp-web-stack" / "scaffold.sh"
        proc = box.bash(script, "--dry-run", "--modules")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)

    @unittest.expectedFailure
    def test_one_gateway_validate_never_skips_silently_without_bash(self):
        """§3·§6: bash 부재 시 startup 검사를 조용히 건너뛰지 않는다(생략 대신 3)."""
        box = self.make_sandbox()
        script = P / "one-gateway-recovery" / "scripts" / "validate_gateway.py"
        # PATH 에 bash 가 없도록 shimbin 만 남긴다(shimbin 은 비어 있다)
        env = box.env({"PATH": str(box.shimbin)})
        proc = box.run([__import__("sys").executable, str(script), "--json"], env=env)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
