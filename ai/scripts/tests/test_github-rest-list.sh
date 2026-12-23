#!/usr/bin/env bash
# test_github-rest-list.sh: ../github-rest-list.sh 의 단위 시험 (파일 1:1 대응).
# 네트워크는 쓰지 않는다(가짜 gh). jq 가 필요하다.
# 사용: test_github-rest-list.sh              모든 케이스
#       test_github-rest-list.sh --list       케이스 이름 목록
#       test_github-rest-list.sh <케이스>...  고른 케이스만
# 종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패·모르는 케이스
set -uo pipefail

script="$(cd "$(dirname "$0")/.." && pwd)/github-rest-list.sh"
bash_bin="$(command -v bash)"
setup_fail() { printf '준비 실패: %s\n' "$1" >&2; exit 2; }
command -v jq >/dev/null 2>&1 || setup_fail "jq 가 없다"
[ -f "$script" ] || setup_fail "github-rest-list.sh 가 없다"

# ============================================================ fixture
tmp="$(mktemp -d)" && [ -n "$tmp" ] && [ -d "$tmp" ] || setup_fail "임시 폴더"
trap '[ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"' EXIT

# 가짜 gh: 마지막 인자(API 경로)에 따라 정해진 응답을 내고, 호출 인자를 log 에 남긴다.
mkdir -p "$tmp/bin" || setup_fail "대역 폴더"
cat >"$tmp/bin/gh" <<'GH' || setup_fail "가짜 gh"
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$GH_LOG"
path=""
for arg in "$@"; do path="$arg"; done
case "$path" in
  list/ok)          printf '%s\n' '[[{"id":1},{"id":2}],[{"id":3}]]' ;;
  list/one)         printf '%s\n' '[[{"id":1}]]' ;;
  list/empty)       printf '%s\n' '[]' ;;
  list/bad-json)    printf '%s' 'not-json' ;;
  list/not-array)   printf '%s\n' '{"message":"x"}' ;;
  list/pages-str)   printf '%s\n' '"x"' ;;
  list/page-null)   printf '%s\n' '[null]' ;;
  list/page-mixed)  printf '%s\n' '[[{"id":1}],null]' ;;
  list/fail)        printf '%s\n' 'HTTP 500: server error' >&2; exit 1 ;;
  *)                printf '가짜 gh: 모르는 경로 %s\n' "$path" >&2; exit 1 ;;
esac
GH
chmod +x "$tmp/bin/gh" || setup_fail "가짜 gh 권한"
GH_LOG="$tmp/gh.log"
export GH_LOG

# ============================================================ given / when / then
failed=0
fail() { failed=1; printf '    - %s\n' "$1"; }
when_run() { env PATH="$tmp/bin:$PATH" "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?; }
when_list() { : >"$GH_LOG"; when_run bash "$script" "$@"; }
then_exit() { [ "$rc" -eq "$1" ] || { fail "종료 코드 $rc, 기대 $1"; sed 's/^/      | /' "$tmp/err"; }; }
then_stdout_has() { grep -qF -- "$1" "$tmp/out" || fail "표준 출력에 '$1' 없음"; }
then_stderr_has() { grep -qF -- "$1" "$tmp/err" || fail "표준 오류에 '$1' 없음"; }
then_json() { [ "$(jq -c . "$tmp/out" 2>/dev/null)" = "$1" ] || fail "출력 JSON '$(cat "$tmp/out")', 기대 '$1'"; }

# ============================================================ 사용법·인자
case_help() { when_list --help; then_exit 0; then_stdout_has "사용: github-rest-list.sh"; }
case_missing_path() { when_list; then_exit 3; then_stderr_has "API 경로가 필요하다"; }
case_unknown_option() { when_list --nope; then_exit 3; then_stderr_has "알 수 없는 옵션"; }
case_extra_argument() { when_list list/ok other; then_exit 3; then_stderr_has "하나만"; }

# ============================================================ 목록 수집
case_merges_pages() {
  when_list list/ok
  then_exit 0
  then_json '[{"id":1},{"id":2},{"id":3}]'
}
case_single_page() {
  when_list list/one
  then_exit 0
  then_json '[{"id":1}]'
}
case_empty_pages_is_empty_list() {
  when_list list/empty
  then_exit 0
  then_json '[]'
}
case_calls_get_paginate_slurp() {
  when_list list/ok
  then_exit 0
  grep -qxF 'api --method GET --paginate --slurp list/ok' "$GH_LOG" || fail "gh 호출이 GET·paginate·slurp 가 아니다: $(cat "$GH_LOG")"
}

# ============================================================ 실패
case_api_error() {
  when_list list/fail
  then_exit 4
  then_stderr_has "GitHub API 조회 실패 (종료 코드 1): list/fail"
  then_stderr_has "HTTP 500: server error"
}
case_not_json() {
  when_list list/bad-json
  then_exit 2
  then_stderr_has "검증 실패: 응답이 JSON 배열이 아니다: list/bad-json"
}
case_pages_not_array() {
  when_list list/pages-str
  then_exit 2
  then_stderr_has "검증 실패: 응답이 JSON 배열이 아니다: list/pages-str"
}
case_response_not_array() {
  when_list list/not-array
  then_exit 2
  then_stderr_has "검증 실패: 응답이 JSON 배열이 아니다: list/not-array"
}
# 각 페이지가 JSON 배열이 아니면 빈 목록으로 덮지 않고 실패한다([null] → [] 회귀 방지).
case_page_not_array_null() {
  when_list list/page-null
  then_exit 2
  then_stderr_has "검증 실패: 응답이 JSON 배열이 아니다: list/page-null"
}
case_page_not_array_mixed() {
  when_list list/page-mixed
  then_exit 2
  then_stderr_has "검증 실패: 응답이 JSON 배열이 아니다: list/page-mixed"
}

# ============================================================ 환경 오류
case_missing_jq() {
  mkdir -p "$tmp/nojq"
  cp "$tmp/bin/gh" "$tmp/nojq/gh"
  when_run env -u GH_LOG PATH="$tmp/nojq" "$bash_bin" "$script" list/ok
  then_exit 3
  then_stderr_has "jq가 필요하다"
}
case_missing_gh() {
  mkdir -p "$tmp/nogh"
  ln -s "$(command -v jq)" "$tmp/nogh/jq"
  when_run env PATH="$tmp/nogh" "$bash_bin" "$script" list/ok
  then_exit 3
  then_stderr_has "gh(GitHub CLI)가 필요하다"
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
