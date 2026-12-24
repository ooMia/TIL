#!/usr/bin/env python3
"""agent-bus CLI client (Python 3 stdlib only).

Usage:
  bus_cli.py [--url URL] [--token TOKEN|-] <command> ...

Global options fall back to environment variables:
  BUS_URL    default http://127.0.0.1:8080
  BUS_TOKEN  bearer token (preferred over --token so it does not appear in ps/history;
             `--token -` reads the token from the first line of stdin)

Commands: create-thread, post, poll, stream, list, set-status, export-decisions
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

KINDS = ("handoff", "action_owner", "status", "done", "blocked", "decision")
STATUSES = ("open", "waiting_owner", "ready", "closed")


def _open(base_url: str, token: str, method: str, path: str, body: object | None = None, headers: dict | None = None, timeout: float | None = 30.0):
    url = base_url.rstrip("/") + path
    data = None
    hdrs = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    return urllib.request.urlopen(req, timeout=timeout)


def _read_json(resp) -> object:
    raw = resp.read()
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _format_http_error(err: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(err.read().decode("utf-8"))
        info = payload.get("error") or {}
        code = info.get("code", "error")
        message = info.get("message", "")
        return f"HTTP {err.code} {code}: {message}".rstrip(": ")
    except Exception:
        return f"HTTP {err.code}: {err.reason}"


def _body_value(raw: str) -> str:
    if raw == "-":
        return sys.stdin.read()
    return raw


# -- commands ---------------------------------------------------------------- #

def cmd_create_thread(args, base_url: str, token: str) -> int:
    body: dict = {"title": args.title}
    if args.repo is not None:
        body["repo"] = args.repo
    if args.external_ref is not None:
        body["external_ref"] = args.external_ref
    with _open(base_url, token, "POST", "/v1/threads", body) as resp:
        _print_json(_read_json(resp))
    return 0


def cmd_post(args, base_url: str, token: str) -> int:
    body: dict = {"kind": args.kind, "body": _body_value(args.body)}
    if args.idempotency_key is not None:
        body["idempotency_key"] = args.idempotency_key
    if args.source_url is not None:
        body["source_url"] = args.source_url
    path = "/v1/threads/" + urllib.parse.quote(args.thread_id, safe="") + "/messages"
    with _open(base_url, token, "POST", path, body) as resp:
        _print_json(_read_json(resp))
    return 0


def cmd_list(args, base_url: str, token: str) -> int:
    qs: dict[str, str] = {"limit": str(args.limit)}
    if args.status:
        qs["status"] = args.status
    with _open(base_url, token, "GET", "/v1/threads?" + urllib.parse.urlencode(qs)) as resp:
        _print_json(_read_json(resp))
    return 0


def cmd_set_status(args, base_url: str, token: str) -> int:
    path = "/v1/threads/" + urllib.parse.quote(args.thread_id, safe="")
    with _open(base_url, token, "PATCH", path, {"status": args.status}) as resp:
        _print_json(_read_json(resp))
    return 0


def cmd_poll(args, base_url: str, token: str) -> int:
    qs: dict[str, str] = {"since_id": str(args.since_id), "limit": str(args.limit)}
    if args.thread_id:
        qs["thread_id"] = args.thread_id
    with _open(base_url, token, "GET", "/v1/events?" + urllib.parse.urlencode(qs)) as resp:
        payload = _read_json(resp)
    if args.ndjson:
        for event in (payload or {}).get("events", []):
            print(json.dumps(event, ensure_ascii=False), flush=True)
    else:
        _print_json(payload)
    return 0


def cmd_stream(args, base_url: str, token: str) -> int:
    path = "/v1/stream"
    qs: dict[str, str] = {}
    if args.since_id is not None:
        qs["since_id"] = str(args.since_id)
    if args.thread_id:
        qs["thread_id"] = args.thread_id
    if qs:
        path += "?" + urllib.parse.urlencode(qs)
    headers = {"Accept": "text/event-stream"}
    if args.since_id is not None:
        # Match the SSE standard resume header; the server prefers it over ?since_id=.
        headers["Last-Event-ID"] = str(args.since_id)
    received = 0
    try:
        with _open(base_url, token, "GET", path, headers=headers, timeout=None) as resp:
            event_type = "message"
            event_id = None
            data_lines: list[str] = []
            while True:
                raw = resp.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line == "":
                    if event_type == "bus_event" and data_lines:
                        try:
                            event = json.loads("\n".join(data_lines))
                        except json.JSONDecodeError:
                            event = None
                        if event is not None:
                            if args.json:
                                print(json.dumps(event, ensure_ascii=False), flush=True)
                            else:
                                print(
                                    f"[{event.get('id')}] {event.get('type')} thread={event.get('thread_id')}"
                                    f" actor={event.get('actor')} at={event.get('created_at')}",
                                    flush=True,
                                )
                            received += 1
                            if args.max_events and received >= args.max_events:
                                return 0
                    event_type = "message"
                    event_id = None
                    data_lines = []
                    continue
                if line.startswith(":"):
                    continue
                field, _, value = line.partition(":")
                if value.startswith(" "):
                    value = value[1:]
                if field == "event":
                    event_type = value
                elif field == "id":
                    event_id = value
                elif field == "data":
                    data_lines.append(value)
    except KeyboardInterrupt:
        return 0
    return 0


def _parse_since(raw: str) -> datetime:
    """argparse type: ISO 8601 date or timestamp; UTC when no offset is given."""
    try:
        value = datetime.fromisoformat(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 date or timestamp: {raw!r}") from None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _one_line(value: object) -> str:
    return " ".join(str(value).split())


def _render_decision(message: dict, thread: dict) -> str:
    """One MADR record. The body is quoted line by line so it cannot forge headings or metadata."""
    by_owner = message["by_owner"]
    quoted = "\n".join(("> " + line).rstrip() for line in message["body"].strip().splitlines())
    if by_owner:
        note = "주인이 직접 쓴 글입니다."
    else:
        note = "에이전트가 옮긴 글입니다. 이 기록만으로는 승인이 아니므로 원문을 확인하세요."
    context = f"스레드 `{message['thread_id']}`: {_one_line(thread.get('title') or '(제목 없음)')}"
    if thread.get("repo"):
        context += f" ({_one_line(thread['repo'])})"
    return "\n".join((
        f"## {message['id']}: {_one_line(thread.get('title') or message['thread_id'])}",
        "",
        f"* Status: {'accepted' if by_owner else 'proposed'}",
        f"* Date: {message['created_at']}",
        f"* Deciders: {_one_line(message['author']) if by_owner else '원문 확인 필요'}",
        f"* Recorded by: {_one_line(message['author'])}",
        f"* by_owner: {'true' if by_owner else 'false'}",
        f"* source_url: <{message['source_url']}>",
        "",
        "### Context and Problem Statement",
        "",
        context,
        "",
        "### Considered Options",
        "",
        "버스에 기록되지 않았습니다. 원문을 참고하세요.",
        "",
        "### Decision Outcome",
        "",
        quoted,
        "",
        note,
        "",
    ))


def cmd_export_decisions(args, base_url: str, token: str) -> int:
    threads: dict[str, dict] = {}
    records: list[str] = []
    cursor = 0
    while True:
        qs = urllib.parse.urlencode({"since_id": str(cursor), "limit": "200"})
        with _open(base_url, token, "GET", "/v1/events?" + qs) as resp:
            page = _read_json(resp) or {}
        for event in page.get("events", []):
            data = event.get("data") or {}
            if event.get("type") == "thread.created":
                threads[event["thread_id"]] = data.get("thread") or {}
            message = data.get("message") or {}
            if message.get("kind") != "decision":
                continue
            if args.since and datetime.fromisoformat(message["created_at"]) < args.since:
                continue
            if not message.get("source_url") or not isinstance(message.get("by_owner"), bool):
                print(f"error: decision {message.get('id')} lacks source_url or by_owner; nothing exported", file=sys.stderr)
                return 1
            records.append(_render_decision(message, threads.get(message["thread_id"], {})))
        next_cursor = page.get("next_since_id", cursor)
        if not page.get("has_more") or next_cursor <= cursor:
            break
        cursor = next_cursor
    # The output is a Markdown file for a repository: UTF-8 and LF on every platform.
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    print("# agent-bus 결정 기록\n")
    print("\n".join(records) if records else "해당 기간의 결정이 없습니다.")
    return 0


# -- argument parsing -------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bus_cli.py", description="agent-bus REST + SSE client")
    parser.add_argument("--url", default=None, help="base URL (default: $BUS_URL or http://127.0.0.1:8080)")
    parser.add_argument("--token", default=None, help="bearer token, or '-' to read from stdin (default: $BUS_TOKEN)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-thread", help="create a new thread")
    p.add_argument("--title", required=True)
    p.add_argument("--repo", default=None)
    p.add_argument("--external-ref", default=None)
    p.set_defaults(func=cmd_create_thread)

    p = sub.add_parser("post", help="append a message to a thread")
    p.add_argument("thread_id")
    p.add_argument("--kind", required=True, choices=KINDS)
    p.add_argument("--body", required=True, help="message text, or '-' to read from stdin")
    p.add_argument("--idempotency-key", default=None)
    p.add_argument("--source-url", default=None, help="https link to the original statement (required for --kind decision)")
    p.set_defaults(func=cmd_post)

    p = sub.add_parser("poll", help="cursor-poll events (turn-based agents)")
    p.add_argument("--since-id", type=int, default=0)
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--thread-id", default=None)
    p.add_argument("--ndjson", action="store_true", help="print one event JSON per line instead of the full response")
    p.set_defaults(func=cmd_poll)

    p = sub.add_parser("stream", help="follow the SSE stream")
    p.add_argument("--since-id", type=int, default=None, help="replay events after this id (sent as Last-Event-ID)")
    p.add_argument("--thread-id", default=None)
    p.add_argument("--max-events", type=int, default=0, help="exit after N events (0 = run until interrupted)")
    p.add_argument("--json", action="store_true", help="print each event as a JSON line")
    p.set_defaults(func=cmd_stream)

    p = sub.add_parser("list", help="list threads")
    p.add_argument("--status", default=None, choices=STATUSES)
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("set-status", help="change a thread status")
    p.add_argument("thread_id")
    p.add_argument("status", choices=STATUSES)
    p.set_defaults(func=cmd_set_status)

    p = sub.add_parser("export-decisions", help="print decision messages as MADR-style Markdown")
    p.add_argument("--since", type=_parse_since, default=None, help="only decisions recorded at or after this ISO 8601 date/timestamp (UTC unless an offset is given; default: all)")
    p.set_defaults(func=cmd_export_decisions)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    base_url = args.url or os.environ.get("BUS_URL") or "http://127.0.0.1:8080"
    token = args.token if args.token is not None else os.environ.get("BUS_TOKEN", "")
    token = (token or "").strip()
    if token == "-":
        token = sys.stdin.readline().strip()
    if not token:
        print("error: bearer token required: pass --token (or --token -) or set BUS_TOKEN", file=sys.stderr)
        return 2
    try:
        return args.func(args, base_url, token)
    except urllib.error.HTTPError as err:
        print(_format_http_error(err), file=sys.stderr)
        return 1
    except urllib.error.URLError as err:
        print(f"connection error: {err.reason}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
