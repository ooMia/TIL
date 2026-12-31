#!/usr/bin/env bash
# ai/scripts 의 검증 스크립트가 협업 문서의 규칙대로 동작하는지 확인한다.
# 대상: check-agent-header.sh (§1 신분 표시), check-allowed-paths.sh (§7 허용 경로),
#       check-frontmatter.py (md frontmatter 문법. 사례와 함께 이 저장소의 실제 md 도 검사한다),
#       check-records.py (작업 기록 색인의 형식. 실제 ai/RECORDS.md 와 일부러 망가뜨린 사본을 검사한다)
# 사례는 PR #1 리뷰에서 손으로 확인했던 경우와 그때 찾은 결함(큰 입력의 SIGPIPE,
# 한글 경로, 이름 바꾸기 우회, 입력 되풀이 출력)을 옮긴 것이다.
# 사용: ai/tests/run.sh      종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
header="$root/scripts/check-agent-header.sh"
paths="$root/scripts/check-allowed-paths.sh"
frontmatter="$root/scripts/check-frontmatter.py"
records="$root/scripts/check-records.py"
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

# --- check-records.py ---
expect "기록 색인: 실제 RECORDS.md" 0 "$py" -B "$records"
expect "기록 색인: 없는 파일"      3 "$py" -B "$records" "$tmp/missing.md"
# rec <이름> <바꿀 문자열> <새 문자열> <기대 메시지 일부>: 통과하는 작은 색인에서 한 곳만 망가뜨린다.
rec_ok='**종류:** 코드, 글

## 기록이 있는 곳

| 곳 | 담긴 기록 | 여는 사람 | 위치 | 확인 |
| --- | --- | --- | --- | --- |
| `site` | 글 | 공개 | [글](https://example.com/) | 2026-01-02 |
| `hub` | 코드 | 공개 | [코드](https://github.com/example) | 2026-01-02 |
| `closed-repo` | 코드 | 비공개 | 따로 적는다 | 확인 안 함 2026-01-02 |

## 작업

### 묶음

| 작업 | id | 다른 이름 | 기록 | 확인 |
| --- | --- | --- | --- | --- |
| 첫 작업 | `first` | One, 하나 | 코드: `closed-repo` (확인 안 함) · [도구](https://github.com/example/tool)<br>글: [글](https://example.com/a/) | 2026-01-02 |
| 둘째 작업 | `second` | Two | 글: [색인](RECORDS.md) | 2026-01-02 |'
printf '%s\n' "$rec_ok" >"$tmp/records.md" || setup_fail "기록 색인 사례 파일"
expect "기록 색인: 작은 정상 사례" 0 "$py" -B "$records" "$tmp/records.md" "$root"
rec() {
  local broken="${rec_ok/"$2"/"$3"}"
  [ "$broken" != "$rec_ok" ] || setup_fail "기록 색인 사례가 바뀌지 않았다: $1"
  printf '%s\n' "$broken" >"$tmp/records.md" || setup_fail "기록 색인 사례 파일"
  expect "기록 색인: $1" 1 "$py" -B "$records" "$tmp/records.md" "$root"
  grep -qF -- "$4" "$tmp/err" && pass=$((pass + 1)) || { fail=$((fail + 1)); printf '실패: 기록 색인 "%s" 의 이유가 메시지에 없다\n' "$1"; }
}
rec "열 이름"                '| 작업 | id | 다른 이름 |' '| 작업 | 이름 | 별칭 |'  '열은'
rec "빠진 칸"                ' | `second` | Two |' ' | `second` |'                  '칸이'
rec "빈 칸"                  '| `second` | Two |' '| `second` |  |'                 '빈 칸'
rec "겹치는 id"              '`second`' '`first`'                                   '겹친다'
rec "대소문자만 다른 이름"   '| Two |' '| ONE |'                                    '겹친다'
rec "같은 곳 두 번"          '| `hub` |' '| `site` |'                               '같은 곳'
rec "없는 종류"              '글: [색인]' '사진: [색인]'                            '종류'
rec "표에 없는 곳"           '코드: `closed-repo`' '코드: `other-repo`'             '표에 없는 곳'
rec "없는 상대 링크"         '(RECORDS.md)' '(missing-file.md)'                     '파일이 없다'
rec "모르는 외부 주소"       'https://example.com/a/' 'https://example.org/a/'      '공개인 곳의 주소가 아니다'
rec "비공개 저장소 링크"     'example/tool' 'example/closed-repo'                   '이름만 적는다'
rec "비공개인 곳의 링크"     '따로 적는다' '[여기](https://example.com/x)'          '링크를 두지 않는다'
rec "없는 날짜"              'RECORDS.md) | 2026-01-02' 'RECORDS.md) | 2026-13-02'  '확인 칸'
rec "확인 칸에 날짜 없음"    'RECORDS.md) | 2026-01-02' 'RECORDS.md) | 확인 안 함'  '확인 칸'
rec "개인 경로"              '따로 적는다' '/home/someone/notes'                    '개인 경로'

# --- ai/skills/replay_verifier.py (python3 가 있을 때만) ---
if command -v python3 >/dev/null 2>&1; then
  expect "재현기: 자체 시험" 0 python3 -B "$root/skills/replay_verifier.py" --self-test
fi

printf '\n통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
