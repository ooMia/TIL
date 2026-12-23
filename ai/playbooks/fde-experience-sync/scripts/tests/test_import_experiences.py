import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import import_experiences as imp  # noqa: E402

REPO = "example-org/example-repo"


def node(
    number=7,
    body="---\nschema:\n  ref: https://example.org/schema\nsource:\n  refs: [https://example.org/6]\n---\n\n# 한글\n\n---\n\n본문  \n",
    category="experiences",
):
    return dict(
        id=f"D_{number}",
        number=number,
        title="한글: review #1",
        url=f"https://github.com/{REPO}/discussions/{number}",
        author={"login": "example-user"},
        category={"name": category.title(), "slug": category},
        labels={"nodes": [{"name": "Structured"}], "pageInfo": {"hasNextPage": False}},
        createdAt="2026-12-01T00:00:00Z",
        publishedAt="2026-12-01T00:00:00Z",
        updatedAt="2026-12-01T01:00:00Z",
        body=body,
    )


def pages(*nodes):
    return [
        {
            "data": {
                "repository": {
                    "discussions": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": list(nodes),
                    }
                }
            }
        }
    ]


class ImportTests(unittest.TestCase):
    def test_structured_refs_body_and_determinism(self):
        n = node()
        result = imp.render(n, REPO)
        header, body = imp.split(result.decode())
        self.assertEqual(body, imp.split(n["body"])[1])
        self.assertEqual(header["schema"]["ref"], "https://example.org/schema")
        self.assertEqual(header["source"]["refs"], ["https://example.org/6"])
        self.assertEqual(header["github"]["labels"], ["Structured"])
        self.assertEqual(header["github"]["repository"], REPO)
        self.assertEqual(header["github"]["updated_at"], n["updatedAt"])
        self.assertEqual(result, imp.render(n, REPO))

    def test_draft_and_literal_body_bytes(self):
        content = (
            "\r\n# Draft\r\n\r\n"
            + chr(96) * 3
            + "yaml\r\n---\r\nfoo: bar\r\n"
            + chr(96) * 3
        )
        n = node(
            8,
            "---\r\ntemplate:\r\n  ref: https://example.org/draft\r\n---\r\n" + content,
        )
        meta, body = imp.split(imp.render(n, REPO).decode())
        self.assertEqual(meta["template"]["ref"], "https://example.org/draft")
        self.assertEqual(body, content)

    def test_frontmatter_no_header_and_unsafe_input(self):
        self.assertEqual(
            imp.split(imp.render(node(body="# Plain\n"), REPO).decode())[1], "# Plain\n"
        )
        for bad in (
            "---\na: 1\na: 2\n---\n",
            "---\n- x\n---\n",
            "---\na: [\n---\n",
            "---\na: 1\n",
            "---\ngithub: mine\n---\n",
            "---\na: 1\n---\n\n---\nb: 2\n---\n",
        ):
            with self.subTest(bad=bad), self.assertRaises(imp.FrontmatterError):
                imp.render(node(body=bad), REPO)

    def test_fetch_dry_run_repeat_remote_update_and_conflict(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / "github"
            data = pages(
                node(), node(6, "# Draft\n"), node(99, "# General\n", "general")
            )
            self.assertEqual(
                [6, 7],
                [n["number"] for n in imp.select_discussions(data, REPO)],
            )
            chosen = imp.select_discussions(data, REPO)
            self.assertEqual(imp.sync(out, chosen, apply=False, repo=REPO), 0)
            self.assertFalse(out.exists())
            self.assertEqual(imp.sync(out, chosen, apply=True, repo=REPO), 0)
            saved = sorted(p.name for p in out.glob("*.md"))
            self.assertEqual(saved, ["6.md", "7.md"])
            before = {p: p.stat().st_mtime_ns for p in out.iterdir()}
            self.assertEqual(imp.sync(out, chosen, apply=True, repo=REPO), 0)
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in out.iterdir()})
            remote = node(body="# 바뀐 원격\n")
            self.assertEqual(imp.sync(out, [remote], apply=True, repo=REPO), 0)
            self.assertEqual((out / "7.md").read_bytes(), imp.render(remote, REPO))
            self.assertTrue((out / "6.md").exists())
            (out / "7.md").write_bytes(b"local edit")
            self.assertEqual(
                imp.sync(out, [node(body="# Another\n")], apply=True, repo=REPO), 1
            )
            self.assertEqual((out / "7.md").read_bytes(), b"local edit")

    def test_staging_files_and_bad_yaml_left_untouched(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / "github"
            out.mkdir()
            (out / "7.md").write_bytes(b"pre-existing")
            self.assertEqual(
                imp.sync(out, [node(), node(8, "---\na: [\n---\n")], apply=True, repo=REPO),
                2,
            )
            self.assertEqual((out / "7.md").read_bytes(), b"pre-existing")
            self.assertFalse((out / "8.md").exists())

    def test_page_contract_and_gh_read_only_command(self):
        first = pages(node(6))[0]
        first["data"]["repository"]["discussions"]["pageInfo"] = {
            "hasNextPage": True,
            "endCursor": "page2",
        }
        data = [first, *pages(node(7))]
        with patch.object(
            imp.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps(data))
        ) as run:
            self.assertEqual(
                [6, 7],
                [n["number"] for n in imp.select_discussions(imp.fetch(REPO), REPO)],
            )
        self.assertEqual(
            run.call_args.args[0][:5], ["gh", "api", "graphql", "--paginate", "--slurp"]
        )
        self.assertIn(f"owner={REPO.split('/')[0]}", run.call_args.args[0])
        for bad in (
            [first],
            [{"errors": [{"message": "partial"}]}],
            pages(node(7), node(7)),
        ):
            with self.assertRaises(ValueError):
                imp.select_discussions(bad, REPO)

    def test_repository_identifier_and_categories_parsing(self):
        self.assertEqual(imp.split_repo("example-org/example-repo"), ("example-org", "example-repo"))
        for bad in ("", "single", "a/b/c", "../x", "a/..", "a/ b", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                imp.split_repo(bad)
        self.assertEqual(imp.parse_categories("experiences, qna"), ("experiences", "qna"))
        self.assertIsNone(imp.parse_categories(None))
        with self.assertRaises(ValueError):
            imp.parse_categories(" , ")

    def test_templates_git_fast_forward_and_local_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            upstream = root / "upstream"
            cache = root / ".template-checkout"
            dest = root / "templates"

            def git(path, *args):
                return imp.subprocess.run(
                    ["git", "-C", str(path), *args],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout

            upstream.mkdir()
            git(upstream, "init", "-b", "main")
            git(upstream, "config", "user.email", "fixture@example.invalid")
            git(upstream, "config", "user.name", "Fixture")
            git(upstream, "config", "commit.gpgsign", "false")
            source = upstream / "discussions"
            source.mkdir()
            (source / "a-template.md").write_bytes(b"v1\n")
            (source / "b-template.md").write_bytes(b"v1\n")
            git(upstream, "add", ".")
            git(upstream, "commit", "-m", "initial")
            git(root, "clone", str(upstream), str(cache))
            dest.mkdir()
            (dest / "a-template.md").write_bytes(b"v1\n")
            (dest / "b-template.md").write_bytes(b"my edit\n")
            (dest / "local.md").write_bytes(b"local only\n")
            original = git(cache, "rev-parse", "HEAD")
            (source / "a-template.md").write_bytes(b"v2\n")
            (source / "b-template.md").write_bytes(b"v2\n")
            (source / "c-template.md").write_bytes(b"new\n")
            git(upstream, "add", ".")
            git(upstream, "commit", "-m", "refresh")

            def sync_templates(apply):
                return imp.sync_templates(
                    apply=apply,
                    templates_dir=dest,
                    checkout_dir=cache,
                    remote=str(upstream),
                )

            self.assertEqual(sync_templates(False), 1)
            self.assertEqual(git(cache, "rev-parse", "HEAD"), original)
            self.assertEqual((dest / "a-template.md").read_bytes(), b"v1\n")
            self.assertEqual(sync_templates(True), 1)
            self.assertEqual((dest / "a-template.md").read_bytes(), b"v2\n")
            self.assertEqual((dest / "b-template.md").read_bytes(), b"my edit\n")
            self.assertEqual((dest / "c-template.md").read_bytes(), b"new\n")
            self.assertEqual((dest / "local.md").read_bytes(), b"local only\n")
            stamp = (dest / "a-template.md").stat().st_mtime_ns
            self.assertEqual(sync_templates(True), 1)
            self.assertEqual((dest / "a-template.md").stat().st_mtime_ns, stamp)
            (cache / "discussions" / "a-template.md").write_bytes(b"dirty\n")
            with self.assertRaisesRegex(ValueError, "clean"):
                sync_templates(True)

    def test_pyyaml_safe_loader_rejects_nested_duplicates_and_tags(self):
        import yaml

        self.assertTrue(issubclass(imp.StrictLoader, yaml.SafeLoader))
        for header in (
            "outer: {key: first, key: second}",
            "x: !unknown hello",
            "base: &base {x: 1}\nchild: {<<: *base, <<: *base}",
        ):
            with self.subTest(header=header), self.assertRaises(imp.FrontmatterError):
                imp.render(node(body=f"---\n{header}\n---\n# Body\n"), REPO)


class DiscussionSyncTests(unittest.TestCase):
    def run_main(self, root, data, *args):
        import contextlib
        import io

        output = io.StringIO()
        argv = [
            *args,
            "--repo",
            REPO,
            "--out-dir",
            str(root / "experience" / "github"),
        ]
        with (
            patch.object(imp, "fetch", return_value=data),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            try:
                status = imp.main(argv)
            except SystemExit as exc:
                status = exc.code
        return status, output.getvalue()

    def test_default_selection_includes_qna_but_not_general(self):
        data = pages(
            node(9, "# QnA\n", "qna"),
            node(1, "# General\n", "general"),
            node(7),
        )
        self.assertEqual(
            [7, 9],
            [item["number"] for item in imp.select_discussions(data, REPO)],
        )

    def test_headerless_qna_keeps_body_and_discussion_number(self):
        body = "# QnA\r\n\r\n질문  \r\n답변\r\n---\r\n원문"
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "github"
            chosen = imp.select_discussions(pages(node(9, body, "qna")), REPO)
            self.assertEqual(imp.sync(out, chosen, apply=True, repo=REPO), 0)
            self.assertTrue((out / "9.md").is_file())
            saved = (out / "9.md").read_bytes()
            self.assertTrue(saved.endswith(body.encode("utf-8")))
            header, content = imp.split(saved.decode("utf-8"))
            self.assertEqual(content, body)
            self.assertEqual(header["github"]["number"], 9)
            self.assertEqual(header["github"]["category"], "qna")

    def test_qna_local_edit_is_preserved_when_remote_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "github"
            initial = imp.select_discussions(
                pages(node(9, "# Initial\n", "qna")), REPO
            )
            self.assertEqual(imp.sync(out, initial, apply=True, repo=REPO), 0)
            self.assertTrue((out / "9.md").is_file())
            (out / "9.md").write_bytes(b"my local edit\n")
            remote = imp.select_discussions(pages(node(9, "# Remote\n", "qna")), REPO)
            self.assertEqual(imp.sync(out, remote, apply=True, repo=REPO), 1)
            self.assertEqual((out / "9.md").read_bytes(), b"my local edit\n")

    def test_cli_scopes_mirrors_but_indexes_all_categories(self):
        data = pages(
            node(7), node(9, "# QnA\n", "qna"), node(1, "# General\n", "general")
        )
        for target, numbers in (
            ("experiences", ["7"]),
            ("qna", ["9"]),
            ("discussions", ["7", "9"]),
        ):
            with (
                self.subTest(target=target),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                status, output = self.run_main(root, data, target, "--apply")
                self.assertEqual(status, 0, output)
                out = root / "experience" / "github"
                actual = sorted(p.stem for p in out.glob("*.md") if p.stem.isdigit())
                self.assertEqual(actual, numbers)
                self.assertTrue((out / "INDEX.md").is_file())
                catalog = (out / "INDEX.md").read_text()
                self.assertIn(f"# {REPO} Discussions", catalog)
                for number in (1, 7, 9):
                    self.assertIn(f"/discussions/{number}", catalog)
                    self.assertEqual(
                        f"({number}.md)" in catalog, str(number) in numbers
                    )

    def test_number_filter_preserves_full_paginated_index(self):
        first = pages(node(7), node(1, "# General\n", "general"))[0]
        first["data"]["repository"]["discussions"]["pageInfo"] = {
            "hasNextPage": True,
            "endCursor": "second",
        }
        data = [first, *pages(node(9, "# QnA\n", "qna"))]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(
                root, data, "discussions", "--number", "9", "--apply"
            )
            self.assertEqual(status, 0, output)
            out = root / "experience" / "github"
            self.assertTrue((out / "9.md").is_file())
            self.assertFalse((out / "7.md").exists())
            catalog = (out / "INDEX.md").read_text()
            self.assertIn("[9.md](9.md)", catalog)
            self.assertIn("/discussions/7", catalog)
            self.assertIn("/discussions/1", catalog)
            self.assertNotIn("(7.md)", catalog)

    def test_default_target_remains_experiences(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(
                root, pages(node(7), node(9, "# QnA\n", "qna")), "--apply"
            )
            self.assertEqual(status, 0, output)
            out = root / "experience" / "github"
            self.assertTrue((out / "7.md").is_file())
            self.assertFalse((out / "9.md").exists())
            self.assertTrue((out / "INDEX.md").is_file())
            self.assertIn("/discussions/9", (out / "INDEX.md").read_text())

    def test_dry_run_does_not_create_mirrors_or_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(
                root, pages(node(9, "# QnA\n", "qna")), "discussions"
            )
            self.assertEqual(status, 0, output)
            self.assertFalse((root / "experience").exists())

    def test_full_response_is_validated_before_any_writes(self):
        first = pages(node(9, "# QnA\n", "qna"))[0]
        first["data"]["repository"]["discussions"]["pageInfo"] = {
            "hasNextPage": True,
            "endCursor": "second",
        }
        invalid_url = node(1, "# General\n", "general")
        invalid_url["url"] = "https://example.invalid/discussions/1"
        incomplete_labels = node(1, "# General\n", "general")
        incomplete_labels["labels"]["pageInfo"]["hasNextPage"] = True
        cases = (
            [first],
            [first, {"errors": [{"message": "partial response"}]}],
            pages(node(9, "# QnA\n", "qna"), node(9, "# Duplicate\n", "general")),
            pages(node(9, "# QnA\n", "qna"), invalid_url),
            pages(node(9, "# QnA\n", "qna"), incomplete_labels),
        )
        for data in cases:
            with self.subTest(data=data), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                status, output = self.run_main(root, data, "discussions", "--apply")
                self.assertEqual(status, 2, output)
                self.assertFalse((root / "experience").exists())

    def test_missing_repo_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = __import__("io").StringIO()
            import contextlib

            with (
                patch.object(imp, "fetch", return_value=pages(node(7))),
                contextlib.redirect_stderr(output),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    imp.main(["discussions", "--out-dir", str(Path(directory) / "x")])
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("--repo", output.getvalue())

    def test_missing_out_dir_is_rejected_without_fetch_or_writes(self):
        import contextlib
        import io

        output = io.StringIO()
        with (
            patch.object(imp, "fetch") as fetch,
            contextlib.redirect_stderr(output),
        ):
            with self.assertRaises(SystemExit) as ctx:
                imp.main(["discussions", "--repo", REPO])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--out-dir", output.getvalue())
        fetch.assert_not_called()

    def test_other_repository_state_is_rejected_without_changing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(root, pages(node(9)), "--apply")
            self.assertEqual(status, 0, output)
            out = root / "experience" / "github"
            before = {
                name: (out / name).read_bytes()
                for name in ("9.md", "INDEX.md", ".import-state.json")
            }
            other_repo = "other-org/other-repo"
            other_node = node(9)
            other_node["url"] = f"https://github.com/{other_repo}/discussions/9"
            import contextlib
            import io

            errors = io.StringIO()
            with (
                patch.object(imp, "fetch", return_value=pages(other_node)),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(errors),
            ):
                status = imp.main(
                    [
                        "discussions",
                        "--repo",
                        other_repo,
                        "--out-dir",
                        str(out),
                        "--apply",
                    ]
                )
            self.assertEqual(status, 2)
            self.assertIn("another or unknown repository", errors.getvalue())
            for name, data in before.items():
                self.assertEqual((out / name).read_bytes(), data, name)
            # 같은 저장소의 갱신은 계속 성공한다.
            status, output = self.run_main(root, pages(node(9)), "--apply")
            self.assertEqual(status, 0, output)
            self.assertIn(REPO.lower(), (out / ".import-state.json").read_text())

    def test_apply_with_no_discussions_still_records_repository_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "github"
            self.assertEqual(imp.sync(out, [], apply=True, repo=REPO), 0)
            state = json.loads((out / ".import-state.json").read_text())
            self.assertEqual(state["_repository"], REPO.lower())
            with self.assertRaisesRegex(ValueError, "another or unknown repository"):
                imp.sync(out, [], apply=True, repo="other-org/other-repo")


if __name__ == "__main__":
    unittest.main()
