#!/usr/bin/env bash
# test_claude.sh: ../adapters/claude.sh 의 단위 시험 (파일 1:1 대응). relay.sh 를 --dry-run 으로 불러
# 요청 모양만 본다. 네트워크는 쓰지 않는다. jq 가 필요하다.
# 사용: test_claude.sh              모든 케이스
#       test_claude.sh --list       케이스 이름 목록
#       test_claude.sh <케이스>...  고른 케이스만
# 종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패·모르는 케이스
set -uo pipefail

relay="$(cd "$(dirname "$0")/.." && pwd)/relay.sh"
setup_fail() { printf '준비 실패: %s\n' "$1" >&2; exit 2; }
command -v jq >/dev/null 2>&1 || setup_fail "jq 가 없다"

# ============================================================ fixture
tmp="$(mktemp -d)" && [ -n "$tmp" ] && [ -d "$tmp" ] || setup_fail "임시 폴더"
trap '[ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"' EXIT
fx_event() { # fx_event <이름> <작성자 login>
  jq -n --arg u "$2" '{action: "created",
    issue: {number: 7, html_url: "https://github.com/o/r/issues/7"},
    comment: {author_association: "OWNER", body: "x", html_url: "https://github.com/o/r/issues/7#issuecomment-1",
              user: {login: $u}, performed_via_github_app: null}}' >"$tmp/$1.json" || setup_fail "이벤트 $1"
}
fx_event plain someone
fx_event quirky "$(printf 'a"b\\c\nd\001')"
FIRE_URL="https://api.anthropic.com/v1/claude_code/routines/trig_01TESTTESTTESTTESTTESTTE/fire"
SUMMARY='issue_comment.created thread=https://github.com/o/r/issues/7 comment=https://github.com/o/r/issues/7#issuecomment-1 by=someone'

# ============================================================ given / when / then
failed=0
fail() { failed=1; printf '    - %s\n' "$1"; }
when_dry_run() { # when_dry_run <이벤트> <주소>
  CLAUDE_ROUTINE_FIRE_URL="$2" CLAUDE_ROUTINE_TOKEN=secret-token bash "$relay" send --event "$tmp/$1.json" --event-name issue_comment \
    --adapter claude --dry-run >"$tmp/out" 2>"$tmp/err"; rc=$?
}
when_default() { # when_default <이벤트> <주소>: --live·--dry-run 없이 실행(기본 드라이런)
  CLAUDE_ROUTINE_FIRE_URL="$2" CLAUDE_ROUTINE_TOKEN=secret-token bash "$relay" send --event "$tmp/$1.json" --event-name issue_comment \
    --adapter claude >"$tmp/out" 2>"$tmp/err"; rc=$?
}
then_exit() { [ "$rc" -eq "$1" ] || { fail "종료 코드 $rc, 기대 $1"; sed 's/^/      | /' "$tmp/err"; }; }
then_no_token() { ! grep -q 'secret-token' "$tmp/out" || fail "토큰이 출력에 보인다"; }

# ============================================================ cases
case_claude_rejects_non_fire_url() {
  when_dry_run plain https://api.anthropic.com/v1/messages
  then_exit 3
}
case_claude_rejects_other_host() {
  when_dry_run plain https://evil.example/v1/claude_code/routines/trig_x/fire
  then_exit 3
}
case_claude_request_shape() {
  when_dry_run plain "$FIRE_URL"
  then_exit 0; then_no_token
  printf '%s\n' "이벤트: $SUMMARY" "POST $FIRE_URL" 'Authorization: Bearer ***' \
    'anthropic-beta: experimental-cc-routine-2026-04-01' 'anthropic-version: 2023-06-01' 'Content-Type: application/json' '' \
    "{\"text\": \"$SUMMARY\"}" | cmp -s - "$tmp/out" || { fail "요청 모양이 /fire 문서 형식과 다르다"; sed 's/^/      | /' "$tmp/out"; }
}
case_claude_json_escaping() {
  when_dry_run quirky "$FIRE_URL"
  then_exit 0; then_no_token
  tail -1 "$tmp/out" | jq -e '.text | endswith("by=a\"b\\c\nd")' >/dev/null || fail "본문 JSON 이스케이프"
}
case_claude_default_without_flag_is_dry_run() {
  when_default plain "$FIRE_URL"
  then_exit 0; then_no_token
  printf '%s\n' "이벤트: $SUMMARY" "POST $FIRE_URL" 'Authorization: Bearer ***' \
    'anthropic-beta: experimental-cc-routine-2026-04-01' 'anthropic-version: 2023-06-01' 'Content-Type: application/json' '' \
    "{\"text\": \"$SUMMARY\"}" | cmp -s - "$tmp/out" || { fail "기본 드라이런 요청 모양이 다르다"; sed 's/^/      | /' "$tmp/out"; }
}

case_claude_not_ready_without_secrets() {
  env -u CLAUDE_ROUTINE_FIRE_URL -u CLAUDE_ROUTINE_TOKEN bash "$relay" send --event "$tmp/plain.json" --event-name issue_comment \
    --adapter claude >"$tmp/out" 2>"$tmp/err"; rc=$?
  then_exit 0; grep -qF '설정이 없어 보내지 않음' "$tmp/out" || fail "시크릿 없이 보내지 않음이 아니다"
}
case_claude_app_posts_are_skipped() {
  jq '.comment.performed_via_github_app = {slug: "claude"}' "$tmp/plain.json" >"$tmp/by_app.json"
  bash "$relay" check --event "$tmp/by_app.json" --event-name issue_comment --adapter claude >"$tmp/out" 2>"$tmp/err"; rc=$?
  then_exit 0; [ "$(cat "$tmp/out")" = "send=false" ] || fail "Claude 앱 글을 거르지 않았다"
}

# ============================================================ 실행기
all_cases() { declare -F | awk '{print $3}' | grep '^case_'; }
if [ "${1:-}" = "--list" ]; then all_cases; exit 0; fi
if [ $# -gt 0 ]; then
  for c in "$@"; do declare -F "$c" >/dev/null || { printf '모르는 케이스: %s (--list 참고)\n' "$c" >&2; exit 2; }; done
  cases="$*"
else
  cases="$(all_cases)"
fi
pass=0; nfail=0
for c in $cases; do
  failed=0
  "$c"
  if [ "$failed" -eq 0 ]; then pass=$((pass + 1)); else nfail=$((nfail + 1)); printf '실패: %s\n' "$c"; fi
done
printf '\n통과 %d, 실패 %d\n' "$pass" "$nfail"
[ "$nfail" -eq 0 ]
