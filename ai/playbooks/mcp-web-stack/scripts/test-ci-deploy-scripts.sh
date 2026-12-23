#!/usr/bin/env bash
# ai/playbooks/mcp-web-stack/scripts 의 CI 배포 스크립트를 가짜 ssh·ssh-keyscan 으로 검증한다.
# 사용: bash test-ci-deploy-scripts.sh   종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패
set -uo pipefail

dir="$(cd -- "$(dirname -- "$0")" && pwd)"
guard="$dir/check-gcp-gateway-ssh-secrets.sh"
deploy="$dir/deploy-gcp-gateway.sh"
remote="$dir/remote-bootstrap.sh"
tmp="$(mktemp -d)" || { echo "준비 실패: 임시 폴더" >&2; exit 2; }
trap 'rm -rf -- "$tmp"' EXIT

pass=0
fail=0
ok() { pass=$((pass + 1)); }
bad() { fail=$((fail + 1)); printf '실패: %s\n' "$1"; }

for f in "$guard" "$deploy" "$remote"; do
  bash -n "$f" && ok || bad "문법: $f"
done

# --- check-gcp-gateway-ssh-secrets.sh ---
run_guard() {
  env -u GCP_GATEWAY_SSH_HOST -u GCP_GATEWAY_SSH_USER -u GCP_GATEWAY_SSH_PRIVATE_KEY \
      -u GCP_GATEWAY_SSH_PORT "$@" \
      bash "$guard" >"$tmp/out" 2>"$tmp/err"
}
: >"$tmp/summary"
: >"$tmp/output"
run_guard GITHUB_STEP_SUMMARY="$tmp/summary" GITHUB_OUTPUT="$tmp/output"
[ $? -eq 1 ] && ok || bad "guard: 누락 시 exit 1"
grep -q 'GCP_GATEWAY_SSH_HOST' "$tmp/summary" && ok || bad "guard: summary 에 누락 이름"
grep -q '::notice title=GCP SSH Secrets 미설정::' "$tmp/out" && ok || bad "guard: notice 출력"

: >"$tmp/summary"; : >"$tmp/output"
run_guard GITHUB_STEP_SUMMARY="$tmp/summary" GITHUB_OUTPUT="$tmp/output" \
  GCP_GATEWAY_SSH_HOST=h GCP_GATEWAY_SSH_USER=u GCP_GATEWAY_SSH_PRIVATE_KEY=k
[ $? -eq 0 ] && ok || bad "guard: 필수 채움 시 exit 0"
grep -qx 'ssh_port=22' "$tmp/output" && ok || bad "guard: 기본 포트 22"

: >"$tmp/output"
run_guard GITHUB_STEP_SUMMARY="$tmp/summary" GITHUB_OUTPUT="$tmp/output" \
  GCP_GATEWAY_SSH_HOST=h GCP_GATEWAY_SSH_USER=u GCP_GATEWAY_SSH_PRIVATE_KEY=k GCP_GATEWAY_SSH_PORT=2222
grep -qx 'ssh_port=2222' "$tmp/output" && ok || bad "guard: 포트 2222 전달"

run_guard GITHUB_STEP_SUMMARY="$tmp/summary" GITHUB_OUTPUT="$tmp/output" \
  GCP_GATEWAY_SSH_HOST=h GCP_GATEWAY_SSH_USER=u GCP_GATEWAY_SSH_PRIVATE_KEY=k GCP_GATEWAY_SSH_PORT=abc
[ $? -eq 1 ] && ok || bad "guard: 숫자 아닌 포트 거부"
run_guard GITHUB_STEP_SUMMARY="$tmp/summary" GITHUB_OUTPUT="$tmp/output" \
  GCP_GATEWAY_SSH_HOST=h GCP_GATEWAY_SSH_USER=u GCP_GATEWAY_SSH_PRIVATE_KEY=k GCP_GATEWAY_SSH_PORT=70000
[ $? -eq 1 ] && ok || bad "guard: 범위 밖 포트 거부"

# --- remote-bootstrap.sh ---
env -u REPO_TOKEN -u REPO_SLUG bash "$remote" </dev/null >"$tmp/out" 2>"$tmp/err"
[ $? -eq 1 ] && grep -q 'REPO_TOKEN was not passed' "$tmp/err" && ok || bad "remote: REPO_TOKEN 없으면 exit 1"

# --- deploy-gcp-gateway.sh (가짜 ssh / ssh-keyscan) ---
shim="$tmp/shim"
mkdir -p "$shim"
cat >"$shim/ssh" <<'EOF_SHIM'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$SHIM_ARGV"
i_path=""
prev=""
for a in "$@"; do [ "$prev" = "-i" ] && i_path="$a"; prev="$a"; done
if [ -n "$i_path" ] && command -v stat >/dev/null 2>&1 && stat -c '%a' "$i_path" >/dev/null 2>&1; then
  stat -c '%a' "$i_path" > "$SHIM_KEYMODE"
fi
cat > "$SHIM_STDIN"
EOF_SHIM
cat >"$shim/ssh-keyscan" <<'EOF_SHIM'
#!/usr/bin/env bash
: > "$SHIM_KEYSCAN_CALLED"
printf 'gw.example.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDummyHostKey\n'
EOF_SHIM
chmod +x "$shim/ssh" "$shim/ssh-keyscan"

run_deploy() {
  SHIM_ARGV="$tmp/argv" SHIM_STDIN="$tmp/stdin" SHIM_KEYMODE="$tmp/keymode" \
    SHIM_KEYSCAN_CALLED="$tmp/keyscan_called" TMPDIR="$tmp/work" \
    PATH="$shim:$PATH" "$@"
}
mkdir -p "$tmp/work"
: >"$tmp/work/keep"
run_deploy env -u GCP_GATEWAY_SSH_KNOWN_HOSTS GCP_GATEWAY_SSH_HOST=gw.example.com \
  GCP_GATEWAY_SSH_USER=deploy GCP_GATEWAY_SSH_PRIVATE_KEY=dummy-key \
  GCP_GATEWAY_SSH_PORT=2222 GCP_GATEWAY_REPO_TOKEN=tok-123 \
  REPO_SLUG=ooMia/mcp-web-stack WITH_CRAWL4AI=true bash "$deploy" >"$tmp/out" 2>"$tmp/err"
[ $? -eq 0 ] && ok || { bad "deploy: 정상 실행"; sed 's/^/  | /' "$tmp/err"; }
[ "$(head -n 1 "$tmp/stdin")" = "tok-123" ] && ok || bad "deploy: 토큰은 stdin 첫 줄"
grep -q "export REPO_SLUG='ooMia/mcp-web-stack'" "$tmp/stdin" && ok || bad "deploy: REPO_SLUG export"
grep -q "export WITH_CRAWL4AI='true'" "$tmp/stdin" && ok || bad "deploy: WITH_CRAWL4AI export"
grep -q 'HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai' "$tmp/stdin" && ok || bad "deploy: remote 스크립트 포함"
grep -qx -- 'StrictHostKeyChecking=yes' "$tmp/argv" && ok || bad "deploy: StrictHostKeyChecking=yes"
grep -q 'tok-123' "$tmp/argv" && bad "deploy: 토큰이 argv 에 나왔다" || ok
[ -e "$tmp/keyscan_called" ] && ok || bad "deploy: known_hosts 없으면 ssh-keyscan"
if [ -s "$tmp/keymode" ]; then
  [ "$(cat "$tmp/keymode")" = "600" ] && ok || bad "deploy: 개인키 600 아니면 실패"
fi
left=""
for p in "$tmp/work"/* "$tmp/work"/.[!.]*; do
  [ -e "$p" ] || continue
  [ "$p" = "$tmp/work/keep" ] && continue
  left="$left $(basename -- "$p")"
done
[ -z "$left" ] && ok || bad "deploy: 임시 키·known_hosts 정리 안 됨 ($left)"

rm -f "$tmp/keyscan_called"; : >"$tmp/argv"
run_deploy env -u GCP_GATEWAY_SSH_KNOWN_HOSTS GCP_GATEWAY_SSH_HOST=gw.example.com GCP_GATEWAY_SSH_USER=deploy \
  GCP_GATEWAY_SSH_PRIVATE_KEY=dummy-key \
  GCP_GATEWAY_SSH_KNOWN_HOSTS="gw.example.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDummyHostKey" \
  REPO_SLUG=ooMia/mcp-web-stack bash "$deploy" >"$tmp/out" 2>"$tmp/err"
[ $? -eq 0 ] && ok || bad "deploy: known_hosts 고정 시 정상"
[ -e "$tmp/keyscan_called" ] && bad "deploy: known_hosts 있으면 ssh-keyscan 생략" || ok
grep -q "export WITH_CRAWL4AI='false'" "$tmp/stdin" && ok || bad "deploy: 기본 WITH_CRAWL4AI=false"

cat >"$shim/ssh-keyscan" <<'EOF_SHIM'
#!/usr/bin/env bash
exit 1
EOF_SHIM
chmod +x "$shim/ssh-keyscan"
run_deploy env -u GCP_GATEWAY_SSH_KNOWN_HOSTS GCP_GATEWAY_SSH_HOST=gw.example.com \
  GCP_GATEWAY_SSH_USER=deploy GCP_GATEWAY_SSH_PRIVATE_KEY=dummy-key \
  REPO_SLUG=ooMia/mcp-web-stack bash "$deploy" >"$tmp/out" 2>"$tmp/err"
[ $? -eq 1 ] && grep -q 'SSH 호스트 키 확인 실패' "$tmp/out" && ok || bad "deploy: keyscan 실패 시 exit 1"

run_deploy env -u GCP_GATEWAY_SSH_KNOWN_HOSTS GCP_GATEWAY_SSH_HOST=gw.example.com \
  GCP_GATEWAY_SSH_USER=deploy GCP_GATEWAY_SSH_PRIVATE_KEY=dummy-key \
  REPO_SLUG='bad;rm -rf /' bash "$deploy" >"$tmp/out" 2>"$tmp/err"
[ $? -eq 2 ] && ok || bad "deploy: REPO_SLUG 형식 오류 거부"

printf '\n통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
