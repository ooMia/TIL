import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import index_discussions as indexer  # noqa: E402
from index_discussions import render, rows_from_pages  # noqa: E402

REPO = "example-org/example-repo"


def article(n, slug):
    return {
        "id": str(n),
        "number": n,
        "title": f"제목 [{n}]: 예 | 시",
        "url": f"https://github.com/{REPO}/discussions/{n}",
        "category": {"name": slug.title(), "slug": slug},
        "labels": {"nodes": [{"name": "Draft"}], "pageInfo": {"hasNextPage": False}},
        "updatedAt": "2026-12-01T00:00:00Z",
        "createdAt": "2026-12-01T00:00:00Z",
        "publishedAt": "2026-12-01T00:00:00Z",
        "author": {"login": "example-user"},
        "body": f"# Discussion {n}\n",
    }


def page(nodes, more=False):
    return {
        "data": {
            "repository": {
                "discussions": {
                    "nodes": nodes,
                    "pageInfo": {
                        "hasNextPage": more,
                        "endCursor": "cursor" if more else None,
                    },
                }
            }
        }
    }


class IndexTest(unittest.TestCase):
    def test_all_categories_pagination_and_mirror(self):
        rows = rows_from_pages(
            [page([article(8, "experiences")], True), page([article(1, "general")])],
            {"8"},
            REPO,
        )
        result = render(rows, REPO)
        self.assertIn(f"# {REPO} Discussions", result)
        self.assertIn("discussions/1", result)
        self.assertIn("General", result)
        self.assertIn("[8.md](8.md)", result)
        self.assertNotIn("(1.md)", result)
        self.assertIn("Draft", result)
        self.assertEqual(result, render(list(reversed(rows)), REPO))

    def test_incomplete_pages_and_ids_are_rejected(self):
        for pages in (
            [page([article(4, "general")], True)],
            [page([article(8, "experiences"), article(8, "experiences")])],
            [{"errors": [{"message": "partial"}]}],
        ):
            with self.assertRaises(ValueError):
                rows_from_pages(pages, set(), REPO)

    def test_foreign_repository_urls_are_rejected(self):
        foreign = article(5, "experiences")
        foreign["url"] = "https://github.com/other-org/other-repo/discussions/5"
        with self.assertRaises(ValueError):
            rows_from_pages([page([foreign])], set(), REPO)


class IndexSyncTest(unittest.TestCase):
    def run_main(self, root, pages, *args):
        output = io.StringIO()
        argv = [
            *args,
            "--repo",
            REPO,
            "--out-dir",
            str(root / "experience" / "github"),
        ]
        with (
            patch.object(indexer, "fetch", return_value=pages),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            status = indexer.main(argv)
        return status, output.getvalue()

    def test_apply_syncs_supported_bodies_before_linking_catalog(self):
        pages = [
            page([article(7, "experiences")], True),
            page([article(9, "qna"), article(1, "general")]),
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(root, pages, "--apply")
            self.assertEqual(status, 0, output)
            out = root / "experience" / "github"
            self.assertTrue((out / "9.md").is_file())
            self.assertTrue((out / "7.md").is_file())
            self.assertFalse((out / "1.md").exists())
            catalog = (out / "INDEX.md").read_text()
            self.assertIn("[9.md](9.md)", catalog)
            self.assertIn("[7.md](7.md)", catalog)
            self.assertIn("/discussions/1", catalog)
            self.assertNotIn("(1.md)", catalog)

    def test_preview_never_creates_or_claims_absent_local_copies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(root, [page([article(9, "qna")])])
            self.assertEqual(status, 0, output)
            self.assertFalse((root / "experience").exists())
            self.assertIn("/discussions/9", output)
            self.assertNotIn("(9.md)", output)

    def test_local_conflict_is_retained_and_returns_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "experience" / "github"
            out.mkdir(parents=True)
            (out / "9.md").write_bytes(b"my existing local draft\n")
            status, output = self.run_main(root, [page([article(9, "qna")])], "--apply")
            self.assertEqual(status, 1, output)
            self.assertEqual((out / "9.md").read_bytes(), b"my existing local draft\n")
            self.assertIn("[9.md](9.md)", (out / "INDEX.md").read_text())

    def test_later_page_error_keeps_catalog_and_writes_no_bodies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "experience" / "github"
            out.mkdir(parents=True)
            (out / "INDEX.md").write_bytes(b"old complete catalog\n")
            pages = [
                page([article(9, "qna")], True),
                {"errors": [{"message": "partial response"}]},
            ]
            status, output = self.run_main(root, pages, "--apply")
            self.assertEqual(status, 2, output)
            self.assertFalse((out / "9.md").exists())
            self.assertEqual((out / "INDEX.md").read_bytes(), b"old complete catalog\n")

    def test_symlink_is_not_a_catalog_local_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "experience" / "github"
            out.mkdir(parents=True)
            source = root / "elsewhere.md"
            source.write_bytes(b"not a discussion mirror\n")
            (out / "9.md").symlink_to(source)
            status, output = self.run_main(root, [page([article(9, "qna")])], "--apply")
            self.assertEqual(status, 2, output)
            self.assertNotIn("(9.md)", (out / "INDEX.md").read_text())
            self.assertEqual(source.read_bytes(), b"not a discussion mirror\n")

    def test_custom_categories_limit_mirror_but_not_index(self):
        pages = [page([article(9, "qna"), article(7, "experiences")])]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            status, output = self.run_main(root, pages, "--categories", "qna", "--apply")
            self.assertEqual(status, 0, output)
            out = root / "experience" / "github"
            self.assertTrue((out / "9.md").is_file())
            self.assertFalse((out / "7.md").exists())
            catalog = (out / "INDEX.md").read_text()
            self.assertIn("/discussions/7", catalog)
            self.assertIn("[9.md](9.md)", catalog)

    def test_missing_out_dir_is_rejected_before_fetch(self):
        output = io.StringIO()
        with (
            patch.object(indexer, "fetch") as fetch,
            contextlib.redirect_stderr(output),
        ):
            with self.assertRaises(SystemExit) as ctx:
                indexer.main(["--repo", REPO])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--out-dir", output.getvalue())
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
