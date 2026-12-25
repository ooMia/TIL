#!/usr/bin/env python3
"""apply_docker_config.py 를 임시 폴더에서 실행해 검증하는 단위 테스트.

확인 항목
  - 기본 dry-run: 파일 무변경, 백업 없음, 계획만 출력
  - --apply: .bak.<timestamp> 백업 생성, 기존 키 보존, 지정 키만 병합
  - 멱등성: 2회 실행 시 두 번째는 변경 없음·파일 바이트 동일·새 백업 없음
  - 대소문자만 다른 기존 키(camelCase settings.json)는 기존 키 이름 유지, 중복 키 없음
  - .wslconfig 새로 생성/기존 주석·다른 섹션 보존/값 갱신
  - 위험한 --target-dir(상대 경로, 드라이브 없음, UNC, 루트, .., 플레이스홀더) 거부
  - 잘못된 수치·없는 settings 파일·깨진 JSON·잘못된 patch JSON 거부
  - UTF-8 BOM 입력을 읽고 BOM 없는 UTF-8 로 쓴다

실행
  python3 -m unittest discover -s ai/playbooks/docker-windows-config/scripts -p "test_*.py" -v

Python 3 표준 라이브러리만 쓴다. 실제 Windows·WSL·Docker Desktop 은 호출하지 않는다.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = HERE / "apply_docker_config.py"
BOM = b"\xef\xbb\xbf"


def run_script(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *[str(a) for a in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        # 비Windows 에서도 본문 동작을 시험하도록 OS 판정만 주입한다.
        env={**os.environ, "DWC_PLATFORM_OVERRIDE": "win32"},
    )


def make_settings(path: pathlib.Path, data: dict | None = None, *, bom: bool = False) -> dict:
    if data is None:
        data = {
            "SettingsVersion": 40,
            "DataFolder": "C:\\ProgramData\\DockerDesktop\\vm-data",
            "CustomWslDistroDir": "",
            "KubernetesEnabled": False,
            "UseResourceSaver": True,
            "AnalyticsEnabled": True,
            "DisplayedOnboarding": True,
        }
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    path.write_bytes((BOM if bom else b"") + raw)
    return data


def backup_names(directory: pathlib.Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir() if ".bak." in p.name)


class ApplyDockerConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)
        self.settings = self.tmp / "settings-store.json"
        self.wslconfig = self.tmp / ".wslconfig"
        self.patch = self.tmp / "patch.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_patch(self, data) -> pathlib.Path:
        self.patch.write_text(json.dumps(data), encoding="utf-8")
        return self.patch

    # --- dry-run ---

    def test_dry_run_is_default_and_writes_nothing(self) -> None:
        make_settings(self.settings)
        self.write_patch({"UseResourceSaver": True, "AnalyticsEnabled": False})
        before_settings = self.settings.read_bytes()
        before_entries = sorted(p.name for p in self.tmp.iterdir())

        proc = run_script(
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--target-dir", "D:\\Docker",
            "--wslconfig-path", self.wslconfig,
            "--memory-gb", "16",
            "--swap-gb", "4",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("DRY-RUN", proc.stdout)
        self.assertIn("CustomWslDistroDir", proc.stdout)
        self.assertIn("D:\\\\Docker", proc.stdout)
        self.assertIn("memory = 16GB", proc.stdout)
        self.assertEqual(self.settings.read_bytes(), before_settings)
        self.assertFalse(self.wslconfig.exists())
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), before_entries)

    def test_dry_run_flag_is_explicit_noop(self) -> None:
        make_settings(self.settings)
        self.write_patch({"AutoStart": False})
        before = self.settings.read_bytes()
        proc = run_script(
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--dry-run",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(backup_names(self.tmp), [])

    # --- apply / backup / merge ---

    def test_apply_creates_backup_and_merges_only_requested_keys(self) -> None:
        original = make_settings(self.settings)
        before_bytes = self.settings.read_bytes()
        self.write_patch({"UseResourceSaver": True, "AutoStart": False, "AnalyticsEnabled": False})

        proc = run_script(
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--target-dir", "D:\\Docker",
            "--apply",
        )

        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        backups = backup_names(self.tmp)
        self.assertEqual(len(backups), 1, backups)
        self.assertRegex(backups[0], r"^settings-store\.json\.bak\.\d{8}-\d{6}$")
        self.assertEqual((self.tmp / backups[0]).read_bytes(), before_bytes)

        merged = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(merged["CustomWslDistroDir"], "D:\\Docker")
        self.assertIs(merged["UseResourceSaver"], True)
        self.assertIs(merged["AutoStart"], False)
        self.assertIs(merged["AnalyticsEnabled"], False)
        # 요청하지 않은 기존 키는 그대로 남는다.
        for key, value in original.items():
            if key not in ("AnalyticsEnabled", "CustomWslDistroDir"):
                self.assertEqual(merged[key], value, key)
        self.assertEqual(merged["SettingsVersion"], 40)
        self.assertIs(merged["KubernetesEnabled"], False)
        self.assertIs(merged["DisplayedOnboarding"], True)
        self.assertEqual(
            list(merged),
            [
                "SettingsVersion", "DataFolder", "CustomWslDistroDir", "KubernetesEnabled",
                "UseResourceSaver", "AnalyticsEnabled", "DisplayedOnboarding", "AutoStart",
            ],
        )
        # BOM 없는 UTF-8 이다.
        self.assertFalse(self.settings.read_bytes().startswith(BOM))

    def test_apply_creates_wslconfig_and_updates_existing_values(self) -> None:
        make_settings(self.settings)
        self.write_patch({"AutoStart": False})
        proc = run_script(
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--wslconfig-path", self.wslconfig,
            "--memory-gb", "16",
            "--swap-gb", "0",
            "--auto-memory-reclaim", "gradual",
            "--apply",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        text = self.wslconfig.read_text(encoding="utf-8")
        self.assertEqual(
            text,
            "[wsl2]\nmemory=16GB\nswap=0\n\n[experimental]\nautoMemoryReclaim=gradual\n",
        )

        # 기존 주석·다른 섹션·다른 키를 보존하고 값만 바꾼다.
        self.wslconfig.write_text(
            "# 사용자 메모\n"
            "[wsl2]\n"
            "memory=8GB\n"
            "processors=4\n"
            "\n"
            "[automount]\n"
            "enabled=true\n",
            encoding="utf-8",
        )
        proc = run_script(
            "--wslconfig-path", self.wslconfig,
            "--memory-gb", "24",
            "--swap-gb", "6",
            "--auto-memory-reclaim", "gradual",
            "--apply",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        updated = self.wslconfig.read_text(encoding="utf-8")
        self.assertIn("# 사용자 메모", updated)
        self.assertIn("memory=24GB", updated)
        self.assertIn("swap=6GB", updated)
        self.assertIn("processors=4", updated)
        self.assertIn("[automount]\nenabled=true", updated)
        self.assertIn("[experimental]\nautoMemoryReclaim=gradual", updated)
        self.assertEqual(updated.count("memory="), 1)
        self.assertEqual(len(backup_names(self.tmp)), 2)

    def test_existing_wslconfig_matching_values_is_noop(self) -> None:
        self.wslconfig.write_text("[wsl2]\nmemory=16GB\nswap=4GB\n", encoding="utf-8")
        before = self.wslconfig.read_bytes()
        proc = run_script(
            "--wslconfig-path", self.wslconfig,
            "--memory-gb", "16",
            "--swap-gb", "4",
            "--apply",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("변경 없음", proc.stdout)
        self.assertEqual(self.wslconfig.read_bytes(), before)
        self.assertEqual(backup_names(self.tmp), [])

    def test_idempotent_second_run_changes_nothing(self) -> None:
        make_settings(self.settings)
        self.write_patch({"UseResourceSaver": True, "AutoStart": False})
        args = (
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--target-dir", "D:\\Docker",
            "--wslconfig-path", self.wslconfig,
            "--memory-gb", "16",
            "--swap-gb", "4",
            "--auto-memory-reclaim", "gradual",
            "--apply",
        )
        first = run_script(*args)
        self.assertEqual(first.returncode, 0, first.stderr + first.stdout)
        settings_after_first = self.settings.read_bytes()
        wsl_after_first = self.wslconfig.read_bytes()
        backups_after_first = backup_names(self.tmp)
        self.assertEqual(len(backups_after_first), 1, backups_after_first)

        second = run_script(*args)
        self.assertEqual(second.returncode, 0, second.stderr + second.stdout)
        self.assertIn("변경 없음", second.stdout)
        self.assertEqual(self.settings.read_bytes(), settings_after_first)
        self.assertEqual(self.wslconfig.read_bytes(), wsl_after_first)
        self.assertEqual(backup_names(self.tmp), backups_after_first)

    def test_case_insensitive_existing_key_is_updated_without_duplicate(self) -> None:
        # 구버전 settings.json 형식(camelCase)을 가정한다.
        make_settings(
            self.settings,
            {
                "settingsVersion": 40,
                "dataFolder": "C:\\ProgramData\\DockerDesktop\\vm-data",
                "customWslDistroDir": "",
                "analyticsEnabled": True,
                "autoStart": True,
            },
        )
        self.write_patch({"AnalyticsEnabled": False, "AutoStart": False, "WslEngineEnabled": True})
        proc = run_script(
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--target-dir", "E:\\DockerData",
            "--apply",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        merged = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertIn("customWslDistroDir", merged)
        self.assertNotIn("CustomWslDistroDir", merged)
        self.assertEqual(merged["customWslDistroDir"], "E:\\DockerData")
        self.assertIs(merged["analyticsEnabled"], False)
        self.assertNotIn("AnalyticsEnabled", merged)
        self.assertIs(merged["autoStart"], False)
        self.assertNotIn("AutoStart", merged)
        self.assertIs(merged["WslEngineEnabled"], True)
        self.assertEqual(merged["dataFolder"], "C:\\ProgramData\\DockerDesktop\\vm-data")
        self.assertEqual(len([k for k in merged if k.lower() == "customwsldistrodir"]), 1)
        self.assertEqual(len([k for k in merged if k.lower() == "analyticsenabled"]), 1)

    def test_target_key_data_folder_for_legacy(self) -> None:
        make_settings(self.settings)
        proc = run_script(
            "--settings-path", self.settings,
            "--target-dir", "D:/Docker/",
            "--target-key", "DataFolder",
            "--apply",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        merged = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(merged["DataFolder"], "D:\\Docker")
        self.assertEqual(merged["CustomWslDistroDir"], "")

    def test_bom_input_read_and_output_without_bom(self) -> None:
        make_settings(self.settings, bom=True)
        self.assertTrue(self.settings.read_bytes().startswith(BOM))
        proc = run_script(
            "--settings-path", self.settings,
            "--target-dir", "D:\\Docker",
            "--apply",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertFalse(self.settings.read_bytes().startswith(BOM))
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8"))["CustomWslDistroDir"], "D:\\Docker")

    # --- 위험 입력 거부 ---

    def test_invalid_target_dir_rejected_without_touching_files(self) -> None:
        make_settings(self.settings)
        before = self.settings.read_bytes()
        bad_values = [
            "Docker\\data",       # 상대 경로
            "\\Docker\\data",     # 드라이브 없음
            "docker-data",        # 상대 경로
            "\\\\server\\share",  # UNC(드라이브 없음)
            "D:\\",               # 드라이브 루트
            "D:\\..\\evil",       # 상위 경로 요소
            "D:\\Docker\\..\\x",  # 상위 경로 요소
            "<DRIVE>:\\Docker",   # 플레이스홀더
            "D:\\Do<ctor",        # 사용할 수 없는 문자
            "D:\\Docker|bad",     # 사용할 수 없는 문자
            " ",                  # 공백
        ]
        for value in bad_values:
            with self.subTest(value=value):
                proc = run_script(
                    "--settings-path", self.settings,
                    "--target-dir", value,
                    "--apply",
                )
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertEqual(self.settings.read_bytes(), before)
                self.assertEqual(backup_names(self.tmp), [])

    def test_patch_json_path_key_is_validated(self) -> None:
        make_settings(self.settings)
        before = self.settings.read_bytes()
        for bad in ("relative\\path", "\\no-drive", "D:\\..\\up", "<DRIVE>:\\Docker"):
            with self.subTest(value=bad):
                self.patch.write_text(json.dumps({"CustomWslDistroDir": bad}), encoding="utf-8")
                proc = run_script(
                    "--settings-path", self.settings,
                    "--patch-json", self.patch,
                    "--apply",
                )
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertEqual(self.settings.read_bytes(), before)

    def test_patch_json_must_be_object(self) -> None:
        make_settings(self.settings)
        for payload in ("[1, 2, 3]", '"text"', "null", "{broken"):
            with self.subTest(payload=payload):
                self.patch.write_text(payload, encoding="utf-8")
                proc = run_script("--settings-path", self.settings, "--patch-json", self.patch, "--apply")
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)

    def test_missing_settings_file_is_error_and_writes_nothing(self) -> None:
        self.write_patch({"AutoStart": False})
        proc = run_script(
            "--settings-path", self.settings,
            "--patch-json", self.patch,
            "--wslconfig-path", self.wslconfig,
            "--memory-gb", "16",
            "--apply",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("settings-store.json", proc.stderr)
        self.assertFalse(self.settings.exists())
        self.assertFalse(self.wslconfig.exists())

    def test_broken_settings_json_is_error_and_unchanged(self) -> None:
        self.settings.write_text("{not json", encoding="utf-8")
        about = self.settings.read_bytes()
        proc = run_script(
            "--settings-path", self.settings,
            "--target-dir", "D:\\Docker",
            "--apply",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(self.settings.read_bytes(), about)
        self.assertEqual(backup_names(self.tmp), [])

    def test_invalid_memory_and_swap_rejected(self) -> None:
        make_settings(self.settings)
        bad_args = [
            ("--memory-gb", "0"),
            ("--memory-gb", "-4"),
            ("--memory-gb", "abc"),
            ("--memory-gb", "2048"),
            ("--memory-gb", "nan"),
            ("--swap-gb", "-1"),
            ("--swap-gb", "abc"),
            ("--auto-memory-reclaim", "fast"),
        ]
        for flag, value in bad_args:
            with self.subTest(flag=flag, value=value):
                proc = run_script(
                    "--settings-path", self.settings,
                    "--wslconfig-path", self.wslconfig,
                    flag, value,
                    "--apply",
                )
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertFalse(self.wslconfig.exists())

    def test_no_change_options_is_usage_error(self) -> None:
        make_settings(self.settings)
        proc = run_script("--settings-path", self.settings, "--apply")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("변경할 항목이 없다", proc.stderr)

    def test_apply_and_dry_run_are_mutually_exclusive(self) -> None:
        proc = run_script("--memory-gb", "8", "--apply", "--dry-run")
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
