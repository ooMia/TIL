"""Sync configured category mirrors and catalog every Discussion of a repository."""

import argparse
from html import escape
import json
from pathlib import Path
import subprocess
import sys

from import_experiences import (
    SUPPORTED_CATEGORIES,
    atomic_write,
    fetch,
    parse_categories,
    regular_bytes,
    safe_directory,
    select_discussions,
    split_repo,
    sync,
)


def rows_from_pages(pages, mirrors, repo):
    if not isinstance(pages, list) or not pages:
        raise ValueError("no API pages")
    rows = []
    seen = set()
    for index, page in enumerate(pages):
        if page.get("errors"):
            raise ValueError("GraphQL returned errors")
        repo_data = page["data"]["repository"]
        if repo_data is None:
            raise ValueError("repository unavailable")
        listing = repo_data["discussions"]
        more = index + 1 < len(pages)
        info = listing["pageInfo"]
        if info["hasNextPage"] is not more or (more and not info["endCursor"]):
            raise ValueError("incomplete discussion pagination")
        for item in listing["nodes"]:
            n = item["number"]
            if type(n) is not int or n < 1 or n in seen:
                raise ValueError("invalid or duplicate discussion number")
            seen.add(n)
            expected = f"https://github.com/{repo}/discussions/{n}"
            if item["url"].casefold() != expected.casefold():
                raise ValueError(f"unexpected URL for discussion #{n}")
            labels = item["labels"]
            if labels is not None and labels["pageInfo"]["hasNextPage"] is not False:
                raise ValueError(f"incomplete labels for discussion #{n}")
            rows.append(
                (
                    n,
                    item["title"],
                    expected,
                    item["category"]["name"],
                    "미확인"
                    if labels is None
                    else ", ".join(sorted(x["name"] for x in labels["nodes"])),
                    item["updatedAt"],
                    str(n) in mirrors,
                )
            )
    return rows


def md(value):
    result = escape(" ".join(value.split()), quote=False)
    for char in "\\[]|*_~" + chr(96):
        result = result.replace(char, "\\" + char)
    return result


def render(rows, repo):
    lines = [
        f"# {repo} Discussions",
        "",
        "| 번호 · 제목 | 카테고리 | 라벨 | 수정 시각 (UTC) | 로컬 사본 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for n, title, url, category, labels, updated, mirrored in sorted(rows):
        local = f"[{n}.md]({n}.md)" if mirrored else "—"
        lines.append(
            f"| [#{n} {md(title)}]({url}) | {md(category)} | "
            f"{md(labels) or '—'} | {md(updated)} | {local} |"
        )
    return "\n".join(lines) + "\n"


def write_index(out, pages, *, apply, repo):
    """Catalog every category, linking only regular local copies that exist."""
    safe_directory(out.parent)
    safe_directory(out)
    mirrors = {
        file.stem
        for file in out.glob("*.md")
        if file.stem.isascii()
        and file.stem.isdigit()
        and file.is_file()
        and not file.is_symlink()
    }
    rows = rows_from_pages(pages, mirrors, repo)
    result = render(rows, repo)
    if not apply:
        print(result, end="")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    path = out / "INDEX.md"
    before = regular_bytes(path)
    data = result.encode("utf-8")
    if before != data:
        atomic_write(path, data, before)
    print(f"{len(rows)} discussions: {path}")
    return 0


def sync_catalog(out, pages, *, apply, repo, categories=None, number=None):
    """Sync a selected mirror scope and index the same complete API response."""
    out = Path(out)
    safe_directory(out.parent)
    safe_directory(out)
    # Validate the entire catalog before writing even a selected discussion.
    render(rows_from_pages(pages, set(), repo), repo)
    selected = select_discussions(pages, repo, categories)
    if number is not None:
        if type(number) is not int or number < 1:
            raise ValueError("discussion number must be a positive integer")
        selected = [item for item in selected if item["number"] == number]
        if not selected:
            raise ValueError("number not found in selected discussion categories")
    status = sync(out, selected, apply=apply, repo=repo)
    write_index(out, pages, apply=apply, repo=repo)
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    mode.add_argument(
        "--apply",
        action="store_true",
        help="sync category mirrors and write INDEX.md in --out-dir",
    )
    parser.add_argument("--repo", required=True, help="GitHub repository owner/name")
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="mirror and INDEX directory",
    )
    parser.add_argument(
        "--categories",
        help="comma separated category slugs to mirror "
        f"(default: {','.join(SUPPORTED_CATEGORIES)})",
    )
    parser.add_argument("--number", type=int, help="sync only this discussion number")
    parser.add_argument(
        "--from-json", type=Path, help="use a saved gh GraphQL response"
    )
    args = parser.parse_args(argv)
    try:
        split_repo(args.repo)
        categories = parse_categories(args.categories)
        pages = json.loads(args.from_json.read_bytes()) if args.from_json else fetch(args.repo)
        return sync_catalog(
            args.out_dir,
            pages,
            apply=args.apply,
            repo=args.repo,
            categories=categories,
            number=args.number,
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Index failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
