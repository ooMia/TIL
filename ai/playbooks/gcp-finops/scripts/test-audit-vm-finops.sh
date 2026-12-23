#!/usr/bin/env bash
# test-audit-vm-finops.sh — audit-vm-finops.sh를 고정 fixture(가짜 PATH)로 검증한다.
# 실제 호스트·Docker·디스크를 건드리지 않는다.
# 사용: bash ai/playbooks/gcp-finops/scripts/test-audit-vm-finops.sh
# 종료 코드: 0 모두 통과, 1 실패
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
target="$here/audit-vm-finops.sh"
tmp="$(mktemp -d)"
cleanup() { rm -rf -- "$tmp"; }
trap cleanup EXIT

pass=0
fail=0
ok() { pass=$((pass + 1)); printf 'OK %s\n' "$1"; }
ng() { fail=$((fail + 1)); printf 'FAIL %s\n' "$1"; }

mock="$tmp/mockbin"
mkdir -p "$mock"

cat >"$mock/hostname" <<'EOF'
#!/usr/bin/env bash
printf 'mock-host\n'
EOF
cat >"$mock/date" <<'EOF'
#!/usr/bin/env bash
printf '2026-12-22T07:30:00Z\n'
EOF
cat >"$mock/df" <<'EOF'
#!/usr/bin/env bash
for arg in "$@"; do
  [ "$arg" = "/definitely/no/such/path" ] && exit 1
done
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n'
printf '/dev/sda1 31457280 24117248 5872024 81%% /\n'
EOF
cat >"$mock/free" <<'EOF'
#!/usr/bin/env bash
printf '               total        used        free      shared  buff/cache   available\n'
printf 'Mem:            1948         972         617           0         546         998\n'
printf 'Swap:           4095         716        3379\n'
EOF
cat >"$mock/ps" <<'EOF'
#!/usr/bin/env bash
printf '    1 systemd 0::/init.scope\n'
printf '  101 bash -\n'
# 컨테이너 안 프로세스도 호스트 ps에 보인다. 중복으로 세지 않는지 확인한다.
printf '  201 cloudflared     0::/system.slice/docker-0123abcd.scope\n'
EOF
cat >"$mock/docker" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
  info) exit 0 ;;
  system)
    printf 'Images|8|16.62GB|5.654kB (0%%)\n'
    printf 'Containers|8|8.307MB|0B (0%%)\n'
    printf 'Local Volumes|2|3.353MB|0B (0%%)\n'
    printf 'Build Cache|0|0B|0B\n'
    ;;
  ps)
    printf 'canvas-core-mcp|Up 4 minutes (healthy)|canvas-core-mcp:latest\n'
    printf 'cloudflared-named|Up 6 minutes|cloudflare/cloudflared:latest\n'
    printf 'mcp-web-stack-caddy-1|Up 21 minutes (healthy)|caddy:2\n'
    printf 'mcp-web-stack-cloudflared-1|Up 1 hour|cloudflare/cloudflared:latest\n'
    ;;
  stats)
    printf 'canvas-core-mcp|131.9MiB / 1.925GiB|0.03%%\n'
    printf 'cloudflared-named|21.96MiB / 128MiB|0.34%%\n'
    printf 'mcp-web-stack-caddy-1|22.24MiB / 1.925GiB|0.00%%\n'
    printf 'mcp-web-stack-cloudflared-1|23.3MiB / 1.925GiB|0.09%%\n'
    ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$mock/hostname" "$mock/date" "$mock/df" "$mock/free" "$mock/ps" "$mock/docker"

# 1) --help
if bash "$target" --help | grep -q -- '--strict'; then ok "--help"; else ng "--help"; fi

# 2) 알 수 없는 옵션은 2
set +e
PATH="$mock:$PATH" bash "$target" --no-such-option >/dev/null 2>&1
rc=$?
set -e
if [ "$rc" -eq 2 ]; then ok "알 수 없는 옵션 종료 코드 2"; else ng "알 수 없는 옵션 종료 코드 $rc"; fi

# 3) JSON 기본 실행
PATH="$mock:$PATH" bash "$target" --json >"$tmp/out.json" 2>"$tmp/err"
if python3 - "$tmp/out.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["schema"] == "gcp-finops-vm-audit/v1"
assert d["read_only"] is True
assert d["disk"]["use_pct"] == 81
assert d["memory"]["total_mib"] == 1948
assert d["swap"]["used_pct"] == 17
assert d["docker"]["available"] is True
assert len(d["docker"]["containers"]) == 4
assert d["docker"]["containers"][0]["mem_usage"] == "131.9MiB / 1.925GiB"
assert any(x["type"] == "Build Cache" and x["total_count"] == 0 for x in d["docker"]["system_df"])
assert d["cloudflared"]["duplicate"] is True
assert d["cloudflared"]["count"] == 2
assert d["warning_count"] >= 2
PY
then ok "JSON 필드·값 일치"; else ng "JSON 필드·값"; fi

# 4) --strict는 경고가 있으면 1
set +e
PATH="$mock:$PATH" bash "$target" --json --strict >/dev/null 2>&1
rc=$?
set -e
if [ "$rc" -eq 1 ]; then ok "--strict 종료 코드 1"; else ng "--strict 종료 코드 $rc"; fi

# 5) 텍스트 출력
PATH="$mock:$PATH" bash "$target" --text >"$tmp/out.txt" 2>"$tmp/err"
if grep -q '^\[disk\] path=/ .*use=81%' "$tmp/out.txt" \
  && grep -q '^\[docker\] available=true' "$tmp/out.txt" \
  && grep -q 'cloudflared-named: status=Up 6 minutes' "$tmp/out.txt" \
  && grep -q '^\[cloudflared\] containers=2 host_processes=0 total=2 duplicate=true' "$tmp/out.txt" \
  && grep -q 'cloudflared 중복 후보' "$tmp/out.txt"; then ok "텍스트 출력"; else ng "텍스트 출력"; fi

# 6) Docker가 없는 환경에서도 디스크·메모리는 점검한다
mock2="$tmp/mockbin2"
mkdir -p "$mock2"
cp "$mock/hostname" "$mock/date" "$mock/df" "$mock/free" "$mock/ps" "$mock2/"
for c in awk sed tr bash; do ln -s "$(command -v "$c")" "$mock2/$c"; done
bash_bin="$(command -v bash)"
PATH="$mock2" "$bash_bin" "$target" --json >"$tmp/out2.json" 2>"$tmp/err2"
if python3 - "$tmp/out2.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["disk"]["use_pct"] == 81
assert d["docker"]["available"] is False
assert d["cloudflared"]["duplicate"] is False
PY
then ok "Docker 없음 처리"; else ng "Docker 없음 처리"; fi

# 7) 디스크 경로 오류는 2
set +e
PATH="$mock:$PATH" bash "$target" --disk-path /definitely/no/such/path >/dev/null 2>&1
rc=$?
set -e
if [ "$rc" -eq 2 ]; then ok "디스크 경로 오류 종료 코드 2"; else ng "디스크 경로 오류 종료 코드 $rc"; fi

# 8) docker stats 실패는 경고로 기록한다
mock3="$tmp/mockbin3"
mkdir -p "$mock3"
cp "$mock/hostname" "$mock/date" "$mock/df" "$mock/free" "$mock/ps" "$mock/docker" "$mock3/"
sed -i 's/^    printf .*MiB \/.*$/    exit 1/' "$mock3/docker"
set +e
PATH="$mock3:$PATH" bash "$target" --json --strict >"$tmp/out3.json" 2>"$tmp/err3"
rc=$?
set -e
if [ "$rc" -eq 1 ] && python3 - "$tmp/out3.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert "docker stats 실패" in d["docker"]["error"]
assert any("docker stats" in w for w in d["warnings"])
assert all(c["mem_usage"] == "" for c in d["docker"]["containers"])
PY
then ok "docker stats 실패 처리"; else ng "docker stats 실패 처리"; fi

# 9) 이름에 cloudflared가 없는 컨테이너도 이미지로 찾고, 호스트 ps의 컨테이너 프로세스는 이중 집계하지 않는다
mock4="$tmp/mockbin4"
mkdir -p "$mock4"
cp "$mock/hostname" "$mock/date" "$mock/df" "$mock/free" "$mock/ps" "$mock/docker" "$mock4/"
sed -i '/cloudflared-named|Up/d; /mcp-web-stack-cloudflared-1|Up/d; /cloudflared-named|/d; /mcp-web-stack-cloudflared-1|/d' "$mock4/docker"
sed -i "/^  ps)/a\    printf 'tunnel|Up 2 minutes|cloudflare/cloudflared:latest\\n'" "$mock4/docker"
PATH="$mock4:$PATH" bash "$target" --json >"$tmp/out4.json" 2>"$tmp/err4"
if python3 - "$tmp/out4.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["cloudflared"]["container_names"] == ["tunnel"], d["cloudflared"]
assert d["cloudflared"]["host_processes"] == [], d["cloudflared"]
assert d["cloudflared"]["count"] == 1, d["cloudflared"]
assert d["cloudflared"]["duplicate"] is False, d["cloudflared"]
PY
then ok "cloudflared 단일 컨테이너·프로세스 중복 집계 방지"; else ng "cloudflared 단일 컨테이너·프로세스 중복 집계 방지"; fi

# 10) docker ps 실패 시에는 컨테이너 프로세스를 호스트 ps에서 걸러내지 않는다
mock5="$tmp/mockbin5"
mkdir -p "$mock5"
cp "$mock/hostname" "$mock/date" "$mock/df" "$mock/free" "$mock/ps" "$mock/docker" "$mock5/"
sed -i '/^  ps)/,/;;/ s/^    printf .*$/    exit 1/' "$mock5/docker"
PATH="$mock5:$PATH" bash "$target" --json >"$tmp/out5.json" 2>"$tmp/err5"
if python3 - "$tmp/out5.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["docker"]["available"] is True
assert len(d["docker"]["containers"]) == 0
assert "docker ps 실패" in d["docker"]["error"]
assert any("docker ps" in w for w in d["warnings"])
assert d["cloudflared"]["host_processes"] == ["201:cloudflared"], d["cloudflared"]
assert d["cloudflared"]["count"] == 1, d["cloudflared"]
PY
then ok "docker ps 실패 시 호스트 프로세스 유지"; else ng "docker ps 실패 시 호스트 프로세스 유지"; fi

printf '\n통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
