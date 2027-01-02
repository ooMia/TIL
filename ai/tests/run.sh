#!/usr/bin/env bash
# ai/scripts 의 검증 스크립트가 협업 문서의 규칙대로 동작하는지 확인한다.
# 대상: check-agent-header.sh (§1 신분 표시), check-allowed-paths.sh (§7 허용 경로),
#       check-frontmatter.py (md frontmatter 문법. 사례와 함께 이 저장소의 실제 md 도 검사한다),
#       works.py (작업 기록의 형식과 목록. 실제 ai/works 와 일부러 망가뜨린 사본을 검사한다)
# 사례는 PR #1 리뷰에서 손으로 확인했던 경우와 그때 찾은 결함(큰 입력의 SIGPIPE,
# 한글 경로, 이름 바꾸기 우회, 입력 되풀이 출력)을 옮긴 것이다.
# 사용: ai/tests/run.sh      종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
header="$root/scripts/check-agent-header.sh"
paths="$root/scripts/check-allowed-paths.sh"
frontmatter="$root/scripts/check-frontmatter.py"
works="$root/scripts/works.py"
# 임시 폴더를 못 만들면 이후 파일 작업이 엉뚱한 경로로 가지 않게 다른 작업 없이 멈춘다.
tmp="$(mktemp -d)" && [ -n "$tmp" ] && [ -d "$tmp" ] || { printf '준비 실패: 임시 폴더\n' >&2; exit 2; }
# 실행하는 사람의 Git 전역·시스템 설정(전역 ignore, 템플릿 등)이 결과를 바꾸지 않게 격리한다.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
cleanup() { [ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"; }
trap cleanup EXIT

pass=0
fail=0
# 준비 명령이 실패하면 사례 결과를 믿을 수 없으니 바로 멈춘다.
setup_fail() { printf '준비 실패: %s\n' "$1" >&2; exit 2; }
# expect <이름> <기대 종료 코드> <명령...>
expect() {
  local name="$1" want="$2"; shift 2
  "$@" >"$tmp/out" 2>"$tmp/err"
  local got=$?
  if [ "$got" -eq "$want" ]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf '실패: %s (기대 %s, 실제 %s)\n' "$name" "$want" "$got"
    sed 's/^/  | /' "$tmp/err"
  fi
}
# 표준 입력으로 문자열을 넘겨 header 를 실행한다.
header_stdin() { printf '%b' "$1" | "$header"; }

# --- §1 check-agent-header.sh ---
# 등록부의 첫 파일을 고른다. ls | head 파이프는 큰 목록에서 SIGPIPE 함정이 있어 쓰지 않는다.
registered=""
for f in "$root/agents/"*.md; do [ -f "$f" ] && registered="$(basename "$f" .md)" && break; done
[ -n "$registered" ] || setup_fail "등록된 에이전트 파일이 없다"

expect "헤더: 정상"                0 header_stdin "agent: $registered\n\n본문\n"
expect "헤더: CRLF 줄바꿈"         0 header_stdin "agent: $registered\r\n본문\r\n"
expect "헤더: 끝 줄바꿈 없음"      0 header_stdin "agent: $registered"
# 앞 빈 줄 사례는 스크립트 머리 주석의 현재 규칙("첫 번째 비어 있지 않은 줄")을 확인한다.
# §1의 "첫 줄"이 물리적 첫 줄인지는 이 테스트가 정하지 않는다.
expect "헤더: 앞 빈 줄"            0 header_stdin "\n  \nagent: $registered\n"
expect "헤더: 앞 공백"             1 header_stdin " agent: $registered\n"
expect "헤더: 대문자 id"           1 header_stdin "agent: Claude\n"
expect "헤더: 1자 id"              1 header_stdin "agent: a\n"
expect "헤더: 33자 id"             1 header_stdin "agent: a$(printf 'b%.0s' $(seq 32))\n"
expect "헤더: 경로 문자"           1 header_stdin "agent: ../x\n"
expect "헤더: 표시 없음"           1 header_stdin "본문만\n"
expect "헤더: 빈 입력"             1 header_stdin ""
expect "헤더: 공백만"              1 header_stdin "  \n\t\n"
expect "헤더: 미등록 id"           2 header_stdin "agent: not-registered-id\n"

printf 'agent: %s\n본문\n' "$registered" >"$tmp/body.txt"
expect "헤더: 파일 인자"           0 "$header" "$tmp/body.txt"
expect "헤더: 없는 파일"           3 "$header" "$tmp/missing.txt"
expect "헤더: 인자 두 개"          3 "$header" "$tmp/body.txt" "$tmp/body.txt"

mkdir -p "$tmp/noreg/scripts"
cp "$header" "$tmp/noreg/scripts/"
expect "헤더: 등록부 폴더 없음"    3 "$tmp/noreg/scripts/check-agent-header.sh" "$tmp/body.txt"

# 큰 입력: 파이프 뒤 단계가 먼저 끝나면 SIGPIPE(141)로 오판하던 결함
{ printf 'agent: %s\n' "$registered"; head -c 120000 /dev/zero | tr '\0' 'x'; printf '\n'; } >"$tmp/big.txt"
expect "헤더: 120KB 입력"          0 "$header" "$tmp/big.txt"
{ printf 'agent: %s\n' "$registered"; for _ in $(seq 300); do printf '가%.0s' $(seq 100); printf '\n'; done; } >"$tmp/korean.txt"
expect "헤더: 한글 3만 자 입력"    0 "$header" "$tmp/korean.txt"

# 실패 메시지가 입력을 되풀이하지 않는지: 제어 문자가 터미널로 나가면 안 된다
expect "헤더: 제어 문자 첫 줄"     1 header_stdin "agent: x\033[31mred\n"
if grep -q $'\033' "$tmp/err"; then
  fail=$((fail + 1)); printf '실패: 헤더 오류 메시지에 입력의 제어 문자가 나왔다\n'
else
  pass=$((pass + 1))
fi

# --- §7 check-allowed-paths.sh ---
repo="$tmp/repo"
g() { git -C "$repo" -c user.name=test -c user.email=test@example.invalid -c commit.gpgsign=false "$@"; }
new_repo() {
  rm -rf -- "$repo"
  mkdir -p "$repo/ai/scripts" || setup_fail "임시 저장소 폴더"
  git init -q --template= -b main "$repo" || setup_fail "git init"
  cp "$paths" "$repo/ai/scripts/" || setup_fail "스크립트 복사"
  printf 'readme\n' >"$repo/README.md"
  { g add -A && g commit -q -m base && g checkout -q -b work; } || setup_fail "기준 커밋"
}
# 사례 준비용 커밋. 실패하면 멈춘다.
commit_all() { { g add -A && g commit -q -m c; } || setup_fail "사례 커밋"; }
run_paths() { (cd "$repo" && ./ai/scripts/check-allowed-paths.sh "$@"); }

new_repo
expect "경로: 변경 없음"           0 run_paths main
printf 'x\n' >"$repo/ai/note.md"; commit_all
expect "경로: ai/ 안만"            0 run_paths main
printf 'x\n' >"$repo/ai/한글 메모.md"; commit_all
expect "경로: ai/ 안 한글 파일"    0 run_paths main
expect "경로: 없는 기준"           3 run_paths no-such-base
# grep 오류(종료 코드 2)를 "밖 경로 없음"으로 덮던 결함
mkdir -p "$tmp/shim" && printf '#!/bin/sh\nexit 2\n' >"$tmp/shim/grep" && chmod +x "$tmp/shim/grep" || setup_fail "grep 대역"
run_paths_badgrep() { (cd "$repo" && PATH="$tmp/shim:$PATH" ./ai/scripts/check-allowed-paths.sh "$@"); }
expect "경로: grep 오류"           3 run_paths_badgrep main
grep -q '거르지 못했다' "$tmp/err" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: grep 오류가 다른 종료 코드 3 사유와 구분되지 않는다\n'; }

new_repo
mkdir -p "$repo/.github/workflows"
printf 'name: sample\n' >"$repo/.github/workflows/sample.yml"; commit_all
expect "경로: .github/workflows/ 허용" 0 run_paths main

new_repo
mkdir -p "$repo/.github"
printf '# owners\n' >"$repo/.github/CODEOWNERS"; commit_all
expect "경로: .github/CODEOWNERS 허용" 0 run_paths main

new_repo
printf 'x\n' >"$repo/ai/note.md"
mkdir -p "$repo/.github/workflows"
printf 'name: sample\n' >"$repo/.github/workflows/sample.yml"
commit_all
expect "경로: ai/ + .github/ 혼합 허용" 0 run_paths main

new_repo
printf 'x\n' >"$repo/top.md"; commit_all
expect "경로: 최상위 파일"         1 run_paths main
grep -q 'top.md' "$tmp/err" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 밖 경로가 메시지에 없다\n'; }

new_repo
printf 'x\n' >"$repo/한글.md"; commit_all
expect "경로: 밖의 한글 파일"      1 run_paths main
grep -q '한글.md' "$tmp/err" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 한글 경로가 이스케이프됐다\n'; }

new_repo
printf 'x\n' >"$repo/aix.md"; commit_all
expect "경로: ai 로 시작하는 밖 파일" 1 run_paths main

new_repo
mkdir -p "$repo/.github-fake"
printf 'x\n' >"$repo/.github-fake/a.md"; commit_all
expect "경로: .github-fake/ 차단" 1 run_paths main

new_repo
printf 'x\n' >>"$repo/README.md"; commit_all
expect "경로: README.md 차단" 1 run_paths main

new_repo
printf 'x\n' >"$repo/AGENTS.md"; commit_all
expect "경로: AGENTS.md 차단" 1 run_paths main

new_repo
g mv README.md ai/MOVED.md || setup_fail "이동"; g commit -q -m c || setup_fail "이동 커밋"
expect "경로: 밖에서 ai/ 로 이동"  1 run_paths main

new_repo
{ g checkout -q --orphan lone && g commit -q -m lone --allow-empty; } || setup_fail "orphan 브랜치"
expect "경로: 공통 조상 없음"      3 run_paths main

# --- check-frontmatter.py ---
# 이 검사는 PR 차단용이라 Python 이 없을 때 조용히 건너뛰지 않는다.
# Windows 의 python3 는 실행되지 않는 스토어 바로가기일 수 있어 실제로 돌려 보고 고른다.
py=""
for c in python3 python; do
  "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1 && py="$c" && break
done
[ -n "$py" ] || setup_fail "frontmatter 검사에 Python 3.8 이상이 필요하다"
# fm <이름> <기대 종료 코드> <파일 내용(printf %b)>
fm() {
  printf '%b' "$3" >"$tmp/fm.md" || setup_fail "frontmatter 사례 파일"
  expect "frontmatter: $1" "$2" "$py" -B "$frontmatter" "$tmp/fm.md"
}
# 통과
fm "일반 문자열"             0 '---\nname: foo\ndescription: 평범한 설명, URL https://a.b/c#d 포함\n---\n본문\n'
fm "큰따옴표 안 콜론"        0 '---\ndescription: "a: b"\n---\n'
fm "따옴표 이스케이프"       0 '---\na: "x \\"y\\": z"\nb: '"'it''s: ok'"'  # 주석\n---\n'
fm ">- 멀티라인"             0 '---\ndescription: >-\n  foo: bar # baz\n\n  둘째 문단\nname: x\n---\n'
fm "중첩 목록"               0 '---\nrefs:\n  - doc: a.md\n    scope: x\n  - doc: b.md\ntags:\n- a\n- b\nempty: []\nnone:\n---\n'
fm "frontmatter 없음"        0 '# 제목\n\ndescription: foo: bar\n'
fm "본문의 콜론과 구분선"    0 '---\nname: x\n---\nfoo: bar: baz\n\n---\n- "열린 따옴표\n'
fm "빈 문서"                 0 ''
fm "빈 frontmatter"          0 '---\n---\n본문\n'
fm "CRLF 와 BOM"             0 '\xef\xbb\xbf---\r\nname: x\r\n---\r\n본문\r\n'
# 실패
fm "따옴표 없는 콜론"        1 '---\nname: x\ndescription: foo: bar\n---\n'
grep -q 'fm.md:3:' "$tmp/err" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: frontmatter 오류에 파일 기준 줄 번호가 없다\n'; }
fm "콜론으로 끝나는 값"      1 '---\ndescription: foo:\n---\n'
fm "닫히지 않은 큰따옴표"    1 '---\ndescription: "foo\n---\n'
fm "닫히지 않은 작은따옴표"  1 '---\ndescription: '"'foo\n---\n"
fm "따옴표 뒤 남은 글자"     1 '---\ndescription: "foo" bar\n---\n'
fm "잘못된 이스케이프"       1 '---\ndescription: "C:\\\\dir \\d"\n---\n'
fm "들여쓴 키"               1 '---\nname: x\n  description: y\n---\n'
fm "어긋난 중첩 들여쓰기"    1 '---\na:\n    b: x\n  c: y\n---\n'
fm "탭 들여쓰기"             1 '---\na:\n\tb: x\n---\n'
fm "값 뒤의 탭"              1 '---\na: |\t\n  x\n---\n'
fm "없는 날짜"               1 '---\ndate: 2026-13-45\n---\n'
fm "단독 등호"               1 '---\na: =\n---\n'
fm "블록 스칼라 들여쓰기 부족" 1 '---\na: >-\n    x\n  y\n---\n'
fm "주석으로 잘리는 값"      1 '---\ndescription: foo #bar\n---\n'
for c in '*' '&' '!' '@' '[' '{' '`' '%' '|' '>' '- ' '? '; do
  fm "선행 특수문자 $c"      1 "---\ndescription: ${c}foo\n---\n"
done
fm "중복 키"                 1 '---\na: x\na: y\n---\n'
fm "최상위 목록"             1 '---\n- a\n---\n'
fm "콜론 뒤 공백 없음"       1 '---\nname:x\n---\n'
fm "닫는 구분선 없음"        1 '---\nname: x\n본문\n'
expect "frontmatter: 없는 파일" 3 "$py" -B "$frontmatter" "$tmp/missing.md"
# 인자 없이: git 이 아는 md 를 모두 찾는다. 한글 경로와 아직 커밋하지 않은 파일도 포함한다.
new_repo
cp "$frontmatter" "$repo/ai/scripts/" || setup_fail "frontmatter 스크립트 복사"
run_fm() { (cd "$repo" && "$py" -B ai/scripts/check-frontmatter.py); }
expect "frontmatter: 저장소 전체 정상" 0 run_fm
printf -- '---\na: b: c\n---\n' >"$repo/ai/한글 메모.md"
expect "frontmatter: 커밋 전 한글 파일" 1 run_fm
grep -q '한글 메모.md:2:' "$tmp/err" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: frontmatter 오류에 한글 경로가 없다\n'; }
# 이 저장소의 실제 문서. 여기서 실패하면 해당 문서를 고친다.
expect "frontmatter: 이 저장소의 모든 md" 0 "$py" -B "$frontmatter"

# --- works.py ---
# 실제 작업 파일. 경고는 통과로 보되, 무엇을 정리해야 하는지 보이게 그대로 출력한다.
expect "작업 기록: 실제 ai/works" 0 "$py" -B "$works" check
grep '^경고' "$tmp/err"
work_dir="$tmp/worksroot/works"
# 가장 간단한 정상 파일. 다른 에이전트가 쓸 만한 한 줄 목록과 따옴표 없는 값도 함께 확인한다.
work_ok='id: first
title: 첫 작업  # 주석
aliases: [하나, "둘, 셋"]
form: tool
domain: [web]
problem: [automate, connect]
context: [personal, solo]
period: {start: 2024-07}
summary: "한 문장이다."
records:
  - title: 도구 저장소
    kind: code
    url: https://github.com/example/tool
    private: true
    checked: null
  - title: "안내"
    kind: document
    url: "ai/works/README.md"
    private: false
    checked: 2026-01-02'
work_reset() {
  rm -rf -- "$tmp/worksroot"
  { mkdir -p "$work_dir" && printf '%s\n' "$work_ok" >"$work_dir/first.yaml"; } || setup_fail "작업 기록 사례"
}
said() { grep -qF -- "$2" "$tmp/$3" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 작업 기록 "%s" 메시지에 "%s" 이 없다\n' "$1" "$2"; }; }
work_reset
expect "작업 기록: 목록이 없어도 통과" 0 "$py" -B "$works" check "$work_dir"
said "목록 없음" "목록이 작업 파일과 다르다" err
expect "작업 기록: 목록 만들기"       0 "$py" -B "$works" build "$work_dir"
expect "작업 기록: 새 목록"           0 "$py" -B "$works" check "$work_dir"
said "새 목록" "경고 0개" out
grep -qF '[도구 저장소](https://github.com/example/tool) (비공개, 확인 안 함)' "$tmp/worksroot/records/web.md" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 분야별 목록에 비공개 표시가 없다\n'; }
grep -qF '[records/web.md](records/web.md)' "$tmp/worksroot/RECORDS.md" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: RECORDS.md 에 분야별 목록 링크가 없다\n'; }
grep -qF '[도구 저장소](https://github.com/example/tool)' "$tmp/worksroot/RECORDS.md" && { fail=$((fail + 1)); printf '실패: RECORDS.md 에 기록 링크가 남아 슬림하지 않다\n'; } || pass=$((pass + 1))
printf '%s\n' "${work_ok/id: first/id: second}" | sed 's/첫 작업/둘째 작업/' >"$work_dir/second.yaml"
expect "작업 기록: 파일만 더한 PR은 통과" 0 "$py" -B "$works" check "$work_dir"
said "겹치는 다른 이름" "이름이 겹친다" err
printf '%s\n' "${work_ok/id: first/id: second}" >"$work_dir/second.yaml"
expect "작업 기록: 같은 제목"         1 "$py" -B "$works" check "$work_dir"
expect "작업 기록: 위반이 있으면 목록을 만들지 않음" 1 "$py" -B "$works" build "$work_dir"
expect "작업 기록: 없는 폴더"         3 "$py" -B "$works" check "$tmp/missing"
expect "작업 기록: 틀린 사용법"       2 "$py" -B "$works" fix
# broken <이름> <바꿀 문자열> <새 문자열> <기대 메시지 일부>: 정상 파일에서 한 곳만 망가뜨린다.
broken() {
  local text="${work_ok/"$2"/"$3"}"
  [ "$text" != "$work_ok" ] || setup_fail "작업 기록 사례가 바뀌지 않았다: $1"
  work_reset
  printf '%s\n' "$text" >"$work_dir/first.yaml" || setup_fail "작업 기록 사례"
  expect "작업 기록: $1" 1 "$py" -B "$works" check "$work_dir"
  said "$1" "$4" err
}
broken "파일 이름과 다른 id"  'id: first' 'id: other'                       '파일 이름과 같아야'
broken "빠진 필수 필드"       'summary: "한 문장이다."' ''                  '필수 필드가 없거나'
broken "모르는 필드"          'period:' 'date:'                             '모르는 필드'
broken "없는 form"            'form: tool' 'form: app'                      'form 에 없는 값'
broken "없는 domain"          'domain: [web]' 'domain: [web, frontend]'     'domain 에 없는 값'
broken "분야 넷"              'domain: [web]' 'domain: [web, infra, data, ml]' '3개까지'
broken "같은 값 두 번"        'domain: [web]' 'domain: [web, web]'          '같은 값이 두 번'
broken "예전 형식"            'form: tool' 'type: software'                 'type 과 fields 는 없어졌다'
broken "빠진 problem"         'problem: [automate, connect]' ''             'problem 이(가) 없다'
broken "이력에 문제"          'form: tool' 'form: record'                   'problem 을 적지 않는다'
broken "혼자인지 모름"        '[personal, solo]' '[personal]'               'solo 나 team'
broken "팀인데 역할 없음"     '[personal, solo]' '[personal, team]'         'role 이(가) 없다'
broken "혼자인데 역할"        '[personal, solo]' $'[personal, solo]\nrole: "전부"' 'role 을 적지 않는다'
broken "적고도 확인 필요"     '[personal, solo]' $'[personal, solo]\nunverified: [period]' 'unverified 에서 지운다'
broken "없는 확인 필요 이름"  '[personal, solo]' $'[personal, solo]\nunverified: [title]' '적을 수 없는 이름'
broken "없는 kind"            'kind: code' 'kind: pdf'                      'kind 는'
broken "잘못된 period"        '2024-07' '2024-13'                           'YYYY-MM'
broken "private 이 문자열"    'private: true' 'private: "yes"'              'private 은'
broken "빠진 private"         '    private: true' ''                        '필수 필드가 없다: private'
broken "없는 날짜"            '2026-01-02' '2026-02-30'                     'checked 는'
broken "주소를 쓴 title"      'title: 도구 저장소' 'title: "https://a.example/"' '보여 줄 글'
broken "없는 저장소 파일"     'ai/works/README.md' 'ai/works/missing.md'    '없는 경로'
broken "https 가 아닌 주소"   'https://github.com/example/tool' 'http://example.com/' 'https 주소'
broken "토큰이 든 주소"       'example/tool' 'example/tool?X-Amz-Signature=abc' '토큰이나 서명'
broken "이메일"               '한 문장이다.' 'someone@example.com'          '이메일'
broken "비밀값 모양"          '한 문장이다.' 'ghp_abcdefghijklmnopqrstuv'   '비밀값'
broken "읽을 수 없는 YAML"    'title: 첫 작업' 'title: 첫: 작업'            '큰따옴표로 감싼다'
broken "같은 키 두 번"        'form: tool' 'title: 또'                   '같은 키'

# --- works.py: 비공개 필터·3단 목록·질의 ---
# has/lacks/file_has/file_lacks: $tmp/out·$tmp/err 또는 파일에 문자열이 있는지 본다.
has() { grep -qF -- "$2" "$tmp/$3" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 작업 기록 "%s" 출력에 "%s" 가 없다\n' "$1" "$2"; }; }
lacks() { grep -qF -- "$2" "$tmp/$3" && { fail=$((fail + 1)); printf '실패: 작업 기록 "%s" 출력에 "%s" 가 있으면 안 된다\n' "$1" "$2"; } || pass=$((pass + 1)); }
file_has() { grep -qF -- "$3" "$2" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: %s 파일에 "%s" 가 없다\n' "$1" "$3"; }; }
file_lacks() { grep -qF -- "$3" "$2" && { fail=$((fail + 1)); printf '실패: %s 파일에 "%s" 가 있으면 안 된다\n' "$1" "$3"; } || pass=$((pass + 1)); }

# 비공개 규칙(블랙리스트) 사례._url 과 _private 만 바꿔 한 작업 파일을 만든다.
bl_dir="$tmp/blroot/works"
bl_work() {
  rm -rf -- "$tmp/blroot"; mkdir -p "$bl_dir" || setup_fail "비공개 규칙 사례"
  printf '%s\n' "id: black" "title: \"비공개 규칙 시험\"" "form: tool" "domain: [web]" "problem: [connect]" "context: [personal, solo]" "unverified: [period]" \
    "summary: \"규칙에 걸리는 주소를 적어 본다.\"" "records:" "  - title: \"시험 기록\"" \
    "    kind: note" "    url: \"$1\"" "    private: $2" "    checked: 2026-01-02" >"$bl_dir/black.yaml" || setup_fail "비공개 규칙 사례 파일"
}
bl_work "https://chatgpt.com/c/abc" false
expect "비공개 규칙: chatgpt 대화" 1 "$py" -B "$works" check "$bl_dir"
said "비공개 규칙: chatgpt 대화" "비공개 URL 규칙에 걸리는데 private: false" err
bl_work "https://app.notion.com/p/abc" false
expect "비공개 규칙: notion 페이지" 1 "$py" -B "$works" check "$bl_dir"
bl_work "https://www.notion.so/abc" false
expect "비공개 규칙: notion.so" 1 "$py" -B "$works" check "$bl_dir"
bl_work "https://github.com/users/someone/projects/3" false
expect "비공개 규칙: github projects" 1 "$py" -B "$works" check "$bl_dir"
bl_work "https://chatgpt.com/c/abc" true
expect "비공개 규칙: private true 는 통과" 0 "$py" -B "$works" check "$bl_dir"
# _visibility.json 이 있으면 기본 규칙 대신 그것을 쓴다. 잘못된 파일은 위반이다.
bl_work "https://secret.example/doc" false
expect "비공개 규칙: 기본 규칙 밖 주소는 통과" 0 "$py" -B "$works" check "$bl_dir"
printf '%s\n' '{"private_url_patterns": ["^https?://secret\\.example/"]}' >"$bl_dir/_visibility.json"
expect "비공개 규칙: _visibility.json 규칙" 1 "$py" -B "$works" check "$bl_dir"
said "비공개 규칙: _visibility.json 규칙" "비공개 URL 규칙에 걸리는데 private: false" err
printf '%s\n' '{"private_url_patterns": ["("]}' >"$bl_dir/_visibility.json"
expect "비공개 규칙: 잘못된 정규식" 1 "$py" -B "$works" check "$bl_dir"
said "비공개 규칙: 잘못된 정규식" "정규식이 아니다" err
printf 'not json\n' >"$bl_dir/_visibility.json"
expect "비공개 규칙: 잘못된 JSON" 1 "$py" -B "$works" check "$bl_dir"
printf '%s\n' '{"private_url_patterns": "^https"}' >"$bl_dir/_visibility.json"
expect "비공개 규칙: 목록이 아닌 규칙" 1 "$py" -B "$works" check "$bl_dir"

# 질의·공개 목록용 사본. 작업 3개(알파 web+agents/highlight, 베타 infra, 감마 education), 기록 8개(공개 5, 비공개 3).
qroot="$tmp/qroot"
qdir="$qroot/works"
q_reset() {
  rm -rf -- "$qroot"; mkdir -p "$qdir" || setup_fail "질의 사본 폴더"
  cat >"$qdir/alpha-work.yaml" <<'YAML'
id: alpha-work
title: "알파 작업"
aliases: ["알파별칭"]
form: tool
domain: [web, agents]
tech: [python]
problem: [connect]
context: [personal, solo]
unverified: [period]
summary: "검색용 요약 알파이다."
highlight: true
records:
  - title: "공개 코드"
    kind: code
    url: "https://github.com/example/alpha"
    private: false
    checked: "2026-01-02"
  - title: "ChatGPT 대화"
    kind: note
    url: "https://chatgpt.com/c/1234-abcd"
    private: true
    checked: "2026-01-02"
  - title: "비공개 저장소 코드"
    kind: code
    url: "https://github.com/ExampleOrg/secret-tool/tree/abc"
    private: false
    checked: "2026-01-02"
  - title: "로컬 캐시 저장소 코드"
    kind: code
    url: "https://github.com/ExampleOrg/secret-one/tree/abc"
    private: false
    checked: "2026-01-02"
YAML
  cat >"$qdir/beta-work.yaml" <<'YAML'
id: beta-work
title: "베타 문제 해결"
aliases: ["beta"]
form: fix
domain: [infra]
problem: [diagnose]
context: [class, team]
unverified: [period, role]
summary: "인프라 문제를 풀었다."
records:
  - title: "공개 결정 글"
    kind: decision
    url: "https://example.org/beta-decision"
    private: false
    checked: null
  - title: "비공개 메모"
    kind: note
    url: "https://example.org/private-note"
    private: true
    checked: "2026-01-03"
YAML
  cat >"$qdir/gamma-work.yaml" <<'YAML'
id: gamma-work
title: "감마 문서"
form: service
domain: [education]
problem: [learn]
context: [personal, solo]
unverified: [period]
summary: "학습 문서를 만들었다."
records:
  - title: "감마 기록 제목"
    kind: article
    url: "https://example.org/gamma-article"
    private: false
    checked: "2026-01-03"
  - title: "공개 아닌 문서"
    kind: document
    url: "https://example.org/private-doc"
    private: true
    checked: "2026-01-03"
YAML
  [ -f "$qdir/gamma-work.yaml" ] || setup_fail "질의 사본 파일"
}
q_reset
expect "분야별 목록: 없으면 경고" 0 "$py" -B "$works" check "$qdir"
said "분야별 목록: 없으면 경고" "records/web.md" err
expect "분야별 목록: 만들기" 0 "$py" -B "$works" build "$qdir"
expect "분야별 목록: 다시 검사" 0 "$py" -B "$works" check "$qdir"
said "분야별 목록: 다시 검사" "경고 0개" out
expect "분야별 목록: RECORDS.md" 0 test -f "$qroot/RECORDS.md"
expect "분야별 목록: records/web.md" 0 test -f "$qroot/records/web.md"
expect "분야별 목록: records/infra.md" 0 test -f "$qroot/records/infra.md"
expect "분야별 목록: records/education.md" 0 test -f "$qroot/records/education.md"
expect "색인: build 가 만든다" 0 test -f "$qdir/works.index.json"
file_has "메인 뷰: 요약 수치" "$qroot/RECORDS.md" "작업 3개, 기록 8개 (공개 5개, 비공개 3개)"
file_has "메인 뷰: web 링크" "$qroot/RECORDS.md" "[records/web.md](records/web.md)"
file_has "메인 뷰: infra 링크" "$qroot/RECORDS.md" "| 서버와 네트워크 | 1 | 2 | 1 | 1 | [records/infra.md](records/infra.md) |"
file_has "메인 뷰: 대표 작업" "$qroot/RECORDS.md" "**알파 작업**"
file_lacks "메인 뷰: 슬림" "$qroot/RECORDS.md" "https://example.org/beta-decision"
[ "$(wc -l <"$qroot/RECORDS.md")" -lt 30 ] && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: RECORDS.md 가 슬림하지 않다 (%s줄)\n' "$(wc -l <"$qroot/RECORDS.md")"; }
file_has "분야 뷰 web: 작업 행" "$qroot/records/web.md" "**알파 작업**<br>[alpha-work](../works/alpha-work.yaml)"
file_has "분야 뷰 web: 공개 링크" "$qroot/records/web.md" "[공개 코드](https://github.com/example/alpha)"
file_has "분야 뷰 web: 비공개 표시" "$qroot/records/web.md" "[ChatGPT 대화](https://chatgpt.com/c/1234-abcd) (비공개)"
file_has "분야 뷰 infra" "$qroot/records/infra.md" "**베타 문제 해결**"
file_has "분야 뷰 education" "$qroot/records/education.md" "**감마 문서**"
file_lacks "분야 뷰 web: 다른 분야 없음" "$qroot/records/web.md" "**베타 문제 해결**"
printf 'x\n' >>"$qroot/records/web.md"
expect "분야별 목록: 어긋나면 경고" 0 "$py" -B "$works" check "$qdir"
said "분야별 목록: 어긋남" "목록이 작업 파일과 다르다" err
expect "분야별 목록: 다시 만들기" 0 "$py" -B "$works" build "$qdir"

# query: 필터·조합·통계·출력 형식
expect "질의: 전체 json" 0 "$py" -B "$works" query "$qdir" --format json
has "질의: 전체 작업 3" '"works": 3' out
has "질의: 전체 기록 8" '"records": 8' out
expect "질의: --public" 0 "$py" -B "$works" query "$qdir" --public --format json
has "질의: --public 기록 5" '"records": 5' out
lacks "질의: --public 비공개 기록" 'ChatGPT 대화' out
lacks "질의: --public 비공개 메모" '비공개 메모' out
lacks "질의: --public 비공개 문서" '공개 아닌 문서' out
has "질의: --public 공개는 남는다" '공개 코드' out
expect "질의: --field web" 0 "$py" -B "$works" query "$qdir" --field web --format json
has "질의: --field web 작업 1" '"works": 1' out
has "질의: --field web alpha" 'alpha-work' out
lacks "질의: --field web beta 없음" 'beta-work' out
expect "질의: --field 보여 줄 이름" 0 "$py" -B "$works" query "$qdir" --field "AI 에이전트" --format json
has "질의: --field 보여 줄 이름 alpha" 'alpha-work' out
lacks "질의: --field 보여 줄 이름 beta 없음" 'beta-work' out
expect "질의: --type problem-solving" 0 "$py" -B "$works" query "$qdir" --type problem-solving --format json
has "질의: --type beta" 'beta-work' out
lacks "질의: --type alpha 없음" 'alpha-work' out
expect "질의: --kind code" 0 "$py" -B "$works" query "$qdir" --kind code --format json
has "질의: --kind code 작업 1" '"works": 1' out
has "질의: --kind code 기록 3" '"records": 3' out
lacks "질의: --kind code 다른 종류 없음" 'ChatGPT 대화' out
expect "질의: --highlight" 0 "$py" -B "$works" query "$qdir" --highlight --format json
has "질의: --highlight alpha" 'alpha-work' out
lacks "질의: --highlight beta 없음" 'beta-work' out
expect "질의: --search 다른 이름" 0 "$py" -B "$works" query "$qdir" --search "알파별칭" --format json
has "질의: --search 다른 이름 alpha" '"records": 4' out
expect "질의: --search 기록 제목" 0 "$py" -B "$works" query "$qdir" --search "감마 기록 제목" --format json
has "질의: --search 기록 제목 1개" '"records": 1' out
has "질의: --search 기록 제목 gamma" 'gamma-work' out
lacks "질의: --search 기록 제목 다른 기록 없음" '공개 아닌 문서' out
expect "질의: 조합" 0 "$py" -B "$works" query "$qdir" --public --field web --type software --kind code --search "알파" --format json
has "질의: 조합 기록 3" '"records": 3' out
tab="$(printf '\t')"
expect "질의: --stats table" 0 "$py" -B "$works" query "$qdir" --stats
has "질의: 통계 작업 3" "작업${tab}3" out
has "질의: 통계 기록 8" "기록${tab}8" out
has "질의: 통계 공개 5" "공개${tab}5" out
has "질의: 통계 비공개 3" "비공개${tab}3" out
has "질의: 통계 분야 웹" "웹${tab}1${tab}4" out
expect "질의: --stats json" 0 "$py" -B "$works" query "$qdir" --stats --format json
has "질의: 통계 json 작업" '"works": 3' out
has "질의: 통계 json 비공개" '"private": 3' out
expect "질의: --stats md" 0 "$py" -B "$works" query "$qdir" --stats --format md
has "질의: 통계 md 웹" '| 웹 | 1 | 4 | 3 | 1 |' out
expect "질의: --stats --public" 0 "$py" -B "$works" query "$qdir" --stats --public --format json
has "질의: 통계 --public 공개 5" '"public": 5' out
has "질의: 통계 --public 비공개 0" '"private": 0' out
expect "질의: --format md" 0 "$py" -B "$works" query "$qdir" --search "알파" --format md
has "질의: md 작업 행" '| **알파 작업**<br>[alpha-work](ai/works/alpha-work.yaml) |' out
has "질의: md 공개 링크" '[공개 코드](https://github.com/example/alpha)' out
has "질의: md 비공개 표시" '[ChatGPT 대화](https://chatgpt.com/c/1234-abcd) (비공개)' out
expect "질의: --format table" 0 "$py" -B "$works" query "$qdir" --format table
has "질의: table 머리" "id${tab}제목${tab}분야${tab}형태${tab}기록" out
has "질의: table 행" "alpha-work${tab}알파 작업" out
has "질의: table 링크" '[코드] 공개 코드 https://github.com/example/alpha' out
expect "질의: 없는 type 은 사용법 오류" 2 "$py" -B "$works" query "$qdir" --type app
expect "질의: --type 새 형태" 0 "$py" -B "$works" query "$qdir" --type fix --format json
has "질의: --type 새 형태 beta" 'beta-work' out
expect "질의: --where" 0 "$py" -B "$works" query "$qdir" --where domain=web --where "tech=Python" --format json
has "질의: --where 작업 1" '"works": 1' out
expect "질의: --where 없는 값" 2 "$py" -B "$works" query "$qdir" --where tech=cobol
expect "질의: 없는 kind 는 사용법 오류" 2 "$py" -B "$works" query "$qdir" --kind pdf
expect "질의: 없는 format 은 사용법 오류" 2 "$py" -B "$works" query "$qdir" --format xml
expect "질의: 없는 폴더" 3 "$py" -B "$works" query "$tmp/missing"

# view: 같은 작업을 고른 축으로 묶는다. 알파는 분야가 둘이라 두 곳에 나온다.
expect "묶음: --by domain" 0 "$py" -B "$works" view "$qdir" --by domain --format json
has "묶음: 작업은 겹치지 않게 센다" '"works": 3,' out
has "묶음: 나온 자리" '"placements": 4' out
expect "묶음: 분야가 둘인 작업" 0 "$py" -B "$works" view "$qdir" --by domain
has "묶음: 웹에 알파" "웹${tab}alpha-work" out
has "묶음: 에이전트에 알파" "AI 에이전트${tab}alpha-work" out
said "묶음: 센 수" "작업 3개, 나온 자리 4곳" err
expect "묶음: --once" 0 "$py" -B "$works" view "$qdir" --by domain --once
has "묶음: --once 첫 분야" "웹${tab}alpha-work" out
lacks "묶음: --once 둘째 분야 없음" "AI 에이전트${tab}alpha-work" out
expect "묶음: 값 없는 작업" 0 "$py" -B "$works" view "$qdir" --by tech
has "묶음: 값 없음" "값 없음${tab}beta-work" out
expect "묶음: --where 또는" 0 "$py" -B "$works" view "$qdir" --by problem --where form=fix,service --format json
has "묶음: --where 또는 작업 2" '"works": 2,' out
expect "묶음: --where 그리고" 0 "$py" -B "$works" view "$qdir" --by problem --where form=fix --where domain=web --format json
has "묶음: --where 그리고 작업 0" '"works": 0,' out
expect "묶음: 없는 축" 2 "$py" -B "$works" view "$qdir" --by color
expect "묶음: 없는 값" 2 "$py" -B "$works" view "$qdir" --by tech --where domain=cooking
expect "묶음: 기준 없음" 2 "$py" -B "$works" view "$qdir"
expect "묶음: --public" 0 "$py" -B "$works" view "$qdir" --by form --public --format md
has "묶음: --public 알파" '[알파 작업](ai/works/alpha-work.yaml)' out
# 저장한 묶음: 명령과 목록 파일이 같은 정의를 쓴다.
mkdir -p "$qroot/works-views" || setup_fail "묶음 폴더"
printf 'title: "분야별"\nby: domain\nlayout: split\n' >"$qroot/works-views/domain.yaml"
printf 'title: "도구"\nby: problem\nwhere: ["form=tool"]\n' >"$qroot/works-views/tools.yaml"
expect "저장한 묶음: 만들기" 0 "$py" -B "$works" build "$qdir"
file_has "저장한 묶음: 목록 파일" "$qroot/records/by-tools.md" '[알파 작업](../works/alpha-work.yaml)'
file_lacks "저장한 묶음: 조건 밖 작업 없음" "$qroot/records/by-tools.md" 'beta-work'
file_has "저장한 묶음: 첫 화면" "$qroot/RECORDS.md" '[records/by-tools.md](records/by-tools.md)'
expect "저장한 묶음: --name" 0 "$py" -B "$works" view "$qdir" --name tools --format json
has "저장한 묶음: --name 작업 1" '"works": 1,' out
expect "저장한 묶음: 없는 이름" 2 "$py" -B "$works" view "$qdir" --name missing
printf 'title: "틀림"\nby: color\n' >"$qroot/works-views/bad.yaml"
expect "저장한 묶음: 틀린 정의" 1 "$py" -B "$works" check "$qdir"
said "저장한 묶음: 틀린 정의" "works-views/bad.yaml" err
rm -r -- "$qroot/works-views"
# 로컬 캐시(.private-repos.local.json)에 있는 비공개 저장소는 private: false 여도 --public·--public-only 가 거른다.
printf '%s\n' '{"owner": "ExampleOrg", "private_repos": ["secret-tool"]}' >"$qdir/.private-repos.local.json"
expect "로컬 캐시: check 는 경고" 0 "$py" -B "$works" check "$qdir"
said "로컬 캐시: check 경고" "로컬 캐시의 비공개 저장소 주소인데 private: false 다" err
expect "로컬 캐시: --public" 0 "$py" -B "$works" query "$qdir" --public --format json
has "로컬 캐시: --public 기록 4" '"records": 4' out
lacks "로컬 캐시: 비공개 저장소 코드 제거" '비공개 저장소 코드' out
has "로컬 캐시: 목록에 없는 저장소는 남는다" '로컬 캐시 저장소 코드' out
expect "공개 목록: --out" 0 "$py" -B "$works" build "$qdir" --public-only --out "$tmp/public/manual.md"
file_has "공개 목록: 공개 링크" "$tmp/public/manual.md" '[공개 코드](https://github.com/example/alpha)'
file_lacks "공개 목록: 비공개 저장소 제거" "$tmp/public/manual.md" 'github.com/ExampleOrg/secret-tool'
file_lacks "공개 목록: 비공개 표시 없음" "$tmp/public/manual.md" '(비공개'
file_lacks "공개 목록: 비공개 기록 제거" "$tmp/public/manual.md" 'ChatGPT 대화'
expect "공개 목록: 기본 경로" 0 "$py" -B "$works" build "$qdir" --public-only
expect "공개 목록: 기본 파일" 0 test -f "$qroot/RECORDS.public.md"
file_has "공개 목록: 기본 경로 상대 링크" "$qroot/RECORDS.public.md" '(works/alpha-work.yaml)'
file_lacks "공개 목록: 기본 파일 비공개 저장소 제거" "$qroot/RECORDS.public.md" 'github.com/ExampleOrg/secret-tool'
# sync-visibility: gh 출력을 파일로 받아 로컬 캐시에 쓴다. 저장소 이름은 출력하지 않는다.
printf '%s\n' '[{"name":"Open-Repo","isPrivate":false},{"name":"Secret-One","isPrivate":true},{"name":"Another","isPrivate":true}]' >"$tmp/gh.json"
expect "비공개 캐시: 파일에서 갱신" 0 "$py" -B "$works" sync-visibility "$qdir" --from "$tmp/gh.json" --owner ExampleOrg
lacks "비공개 캐시: 이름 미출력" 'secret-one' out
has "비공개 캐시: 개수 출력" '비공개 저장소 2개, 전체 3개' out
file_has "비공개 캐시: owner" "$qdir/.private-repos.local.json" '"owner": "ExampleOrg"'
file_has "비공개 캐시: secret-one" "$qdir/.private-repos.local.json" '"secret-one"'
file_has "비공개 캐시: another" "$qdir/.private-repos.local.json" '"another"'
file_lacks "비공개 캐시: 공개 저장소 제외" "$qdir/.private-repos.local.json" 'open-repo'
expect "비공개 캐시: 갱신 뒤 --public" 0 "$py" -B "$works" query "$qdir" --public --format json
has "비공개 캐시: 갱신 뒤 기록 4" '"records": 4' out
lacks "비공개 캐시: 갱신된 저장소 제거" '로컬 캐시 저장소 코드' out
has "비공개 캐시: 목록 밖 저장소는 남는다" '비공개 저장소 코드' out
expect "비공개 캐시: 없는 파일" 3 "$py" -B "$works" sync-visibility "$qdir" --from "$tmp/missing.json"
printf 'not json\n' >"$tmp/bad-gh.json"
expect "비공개 캐시: 잘못된 JSON" 3 "$py" -B "$works" sync-visibility "$qdir" --from "$tmp/bad-gh.json"
printf '%s\n' '[{"name":"a"}]' >"$tmp/bad-gh.json"
expect "비공개 캐시: 필드 없음" 3 "$py" -B "$works" sync-visibility "$qdir" --from "$tmp/bad-gh.json"

# 작업이 삭제된 뒤에도 이전 색인이 남은 경우와 비공개 연결을 검사한다.
q_reset
expect "삭제 전 색인" 0 "$py" -B "$works" build "$qdir"
mv "$qdir/gamma-work.yaml" "$qroot/removed.yaml"
expect "삭제 후 질의" 0 "$py" -B "$works" query "$qdir" --format json
lacks "삭제한 작업 제외" 'gamma-work' out
printf '\nrelated: [beta-work]\n' >>"$qdir/alpha-work.yaml"
sed 's/private: false/private: true/' "$qdir/beta-work.yaml" >"$qroot/private.yaml"
mv "$qroot/private.yaml" "$qdir/beta-work.yaml"
expect "비공개 연결 색인" 0 "$py" -B "$works" build "$qdir"
expect "공개 연결 질의" 0 "$py" -B "$works" query "$qdir" --public --format json
lacks "비공개 작업 ID 제외" 'beta-work' out
expect "공개 목록 연결" 0 "$py" -B "$works" build "$qdir" --public-only
file_lacks "비공개 관련 작업 제외" "$qroot/RECORDS.public.md" "beta-work"

# --- works.py: 지나간 것(_past.json) ---
q_reset
past_item() { # <target> <state> <now 의 JSON 값>
  printf '{"states": {"gone": {"label": "사라짐", "test": "지워졌다"}, "superseded": {"label": "대체됨", "test": "바뀌었다"}}, "items": [{"target": "%s", "state": "%s", "since": null, "why": "까닭", "now": %s}]}\n' "$1" "$2" "$3" >"$qdir/_past.json"
}
past_item "https://github.com/Example/alpha" gone null
expect "지나간 것: 만들기" 0 "$py" -B "$works" build "$qdir"
file_has "지나간 것: 기록에 상태" "$qroot/records/web.md" "[공개 코드](https://github.com/example/alpha) (사라짐)"
file_has "지나간 것: 모은 목록" "$qroot/records/past.md" "[alpha-work](../works/alpha-work.yaml)"
file_has "지나간 것: 요약 링크" "$qroot/RECORDS.md" "[records/past.md](records/past.md): 사라짐 1"
expect "지나간 것: 목록이 새롭다" 0 "$py" -B "$works" check "$qdir"
said "지나간 것: 목록이 새롭다" "경고 0개" out
expect "지나간 것: --past" 0 "$py" -B "$works" query "$qdir" --past --format json
has "지나간 것: --past 작업 1" '"works": 1' out
has "지나간 것: json 상태" '"past": "gone"' out
expect "지나간 것: --no-past" 0 "$py" -B "$works" query "$qdir" --no-past --format json
lacks "지나간 것: --no-past 는 뺀다" 'github.com/example/alpha"' out
expect "지나간 것: --url" 0 "$py" -B "$works" query "$qdir" --url https://github.com/example/alpha --format json
has "지나간 것: --url 작업 1" '"works": 1' out
expect "지나간 것: --url 은 이름이 앞만 같으면 거르지 않음" 0 "$py" -B "$works" query "$qdir" --url https://github.com/example/alp --format json
has "지나간 것: --url 작업 0" '"works": 0' out
# ai/ 경로는 실제 저장소에서 찾으므로, 실제로 있는 작업과 같은 이름의 사본을 쓴다.
sed 's/^id: gamma-work/id: local-mcp/' "$qdir/gamma-work.yaml" >"$qdir/local-mcp.yaml" && rm -- "$qdir/gamma-work.yaml" || setup_fail "지나간 작업 사본"
past_item "ai/works/local-mcp.yaml" superseded '"https://example.org/next"'
expect "지나간 것: 작업" 0 "$py" -B "$works" query "$qdir" --past --format md
has "지나간 것: 작업 제목에 상태" '**감마 문서** (대체됨)' out
past_item "https://example.org/unused" gone null
expect "지나간 것: 쓰는 기록이 없으면 경고" 0 "$py" -B "$works" check "$qdir"
said "지나간 것: 쓰는 기록이 없으면 경고" "이 주소를 쓰는 기록이 없다" err
past_item "https://github.com/example/alpha" superseded null
expect "지나간 것: 대체됨은 뒤를 이은 것이 필요" 1 "$py" -B "$works" check "$qdir"
said "지나간 것: 대체됨은 뒤를 이은 것이 필요" "now 에 적는다" err
past_item "https://github.com/example/alpha" lost null
expect "지나간 것: 없는 상태" 1 "$py" -B "$works" check "$qdir"
expect "지나간 것: 틀린 목록으로 질의하지 않음" 1 "$py" -B "$works" query "$qdir"
past_item "http://github.com/example/alpha" gone null
expect "지나간 것: 틀린 주소" 1 "$py" -B "$works" check "$qdir"
printf '{"items": []}\n' >"$qdir/_past.json"
expect "지나간 것: 틀린 형식" 1 "$py" -B "$works" check "$qdir"
rm -- "$qdir/_past.json"

# 이 저장소의 실제 파일: 메인 뷰는 슬림하고 분야별 파일이 있다.
expect "실제 기록: RECORDS.md" 0 test -f "$root/RECORDS.md"
grep -qF '(records/' "$root/RECORDS.md" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 실제 RECORDS.md 에 분야별 파일 링크가 없다\n'; }
[ "$(wc -l <"$root/RECORDS.md")" -lt 120 ] && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 실제 RECORDS.md 가 슬림하지 않다\n'; }
[ -d "$root/records" ] && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 실제 ai/records 폴더가 없다\n'; }
head -1 "$root/records/web.md" 2>/dev/null | grep -qF 'ai/records/web' && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 실제 ai/records/web.md 머리말이 없다\n'; }

# --- ai/skills/replay_verifier.py (python3 가 있을 때만) ---
if command -v python3 >/dev/null 2>&1; then
  expect "재현기: 자체 시험" 0 python3 -B "$root/skills/replay_verifier.py" --self-test
fi

printf '\n통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
