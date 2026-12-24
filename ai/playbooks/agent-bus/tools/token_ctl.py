#!/usr/bin/env python3
"""agent-bus 토큰 운영 코어 (Python 3.12 표준 라이브러리 전용).

역할 경계
- 토큰 생성 · sha256 계산 · 원격 `.env` 병합 · 컨테이너 재기동 · HTTP 200 검증만 한다.
- OS 비밀 저장소(Windows DPAPI, macOS Keychain, `pass` 등)는 모른다. 다음 표준 입출력
  어댑터로 주입받는다.
  - `--save-cmd`: 토큰 + 줄바꿈 1개를 stdin으로 받아 저장하는 로컬 명령
  - `--read-cmd`: 저장된 토큰을 stdout 첫 줄로 내보내는 로컬 명령
- 원문 토큰은 stdout/stderr/로그/원격 명령 인자 어디에도 출력 · 전달하지 않는다.
  원격에는 64자 sha256 해시만 원격 스크립트의 stdin으로 넘긴다(원문 토큰 전달 금지).
- `hash` 서브커맨드만 예외다: stdin/getpass/read-cmd로 읽은 토큰의 64자 sha256 해시 1줄만 출력한다.

서브커맨드
  add   --name <agent> [--scopes read,write] [--bus-url URL] [--ssh-cmd CMD]
        [--env-file PATH] [--save-cmd CMD] [--read-cmd CMD] [--token-stdin] [--no-verify] [--dry-run]
  hash  [--read-cmd CMD] [--token-stdin]

종료 코드: 0 성공, 1 실행 · 검증 실패, 2 사용법 · 입력 오류
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

VALID_SCOPES = ("read", "write", "admin")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_BUS_LINE_RE = re.compile(r"^\s*(?:export\s+)?BUS_TOKENS_JSON\s*=")
_BUS_SEARCH_RE = re.compile(r"(?m)^\s*(?:export\s+)?BUS_TOKENS_JSON\s*=")
_ENV_KEY_RE = re.compile(r"^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=")

RESULT_PREFIX = "__TOKEN_CTL_RESULT__ "
COMPOSE_SERVICE = "agent-bus"
REMOTE_COMMAND = "python3 -"

# 실패 메시지 · 로그에서 지워야 하는 값(원문 토큰과 계산한 해시). 프로세스 안에서만 쓴다.
_SENSITIVE: list[str] = []


class UsageError(Exception):
    """사용법 · 입력 오류(종료 코드 2)."""


class RunError(Exception):
    """실행 · 검증 실패(종료 코드 1)."""


# ---------------------------------------------------------------------------
# 검증 · 순수 함수
# ---------------------------------------------------------------------------
def validate_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ValueError("name은 영문 · 숫자로 시작하는 1~64자의 [A-Za-z0-9._-]만 쓸 수 있습니다")
    return name


def validate_sha256(value: str) -> str:
    if not isinstance(value, str) or not _HEX64_RE.fullmatch(value):
        raise ValueError("sha256은 64자 hex(0-9a-f)여야 합니다")
    return value.lower()


def validate_scopes(scopes) -> list[str]:
    if isinstance(scopes, str):
        scopes = [part.strip() for part in scopes.split(",")]
    if not isinstance(scopes, (list, tuple)) or not scopes:
        raise ValueError("scopes가 비어 있습니다 (예: read,write)")
    out: list[str] = []
    for scope in scopes:
        if not isinstance(scope, str) or not scope:
            continue
        if scope not in VALID_SCOPES:
            raise ValueError(f"알 수 없는 스코프: {scope} (허용: {', '.join(VALID_SCOPES)})")
        if scope not in out:
            out.append(scope)
    if not out:
        raise ValueError("scopes가 비어 있습니다 (예: read,write)")
    return out


def _validate_entries(entries: dict) -> None:
    """기존 BUS_TOKENS_JSON 엔트리를 값 노출 없이 검증한다."""
    for key, cfg in entries.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("BUS_TOKENS_JSON의 에이전트 이름은 비어 있지 않은 문자열이어야 합니다")
        if not isinstance(cfg, dict):
            raise ValueError(f"BUS_TOKENS_JSON[{key!r}] 엔트리는 JSON 객체여야 합니다")
        digest = cfg.get("sha256")
        if not isinstance(digest, str) or not _HEX64_RE.fullmatch(digest):
            raise ValueError(f"BUS_TOKENS_JSON[{key!r}].sha256이 64자 hex가 아닙니다")
        scopes = cfg.get("scopes")
        if (
            not isinstance(scopes, list)
            or not scopes
            or any(not isinstance(s, str) or s not in VALID_SCOPES for s in scopes)
        ):
            raise ValueError(f"BUS_TOKENS_JSON[{key!r}].scopes가 올바르지 않습니다")


def _strip_value_quotes(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_tokens_block(env_text: str):
    """BUS_TOKENS_JSON 할당(단일 줄/여러 줄, 따옴표 유무)을 찾아 파싱한다.

    반환: (entries, start_line, end_line, eol, lines). BUS_TOKENS_JSON 줄이 없으면
    start_line/end_line은 None이고 entries는 {}.
    """
    lines = env_text.splitlines(keepends=True)
    indices = [i for i, line in enumerate(lines) if _BUS_LINE_RE.match(line)]
    if len(indices) > 1:
        raise ValueError("BUS_TOKENS_JSON 줄이 2개 이상이라 어느 것을 고칠지 정할 수 없습니다")
    eol = "\r\n" if "\r\n" in env_text else "\n"
    if not indices:
        return {}, None, None, eol, lines

    start = indices[0]
    first_rest = _BUS_LINE_RE.sub("", lines[start], count=1)
    for end in range(start, len(lines)):
        if end > start and _ENV_KEY_RE.match(lines[end]):
            break
        chunk = first_rest + "".join(lines[start + 1 : end + 1])
        raw = _strip_value_quotes(chunk)
        if not raw.strip():
            if end == start:
                return {}, start, end, eol, lines
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            raise ValueError("BUS_TOKENS_JSON은 JSON 객체여야 합니다")
        _validate_entries(parsed)
        return parsed, start, end, eol, lines
    raise ValueError("기존 BUS_TOKENS_JSON이 올바른 JSON이 아닙니다")


def merge_tokens_json_text(env_text: str, name: str, sha256_hex: str, scopes) -> str:
    """`.env` 텍스트의 BUS_TOKENS_JSON에 한 엔트리를 병합해 한 줄 JSON으로 돌려준다.

    - 다른 줄(주석 · 다른 변수)과 기존 엔트리 값은 그대로 둔다.
    - 기존 BUS_TOKENS_JSON이 단일 줄이든 여러 줄이든, 따옴표가 있든 없든 안전하게 파싱한다.
    - BUS_TOKENS_JSON 줄이 없으면 파일 끝에 새로 추가한다.
    - sha256 형식 · 이름 · 스코프 · 기존 JSON이 올바르지 않으면 ValueError(값은 메시지에 넣지 않음).
    """
    validate_name(name)
    digest = validate_sha256(sha256_hex)
    scope_list = validate_scopes(scopes)
    entries, start, end, eol, lines = _parse_tokens_block(env_text)

    merged = dict(entries)
    merged[name] = {"sha256": digest, "scopes": scope_list}
    new_line = "BUS_TOKENS_JSON=" + json.dumps(merged, ensure_ascii=False, separators=(",", ":")) + eol
    if start is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] = lines[-1] + eol
        lines.append(new_line)
    else:
        lines[start : end + 1] = [new_line]
    return "".join(lines)


def _has_bus_tokens_line(text: str) -> bool:
    return _BUS_SEARCH_RE.search(text) is not None


def find_env_candidates(roots, max_depth: int = 4) -> list[str]:
    """주어진 루트들에서 파일 이름이 정확히 `.env`이고 BUS_TOKENS_JSON을 담은 파일만 찾는다.

    `.env.example`, `.env.bak`, `.env.bak.<타임스탬프>` 같은 변형은 절대 후보가 되지 않는다
    (이름 비교는 `name == ".env"` 정확 일치만 허용).
    """
    hits: list[str] = []
    seen: set[str] = set()
    for root in roots:
        root_path = os.path.abspath(os.path.expanduser(str(root)))
        if not os.path.isdir(root_path):
            continue
        base_depth = root_path.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root_path, topdown=True, onerror=lambda _exc: None):
            depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = [
                    d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "__pycache__")
                ]
            for filename in filenames:
                if filename != ".env":  # 정확 일치만: .env.example / .env.bak 등 제외
                    continue
                path = os.path.join(dirpath, filename)
                if not os.path.isfile(path):
                    continue
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                if not _has_bus_tokens_line(text):
                    continue
                real = os.path.realpath(path)
                if real not in seen:
                    seen.add(real)
                    hits.append(path)
    return sorted(hits)


def resolve_env_file(env_file: str = "", roots=None) -> str:
    """원격 `.env` 경로를 확정한다. 정확한 `.env`만 허용한다."""
    if env_file:
        path = os.path.abspath(os.path.expanduser(env_file))
        if os.path.basename(path) != ".env":
            raise ValueError("env-file은 파일 이름이 정확히 .env여야 합니다 (.env.example/.env.bak 금지)")
        if not os.path.isfile(path):
            raise ValueError(f".env 파일을 찾지 못했습니다: {path}")
        return path
    if roots is None:
        roots = [os.path.expanduser("~"), "/opt", "/srv"]
    hits = find_env_candidates(roots)
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ValueError("BUS_TOKENS_JSON이 든 .env를 찾지 못했습니다. --env-file로 정확한 .env 경로를 지정하세요")
    raise ValueError("후보 .env가 2개 이상입니다: " + ", ".join(hits) + " — --env-file로 지정하세요")


# ---------------------------------------------------------------------------
# 원격 실행(SSH 뒤에서 python3 - 로 실행되는 코드)
# ---------------------------------------------------------------------------
def _emit_remote_result(obj: dict) -> None:
    sys.stdout.write(RESULT_PREFIX + json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def remote_main(payload: dict) -> int:
    """원격에서 실행되는 본체. 해시만 받아 .env 병합 · 백업 · 재기동을 수행한다.

    토큰 원문은 이 함수에 전달되지 않는다. 출력에는 해시 값도 넣지 않는다.
    """
    try:
        name = validate_name(payload.get("name", ""))
        digest = validate_sha256(payload.get("sha256", ""))
        scopes = validate_scopes(payload.get("scopes", []))
        env_path = Path(resolve_env_file(payload.get("env_file") or ""))
        original = env_path.read_text(encoding="utf-8")
        merged = merge_tokens_json_text(original, name, digest, scopes)

        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = env_path.with_name(f"{env_path.name}.bak.{stamp}")
        serial = 1
        while backup.exists():
            backup = env_path.with_name(f"{env_path.name}.bak.{stamp}.{serial}")
            serial += 1
        shutil.copy2(env_path, backup)

        parent = env_path.parent
        fd, tmp_path = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(parent))
        try:
            if hasattr(os, "fchmod"):  # 원격은 Linux지만, Windows에서 대역 테스트를 돌릴 때도 동작하게
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(merged)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, env_path)
            os.chmod(env_path, 0o600)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        entries, _, _, _, _ = _parse_tokens_block(merged)
        compose = subprocess.run(
            ["docker", "compose", "--project-directory", str(parent), "up", "-d", "--force-recreate", COMPOSE_SERVICE],
            cwd=str(parent),
            capture_output=True,
            text=True,
            timeout=180,
        )
        tail = "\n".join((compose.stdout + "\n" + compose.stderr).strip().splitlines()[-5:])
        if compose.returncode != 0:
            _emit_remote_result({"ok": False, "error": f"docker compose 실패 (exit {compose.returncode}): {tail}"})
            return 1
        _emit_remote_result(
            {
                "ok": True,
                "env_file": str(env_path),
                "backup": str(backup),
                "keys": list(entries.keys()),
                "compose_returncode": compose.returncode,
            }
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - 원격에서는 항상 구조화 결과를 돌려준다
        _emit_remote_result({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1


def build_remote_script(payload: dict) -> str:
    """`python3 -`의 stdin으로 보낼 스크립트를 만든다.

    원격 명령 인자에는 아무 값도 싣지 않는다(원격 명령은 항상 `python3 -`).
    이 모듈 전체 소스를 base64로 감싸 원격에서 같은 병합 로직을 재사용한다.
    """
    source = Path(__file__).read_bytes()
    encoded = base64.b64encode(source).decode("ascii")
    return (
        "import base64, sys\n"
        "_ns = {'__name__': 'token_ctl_remote', '__file__': 'token_ctl.py'}\n"
        f"exec(compile(base64.b64decode({encoded!r}).decode('utf-8'), 'token_ctl.py', 'exec'), _ns)\n"
        f"sys.exit(_ns['remote_main']({payload!r}))\n"
    )


# ---------------------------------------------------------------------------
# 로컬 실행 유틸
# ---------------------------------------------------------------------------
def _sha256_hex(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _scrub(text: str, extra=()) -> str:
    out = str(text)
    for secret in list(_SENSITIVE) + [s for s in extra if s]:
        if secret:
            out = out.replace(secret, "<redacted>")
    return out


def _run_shell(command: str, input_bytes: bytes | None = None, timeout: int = 120):
    return subprocess.run(command, input=input_bytes, shell=True, capture_output=True, timeout=timeout)


def _read_token_stdin() -> str:
    token = sys.stdin.read().strip()
    if not token:
        raise ValueError("stdin에서 토큰을 읽지 못했습니다")
    if "\n" in token or "\r" in token:
        raise ValueError("토큰은 한 줄이어야 합니다")
    return token


def _read_token_via_cmd(read_cmd: str) -> str:
    proc = _run_shell(read_cmd, timeout=120)
    if proc.returncode != 0:
        raise RunError(f"read-cmd 실패 (exit {proc.returncode})")
    token = proc.stdout.decode("utf-8", "replace").strip()
    if not token:
        raise ValueError("read-cmd 출력이 비어 있습니다")
    if "\n" in token or "\r" in token:
        raise ValueError("read-cmd 출력은 한 줄이어야 합니다")
    return token


def _apply_remote(ssh_cmd: str, payload: dict) -> dict:
    """SSH 래퍼 명령 뒤에 `python3 -`를 붙여 원격 스크립트를 실행한다."""
    script = build_remote_script(payload)
    cmdline = f"{ssh_cmd} {REMOTE_COMMAND}"
    try:
        proc = subprocess.run(
            cmdline,
            input=script.encode("utf-8"),
            shell=True,
            capture_output=True,
            timeout=240,
        )
    except subprocess.TimeoutExpired:
        raise RunError("원격 단계 시간 초과") from None
    stdout = proc.stdout.decode("utf-8", "replace")
    stderr = proc.stderr.decode("utf-8", "replace")
    result = None
    for line in stdout.splitlines():
        if line.startswith(RESULT_PREFIX):
            try:
                result = json.loads(line[len(RESULT_PREFIX) :])
            except json.JSONDecodeError:
                result = None
    if result is None:
        tail = _scrub((stderr.strip() or stdout.strip())[-400:])
        raise RunError(f"원격 단계 실패 (ssh exit {proc.returncode}): {tail}")
    if not result.get("ok") or proc.returncode != 0:
        raise RunError("원격 단계 실패: " + _scrub(str(result.get("error") or f"exit {proc.returncode}")))
    return result


def _verify_http(bus_url: str, token: str, timeout: int = 15) -> int:
    url = bus_url.rstrip("/") + "/v1/threads?limit=1"
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except urllib.error.URLError as exc:
        raise RunError(f"verify 요청 실패: {_scrub(str(exc.reason))}") from None


# ---------------------------------------------------------------------------
# 서브커맨드
# ---------------------------------------------------------------------------
def _resolve_options(args) -> dict:
    return {
        "bus_url": (args.bus_url if args.bus_url is not None else os.environ.get("BUS_URL", "")).strip(),
        "ssh_cmd": (args.ssh_cmd if args.ssh_cmd is not None else os.environ.get("BUS_SSH_CMD", "")).strip(),
        "env_file": (args.env_file if args.env_file is not None else os.environ.get("BUS_ENV_FILE", "")).strip(),
        "save_cmd": (
            args.save_cmd if args.save_cmd is not None else os.environ.get("BUS_TOKEN_SAVE_CMD", "")
        ).strip(),
        "read_cmd": (
            args.read_cmd if args.read_cmd is not None else os.environ.get("BUS_TOKEN_READ_CMD", "")
        ).strip(),
        "scopes": args.scopes if args.scopes is not None else os.environ.get("BUS_SCOPES", "read,write"),
    }


def _dry_run_plan(name: str, scopes: list[str], opts: dict, token_stdin: bool, verify: bool) -> None:
    lines = [
        "[dry-run] agent-bus token add 계획 (토큰 생성 · 저장 · 원격 변경 · HTTP 호출 없음)",
        f"[dry-run] name: {name}",
        f"[dry-run] scopes: {','.join(scopes)}",
    ]
    if token_stdin:
        lines.append("[dry-run] token: stdin으로 받은 기존 토큰 사용 — <redacted: 미표시>")
    elif opts["read_cmd"]:
        lines.append(f"[dry-run] token: read-cmd로 기존 토큰 읽기 ({opts['read_cmd']}) — <redacted: 미표시>")
    else:
        lines.append("[dry-run] token: secrets.token_urlsafe(32)로 새 랜덤 토큰 생성 — <redacted: 미생성/미표시>")
    lines.append("[dry-run] sha256: 64자 hex 계산만 (해시 값은 어디에도 출력하지 않음)")
    if opts["save_cmd"]:
        lines.append(f"[dry-run] save-cmd: {opts['save_cmd']} — 토큰은 stdin으로만 전달")
    else:
        lines.append("[dry-run] save-cmd: 없음 (저장 생략)")
    if opts["ssh_cmd"]:
        lines.append(f"[dry-run] ssh-cmd: {opts['ssh_cmd']} {REMOTE_COMMAND}")
        lines.append(
            "[dry-run] remote env-file: "
            + (opts["env_file"] if opts["env_file"] else "자동 탐색 — 파일 이름 정확히 .env만(.env.example/.env.bak 제외)")
        )
        lines.append(
            "[dry-run] remote: 타임스탬프 백업(.bak.<YYYYMMDD_HHMMSS>) → BUS_TOKENS_JSON 한 줄 병합 → "
            f"docker compose --project-directory <env 디렉터리> up -d --force-recreate {COMPOSE_SERVICE}"
        )
    else:
        lines.append("[dry-run] remote: 생략 (--ssh-cmd 없음)")
    if not verify:
        lines.append("[dry-run] verify: 생략 (--no-verify)")
    elif opts["bus_url"]:
        lines.append(
            f"[dry-run] verify: GET {opts['bus_url'].rstrip('/')}/v1/threads?limit=1 (Authorization: Bearer <redacted>)"
        )
    else:
        lines.append("[dry-run] verify: 생략 (--bus-url 없음)")
    sys.stdout.write("\n".join(lines) + "\n")


def cmd_add(args) -> int:
    opts = _resolve_options(args)
    try:
        validate_name(args.name)
        scopes = validate_scopes(opts["scopes"])
    except ValueError as exc:
        raise UsageError(str(exc)) from None

    if args.token_stdin and (args.read_cmd or "").strip():
        raise UsageError("--token-stdin과 --read-cmd는 함께 쓸 수 없습니다")
    if opts["env_file"] and not opts["ssh_cmd"]:
        raise UsageError("--env-file은 원격 경로입니다. --ssh-cmd와 함께 지정하세요")
    if opts["env_file"] and os.path.basename(opts["env_file"].replace("\\", "/").rstrip("/")) != ".env":
        raise UsageError("--env-file은 파일 이름이 정확히 .env여야 합니다 (.env.example/.env.bak 금지)")
    if opts["bus_url"] and not opts["bus_url"].startswith(("http://", "https://")):
        raise UsageError("--bus-url은 http:// 또는 https://로 시작해야 합니다")

    if args.dry_run:
        _dry_run_plan(args.name, scopes, opts, args.token_stdin, args.verify)
        return 0

    # 1) 토큰 확보 (생성 또는 기존 토큰 읽기). 원문은 변수에만 둔다.
    if args.token_stdin:
        try:
            token = _read_token_stdin()
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    elif opts["read_cmd"]:
        try:
            token = _read_token_via_cmd(opts["read_cmd"])
        except ValueError as exc:
            raise UsageError(str(exc)) from None
    else:
        if not opts["save_cmd"]:
            raise UsageError(
                "새 토큰은 저장할 곳이 필요합니다: --save-cmd를 지정하거나 "
                "--token-stdin/--read-cmd로 기존 토큰을 넘기세요"
            )
        token = secrets.token_urlsafe(32)

    digest = _sha256_hex(token)
    _SENSITIVE.extend([token, digest])

    # 2) 로컬 비밀 저장소에 저장(--save-cmd). stdout/stderr는 절대 그대로 내보내지 않는다.
    if opts["save_cmd"]:
        try:
            proc = _run_shell(opts["save_cmd"], input_bytes=(token + "\n").encode("utf-8"), timeout=120)
        except subprocess.TimeoutExpired:
            raise RunError("save-cmd 시간 초과 — 토큰을 저장하지 못해 중단합니다") from None
        if proc.returncode != 0:
            raise RunError(f"save-cmd 실패 (exit {proc.returncode}) — 토큰을 저장하지 못해 중단합니다")
        print("saved: yes (save-cmd exit 0, 토큰은 stdin으로만 전달)")
    else:
        print("saved: no (--save-cmd 없음)")

    # 3) 원격 .env 병합 · 백업 · 재기동(해시만 전달)
    if opts["ssh_cmd"]:
        payload = {
            "name": args.name,
            "sha256": digest,
            "scopes": scopes,
            "env_file": opts["env_file"],
        }
        info = _apply_remote(opts["ssh_cmd"], payload)
        print(f"remote env_file: {info.get('env_file', '')}")
        print(f"remote backup: {info.get('backup', '')}")
        print(f"remote keys: {', '.join(str(k) for k in info.get('keys', []))}")
        print(f"remote compose: ok (exit {info.get('compose_returncode', 0)})")
    else:
        print("remote: skipped (--ssh-cmd 없음)")

    # 4) HTTP 200 검증 (기본 활성)
    if not args.verify:
        print("verify: skipped (--no-verify)")
    elif not opts["bus_url"]:
        print("verify: skipped (--bus-url 없음)")
    else:
        status = _verify_http(opts["bus_url"], token)
        if status == 200:
            print("verify: ok (HTTP 200)")
        else:
            raise RunError(f"verify: failed (HTTP {status})")

    print(f"done: name={args.name} scopes={','.join(scopes)}")
    return 0


def cmd_hash(args) -> int:
    read_cmd = (args.read_cmd if args.read_cmd is not None else os.environ.get("BUS_TOKEN_READ_CMD", "")).strip()
    try:
        if read_cmd:
            token = _read_token_via_cmd(read_cmd)
        elif args.token_stdin or not sys.stdin.isatty():
            token = _read_token_stdin()
        else:
            token = getpass.getpass("token: ").strip()
            if not token:
                raise ValueError("토큰이 비어 있습니다")
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    _SENSITIVE.append(token)
    print(_sha256_hex(token))
    return 0


# ---------------------------------------------------------------------------
# 진입점
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="token_ctl.py",
        description="agent-bus 토큰 운영 코어 (Python 3.12 stdlib 전용, OS 비밀 저장소는 어댑터로 주입)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="토큰 생성/읽기 → 저장 → 원격 .env 병합 → 재기동 → HTTP 200 검증")
    add.add_argument("--name", required=True, help="에이전트 이름 ([A-Za-z0-9][A-Za-z0-9._-]{0,63})")
    add.add_argument("--scopes", default=None, help="쉼표 구분 스코프 (기본: read,write)")
    add.add_argument("--bus-url", default=None, help="검증 URL (예: https://bus.example.com)")
    add.add_argument("--ssh-cmd", default=None, help="원격 명령을 실행하는 SSH 래퍼 명령(뒤에 'python3 -'를 붙인다)")
    add.add_argument("--env-file", default=None, help="원격 .env 경로(파일 이름 정확히 .env). 생략 시 자동 탐색")
    add.add_argument("--save-cmd", default=None, help="토큰을 stdin으로 받아 저장하는 로컬 비밀 어댑터 명령")
    add.add_argument("--read-cmd", default=None, help="저장된 토큰을 stdout 첫 줄로 내보내는 로컬 비밀 어댑터 명령")
    add.add_argument("--token-stdin", action="store_true", help="stdin에서 기존 토큰 읽기")
    verify = add.add_mutually_exclusive_group()
    verify.add_argument("--verify", dest="verify", action="store_true", help="HTTP 200 검증 (기본 활성)")
    verify.add_argument("--no-verify", dest="verify", action="store_false", help="HTTP 200 검증 생략")
    add.add_argument("--dry-run", action="store_true", help="아무것도 만들거나 바꾸지 않고 계획(마스킹)만 출력")
    add.set_defaults(verify=True, func=cmd_add)

    hash_cmd = sub.add_parser("hash", help="로컬 전용: 토큰을 읽어 64자 sha256 해시만 출력")
    hash_cmd.add_argument("--read-cmd", default=None, help="저장된 토큰을 stdout 첫 줄로 내보내는 로컬 비밀 어댑터 명령")
    hash_cmd.add_argument("--token-stdin", action="store_true", help="stdin에서 토큰 읽기(파이프 입력이면 자동)")
    hash_cmd.set_defaults(func=cmd_hash)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except UsageError as exc:
        print(f"오류: {_scrub(exc)}", file=sys.stderr)
        return 2
    except RunError as exc:
        print(f"오류: {_scrub(exc)}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("중단됨", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"오류: {_scrub(type(exc).__name__)}: {_scrub(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
