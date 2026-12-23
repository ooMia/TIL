#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence Envelope 영수증 생성·검증 CLI (Python 3 표준 라이브러리만 사용).

검증 결과를 이슈·PR에 인용할 때 쓰는 고정 형식(Evidence Envelope) 영수증을
만들고(`record`) 검사한다(`validate`).

영수증 필드(필수 10개):
  schema_version  "evidence-envelope/v1"
  commit_sha      검증 대상 커밋의 소문자 hex SHA(40자 SHA-1 또는 64자 SHA-256)
  command         실행한 명령 문자열(또는 외부 로그가 속한 명령 표기)
  runtime         실행 환경 요약 {python, implementation, platform, machine}
  exit_code       종료 코드(정수). 타임아웃은 124, 신호 종료는 128+signal
  stdout_sha256   표준 출력 원본 바이트의 SHA-256(소문자 hex 64자)
  stderr_sha256   표준 오류 원본 바이트의 SHA-256(소문자 hex 64자)
  timestamp       UTC ISO 8601 시각(예: 2026-12-22T08:00:00Z)
  run_url         GitHub Actions Run URL 또는 null
  verified_tier   "ci-run" | "unverified-local"

verified_tier 는 저장값을 믿지 않고 run_url 로부터 다시 파생한다.
  - GitHub Actions Run URL 이 있으면  "ci-run"
  - 없으면(null)                     "unverified-local" (미검증 로컬 주장)
저장된 verified_tier 가 파생값과 다르면 validate 가 실패한다.

한계: 영수증은 서명이 아니다. run_url 의 존재·형식만 검사하며, 그 Run 이
정말 이 commit_sha 를 검사했는지는 네트워크 조회 없이 확인하지 않는다.
`validate --stdout-log/--stderr-log` 는 보관한 로그 파일과 해시를 대조해
로그·영수증 중 한쪽이 바뀐 경우를 검출한다.

종료 코드:
  record   실행한 명령의 종료 코드(타임아웃 124, 명령 없음 127),
           사용법·입출력 오류 2. 영수증은 명령이 끝나면 종료 코드와 무관하게
           기록된다.
  validate 통과 0, 검증 실패 1, 사용법·입출력 오류 2
"""

import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shlex
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA_VERSION = "evidence-envelope/v1"
TIER_CI_RUN = "ci-run"
TIER_UNVERIFIED_LOCAL = "unverified-local"
VERIFIED_TIERS = (TIER_CI_RUN, TIER_UNVERIFIED_LOCAL)
DEFAULT_TIMEOUT_SECONDS = 300.0

REQUIRED_FIELDS = (
    "schema_version",
    "commit_sha",
    "command",
    "runtime",
    "exit_code",
    "stdout_sha256",
    "stderr_sha256",
    "timestamp",
    "run_url",
    "verified_tier",
)

COMMIT_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
# GitHub Actions 실행 페이지 URL 만 허용한다. 쿼리·조각·다른 호스트는 거부.
RUN_URL_RE = re.compile(
    r"^https://github\.com/"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}[A-Za-z0-9])?/"  # owner
    r"[A-Za-z0-9._-]+/"                                  # repo
    r"actions/runs/[1-9][0-9]*"                          # run id
    r"(?:/attempts/[1-9][0-9]*)?"                        # optional attempt
    r"$"
)
TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$"
)
# Windows 프로세스 종료 코드(예: 0xC000013A)까지 허용한다.
EXIT_CODE_MAX = 0xFFFFFFFF
TIMEOUT_EXIT_CODE = 124
COMMAND_NOT_FOUND_EXIT_CODE = 127


class UsageError(Exception):
    """사용법·입출력 오류(종료 코드 2)."""


class CommandNotFoundError(UsageError):
    """실행할 명령을 찾지 못함(종료 코드 127)."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_runtime():
    """개인 정보(호스트명·사용자명·경로)를 넣지 않은 실행 환경 요약."""
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.system(),
        "machine": platform.machine(),
    }


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def parse_timestamp(value):
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        return None
    try:
        return datetime.datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None


def derive_tier(run_url):
    if run_url is None:
        return TIER_UNVERIFIED_LOCAL
    return TIER_CI_RUN


def resolve_commit_sha(explicit, env=None):
    env = os.environ if env is None else env
    if explicit is not None:
        value = explicit.strip()
        if not COMMIT_SHA_RE.match(value):
            raise UsageError(
                "--commit-sha 는 40자(SHA-1) 또는 64자(SHA-256) 소문자 hex 여야 한다: %r"
                % (explicit,)
            )
        return value
    # 실제로 체크아웃된 커밋을 먼저 쓴다. workflow_dispatch 의 ref 입력처럼
    # actions/checkout 이 다른 ref 를 받으면 GITHUB_SHA 는 검사한 커밋이 아니다.
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        proc = None
    if proc is not None and proc.returncode == 0:
        value = proc.stdout.decode("ascii", "replace").strip()
        if COMMIT_SHA_RE.match(value):
            return value
    from_env = (env.get("GITHUB_SHA") or "").strip()
    if COMMIT_SHA_RE.match(from_env):
        return from_env
    raise UsageError(
        "commit SHA 를 정하지 못했다. --commit-sha 로 40/64자 hex 를 넘기거나 "
        "GITHUB_SHA 가 있는 곳·git 저장소에서 실행한다."
    )


def derive_actions_run_url(env):
    """GitHub Actions 안에서 실행 중이면 표준 환경변수로 Run URL 을 만든다."""
    if env.get("GITHUB_ACTIONS") != "true":
        return None
    server = (env.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    repo = (env.get("GITHUB_REPOSITORY") or "").strip()
    run_id = (env.get("GITHUB_RUN_ID") or "").strip()
    if server != "https://github.com" or not repo or not run_id.isdigit():
        return None
    url = "%s/%s/actions/runs/%s" % (server, repo, run_id)
    return url if RUN_URL_RE.match(url) else None


def validate_run_url_arg(value):
    if not isinstance(value, str) or not RUN_URL_RE.match(value):
        raise UsageError(
            "GitHub Actions Run URL 형식이 아니다: %r "
            "(예: https://github.com/<owner>/<repo>/actions/runs/<run_id>)" % (value,)
        )
    return value


def dump_receipt(receipt):
    return json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_receipt_file(text, out, force=False):
    if out == "-":
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    target = Path(out)
    if target.exists() and not force:
        raise UsageError(
            "영수증 파일이 이미 있다: %s (덮어쓰려면 --force)" % (target,)
        )
    parent = target.parent if str(target.parent) else Path(".")
    if not parent.is_dir():
        raise UsageError("출력 폴더가 없다: %s" % (parent,))
    # 같은 폴더의 임시 파일에 다 쓴 뒤 바꿔치기해 반쯤 쓰인 영수증이 남지 않게 한다.
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=str(parent),
            prefix=".evidence-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_name = handle.name
            handle.write(text)
        os.replace(tmp_name, str(target))
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def build_receipt(
    *,
    commit_sha,
    command,
    runtime,
    exit_code,
    stdout_bytes,
    stderr_bytes,
    timestamp,
    run_url,
):
    return {
        "schema_version": SCHEMA_VERSION,
        "commit_sha": commit_sha,
        "command": command,
        "runtime": runtime,
        "exit_code": exit_code,
        "stdout_sha256": sha256_bytes(stdout_bytes),
        "stderr_sha256": sha256_bytes(stderr_bytes),
        "timestamp": timestamp,
        "run_url": run_url,
        "verified_tier": derive_tier(run_url),
    }


def _kill_process_tree(proc):
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def run_child(argv, timeout):
    """명령을 실행해 (stdout_bytes, stderr_bytes, exit_code) 를 돌려준다."""
    popen_kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "posix":
        # 타임아웃에 자식 프로세스 트리 전체를 죽일 수 있게 새 세션에서 띄운다.
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
    except FileNotFoundError:
        raise CommandNotFoundError("명령을 찾을 수 없다: %s" % (argv[0],))
    except PermissionError as exc:
        raise UsageError("명령을 실행할 권한이 없다: %s (%s)" % (argv[0], exc))

    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        _kill_process_tree(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out = exc.output or b""
            err = exc.stderr or b""
    out = out or b""
    err = err or b""
    if isinstance(out, str):
        out = out.encode("utf-8", "replace")
    if isinstance(err, str):
        err = err.encode("utf-8", "replace")

    if timed_out:
        code = TIMEOUT_EXIT_CODE
    else:
        code = proc.returncode
        if code is None:
            code = 1
        elif code < 0:
            # POSIX 신호 종료는 셸 관례대로 128+signal 로 정규화한다.
            code = 128 - code
    return out, err, code


def cmd_record(args):
    if args.timeout is not None and args.timeout <= 0:
        raise UsageError("--timeout 은 0보다 커야 한다: %r" % (args.timeout,))
    if args.run_url is not None:
        run_url = validate_run_url_arg(args.run_url)
    else:
        run_url = derive_actions_run_url(os.environ)

    if args.from_logs:
        if args.cmd:
            raise UsageError("--from-logs 와 실행할 명령은 함께 쓸 수 없다.")
        if args.echo:
            raise UsageError("--echo 는 명령 실행 모드에서만 쓸 수 있다.")
        if args.exit_code is None:
            raise UsageError("--from-logs 에는 --exit-code N 이 필요하다.")
        if type(args.exit_code) is not int or not (
            0 <= args.exit_code <= EXIT_CODE_MAX
        ):
            raise UsageError(
                "--exit-code 는 0..%d 범위의 정수여야 한다: %r"
                % (EXIT_CODE_MAX, args.exit_code)
            )
        if args.stdout_log is None:
            raise UsageError("--from-logs 에는 --stdout-log FILE 이 필요하다.")
        if not args.command_text or not args.command_text.strip():
            raise UsageError("--from-logs 에는 --command TEXT 가 필요하다.")
        try:
            stdout_bytes = Path(args.stdout_log).read_bytes()
        except OSError as exc:
            raise UsageError("stdout 로그를 읽지 못했다: %s" % (exc,))
        if args.stderr_log is not None:
            try:
                stderr_bytes = Path(args.stderr_log).read_bytes()
            except OSError as exc:
                raise UsageError("stderr 로그를 읽지 못했다: %s" % (exc,))
        else:
            stderr_bytes = b""
        commit_sha = resolve_commit_sha(args.commit_sha)
        receipt = build_receipt(
            commit_sha=commit_sha,
            command=args.command_text.strip(),
            runtime=build_runtime(),
            exit_code=args.exit_code,
            stdout_bytes=stdout_bytes,
            stderr_bytes=stderr_bytes,
            timestamp=utc_now(),
            run_url=run_url,
        )
        write_receipt_file(dump_receipt(receipt), args.out, force=args.force)
        return 0

    # 명령 실행 모드
    for name, value in (
        ("--stdout-log", args.stdout_log),
        ("--stderr-log", args.stderr_log),
        ("--exit-code", args.exit_code),
        ("--command", args.command_text),
    ):
        if value is not None:
            raise UsageError("%s 는 --from-logs 와 함께만 쓸 수 있다." % (name,))
    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise UsageError(
            "실행할 명령이 없다. record [옵션] -- COMMAND [ARGS...] 형식으로 쓴다."
        )
    if args.echo and args.out == "-":
        raise UsageError(
            "--echo 는 --out FILE 과 함께만 쓸 수 있다(영수증 JSON 과 섞이지 않게)."
        )
    commit_sha = resolve_commit_sha(args.commit_sha)

    out, err, code = run_child(cmd, args.timeout)
    if args.echo:
        sys.stdout.buffer.write(out)
        sys.stdout.buffer.flush()
        sys.stderr.buffer.write(err)
        sys.stderr.buffer.flush()

    receipt = build_receipt(
        commit_sha=commit_sha,
        command=" ".join(shlex.quote(part) for part in cmd),
        runtime=build_runtime(),
        exit_code=code,
        stdout_bytes=out,
        stderr_bytes=err,
        timestamp=utc_now(),
        run_url=run_url,
    )
    write_receipt_file(dump_receipt(receipt), args.out, force=args.force)
    return code


def validate_receipt(receipt, stdout_bytes=None, stderr_bytes=None):
    """영수증을 검사해 (오류 목록, 파생 verified_tier) 를 돌려준다."""
    if not isinstance(receipt, dict):
        return ["영수증이 JSON 객체가 아니다."], None
    errors = []
    for field in REQUIRED_FIELDS:
        if field not in receipt:
            errors.append("필수 필드 누락: %s" % (field,))

    def present(name):
        return name in receipt

    if present("schema_version") and receipt["schema_version"] != SCHEMA_VERSION:
        errors.append(
            "schema_version 이 %r 이 아니다: %r"
            % (SCHEMA_VERSION, receipt["schema_version"])
        )

    if present("commit_sha"):
        value = receipt["commit_sha"]
        if not isinstance(value, str) or not COMMIT_SHA_RE.match(value):
            errors.append(
                "commit_sha 는 40자(SHA-1) 또는 64자(SHA-256) 소문자 hex 여야 한다."
            )

    if present("command"):
        value = receipt["command"]
        if not isinstance(value, str) or not value.strip():
            errors.append("command 는 비어 있지 않은 문자열이어야 한다.")

    if present("runtime"):
        value = receipt["runtime"]
        if not isinstance(value, dict):
            errors.append("runtime 은 JSON 객체여야 한다.")
        else:
            for key in ("python", "platform"):
                item = value.get(key)
                if not isinstance(item, str) or not item.strip():
                    errors.append("runtime.%s 는 비어 있지 않은 문자열이어야 한다." % (key,))
            for key in ("implementation", "machine"):
                if key in value:
                    item = value[key]
                    if not isinstance(item, str) or not item.strip():
                        errors.append(
                            "runtime.%s 는 비어 있지 않은 문자열이어야 한다." % (key,)
                        )

    if present("exit_code"):
        value = receipt["exit_code"]
        if type(value) is not int:
            errors.append("exit_code 는 정수여야 한다.")
        elif not (0 <= value <= EXIT_CODE_MAX):
            errors.append("exit_code 범위를 벗어났다: %r" % (value,))

    for field in ("stdout_sha256", "stderr_sha256"):
        if present(field):
            value = receipt[field]
            if not isinstance(value, str) or not SHA256_RE.match(value):
                errors.append("%s 는 소문자 hex 64자여야 한다." % (field,))

    if present("timestamp"):
        if parse_timestamp(receipt["timestamp"]) is None:
            errors.append("timestamp 가 UTC ISO 8601 형식(Z)이 아니다.")

    run_url_valid = False
    if present("run_url"):
        value = receipt["run_url"]
        if value is None:
            run_url_valid = True
        elif isinstance(value, str) and RUN_URL_RE.match(value):
            run_url_valid = True
        else:
            errors.append(
                "run_url 은 null 또는 GitHub Actions Run URL 이어야 한다."
            )

    derived = None
    if run_url_valid:
        derived = derive_tier(receipt["run_url"])

    if present("verified_tier"):
        value = receipt["verified_tier"]
        if not isinstance(value, str) or value not in VERIFIED_TIERS:
            errors.append(
                "verified_tier 는 %s 중 하나여야 한다."
                % (" | ".join(VERIFIED_TIERS),)
            )
        elif derived is not None and value != derived:
            errors.append(
                "verified_tier 불일치: 저장값 %r ≠ run_url 에서 파생한 값 %r"
                % (value, derived)
            )

    # 보관한 로그가 주어지면 해시를 다시 계산해 대조한다(변조 검출).
    if stdout_bytes is not None and isinstance(receipt.get("stdout_sha256"), str):
        actual = sha256_bytes(stdout_bytes)
        if actual != receipt["stdout_sha256"]:
            errors.append(
                "해시 불일치: stdout_sha256 (영수증 %s ≠ 로그 %s)"
                % (receipt["stdout_sha256"], actual)
            )
    if stderr_bytes is not None and isinstance(receipt.get("stderr_sha256"), str):
        actual = sha256_bytes(stderr_bytes)
        if actual != receipt["stderr_sha256"]:
            errors.append(
                "해시 불일치: stderr_sha256 (영수증 %s ≠ 로그 %s)"
                % (receipt["stderr_sha256"], actual)
            )
    return errors, derived


def cmd_validate(args):
    try:
        if args.receipt == "-":
            raw = sys.stdin.buffer.read()
        else:
            raw = Path(args.receipt).read_bytes()
    except OSError as exc:
        raise UsageError("영수증을 읽지 못했다: %s" % (exc,))
    try:
        receipt = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        sys.stderr.write("실패: 영수증 JSON 을 읽지 못했다: %s\n" % (exc,))
        return 1

    stdout_bytes = None
    stderr_bytes = None
    if args.stdout_log is not None:
        try:
            stdout_bytes = Path(args.stdout_log).read_bytes()
        except OSError as exc:
            raise UsageError("stdout 로그를 읽지 못했다: %s" % (exc,))
    if args.stderr_log is not None:
        try:
            stderr_bytes = Path(args.stderr_log).read_bytes()
        except OSError as exc:
            raise UsageError("stderr 로그를 읽지 못했다: %s" % (exc,))

    errors, tier = validate_receipt(
        receipt, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes
    )
    if args.require_verified and not errors and tier != TIER_CI_RUN:
        errors.append(
            "미검증 로컬 영수증(verified_tier=%s)은 --require-verified 를 통과할 수 "
            "없다. 공개 GitHub Actions Run URL 이 있는 실행이어야 한다." % (tier,)
        )
    if errors:
        for message in errors:
            sys.stderr.write("실패: %s\n" % (message,))
        return 1

    sys.stdout.write("통과: verified_tier=%s\n" % (tier,))
    if tier == TIER_CI_RUN:
        sys.stderr.write(
            "주의: CI Run URL 형식만 확인했다. 실제 Run, 커밋, 명령 결과는 대조하지 않았다.\n"
        )
    if tier == TIER_UNVERIFIED_LOCAL and not args.require_verified:
        sys.stderr.write(
            "참고: 공개 Run URL 이 없어 미검증 로컬 주장(unverified-local)으로 "
            "분류했다.\n"
        )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="evidence.py",
        description="Evidence Envelope 영수증 생성(record)·검증(validate) CLI",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    record = sub.add_parser(
        "record",
        help="명령을 실행하거나 외부 로그 파일로 Evidence Envelope JSON 생성",
        allow_abbrev=False,
    )
    record.add_argument(
        "--out",
        default="-",
        metavar="FILE",
        help="영수증 JSON 출력 경로(기본 -: 표준 출력). 기존 파일은 --force 없이 덮어쓰지 않는다",
    )
    record.add_argument(
        "--force", action="store_true", help="기존 --out 파일 덮어쓰기"
    )
    record.add_argument(
        "--commit-sha",
        default=None,
        metavar="SHA",
        help="검증 대상 소문자 hex 커밋 SHA 40/64자(미지정 시 git rev-parse HEAD, git 이 없을 때만 GITHUB_SHA)",
    )
    record.add_argument(
        "--run-url",
        default=None,
        metavar="URL",
        help="GitHub Actions Run URL. 주면 verified_tier=ci-run, 없으면 unverified-local",
    )
    record.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        metavar="SEC",
        help="명령 시간 제한(초, 기본 %s). 초과 시 종료 코드 124" % DEFAULT_TIMEOUT_SECONDS,
    )
    record.add_argument(
        "--echo",
        action="store_true",
        help="실행한 명령의 stdout/stderr 를 그대로 출력(--out FILE 일 때만)",
    )
    record.add_argument(
        "--from-logs",
        action="store_true",
        help="명령을 실행하지 않고 기존 로그 파일과 종료 코드로 영수증 생성",
    )
    record.add_argument(
        "--stdout-log", default=None, metavar="FILE", help="[--from-logs] 표준 출력 원본 파일"
    )
    record.add_argument(
        "--stderr-log", default=None, metavar="FILE", help="[--from-logs] 표준 오류 원본 파일(없으면 빈 출력)"
    )
    record.add_argument(
        "--exit-code", type=int, default=None, metavar="N", help="[--from-logs] 명령의 종료 코드"
    )
    record.add_argument(
        "--command",
        dest="command_text",
        default=None,
        metavar="TEXT",
        help="[--from-logs] 실행됐던 명령 표기",
    )
    record.add_argument(
        "cmd",
        nargs=argparse.REMAINDER,
        metavar="-- COMMAND [ARGS...]",
        help="실행할 명령과 인자(-- 뒤에 쓴다)",
    )

    validate = sub.add_parser(
        "validate",
        help="Evidence Envelope JSON 검증",
        allow_abbrev=False,
    )
    validate.add_argument(
        "receipt", help="영수증 JSON 파일 경로 또는 - (표준 입력)"
    )
    validate.add_argument(
        "--stdout-log",
        default=None,
        metavar="FILE",
        help="이 파일의 SHA-256 을 stdout_sha256 과 대조(해시 변조 검출)",
    )
    validate.add_argument(
        "--stderr-log",
        default=None,
        metavar="FILE",
        help="이 파일의 SHA-256 을 stderr_sha256 과 대조(해시 변조 검출)",
    )
    validate.add_argument(
        "--require-verified",
        action="store_true",
        help="verified_tier=ci-run 영수증만 통과(미검증 로컬 주장은 거부)",
    )
    return parser


def _force_utf8_stdio():
    # Windows(cp1252 등)에서도 한글 메시지·영수증 출력이 깨지거나 예외를 내지 않게
    # 표준 출력·오류를 UTF-8로 맞춘다.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main(argv=None):
    _force_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.subcommand == "record":
            return cmd_record(args)
        if args.subcommand == "validate":
            return cmd_validate(args)
    except CommandNotFoundError as exc:
        sys.stderr.write("오류: %s\n" % (exc,))
        return COMMAND_NOT_FOUND_EXIT_CODE
    except UsageError as exc:
        sys.stderr.write("오류: %s\n" % (exc,))
        return 2
    except BrokenPipeError:
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
