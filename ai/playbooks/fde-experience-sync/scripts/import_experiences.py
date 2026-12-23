"""Sync GitHub Discussion mirrors and template copies into a local checkout.

Every repository and directory is supplied by the caller (``--repo``,
``--out-dir``, ``--templates-dir``, ``--templates-checkout``); nothing is
hardcoded to one owner, repository or machine path. Publishing is a separate,
explicit action handled by ``publish_discussion.py``.
"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
from yaml import YAMLError

SUPPORTED_CATEGORIES = ("experiences", "qna")
DEFAULT_OUT_DIR = Path("experience") / "github"
DEFAULT_TEMPLATES_DIR = Path("templates")
DEFAULT_TEMPLATES_CHECKOUT = Path(".template-checkout")

QUERY = """
query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    discussions(first: 50, after: $endCursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id number url title body createdAt publishedAt updatedAt
        author { login }
        category { name slug }
        labels(first: 100) { nodes { name } pageInfo { hasNextPage } }
      }
    }
  }
}
"""

_REPO_PART = re.compile(r"[A-Za-z0-9_.-]+")


class FrontmatterError(ValueError):
    pass


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            tag = key.tag
            if tag == "tag:yaml.org,2002:merge":
                identity = (tag, None)
            else:
                value = self.construct_object(key, deep=deep)
                if not isinstance(value, str):
                    raise yaml.YAMLError("frontmatter mapping keys must be strings")
                identity = ("key", value)
            if identity in keys:
                raise yaml.YAMLError("duplicate YAML key")
            keys.add(identity)
        return super().construct_mapping(node, deep=deep)


def split_repo(repo):
    """Validate an ``owner/name`` repository identifier and split it."""
    if not isinstance(repo, str):
        raise ValueError("repository must be a string in owner/name form")
    parts = repo.split("/")
    if len(parts) != 2:
        raise ValueError(f"invalid repository identifier: {repo!r}")
    for part in parts:
        if part in ("", ".", "..") or _REPO_PART.fullmatch(part) is None:
            raise ValueError(f"invalid repository identifier: {repo!r}")
    return parts[0], parts[1]


def parse_categories(values):
    """Turn a comma separated ``--categories`` value into a tuple of slugs."""
    if values is None:
        return None
    if isinstance(values, str):
        values = values.split(",")
    result = tuple(v.strip() for v in values if isinstance(v, str) and v.strip())
    if not result:
        raise ValueError("categories must contain at least one slug")
    return result


def load_yaml(source):
    return yaml.load(source, Loader=StrictLoader)


def split(markdown):
    """Recognize only the Markdown envelope; let YAML parse its contents."""
    stream = io.StringIO(markdown, newline="")
    first = stream.readline()
    if first.removeprefix("\ufeff").rstrip("\r\n").rstrip(" \t") != "---":
        return {}, markdown
    lines = []
    for line in stream:
        if line.rstrip("\r\n").rstrip(" \t") == "---":
            body = stream.read()
            try:
                loaded = load_yaml("".join(lines))
            except YAMLError as exc:
                raise FrontmatterError("invalid or duplicate-key YAML") from exc
            if loaded is not None and (
                not isinstance(loaded, dict)
                or not all(isinstance(k, str) for k in loaded)
            ):
                raise FrontmatterError("expected a mapping with string keys")
            # A second frontmatter-looking mapping immediately after the first
            # is ambiguous; reject rather than consume or duplicate it.
            tail = io.StringIO(body.lstrip("\r\n"), newline="")
            if tail.readline().rstrip("\r\n").rstrip(" \t") == "---":
                block = []
                for following in tail:
                    if following.rstrip("\r\n").rstrip(" \t") == "---":
                        try:
                            candidate = load_yaml("".join(block))
                        except YAMLError:
                            break
                        if isinstance(candidate, dict):
                            raise FrontmatterError("multiple leading YAML blocks")
                        break
                    block.append(following)
            return loaded if loaded is not None else {}, body
        lines.append(line)
    raise FrontmatterError("missing frontmatter closing delimiter")


def render(node, repo):
    header, body = split(node["body"])
    if "github" in header:
        raise FrontmatterError("upstream uses reserved github key")
    labels = node["labels"]
    if labels is not None and labels["pageInfo"]["hasNextPage"] is not False:
        raise ValueError("label response incomplete")
    header["github"] = {
        "repository": repo,
        "number": node["number"],
        "id": node["id"],
        "url": node["url"],
        "title": node["title"],
        "category": node["category"]["slug"],
        "labels": None
        if labels is None
        else sorted(item["name"] for item in labels["nodes"]),
        "author": (node["author"] or {}).get("login"),
        "created_at": node["createdAt"],
        "published_at": node["publishedAt"],
        "updated_at": node["updatedAt"],
    }
    output = yaml.safe_dump(header, allow_unicode=True, sort_keys=False)
    return ("---\n" + output + "---\n" + body).encode("utf-8")


def fetch(repo):
    owner, name = split_repo(repo)
    result = subprocess.run(
        [
            "gh",
            "api",
            "graphql",
            "--paginate",
            "--slurp",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "-f",
            f"query={QUERY}",
        ],
        check=True,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
    )
    return json.loads(result.stdout)


def select_discussions(pages, repo, categories=None):
    categories = set(SUPPORTED_CATEGORIES if categories is None else categories)
    if not isinstance(pages, list) or not pages:
        raise ValueError("no API pages")
    selected = {}
    seen = set()
    for idx, page in enumerate(pages):
        if page.get("errors"):
            raise ValueError("GraphQL errors; no files written")
        repo_data = page["data"]["repository"]
        if repo_data is None:
            raise ValueError("repository unavailable")
        listing = repo_data["discussions"]
        more = idx < len(pages) - 1
        info = listing["pageInfo"]
        if info["hasNextPage"] is not more or (more and not info["endCursor"]):
            raise ValueError("incomplete discussion pagination")
        for node in listing["nodes"]:
            number = node["number"]
            if type(number) is not int or number < 1 or number in seen:
                raise ValueError("invalid or duplicate discussion number")
            seen.add(number)
            if node["category"]["slug"] in categories:
                if (
                    node["url"].casefold()
                    != f"https://github.com/{repo}/discussions/{number}".casefold()
                ):
                    raise ValueError("unexpected discussion URL")
                selected[number] = node
    return [selected[number] for number in sorted(selected)]


def regular_bytes(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"not a regular file: {path.name}")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data, expected):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        tmp.write_bytes(data)
        if regular_bytes(path) != expected:
            raise ValueError(f"concurrent change: {path.name}")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def lock_exclusive(handle):
    """Take a non-blocking exclusive lock on ``handle`` (POSIX and Windows)."""
    try:
        import fcntl
    except ImportError:  # Windows
        import msvcrt

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise BlockingIOError("another process holds the lock") from None
    else:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def sync(out, discussions, *, apply, repo):
    for folder in (out.parent, out):
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError(f"unsafe output folder: {folder}")
    if not apply:
        return sync_files(out, discussions, apply=False, repo=repo)
    out.mkdir(parents=True, exist_ok=True)
    lock = out / ".import.lock"
    if lock.is_symlink():
        raise ValueError("unsafe lock path")
    with lock.open("a+b") as handle:
        lock_exclusive(handle)
        return sync_files(out, discussions, apply=True, repo=repo)


def load_state(out, repo):
    """Read the sync state, refusing a folder owned by another repository."""
    initial = regular_bytes(out / ".import-state.json")
    state = json.loads(initial) if initial is not None else {}
    if not isinstance(state, dict) or not all(
        isinstance(v, str) for v in state.values()
    ):
        raise ValueError("invalid import state")
    repo_key = "_repository"
    repo_id = repo.lower()
    if state and state.get(repo_key) != repo_id:
        raise ValueError(
            "output state belongs to another or unknown repository; use a new --out-dir"
        )
    state[repo_key] = repo_id
    return state, initial


def sync_files(out, discussions, *, apply, repo):
    state_path = out / ".import-state.json"
    state, initial = load_state(out, repo)
    status = 0
    for node in discussions:
        number = node["number"]
        if type(number) is not int or number < 1:
            raise ValueError("invalid discussion number")
        key = str(number)
        dest = out / f"{key}.md"
        try:
            data = render(node, repo)
            observed = regular_bytes(dest)
        except (ValueError, TypeError, KeyError, YAMLError) as exc:
            print(f"invalid   {dest.name}: {exc}", file=sys.stderr)
            status = 2
            continue
        if observed == data:
            action = "unchanged"
        elif observed is None:
            action = "create"
        elif digest(observed) == state.get(key):
            action = "update"
        else:
            print(
                f"conflict  {dest.name}: local changes or untracked file",
                file=sys.stderr,
            )
            status = max(status, 1)
            continue
        prefix = "" if apply else "dry-run "
        print(f"{prefix}{action:9} {dest.name}")
        if apply:
            if observed != data:
                atomic_write(dest, data, observed)
            if state.get(key) != digest(data):
                state[key] = digest(data)
                updated = (json.dumps(state, sort_keys=True, indent=2) + "\n").encode()
                atomic_write(state_path, updated, initial)
                initial = updated
    if apply:
        updated = (json.dumps(state, sort_keys=True, indent=2) + "\n").encode()
        if updated != initial:
            atomic_write(state_path, updated, initial)
    return status


def git(directory, *args):
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
    ).stdout.strip()


def safe_directory(path):
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError(f"unsafe directory: {path}")


def read_templates(checkout):
    source = checkout / "discussions"
    safe_directory(source)
    templates = {}
    for file in sorted(source.glob("*-template.md")):
        templates[file.name] = regular_bytes(file)
    if not templates:
        raise ValueError("no template files in discussions/")
    return templates


def sync_templates(*, apply, templates_dir, checkout_dir, remote):
    templates_dir = Path(templates_dir)
    checkout_dir = Path(checkout_dir)
    for folder in (templates_dir, checkout_dir, checkout_dir.parent):
        safe_directory(folder)
    if not checkout_dir.exists():
        if not apply:
            print("dry-run clone template checkout, then populate templates/")
            return 0
        checkout_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=".template-clone-", dir=checkout_dir.parent
        ) as tmp:
            new = Path(tmp) / "checkout"
            git(
                checkout_dir.parent,
                "clone",
                "--sparse",
                "--single-branch",
                "--branch",
                "main",
                remote,
                str(new),
            )
            git(new, "sparse-checkout", "set", "--no-cone", "/discussions/")
            if checkout_dir.exists() or checkout_dir.is_symlink():
                raise ValueError("checkout appeared during clone")
            new.rename(checkout_dir)
    if (
        Path(git(checkout_dir, "rev-parse", "--show-toplevel")).resolve()
        != checkout_dir.resolve()
    ):
        raise ValueError(
            f"{checkout_dir.name} is not a standalone checkout"
        )
    if (
        git(checkout_dir, "remote", "get-url", "origin") != remote
        or git(checkout_dir, "branch", "--show-current") != "main"
    ):
        raise ValueError(
            "template checkout remote must match --templates-repo and branch must be main"
        )
    if git(checkout_dir, "status", "--porcelain"):
        raise ValueError(
            "template checkout must be clean before sync; finish template PR work first"
        )

    before = read_templates(checkout_dir)
    current = before
    if apply:
        git(checkout_dir, "pull", "--ff-only", "origin", "main")
        if git(checkout_dir, "rev-parse", "HEAD") != git(
            checkout_dir, "rev-parse", "FETCH_HEAD"
        ):
            raise ValueError(
                "template main has local commits; templates/ was not updated"
            )
        current = read_templates(checkout_dir)
        templates_dir.mkdir(exist_ok=True)
    else:
        head = git(checkout_dir, "rev-parse", "HEAD")
        upstream = git(
            checkout_dir, "ls-remote", "--exit-code", "origin", "refs/heads/main"
        )
        if upstream.split("\t", 1)[0] != head:
            print("dry-run upstream differs; apply will try a fast-forward")
        print("dry-run local comparison uses the current checkout")

    status = 0
    for name, data in current.items():
        path = templates_dir / name
        local = regular_bytes(path)
        if local == data:
            action = "unchanged"
        elif local is None:
            action = "create"
        elif local == before.get(name):
            action = "update"
        else:
            print(
                f"conflict  {path.name}: local template differs; retained",
                file=sys.stderr,
            )
            status = 1
            continue
        print(f"{'' if apply else 'dry-run '}{action:9} {path.name}")
        if apply and action != "unchanged":
            atomic_write(path, data, local)
    return status


def _template_remote(templates_repo):
    return f"https://github.com/{templates_repo}.git"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "publish":
        from publish_discussion import main as publish_main

        return publish_main(argv[1:])
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Use 'publish --help' for explicit publication.",
    )
    parser.add_argument(
        "target",
        nargs="?",
        choices=["templates", "experiences", "qna", "discussions"],
        default="experiences",
        help="local sync scope; discussions includes Experiences and QnA",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    mode.add_argument(
        "--apply", action="store_true", help="write local copies and INDEX"
    )
    parser.add_argument(
        "--repo",
        help="GitHub repository as owner/name (required for discussion sync)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="mirror and INDEX directory (required for discussion sync)",
    )
    parser.add_argument(
        "--categories",
        help="comma separated category slugs to mirror "
        f"(default: {','.join(SUPPORTED_CATEGORIES)})",
    )
    parser.add_argument(
        "--templates-dir",
        type=Path,
        default=DEFAULT_TEMPLATES_DIR,
        help=f"template copy directory (default: {DEFAULT_TEMPLATES_DIR})",
    )
    parser.add_argument(
        "--templates-checkout",
        type=Path,
        default=DEFAULT_TEMPLATES_CHECKOUT,
        help=f"sparse template checkout (default: {DEFAULT_TEMPLATES_CHECKOUT})",
    )
    parser.add_argument(
        "--templates-repo",
        help="template source repository as owner/name (default: --repo)",
    )
    parser.add_argument(
        "--number",
        type=int,
        help="sync one discussion; INDEX still lists all categories",
    )
    parser.add_argument(
        "--from-json", type=Path, help="offline gh GraphQL page fixture"
    )
    args = parser.parse_args(argv)
    try:
        if args.target == "templates":
            if args.number is not None or args.from_json is not None:
                parser.error(
                    "--number and --from-json are only for discussion sync"
                )
            templates_repo = args.templates_repo or args.repo
            if not templates_repo:
                parser.error("--templates-repo or --repo is required for templates")
            split_repo(templates_repo)
            return sync_templates(
                apply=args.apply,
                templates_dir=args.templates_dir,
                checkout_dir=args.templates_checkout,
                remote=_template_remote(templates_repo),
            )
        if not args.repo:
            parser.error("--repo owner/name is required for discussion sync")
        split_repo(args.repo)
        if args.out_dir is None:
            parser.error("--out-dir is required for discussion sync")
        from index_discussions import sync_catalog

        data = json.loads(args.from_json.read_bytes()) if args.from_json else fetch(args.repo)
        if args.target == "discussions":
            categories = parse_categories(args.categories)
        else:
            if args.categories:
                parser.error("--categories is only valid with the discussions target")
            categories = (args.target,)
        return sync_catalog(
            args.out_dir,
            data,
            apply=args.apply,
            repo=args.repo,
            categories=categories,
            number=args.number,
        )
    except subprocess.CalledProcessError as exc:
        print(
            exc.stderr.strip() if exc.stderr else "external command failed",
            file=sys.stderr,
        )
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        subprocess.TimeoutExpired,
    ) as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
