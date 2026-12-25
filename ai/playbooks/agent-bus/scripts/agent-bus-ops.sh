#!/usr/bin/env bash
# agent-bus 운영 보조 스크립트: status · backup [DEST_DIR] · add-token <AGENT_NAME> <SCOPES>
#
# 의존성: bash, python3(표준 라이브러리만), 선택 curl. jq·외부 패키지 없음.
# 비밀값 원칙:
#   - add-token은 평문 토큰을 파이썬 메모리에서만 만들고 stdout에 "token=<값>" 한 줄로 한 번만
#     출력한다. 명령줄 인자·환경변수·로그·임시 파일에는 남기지 않고, .env에는 sha256 해시만 쓴다.
#   - --dry-run이면 아무것도 바꾸지 않고 실행할 계획·명령만 출력한다(토큰도 만들지 않는다).
#   - status는 토큰 이름·스코프만 보여 주고 해시·평문은 출력하지 않는다.
#
# 환경변수(기본값):
#   AGENT_BUS_DIR           배포 디렉터리 (기본: 이 스크립트의 상위 디렉터리)
#   AGENT_BUS_ENV_FILE      .env 경로 (기본: $AGENT_BUS_DIR/.env)
#   AGENT_BUS_COMPOSE_FILE  compose 파일 (기본: docker-compose.tunnel.yml 있으면 그것, 없으면 docker-compose.yml)
#   AGENT_BUS_SERVICE       compose 서비스 이름 (기본: agent-bus)
#   AGENT_BUS_HEALTH_URL    healthz URL (기본: tunnel compose면 컨테이너 안 urllib, 아니면 http://127.0.0.1:8080/healthz)
#   AGENT_BUS_BACKUP_DIR    backup 기본 DEST_DIR (기본: $AGENT_BUS_DIR/backups)
#   AGENT_BUS_DOCKER        docker 실행 파일 (기본: docker)
#
# 지원 OS: Linux(배포 VM). 다른 OS에서는 명령을 실행하기 전에 멈춘다(--help는 어디서나 동작).
# 종료 코드: 0 성공, 1 실행·검사 실패, 2 사용법·사전 조건 오류, 3 비지원 OS
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" && pwd)"
AGENT_BUS_DIR="${AGENT_BUS_DIR:-$(cd -- "$SCRIPT_DIR/.." && pwd)}"
ENV_FILE="${AGENT_BUS_ENV_FILE:-$AGENT_BUS_DIR/.env}"
SERVICE="${AGENT_BUS_SERVICE:-agent-bus}"
BACKUP_DIR="${AGENT_BUS_BACKUP_DIR:-$AGENT_BUS_DIR/backups}"
DOCKER="${AGENT_BUS_DOCKER:-docker}"
DRY_RUN=0

# README §10.4의 SQLite 온라인 스냅샷(backup() API, WAL 안전)과 같은 코드다.
SNAPSHOT_PY="import sqlite3; s=sqlite3.connect('/data/bus.sqlite3'); d=sqlite3.connect('/data/bus-backup.sqlite3'); s.backup(d); d.close(); s.close()"
# docker-compose.tunnel.yml은 호스트에 포트를 publish하지 않으므로 컨테이너 안에서 healthz를 확인한다.
HEALTH_PY="import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)"

usage() {
  cat <<'EOF'
사용법: agent-bus-ops.sh [--dry-run] <명령> [인자...]

명령:
  status                         서비스 상태 · .env 권한 · 토큰 엔트리(이름·스코프) · healthz 확인
  backup [DEST_DIR]              SQLite 온라인 스냅샷을 호스트로 복사하고 무결성 검사
                                 (기본 DEST_DIR: $AGENT_BUS_BACKUP_DIR 또는 $AGENT_BUS_DIR/backups)
  add-token <AGENT_NAME> <SCOPES>
                                 새 토큰을 만들어 .env의 BUS_TOKENS_JSON 해시 엔트리만 갱신한다
                                 (파일 권한 600 유지). 토큰은 stdout에 "token=..." 한 줄로 한 번만 출력.

옵션:
  --dry-run, -n   아무것도 바꾸지 않고 실행할 계획·명령만 출력
  --help, -h      이 도움말
EOF
}

die() {
  printf '오류: %s\n' "$1" >&2
  exit "${2:-1}"
}

# 파일·docker·python3보다 먼저 부른다. OS 확인에는 uname만 쓴다.
require_linux() {
  local os
  os="$(uname -s 2>/dev/null || true)"
  [ "$os" != "Linux" ] || return 0
  printf '오류: 지원하지 않는 OS입니다: %s\n' "${os:-확인 불가}" >&2
  printf '지원 OS: Linux. agent-bus를 배포한 Linux VM에 SSH로 접속해 다시 실행하세요.\n' >&2
  exit 3
}

require_python() {
  command -v python3 >/dev/null 2>&1 || die "python3가 필요합니다" 2
}

show_cmd() {
  printf '[dry-run]'
  local a
  for a in "$@"; do
    printf ' %q' "$a"
  done
  printf '\n'
}

resolve_compose_file() {
  if [ -n "${AGENT_BUS_COMPOSE_FILE:-}" ]; then
    case "$AGENT_BUS_COMPOSE_FILE" in
      /*) printf '%s\n' "$AGENT_BUS_COMPOSE_FILE" ;;
      *) printf '%s\n' "$AGENT_BUS_DIR/$AGENT_BUS_COMPOSE_FILE" ;;
    esac
    return 0
  fi
  if [ -f "$AGENT_BUS_DIR/docker-compose.tunnel.yml" ]; then
    printf '%s\n' "$AGENT_BUS_DIR/docker-compose.tunnel.yml"
  else
    printf '%s\n' "$AGENT_BUS_DIR/docker-compose.yml"
  fi
}

cmd_status() {
  [ $# -eq 0 ] || die "status는 인자를 받지 않습니다" 2
  require_python
  local rc=0 compose
  compose="$(resolve_compose_file)"

  printf '== agent-bus status ==\n'
  printf 'dir: %s\n' "$AGENT_BUS_DIR"
  printf 'env: %s\n' "$ENV_FILE"
  printf 'compose: %s\n' "$compose"

  if [ ! -f "$ENV_FILE" ]; then
    printf '실패: .env 파일이 없습니다: %s\n' "$ENV_FILE"
    rc=1
  else
    local mode
    mode="$(python3 -c 'import os,sys; print(format(os.stat(sys.argv[1]).st_mode & 0o777, "03o"))' "$ENV_FILE")"
    printf '.env mode: %s\n' "$mode"
    if [ "$mode" != "600" ]; then
      printf 'WARN: .env 권한이 600이 아닙니다 (현재 %s)\n' "$mode"
    fi
    local parsed=""
    if parsed="$(python3 - "$ENV_FILE" <<'PY'
import json, re, sys

path = sys.argv[1]
with open(path, encoding="utf-8") as fh:
    lines = fh.read().splitlines()

raw_values = []
for line in lines:
    m = re.match(r"^\s*(?:export\s+)?BUS_TOKENS_JSON\s*=(.*)$", line)
    if m:
        raw_values.append(m.group(1).strip())
if len(raw_values) > 1:
    sys.stderr.write("BUS_TOKENS_JSON 줄이 2개 이상입니다\n")
    sys.exit(1)
raw = raw_values[0] if raw_values else ""
if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
    raw = raw[1:-1]
if not raw.strip():
    entries = {}
else:
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"BUS_TOKENS_JSON 파싱 실패: {exc}\n")
        sys.exit(1)
    if not isinstance(entries, dict):
        sys.stderr.write("BUS_TOKENS_JSON은 JSON 객체여야 합니다\n")
        sys.exit(1)

print(f"tokens: {len(entries)}")
for name, cfg in entries.items():
    scopes = cfg.get("scopes") if isinstance(cfg, dict) else None
    if isinstance(scopes, list):
        print(f"  - {name}: {','.join(str(s) for s in scopes)}")
    else:
        print(f"  - {name}: (형식 오류)")

for key in ("BUS_AUTH_TOKEN", "TUNNEL_TOKEN"):
    present = any(re.match(rf"^\s*(?:export\s+)?{key}\s*=\s*\S", line) for line in lines)
    print(f"{key}: {'set' if present else 'unset'}")
PY
)"; then
      printf '%s\n' "$parsed"
    else
      printf '실패: .env의 BUS_TOKENS_JSON을 읽을 수 없습니다\n'
      rc=1
    fi
  fi

  local health_mode="curl" health_url="${AGENT_BUS_HEALTH_URL:-http://127.0.0.1:8080/healthz}"
  if [ -z "${AGENT_BUS_HEALTH_URL:-}" ] && [ "$(basename -- "$compose")" = "docker-compose.tunnel.yml" ]; then
    health_mode="container"
  fi

  if [ "$DRY_RUN" = "1" ]; then
    show_cmd "$DOCKER" compose -f "$compose" ps
    if [ "$health_mode" = "container" ]; then
      show_cmd "$DOCKER" compose -f "$compose" exec -T "$SERVICE" python3 -c "$HEALTH_PY"
    else
      show_cmd curl -fsS --max-time 5 "$health_url"
    fi
    return "$rc"
  fi

  if [ ! -f "$compose" ]; then
    printf 'WARN: compose 파일이 없습니다: %s\n' "$compose"
    rc=1
  else
    local ps_out=""
    if ps_out="$("$DOCKER" compose -f "$compose" ps 2>&1)"; then
      printf '%s\n' "$ps_out"
    else
      printf '%s\n' "$ps_out"
      printf '실패: docker compose ps 실행에 실패했습니다\n'
      rc=1
    fi
  fi

  if [ "$health_mode" = "container" ]; then
    if "$DOCKER" compose -f "$compose" exec -T "$SERVICE" python3 -c "$HEALTH_PY" >/dev/null 2>&1; then
      printf 'health: ok (container http://127.0.0.1:8080/healthz)\n'
    else
      printf 'health: 실패 (container http://127.0.0.1:8080/healthz)\n'
      rc=1
    fi
  elif command -v curl >/dev/null 2>&1; then
    local body=""
    if body="$(curl -fsS --max-time 5 "$health_url" 2>/dev/null)"; then
      printf 'health: ok %s\n' "$body"
    else
      printf 'health: 실패 (%s)\n' "$health_url"
      rc=1
    fi
  else
    printf 'health: curl 없음 — 건너뜀\n'
  fi

  return "$rc"
}

cmd_backup() {
  [ $# -le 1 ] || die "backup 사용법: backup [DEST_DIR]" 2
  require_python
  local dest="${1:-$BACKUP_DIR}"
  local container_backup="/data/bus-backup.sqlite3"
  local compose ts out
  compose="$(resolve_compose_file)"
  [ -f "$compose" ] || die "compose 파일이 없습니다: $compose" 2
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  out="$dest/bus-backup-$ts.sqlite3"

  if [ "$DRY_RUN" = "1" ]; then
    show_cmd mkdir -p -- "$dest"
    show_cmd "$DOCKER" compose -f "$compose" exec -T "$SERVICE" python3 -c "$SNAPSHOT_PY"
    show_cmd "$DOCKER" compose -f "$compose" cp "$SERVICE:$container_backup" "$out"
    printf '[dry-run] python3 <무결성 검사: SQLite 헤더·PRAGMA integrity_check·threads/messages 카운트> %q\n' "$out"
    show_cmd chmod 600 -- "$out"
    show_cmd "$DOCKER" compose -f "$compose" exec -T "$SERVICE" rm -f "$container_backup"
    return 0
  fi

  (umask 077 && mkdir -p -- "$dest") || die "백업 폴더를 만들지 못했습니다: $dest" 1

  if ! "$DOCKER" compose -f "$compose" exec -T "$SERVICE" python3 -c "$SNAPSHOT_PY"; then
    die "온라인 스냅샷(exec)에 실패했습니다 — 컨테이너 상태를 확인하세요" 1
  fi

  if ! "$DOCKER" compose -f "$compose" cp "$SERVICE:$container_backup" "$out"; then
    "$DOCKER" compose -f "$compose" exec -T "$SERVICE" rm -f "$container_backup" >/dev/null 2>&1 || true
    die "백업 파일 복사(cp)에 실패했습니다" 1
  fi

  local verify_out=""
  if ! verify_out="$(python3 - "$out" <<'PY'
import os, sqlite3, sys

path = sys.argv[1]
try:
    if not os.path.isfile(path):
        raise ValueError("복사된 백업 파일이 없습니다")
    with open(path, "rb") as fh:
        header = fh.read(16)
    if header != b"SQLite format 3\x00":
        raise ValueError("SQLite 헤더가 아닙니다")
    con = sqlite3.connect(path)
    try:
        res = con.execute("PRAGMA integrity_check").fetchone()[0]
        counts = {
            t: con.execute(f"select count(*) from {t}").fetchone()[0]
            for t in ("threads", "messages")
        }
    finally:
        con.close()
except Exception as exc:  # noqa: BLE001
    sys.stderr.write(f"무결성 검사 실패: {exc}\n")
    sys.exit(1)
if res != "ok":
    sys.stderr.write(f"무결성 검사 실패: integrity_check={res}\n")
    sys.exit(1)
print(f"integrity={res} threads={counts['threads']} messages={counts['messages']}")
PY
)"; then
    rm -f -- "$out"
    die "백업 무결성 검사에 실패해 손상된 사본을 지웠습니다" 1
  fi

  chmod 600 -- "$out" || die "백업 파일 권한을 600으로 바꾸지 못했습니다" 1
  if ! "$DOCKER" compose -f "$compose" exec -T "$SERVICE" rm -f "$container_backup" >/dev/null 2>&1; then
    printf 'WARN: 컨테이너 임시 파일을 지우지 못했습니다: %s\n' "$container_backup" >&2
  fi

  printf 'backup: %s\n' "$out"
  printf '%s\n' "$verify_out"
  return 0
}

cmd_add_token() {
  [ $# -eq 2 ] || die "add-token 사용법: add-token <AGENT_NAME> <SCOPES>" 2
  require_python
  [ -f "$ENV_FILE" ] || die ".env 파일이 없습니다: $ENV_FILE" 1
  python3 - "$ENV_FILE" "$1" "$2" "$DRY_RUN" <<'PY'
import hashlib, json, os, re, secrets, sys, tempfile

env_path, name, scopes_raw, dry_run = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == "1"
VALID_SCOPES = ("read", "write", "admin")


def fail(msg, code=1):
    sys.stderr.write(f"오류: {msg}\n")
    sys.exit(code)


if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
    fail("AGENT_NAME은 영문·숫자로 시작하는 1~64자의 [A-Za-z0-9._-]만 쓸 수 있습니다", 2)
scopes = []
for part in scopes_raw.split(","):
    s = part.strip()
    if not s:
        continue
    if s not in VALID_SCOPES:
        fail(f"알 수 없는 스코프: {s} (허용: {', '.join(VALID_SCOPES)})", 2)
    if s not in scopes:
        scopes.append(s)
if not scopes:
    fail("SCOPES가 비어 있습니다 (예: read,write)", 2)

try:
    with open(env_path, encoding="utf-8", newline="") as fh:
        text = fh.read()
except OSError as exc:
    fail(f".env를 읽지 못했습니다: {exc}")

eol = "\r\n" if "\r\n" in text else "\n"
lines = text.splitlines(keepends=True)
indices = [
    i for i, line in enumerate(lines)
    if re.match(r"^\s*(?:export\s+)?BUS_TOKENS_JSON\s*=", line)
]
if len(indices) > 1:
    fail("BUS_TOKENS_JSON 줄이 2개 이상이라 어느 것을 고칠지 정할 수 없습니다")
idx = indices[0] if indices else None
raw = ""
if idx is not None:
    raw = re.sub(
        r"^\s*(?:export\s+)?BUS_TOKENS_JSON\s*=", "", lines[idx].rstrip("\r\n")
    ).strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1]
if raw.strip():
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        fail(f"기존 BUS_TOKENS_JSON이 올바른 JSON이 아닙니다: {exc}")
    if not isinstance(entries, dict):
        fail("기존 BUS_TOKENS_JSON이 JSON 객체가 아닙니다")
else:
    entries = {}

existed = name in entries
for other, cfg in entries.items():
    if not isinstance(cfg, dict) or "sha256" not in cfg or "scopes" not in cfg:
        fail(f"기존 BUS_TOKENS_JSON[{other!r}] 엔트리 형식이 올바르지 않습니다")

if dry_run:
    action = "교체" if existed else "추가"
    sys.stderr.write(
        f"[dry-run] {env_path} 의 BUS_TOKENS_JSON에 agent '{name}' 엔트리를 {action}할 예정 "
        f"(scopes: {','.join(scopes)})\n"
    )
    sys.stderr.write("[dry-run] 토큰은 만들지 않았고 .env는 바꾸지 않았습니다\n")
    sys.exit(0)

token = secrets.token_urlsafe(32)
digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
entries[name] = {"sha256": digest, "scopes": scopes}
new_line = "BUS_TOKENS_JSON=" + json.dumps(
    entries, ensure_ascii=False, separators=(",", ":")
) + eol
if idx is None:
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += eol
    lines.append(new_line)
else:
    lines[idx] = new_line
new_text = "".join(lines)

directory = os.path.dirname(os.path.abspath(env_path)) or "."
try:
    fd, tmp_path = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=directory)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(new_text)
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
except Exception as exc:  # noqa: BLE001
    fail(f".env를 갱신하지 못했습니다: {exc}")

action = "교체" if existed else "추가"
sys.stderr.write(
    f"갱신: {env_path} (mode 600) — agent '{name}' 엔트리 {action}, scopes: {','.join(scopes)}\n"
)
sys.stderr.write(
    "아래 token= 줄은 지금 한 번만 표시됩니다. vault에 저장하세요. "
    "출력을 파일·로그로 리다이렉트하지 마세요. "
    "BUS_TOKENS_JSON에는 sha256 해시만 기록되었습니다.\n"
)
sys.stderr.flush()
sys.stdout.write(f"token={token}\n")
sys.stdout.flush()
PY
}

main() {
  local args=() a
  for a in "$@"; do
    case "$a" in
      --dry-run|-n) DRY_RUN=1 ;;
      --help|-h) usage; exit 0 ;;
      *) args+=("$a") ;;
    esac
  done
  if [ "${#args[@]}" -eq 0 ]; then
    usage >&2
    exit 2
  fi
  require_linux
  local cmd="${args[0]}"
  local rest=()
  if [ "${#args[@]}" -gt 1 ]; then
    rest=("${args[@]:1}")
  fi
  case "$cmd" in
    status) cmd_status ${rest[@]+"${rest[@]}"} ;;
    backup) cmd_backup ${rest[@]+"${rest[@]}"} ;;
    add-token) cmd_add_token ${rest[@]+"${rest[@]}"} ;;
    *)
      printf '오류: 알 수 없는 명령: %s\n' "$cmd" >&2
      usage >&2
      exit 2
      ;;
  esac
}

main "$@"
