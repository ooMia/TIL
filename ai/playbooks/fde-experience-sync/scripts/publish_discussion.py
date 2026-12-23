"""Preview or publish one reviewed update to an existing GitHub Discussion."""

import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib

import index_discussions
from import_experiences import (
    atomic_write,
    fetch,
    load_state,
    lock_exclusive,
    regular_bytes,
    safe_directory,
    split_repo,
)


READ = """
query PublishDiscussion($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    discussion(number: $number) {
      id number url title body category { id name }
      comments(first: 100, after: $endCursor) {
        nodes { id url body }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""
UPDATE = """
mutation PublishBody($input: UpdateDiscussionInput!) {
  updateDiscussion(input: $input) { discussion { id } }
}
"""
COMMENT = """
mutation PublishReview($input: AddDiscussionCommentInput!) {
  addDiscussionComment(input: $input) { comment { id url } }
}
"""
ERRORS = (
    OSError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    subprocess.SubprocessError,
)
MARKER_PREFIX = "<!-- experience-sync:"
PLAN_FIELDS = {
    "version",
    "repository",
    "number",
    "category",
    "title",
    "body_file",
    "comment_file",
    "expected_body_sha256",
}


class PublishError(ValueError):
    def __init__(self, message, progress):
        super().__init__(message)
        self.progress = dict(progress)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_source(path):
    for parent in path.parents:
        safe_directory(parent)
    data = regular_bytes(path)
    if data is None:
        raise ValueError(f"missing source file: {path}")
    return data


def _load(path):
    path = Path(path).absolute()
    raw = _read_source(path)
    plan = tomllib.loads(raw.decode("utf-8"))
    if set(plan) != PLAN_FIELDS:
        raise ValueError(f"plan must contain exactly: {', '.join(sorted(PLAN_FIELDS))}")
    for name in PLAN_FIELDS - {"number"}:
        if (
            not isinstance(plan[name], str)
            or not plan[name].strip()
            or "\0" in plan[name]
        ):
            raise ValueError(f"invalid plan field: {name}")
    split_repo(plan["repository"])
    if type(plan["number"]) is not int or plan["number"] < 1:
        raise ValueError("number must identify an existing Discussion")
    if (
        re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", plan["version"])
        is None
    ):
        raise ValueError("version must be a release version such as 0.2.0")
    if re.fullmatch(r"[0-9a-f]{64}", plan["expected_body_sha256"]) is None:
        raise ValueError(
            "expected_body_sha256 must be the observed remote body SHA-256"
        )
    sources = [(path, raw)]
    for field, name in (("body_file", "body"), ("comment_file", "comment_text")):
        relative = Path(plan[field])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"{field} must stay within the plan directory")
        source = path.parent / relative
        data = _read_source(source)
        text = data.decode("utf-8")
        if not text.strip() or "\0" in text:
            raise ValueError(f"{field} must contain nonempty UTF-8 text without NUL")
        plan[name] = text
        plan["body_sha256" if name == "body" else "comment_sha256"] = _sha(data)
        sources.append((source, data))
    if MARKER_PREFIX in plan["comment_text"]:
        raise ValueError("comment_file contains a reserved publication marker")
    release = f"{plan['repository']}#{plan['number']}@{plan['version']}"
    fingerprint = _sha(
        json.dumps(
            [
                release,
                plan["title"],
                plan["category"],
                plan["body_sha256"],
                plan["comment_sha256"],
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    prefix = f"{MARKER_PREFIX}release={release} "
    marker = f"{prefix}sha256={fingerprint} -->"
    separator = "\n" if plan["comment_text"].endswith("\n") else "\n\n"
    plan.update(
        path=path,
        sources=sources,
        release=release,
        fingerprint=fingerprint,
        prefix=prefix,
        marked_comment=plan["comment_text"] + separator + marker + "\n",
        receipt_path=path.parent / f".publish-state-{_sha(release.encode())[:16]}.json",
        url=f"https://github.com/{plan['repository']}/discussions/{plan['number']}",
    )
    return plan


def _assert_sources(plan):
    for path, before in plan["sources"]:
        if _read_source(path) != before:
            raise ValueError(
                f"source changed during publication: {path.name}; review and rerun"
            )


def _graphql(query, variables):
    result = subprocess.run(
        ["gh", "api", "graphql", "--hostname", "github.com", "--input", "-"],
        input=json.dumps({"query": query, "variables": variables}, ensure_ascii=False),
        check=True,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
    )
    response = json.loads(result.stdout)
    if not isinstance(response, dict) or response.get("errors"):
        raise ValueError("GitHub GraphQL returned errors")
    if not isinstance(response.get("data"), dict):
        raise ValueError("GitHub GraphQL returned no data")
    return response["data"]


# Error types that mean GitHub evaluated and refused the mutation. Anything else
# (timeouts, 5xx, untyped errors) stays ambiguous and keeps the pending receipt.
REJECTED_TYPES = {"FORBIDDEN", "NOT_FOUND", "INSUFFICIENT_SCOPES", "UNPROCESSABLE"}


def _rejection(exc, field):
    """Describe an explicit GraphQL refusal, or return None if the outcome is unknown."""
    if not isinstance(exc, subprocess.CalledProcessError):
        return None
    try:
        # gh exits 1 on GraphQL errors but still prints the response to stdout.
        response = json.loads(exc.stdout)
        if (response.get("data") or {}).get(field) is not None:
            return None
        errors = response["errors"]
        if not errors or any(e.get("type") not in REJECTED_TYPES for e in errors):
            return None
        return "; ".join(f"{e['type']}: {e.get('message')}" for e in errors)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _snapshot(plan):
    owner, name = split_repo(plan["repository"])
    cursor = None
    cursors = set()
    comments = []
    seen = set()
    first = None
    while True:
        data = _graphql(
            READ,
            {
                "owner": owner,
                "name": name,
                "number": plan["number"],
                "endCursor": cursor,
            },
        )
        repo = data["repository"]
        if not repo or repo["nameWithOwner"] != plan["repository"]:
            raise ValueError("repository identity mismatch")
        node = repo["discussion"]
        if not node or node["number"] != plan["number"] or node["url"] != plan["url"]:
            raise ValueError("existing Discussion target unavailable or mismatched")
        if (
            not all(isinstance(node[key], str) for key in ("id", "body", "title"))
            or not node["id"]
        ):
            raise ValueError("invalid Discussion data")
        if node["title"] != plan["title"]:
            raise ValueError(
                "Discussion title differs from the reviewed target; renaming is not authorized"
            )
        if node["category"]["name"] != plan["category"] or not node["category"]["id"]:
            raise ValueError("Discussion category differs from the reviewed plan")
        identity = (
            node["id"],
            node["number"],
            node["url"],
            node["title"],
            node["body"],
            node["category"]["id"],
            node["category"]["name"],
        )
        if first is None:
            first = identity
        elif first != identity:
            raise ValueError(
                "Discussion changed during comment pagination; inspect and rerun"
            )
        listing = node["comments"]
        for comment in listing["nodes"]:
            if (
                not comment["id"]
                or comment["id"] in seen
                or not isinstance(comment["body"], str)
                or not comment["url"].startswith(plan["url"] + "#discussioncomment-")
            ):
                raise ValueError("invalid or duplicate Discussion comment")
            seen.add(comment["id"])
            comments.append(comment)
        info = listing["pageInfo"]
        if type(info["hasNextPage"]) is not bool:
            raise ValueError("invalid comment pagination")
        if not info["hasNextPage"]:
            return {**node, "comments": comments}
        cursor = info["endCursor"]
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            raise ValueError("incomplete comment pagination")
        cursors.add(cursor)


def _matching_comment(plan, node):
    matches = [item for item in node["comments"] if plan["prefix"] in item["body"]]
    if len(matches) > 1:
        raise ValueError(
            "multiple comments carry this release marker; inspect before proceeding"
        )
    if matches and matches[0]["body"] != plan["marked_comment"]:
        raise ValueError(
            "release marker exists with different body, title or review contents"
        )
    return matches[0] if matches else None


def _receipt(plan):
    raw = regular_bytes(plan["receipt_path"])
    if raw is None:
        return None, None
    receipt = json.loads(raw)
    if (
        receipt.get("release") != plan["release"]
        or receipt.get("fingerprint") != plan["fingerprint"]
        or receipt.get("state") not in ("pending", "verified")
    ):
        raise ValueError(
            "publication receipt conflicts with this release; inspect it before proceeding"
        )
    return receipt, raw


def _save_receipt(plan, state, before, comment_url=None):
    value = {
        "release": plan["release"],
        "fingerprint": plan["fingerprint"],
        "state": state,
        "comment_url": comment_url,
    }
    data = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if data != before:
        atomic_write(plan["receipt_path"], data, before)
    return data


@contextmanager
def _publication_lock(plan):
    path = plan["path"].parent / ".publish.lock"
    regular_bytes(path)
    with path.open("a+b") as handle:
        try:
            lock_exclusive(handle)
        except BlockingIOError:
            raise ValueError(
                "another publication is active in this plan directory"
            ) from None
        yield


def _desired(plan, node):
    return node["body"] == plan["body"] and node["title"] == plan["title"]


def _verify_identity(node, identity):
    if (node["id"], node["category"]["id"]) != identity:
        raise ValueError("Discussion identity or category changed during publication")


def _verify_catalogue(plan, pages, discussion_id):
    targets = [
        item
        for page in pages
        for item in page["data"]["repository"]["discussions"]["nodes"]
        if item["number"] == plan["number"]
    ]
    if len(targets) != 1:
        raise ValueError(
            "published Discussion missing or duplicate in final catalog; sync not started"
        )
    node = targets[0]
    observed = (
        node["id"],
        node["number"],
        node["url"],
        node["title"],
        node["category"]["name"],
        node["body"],
    )
    expected = (
        discussion_id,
        plan["number"],
        plan["url"],
        plan["title"],
        plan["category"],
        plan["body"],
    )
    if observed != expected:
        raise ValueError(
            "published Discussion differs in final catalog; sync not started"
        )


def _run(plan, apply, progress, out_dir):
    # Refuse another repository's mirror before any remote write.
    load_state(out_dir, plan["repository"])
    node = _snapshot(plan)
    identity = (node["id"], node["category"]["id"])
    current_hash = _sha(node["body"].encode("utf-8"))
    progress["current_body_sha256"] = current_hash
    found = _matching_comment(plan, node)
    receipt, receipt_bytes = _receipt(plan)
    if (found is not None or receipt is not None) and not _desired(plan, node):
        raise ValueError(
            "this release was already published or attempted; preserve remote edits and review a new plan"
        )
    if current_hash not in (plan["expected_body_sha256"], plan["body_sha256"]):
        raise ValueError(
            "remote body changed: expected_body_sha256 no longer matches; review a new plan"
        )
    if receipt is not None and found is None:
        raise ValueError(
            f"comment submission unconfirmed: {plan['receipt_path']}. "
            "No comment will be resent. Inspect GitHub; remove this receipt only after confirming "
            "that the previous attempt cannot still create a comment."
        )
    _assert_sources(plan)
    progress.update(
        body="unchanged" if _desired(plan, node) else "update",
        comment="unchanged" if found else "add",
    )
    if not apply:
        return progress
    if not _desired(plan, node):
        progress["body"] = "unconfirmed"
        try:
            _graphql(
                UPDATE,
                {
                    "input": {
                        "discussionId": node["id"],
                        "body": plan["body"],
                    }
                },
            )
        except ERRORS:
            # A failed/lost response does not establish whether GitHub applied it.
            pass
        node = _snapshot(plan)
        _verify_identity(node, identity)
        if not _desired(plan, node):
            raise ValueError(
                "body update unconfirmed after read-back; no comment was submitted"
            )
    progress["body"] = "verified"
    found = _matching_comment(plan, node)
    _assert_sources(plan)
    if found is None:
        receipt_bytes = _save_receipt(plan, "pending", receipt_bytes)
        progress["comment"] = "unconfirmed"
        rejection = None
        try:
            _graphql(
                COMMENT,
                {
                    "input": {
                        "discussionId": node["id"],
                        "body": plan["marked_comment"],
                    }
                },
            )
        except ERRORS as exc:
            # Never resend here: discover the marker or leave the pending receipt.
            rejection = _rejection(exc, "addDiscussionComment")
        node = _snapshot(plan)
        _verify_identity(node, identity)
        found = _matching_comment(plan, node)
        if found is None and rejection is not None:
            if regular_bytes(plan["receipt_path"]) == receipt_bytes:
                plan["receipt_path"].unlink()
            progress["comment"] = "rejected"
            raise ValueError(
                f"GitHub rejected the comment ({rejection}); nothing was posted and the "
                "pending receipt was removed. Fix the cause and rerun the same plan."
            )
        if found is None:
            raise ValueError(
                f"comment submission unconfirmed; inspect GitHub and {plan['receipt_path']}. "
                "The pending receipt prevents automatic resubmission."
            )
    progress["comment"] = "verified"
    progress["comment_url"] = found["url"]
    if not _desired(plan, node):
        progress["body"] = "changed_after_verification"
        raise ValueError(
            "Discussion body/title changed after publication; inspect before syncing"
        )
    _save_receipt(plan, "verified", receipt_bytes, found["url"])
    _assert_sources(plan)
    pages = fetch(plan["repository"])
    _verify_catalogue(plan, pages, identity[0])
    try:
        index_discussions.rows_from_pages(pages, set(), plan["repository"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            f"final catalog validation failed; sync not started: {exc}"
        ) from exc
    status = index_discussions.sync_catalog(
        out_dir, pages, apply=True, repo=plan["repository"]
    )
    if status != 0:
        raise ValueError(
            f"local mirror/INDEX sync incomplete (status {status}); remote changes remain"
        )
    progress["sync"] = "complete"
    return progress


def publish(plan_path, *, apply=False, repo=None, out_dir=None):
    if out_dir is None:
        raise ValueError("--out-dir is required")
    plan = _load(plan_path)
    if repo is not None and plan["repository"] != repo:
        raise ValueError(
            f"plan repository {plan['repository']} differs from --repo {repo}"
        )
    progress = {
        "mode": "apply" if apply else "preview",
        "version": plan["version"],
        "target": plan["url"],
        "title": plan["title"],
        "category": plan["category"],
        "body_file": plan["body_file"],
        "comment_file": plan["comment_file"],
        "body_sha256": plan["body_sha256"],
        "comment_sha256": plan["comment_sha256"],
        "expected_body_sha256": plan["expected_body_sha256"],
        "body": "pending",
        "comment": "pending",
        "sync": "pending" if apply else "not_requested",
    }
    try:
        with _publication_lock(plan) if apply else nullcontext():
            return _run(plan, apply, progress, Path(out_dir))
    except ERRORS as exc:
        raise PublishError(str(exc), progress) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan", required=True, type=Path, help="reviewed TOML release manifest"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    mode.add_argument(
        "--apply", action="store_true", help="update GitHub, comment, then sync locally"
    )
    parser.add_argument(
        "--repo",
        help="optional expected repository owner/name; must match the plan",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="local mirror and INDEX directory",
    )
    args = parser.parse_args(argv)
    try:
        if args.repo:
            split_repo(args.repo)
        result = publish(
            args.plan, apply=args.apply, repo=args.repo, out_dir=args.out_dir
        )
    except PublishError as exc:
        print(f"Publish failed: {exc}", file=sys.stderr)
        print(json.dumps(exc.progress, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    except ERRORS as exc:
        print(f"Publish failed before remote mutation: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
