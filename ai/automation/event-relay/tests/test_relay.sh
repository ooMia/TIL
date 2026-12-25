#!/usr/bin/env bash
# test_relay.sh: ../relay.sh 의 단위 시험 (파일 1:1 대응). 네트워크는 쓰지 않는다(가짜 curl). jq 가 필요하다.
# 사용: test_relay.sh              모든 케이스
#       test_relay.sh --list       케이스 이름 목록
#       test_relay.sh <케이스>...  고른 케이스만
# 종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패·모르는 케이스
# 구성: (1) fixture 를 맨 위에서 모두 만들고 (2) 케이스마다 given-when-then 으로 독립 실행한다.
set -uo pipefail

relay="$(cd "$(dirname "$0")/.." && pwd)/relay.sh"
setup_fail() { printf '준비 실패: %s\n' "$1" >&2; exit 2; }
command -v jq >/dev/null 2>&1 || setup_fail "jq 가 없다"

# ============================================================ fixture
tmp="$(mktemp -d)" && [ -n "$tmp" ] && [ -d "$tmp" ] || setup_fail "임시 폴더"
trap '[ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"' EXIT

# 이벤트: fx_event <이름> <작성자 연관> <작성 앱 slug 또는 빈값> <본문>
fx_event() {
  jq -n --arg a "$2" --arg app "$3" --arg b "$4" '{
    action: "created",
    issue: {number: 7, html_url: "https://github.com/o/r/issues/7"},
    comment: {author_association: $a, body: $b, html_url: "https://github.com/o/r/issues/7#issuecomment-1",
              user: {login: "someone"},
              performed_via_github_app: (if $app == "" then null else {slug: $app} end)}}' >"$tmp/$1.json" \
    || setup_fail "이벤트 $1"
}
fx_event member   OWNER "" "사람 글"
fx_event outsider NONE  "" "밖의 글"
fx_event by_app   OWNER app-x "앱이 쓴 글"
fx_event self     OWNER "" "$(printf '\n  agent: agent-a\n본문')"
fx_event other    OWNER "" "$(printf 'agent: agent-b\n본문')"
fx_event big_self OWNER "" "$(printf 'agent: agent-a\n'; head -c 120000 /dev/zero | tr '\0' x)"
fx_event quirky   OWNER "" "x"
jq '.comment.user.login = "a\"b\\c\nd\u0001"' "$tmp/quirky.json" >"$tmp/quirky.tmp" && mv "$tmp/quirky.tmp" "$tmp/quirky.json" \
  || setup_fail "이스케이프 이벤트"
SUMMARY='issue_comment.created thread=https://github.com/o/r/issues/7 comment=https://github.com/o/r/issues/7#issuecomment-1 by=someone'

# 어댑터 (모두 가짜 수신기):
#   agent-a: 도우미 relay_post 로 HTTP 전송, 설정 MOCK_URL·MOCK_TOKEN, 앱 slug app-x
#   agent-b: agent-a 와 같고 앱 slug 없음
#   strict:  agent-a + adapter_classify(202 만 성공, 503 재시도, 그 밖 거절)
#   local:   HTTP 없이 자기 방법(파일 쓰기)으로 보냄. 코어가 전송 방식을 모른다는 것을 확인한다
#   partial: adapter_send 빠짐
mkdir -p "$tmp/adapters" || setup_fail "어댑터 폴더"
cat >"$tmp/adapters/agent-a.sh" <<'AD' || setup_fail "agent-a 어댑터"
adapter_app=app-x
adapter_ready() { [ -n "${MOCK_URL:-}" ] && [ -n "${MOCK_TOKEN:-}" ]; }
mock_headers() { printf 'X-Token: %s\nContent-Type: application/json\n' "$1"; }
adapter_send() {
  case "${MOCK_URL:-}" in https://relay.example/in/*) ;; *) die "설정 오류: MOCK_URL 형식" ;; esac
  relay_post "$MOCK_URL" "${MOCK_TOKEN:-}" mock_headers "{\"message\": \"$(relay_json_string "$1")\"}"
}
AD
sed '/^adapter_app=/d' "$tmp/adapters/agent-a.sh" >"$tmp/adapters/agent-b.sh" || setup_fail "agent-b 어댑터"
{ cat "$tmp/adapters/agent-b.sh"
  printf '%s\n' 'adapter_classify() { case "$1:$2" in 0:202) echo ok ;; 0:503) echo retry ;; *) echo reject ;; esac; }'
} >"$tmp/adapters/strict.sh" || setup_fail "strict 어댑터"
cat >"$tmp/adapters/local.sh" <<'AD' || setup_fail "local 어댑터"
adapter_ready() { [ -n "${LOCAL_OUT:-}" ]; }
adapter_send() { printf '%s\n' "$1" >>"$LOCAL_OUT"; echo "보냄 (파일)"; }
AD
printf 'adapter_ready() { return 0; }\n' >"$tmp/adapters/partial.sh" || setup_fail "partial 어댑터"
URL="https://relay.example/in/abc"

# 가짜 curl: 응답 코드 목록(codes)의 첫 줄을 내고 지운다. neterr 는 연결 실패(종료 7). 호출과 머리글 파일을 남긴다.
cat >"$tmp/fakecurl" <<'FAKE' || setup_fail "가짜 curl"
#!/usr/bin/env bash
out=""; hdr=""; args="$*"
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; -H) hdr="$2"; shift ;; esac
  shift
done
printf 'call %s\n' "$args" >>"$FAKE_LOG"
[ -n "$hdr" ] && cp "${hdr#@}" "$FAKE_LOG.h"
code=""; IFS= read -r code <"$FAKE_CODES"
sed '1d' "$FAKE_CODES" >"$FAKE_CODES.n" && mv "$FAKE_CODES.n" "$FAKE_CODES"
[ "$code" = neterr ] && exit 7
[ -n "$out" ] && printf '{}' >"$out"
printf '%s' "$code"
FAKE
chmod +x "$tmp/fakecurl" || setup_fail "가짜 curl 권한"

# ============================================================ given / when / then
failed=0
fail() { failed=1; printf '    - %s\n' "$1"; }
given_responses() { printf '%s\n' "$@" >"$tmp/codes" && : >"$tmp/log" && rm -f "$tmp/log.h"; }
when_run() { "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?; }
when_send() { # when_send <어댑터> [옵션...]: 가짜 curl 로 보낸다(--live 명시)
  local a="$1"; shift
  when_run env FAKE_CODES="$tmp/codes" FAKE_LOG="$tmp/log" RELAY_CURL="$tmp/fakecurl" MOCK_URL="$URL" MOCK_TOKEN=secret-token \
    bash "$relay" send --event "$tmp/member.json" --event-name issue_comment --adapter "$a" --adapter-dir "$tmp/adapters" --backoff 0 --live "$@"
}
then_exit() { [ "$rc" -eq "$1" ] || { fail "종료 코드 $rc, 기대 $1"; sed 's/^/      | /' "$tmp/err"; }; }
then_stdout() { [ "$(cat "$tmp/out")" = "$1" ] || fail "표준 출력 '$(cat "$tmp/out")', 기대 '$1'"; }
then_stdout_has() { grep -qF -- "$1" "$tmp/out" || fail "표준 출력에 '$1' 없음"; }
then_stderr_has() { grep -qF -- "$1" "$tmp/err" || fail "표준 오류에 '$1' 없음"; }
then_calls() { local n; n="$(grep -c '^call ' "$tmp/log")"; [ "$n" = "$1" ] || fail "curl 호출 $n번, 기대 $1번"; }
then_no_token_in() { ! grep -q 'secret-token' "$1" || fail "토큰이 $(basename "$1") 에 보인다"; }

# ============================================================ check: 보낼지 판정
chk() { when_run bash "$relay" check --event "$tmp/$1.json" --event-name issue_comment --adapter-dir "$tmp/adapters" --adapter "$2" "${@:3}"; }
case_check_member_post_is_sent() { chk member agent-a; then_exit 0; then_stdout "send=true"; then_stderr_has "이벤트: $SUMMARY"; }
case_check_outsider_is_skipped() { chk outsider agent-a; then_exit 0; then_stdout "send=false"; }
case_check_allow_list_is_configurable() { chk outsider agent-a --allow NONE; then_exit 0; then_stdout "send=true"; }
case_check_adapter_app_is_skipped() { chk by_app agent-a; then_exit 0; then_stdout "send=false"; }
case_check_app_skipped_only_for_its_adapter() { chk by_app agent-b; then_exit 0; then_stdout "send=true"; }
case_check_receiver_header_is_skipped() { chk self agent-a; then_exit 0; then_stdout "send=false"; }
case_check_other_agent_post_is_sent() { chk other agent-a; then_exit 0; then_stdout "send=true"; }
case_check_same_post_differs_by_receiver() { chk other agent-b; then_exit 0; then_stdout "send=false"; }
case_check_big_body_under_pipefail() {
  when_run bash -o pipefail "$relay" check --event "$tmp/big_self.json" --adapter-dir "$tmp/adapters" --adapter agent-a
  then_exit 0; then_stdout "send=false"
}
case_check_needs_adapter() { when_run bash "$relay" check --event "$tmp/member.json"; then_exit 3; }
case_check_missing_adapter_file() { chk member none; then_exit 3; }
case_check_bad_adapter_id_is_config_error() { chk member 'agent|x'; then_exit 3; }
case_check_missing_event_is_usage_error() { when_run bash "$relay" check --adapter agent-a; then_exit 3; }
case_cli_unknown_option_is_usage_error() { chk member agent-a --nope; then_exit 3; }

# ============================================================ is-agent-post: 머리글 판정
isp() { printf '%s' "$2" | bash "$relay" is-agent-post --agent "$1"; }
case_isp_header_matches() { when_run isp agent-a "$(printf 'agent: agent-a\n\n본문')"; then_exit 0; }
case_isp_case_and_crlf_tolerated() { when_run isp agent-a "$(printf 'AGENT: Agent-A\r\n본문')"; then_exit 0; }
case_isp_header_only() { when_run isp agent-a 'agent: agent-a'; then_exit 0; }
case_isp_longer_id_does_not_match() { when_run isp agent-a "$(printf 'agent: agent-ab\n본문')"; then_exit 1; }
case_isp_header_not_on_first_line() { when_run isp agent-a "$(printf '안녕\nagent: agent-a')"; then_exit 1; }
case_isp_empty_body() { when_run isp agent-a ''; then_exit 1; }
case_isp_dot_in_id_is_literal() {
  when_run isp a.b 'agent: aXb'; then_exit 1
  when_run isp a.b 'agent: a.b'; then_exit 0
}

# ============================================================ summary: 한 줄 요약
case_summary_is_agent_neutral() {
  when_run bash "$relay" summary --event "$tmp/member.json" --event-name issue_comment
  then_exit 0; then_stdout "$SUMMARY"
}

# ============================================================ send: 어댑터와 전송
case_send_missing_adapter() { given_responses 200; when_send none; then_exit 3; }
case_send_incomplete_adapter() { given_responses 200; when_send partial; then_exit 3; }
case_send_adapter_id_with_path() { given_responses 200; when_send '../x'; then_exit 3; }
case_send_bad_attempts_option() { given_responses 200; when_send agent-a --max-attempts x; then_exit 3; }
case_send_adapter_check_fails() {
  when_run env MOCK_URL=https://evil.example/x MOCK_TOKEN=t bash "$relay" send --event "$tmp/member.json" --adapter agent-a --adapter-dir "$tmp/adapters"
  then_exit 3
}
case_send_adapter_not_ready_is_skipped() {
  when_run env -u MOCK_URL -u MOCK_TOKEN bash "$relay" send --event "$tmp/member.json" --adapter agent-a --adapter-dir "$tmp/adapters"
  then_exit 0; then_stdout_has "설정이 없어 보내지 않음"
}
case_send_adapter_owns_transport() {
  given_responses 200; : >"$tmp/local.out"
  when_run env FAKE_CODES="$tmp/codes" FAKE_LOG="$tmp/log" RELAY_CURL="$tmp/fakecurl" LOCAL_OUT="$tmp/local.out" \
    bash "$relay" send --event "$tmp/member.json" --event-name issue_comment --adapter local --adapter-dir "$tmp/adapters" --live
  then_exit 0; then_stdout_has "보냄 (파일)"; then_calls 0
  [ "$(cat "$tmp/local.out")" = "$SUMMARY" ] || fail "어댑터가 받은 요약이 다르다"
}
case_send_missing_curl_is_config_error() {
  given_responses 200
  when_run env RELAY_CURL="$tmp/no-such-curl" MOCK_URL="$URL" MOCK_TOKEN=t bash "$relay" send --event "$tmp/member.json" --adapter agent-a --adapter-dir "$tmp/adapters" --live
  then_exit 3; then_stderr_has "가 필요하다"
}
case_send_default_is_dry_run() {
  given_responses 200
  when_run env FAKE_CODES="$tmp/codes" FAKE_LOG="$tmp/log" RELAY_CURL="$tmp/fakecurl" MOCK_URL="$URL" MOCK_TOKEN=secret-token \
    bash "$relay" send --event "$tmp/member.json" --event-name issue_comment --adapter agent-a --adapter-dir "$tmp/adapters"
  then_exit 0; then_calls 0
  then_stdout_has "POST $URL"; then_stdout_has "X-Token: ***"; then_no_token_in "$tmp/out"
}
case_send_live_flag_sends_http() { given_responses 200; when_send agent-a; then_exit 0; then_calls 1; }
case_send_ok_first_try() { given_responses 200; when_send agent-a; then_exit 0; then_calls 1; }
case_send_retries_5xx() { given_responses 503 200; when_send agent-a; then_exit 0; then_calls 2; }
case_send_retries_connection_error() { given_responses neterr 200; when_send agent-a; then_exit 0; then_calls 2; }
case_send_retries_429() { given_responses 429 429 200; when_send agent-a; then_exit 0; then_calls 3; }
case_send_no_retry_on_401() { given_responses 401 200; when_send agent-a; then_exit 2; then_calls 1; }
case_send_gives_up_after_max() { given_responses 503 503 503 503 200; when_send agent-a; then_exit 1; then_calls 4; }
case_send_token_only_in_header_file() {
  given_responses 200; when_send agent-a
  then_exit 0; then_no_token_in "$tmp/log"
  printf 'X-Token: secret-token\nContent-Type: application/json\n' | cmp -s - "$tmp/log.h" || fail "어댑터 머리글이 그대로 전달되지 않았다"
}
case_send_adapter_classify_202_ok() { given_responses 202; when_send strict; then_exit 0; then_calls 1; }
case_send_adapter_classify_200_reject() { given_responses 200; when_send strict; then_exit 2; then_calls 1; }
case_send_adapter_classify_no_retry_on_conn() { given_responses neterr 202; when_send strict; then_exit 2; then_calls 1; }
case_send_adapter_classify_retry_503() { given_responses 503 202; when_send strict; then_exit 0; then_calls 2; }
case_send_dry_run_json_escaping() {
  when_run env MOCK_URL="$URL" MOCK_TOKEN=secret-token bash "$relay" send --event "$tmp/quirky.json" --adapter agent-a --adapter-dir "$tmp/adapters" --dry-run
  then_exit 0; then_no_token_in "$tmp/out"
  tail -1 "$tmp/out" | jq -e '.message | endswith("by=a\"b\\c\nd")' >/dev/null || fail "JSON 이스케이프"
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
