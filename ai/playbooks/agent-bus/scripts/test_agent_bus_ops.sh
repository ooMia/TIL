#!/usr/bin/env bash
# agent-bus-ops.sh(status·backup·add-token)를 가짜 docker·curl 대역으로 검증한다.
# 검사: bash -n, shellcheck(있으면), 3개 서브커맨드 동작·--dry-run, add-token 평문 토큰 미노출.
# 사용: bash test_agent_bus_ops.sh   종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패
set -uo pipefail

dir="$(cd -- "$(dirname -- "$0")" && pwd)"
ops="$dir/agent-bus-ops.sh"
[ -f "$ops" ] || { echo "준비 실패: $ops 없음" >&2; exit 2; }
tmp="$(mktemp -d)" || { echo "준비 실패: 임시 폴더" >&2; exit 2; }
cleanup() { [ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"; }
trap cleanup EXIT

pass=0
fail=0
ok() { pass=$((pass + 1)); }
bad() { fail=$((fail + 1)); printf '실패: %s\n' "$1"; }

# --- 문법 ---
bash -n "$ops" && ok || bad "bash -n: agent-bus-ops.sh"
if command -v shellcheck >/dev/null 2>&1; then
  if shellcheck "$ops" >"$tmp/sc.out" 2>&1; then ok; else
    bad "shellcheck: agent-bus-ops.sh"
    sed 's/^/  | /' "$tmp/sc.out"
  fi
else
  printf '참고: shellcheck 없음 — 건너뜀\n'
fi

# --- 대역(shim): 가짜 docker / curl ---
shim="$tmp/shim"
mkdir -p "$shim"
cat >"$shim/docker" <<'EOF_SHIM'
#!/usr/bin/env bash
set -u
printf '%s\n' "$*" >> "${SHIM_DOCKER_LOG:?}"
[ "${1:-}" = "compose" ] || exit 1
shift
[ "${1:-}" = "-f" ] && { shift 2; }
sub="${1:-}"; shift || true
case "$sub" in
  ps)
    if [ "${SHIM_PS_FAIL:-0}" = "1" ]; then
      echo "Cannot connect to the Docker daemon" >&2
      exit 1
    fi
    printf 'NAME          STATUS\n'
    printf 'agent-bus     Up 2 hours (healthy)\n'
    printf 'cloudflared   Up 2 hours\n'
    ;;
  exec)
    while [ "${1:-}" = "-T" ]; do shift; done
    svc="${1:-}"; shift || true
    printf 'exec-svc=%s args=%s\n' "$svc" "$*" >> "${SHIM_EXEC_LOG:?}"
    case "${1:-}" in
      python3)
        code="${3:-}"  # python3 -c <code>
        case "$code" in
          *bus-backup.sqlite3*)
            if [ "${SHIM_EXEC_FAIL:-0}" = "1" ]; then
              echo "Error response from daemon: container is not running" >&2
              exit 1
            fi
            python3 - "${SHIM_CONTAINER_BACKUP:?}" "${SHIM_BAD_BACKUP:-0}" <<'PY_SHIM'
import os, sqlite3, sys
path, bad = sys.argv[1], sys.argv[2] == "1"
if os.path.exists(path):
    os.unlink(path)
if bad:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("not a sqlite file\n")
else:
    con = sqlite3.connect(path)
    con.execute("create table threads (id text primary key)")
    con.execute("create table messages (id text primary key)")
    con.execute("insert into threads values ('thr_a'), ('thr_b')")
    con.execute("insert into messages values ('msg_1'), ('msg_2'), ('msg_3')")
    con.commit()
    con.close()
PY_SHIM
            ;;
          *healthz*)
            if [ "${SHIM_HEALTH_FAIL:-0}" = "1" ]; then exit 1; fi
            printf '{"ok": true}\n'
            ;;
          *) exit 1 ;;
        esac
        ;;
      rm)
        [ "${SHIM_RM_FAIL:-0}" = "1" ] && exit 1
        rm -f -- "${SHIM_CONTAINER_BACKUP:?}" 2>/dev/null || true
        ;;
      *) exit 1 ;;
    esac
    ;;
  cp)
    src="${1:-}"; dst="${2:-}"
    printf 'cp-src=%s cp-dst=%s\n' "$src" "$dst" >> "${SHIM_EXEC_LOG:?}"
    if [ "${SHIM_CP_FAIL:-0}" = "1" ]; then
      echo "copy failed" >&2
      exit 1
    fi
    [ -f "${SHIM_CONTAINER_BACKUP:?}" ] || exit 1
    cp -- "${SHIM_CONTAINER_BACKUP}" "$dst"
    ;;
  *) exit 1 ;;
esac
EOF_SHIM
cat >"$shim/curl" <<'EOF_SHIM'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${SHIM_CURL_LOG:?}"
if [ "${SHIM_CURL_FAIL:-0}" = "1" ]; then exit 22; fi
printf '{"ok":true}\n'
EOF_SHIM
chmod +x "$shim/docker" "$shim/curl"

export SHIM_DOCKER_LOG="$tmp/docker.log"
export SHIM_CURL_LOG="$tmp/curl.log"
export SHIM_EXEC_LOG="$tmp/exec.log"
export SHIM_CONTAINER_BACKUP="$tmp/container-bus.sqlite3"

n=0
case_dir=""
new_case() {
  n=$((n + 1))
  case_dir="$tmp/case$n"
  mkdir -p "$case_dir"
  : >"$SHIM_DOCKER_LOG"; : >"$SHIM_CURL_LOG"; : >"$SHIM_EXEC_LOG"
  rm -f -- "$SHIM_CONTAINER_BACKUP"
  # 테스트용 고정 해시만 쓴다(실제 토큰 없음).
  cat >"$case_dir/.env" <<'EOF_ENV'
# agent-bus env (test fixture)
BUS_TOKENS_JSON={"pickle-dot":{"sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","scopes":["read","write","admin"]},"code":{"sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","scopes":["read"]}}
TUNNEL_TOKEN=placeholder-tunnel-token
DEPLOYED_COMMIT=abc123
# trailing comment
EOF_ENV
  chmod 600 "$case_dir/.env"
  printf 'services: {}\n' >"$case_dir/docker-compose.tunnel.yml"
  printf 'services: {}\n' >"$case_dir/docker-compose.yml"
}

run_ops() {
  PATH="$shim:$PATH" AGENT_BUS_DIR="$case_dir" bash "$ops" "$@"
}

mode_of() {
  python3 -c 'import os,sys; print(format(os.stat(sys.argv[1]).st_mode & 0o777, "03o"))' "$1"
}

# ===========================================================================
# 0. 도움말·사용법
# ===========================================================================
new_case
out="$(run_ops 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 2 ] && ok || bad "인자 없음: exit 2 (실제 $rc)"
grep -q '사용법' "$tmp/err" && ok || bad "인자 없음: 사용법 출력"
out="$(run_ops --help 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "--help: exit 0 (실제 $rc)"
grep -q 'add-token' <<<"$out" && grep -q 'backup' <<<"$out" && grep -q 'status' <<<"$out" && ok || bad "--help: 명령 목록"
out="$(run_ops nope 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 2 ] && ok || bad "알 수 없는 명령: exit 2 (실제 $rc)"

# ===========================================================================
# 1. status
# ===========================================================================
new_case
out="$(run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "status: 정상 종료 (실제 $rc)"
grep -q 'tokens: 2' <<<"$out" && ok || bad "status: 토큰 수 2"
grep -q -- '- pickle-dot: read,write,admin' <<<"$out" && ok || bad "status: pickle-dot 스코프"
grep -q -- '- code: read' <<<"$out" && ok || bad "status: code 스코프"
grep -q 'TUNNEL_TOKEN: set' <<<"$out" && ok || bad "status: TUNNEL_TOKEN set 표시"
grep -q 'BUS_AUTH_TOKEN: unset' <<<"$out" && ok || bad "status: BUS_AUTH_TOKEN unset 표시"
grep -q 'health: ok' <<<"$out" && ok || bad "status: health ok"
grep -q 'agent-bus' <<<"$out" && ok || bad "status: compose ps 출력"
# 해시는 출력하지 않는다
if grep -q 'aaaaaaaaaaaaaaaa' <<<"$out" || grep -q 'bbbbbbbbbbbbbbbb' <<<"$out"; then
  bad "status: 토큰 해시가 출력됐다"
else
  ok
fi
grep -q 'compose -f .*docker-compose.tunnel.yml ps' "$SHIM_DOCKER_LOG" && ok || bad "status: tunnel compose 우선"
grep -q 'healthz' "$SHIM_EXEC_LOG" && ok || bad "status: tunnel은 컨테이너 안 healthz 확인"
[ ! -s "$SHIM_CURL_LOG" ] && ok || bad "status: tunnel은 호스트 curl을 부르지 않는다"

# AGENT_BUS_HEALTH_URL을 주면 호스트 curl로 확인한다
new_case
out="$(AGENT_BUS_HEALTH_URL=https://bus.example.com/healthz run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "status(HEALTH_URL): exit 0 (실제 $rc)"
grep -q 'health: ok' <<<"$out" && ok || bad "status(HEALTH_URL): health ok"
grep -q 'https://bus.example.com/healthz' "$SHIM_CURL_LOG" && ok || bad "status(HEALTH_URL): curl 호출"

# dry-run: subprocess 미호출
new_case
out="$(run_ops --dry-run status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "status --dry-run: exit 0 (실제 $rc)"
grep -q '\[dry-run\]' <<<"$out" && ok || bad "status --dry-run: 계획 출력"
[ ! -s "$SHIM_DOCKER_LOG" ] && ok || bad "status --dry-run: docker 미호출"
[ ! -s "$SHIM_CURL_LOG" ] && ok || bad "status --dry-run: curl 미호출"
[ ! -s "$SHIM_EXEC_LOG" ] && ok || bad "status --dry-run: exec 미호출"

# .env 권한 644 → WARN
new_case
chmod 644 "$case_dir/.env"
out="$(run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "status(644): exit 0 (실제 $rc)"
grep -q 'WARN: .env 권한이 600이 아닙니다' <<<"$out" && ok || bad "status(644): 권한 경고"

# .env 없음 → exit 1
new_case
rm -f -- "$case_dir/.env"
out="$(run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "status(.env 없음): exit 1 (실제 $rc)"
grep -q '\.env 파일이 없습니다' <<<"$out" && ok || bad "status(.env 없음): 안내"

# BUS_TOKENS_JSON 깨짐 → exit 1
new_case
printf 'BUS_TOKENS_JSON={broken\n' >"$case_dir/.env"
chmod 600 "$case_dir/.env"
out="$(run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "status(JSON 깨짐): exit 1 (실제 $rc)"

# docker compose ps 실패 → exit 1
new_case
out="$(SHIM_PS_FAIL=1 run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "status(ps 실패): exit 1 (실제 $rc)"
grep -q '실패: docker compose ps' <<<"$out" && ok || bad "status(ps 실패): 안내"

# healthz 실패 → exit 1 (컨테이너 안 확인)
new_case
out="$(SHIM_HEALTH_FAIL=1 run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "status(health 실패): exit 1 (실제 $rc)"
grep -q 'health: 실패' <<<"$out" && ok || bad "status(health 실패): 안내"

# AGENT_BUS_HEALTH_URL curl 실패 → exit 1
new_case
out="$(SHIM_CURL_FAIL=1 AGENT_BUS_HEALTH_URL=https://bus.example.com/healthz run_ops status 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "status(HEALTH_URL 실패): exit 1 (실제 $rc)"
grep -q 'health: 실패' <<<"$out" && ok || bad "status(HEALTH_URL 실패): 안내"

# ===========================================================================
# 2. add-token
# ===========================================================================
# dry-run: 파일 불변, 토큰 미생성·미출력
new_case
cp -- "$case_dir/.env" "$tmp/before.env"
out="$(run_ops --dry-run add-token new-agent read,write 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "add-token --dry-run: exit 0 (실제 $rc)"
[ -z "$out" ] && ok || bad "add-token --dry-run: stdout에 토큰이 없다"
grep -q '\[dry-run\]' "$tmp/err" && grep -q 'new-agent' "$tmp/err" && ok || bad "add-token --dry-run: 계획 출력"
if grep -q 'token=' "$tmp/err"; then bad "add-token --dry-run: stderr에 token= 이 나왔다"; else ok; fi
cmp -s "$tmp/before.env" "$case_dir/.env" && ok || bad "add-token --dry-run: .env 불변"
[ "$(mode_of "$case_dir/.env")" = "600" ] && ok || bad "add-token --dry-run: mode 600 유지"
[ ! -s "$SHIM_DOCKER_LOG" ] && ok || bad "add-token --dry-run: docker 미호출"

# 실제 실행: 토큰은 stdout 한 줄로만, .env에는 sha256만
new_case
out="$(run_ops add-token new-agent read,write 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "add-token: exit 0 (실제 $rc)"
token="${out#token=}"
if [ "$out" = "token=$token" ] && [ -n "$token" ] && [ "$(printf '%s\n' "$out" | wc -l | tr -d ' ')" = "1" ]; then
  ok
else
  bad "add-token: stdout은 token=... 한 줄이어야 한다"
fi
[ "$(mode_of "$case_dir/.env")" = "600" ] && ok || bad "add-token: .env mode 600"
if python3 - "$case_dir/.env" "$token" <<'PY'
import hashlib, json, re, sys
env, token = sys.argv[1], sys.argv[2]
text = open(env, encoding="utf-8").read()
m = re.search(r"^BUS_TOKENS_JSON=(.*)$", text, re.M)
assert m, "BUS_TOKENS_JSON 줄이 없다"
d = json.loads(m.group(1))
assert set(d) == {"pickle-dot", "code", "new-agent"}, sorted(d)
assert d["pickle-dot"]["sha256"] == "a" * 64, "기존 엔트리 변경"
assert d["pickle-dot"]["scopes"] == ["read", "write", "admin"]
assert d["code"]["sha256"] == "b" * 64 and d["code"]["scopes"] == ["read"]
assert d["new-agent"]["sha256"] == hashlib.sha256(token.encode("utf-8")).hexdigest()
assert d["new-agent"]["scopes"] == ["read", "write"]
assert text.startswith("# agent-bus env (test fixture)\n")
assert "TUNNEL_TOKEN=placeholder-tunnel-token\n" in text
assert "DEPLOYED_COMMIT=abc123\n" in text
assert text.endswith("# trailing comment\n")
assert token not in text, "평문 토큰이 .env에 있다"
PY
then ok; else bad "add-token: .env 갱신 내용(해시·스코프·보존 줄)"; fi

# 평문 토큰 미노출 검증
[ "$(grep -o -F -- "$token" <<<"$out" | wc -l | tr -d ' ')" = "1" ] && ok || bad "add-token: stdout 토큰 노출 횟수 != 1"
if grep -R -F -- "$token" "$case_dir" >/dev/null 2>&1; then
  bad "add-token: 평문 토큰이 사례 폴더에 남았다"
else
  ok
fi
if grep -Fq -- "$token" "$tmp/err" "$SHIM_DOCKER_LOG" "$SHIM_CURL_LOG" "$SHIM_EXEC_LOG" 2>/dev/null; then
  bad "add-token: 평문 토큰이 stderr·대역 로그에 남았다"
else
  ok
fi
if ls -A "$case_dir" | grep -q '\.tmp$'; then bad "add-token: 임시 파일이 남았다"; else ok; fi
[ ! -s "$SHIM_DOCKER_LOG" ] && [ ! -s "$SHIM_CURL_LOG" ] && ok || bad "add-token: docker/curl 미호출"

# 같은 에이전트 재발급(회전): 엔트리 교체, 다른 엔트리 보존
out="$(run_ops add-token pickle-dot read 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "add-token 회전: exit 0 (실제 $rc)"
token2="${out#token=}"
if python3 - "$case_dir/.env" "$token2" "$token" <<'PY'
import hashlib, json, re, sys
env, token2, token1 = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(env, encoding="utf-8").read()
d = json.loads(re.search(r"^BUS_TOKENS_JSON=(.*)$", text, re.M).group(1))
assert set(d) == {"pickle-dot", "code", "new-agent"}, sorted(d)
assert d["pickle-dot"]["sha256"] == hashlib.sha256(token2.encode("utf-8")).hexdigest()
assert d["pickle-dot"]["sha256"] != hashlib.sha256(token1.encode("utf-8")).hexdigest()
assert d["pickle-dot"]["scopes"] == ["read"]
assert d["new-agent"]["sha256"] == hashlib.sha256(token1.encode("utf-8")).hexdigest()
PY
then ok; else bad "add-token 회전: 기존 엔트리 교체·다른 엔트리 보존"; fi
[ "$(mode_of "$case_dir/.env")" = "600" ] && ok || bad "add-token 회전: mode 600"

# 권한 644 파일도 갱신 뒤 600으로 맞춘다
new_case
chmod 644 "$case_dir/.env"
out="$(run_ops add-token extra read 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "add-token(644): exit 0 (실제 $rc)"
[ "$(mode_of "$case_dir/.env")" = "600" ] && ok || bad "add-token(644): mode 600으로 교정"

# BUS_TOKENS_JSON 줄이 없는 .env → 줄 추가, 나머지 보존
new_case
printf '# only tunnel\nTUNNEL_TOKEN=placeholder\n' >"$case_dir/.env"
chmod 600 "$case_dir/.env"
out="$(run_ops add-token fresh read,write,admin 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "add-token(줄 없음): exit 0 (실제 $rc)"
token3="${out#token=}"
if python3 - "$case_dir/.env" "$token3" <<'PY'
import hashlib, json, re, sys
env, token = sys.argv[1], sys.argv[2]
text = open(env, encoding="utf-8").read()
assert text.startswith("# only tunnel\nTUNNEL_TOKEN=placeholder\n"), repr(text)
d = json.loads(re.search(r"^BUS_TOKENS_JSON=(.*)$", text, re.M).group(1))
assert d == {"fresh": {"sha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
                       "scopes": ["read", "write", "admin"]}}, d
PY
then ok; else bad "add-token(줄 없음): BUS_TOKENS_JSON 추가"; fi
[ "$(mode_of "$case_dir/.env")" = "600" ] && ok || bad "add-token(줄 없음): mode 600"

# 잘못된 입력: 이름·스코프·인자 수 — 파일 불변
new_case
cp -- "$case_dir/.env" "$tmp/before.env"
for bad_case in "add-token" "add-token bad_name_ok" "add-token ok extra1 extra2"; do
  # shellcheck disable=SC2086
  run_ops $bad_case >"$tmp/out" 2>"$tmp/err"; rc=$?
  [ "$rc" -eq 2 ] && ok || bad "add-token 입력 오류($bad_case): exit 2 (실제 $rc)"
done
run_ops add-token "bad name" read >"$tmp/out" 2>"$tmp/err"; rc=$?
[ "$rc" -eq 2 ] && ok || bad "add-token 잘못된 이름(공백): exit 2 (실제 $rc)"
run_ops add-token ../escape read >"$tmp/out" 2>"$tmp/err"; rc=$?
[ "$rc" -eq 2 ] && ok || bad "add-token 잘못된 이름(경로): exit 2 (실제 $rc)"
run_ops add-token agent "read,root" >"$tmp/out" 2>"$tmp/err"; rc=$?
[ "$rc" -eq 2 ] && ok || bad "add-token 알 수 없는 스코프: exit 2 (실제 $rc)"
run_ops add-token agent "" >"$tmp/out" 2>"$tmp/err"; rc=$?
[ "$rc" -eq 2 ] && ok || bad "add-token 빈 스코프: exit 2 (실제 $rc)"
cmp -s "$tmp/before.env" "$case_dir/.env" && ok || bad "add-token 입력 오류: .env 불변"

# 기존 JSON이 깨져 있으면 exit 1, 파일 불변
new_case
printf 'BUS_TOKENS_JSON={broken\n' >"$case_dir/.env"
chmod 600 "$case_dir/.env"
cp -- "$case_dir/.env" "$tmp/before.env"
out="$(run_ops add-token agent read 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "add-token(JSON 깨짐): exit 1 (실제 $rc)"
[ -z "$out" ] && ok || bad "add-token(JSON 깨짐): 토큰 미출력"
cmp -s "$tmp/before.env" "$case_dir/.env" && ok || bad "add-token(JSON 깨짐): .env 불변"

# .env 없음 → exit 1
new_case
rm -f -- "$case_dir/.env"
out="$(run_ops add-token agent read 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "add-token(.env 없음): exit 1 (실제 $rc)"

# ===========================================================================
# 3. backup
# ===========================================================================
new_case
dest="$case_dir/backups-custom"
out="$(run_ops backup "$dest" 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "backup: exit 0 (실제 $rc)"
files=()
for f in "$dest"/bus-backup-*.sqlite3; do [ -f "$f" ] && files+=("$f"); done
[ "${#files[@]}" -eq 1 ] && ok || bad "backup: 파일 1개 생성 (실제 ${#files[@]})"
bfile="${files[0]:-}"
if [ -n "$bfile" ]; then
  [ "$(mode_of "$bfile")" = "600" ] && ok || bad "backup: 파일 mode 600"
  if python3 - "$bfile" <<'PY'
import sqlite3, sys
p = sys.argv[1]
with open(p, "rb") as fh:
    assert fh.read(16) == b"SQLite format 3\x00", "SQLite 헤더 아님"
con = sqlite3.connect(p)
assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
assert con.execute("select count(*) from threads").fetchone()[0] == 2
assert con.execute("select count(*) from messages").fetchone()[0] == 3
con.close()
PY
  then ok; else bad "backup: 백업 파일 무결성·카운트"; fi
fi
grep -q 'integrity=ok threads=2 messages=3' <<<"$out" && ok || bad "backup: 검사 결과 출력"
grep -q '^backup: ' <<<"$out" && ok || bad "backup: 저장 경로 출력"
grep -q 'compose -f .*docker-compose.tunnel.yml exec -T agent-bus python3 -c ' "$SHIM_DOCKER_LOG" && ok || bad "backup: exec 스냅샷 호출"
grep -q 'compose -f .*docker-compose.tunnel.yml cp agent-bus:/data/bus-backup.sqlite3 ' "$SHIM_DOCKER_LOG" && ok || bad "backup: cp 호출"
grep -q 'rm -f /data/bus-backup.sqlite3' "$SHIM_DOCKER_LOG" && ok || bad "backup: 컨테이너 임시 파일 정리"
[ ! -f "$SHIM_CONTAINER_BACKUP" ] && ok || bad "backup: 컨테이너 임시 파일이 남았다"

# dry-run: DEST_DIR 미생성, docker 미호출
new_case
dest="$case_dir/backups-dry"
out="$(run_ops --dry-run backup "$dest" 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "backup --dry-run: exit 0 (실제 $rc)"
grep -q '\[dry-run\]' <<<"$out" && ok || bad "backup --dry-run: 계획 출력"
grep -q 'cp agent-bus:/data/bus-backup.sqlite3' <<<"$out" && ok || bad "backup --dry-run: cp 계획 출력"
[ ! -d "$dest" ] && ok || bad "backup --dry-run: DEST_DIR를 만들지 않는다"
[ ! -s "$SHIM_DOCKER_LOG" ] && ok || bad "backup --dry-run: docker 미호출"

# 기본 DEST_DIR: $AGENT_BUS_DIR/backups
new_case
out="$(run_ops backup 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "backup(기본 DEST): exit 0 (실제 $rc)"
found=0
for f in "$case_dir/backups"/bus-backup-*.sqlite3; do [ -f "$f" ] && found=1; done
[ "$found" = "1" ] && ok || bad "backup(기본 DEST): \$AGENT_BUS_DIR/backups 사용"

# compose 파일 자동 선택: tunnel 파일이 없으면 docker-compose.yml
new_case
rm -f -- "$case_dir/docker-compose.tunnel.yml"
out="$(run_ops backup "$case_dir/b2" 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 0 ] && ok || bad "backup(caddy compose): exit 0 (실제 $rc)"
grep -q 'compose -f .*docker-compose.yml exec' "$SHIM_DOCKER_LOG" && ok || bad "backup(caddy compose): docker-compose.yml 선택"

# exec 실패 → exit 1, 백업 파일 없음
new_case
dest="$case_dir/backups-fail"
out="$(SHIM_EXEC_FAIL=1 run_ops backup "$dest" 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "backup(exec 실패): exit 1 (실제 $rc)"
found=0
for f in "$dest"/bus-backup-*.sqlite3; do [ -f "$f" ] && found=1; done
[ "$found" = "0" ] && ok || bad "backup(exec 실패): 백업 파일이 생기면 안 된다"

# cp 실패 → exit 1, 컨테이너 임시 파일 정리 시도
new_case
dest="$case_dir/backups-cpfail"
out="$(SHIM_CP_FAIL=1 run_ops backup "$dest" 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "backup(cp 실패): exit 1 (실제 $rc)"
grep -q 'rm -f /data/bus-backup.sqlite3' "$SHIM_DOCKER_LOG" && ok || bad "backup(cp 실패): 정리 시도"

# 손상된 스냅샷 → exit 1, 손상 사본 삭제
new_case
dest="$case_dir/backups-bad"
out="$(SHIM_BAD_BACKUP=1 run_ops backup "$dest" 2>"$tmp/err")"; rc=$?
[ "$rc" -eq 1 ] && ok || bad "backup(손상): exit 1 (실제 $rc)"
grep -q '무결성 검사에 실패' "$tmp/err" && ok || bad "backup(손상): 실패 안내"
found=0
for f in "$dest"/bus-backup-*.sqlite3; do [ -f "$f" ] && found=1; done
[ "$found" = "0" ] && ok || bad "backup(손상): 손상 사본이 남았다"

printf '\n통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
