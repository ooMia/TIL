#!/usr/bin/env python3
"""churn_baseline.py 단위 시험. 임시 git 저장소를 만들어 네트워크 없이 돈다.

실행:
  python3 -m unittest discover -s ai/analytics/churn-baseline/tests -v
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "churn_baseline.py"

_spec = importlib.util.spec_from_file_location("churn_baseline", SCRIPT)
cb = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("churn_baseline", cb)
_spec.loader.exec_module(cb)


def git_env(extra: dict | None = None) -> dict:
    env = os.environ.copy()
    env.update(
        {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
    )
    if extra:
        env.update(extra)
    return env


class FixtureRepo:
    """임시 git 저장소. commit() 은 파일 변경과 커밋을 한 번에 한다."""

    def __init__(self, root: Path):
        self.root = root
        subprocess.run(
            ["git", "init", "-q", "--template=", "-b", "main", str(root)],
            check=True, env=git_env(),
        )

    def commit(self, files: dict, date: str, message: str = "c") -> None:
        for rel, content in files.items():
            path = self.root / rel
            if content is None:
                if path.exists():
                    path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True, env=git_env())
        stamp = f"{date}T12:00:00+00:00"
        subprocess.run(
            ["git", "-C", str(self.root), "commit", "-q", "--allow-empty", "-m", message],
            check=True, env=git_env({"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}),
        )


def run_cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8", env=git_env(),
    )


class ChurnBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = FixtureRepo(Path(cls._tmp.name) / "repo")
        r = cls.repo
        r.commit(
            {
                "ai/INDEX.md": "index\nline1\nline2\n",
                "ai/playbooks/cold/README.md": "cold\n",
                "ai/playbooks/hot/README.md": "hot\nv1\nv2\n",
                "ai/playbooks/append/README.md": "append\n",
                "ai/한글 문서.md": "처음\n",
                "ai/deleted.md": "bye\n",
                "other/notes.md": "x\n",
            },
            "2026-12-22",
        )
        r.commit(
            {
                "ai/INDEX.md": "index\nchanged\n",
                "ai/playbooks/hot/README.md": "hot\nv1 changed\n",
                "ai/playbooks/append/README.md": "append\nmore\n",
                "ai/한글 문서.md": "처음\n둘째\n",
            },
            "2026-12-23",
        )
        r.commit(
            {
                "ai/INDEX.md": "index\nchanged again\nline\n",
                "ai/playbooks/hot/README.md": "hot\nv1 changed\nv3\n",
            },
            "2026-12-24",
        )
        r.commit(
            {
                "ai/INDEX.md": "index\nfinal\n",
                "ai/playbooks/hot/README.md": "hot\nfinal\n",
                "ai/deleted.md": None,
                "other/notes.md": "x\ny\n",
            },
            "2026-12-25",
        )
        cls.analysis = cb.analyze(rev="HEAD", cwd=str(cls.repo.root))
        cls.by_path = {f.path: f for f in cls.analysis.files}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    # --- 집계 ---
    def test_commit_count_and_scope(self):
        self.assertEqual(self.analysis.commit_count, 4)
        self.assertIn("ai/INDEX.md", self.by_path)
        self.assertNotIn("other/notes.md", self.by_path)

    def test_file_stats(self):
        idx = self.by_path["ai/INDEX.md"]
        self.assertEqual(idx.commits, 4)
        self.assertEqual(idx.created, "2026-12-22")
        self.assertEqual(idx.last_modified, "2026-12-25")
        self.assertGreater(idx.deletions, 0)
        self.assertGreaterEqual(idx.rewrite_commits, 2)
        self.assertTrue(idx.in_head)
        self.assertGreater(idx.del_ratio, 0.0)

    def test_cold_file_has_one_commit(self):
        cold = self.by_path["ai/playbooks/cold/README.md"]
        self.assertEqual(cold.commits, 1)
        self.assertEqual(cold.created, cold.last_modified)
        self.assertFalse(cold.append_only)

    def test_append_only_exception(self):
        stat = self.by_path["ai/playbooks/append/README.md"]
        self.assertEqual(stat.commits, 2)
        self.assertEqual(stat.deletions, 0)
        self.assertEqual(stat.rewrite_commits, 0)
        self.assertTrue(stat.append_only)
        self.assertIn(stat, self.analysis.append_only())

    def test_deleted_file_not_in_head(self):
        stat = self.by_path["ai/deleted.md"]
        self.assertFalse(stat.in_head)
        self.assertNotIn(stat, self.analysis.cold())
        self.assertNotIn(stat, self.analysis.hot())

    def test_korean_and_space_path(self):
        stat = self.by_path["ai/한글 문서.md"]
        self.assertEqual(stat.commits, 2)
        self.assertEqual(stat.deletions, 0)
        self.assertTrue(stat.append_only)

    # --- 분류 ---
    def test_hot_candidates_exclude_append_only(self):
        hot = [f.path for f in self.analysis.hot()]
        self.assertEqual(hot[0], "ai/INDEX.md")
        self.assertIn("ai/playbooks/hot/README.md", hot)
        self.assertNotIn("ai/playbooks/append/README.md", hot)
        self.assertNotIn("ai/playbooks/cold/README.md", hot)

    def test_hot_min_threshold(self):
        low = cb.analyze(rev="HEAD", hot_min=2, cwd=str(self.repo.root))
        hot_paths = [f.path for f in low.hot()]
        # append-only(2커밋, 삭제 0)는 hot_min 2에서도 제외된다.
        self.assertNotIn("ai/playbooks/append/README.md", hot_paths)
        self.assertIn("ai/한글 문서.md", [f.path for f in low.append_only()])
        high = cb.analyze(rev="HEAD", hot_min=5, cwd=str(self.repo.root))
        self.assertEqual(high.hot(), [])

    def test_cold_candidates(self):
        cold = [f.path for f in self.analysis.cold()]
        self.assertIn("ai/playbooks/cold/README.md", cold)
        self.assertNotIn("ai/deleted.md", cold)
        self.assertNotIn("ai/INDEX.md", cold)

    def test_scope_filter(self):
        scoped = cb.analyze(rev="HEAD", scopes=("ai/playbooks",), cwd=str(self.repo.root))
        paths = {f.path for f in scoped.files}
        self.assertTrue(all(p.startswith("ai/playbooks/") for p in paths), paths)
        self.assertNotIn("ai/INDEX.md", paths)
        self.assertIn("ai/playbooks/hot/README.md", paths)

    def test_since_filter(self):
        recent = cb.analyze(rev="HEAD", since="2026-12-24", cwd=str(self.repo.root))
        self.assertEqual(recent.commit_count, 2)
        idx = {f.path: f for f in recent.files}["ai/INDEX.md"]
        self.assertEqual(idx.commits, 2)
        self.assertEqual(idx.created, "2026-12-24")

    # --- 트리거 경로 ---
    def test_glob_regex(self):
        self.assertTrue(cb.glob_regex("ai/*.md").match("ai/INDEX.md"))
        self.assertFalse(cb.glob_regex("ai/*.md").match("ai/playbooks/x/README.md"))
        self.assertTrue(cb.glob_regex("ai/playbooks/*/README.md").match("ai/playbooks/hot/README.md"))
        self.assertTrue(cb.glob_regex("ai/analytics/**").match("ai/analytics/churn-baseline/tests/test_x.py"))
        self.assertFalse(cb.glob_regex("ai/analytics/**").match("ai/agents/claude.md"))

    def test_trigger_counts(self):
        counts = {item["pattern"]: item["matched"] for item in self.analysis.trigger_counts()}
        self.assertEqual(counts["ai/*.md"], 2)  # ai/INDEX.md, ai/한글 문서.md (ai/deleted.md 는 HEAD 에 없음)
        self.assertEqual(counts["ai/playbooks/*/README.md"], 3)
        self.assertEqual(counts["ai/agents/*.md"], 0)

    # --- 렌더링 ---
    def test_render_markdown_sections(self):
        text = cb.render_markdown(self.analysis)
        for heading in ("## 요약", "## Hot 후보", "## `append-only` 예외", "## Cold 후보", "## 트리거 대상 경로"):
            self.assertIn(heading, text)
        self.assertIn("ai/INDEX.md", text)
        self.assertIn("ai/playbooks/cold/README.md", text)
        self.assertIn("`ai/*.md`", text)

    def test_render_markdown_top_limit(self):
        limited = cb.analyze(rev="HEAD", top=1, cwd=str(self.repo.root))
        text = cb.render_markdown(limited)
        hot_section = text.split("## Hot 후보")[1].split("## `append-only`")[0]
        rows = [line for line in hot_section.splitlines() if line.startswith("| ") and "---" not in line]
        # 헤더 1줄 + 데이터 1줄
        self.assertEqual(len(rows), 2)

    # --- CLI ---
    def test_cli_help_exit_zero(self):
        proc = run_cli("--help", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--hot-min", proc.stdout)

    def test_cli_unknown_option_exit_two(self):
        proc = run_cli("--nope", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 2)

    def test_cli_hot_min_too_small_exit_two(self):
        proc = run_cli("--hot-min", "1", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 2)

    def test_cli_json_output(self):
        proc = run_cli("--json", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["rev"], "HEAD")
        self.assertEqual(data["commit_count"], 4)
        self.assertEqual(data["hot"][0]["path"], "ai/INDEX.md")
        self.assertEqual(data["cold_count"], len(data["cold"]))
        self.assertEqual(len(data["trigger_paths"]), len(cb.TRIGGER_PATHS))

    def test_cli_markdown_output(self):
        proc = run_cli("--top", "3", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("# churn baseline", proc.stdout)
        self.assertIn("ai/playbooks/cold/README.md", proc.stdout)

    def test_cli_trigger_paths_only(self):
        proc = run_cli("--trigger-paths", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("`ai/playbooks/*/README.md`", proc.stdout)
        self.assertNotIn("## Hot 후보", proc.stdout)

    def test_cli_unknown_rev_exit_three(self):
        proc = run_cli("--rev", "no-such-rev", cwd=self.repo.root)
        self.assertEqual(proc.returncode, 3)
        self.assertIn("오류", proc.stderr)

    def test_cli_not_a_git_repo_exit_three(self):
        with tempfile.TemporaryDirectory() as empty:
            proc = run_cli(cwd=Path(empty))
            self.assertEqual(proc.returncode, 3)
            self.assertIn("오류", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
