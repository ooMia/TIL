"""Publication tests: fake only gh I/O; manifests and mirror writes stay real."""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import import_experiences  # noqa: E402
import index_discussions  # noqa: E402
import publish_discussion as publisher  # noqa: E402

REPO = "example-org/example-repo"
TITLE = "Example QnA"
OLD = "Original v0.1.0\n"
BODY = '# v0.2.0\n\n한글, quotes " and literal $(command)\n\nNo frontmatter.\n'
COMMENT = "Review rationale\n\nKeep these exact lines.\n"
URL = f"https://github.com/{REPO}/discussions/9"
MARKER = "<!-- experience-sync:"


class FakeGh:
    """Stateful external service at the subprocess boundary, including lost replies."""

    def __init__(self):
        self.node = {
            "id": "D_9",
            "number": 9,
            "url": URL,
            "title": TITLE,
            "body": OLD,
            "category": {"id": "CAT_QNA", "name": "QnA", "slug": "qna"},
            "createdAt": "2026-12-01T00:00:00Z",
            "publishedAt": "2026-12-01T00:00:00Z",
            "updatedAt": "2026-12-02T00:00:00Z",
            "author": {"login": "example-user"},
            "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
        }
        self.comments = [
            {
                "id": f"C_{n}",
                "url": f"{URL}#discussioncomment-{n}",
                "body": f"other {n}",
            }
            for n in range(3)
        ]
        self.writes = []
        self.events = []
        self.ignore_update = False
        self.lose_update_reply = False
        self.lose_comment_reply = False
        self.drop_comment = False
        self.sync_failure = False
        self.omit_catalog_target = False
        self.catalog_changes = {}
        self.read_hook = None

    def __call__(self, args, **kwargs):
        if args[:3] != ["gh", "api", "graphql"] or kwargs.get("shell", False):
            raise AssertionError(f"unexpected process: {args}")
        if not kwargs.get("check") or not kwargs.get("capture_output"):
            raise AssertionError("gh output/errors must be checked")
        if "--paginate" in args:
            self.events.append("sync")
            if self.sync_failure:
                raise subprocess.CalledProcessError(1, args, stderr="fetch failed")
            catalog_node = {**self.node, **self.catalog_changes}
            nodes = [] if self.omit_catalog_target else [catalog_node]
            listing = {
                "nodes": nodes,
                "pageInfo": {"hasNextPage": False, "endCursor": None},
            }
            data = [{"data": {"repository": {"discussions": listing}}}]
        else:
            if "--input" not in args or args[args.index("--input") + 1] != "-":
                raise AssertionError("use JSON stdin, not shell interpolation")
            payload = json.loads(kwargs["input"])
            query, variables = payload["query"], payload["variables"]
            if "updateDiscussion(" in query:
                value = variables["input"]
                if value["discussionId"] != "D_9":
                    raise AssertionError("wrong mutation target")
                self.writes.append("body")
                self.events.append("update")
                if not self.ignore_update:
                    self.node["body"] = value["body"]
                    if "title" in value:
                        self.node["title"] = value["title"]
                if self.lose_update_reply:
                    raise subprocess.TimeoutExpired(args, 120)
                data = {"data": {"updateDiscussion": {"discussion": {"id": "D_9"}}}}
            elif "addDiscussionComment(" in query:
                value = variables["input"]
                if value["discussionId"] != "D_9":
                    raise AssertionError("wrong comment target")
                self.writes.append("comment")
                self.events.append("add")
                comment = {
                    "id": "C_RELEASE",
                    "url": f"{URL}#discussioncomment-99",
                    "body": value["body"],
                }
                if not self.drop_comment:
                    self.comments.append(comment)
                if self.lose_comment_reply:
                    raise subprocess.TimeoutExpired(args, 120)
                data = {
                    "data": {
                        "addDiscussionComment": {"comment": comment}
                    }
                }
            else:
                if (
                    variables.get("owner") != REPO.split("/")[0]
                    or variables.get("name") != REPO.split("/")[1]
                ):
                    raise AssertionError("wrong repository")
                if variables.get("number") != 9:
                    raise AssertionError("wrong discussion number")
                cursor = variables.get("endCursor")
                offset = int(cursor) if cursor is not None else 0
                self.events.append(f"read:{offset}")
                if self.read_hook:
                    hook, self.read_hook = self.read_hook, None
                    hook()
                end = offset + 2
                more = end < len(self.comments)
                discussion = dict(self.node)
                discussion["comments"] = {
                    "nodes": self.comments[offset:end],
                    "pageInfo": {
                        "hasNextPage": more,
                        "endCursor": str(end) if more else None,
                    },
                }
                data = {
                    "data": {
                        "repository": {
                            "nameWithOwner": REPO,
                            "discussion": discussion,
                        }
                    }
                }
        return subprocess.CompletedProcess(args, 0, json.dumps(data), "")


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "plans"
        self.folder.mkdir()
        self.plan = self.folder / "release.toml"
        (self.folder / "body.md").write_bytes(BODY.encode())
        (self.folder / "comment.md").write_bytes(COMMENT.encode())
        baseline = hashlib.sha256(OLD.encode()).hexdigest()
        self.plan.write_text(
            'version = "0.2.0"\n'
            f'repository = "{REPO}"\n'
            "number = 9\n"
            'category = "QnA"\n'
            f'title = "{TITLE}"\n'
            'body_file = "body.md"\n'
            'comment_file = "comment.md"\n'
            f'expected_body_sha256 = "{baseline}"\n',
            encoding="utf-8",
        )
        self.gh = FakeGh()
        self.enterContext(patch("subprocess.run", self.gh))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def run_cli(self, apply=True, extra=()):
        args = [
            "--plan",
            str(self.plan),
            "--repo",
            REPO,
            "--out-dir",
            str(self.root / "experience" / "github"),
            *extra,
        ]
        if apply:
            args.append("--apply")
        return publisher.main(args)

    def test_preview_reads_remote_without_writes_and_shows_reviewable_hashes(self):
        before = {
            p.relative_to(self.root): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }
        self.assertEqual(self.run_cli(apply=False), 0)
        after = {
            p.relative_to(self.root): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }
        self.assertEqual(before, after)
        self.assertEqual(self.gh.writes, [])
        self.assertNotIn("sync", self.gh.events)
        text = self.output.getvalue()
        for value in (
            "0.2.0",
            URL,
            "QnA",
            hashlib.sha256(BODY.encode()).hexdigest(),
            hashlib.sha256(COMMENT.encode()).hexdigest(),
            hashlib.sha256(OLD.encode()).hexdigest(),
        ):
            self.assertIn(value, text)

    def test_dry_run_flag_is_a_preview_without_writes(self):
        self.assertEqual(self.run_cli(apply=False, extra=("--dry-run",)), 0)
        self.assertEqual(self.gh.writes, [])
        self.assertNotIn("sync", self.gh.events)

    def test_apply_preserves_headerless_body_verifies_order_syncs_and_reruns_without_duplicates(
        self,
    ):
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.gh.node["body"], BODY)
        self.assertEqual(self.gh.writes, ["body", "comment"])
        release = self.gh.comments[-1]
        self.assertTrue(release["body"].startswith(COMMENT))
        self.assertIn(MARKER, release["body"])
        self.assertLess(self.gh.events.index("update"), self.gh.events.index("add"))
        self.assertTrue(
            any(
                e.startswith("read:")
                for e in self.gh.events[
                    self.gh.events.index("update") + 1 : self.gh.events.index("add")
                ]
            )
        )
        self.assertLess(self.gh.events.index("add"), self.gh.events.index("sync"))
        mirror = self.root / "experience/github/9.md"
        header, body = import_experiences.split(mirror.read_text())
        self.assertEqual(body, BODY)
        self.assertEqual(header["github"]["number"], 9)
        self.assertEqual(header["github"]["repository"], REPO)
        self.assertIn("[9.md](9.md)", (mirror.parent / "INDEX.md").read_text())
        saved = mirror.read_bytes()
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.gh.writes, ["body", "comment"])
        self.assertEqual(mirror.read_bytes(), saved)
        self.assertIn("read:2", self.gh.events)

    def test_repo_mismatch_refuses_before_remote_read(self):
        status = publisher.main(
            [
                "--plan",
                str(self.plan),
                "--repo",
                "other-org/other-repo",
                "--out-dir",
                str(self.root / "experience" / "github"),
            ]
        )
        self.assertNotEqual(status, 0)
        self.assertEqual(self.gh.writes, [])
        self.assertEqual(self.gh.events, [])

    def test_changed_remote_body_refuses_before_mutation(self):
        self.gh.node["body"] = "Someone else's newer draft"
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, [])
        self.assertNotIn("sync", self.gh.events)
        self.assertIn("expected_body_sha256", self.errors.getvalue())

    def test_wrong_category_refuses_before_mutation(self):
        self.gh.node["category"] = {"id": "OTHER", "name": "General", "slug": "general"}
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, [])

    def test_unexpected_current_title_is_not_overwritten(self):
        self.gh.node["title"] = "Renamed by someone else"
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.node["title"], "Renamed by someone else")
        self.assertEqual(self.gh.writes, [])
        self.assertNotIn("sync", self.gh.events)

    def test_catalog_missing_published_target_does_not_write_local_files(self):
        self.gh.omit_catalog_target = True
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, ["body", "comment"])
        self.assertFalse((self.root / "experience/github/9.md").exists())
        self.assertFalse((self.root / "experience/github/INDEX.md").exists())

    def assert_catalog_drift_blocked(self, change):
        self.gh.catalog_changes = change
        self.assertNotEqual(self.run_cli(), 0)
        self.assertFalse((self.root / "experience/github/9.md").exists())
        self.assertFalse((self.root / "experience/github/INDEX.md").exists())
        self.assertEqual(self.gh.writes, ["body", "comment"])

    def test_catalog_body_drift_blocks_sync(self):
        self.assert_catalog_drift_blocked({"body": "Newer remote edit"})

    def test_catalog_id_drift_blocks_sync(self):
        self.assert_catalog_drift_blocked({"id": "D_DIFFERENT"})

    def test_catalog_number_drift_blocks_sync(self):
        self.assert_catalog_drift_blocked(
            {"number": 10, "url": URL.removesuffix("9") + "10"}
        )

    def test_catalog_url_drift_blocks_sync(self):
        self.assert_catalog_drift_blocked({"url": URL + "-wrong"})

    def test_catalog_title_drift_blocks_sync(self):
        self.assert_catalog_drift_blocked({"title": "Changed title"})

    def test_catalog_category_drift_blocks_sync(self):
        self.assert_catalog_drift_blocked(
            {"category": {"name": "General", "slug": "general"}}
        )

    def test_completed_release_does_not_overwrite_a_remote_revert(self):
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.gh.node["body"] = OLD
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.node["body"], OLD)
        self.assertEqual(self.gh.writes, ["body", "comment"])

    def test_body_readback_mismatch_never_posts_comment_or_syncs(self):
        self.gh.ignore_update = True
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, ["body"])
        self.assertNotIn("sync", self.gh.events)
        self.assertIn("body", self.errors.getvalue())

    def test_lost_update_reply_is_requeried_not_repeated(self):
        self.gh.lose_update_reply = True
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.gh.writes, ["body", "comment"])

    def test_lost_comment_reply_discovers_existing_marker_without_duplicate(self):
        self.gh.lose_comment_reply = True
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.gh.writes, ["body", "comment"])
        self.assertEqual(sum(MARKER in c["body"] for c in self.gh.comments), 1)

    def test_unconfirmed_comment_attempt_blocks_blind_resubmission_across_runs(self):
        self.gh.lose_comment_reply = True
        self.gh.drop_comment = True
        self.assertNotEqual(self.run_cli(), 0)
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, ["body", "comment"])
        self.assertNotIn("sync", self.gh.events)
        self.assertIn("unconfirmed", self.errors.getvalue().lower())

    def run_with_comment_error(self, error):
        def gh(args, **kwargs):
            if "addDiscussionComment(" in (kwargs.get("input") or ""):
                body = {"data": {"addDiscussionComment": None}, "errors": [error]}
                raise subprocess.CalledProcessError(1, args, output=json.dumps(body))
            return self.gh(args, **kwargs)

        with patch("subprocess.run", gh):
            return self.run_cli()

    def test_rejected_comment_clears_receipt_and_allows_rerun(self):
        error = {"type": "FORBIDDEN", "message": "refused"}
        self.assertNotEqual(self.run_with_comment_error(error), 0)
        self.assertIn("FORBIDDEN", self.errors.getvalue())
        self.assertEqual(list(self.folder.glob(".publish-state-*.json")), [])
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.gh.writes, ["body", "comment"])

    def test_untyped_comment_error_keeps_receipt_and_blocks_rerun(self):
        error = {"message": "Something went wrong while executing your query."}
        self.assertNotEqual(self.run_with_comment_error(error), 0)
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, ["body"])

    def test_missing_out_dir_is_rejected_before_remote_calls(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            with self.assertRaises(SystemExit) as ctx:
                publisher.main(["--plan", str(self.plan), "--repo", REPO])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--out-dir", output.getvalue())
        self.assertEqual(self.gh.writes, [])
        self.assertEqual(self.gh.events, [])

    def test_other_repository_out_dir_is_rejected_before_remote_writes(self):
        out = self.root / "experience" / "github"
        out.mkdir(parents=True)
        state = out / ".import-state.json"
        state.write_text('{"_repository": "other-org/other-repo"}\n')
        before = state.read_bytes()
        self.assertNotEqual(self.run_cli(), 0)
        self.assertIn("another or unknown repository", self.errors.getvalue())
        self.assertEqual(self.gh.writes, [])
        self.assertEqual(state.read_bytes(), before)

    def test_same_release_with_changed_comment_is_rejected_before_other_changes(self):
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        (self.folder / "comment.md").write_text("Changed rationale\n")
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, ["body", "comment"])

    def test_sync_failure_reports_remote_completion_and_safe_resume(self):
        self.gh.sync_failure = True
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, ["body", "comment"])
        errors = self.errors.getvalue()
        self.assertIn("body", errors)
        self.assertIn("verified", errors)
        self.assertIn("sync", errors)
        self.gh.sync_failure = False
        self.assertEqual(self.run_cli(), 0, self.errors.getvalue())
        self.assertEqual(self.gh.writes, ["body", "comment"])
        self.assertTrue((self.root / "experience/github/INDEX.md").is_file())

    def test_local_mirror_conflict_is_not_reported_as_publish_success(self):
        out = self.root / "experience/github"
        out.mkdir(parents=True)
        (out / "9.md").write_text("Keep untracked local work\n")
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual((out / "9.md").read_text(), "Keep untracked local work\n")
        self.assertEqual(self.gh.writes, ["body", "comment"])

    def test_symlink_source_is_rejected_without_remote_mutation(self):
        body = self.folder / "body.md"
        body.unlink()
        body.symlink_to(self.folder / "comment.md")
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, [])

    def test_source_changed_during_remote_read_is_not_published(self):
        self.gh.read_hook = lambda: (self.folder / "body.md").write_text(
            "Unreviewed bytes"
        )
        self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual(self.gh.writes, [])


if __name__ == "__main__":
    unittest.main()
