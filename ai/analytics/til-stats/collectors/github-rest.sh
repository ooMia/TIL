#!/usr/bin/env bash
# github-rest.sh — til-stats 수집기 B1: GitHub REST(GET)로 수집해 계약 JSON을 표준 출력한다.
#
# til-stats.sh 수집기 인터페이스의 구현체 하나다(계약 전체는 이 폴더 README.md "수집기 인터페이스").
# 저장소 이름과 조회 대상을 받아 정해진 모양의 JSON 한 문서를 표준 출력에 쓴다. 지표 계산이나 보고서
# 형식은 모른다. 목록 수집은 ai/scripts/github-rest-list.sh(단일 파일 도구)에 맡긴다.
# 다른 구현체(예: GraphQL·캐시)는 같은 계약을 구현해 `til-stats.sh --collector <파일>` 로 주입한다.
#
# 사용:
#   github-rest.sh pulls <owner/repo>
#       → PR 목록 JSON 배열 [{number, title, state, draft, created_at, merged_at, closed_at, body}]
#   github-rest.sh pr-data <owner/repo> <PR 번호>
#       → PR 하나의 입력 JSON {reviews, commits, review_comments, issue_comments}
#          reviews[{submitted_at}], commits[{committed_at}], review_comments[{in_reply_to_id}], issue_comments[{id}]
#   github-rest.sh open-pr-files <owner/repo> <PR 번호>
#       → 열린 PR 수정 파일 JSON 배열 [{filename, status, additions, deletions}]
#   github-rest.sh open-issues <owner/repo>
#       → 열린 이슈 JSON 배열 [{number, title, body}] (PR 제외)
#   -h, --help  이 도움말
# 환경: PATH 에 gh(GitHub CLI)와 jq 가 있어야 한다. 시험에서는 PATH 앞에 gh 대역을 둔다.
# 종료 코드: 0 성공, 2 응답이 계약 형태가 아님(jq 실패 포함), 3 사용법·환경 오류, 4 GitHub API 조회 실패
set -uo pipefail

die() { printf '%s\n' "$1" >&2; exit "${2:-3}"; }

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rest_list="$here/../../../scripts/github-rest-list.sh"

usage() {
  cat <<'USAGE'
사용: github-rest.sh <하위 명령> [인자...]

til-stats 수집기 B1. GitHub REST(GET)로 수집해 계약 JSON을 표준 출력한다.
  pulls <owner/repo>                 PR 목록
  pr-data <owner/repo> <PR 번호>     PR 하나의 리뷰·커밋·리뷰 코멘트·대화 코멘트
  open-pr-files <owner/repo> <번호>  열린 PR 수정 파일
  open-issues <owner/repo>           열린 이슈(PR 제외)
  -h, --help                         이 도움말
종료 코드: 0 성공, 2 응답이 계약 형태가 아님, 3 사용법·환경 오류, 4 GitHub API 조회 실패
USAGE
}

repo_ok() { [[ "$1" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; }
number_ok() { [[ "$1" =~ ^[1-9][0-9]*$ ]]; }

require_tools() {
  command -v gh >/dev/null 2>&1 || die '오류: gh(GitHub CLI)가 필요하다.'
  command -v jq >/dev/null 2>&1 || die '오류: jq가 필요하다.'
  [ -f "$rest_list" ] || die "오류: GitHub REST 목록 스크립트가 없다: $rest_list"
}

tmp=""
setup_tmp() {
  tmp="$(mktemp -d)" || die '오류: 임시 폴더를 만들지 못했다.'
  [ -n "$tmp" ] && [ -d "$tmp" ] || die '오류: 임시 폴더가 비어 있다.'
  trap '[ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"' EXIT
}

jq_err() {
  if [ -s "$tmp/jq.err" ]; then sed 's/^/  | /' "$tmp/jq.err" >&2; fi
}

# rest <출력파일> <API 경로> — github-rest-list.sh 로 목록 하나를 받는다. 그 종료 코드를 그대로 전파한다.
rest() {
  local out="$1" api_path="$2" rc=0
  bash "$rest_list" "$api_path" >"$out" || rc=$?
  [ "$rc" -eq 0 ] || exit "$rc"
}

# jq_out <입력파일> <jq 옵션·필터...> — 표준 출력으로 내고, jq가 실패하면 즉시 exit 2
jq_out() {
  local in="$1"
  shift
  local rc=0
  jq "$@" "$in" 2>"$tmp/jq.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: jq 처리 실패 (종료 코드 %s)\n' "$rc" >&2
    jq_err
    exit 2
  fi
}

cmd_pulls() {
  rest "$tmp/pulls.json" "repos/$repo/pulls?state=all&per_page=100"
  jq_out "$tmp/pulls.json" -c '[.[] | {
      number,
      title: (.title // ""),
      state,
      draft: (.draft // false),
      created_at,
      merged_at: (.merged_at // null),
      closed_at: (.closed_at // null),
      body: (.body // "")
    }]'
}

cmd_pr_data() {
  local n="$1"
  rest "$tmp/reviews.json"         "repos/$repo/pulls/$n/reviews?per_page=100"
  rest "$tmp/commits.json"         "repos/$repo/pulls/$n/commits?per_page=100"
  rest "$tmp/review_comments.json" "repos/$repo/pulls/$n/comments?per_page=100"
  rest "$tmp/issue_comments.json"  "repos/$repo/issues/$n/comments?per_page=100"
  local rc=0
  jq -n \
    --slurpfile reviews   "$tmp/reviews.json" \
    --slurpfile commits   "$tmp/commits.json" \
    --slurpfile rcomments "$tmp/review_comments.json" \
    --slurpfile icomments "$tmp/issue_comments.json" \
    '{
       reviews:         [ $reviews[0][]   | { submitted_at: (.submitted_at // null) } ],
       commits:         [ $commits[0][]   | { committed_at: .commit.committer.date } ],
       review_comments: [ $rcomments[0][] | { in_reply_to_id: (.in_reply_to_id // null) } ],
       issue_comments:  [ $icomments[0][] | { id } ]
     }' >"$tmp/pr_data.json" 2>"$tmp/jq.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: jq 처리 실패 (종료 코드 %s)\n' "$rc" >&2
    jq_err
    exit 2
  fi
  cat "$tmp/pr_data.json"
}

cmd_open_pr_files() {
  local n="$1"
  rest "$tmp/files.json" "repos/$repo/pulls/$n/files?per_page=100"
  jq_out "$tmp/files.json" -c '[.[] | {filename, status, additions, deletions}]'
}

cmd_open_issues() {
  rest "$tmp/issues.json" "repos/$repo/issues?state=open&per_page=100"
  jq_out "$tmp/issues.json" -c '[.[] | select(.pull_request == null) | {number, title: (.title // ""), body: (.body // "")}]'
}

# ============================================================ 하위 명령 해석
sub="${1:-}"
case "$sub" in
  -h|--help) usage; exit 0 ;;
  '') printf '오류: 하위 명령이 필요하다.\n' >&2; usage >&2; exit 3 ;;
  pulls|pr-data|open-pr-files|open-issues) ;;
  *) printf '오류: 알 수 없는 하위 명령: %s\n' "$sub" >&2; usage >&2; exit 3 ;;
esac

case "$sub" in
  pulls)
    [ "$#" -eq 2 ] || die "사용법: github-rest.sh pulls <owner/repo>"
    repo="$2"
    repo_ok "$repo" || die "오류: 저장소는 owner/repo 형식이어야 한다: $repo"
    require_tools; setup_tmp; cmd_pulls ;;
  pr-data)
    [ "$#" -eq 3 ] || die "사용법: github-rest.sh pr-data <owner/repo> <PR 번호>"
    repo="$2"
    repo_ok "$repo" || die "오류: 저장소는 owner/repo 형식이어야 한다: $repo"
    number_ok "$3" || die "오류: PR 번호는 양의 정수여야 한다: $3"
    require_tools; setup_tmp; cmd_pr_data "$3" ;;
  open-pr-files)
    [ "$#" -eq 3 ] || die "사용법: github-rest.sh open-pr-files <owner/repo> <PR 번호>"
    repo="$2"
    repo_ok "$repo" || die "오류: 저장소는 owner/repo 형식이어야 한다: $repo"
    number_ok "$3" || die "오류: PR 번호는 양의 정수여야 한다: $3"
    require_tools; setup_tmp; cmd_open_pr_files "$3" ;;
  open-issues)
    [ "$#" -eq 2 ] || die "사용법: github-rest.sh open-issues <owner/repo>"
    repo="$2"
    repo_ok "$repo" || die "오류: 저장소는 owner/repo 형식이어야 한다: $repo"
    require_tools; setup_tmp; cmd_open_issues ;;
esac
