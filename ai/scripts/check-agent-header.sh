#!/usr/bin/env bash
# 에이전트가 PR 본문, 코멘트, 리뷰, 이슈를 올리기 전에 신분 표시 형식을 확인한다.
# 규칙: 첫 번째 비어 있지 않은 줄이 "agent: <id>" 이고, ai/agents/<id>.md 가 있어야 한다.
#       id 는 영문 소문자로 시작하고, 영문 소문자, 숫자, - 만 쓴다(2~32자).
#       등록부는 ai/agents/ 폴더 하나다. 별도 목록 파일은 두지 않는다.
# 사용: ai/scripts/check-agent-header.sh [파일]   (파일이 없으면 표준 입력)
# 종료 코드: 0 통과, 1 형식 오류, 2 미등록 id, 3 사용법 또는 입력 파일, 등록부 폴더 오류
set -euo pipefail

agents_dir="$(cd "$(dirname "$0")/.." && pwd)/agents"

if [ "$#" -gt 1 ]; then
  printf '사용법: %s [파일]   (파일은 하나만, 없으면 표준 입력)\n' "$0" >&2
  exit 3
fi

if [ "$#" -eq 1 ]; then
  if [ ! -f "$1" ] || [ ! -r "$1" ]; then
    printf '입력 오류: 파일을 읽을 수 없다: %s\n' "$1" >&2
    exit 3
  fi
  input="$(cat -- "$1")"
else
  input="$(cat)"
fi

if [ ! -d "$agents_dir" ]; then
  printf '등록부 오류: %s 폴더가 없다.\n' "$agents_dir" >&2
  exit 3
fi

# 첫 번째 비어 있지 않은 줄을 파이프 없이 찾는다. 파이프를 쓰면 큰 입력에서
# 뒤 단계가 먼저 끝날 때 앞 단계가 SIGPIPE로 죽어 pipefail 아래에서 오판한다.
first=""
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"
  case "$line" in
    *[![:space:]]*) first="$line"; break ;;
  esac
done <<<"$input"

if [ -z "$first" ]; then
  printf '실패: 내용이 비어 있다.\n' >&2
  exit 1
fi

id_re='^agent: [a-z][a-z0-9-]{1,31}$'
if ! [[ "$first" =~ $id_re ]]; then
  printf "실패: 첫 줄이 'agent: <id>' 형식이 아니다.\n" >&2
  printf '예: agent: claude  (id 는 영문 소문자로 시작, 영문 소문자, 숫자, - 만, 2~32자)\n' >&2
  exit 1
fi

# id 형식이 위에서 제한되어 있어서 경로로 써도 폴더 밖을 가리키지 않는다.
id="${first#agent: }"
if [ ! -f "$agents_dir/$id.md" ]; then
  printf "실패: '%s' 는 등록되지 않은 id 다. ai/agents/%s.md 를 먼저 만든다.\n" "$id" "$id" >&2
  exit 2
fi

printf '통과: agent: %s\n' "$id"
