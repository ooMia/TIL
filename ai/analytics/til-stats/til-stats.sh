#!/usr/bin/env bash
# til-stats.sh — oomia/TIL PR 협업 지표 CLI (읽기 전용, 수집기 구현체 주입)
#
# 이슈 #30에서 합의한 "Pulse·/network에 없는 1차 지표" 베이스라인.
#   ① PR 생성 → 첫 제출 리뷰 / 첫 제출 리뷰 → 머지 대기 시간 (중앙값·평균·최소·최대)
#   ② PR당 커밋·리뷰 왕복 횟수 (커밋 전체, 첫 리뷰 후 수정 커밋, 제출 리뷰, 리뷰 스레드, 대화 코멘트)
#   ③ 현재 열린 PR의 수정 파일 겹침과 열린 PR·이슈 간 참조·의존 관계 요약
#
# 구조(자세한 내용과 수집기 계약은 이 폴더 README.md):
#   - 수집은 주입한 수집기 구현체(--collector, 기본 collectors/github-rest.sh)가 맡는다.
#     이 스크립트는 수집기 출력을 같은 입력 계약으로 검증한 뒤 선택·계산·보고만 한다.
#   - 선택·계산은 이미 받은 JSON만 쓴다(jq/metrics.jq). Markdown 형식은 jq/report.jq 에만 있다.
#     compute_metrics 는 수집기·네트워크 없이도 돌아가게 두어 오프라인으로 시험할 수 있다.
#
# 사용: til-stats.sh [--repo owner/repo] [--since YYYY-MM-DD] [--exclude N[,N...]]... [--collector <파일>]
#   --repo       기본 oomia/TIL
#   --since      이 날짜(UTC) 이후 생성된 PR만 ①·②에 포함 (③은 현재 열린 항목 그대로)
#   --exclude    ①·② 분석에서 뺄 PR 번호. Draft는 기본 제외이며, Draft가 아닌 예외 PR에만 지정한다.
#                쉼표·공백 구분·반복 지정 가능.
#   --collector  수집기 구현체 파일(실행 가능). 기본은 이 폴더의 collectors/github-rest.sh
# 제약:
#   - 읽기 전용: 기본 수집기는 GitHub REST GET만 쓴다(gh api --method GET). GraphQL은 쓰지 않는다(claude 세션에서 403).
#   - `jq` 처리 실패(문법 오류·파싱 실패·-e 검증 실패)와 수집기 계약 위반은 즉시 종료 코드 2로 멈춘다.
#   - 데이터는 GitHub가 남긴 타임스탬프·목록만 쓴다(자기 선언 데이터 없음).
#   - ①의 첫 제출 리뷰는 PR 생성 이후이면서 병합 시각 이하인 리뷰만 본다(병합 후 리뷰는 ①에서 제외).
#   - ①·② 분석 대상은 --since(생성일 UTC) 이후 · Draft 아님 · --exclude 아님이다.
#     Draft PR은 기본적으로 모두 제외한다(리포 주인 결정, 이슈 #30 #issuecomment-7899108774).
#     ③은 현재 열린 PR·이슈를 그대로 보여 준다(Draft도 "Draft"로 표시).
#   - 통계는 머지된 분석 대상 PR만 대상으로 한다. 열린 PR은 "대기 중", 미병합 종료 PR은
#     표에만 남기고 통계에서 제외한다.
# 종료 코드: 0 성공, 2 jq 처리·검증 실패, 3 사용법·환경 오류, 4 수집 실패(GitHub API 조회 실패 등)
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
jq_dir="$here/jq"
default_collector="$here/collectors/github-rest.sh"

repo="oomia/TIL"
since=""
exclude_raw=""
exclude_seen=0
exclude=""
collector="$default_collector"
source_title=""
source_desc=""
tmp=""

die() { printf '%s\n' "$1" >&2; exit "${2:-3}"; }

# ============================================================ 사용법과 인자
usage() {
  cat <<'USAGE'
사용: til-stats.sh [--repo owner/repo] [--since YYYY-MM-DD] [--exclude N[,N...]]... [--collector <파일>]

oomia/TIL의 PR 협업 지표를 읽기 전용으로 집계한다. 수집은 주입한 수집기가 맡고(기본 GitHub REST),
이 스크립트는 수집 결과를 계약으로 검증한 뒤 선택·계산·보고한다.
  --repo owner/repo  대상 저장소 (기본: oomia/TIL)
  --since YYYY-MM-DD 이 날짜(UTC) 이후 생성된 PR만 ①·②에 포함 (③은 현재 열린 항목 그대로)
  --exclude N[,N...] ①·② 분석에서 뺄 PR 번호. Draft PR은 기본으로 모두 제외되며,
                     이 옵션은 실험 PR·알림용 PR처럼 Draft가 아닌 예외에 쓴다.
                     쉼표·공백 구분 또는 반복 지정:
                       --exclude 19,27 | --exclude "19 27" | --exclude 19 --exclude 27
  --collector <파일> 수집기 구현체 파일(실행 가능). 기본: 이 폴더의 collectors/github-rest.sh
                     수집기 인터페이스는 README.md 의 "수집기 인터페이스" 참고.
  -h, --help         이 도움말
종료 코드: 0 성공, 2 jq 처리·검증 실패, 3 사용법·환경 오류, 4 수집 실패(GitHub API 조회 실패 등)
USAGE
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --repo)        [ "$#" -ge 2 ] || { printf '오류: --repo 에 값이 없다.\n' >&2; usage >&2; exit 3; }; repo="$2"; shift 2 ;;
      --repo=*)      repo="${1#*=}"; shift ;;
      --since)       [ "$#" -ge 2 ] || { printf '오류: --since 에 값이 없다.\n' >&2; usage >&2; exit 3; }; since="$2"; shift 2 ;;
      --since=*)     since="${1#*=}"; shift ;;
      --exclude)     [ "$#" -ge 2 ] || { printf '오류: --exclude 에 값이 없다.\n' >&2; usage >&2; exit 3; }; exclude_raw="${exclude_raw:+$exclude_raw,}$2"; exclude_seen=1; shift 2 ;;
      --exclude=*)   exclude_raw="${exclude_raw:+$exclude_raw,}${1#*=}"; exclude_seen=1; shift ;;
      --collector)   [ "$#" -ge 2 ] || { printf '오류: --collector 에 값이 없다.\n' >&2; usage >&2; exit 3; }; collector="$2"; shift 2 ;;
      --collector=*) collector="${1#*=}"; shift ;;
      -h|--help)     usage; exit 0 ;;
      *) printf '오류: 알 수 없는 인자: %s\n' "$1" >&2; usage >&2; exit 3 ;;
    esac
  done
}

# --exclude 는 쉼표·공백을 모두 구분자로 보고 양의 정수만 받아 중복을 제거한 쉼표 목록으로 만든다.
normalize_exclude() {
  local excl_lines=""
  exclude=""
  [ "$exclude_seen" -eq 1 ] || return 0
  case "$exclude_raw" in
    ,*|*,|*,,*)
      printf '오류: --exclude 에 빈 항목이 있다: %s\n' "$exclude_raw" >&2
      usage >&2
      exit 3 ;;
  esac
  if ! excl_lines="$(printf '%s' "$exclude_raw" | tr ',[:space:]' '\n\n' | sed '/^[[:space:]]*$/d')"; then
    printf '오류: --exclude 값을 해석하지 못했다.\n' >&2
    exit 3
  fi
  if [ -z "$excl_lines" ]; then
    printf '오류: --exclude 에 PR 번호가 없다.\n' >&2
    usage >&2
    exit 3
  fi
  while IFS= read -r x; do
    if ! [[ "$x" =~ ^[1-9][0-9]*$ ]]; then
      printf '오류: --exclude 는 양의 정수 PR 번호여야 한다: %s\n' "$x" >&2
      usage >&2
      exit 3
    fi
    case ",$exclude," in
      *",$x,"*) ;;
      *) exclude="${exclude:+$exclude,}$x" ;;
    esac
  done <<<"$excl_lines"
}

validate_args() {
  if ! [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
    printf '오류: --repo 는 owner/repo 형식이어야 한다: %s\n' "$repo" >&2
    exit 3
  fi
  if [ -n "$since" ] && ! [[ "$since" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
    printf '오류: --since 는 YYYY-MM-DD 형식이어야 한다: %s\n' "$since" >&2
    exit 3
  fi
  normalize_exclude
}

require_tools() {
  command -v jq >/dev/null 2>&1 || die '오류: jq가 필요하다.'
  [ -f "$collector" ] || die "오류: 수집기 파일이 없다: $collector"
  [ -x "$collector" ] || die "오류: 수집기 파일에 실행 권한이 없다: $collector"
  [ -f "$jq_dir/metrics.jq" ] || die "오류: jq 프로그램이 없다: $jq_dir/metrics.jq"
  [ -f "$jq_dir/report.jq" ] || die "오류: jq 프로그램이 없다: $jq_dir/report.jq"
  # 보고서의 출처 표시: 기본 수집기만 GitHub REST로 적고, 주입한 다른 수집기는 이름과 출처 미확인을 적는다.
  local collector_real collector_name
  collector_real="$(cd "$(dirname "$collector")" && pwd)/$(basename "$collector")"
  collector_name="$(basename "$collector")"
  if [ "$collector_real" = "$default_collector" ]; then
    source_title="GitHub REST"
    source_desc='`gh api --method GET`만 사용, GraphQL 미사용, `jq` 오류 시 즉시 실패'
  else
    source_title="수집기 $collector_name"
    source_desc="수집기 \`$collector_name\`(출처 미확인), \`jq\` 오류 시 즉시 실패"
  fi
}

setup_tmp() {
  tmp="$(mktemp -d)" || die '오류: 임시 폴더를 만들지 못했다.'
  [ -n "$tmp" ] && [ -d "$tmp" ] || die '오류: 임시 폴더가 비어 있다.'
  trap cleanup_tmp EXIT
}
cleanup_tmp() { [ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"; }

# ============================================================ jq 도우미
jq_err() {
  if [ -s "$tmp/jq.err" ]; then sed 's/^/  | /' "$tmp/jq.err" >&2; fi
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

# contract_check <파일> <계약 필터> <설명> — 수집기 표준 출력이 계약을 만족하는 JSON 문서 정확히 하나인지 검사.
# 문서가 0개(빈 출력)이거나 2개 이상이어도 계약 오류로 exit 2.
contract_check() {
  local file="$1" filter="$2" msg="$3" rc=0
  jq -e -s "length == 1 and (.[0] | ($filter))" "$file" >/dev/null 2>"$tmp/jq.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: 검증 실패: %s (jq 종료 코드 %s)\n' "$msg" "$rc" >&2
    jq_err
    exit 2
  fi
}

# list_numbers <JSON 배열 파일> — 항목의 .number 를 한 줄에 하나씩. Windows jq 의 CRLF 도 걷어 낸다.
list_numbers() {
  local file="$1" n
  jq_to "$tmp/nums.txt" "$file" -r '.[].number'
  while IFS= read -r n; do
    printf '%s\n' "${n//$'\r'/}"
  done <"$tmp/nums.txt"
}

# ============================================================ 수집기 인터페이스
# 계약(README "수집기 인터페이스"): 수집기는 실행 가능한 파일이고, 아래 4개 하위 명령마다
# 계약 JSON 한 문서를 표준 출력에 낸다. 응답 모양은 수집기 종류와 무관하게 여기서 검증한다.
pulls_contract='type == "array" and all(.[];
  type == "object"
  and (.number | type == "number")
  and (.title | type == "string")
  and (.state == "open" or .state == "closed")
  and (.draft | type == "boolean")
  and (.created_at | type == "string")
  and (.merged_at == null or (.merged_at | type == "string"))
  and (.closed_at == null or (.closed_at | type == "string"))
  and (.body | type == "string"))'
pr_data_contract='type == "object"
  and (.reviews | type == "array")
  and (.commits | type == "array")
  and (.review_comments | type == "array")
  and (.issue_comments | type == "array")
  and all(.reviews[]; type == "object" and (.submitted_at == null or (.submitted_at | type == "string")))
  and all(.commits[]; type == "object" and (.committed_at | type == "string"))
  and all(.review_comments[]; type == "object" and (.in_reply_to_id == null or (.in_reply_to_id | type == "number")))
  and all(.issue_comments[]; type == "object" and (.id | type == "number"))'
open_pr_files_contract='type == "array" and all(.[];
  type == "object"
  and (.filename | type == "string")
  and (.status | type == "string")
  and (.additions | type == "number")
  and (.deletions | type == "number"))'
open_issues_contract='type == "array" and all(.[];
  type == "object"
  and (.number | type == "number")
  and (.title | type == "string")
  and (.body | type == "string"))'

# run_collector <출력파일> <하위 명령...> — 주입한 수집기를 실행한다.
# 종료 코드: 0 계속, 2 수집기가 신고한 검증·데이터 실패, 3 사용법·환경 오류, 그 밖(4 포함)은 4 수집 실패.
run_collector() {
  local out="$1"; shift
  local sub="$1" rc=0
  "$collector" "$@" >"$out" 2>"$tmp/collector.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: 수집 실패 (하위 명령 %s, 종료 코드 %s)\n' "$sub" "$rc" >&2
    if [ -s "$tmp/collector.err" ]; then sed 's/^/  | /' "$tmp/collector.err" >&2; fi
    case "$rc" in
      2) exit 2 ;;
      3) exit 3 ;;
      *) exit 4 ;;
    esac
  fi
}

# ============================================================ 수집 단계
collect_pulls() {
  run_collector "$tmp/pulls.raw.json" pulls "$repo"
  contract_check "$tmp/pulls.raw.json" "$pulls_contract" "수집기 pulls 응답"
  jq_to "$tmp/prs.json" "$tmp/pulls.raw.json" '
    sort_by(.number)
    | map({
        number,
        title,
        state: (if .merged_at != null then "MERGED" elif .state == "open" then "OPEN" else "CLOSED_UNMERGED" end),
        draft,
        created_at,
        merged_at,
        closed_at,
        body
      })'
  jq_check "$tmp/prs.json" 'type == "array"' "PR 목록"
}

# ①·② 분석 대상: --since(생성일) 이후 · Draft 아님 · --exclude 아님
select_analysis_prs() {
  jq_to "$tmp/analysis.json" "$tmp/prs.json" --arg since "$since" --arg exclude "$exclude" '
    ($exclude | split(",") | map(select(length > 0)) | map(tonumber)) as $excl
    | [ .[]
        | select($since == "" or .created_at >= $since)
        | select(.draft == false)
        | select(.number as $n | ($excl | index($n)) == null)
        | { number, title, state, draft, created_at, merged_at, closed_at } ]
    | sort_by(.number)'
  jq_check "$tmp/analysis.json" 'type == "array"' "분석 대상 목록"
}

# collect_pr_data — 분석 대상 PR마다 수집기 pr-data 응답을 계약으로 검증해 $tmp/pr/<번호>.json 에 둔다.
collect_pr_data() {
  local n
  mkdir -p "$tmp/pr" || die '오류: 임시 폴더를 만들지 못했다.'
  for n in $(list_numbers "$tmp/analysis.json"); do
    run_collector "$tmp/pr/$n.json" pr-data "$repo" "$n"
    contract_check "$tmp/pr/$n.json" "$pr_data_contract" "수집기 pr-data 응답 (#$n)"
  done
}

collect_open_prs() {
  local n
  jq_to "$tmp/openprs.json" "$tmp/prs.json" '
    [ .[] | select(.state == "OPEN")
      | { number, title, draft, body } ]
    | sort_by(.number)'
  : >"$tmp/openprs-files.jsonl"
  for n in $(list_numbers "$tmp/openprs.json"); do
    run_collector "$tmp/openpr_$n.files.json" open-pr-files "$repo" "$n"
    contract_check "$tmp/openpr_$n.files.json" "$open_pr_files_contract" "수집기 open-pr-files 응답 (#$n)"
    jq_to "$tmp/openpr_$n.row.json" "$tmp/openprs.json" \
      --argjson n "$n" --slurpfile files "$tmp/openpr_$n.files.json" '
      .[] | select(.number == $n)
      | . + { files: $files[0] }'
    cat "$tmp/openpr_$n.row.json" >>"$tmp/openprs-files.jsonl"
  done
  jq_to "$tmp/openprs-files.json" "$tmp/openprs-files.jsonl" -s 'sort_by(.number)'
  jq_check "$tmp/openprs-files.json" 'type == "array"' "열린 PR 목록"
}

collect_open_issues() {
  run_collector "$tmp/openissues.raw.json" open-issues "$repo"
  contract_check "$tmp/openissues.raw.json" "$open_issues_contract" "수집기 open-issues 응답"
  jq_to "$tmp/openissues.json" "$tmp/openissues.raw.json" 'sort_by(.number)'
  jq_check "$tmp/openissues.json" 'type == "array"' "열린 이슈 목록"
}

# ============================================================ 계산·보고 단계
# compute_metrics — 이미 받아 둔 $tmp/analysis.json 과 $tmp/pr/<번호>.json 에서 $tmp/metrics.json 을 만든다.
# 수집기·네트워크·gh 를 쓰지 않는다. 수집기 없이 이 단계만 따로 시험할 수 있다.
compute_metrics() {
  local n
  : >"$tmp/metrics.jsonl"
  for n in $(list_numbers "$tmp/analysis.json"); do
    jq_to "$tmp/pr/$n.row.json" "$tmp/analysis.json" \
      --argjson n "$n" \
      --slurpfile pr "$tmp/pr/$n.json" \
      -f "$jq_dir/metrics.jq"
    cat "$tmp/pr/$n.row.json" >>"$tmp/metrics.jsonl"
  done
  jq_to "$tmp/metrics.json" "$tmp/metrics.jsonl" -s 'sort_by(.number)'
  jq_check "$tmp/metrics.json" 'type == "array"' "지표 목록"
}

# render_report — 처리해 둔 JSON 에서 Markdown 보고서를 만들어 표준 출력으로 낸다. 출력 형식은 jq/report.jq 에만 있다.
render_report() {
  local generated_at rc=0
  generated_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  jq -rn \
    --arg repo "$repo" \
    --arg since "$since" \
    --arg exclude "$exclude" \
    --arg generated_at "$generated_at" \
    --arg source_title "$source_title" \
    --arg source_desc "$source_desc" \
    --slurpfile prs "$tmp/prs.json" \
    --slurpfile metrics "$tmp/metrics.json" \
    --slurpfile openprs "$tmp/openprs-files.json" \
    --slurpfile openissues "$tmp/openissues.json" \
    -f "$jq_dir/report.jq" >"$tmp/report.md" 2>"$tmp/jq.err" || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '오류: jq 보고서 생성 실패 (종료 코드 %s)\n' "$rc" >&2
    jq_err
    exit 2
  fi
  [ -s "$tmp/report.md" ] || { printf '오류: 보고서가 비어 있다.\n' >&2; exit 2; }
  cat "$tmp/report.md"
}

# ============================================================ 실행
main() {
  parse_args "$@"
  validate_args
  require_tools
  setup_tmp
  collect_pulls
  select_analysis_prs
  collect_pr_data
  collect_open_prs
  collect_open_issues
  compute_metrics
  render_report
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
