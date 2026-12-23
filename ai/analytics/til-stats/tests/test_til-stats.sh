#!/usr/bin/env bash
# test_til-stats.sh: ../til-stats.sh 의 단위 시험.
# 네트워크는 쓰지 않는다(가짜 gh 와 고정 JSON 대역 수집기). jq 가 필요하다.
# 사용: test_til-stats.sh              모든 케이스
#       test_til-stats.sh --list       케이스 이름 목록
#       test_til-stats.sh <케이스>...  고른 케이스만
# 종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패·모르는 케이스
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
til_stats="$root/til-stats.sh"
rest_collector="$root/collectors/github-rest.sh"
setup_fail() { printf '준비 실패: %s\n' "$1" >&2; exit 2; }
command -v jq >/dev/null 2>&1 || setup_fail "jq 가 없다"
[ -f "$til_stats" ] || setup_fail "til-stats.sh 가 없다"
[ -f "$rest_collector" ] || setup_fail "collectors/github-rest.sh 가 없다"

# ============================================================ fixture
tmp="$(mktemp -d)" && [ -n "$tmp" ] && [ -d "$tmp" ] || setup_fail "임시 폴더"
trap '[ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"' EXIT

# 1) 가짜 gh 가 돌려주는 원시 GitHub API 응답(기본 수집기가 매핑한다).
#    각 값은 gh api --paginate --slurp 가 돌려주는 페이지 목록(배열의 배열)이다.
#    시나리오: default(기본), postmerge(병합 뒤에만 리뷰가 있는 PR).
raw_fixtures="$tmp/raw-fixtures.json"
jq -n '
  def pull($n;$title;$state;$draft;$merged;$body):
    {number:$n, title:$title, state:$state, draft:$draft,
     created_at:"2026-12-20T00:00:00Z", merged_at:$merged, closed_at:$merged, body:$body};
  def commit($t): {commit:{committer:{date:$t}}};
  def rev($id;$t;$s): {id:$id, submitted_at:$t, state:$s};
  def rcom($id;$reply): {id:$id, in_reply_to_id:$reply};
  def icom($id): {id:$id};
  def file($f;$s;$a;$d): {filename:$f, status:$s, additions:$a, deletions:$d};
  {
    default: {
      "issues?state=open&per_page=100": [[
        {number:2, title:"초안 PR", body:"Draft", pull_request:{url:"https://api.github.com/repos/oomia/TIL/pulls/2"}},
        {number:5, title:"열린 작업", body:"차단: #6", pull_request:{url:"https://api.github.com/repos/oomia/TIL/pulls/5"}},
        {number:6, title:"후속 작업", body:"선행 의존: #5\nRefs: #1"},
        {number:7, title:"하위 작업 (#5 하위)", body:"본문"}
      ]],
      "pulls/1/comments?per_page=100": [[rcom(201;null), rcom(202;201)]],
      "pulls/1/commits?per_page=100": [[commit("2026-12-20T00:00:00Z"), commit("2026-12-20T00:20:00Z")]],
      "issues/1/comments?per_page=100": [[icom(301), icom(302)]],
      "pulls/1/reviews?per_page=100": [[rev(101;null;"PENDING"), rev(102;"2026-12-20T00:10:00Z";"COMMENTED"), rev(103;"2026-12-20T00:25:00Z";"APPROVED")]],
      "pulls/2/files?per_page=100": [[file("ai/a.sh";"added";1;0)]],
      "pulls/3/comments?per_page=100": [[]],
      "pulls/3/commits?per_page=100": [[commit("2026-12-20T00:00:00Z")]],
      "issues/3/comments?per_page=100": [[icom(311)]],
      "pulls/3/reviews?per_page=100": [[rev(111;"2026-12-20T00:05:00Z";"COMMENTED")]],
      "pulls/4/comments?per_page=100": [[]],
      "pulls/4/commits?per_page=100": [[commit("2026-12-20T00:00:00Z")]],
      "issues/4/comments?per_page=100": [[]],
      "pulls/4/reviews?per_page=100": [[rev(121;"2026-12-20T00:20:00Z";"APPROVED")]],
      "pulls/5/comments?per_page=100": [[]],
      "pulls/5/commits?per_page=100": [[commit("2026-12-20T00:00:00Z")]],
      "pulls/5/files?per_page=100": [[file("ai/a.sh";"modified";3;1)]],
      "issues/5/comments?per_page=100": [[icom(351)]],
      "pulls/5/reviews?per_page=100": [[]],
      "pulls?state=all&per_page=100": [[
        pull(1;"기능 A";"closed";false;"2026-12-20T00:40:00Z";"본문"),
        pull(2;"초안 PR";"open";true;null;"Draft"),
        pull(3;"기능 B";"closed";false;"2026-12-20T00:15:00Z";""),
        pull(4;"기능 C";"closed";false;"2026-12-20T01:00:00Z";""),
        pull(5;"열린 작업";"open";false;null;"차단: #6")
      ]]
    },
    postmerge: {
      "issues?state=open&per_page=100": [[]],
      "pulls/1/comments?per_page=100": [[]],
      "pulls/1/commits?per_page=100": [[commit("2026-12-20T00:00:00Z")]],
      "issues/1/comments?per_page=100": [[]],
      "pulls/1/reviews?per_page=100": [[rev(901;"2026-12-20T00:45:00Z";"COMMENTED")]],
      "pulls?state=all&per_page=100": [[
        pull(1;"병합 후 리뷰만 있는 PR";"closed";false;"2026-12-20T00:40:00Z";"")
      ]]
    }
  }' >"$raw_fixtures" || setup_fail "원시 고정 입력 생성"

# 가짜 gh: raw-fixtures.json 의 시나리오에서 API 경로별 응답을 꺼낸다.
bin="$tmp/bin"
mkdir -p "$bin" || setup_fail "대역 폴더"
cat >"$bin/gh" <<'GH' || setup_fail "gh 대역"
#!/usr/bin/env bash
set -euo pipefail
if [ "${1:-}" != api ]; then
  printf 'mock gh: api 명령만 지원한다: %s\n' "${1:-}" >&2
  exit 2
fi
shift
path=""
for arg in "$@"; do path="$arg"; done
rest="${path#repos/mock/repo/}"
if [ "$rest" = "$path" ]; then
  printf 'mock gh: 알 수 없는 저장소 경로: %s\n' "$path" >&2
  exit 1
fi
if [ "${TIL_STATS_MOCK_BAD_JSON:-}" = "1" ]; then
  printf 'not-json'
  exit 0
fi
scenario="${TIL_STATS_MOCK_SCENARIO:-default}"
if ! out="$(jq -ce --arg s "$scenario" --arg r "$rest" '.[$s][$r]' "$TIL_STATS_MOCK_FIXTURES" 2>/dev/null)"; then
  printf 'mock gh: 없는 시나리오이거나 알 수 없는 경로: %s [%s]\n' "$rest" "$scenario" >&2
  exit 1
fi
printf '%s\n' "$out"
GH
chmod +x "$bin/gh" || setup_fail "gh 대역 권한"

# 2) 고정 JSON 대역 수집기가 돌려주는 계약 형태 입력(수집기 인터페이스 그대로).
#    기본 수집기가 raw-fixtures 에서 만드는 것과 같은 논리 데이터다.
contract_fixtures="$tmp/contract-fixtures.json"
jq -n '
  def pull($n;$title;$state;$draft;$merged;$body):
    {number:$n, title:$title, state:$state, draft:$draft,
     created_at:"2026-12-20T00:00:00Z", merged_at:$merged, closed_at:$merged, body:$body};
  def rev($t): {submitted_at:$t};
  def com($t): {committed_at:$t};
  def rc($id): {in_reply_to_id:$id};
  def ic($id): {id:$id};
  def file($f;$s;$a;$d): {filename:$f, status:$s, additions:$a, deletions:$d};
  def pdata($reviews;$commits;$rcs;$ics):
    {reviews:$reviews, commits:$commits, review_comments:$rcs, issue_comments:$ics};
  def default_pulls: [
    pull(1;"기능 A";"closed";false;"2026-12-20T00:40:00Z";"본문"),
    pull(2;"초안 PR";"open";true;null;"Draft"),
    pull(3;"기능 B";"closed";false;"2026-12-20T00:15:00Z";""),
    pull(4;"기능 C";"closed";false;"2026-12-20T01:00:00Z";""),
    pull(5;"열린 작업";"open";false;null;"차단: #6")
  ];
  def default_pr_data: {
    "pr-data:1": pdata([rev(null),rev("2026-12-20T00:10:00Z"),rev("2026-12-20T00:25:00Z")];
                       [com("2026-12-20T00:00:00Z"),com("2026-12-20T00:20:00Z")];
                       [rc(null),rc(201)]; [ic(301),ic(302)]),
    "pr-data:3": pdata([rev("2026-12-20T00:05:00Z")]; [com("2026-12-20T00:00:00Z")]; []; [ic(311)]),
    "pr-data:4": pdata([rev("2026-12-20T00:20:00Z")]; [com("2026-12-20T00:00:00Z")]; []; []),
    "pr-data:5": pdata([]; [com("2026-12-20T00:00:00Z")]; []; [ic(351)])
  };
  {
    default: ({
      "pulls": default_pulls,
      "open-pr-files:2": [file("ai/a.sh";"added";1;0)],
      "open-pr-files:5": [file("ai/a.sh";"modified";3;1)],
      "open-issues": [
        {number:6, title:"후속 작업", body:"선행 의존: #5\nRefs: #1"},
        {number:7, title:"하위 작업 (#5 하위)", body:"본문"}
      ]
    } + default_pr_data),
    postmerge: {
      "pulls": [pull(1;"병합 후 리뷰만 있는 PR";"closed";false;"2026-12-20T00:40:00Z";"")],
      "pr-data:1": pdata([rev("2026-12-20T00:45:00Z")]; [com("2026-12-20T00:00:00Z")]; []; []),
      "open-issues": []
    },
    "bad-pulls": { "pulls": [null] },
    "bad-prdata": ({ "pulls": default_pulls } + { "pr-data:1": {"reviews": [], "commits": [], "review_comments": []} }),
    "bad-open-pr-files": ({
      "pulls": default_pulls,
      "open-pr-files:2": [{"filename":"ai/a.sh"}],
      "open-pr-files:5": [],
      "open-issues": []
    } + default_pr_data),
    "bad-open-issues": ({ "pulls": [], "open-issues": [{"number":1}] })
  }' >"$contract_fixtures" || setup_fail "계약 고정 입력 생성"

# 고정 JSON 대역 수집기: 계약 형태 입력을 그대로 꺼내 주는 두 번째 구현체.
fixture_collector="$tmp/fixture-collector.sh"
cat >"$fixture_collector" <<'FIXTURE' || setup_fail "고정 JSON 대역 수집기"
#!/usr/bin/env bash
set -uo pipefail
if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then printf '고정 JSON 대역 수집기\n'; exit 0; fi
if [ -n "${TIL_STATS_FIXTURE_FAIL_RC:-}" ]; then
  printf 'fixture: 의도한 실패 (종료 코드 %s)\n' "$TIL_STATS_FIXTURE_FAIL_RC" >&2
  exit "$TIL_STATS_FIXTURE_FAIL_RC"
fi
scenario="${TIL_STATS_FIXTURE_SCENARIO:-default}"
case "${1:-}" in
  pulls) key="pulls" ;;
  pr-data) key="pr-data:$3" ;;
  open-pr-files) key="open-pr-files:$3" ;;
  open-issues) key="open-issues" ;;
  *) printf 'fixture: 알 수 없는 하위 명령: %s\n' "${1:-}" >&2; exit 3 ;;
esac
if ! jq -ce --arg s "$scenario" --arg k "$key" '.[$s][$k]' "$TIL_STATS_FIXTURES"; then
  printf 'fixture: 없는 시나리오이거나 항목: %s [%s]\n' "$key" "$scenario" >&2
  exit 4
fi
FIXTURE
chmod +x "$fixture_collector" || setup_fail "고정 JSON 대역 권한"

# 대역 수집기 시험에서 gh 가 불리지 않음을 확인하기 위한 gh 가림막(불리면 실패).
nogh="$tmp/nogh"
mkdir -p "$nogh" || setup_fail "gh 가림막 폴더"
cat >"$nogh/gh" <<'NOGH' || setup_fail "gh 가림막"
#!/usr/bin/env bash
printf 'gh 가 호출됐다: %s\n' "$*" >&2
exit 99
NOGH
chmod +x "$nogh/gh" || setup_fail "gh 가림막 권한"

# 오프라인 계산 시험용 입력: 이미 받아 둔 계약 JSON 만 있다(수집기 없이 compute_metrics 를 부른다).
compute="$tmp/compute"
mkdir -p "$compute/pr" || setup_fail "계산 시험 폴더"
jq -n '[{number:1, title:"오프라인", state:"MERGED", draft:false,
  created_at:"2026-12-20T00:00:00Z", merged_at:"2026-12-20T00:40:00Z", closed_at:"2026-12-20T00:40:00Z"}]' \
  >"$compute/analysis.json" || setup_fail "계산 시험 analysis.json"
jq -n '{reviews:[{submitted_at:null},{submitted_at:"2026-12-20T00:10:00Z"},{submitted_at:"2026-12-20T00:25:00Z"}],
  commits:[{committed_at:"2026-12-20T00:00:00Z"},{committed_at:"2026-12-20T00:20:00Z"}],
  review_comments:[{in_reply_to_id:null},{in_reply_to_id:201}],
  issue_comments:[{id:301},{id:302}]}' >"$compute/pr/1.json" || setup_fail "계산 시험 pr/1.json"

# gh 가 없는 jq 전용 PATH: 계산 단계가 수집기·gh·네트워크 없이 도는지 확인한다.
jq_only="$tmp/jqonly"
mkdir -p "$jq_only" || setup_fail "jq 전용 폴더"
for t in jq cat sed dirname; do
  ln -s "$(command -v "$t")" "$jq_only/$t" || setup_fail "jq 전용 도구 링크: $t"
done
if PATH="$jq_only" command -v gh >/dev/null 2>&1; then setup_fail "jq 전용 PATH 에 gh 가 있다"; fi

# 실행 권한이 없는 수집기 파일
not_exec="$tmp/not-exec-collector.sh"
printf '#!/usr/bin/env bash\n' >"$not_exec" || setup_fail "권한 시험 파일"
chmod -x "$not_exec" 2>/dev/null || true

# 표준 출력 계약(JSON 문서 하나) 위반을 내는 수집기들
multi_doc_collector="$tmp/multi-doc-collector.sh"
cat >"$multi_doc_collector" <<'MD' || setup_fail "다중 문서 수집기"
#!/usr/bin/env bash
case "${1:-}" in
  pulls) printf '[]\n[]\n' ;;
  open-issues) printf '[]\n' ;;
  *) printf '[]\n' ;;
esac
MD
chmod +x "$multi_doc_collector" || setup_fail "다중 문서 수집기 권한"
empty_collector="$tmp/empty-output-collector.sh"
cat >"$empty_collector" <<'EMPTY' || setup_fail "빈 출력 수집기"
#!/usr/bin/env bash
case "${1:-}" in
  pulls) : ;;
  *) printf '[]\n' ;;
esac
EMPTY
chmod +x "$empty_collector" || setup_fail "빈 출력 수집기 권한"

# ============================================================ given / when / then
failed=0
fail() { failed=1; printf '    - %s\n' "$1"; }
when_run() { "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?; }
# 기본 수집기(collectors/github-rest.sh) + 가짜 gh
when_stats() {
  env PATH="$bin:$PATH" TIL_STATS_MOCK_FIXTURES="$raw_fixtures" \
    bash "$til_stats" --repo mock/repo "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?
}
when_stats_scenario() {
  local sc="$1"; shift
  env PATH="$bin:$PATH" TIL_STATS_MOCK_FIXTURES="$raw_fixtures" TIL_STATS_MOCK_SCENARIO="$sc" \
    bash "$til_stats" --repo mock/repo "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?
}
when_stats_badjson() {
  env PATH="$bin:$PATH" TIL_STATS_MOCK_FIXTURES="$raw_fixtures" TIL_STATS_MOCK_BAD_JSON=1 \
    bash "$til_stats" --repo mock/repo "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?
}
# 고정 JSON 대역 수집기 주입(gh 가 불리면 실패하는 PATH)
when_fixture() {
  local sc="$1"; shift
  env PATH="$nogh:$PATH" TIL_STATS_FIXTURES="$contract_fixtures" TIL_STATS_FIXTURE_SCENARIO="$sc" \
    bash "$til_stats" --repo mock/repo --collector "$fixture_collector" "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?
}
when_fixture_fail() {
  local code="$1"; shift
  env PATH="$nogh:$PATH" TIL_STATS_FIXTURES="$contract_fixtures" TIL_STATS_FIXTURE_FAIL_RC="$code" \
    bash "$til_stats" --repo mock/repo --collector "$fixture_collector" "$@" >"$tmp/out" 2>"$tmp/err"; rc=$?
}
when_compute() {
  ( PATH="$jq_only"; . "$til_stats" || exit $?; tmp="$compute"; compute_metrics ) >"$compute/out" 2>"$compute/err"
  rc=$?
}
then_exit() { [ "$rc" -eq "$1" ] || { fail "종료 코드 $rc, 기대 $1"; sed 's/^/      | /' "$tmp/err"; }; }
then_stdout_has() { grep -qF -- "$1" "$tmp/out" || fail "표준 출력에 '$1' 없음"; }
then_stdout_lacks() { ! grep -qF -- "$1" "$tmp/out" || fail "표준 출력에 있으면 안 됨: '$1'"; }
then_stderr_has() { grep -qF -- "$1" "$tmp/err" || fail "표준 오류에 '$1' 없음"; }
then_err_or_out_has() { grep -qF -- "$1" "$tmp/err" "$tmp/out" || fail "표준 오류/출력에 '$1' 없음"; }

# ============================================================ 사용법·인자
case_help() {
  when_stats --help
  then_exit 0
  then_stdout_has "--exclude"
  then_stdout_has "--collector"
  then_stdout_has "Draft PR은 기본으로 모두 제외"
  then_stdout_has "종료 코드: 0 성공, 2 jq 처리·검증 실패, 3 사용법·환경 오류, 4 수집 실패"
}
case_unknown_argument() { when_stats --nope; then_exit 3; then_stderr_has "알 수 없는 인자"; }
case_repo_format() { when_stats --repo badrepo; then_exit 3; then_stderr_has "owner/repo"; }
case_since_format() { when_stats --since 2026/12/20; then_exit 3; then_stderr_has "YYYY-MM-DD"; }
case_exclude_missing_value() { when_stats --exclude; then_exit 3; then_stderr_has "--exclude 에 값이 없다"; }
case_exclude_non_numeric() { when_stats --exclude abc; then_exit 3; then_stderr_has "양의 정수"; }
case_exclude_zero() { when_stats --exclude 0; then_exit 3; then_stderr_has "양의 정수"; }
case_exclude_empty_item() { when_stats --exclude 1,,2; then_exit 3; then_stderr_has "빈 항목"; }
case_exclude_only_comma() { when_stats --exclude ,; then_exit 3; then_stderr_has "빈 항목"; }
case_collector_missing_value() { when_stats --collector; then_exit 3; then_stderr_has "--collector 에 값이 없다"; }
case_collector_file_missing() {
  when_stats --collector "$tmp/no-such-collector.sh"
  then_exit 3
  then_stderr_has "수집기 파일이 없다"
}
case_collector_not_executable() {
  when_stats --collector "$not_exec"
  then_exit 3
  then_stderr_has "실행 권한이 없다"
}

# ============================================================ 기본 보고서 (기본 수집기)
case_default_report() {
  when_stats
  then_exit 0
  then_stdout_has "# mock/repo 통계 (읽기 전용 · GitHub REST)"
  then_stdout_has "\`gh api --method GET\`만 사용, GraphQL 미사용"
  then_stdout_has "- PR 5건 조회 → ①·② 분석 대상 4건 (머지 3 · 열림 1 · 미병합 종료 0)"
  then_stdout_has "- 분석 제외: Draft(기본 제외) #2 · \`--exclude\` 없음 · \`--since\` 이전 없음"
  then_stdout_has "| #1 | 머지 | 12-20 00:00:00 | 12-20 00:10:00 | 12-20 00:40:00 | 10분 0초 | 30분 0초 |"
  then_stdout_has "| #5 | 열림 | 12-20 00:00:00 | — | — | 대기 중(리뷰 없음) | 대기 중 |"
  then_stdout_lacks "| #2 | 열림 |"
  then_stdout_has "- **생성 → 첫 제출 리뷰** (머지 3건): 중앙값 10분 0초 · 평균 11분 40초 · 최소 5분 0초 · 최대 20분 0초"
  then_stdout_has "- **첫 제출 리뷰 → 머지** (머지 3건): 중앙값 30분 0초 · 평균 26분 40초 · 최소 10분 0초 · 최대 40분 0초"
  then_stdout_has "| #1 | 머지 | 2 | 1 | 2 | 1 | 2 |"
  then_stdout_has "- 열린 PR 2건: #2 (Draft), #5"
  then_stdout_has "- 열린 이슈(PR 제외) 2건: #6, #7"
  then_stdout_has "| #2 | #5 | \`ai/a.sh\` |"
  then_stdout_has "명시적 의존 표기(\`선행 의존:\`·\`차단:\`·\`비차단:\`·\`depends on\`·\`blocked by\`): 2건 #5: \`차단: #6\` / #6: \`선행 의존: #5\`"
  then_stdout_has "참조 표기(\`Refs:\`·\`Closes:\` 등): 1건 #6: \`Refs: #1\`"
  then_stdout_has "제목의 상위·방향 표기(\`(#N 하위/방향)\`): 1건 #7 → #5 (열림)"
  then_stdout_has "열린 항목끼리 본문 \`#N\` 참조: 2쌍 — #5 → #6 · #6 → #5"
}

# ============================================================ --exclude
case_exclude_pr() {
  when_stats --exclude 3
  then_exit 0
  then_stdout_has "- 분석 제외: Draft(기본 제외) #2 · \`--exclude\` #3 · \`--since\` 이전 없음"
  then_stdout_has "①·② 분석 대상 3건 (머지 2 · 열림 1 · 미병합 종료 0)"
  then_stdout_lacks "| #3 | 머지"
  then_stdout_has "- **생성 → 첫 제출 리뷰** (머지 2건): 중앙값 15분 0초 · 평균 15분 0초 · 최소 10분 0초 · 최대 20분 0초"
}
case_exclude_space_list() {
  when_stats --exclude "3 4"
  then_exit 0
  then_stdout_has "- 분석 제외: Draft(기본 제외) #2 · \`--exclude\` #3, #4 · \`--since\` 이전 없음"
  then_stdout_lacks "| #4 | 머지"
}
case_exclude_repeat_dedup() {
  when_stats --exclude 3 --exclude=4 --exclude 3
  then_exit 0
  then_stdout_has "- 분석 제외: Draft(기본 제외) #2 · \`--exclude\` #3, #4 · \`--since\` 이전 없음"
}

# ============================================================ 대상 0건·실패
case_no_targets() {
  when_stats --since 2099-01-01
  then_exit 0
  then_stdout_has "①·② 분석 대상 0건 (머지 0 · 열림 0 · 미병합 종료 0)"
  then_stdout_has "- **생성 → 첫 제출 리뷰**: 머지된 분석 대상 PR 없음"
  then_stdout_has "- 머지된 분석 대상 PR이 없어 커밋·리뷰 왕복 집계를 계산하지 않는다."
}
case_api_error() {
  when_stats --repo broken/repo
  then_exit 4
  then_stderr_has "수집 실패"
  then_stderr_has "GitHub API 조회 실패"
}
case_bad_json() {
  when_stats_badjson
  then_exit 2
  then_stderr_has "검증 실패"
}
case_api_unknown_path() {
  # 가짜 gh 가 모르는 응답(종료 코드 1)을 내면 수집기가 4로 옮기고 til-stats 도 4로 멈춘다.
  when_stats_scenario no-such-scenario
  then_exit 4
  then_stderr_has "GitHub API 조회 실패"
  then_stderr_has "종료 코드 1"
}

# ============================================================ 병합 뒤 리뷰만 있는 PR
case_postmerge_review_row() {
  when_stats_scenario postmerge
  then_exit 0
  then_stdout_has "| #1 | 머지 | 12-20 00:00:00 | — | 12-20 00:40:00 | 리뷰 없음 | — |"
  then_stdout_has "- 리뷰 없이 머지된 PR: #1"
}
case_postmerge_review_not_in_stats() {
  when_stats_scenario postmerge
  then_exit 0
  then_stdout_has "- **생성 → 첫 제출 리뷰**: 머지된 분석 대상 PR 없음"
}
case_postmerge_review_activity_count() {
  when_stats_scenario postmerge
  then_exit 0
  then_stdout_has "| #1 | 머지 | 1 | — | 1 | 0 | 0 |"
}

# ============================================================ 수집기 교체(고정 JSON 대역)
# 같은 입력을 기본 수집기(GitHub REST + 가짜 gh)와 고정 JSON 대역에 넣었을 때 같은 보고서가 나와야 한다.
case_two_collectors_same_report() {
  when_stats
  then_exit 0
  sed -E -e 's/^- 생성: .*$/- 생성: <시각> (UTC) · 도구: <수집기>/' \
    -e 's/^# .* 통계 \(읽기 전용 · .*$/# <repo> 통계 (읽기 전용 · <수집기>)/' "$tmp/out" >"$tmp/report-rest.md"
  when_fixture default
  then_exit 0
  sed -E -e 's/^- 생성: .*$/- 생성: <시각> (UTC) · 도구: <수집기>/' \
    -e 's/^# .* 통계 \(읽기 전용 · .*$/# <repo> 통계 (읽기 전용 · <수집기>)/' "$tmp/out" >"$tmp/report-fixture.md"
  if ! diff -u "$tmp/report-rest.md" "$tmp/report-fixture.md" >"$tmp/diff.txt"; then
    fail "두 수집기의 보고서가 다르다"
    sed 's/^/      | /' "$tmp/diff.txt"
  fi
}
case_fixture_default_report() {
  when_fixture default
  then_exit 0
  then_stdout_has "- PR 5건 조회 → ①·② 분석 대상 4건 (머지 3 · 열림 1 · 미병합 종료 0)"
  then_stdout_has "| #1 | 머지 | 12-20 00:00:00 | 12-20 00:10:00 | 12-20 00:40:00 | 10분 0초 | 30분 0초 |"
}
# 주입한 수집기는 보고서 출처를 GitHub REST로 표기하지 않고 파일 이름·출처 미확인으로 적는다.
case_custom_collector_source_label() {
  when_fixture default
  then_exit 0
  then_stdout_has "# mock/repo 통계 (읽기 전용 · 수집기 fixture-collector.sh)"
  then_stdout_has "수집기 \`fixture-collector.sh\`(출처 미확인)"
  then_stdout_lacks "GitHub REST"
  then_stdout_lacks "gh api --method GET"
}
case_fixture_postmerge_report() {
  when_fixture postmerge
  then_exit 0
  then_stdout_has "| #1 | 머지 | 12-20 00:00:00 | — | 12-20 00:40:00 | 리뷰 없음 | — |"
  then_stdout_has "- 리뷰 없이 머지된 PR: #1"
  then_stdout_has "| #1 | 머지 | 1 | — | 1 | 0 | 0 |"
}
case_fixture_exclude() {
  when_fixture default --exclude 3
  then_exit 0
  then_stdout_has "- 분석 제외: Draft(기본 제외) #2 · \`--exclude\` #3 · \`--since\` 이전 없음"
  then_stdout_lacks "| #3 | 머지"
}

# ============================================================ 수집기 계약 검증·종료 코드
# 표준 출력은 JSON 문서 정확히 하나여야 한다: 두 문서("[]\n[]")는 계약 오류로 멈춘다.
case_contract_multiple_documents() {
  when_stats --collector "$multi_doc_collector"
  then_exit 2
  then_stderr_has "검증 실패: 수집기 pulls 응답"
}
# 빈 출력(문서 0개)도 계약 오류다.
case_contract_empty_output() {
  when_stats --collector "$empty_collector"
  then_exit 2
  then_stderr_has "검증 실패: 수집기 pulls 응답"
}
case_contract_bad_pulls() {
  when_fixture bad-pulls
  then_exit 2
  then_stderr_has "검증 실패: 수집기 pulls 응답"
}
case_contract_bad_prdata() {
  when_fixture bad-prdata
  then_exit 2
  then_stderr_has "검증 실패: 수집기 pr-data 응답 (#1)"
}
case_contract_bad_open_pr_files() {
  when_fixture bad-open-pr-files
  then_exit 2
  then_stderr_has "검증 실패: 수집기 open-pr-files 응답 (#2)"
}
case_contract_bad_open_issues() {
  when_fixture bad-open-issues
  then_exit 2
  then_stderr_has "검증 실패: 수집기 open-issues 응답"
}
case_collector_failure_4() {
  when_fixture_fail 4
  then_exit 4
  then_stderr_has "수집 실패 (하위 명령 pulls, 종료 코드 4)"
}
case_collector_failure_1_is_4() {
  when_fixture_fail 1
  then_exit 4
  then_stderr_has "수집 실패 (하위 명령 pulls, 종료 코드 1)"
}
case_collector_failure_2_is_2() {
  when_fixture_fail 2
  then_exit 2
  then_stderr_has "수집 실패 (하위 명령 pulls, 종료 코드 2)"
}
case_collector_failure_3_is_3() {
  when_fixture_fail 3
  then_exit 3
  then_stderr_has "수집 실패 (하위 명령 pulls, 종료 코드 3)"
}

# ============================================================ 오프라인 계산 경계
case_compute_without_collector() {
  rm -f "$compute/metrics.json" "$compute/metrics.jsonl"
  when_compute
  then_exit 0
  jq -e 'length == 1 and .[0].number == 1
         and .[0].wait_to_first_review_sec == 600
         and .[0].wait_first_review_to_merge_sec == 1800
         and .[0].commits_total == 2
         and .[0].commits_after_first_review == 1
         and .[0].reviews_submitted == 2
         and .[0].review_threads == 1
         and .[0].conversation_comments == 2' "$compute/metrics.json" >/dev/null \
    || fail "오프라인 지표 계산 결과가 기대와 다르다: $(cat "$compute/metrics.json" 2>/dev/null)"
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
