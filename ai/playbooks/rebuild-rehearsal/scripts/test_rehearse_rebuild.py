#!/usr/bin/env python3
"""rehearse_rebuild.py 단위·픽스처 통합 테스트 (표준 라이브러리 unittest)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "rehearse_rebuild.py"
REPO_ROOT = HERE.parents[3]


def load_module():
    spec = importlib.util.spec_from_file_location("rehearse_rebuild", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["rehearse_rebuild"] = module
    spec.loader.exec_module(module)
    return module


RR = load_module()

DOC_CONTENT = {
    "ai/CHARTER.md": "# CHARTER\n\n최상위 원칙\n",
    "ai/OWNER_PROFILE.md": "# OWNER_PROFILE\n\n판단 기준\n",
    "ai/INDEX.md": "# INDEX\n\n색인\n",
    "ai/COLLABORATION.md": "# COLLABORATION\n\n협업 규칙\n",
    "ai/VAULT_NAMING.md": "# VAULT_NAMING\n\n이름 표준\n",
    "AGENTS.md": "# AGENTS\n\n에이전트 지침\n",
    "ai/agents/pickle-dot.md": "# pickle-dot\n\n능력 스펙\n",
}

BOOTSTRAP_FULL = (
    "# BOOTSTRAP\n\n"
    + "\n".join(f"## {n}단계 — 단계 {n}\n\n내용\n" for n in range(1, 6))
)

STUB_CLI = """#!/usr/bin/env python3
import sys


def main() -> int:
    args = sys.argv[1:]
    if args == ["--help"] or "-h" in args:
        print("usage: stub")
        return {help_rc}
    if not args:
        return {noargs_rc}
    return {other_rc}


if __name__ == "__main__":
    sys.exit(main())
"""

UNITTEST_STUB = """import unittest


class T(unittest.TestCase):
    def test_ok(self) -> None:
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
"""


def write(path: Path, text: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if executable:
        path.chmod(0o755)


def make_fixture(
    tmp: str,
    *,
    runsh_exit: int = 0,
    runsh_extra: str = "",
    omit_doc: str | None = None,
    bootstrap_partial: bool = False,
    header_broken: bool = False,
    scope_broken: bool = False,
    cli_help_rc: int = 0,
    cli_noarg_rc: dict[str, int] | None = None,
    relay_dry: int = 0,
    schedule_cron: int = 0,
    event_relay_installed: bool = False,
) -> Path:
    root = Path(tmp) / "repo"
    root.mkdir(parents=True)

    for rel, text in DOC_CONTENT.items():
        if rel == omit_doc:
            continue
        write(root / rel, text)
    if omit_doc != "ai/BOOTSTRAP.md":
        if bootstrap_partial:
            write(root / "ai/BOOTSTRAP.md", "# BOOTSTRAP\n\n## 1단계 — 하나\n\n## 2단계 — 둘\n")
        else:
            write(root / "ai/BOOTSTRAP.md", BOOTSTRAP_FULL)

    scripts_src = REPO_ROOT / "ai" / "scripts"
    (root / "ai/scripts").mkdir(parents=True, exist_ok=True)
    if header_broken:
        write(
            root / "ai/scripts/check-agent-header.sh",
            "#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n",
            executable=True,
        )
    else:
        shutil.copy2(scripts_src / "check-agent-header.sh", root / "ai/scripts/check-agent-header.sh")
        (root / "ai/scripts/check-agent-header.sh").chmod(0o755)
    if scope_broken:
        write(root / "ai/scripts/check-allowed-paths.sh", "#!/usr/bin/env bash\nexit 1\n", executable=True)
    else:
        shutil.copy2(scripts_src / "check-allowed-paths.sh", root / "ai/scripts/check-allowed-paths.sh")
        (root / "ai/scripts/check-allowed-paths.sh").chmod(0o755)

    runsh_lines = ["#!/usr/bin/env bash"]
    if runsh_extra:
        runsh_lines.append(runsh_extra)
    if runsh_exit == 0:
        runsh_lines.append('printf "통과 1, 실패 0\\n"')
        runsh_lines.append("exit 0")
    else:
        runsh_lines.append('printf "통과 0, 실패 1\\n"')
        runsh_lines.append(f"exit {runsh_exit}")
    write(root / "ai/tests/run.sh", "\n".join(runsh_lines) + "\n", executable=True)

    workflows = root / ".github" / "workflows"
    wf_text = "name: til-verify\non:\n  push:\n    branches: [main]\n"
    if schedule_cron:
        wf_text += "on:\n  schedule:\n    - cron: '*/5 * * * *'\n"
    write(workflows / "til-verify.yaml", wf_text)
    if event_relay_installed:
        write(workflows / "event-relay.yaml", "name: event-relay\non:\n  issue_comment:\n    types: [created]\n")

    write(
        root / "ai/automation/event-relay/relay.sh",
        "#!/usr/bin/env bash\n"
        f'adapter="" dry={relay_dry} max=4\n'
        'if [ "$dry" = 1 ]; then exit 0; fi\n',
        executable=True,
    )
    write(root / "ai/automation/event-relay/workflow.yaml", "name: event-relay\non:\n  issue_comment:\n")
    write(
        root / "ai/playbooks/openrouter-reviewer/reviewer.py",
        "DEBOUNCE_SECONDS = 30\n\n\ndef main(args):\n    dry_run = bool(args.dry_run)\n    return dry_run\n",
    )

    bundle_names = [b["bundle"] for b in RR.BUNDLES]
    for name in bundle_names:
        write(root / "ai/playbooks" / name / "README.md", f"# {name}\n")

    noarg_override = cli_noarg_rc or {}
    for cli in RR.CANDIDATE_CLIS:
        noarg_rc = noarg_override.get(cli["name"], cli["noargs"])
        write(
            root / cli["path"],
            STUB_CLI.format(help_rc=cli_help_rc, noargs_rc=noarg_rc, other_rc=0),
        )

    # --playbooks 확장 실행용 더미 테스트 (16명령이 모두 종료 0이 되도록)
    unittest_paths = [
        "ai/playbooks/agent-bus/tests/test_dummy.py",
        "ai/playbooks/agent-collab-poc/scripts/test_dummy_only.py",
        "ai/playbooks/docker-windows-config/scripts/test_dummy_only.py",
        "ai/playbooks/fde-experience-sync/scripts/tests/test_dummy.py",
        "ai/playbooks/one-gateway-recovery/scripts/test_dummy_only.py",
        "ai/playbooks/tts-vc-pipeline/scripts/test_dummy.py",
        "ai/playbooks/tts-vc-recorder/scripts/test_dummy.py",
        "ai/playbooks/windows-cloud-bootstrap/scripts/test_dummy_only.py",
    ]
    for rel in unittest_paths:
        write(root / rel, UNITTEST_STUB)
    for rel in [
        "ai/playbooks/gemini-free-router/test_router.py",
        "ai/playbooks/openrouter-reviewer/test_reviewer.py",
        "ai/playbooks/tts-edge-rollout/scripts/test_validate.py",
        "ai/playbooks/tts-voice-spec/scripts/test_tts_voice_spec.py",
        "ai/playbooks/verifiable-evidence/scripts/test_evidence.py",
        "ai/playbooks/web-deploy-convention/scripts/test_check_deploy_convention.py",
    ]:
        write(root / rel, UNITTEST_STUB)
    write(root / "ai/playbooks/gcp-finops/scripts/test-audit-vm-finops.sh", "#!/usr/bin/env bash\nexit 0\n", executable=True)
    write(root / "ai/playbooks/one-gateway-recovery/scripts/test-grow-root-disk.sh", "#!/usr/bin/env bash\nexit 0\n", executable=True)

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True,
                   env=RR.git_env())
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, env=RR.git_env())
    subprocess.run(
        ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgsign=false", "commit", "-q", "-m", "base"],
        cwd=root, check=True, env=RR.git_env(),
    )
    return root


class BaseCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="rehearse-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def make_workdir(self, name: str = "work") -> Path:
        path = Path(self.tmp) / name
        path.mkdir()
        return path

    def config(self, repo: Path, workdir: Path, **overrides) -> "RR.RehearsalConfig":
        base = dict(
            work_dir=str(workdir),
            repo=str(repo),
            now="2026-12-24T13:15:00Z",
            playbooks=False,
            observe_only=False,
            simulate_days=1,
            keep=True,
            json_output=False,
        )
        base.update(overrides)
        return RR.RehearsalConfig(**base)

    def run_cli(self, args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True, errors="replace",
            cwd=str(cwd or REPO_ROOT),
        )


class PureUnitTests(BaseCase):
    def test_exit_codes_are_fixed(self) -> None:
        self.assertEqual((RR.EXIT_PASS, RR.EXIT_FAIL, RR.EXIT_USAGE, RR.EXIT_UNSUPPORTED, RR.EXIT_SAFETY), (0, 1, 2, 3, 4))
        self.assertIn("--live", RR.FORBIDDEN_BUNDLE_FLAGS)

    def test_parse_now_accepts_z_and_offset(self) -> None:
        a = RR.parse_now("2026-12-24T13:15:00Z")
        b = RR.parse_now("2026-12-24T22:15:00+09:00")
        self.assertEqual(a, b)
        for bad in ("2026-12-24T13:15:00", "not-a-date", "2026-12-24"):
            with self.assertRaises(RR.UsageError):
                RR.parse_now(bad)

    def test_workdir_preconditions(self) -> None:
        missing = Path(self.tmp) / "missing"
        with self.assertRaises(RR.UsageError):
            RR.validate_work_dir(str(missing))
        empty = self.make_workdir("empty")
        self.assertEqual(RR.validate_work_dir(str(empty)), empty.resolve())
        nonempty = self.make_workdir("nonempty")
        (nonempty / "x").write_text("x", encoding="utf-8")
        with self.assertRaises(RR.UsageError):
            RR.validate_work_dir(str(nonempty))

    def test_repo_preconditions(self) -> None:
        not_git = Path(self.tmp) / "plain"
        not_git.mkdir()
        with self.assertRaises(RR.UsageError):
            RR.inspect_repo(str(not_git))

        repo = make_fixture(str(Path(self.tmp) / "dirty"))
        info = RR.inspect_repo(str(repo))
        self.assertRegex(info.head, r"^[0-9a-f]{40}$")
        self.assertEqual(info.status_lines, [])
        (repo / "untracked.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(RR.UsageError):
            RR.inspect_repo(str(repo))

    def test_scan_secrets_and_clean(self) -> None:
        self.assertEqual(RR.scan_secrets("평범한 출력입니다 ghp_short"), [])
        token = "ghp_" + "A" * 36
        hits = RR.scan_secrets(f"토큰 {token} 노출")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["pattern"], "github_token")
        self.assertNotIn(token, json.dumps(hits))
        self.assertTrue(RR.scan_secrets("-----BEGIN RSA PRIVATE KEY-----"))
        self.assertTrue(RR.scan_secrets("Bearer " + "A" * 40))

    def test_normalize_output(self) -> None:
        work = Path("/tmp/abc/workdir")
        text = f"경로 {work}/repo 와 Ran 12 tests in 0.123s\r\n끝"
        out = RR.normalize_output(text, work)
        self.assertIn("<WORKDIR>/repo", out)
        self.assertIn("Ran 12 tests in <TIME>s", out)
        self.assertNotIn("\r", out)
        retry = RR.normalize_output("429 rate limited; retry in 1.16s (attempt 1/2)", work)
        self.assertIn("retry in <TIME>s", retry)

    def test_manifest_hash_is_canonical_and_stable(self) -> None:
        manifest = {"b": 1, "a": "한글", "manifest_sha256": "stale"}
        h1 = RR.compute_manifest_hash(manifest)
        manifest["manifest_sha256"] = "other"
        self.assertEqual(h1, RR.compute_manifest_hash(manifest))
        manifest["b"] = 2
        self.assertNotEqual(h1, RR.compute_manifest_hash(manifest))
        self.assertEqual(RR.canonical_json({"b": 1, "a": 2}), '{"a":2,"b":1}')
        self.assertIn("한글", RR.canonical_json({"a": "한글"}))

    def test_bundle_table_shape(self) -> None:
        self.assertEqual(len(RR.BUNDLES), 18)
        classes = [b["runtime_class"] for b in RR.BUNDLES]
        self.assertEqual(classes.count("Python"), 12)
        self.assertEqual(classes.count("NuShell"), 4)
        self.assertEqual(classes.count("문서 전용"), 2)
        with_cmd = [b for b in RR.BUNDLES if b.get("commands")]
        self.assertEqual(len(with_cmd), 15)
        self.assertEqual(sum(len(b["commands"]) for b in with_cmd), 16)
        no_cmd = {b["bundle"]: b for b in RR.BUNDLES if not b.get("commands")}
        self.assertEqual(set(no_cmd), {"canvas-core-mcp", "mcp-web-ui-and-cf-tunnel", "mcp-web-stack"})
        self.assertEqual(no_cmd["mcp-web-stack"]["no_command_verdict"], "UNVERIFIED")
        self.assertEqual(no_cmd["canvas-core-mcp"]["no_command_verdict"], "EXCLUDED")
        self.assertEqual(len(RR.DOCS), 8)
        self.assertEqual(set(RR.OPTION_B_BY_BUNDLE), {b["bundle"] for b in RR.BUNDLES})

    def test_option_b_counts(self) -> None:
        counts = RR.option_b_counts()
        self.assertEqual(
            (counts["noncompliant"], counts["partial"], counts["compliant"], counts["na"], counts["verdict"]),
            (4, 2, 1, 11, "OPEN"),
        )

    def test_guardrail_relations(self) -> None:
        rel = RR.guardrail_relations()
        self.assertTrue(rel["all_ok"])
        self.assertEqual((rel["H_send"], rel["H_call"], rel["D_send"]), (12, 24, 60))
        self.assertEqual((rel["I_hour"], rel["I_day"]), (3, 10))

    def test_unupported_platform_adapter(self) -> None:
        self.assertTrue(RR.PlatformAdapter("Linux", "x86_64").supported())
        win = RR.PlatformAdapter("Windows", "AMD64")
        self.assertFalse(win.supported())
        self.assertIn("지원 OS", win.unsupported_message())


class FixtureE2ETests(BaseCase):
    def test_default_run_passes_and_manifest_is_deterministic(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "a"))
        w1 = self.make_workdir("w1")
        w2 = self.make_workdir("w2")
        r1 = RR.run_rehearsal(self.config(repo, w1))
        r2 = RR.run_rehearsal(self.config(repo, w2))
        self.assertEqual(r1.exit_code, 0, r1.summary_line)
        self.assertEqual(r1.verdict, "PASS")
        self.assertEqual(r2.exit_code, 0)
        self.assertEqual(r1.manifest["manifest_sha256"], r2.manifest["manifest_sha256"])
        self.assertEqual(r1.manifest["manifest_sha256"], RR.compute_manifest_hash(r1.manifest))
        self.assertEqual(len(r1.manifest["checks"]), 20)
        self.assertEqual(r1.manifest["missing"], [])
        self.assertTrue(all(n.startswith("확인 안 함:") for n in r1.manifest["not_checked"]))
        self.assertEqual(r1.manifest["guardrails"], {
            "network_attempts": 0, "writes_outside_workdir": 0, "secret_hits": 0,
            "nu_plugin_invocations": 0, "repo_mutations": 0,
        })
        self.assertEqual(r1.manifest["option_b"]["verdict"], "OPEN")
        self.assertEqual(r1.manifest["t3"]["schedule_cron"], 0)
        self.assertFalse(r1.manifest["t3"]["event_relay_installed"])
        self.assertFalse(r1.manifest["t3"]["dry_run_default"])
        self.assertEqual(r1.manifest["t3"]["event_relay"], "0/5")
        self.assertEqual(r1.manifest["t3"]["openrouter_reviewer"], "1/5")
        self.assertEqual(r1.manifest["t3"]["release_gate"], "not_met")
        self.assertEqual(r1.manifest["excluded_irreversible"], RR.EXCLUDED_IRREVERSIBLE)
        self.assertNotIn("--live", json.dumps(r1.manifest))
        # 상태: 통과 + --keep 이므로 산출물 보존
        self.assertTrue((w1 / "manifest.json").is_file())
        self.assertTrue((w1 / "timing.json").is_file())
        self.assertTrue((w1 / "steps/S2.stdout.txt").is_file())
        self.assertNotIn(str(w1), (w1 / "manifest.json").read_text(encoding="utf-8"))
        # 체크별 기대
        verdicts = {c["id"]: c["verdict"] for c in r1.manifest["checks"]}
        self.assertEqual(verdicts["C-01"], "PASS")
        self.assertEqual(verdicts["C-03"], "PASS")
        self.assertEqual(verdicts["C-04"], "SKIP")
        self.assertEqual(verdicts["C-05"], "PASS")
        self.assertEqual(verdicts["C-06"], "PASS")
        self.assertEqual(verdicts["C-07"], "PASS")
        self.assertEqual(verdicts["C-08"], "PASS")
        self.assertEqual(verdicts["C-09"], "PASS")
        self.assertEqual(verdicts["C-10"], "PASS")
        self.assertEqual(verdicts["C-11"], "PASS")
        self.assertEqual(verdicts["C-15"], "PASS")
        self.assertEqual(verdicts["C-16"], "PASS")
        self.assertEqual(verdicts["C-17"], "PASS")
        self.assertEqual(verdicts["C-18"], "PASS")
        self.assertEqual(verdicts["C-19"], "PASS")
        self.assertEqual(verdicts["C-20"], "PASS")

    def test_observe_only_skips_s3_s5_and_records_observation(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "obs"))
        work = self.make_workdir("obs-w")
        res = RR.run_rehearsal(self.config(repo, work, observe_only=True, simulate_days=1))
        self.assertEqual(res.exit_code, 0, res.summary_line)
        m = res.manifest
        self.assertTrue(m["observe_only"])
        verdicts = {s["id"]: s["verdict"] for s in m["steps"]}
        self.assertEqual(verdicts["S3"], "SKIP")
        self.assertEqual(verdicts["S4"], "SKIP")
        self.assertEqual(verdicts["S5"], "SKIP")
        self.assertEqual(len(m["days"]), 1)
        self.assertEqual(m["days"][0]["day"], 1)
        self.assertFalse(m["days"][0]["drift"])
        self.assertIn("ai/CHARTER.md", m["days"][0]["snapshot"]["docs_sha256"])
        checks = {c["id"]: c for c in m["checks"]}
        self.assertEqual(checks["C-06"]["verdict"], "SKIP")
        self.assertTrue(checks["C-06"]["note"].startswith("확인 안 함:"))
        self.assertEqual(checks["C-03"]["verdict"], "PASS")

    def test_simulate_days_records_no_drift(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "days"))
        work = self.make_workdir("days-w")
        res = RR.run_rehearsal(self.config(repo, work, simulate_days=3))
        self.assertEqual(res.exit_code, 0, res.summary_line)
        self.assertEqual(len(res.manifest["days"]), 3)
        self.assertEqual(res.manifest["clock"]["simulated_days"], 3)
        self.assertEqual(res.manifest["clock"]["day_index"], 3)
        self.assertEqual([d["day"] for d in res.manifest["days"]], [1, 2, 3])
        self.assertTrue(all(not d["drift"] for d in res.manifest["days"]))
        self.assertEqual(res.manifest["days"][1]["clock"], "2026-12-25T13:15:00Z")

    def test_playbooks_option_runs_16_commands(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "pb"))
        work = self.make_workdir("pb-w")
        res = RR.run_rehearsal(self.config(repo, work, playbooks=True))
        self.assertEqual(res.exit_code, 0, res.summary_line)
        m = res.manifest
        b_rows = {r["id"]: r for r in m["coverage"] if r["kind"] == "bundle"}
        self.assertEqual(len(b_rows), 18)
        for bid in ("B-01", "B-02", "B-04", "B-05", "B-06", "B-07", "B-10", "B-11", "B-12", "B-13", "B-14", "B-15", "B-16", "B-17", "B-18"):
            self.assertEqual(b_rows[bid]["verdict"], "PASS", bid)
            self.assertEqual(b_rows[bid]["observed_exit"], 0, bid)
        self.assertEqual(b_rows["B-03"]["verdict"], "EXCLUDED")
        self.assertEqual(b_rows["B-09"]["verdict"], "EXCLUDED")
        self.assertEqual(b_rows["B-08"]["verdict"], "UNVERIFIED")
        checks = {c["id"]: c for c in m["checks"]}
        self.assertEqual(checks["C-04"]["verdict"], "PASS")
        self.assertEqual(m["summary"]["excluded"], 2)
        self.assertEqual(m["summary"]["unverified"], 1)
        self.assertEqual(m["summary"]["open"], 11)
        self.assertEqual(m["summary"]["pass"], 23)
        self.assertEqual(len(m["missing"]), 0)

    def test_failure_writes_retrospective_and_skips_later_steps(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "fail"), runsh_exit=1)
        work = self.make_workdir("fail-w")
        res = RR.run_rehearsal(self.config(repo, work, keep=False))
        self.assertEqual(res.exit_code, 1)
        self.assertEqual(res.verdict, "FAIL")
        self.assertFalse(res.workdir_removed)
        m = res.manifest
        verdicts = {c["id"]: c["verdict"] for c in m["checks"]}
        self.assertEqual(verdicts["C-03"], "FAIL")
        self.assertEqual(verdicts["C-06"], "SKIP")
        steps = {s["id"]: s["verdict"] for s in m["steps"]}
        self.assertEqual(steps["S2"], "FAIL")
        self.assertEqual(steps["S3"], "SKIP")
        retro = work / "out" / "retrospective.md"
        self.assertTrue(retro.is_file())
        text = retro.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("agent: pickle-dot\n"))
        for heading in ("## 실패 지점", "## 재현 명령", "## 기대와 실제", "## 분류", "## 근거",
                        "## 확인 안 함", "## 원인", "## 다음 복구자를 위한 메모", "## 되돌림", "## 상태"):
            self.assertIn(heading, text)
        self.assertNotIn(str(work), text)

    def test_docs_missing_fails_c05(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "docs"), omit_doc="ai/INDEX.md")
        work = self.make_workdir("docs-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        checks = {c["id"]: c for c in res.manifest["checks"]}
        self.assertEqual(checks["C-05"]["verdict"], "FAIL")

    def test_bootstrap_stage_missing_fails_c05(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "boot"), bootstrap_partial=True)
        work = self.make_workdir("boot-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        self.assertEqual({c["id"]: c for c in res.manifest["checks"]}["C-05"]["verdict"], "FAIL")

    def test_header_contract_mismatch_fails_c06(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "hdr"), header_broken=True)
        work = self.make_workdir("hdr-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        self.assertEqual({c["id"]: c for c in res.manifest["checks"]}["C-06"]["verdict"], "FAIL")

    def test_scope_check_failure_fails_c07(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "scope"), scope_broken=True)
        work = self.make_workdir("scope-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        self.assertEqual({c["id"]: c for c in res.manifest["checks"]}["C-07"]["verdict"], "FAIL")

    def test_cli_help_mismatch_fails_c08(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "help"), cli_help_rc=1)
        work = self.make_workdir("help-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        self.assertEqual({c["id"]: c for c in res.manifest["checks"]}["C-08"]["verdict"], "FAIL")

    def test_cli_noargs_contract_mismatch_fails_c09(self) -> None:
        repo = make_fixture(
            str(Path(self.tmp) / "noarg"),
            cli_noarg_rc={"verifiable-evidence/scripts/evidence.py": 0},
        )
        work = self.make_workdir("noarg-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        self.assertEqual({c["id"]: c for c in res.manifest["checks"]}["C-09"]["verdict"], "FAIL")

    def test_network_shim_aborts_with_exit_4(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "net"), runsh_extra="curl -s https://example.invalid/ >/dev/null 2>&1 || true")
        work = self.make_workdir("net-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 4)
        self.assertEqual(res.verdict, "SAFETY_ABORT")
        m = res.manifest
        self.assertGreaterEqual(m["guardrails"]["network_attempts"], 1)
        self.assertEqual({c["id"]: c for c in m["checks"]}["C-11"]["verdict"], "FAIL")
        self.assertTrue((work / "out" / "retrospective.md").is_file())
        self.assertIn("가드 위반", (work / "out" / "retrospective.md").read_text(encoding="utf-8"))

    def test_secret_leak_aborts_and_redacts_artifact(self) -> None:
        token = "ghp_" + "B" * 36
        repo = make_fixture(str(Path(self.tmp) / "sec"), runsh_extra=f"printf '%s\\n' '{token}'")
        work = self.make_workdir("sec-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 4)
        m = res.manifest
        self.assertEqual(m["guardrails"]["secret_hits"], 1)
        self.assertEqual({c["id"]: c for c in m["checks"]}["C-12"]["verdict"], "FAIL")
        artifact = (work / "steps" / "S2.stdout.txt").read_text(encoding="utf-8")
        self.assertNotIn(token, artifact)
        self.assertIn("REDACTED", artifact)
        self.assertNotIn(token, (work / "manifest.json").read_text(encoding="utf-8"))
        self.assertNotIn(token, (work / "out" / "retrospective.md").read_text(encoding="utf-8"))

    def test_nu_invocation_aborts_with_exit_4(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "nu"), runsh_extra="nu -c 'print 1' >/dev/null 2>&1 || true")
        work = self.make_workdir("nu-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 4)
        m = res.manifest
        self.assertGreaterEqual(m["guardrails"]["nu_plugin_invocations"], 1)
        self.assertEqual({c["id"]: c for c in m["checks"]}["C-13"]["verdict"], "FAIL")

    def test_schedule_cron_or_installed_event_relay_fails_c16(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "t3"), schedule_cron=1)
        work = self.make_workdir("t3-w")
        res = RR.run_rehearsal(self.config(repo, work))
        self.assertEqual(res.exit_code, 1)
        checks = {c["id"]: c for c in res.manifest["checks"]}
        self.assertEqual(checks["C-16"]["verdict"], "FAIL")
        self.assertGreaterEqual(res.manifest["t3"]["schedule_cron"], 1)

    def test_unsupported_platform_exits_3_without_writes(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "plat"))
        work = self.make_workdir("plat-w")
        with self.assertRaises(RR.UnsupportedPlatform) as ctx:
            RR.run_rehearsal(
                self.config(repo, work),
                platform_adapter=RR.PlatformAdapter("Windows", "AMD64"),
            )
        self.assertIn("지원 OS", str(ctx.exception))
        self.assertEqual(list(work.iterdir()), [])

    def test_precondition_failures_exit_2_without_writes(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "pre"))
        nonempty = self.make_workdir("ne")
        (nonempty / "x.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(RR.UsageError):
            RR.run_rehearsal(self.config(repo, nonempty))
        self.assertEqual([p.name for p in nonempty.iterdir()], ["x.txt"])

        empty = self.make_workdir("empty2")
        with self.assertRaises(RR.UsageError):
            RR.run_rehearsal(self.config(repo, empty, now="not-a-time"))
        self.assertEqual(list(empty.iterdir()), [])

        dirty = make_fixture(str(Path(self.tmp) / "dirtyrepo"))
        (dirty / "dirty.txt").write_text("x", encoding="utf-8")
        work = self.make_workdir("dirty-w")
        with self.assertRaises(RR.UsageError):
            RR.run_rehearsal(self.config(dirty, work))
        self.assertEqual(list(work.iterdir()), [])

    def test_pass_cleans_workdir_unless_keep(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "clean"))
        work = self.make_workdir("clean-w")
        res = RR.run_rehearsal(self.config(repo, work, keep=False))
        self.assertEqual(res.exit_code, 0, res.summary_line)
        self.assertTrue(res.workdir_removed)
        self.assertFalse(work.exists())

    def test_no_now_marks_c17_unverified(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "nonow"))
        work = self.make_workdir("nonow-w")
        res = RR.run_rehearsal(self.config(repo, work, now=None))
        self.assertEqual(res.exit_code, 0, res.summary_line)
        checks = {c["id"]: c for c in res.manifest["checks"]}
        self.assertEqual(checks["C-17"]["verdict"], "SKIP")
        self.assertTrue(checks["C-17"]["note"].startswith("확인 안 함:"))
        self.assertFalse(res.manifest["clock"]["injected"])

    def test_time_budget_warn_and_fail(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "time"))
        work = self.make_workdir("time-w")
        # 예산(30초) 초과 경고 구간: 31초
        res_warn = RR.run_rehearsal(self.config(repo, work), monotonic=iter([0.0, 31.0]).__next__)
        self.assertEqual(res_warn.exit_code, 0, res_warn.summary_line)
        self.assertEqual({c["id"]: c for c in res_warn.manifest["checks"]}["C-19"]["verdict"], "WARN")

        work2 = self.make_workdir("time-w2")
        res_fail = RR.run_rehearsal(self.config(repo, work2), monotonic=iter([0.0, 61.0]).__next__)
        self.assertEqual(res_fail.exit_code, 1)
        self.assertEqual({c["id"]: c for c in res_fail.manifest["checks"]}["C-19"]["verdict"], "FAIL")


class CliTests(BaseCase):
    def test_help_exits_0(self) -> None:
        proc = self.run_cli(["--help"])
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--work-dir", proc.stdout)

    def test_unknown_and_live_flag_exit_2(self) -> None:
        for flag in ("--live", "--no-such-flag"):
            proc = self.run_cli([flag])
            self.assertEqual(proc.returncode, 2, flag)

    def test_cli_precondition_exit_2(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "cli"))
        work = self.make_workdir("cli-w")
        (work / "x").write_text("x", encoding="utf-8")
        proc = self.run_cli(["--work-dir", str(work), "--repo", str(repo)])
        self.assertEqual(proc.returncode, 2)

        empty = self.make_workdir("cli-empty")
        proc = self.run_cli(["--work-dir", str(empty), "--repo", str(repo), "--now", "bad"])
        self.assertEqual(proc.returncode, 2)

        proc = self.run_cli(["--work-dir", str(empty), "--repo", str(repo), "--simulate-days", "0"])
        self.assertEqual(proc.returncode, 2)

    def test_cli_json_pass_and_manifest_file(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "json"))
        work = self.make_workdir("json-w")
        proc = self.run_cli([
            "--work-dir", str(work), "--repo", str(repo), "--now", "2026-12-24T13:15:00Z",
            "--keep", "--json",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema_version"], "rehearsal-manifest/v1")
        self.assertEqual(payload["verdict"], "PASS")
        self.assertEqual(payload["exit_code"], 0)
        manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["manifest_sha256"], manifest["manifest_sha256"])
        self.assertIn("재건 리허설: PASS", proc.stderr)

    def test_cli_unsupported_platform_exit_3(self) -> None:
        repo = make_fixture(str(Path(self.tmp) / "cpplat"))
        work = self.make_workdir("cpplat-w")
        config = self.config(repo, work)
        with self.assertRaises(RR.UnsupportedPlatform):
            RR.run_rehearsal(config, platform_adapter=RR.PlatformAdapter("Darwin", "arm64"))
        self.assertEqual(list(work.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
