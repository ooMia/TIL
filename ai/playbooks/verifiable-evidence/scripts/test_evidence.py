#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evidence.py 단위·CLI 테스트 (unittest, 표준 라이브러리만).

실행: python3 ai/playbooks/verifiable-evidence/scripts/test_evidence.py
또는: python3 -m unittest discover -s ai/playbooks/verifiable-evidence/scripts -p "test_*.py"

가상 저장소 example-org/example-repo 와 가상 SHA·Run ID 만 쓴다.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "evidence.py"

SAMPLE_SHA = "0123456789abcdef0123456789abcdef01234567"
# 이 저장소(TIL)처럼 SHA-256 객체 형식을 쓰는 저장소의 64자 커밋 SHA 도 허용한다.
SAMPLE_SHA256 = "0123456789abcdef" * 4
SAMPLE_RUN_URL = "https://github.com/example-org/example-repo/actions/runs/123456789"

REQUIRED_FIELDS = (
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


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def clean_env(**overrides):
    """GitHub Actions·git 관련 변수를 지워 테스트를 실행 환경과 격리한다."""
    env = dict(os.environ)
    for key in (
        "GITHUB_ACTIONS",
        "GITHUB_SHA",
        "GITHUB_RUN_ID",
        "GITHUB_SERVER_URL",
        "GITHUB_REPOSITORY",
        "GIT_DIR",
        "GIT_WORK_TREE",
    ):
        env.pop(key, None)
    env.update(overrides)
    return env


def py(code):
    return [sys.executable, "-c", code]


class EvidenceCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, args, cwd=None, env=None, input_bytes=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=str(cwd or self.dir),
            env=clean_env() if env is None else env,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def record(self, *extra, child, out="receipt.json", env=None, cwd=None):
        args = ["record", "--out", str(out)]
        if "--commit-sha" not in extra and not any(
            str(item).startswith("--commit-sha") for item in extra
        ):
            args += ["--commit-sha", SAMPLE_SHA]
        args += list(extra)
        args += ["--", *child]
        return self.run_cli(args, cwd=cwd, env=env)

    def load(self, name="receipt.json"):
        return json.loads((self.dir / name).read_text(encoding="utf-8"))

    def write_json(self, data, name):
        path = self.dir / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_sha256_64hex_commit_sha_accepted(self):
        proc = self.record("--commit-sha", SAMPLE_SHA256, child=py("print('sha256')"))
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        # record 도우미가 기본 --commit-sha 를 먼저 붙이므로 마지막 값이 이긴다.
        receipt = self.load()
        self.assertEqual(receipt["commit_sha"], SAMPLE_SHA256)
        self.assertEqual(len(receipt["commit_sha"]), 64)
        validated = self.run_cli(["validate", str(self.dir / "receipt.json")])
        self.assertEqual(validated.returncode, 0, validated.stderr.decode("utf-8", "replace"))

    def test_real_git_repo_commit_sha_resolution(self):
        # git rev-parse HEAD 로 40자든 64자든 현재 커밋 SHA 를 자동으로 채운다.
        try:
            head = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(HERE), stdout=subprocess.PIPE, check=False
            )
        except OSError:
            self.skipTest("git 명령이 없음")
        if head.returncode != 0:
            self.skipTest("git 저장소 밖에서 실행됨")
        expected = head.stdout.decode("ascii").strip()
        out = self.dir / "from_git.json"
        proc = self.run_cli(
            ["record", "--out", str(out), "--", *py("print('git')")], cwd=HERE
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        receipt = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(receipt["commit_sha"], expected)

    # --- 정상 record / validate ---

    def test_record_and_validate_local_success(self):
        proc = self.record(
            "--echo",
            child=py(
                "import sys; sys.stdout.write('hello stdout\\n'); "
                "sys.stderr.write('hello stderr\\n')"
            ),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(proc.stdout, b"hello stdout\n")
        self.assertEqual(proc.stderr, b"hello stderr\n")

        receipt = self.load()
        for field in REQUIRED_FIELDS:
            self.assertIn(field, receipt)
        self.assertEqual(receipt["schema_version"], "evidence-envelope/v1")
        self.assertEqual(receipt["commit_sha"], SAMPLE_SHA)
        self.assertEqual(receipt["exit_code"], 0)
        self.assertEqual(receipt["stdout_sha256"], sha256_hex(b"hello stdout\n"))
        self.assertEqual(receipt["stderr_sha256"], sha256_hex(b"hello stderr\n"))
        self.assertIsNone(receipt["run_url"])
        self.assertEqual(receipt["verified_tier"], "unverified-local")
        self.assertRegex(
            receipt["timestamp"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
        )
        self.assertIn("hello stdout", receipt["command"])
        self.assertEqual(receipt["runtime"]["platform"], receipt["runtime"]["platform"].strip())
        self.assertTrue(receipt["runtime"]["python"])
        # 개인 정보(호스트명·사용자명)는 runtime 에 넣지 않는다.
        self.assertEqual(
            set(receipt["runtime"]), {"python", "implementation", "platform", "machine"}
        )

        validated = self.run_cli(["validate", str(self.dir / "receipt.json")])
        self.assertEqual(validated.returncode, 0, validated.stderr.decode("utf-8", "replace"))
        self.assertIn("통과: verified_tier=unverified-local", validated.stdout.decode("utf-8"))

        # 보관한 로그와 해시가 일치하면 --stdout-log/--stderr-log 검증도 통과한다.
        out_log = self.dir / "stdout.log"
        err_log = self.dir / "stderr.log"
        out_log.write_bytes(b"hello stdout\n")
        err_log.write_bytes(b"hello stderr\n")
        checked = self.run_cli(
            [
                "validate",
                str(self.dir / "receipt.json"),
                "--stdout-log",
                str(out_log),
                "--stderr-log",
                str(err_log),
            ]
        )
        self.assertEqual(checked.returncode, 0, checked.stderr.decode("utf-8", "replace"))

    def test_failing_exit_code_recorded_and_propagated(self):
        proc = self.record(
            child=py("import sys; sys.stderr.write('boom\\n'); sys.exit(9)")
        )
        self.assertEqual(proc.returncode, 9)
        receipt = self.load()
        self.assertEqual(receipt["exit_code"], 9)
        self.assertEqual(receipt["stdout_sha256"], sha256_hex(b""))
        self.assertEqual(receipt["stderr_sha256"], sha256_hex(b"boom\n"))
        self.assertEqual(receipt["verified_tier"], "unverified-local")
        validated = self.run_cli(["validate", str(self.dir / "receipt.json")])
        self.assertEqual(validated.returncode, 0)

    def test_run_url_marks_ci_run(self):
        proc = self.record(
            "--run-url", SAMPLE_RUN_URL,
            child=py("print('ci')"),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        receipt = self.load()
        self.assertEqual(receipt["run_url"], SAMPLE_RUN_URL)
        self.assertEqual(receipt["verified_tier"], "ci-run")

        validated = self.run_cli(["validate", str(self.dir / "receipt.json")])
        self.assertEqual(validated.returncode, 0)
        self.assertIn("통과: verified_tier=ci-run", validated.stdout.decode("utf-8"))
        self.assertIn("형식만 확인", validated.stderr.decode("utf-8"))

        strict = self.run_cli(
            ["validate", str(self.dir / "receipt.json"), "--require-verified"]
        )
        self.assertEqual(strict.returncode, 0, strict.stderr.decode("utf-8", "replace"))

    def test_actions_attempt_url_is_accepted(self):
        attempt_url = SAMPLE_RUN_URL + "/attempts/2"
        proc = self.record("--run-url", attempt_url, child=py("pass"))
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        validated = self.run_cli(["validate", str(self.dir / "receipt.json")])
        self.assertEqual(validated.returncode, 0)
        self.assertEqual(self.load()["verified_tier"], "ci-run")

    # --- unverified-local 판정과 --require-verified 거부 ---

    def test_local_receipt_is_unverified_and_strict_validate_rejects(self):
        proc = self.record(child=py("print('local')"))
        self.assertEqual(proc.returncode, 0)
        receipt_path = str(self.dir / "receipt.json")

        validated = self.run_cli(["validate", receipt_path])
        self.assertEqual(validated.returncode, 0)
        self.assertIn("verified_tier=unverified-local", validated.stdout.decode("utf-8"))

        strict = self.run_cli(["validate", receipt_path, "--require-verified"])
        self.assertEqual(strict.returncode, 1)
        self.assertNotIn("통과", strict.stdout.decode("utf-8"))
        self.assertIn("미검증 로컬", strict.stderr.decode("utf-8"))

    def test_spoofed_verified_tier_rejected(self):
        self.record(child=py("print('local')"))
        receipt = self.load()

        # run_url 없이 ci-run 을 주장하는 경우
        spoof_local = dict(receipt, verified_tier="ci-run")
        path = self.write_json(spoof_local, "spoof_local.json")
        proc = self.run_cli(["validate", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("verified_tier 불일치", proc.stderr.decode("utf-8"))

        # run_url 이 있는데 unverified-local 로 낮춰 쓴 경우도 일관성이 깨져 거부한다.
        ci = dict(
            receipt,
            run_url=SAMPLE_RUN_URL,
            verified_tier="unverified-local",
        )
        path = self.write_json(ci, "spoof_ci.json")
        proc = self.run_cli(["validate", str(path)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("verified_tier 불일치", proc.stderr.decode("utf-8"))

    # --- 필수 필드 누락 거부 ---

    def test_missing_required_field_rejected(self):
        self.record(child=py("print('x')"))
        base = self.load()
        for field in REQUIRED_FIELDS:
            with self.subTest(field=field):
                broken = dict(base)
                broken.pop(field)
                path = self.write_json(broken, "missing_%s.json" % field)
                proc = self.run_cli(["validate", str(path)])
                self.assertEqual(proc.returncode, 1, field)
                self.assertIn(
                    "필수 필드 누락: %s" % field, proc.stderr.decode("utf-8")
                )

    # --- run_url 형식 ---

    def test_invalid_run_url_rejected_by_validate(self):
        self.record(child=py("print('x')"))
        base = self.load()
        bad_urls = [
            "http://github.com/example-org/example-repo/actions/runs/123",
            "https://github.com/example-org/example-repo/actions/runs/abc",
            "https://github.com/example-org/example-repo/actions/runs/0",
            "https://github.com/example-org/example-repo/pull/1",
            "https://evil.example.com/example-org/example-repo/actions/runs/123",
            "https://github.com/example-org/example-repo/actions/runs/123?x=1",
            "https://github.com/example-org/example-repo/actions/runs/123#step:1",
            "",
               123,
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                broken = dict(base, run_url=url, verified_tier="ci-run")
                path = self.write_json(broken, "bad_url.json")
                proc = self.run_cli(["validate", str(path)])
                self.assertEqual(proc.returncode, 1, url)
                self.assertIn("run_url", proc.stderr.decode("utf-8"))

    def test_invalid_run_url_rejected_by_record(self):
        for url in (
            "http://github.com/example-org/example-repo/actions/runs/123",
            "https://github.com/example-org/example-repo/pull/1",
        ):
            with self.subTest(url=url):
                out = self.dir / "never.json"
                proc = self.record("--run-url", url, child=py("pass"), out=out)
                self.assertEqual(proc.returncode, 2)
                self.assertFalse(out.exists())
                self.assertIn("Run URL", proc.stderr.decode("utf-8"))

    # --- 해시 변조 검출 ---

    def test_hash_tamper_detected_with_logs(self):
        proc = self.record(
            child=py(
                "import sys; sys.stdout.write('original-out\\n'); "
                "sys.stderr.write('original-err\\n')"
            )
        )
        self.assertEqual(proc.returncode, 0)
        receipt_path = self.dir / "receipt.json"
        base = self.load()
        out_log = self.dir / "stdout.log"
        err_log = self.dir / "stderr.log"
        out_log.write_bytes(b"original-out\n")
        err_log.write_bytes(b"original-err\n")

        ok = self.run_cli(
            ["validate", str(receipt_path), "--stdout-log", str(out_log), "--stderr-log", str(err_log)]
        )
        self.assertEqual(ok.returncode, 0)

        # 1) 영수증의 stdout 해시를 다른 유효한 hex 로 바꾼 경우
        tampered = dict(base, stdout_sha256=sha256_hex(b"tampered-out\n"))
        path = self.write_json(tampered, "tampered_hash.json")
        proc = self.run_cli(["validate", str(path), "--stdout-log", str(out_log)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("해시 불일치: stdout_sha256", proc.stderr.decode("utf-8"))

        # 2) 영수증은 그대로이고 로그 파일이 바뀐 경우
        out_log.write_bytes(b"tampered-out\n")
        proc = self.run_cli(["validate", str(receipt_path), "--stdout-log", str(out_log)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("해시 불일치: stdout_sha256", proc.stderr.decode("utf-8"))
        out_log.write_bytes(b"original-out\n")

        # 3) stderr 해시·로그 변조
        err_log.write_bytes(b"tampered-err\n")
        proc = self.run_cli(["validate", str(receipt_path), "--stderr-log", str(err_log)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("해시 불일치: stderr_sha256", proc.stderr.decode("utf-8"))

        # 4) 로그 없이 영수증만 볼 때도 형식이 깨진 해시는 거부한다.
        for bad in ("abc", "A" * 64, "g" * 64, 123, None):
            with self.subTest(bad=bad):
                broken = dict(base, stdout_sha256=bad)
                path = self.write_json(broken, "bad_hash.json")
                proc = self.run_cli(["validate", str(path)])
                self.assertEqual(proc.returncode, 1)
                self.assertIn("stdout_sha256", proc.stderr.decode("utf-8"))

    # --- 타입·형식 검증 ---

    def test_field_types_and_formats_validated(self):
        self.record(child=py("print('x')"))
        base = self.load()
        cases = [
            ("exit_code", "0"),
            ("exit_code", True),
            ("exit_code", -1),
            ("exit_code", 2 ** 32),
            ("commit_sha", "abc"),
            ("commit_sha", "A" * 40),
            ("commit_sha", "A" * 64),
            ("commit_sha", "a" * 41),
            ("commit_sha", "a" * 63),
            ("command", ""),
            ("command", "   "),
            ("command", 5),
            ("runtime", "linux"),
            ("runtime", {"python": "3.12"}),
            ("timestamp", "2026-12-22 08:00:00"),
            ("timestamp", "2026-12-22T08:00:00+09:00"),
            ("timestamp", "2026-13-99T08:00:00Z"),
            ("schema_version", "evidence-envelope/v2"),
            ("verified_tier", "trusted"),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                broken = dict(base)
                broken[field] = value
                path = self.write_json(broken, "bad_type.json")
                proc = self.run_cli(["validate", str(path)])
                self.assertEqual(proc.returncode, 1, "%s=%r" % (field, value))
                self.assertIn(field, proc.stderr.decode("utf-8"))

    def test_invalid_json_and_non_object_rejected(self):
        bad_json = self.dir / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        proc = self.run_cli(["validate", str(bad_json)])
        self.assertEqual(proc.returncode, 1)

        arr = self.write_json([1, 2], "array.json")
        proc = self.run_cli(["validate", str(arr)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("JSON 객체", proc.stderr.decode("utf-8"))

        missing = self.run_cli(["validate", str(self.dir / "no-such.json")])
        self.assertEqual(missing.returncode, 2)

    # --- 외부 로그 파일 모드 ---

    def test_from_logs_mode(self):
        out_log = self.dir / "run.out"
        err_log = self.dir / "run.err"
        out_log.write_bytes(b"line1\nline2\n")
        err_log.write_bytes(b"warn\n")
        out = self.dir / "from_logs.json"
        proc = self.run_cli(
            [
                "record",
                "--from-logs",
                "--out", str(out),
                "--commit-sha", SAMPLE_SHA,
                "--stdout-log", str(out_log),
                "--stderr-log", str(err_log),
                "--exit-code", "3",
                "--command", "pytest -q",
                "--run-url", SAMPLE_RUN_URL,
            ]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        receipt = self.load("from_logs.json")
        self.assertEqual(receipt["exit_code"], 3)
        self.assertEqual(receipt["command"], "pytest -q")
        self.assertEqual(receipt["stdout_sha256"], sha256_hex(b"line1\nline2\n"))
        self.assertEqual(receipt["stderr_sha256"], sha256_hex(b"warn\n"))
        self.assertEqual(receipt["verified_tier"], "ci-run")
        self.assertEqual(receipt["run_url"], SAMPLE_RUN_URL)

        validated = self.run_cli(
            ["validate", str(out), "--stdout-log", str(out_log), "--stderr-log", str(err_log)]
        )
        self.assertEqual(validated.returncode, 0)

        # stderr 로그를 주지 않으면 빈 출력 해시다.
        out2 = self.dir / "no_stderr.json"
        proc = self.run_cli(
            [
                "record",
                "--from-logs",
                "--out", str(out2),
                "--commit-sha", SAMPLE_SHA,
                "--stdout-log", str(out_log),
                "--exit-code", "0",
                "--command", "true",
            ]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(self.load("no_stderr.json")["stderr_sha256"], sha256_hex(b""))
        self.assertEqual(self.load("no_stderr.json")["verified_tier"], "unverified-local")

    def test_from_logs_usage_errors(self):
        out_log = self.dir / "run.out"
        out_log.write_bytes(b"x\n")
        base = ["record", "--from-logs", "--commit-sha", SAMPLE_SHA, "--out", str(self.dir / "r.json")]
        cases = {
            "exit-code 누락": base + ["--stdout-log", str(out_log), "--command", "true"],
            "stdout-log 누락": base + ["--exit-code", "0", "--command", "true"],
            "command 누락": base + ["--stdout-log", str(out_log), "--exit-code", "0"],
            "명령 인자 혼용": base
            + ["--stdout-log", str(out_log), "--exit-code", "0", "--command", "true", "--", "echo", "hi"],
            "echo 혼용": base
            + ["--stdout-log", str(out_log), "--exit-code", "0", "--command", "true", "--echo"],
        }
        for name, args in cases.items():
            with self.subTest(case=name):
                proc = self.run_cli(args)
                self.assertEqual(proc.returncode, 2, name)
        self.assertFalse((self.dir / "r.json").exists())

    # --- 타임아웃 · 덮어쓰기 · 커밋 SHA 결정 · 환경 자동 감지 ---

    def test_timeout_records_124(self):
        started = time.monotonic()
        proc = self.record(
            "--timeout", "0.8",
            child=py("import time; time.sleep(30)"),
        )
        elapsed = time.monotonic() - started
        self.assertEqual(proc.returncode, 124)
        self.assertLess(elapsed, 20.0)
        receipt = self.load()
        self.assertEqual(receipt["exit_code"], 124)

    def test_overwrite_protection(self):
        out = self.dir / "receipt.json"
        out.write_text("keep me", encoding="utf-8")
        proc = self.record(child=py("print('first')"), out=out)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(out.read_text(encoding="utf-8"), "keep me")

        forced = self.record("--force", child=py("print('first')"), out=out)
        self.assertEqual(forced.returncode, 0, forced.stderr.decode("utf-8", "replace"))
        self.assertEqual(self.load()["exit_code"], 0)

    def test_commit_sha_resolution(self):
        bad = self.record("--commit-sha", "not-a-sha", child=py("pass"))
        self.assertEqual(bad.returncode, 2)
        self.assertIn("commit-sha", bad.stderr.decode("utf-8"))

        args = ["record", "--out", str(self.dir / "none.json"), "--", *py("pass")]
        missing = self.run_cli(args)
        self.assertEqual(missing.returncode, 2)
        self.assertIn("commit SHA", missing.stderr.decode("utf-8"))
        self.assertFalse((self.dir / "none.json").exists())

    def test_github_actions_env_autodetect(self):
        env = clean_env(
            GITHUB_ACTIONS="true",
            GITHUB_SERVER_URL="https://github.com",
            GITHUB_REPOSITORY="example-org/example-repo",
            GITHUB_RUN_ID="123456789",
            GITHUB_SHA=SAMPLE_SHA,
        )
        proc = self.record(child=py("print('in ci')"), env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        receipt = self.load()
        self.assertEqual(receipt["commit_sha"], SAMPLE_SHA)
        self.assertEqual(receipt["run_url"], SAMPLE_RUN_URL)
        self.assertEqual(receipt["verified_tier"], "ci-run")

    def test_checked_out_head_takes_precedence_over_github_sha(self):
        # git 저장소 안에서는 GITHUB_SHA 보다 실제 체크아웃된 HEAD 를 먼저 쓴다.
        try:
            head = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(HERE), stdout=subprocess.PIPE, check=False
            )
        except OSError:
            self.skipTest("git 명령이 없음")
        if head.returncode != 0:
            self.skipTest("git 저장소 밖에서 실행됨")
        expected = head.stdout.decode("ascii").strip()
        env = clean_env(GITHUB_ACTIONS="true", GITHUB_SHA=SAMPLE_SHA)
        out = self.dir / "ci_head.json"
        proc = self.run_cli(
            ["record", "--out", str(out), "--", *py("print('in ci')")], cwd=HERE, env=env
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertEqual(self.load("ci_head.json")["commit_sha"], expected)

    def test_echo_requires_file_out_and_command_required(self):
        args = ["record", "--out", "-", "--commit-sha", SAMPLE_SHA, "--echo", "--", *py("pass")]
        proc = self.run_cli(args)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--echo", proc.stderr.decode("utf-8"))

        no_cmd = self.run_cli(["record", "--commit-sha", SAMPLE_SHA])
        self.assertEqual(no_cmd.returncode, 2)

    def test_command_not_found(self):
        out = self.dir / "missing_cmd.json"
        proc = self.record(
            child=["definitely-not-a-real-command-xyz-0123456789"], out=out
        )
        self.assertEqual(proc.returncode, 127)
        self.assertFalse(out.exists())
        self.assertIn("찾을 수 없다", proc.stderr.decode("utf-8"))

    def test_validate_stdin(self):
        self.record(child=py("print('stdin')"))
        raw = (self.dir / "receipt.json").read_bytes()
        proc = self.run_cli(["validate", "-"], input_bytes=raw)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertIn("통과", proc.stdout.decode("utf-8"))


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        _reconfigure = getattr(_stream, "reconfigure", None)
        if _reconfigure is not None:
            try:
                _reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    unittest.main(verbosity=2)
