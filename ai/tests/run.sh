#!/usr/bin/env bash
# ai/scripts 의 검증 스크립트가 협업 문서의 규칙대로 동작하는지 확인한다.
# 대상: check-agent-header.sh (§1 신분 표시), check-allowed-paths.sh (§7 허용 경로)
# 사례는 PR #1 리뷰에서 손으로 확인했던 경우와 그때 찾은 결함(큰 입력의 SIGPIPE,
# 한글 경로, 이름 바꾸기 우회, 입력 되풀이 출력)을 옮긴 것이다.
# 사용: ai/tests/run.sh      종료 코드: 0 모두 통과, 1 실패 있음, 2 준비 실패
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
header="$root/scripts/check-agent-header.sh"
paths="$root/scripts/check-allowed-paths.sh"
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

# --- ai/skills/replay_verifier.py (python3 가 있을 때만) ---
if command -v python3 >/dev/null 2>&1; then
  expect "재현기: 자체 시험" 0 python3 -B "$root/skills/replay_verifier.py" --self-test
fi

printf '\n통과 %d, 실패 %d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
