#!/usr/bin/env bash
# 에이전트 PR이 허용 경로 밖의 파일을 바꾸지 않았는지 검증한다.
# 허용 경로: ai/ 또는 .github/ 와 그 하위 전체 (ai/COLLABORATION.md "7. 격리와 교착 해소" 기준).
# 안전장치: .github/workflows/ 변경 PR은 리포 주인이 머지 전 diff를 직접 확인한다(자동 squash 머지 폐지 정책).
# 사용: ai/scripts/check-allowed-paths.sh [기준 브랜치, 기본 origin/main]
# 종료 코드: 0 통과, 1 허용 경로 밖 변경 있음, 3 기준 브랜치 없음, 변경 목록 수집·거르기 실패
# 한계: 자기 확인 도구다. 에이전트들이 서로 다른 하네스에서 일해서 강제할 수 없고,
#       이 스크립트도 PR에서 함께 바뀔 수 있다. 보완 방안은 이슈 #3.
set -euo pipefail

base="${1:-origin/main}"
allowed='^ai/|^\.github/'

if ! git rev-parse --verify -q "$base" >/dev/null; then
  printf '오류: 기준 브랜치를 찾을 수 없다: %s\n' "$base" >&2
  exit 3
fi

# core.quotepath=false: 한글 같은 비ASCII 경로를 이스케이프하지 않고 그대로 출력한다.
# --no-renames: 허용 경로 밖 파일을 허용 경로 안으로 옮긴 경우 원래 경로도 변경으로 잡는다.
if ! changed="$(git -c core.quotepath=false diff --no-renames --name-only "$base"...HEAD)"; then
  printf '오류: 변경 목록을 가져오지 못했다: %s...HEAD\n' "$base" >&2
  exit 3
fi
# grep 종료 코드: 0 밖 경로 있음, 1 없음, 2 이상 grep 오류. 오류를 "없음"으로 덮지 않는다.
rc=0; outside="$(grep -Ev "$allowed" <<<"$changed")" || rc=$?
if [ "$rc" -gt 1 ]; then
  printf '오류: 변경 목록을 거르지 못했다 (grep 종료 코드 %s)\n' "$rc" >&2
  exit 3
fi
if [ -n "$outside" ]; then
  printf '실패: 허용 경로(ai/ 또는 .github/) 밖의 파일이 바뀌었다:\n' >&2
  printf '%s\n' "$outside" | sed 's/^/  /' >&2
  exit 1
fi
printf '통과: 모든 변경이 ai/ 또는 .github/ 안에 있다.\n'
