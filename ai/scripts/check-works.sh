#!/usr/bin/env bash
# 작업 기록(ai/works, ai/works-views)의 형식만 빠르게 검사한다. 전체 테스트(ai/tests/run.sh)를 대신하지 않는다.
# 사용: bash ai/scripts/check-works.sh    종료 코드는 works.py check 와 같다(0 통과, 1 위반, 3 읽지 못함).
# Actions 안에서 돌면 결과를 실행 요약에도 적는다.
set -uo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
out="$(python3 -B "$root/ai/scripts/works.py" check 2>&1)"
code=$?
printf '%s\n' "$out"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  { printf '### 작업 기록 형식 검사\n\n```text\n'; printf '%s\n' "$out" | tail -n 40; printf '```\n'; } >>"$GITHUB_STEP_SUMMARY"
fi
exit "$code"
