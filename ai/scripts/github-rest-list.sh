#!/usr/bin/env bash
# github-rest-list.sh — GitHub REST GET 목록을 페이지 전체 합친 JSON 배열 하나로 표준 출력한다.
#
# ai/scripts 의 단일 파일 도구다. 경로 하나를 받아 gh api(GET, paginate, slurp)로 받고,
# 응답 검증과 페이지 합치기, 실패 시 종료 코드만 책임진다.
# PR 번호·지표 이름·보고서(Markdown) 형식은 모른다. 다른 스크립트가 호출하거나 셸에서 바로 쓴다.
#
# 사용: github-rest-list.sh <API 경로>
#   <API 경로>  예: repos/owner/repo/pulls?state=all&per_page=100
#   -h, --help  이 도움말
# 예: github-rest-list.sh 'repos/oomia/TIL/pulls?state=all&per_page=100'
# 환경: PATH 에 gh(GitHub CLI)와 jq 가 있어야 한다. 시험에서는 PATH 앞에 gh 대역을 둔다.
# 응답 검증: gh 가 돌려준 페이지 목록과 각 페이지가 모두 JSON 배열이어야 한다.
#   페이지 목록이 빈 배열([])이면 빈 목록([])으로 낸다. 배열이 아닌 페이지(예: [null])는 종료 코드 2.
# 종료 코드: 0 성공, 2 jq 처리·검증 실패, 3 사용법·환경 오류, 4 GitHub API 조회 실패
set -uo pipefail

usage() {
  cat <<'USAGE'
사용: github-rest-list.sh <API 경로>

GitHub REST GET 목록을 페이지 전체 합쳐 JSON 배열 하나로 표준 출력한다.
  <API 경로>  예: repos/owner/repo/pulls?state=all&per_page=100
  -h, --help  이 도움말
종료 코드: 0 성공, 2 jq 처리·검증 실패, 3 사용법·환경 오류, 4 GitHub API 조회 실패
USAGE
}

die() { printf '%s\n' "$1" >&2; exit "${2:-3}"; }

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  '') printf '오류: API 경로가 필요하다.\n' >&2; usage >&2; exit 3 ;;
  -*) die "오류: 알 수 없는 옵션: $1" ;;
esac
if [ "$#" -ne 1 ]; then
  printf '오류: 인자는 API 경로 하나만 받는다.\n' >&2
  usage >&2
  exit 3
fi
path="$1"

command -v gh >/dev/null 2>&1 || die '오류: gh(GitHub CLI)가 필요하다.'
command -v jq >/dev/null 2>&1 || die '오류: jq가 필요하다.'

tmp="$(mktemp -d)" || die '오류: 임시 폴더를 만들지 못했다.'
[ -n "$tmp" ] && [ -d "$tmp" ] || die '오류: 임시 폴더가 비어 있다.'
cleanup() { [ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"; }
trap cleanup EXIT

jq_err() {
  if [ -s "$tmp/jq.err" ]; then sed 's/^/  | /' "$tmp/jq.err" >&2; fi
}

# jq_check <파일> <필터> <설명> — jq -e 로 참인지 검사, 거짓·오류이면 즉시 exit 2
jq_check() {
  local file="$1" filter="$2" msg="$3" rc=0
  jq -e "$filter" "$file" >/dev/null 2>"$tmp/jq.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: 검증 실패: %s (jq 종료 코드 %s)\n' "$msg" "$rc" >&2
    jq_err
    exit 2
  fi
}

# jq_to <출력파일> <입력파일> <jq 옵션·필터...> — jq가 실패하면 즉시 exit 2
jq_to() {
  local out="$1" in="$2"
  shift 2
  local rc=0
  jq "$@" "$in" >"$out" 2>"$tmp/jq.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: jq 처리 실패 (종료 코드 %s)\n' "$rc" >&2
    jq_err
    exit 2
  fi
}

# fetch_pages <출력파일> <API 경로> — REST GET 전용, 페이지 전체를 그대로 받는다.
fetch_pages() {
  local out="$1" api_path="$2" rc=0
  gh api --method GET --paginate --slurp "$api_path" >"$out" 2>"$tmp/gh.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: GitHub API 조회 실패 (종료 코드 %s): %s\n' "$rc" "$api_path" >&2
    if [ -s "$tmp/gh.err" ]; then sed 's/^/  | /' "$tmp/gh.err" >&2; fi
    exit 4
  fi
}

fetch_pages "$tmp/pages.json" "$path"
# 페이지 목록만이 아니라 각 페이지도 JSON 배열이어야 한다([null] 같은 페이지를 빈 목록으로 덮지 않는다).
jq_check "$tmp/pages.json" 'type == "array" and all(.[]; type == "array")' "응답이 JSON 배열이 아니다: $path"
jq_to "$tmp/list.json" "$tmp/pages.json" 'add // []'
jq_check "$tmp/list.json" 'type == "array"' "합친 결과가 배열이 아니다: $path"
cat "$tmp/list.json"
