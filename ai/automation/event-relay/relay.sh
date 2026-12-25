#!/usr/bin/env bash
# event-relay: GitHub 이슈·PR 대화 댓글 이벤트를 걸러서 에이전트에게 넘기는 CLI 의 코어.
# 코어는 이벤트 판정과 한 줄 요약만 한다. 받는 앱과의 연결(설정 이름, 주소, 인증, 요청 모양, 보내는 방법)은
# 모두 adapters/<id>.sh 가 정한다(README "어댑터 인터페이스"). 코어는 어떤 앱의 설정 이름도 모른다.
#
# 사용:
#   relay.sh check --event <이벤트 JSON> --adapter <id> [--allow <연관1,연관2,...>]
#       에이전트 <id> 에게 보낼 이벤트인지 판정해 `send=true` 또는 `send=false` 를 표준 출력에 쓰고,
#       이벤트 요약과 이유는 표준 오류에 쓴다. 보내지 않는 경우: 작성자 연관(author_association)이
#       --allow(기본 OWNER,MEMBER,COLLABORATOR)에 없음, 작성 앱이 어댑터의 adapter_app 과 같음,
#       본문 첫 줄이 `agent: <id>`(받는 에이전트 자신의 글).
#   relay.sh summary --event <이벤트 JSON>
#       보낼 한 줄 요약을 쓴다: `<이벤트>.<동작> thread=<스레드 링크> comment=<글 링크> by=<작성자>`
#   relay.sh send --event <이벤트 JSON> --adapter <id> [--live] [--dry-run] [--max-attempts <n>] [--backoff <초>]
#       요약을 어댑터의 adapter_send 로 넘긴다. 어댑터의 adapter_ready 가 실패하면(설정 전) 보내지 않고 0 으로
#       끝난다. 기본은 드라이런이다(2026-12-24 정책 변경, event-relay-policy-2026-12-24-01): --live 없이 실행하면
#       실제로 보내지 않고 요청을 표준 출력에 쓴다(비밀 값은 *** 로 가림). 실제 전송은 --live 를 명시할 때만
#       한다. --dry-run 은 호환을 위해 남긴다(기본값과 같음).
#   relay.sh is-agent-post --agent <id>
#       표준 입력의 본문이 그 에이전트의 글이면 0, 아니면 1.
# 공통: --event-name <이름> (기본 $GITHUB_EVENT_NAME, 없으면 issue_comment), --adapter-dir <폴더> (기본 ./adapters)
# 환경: RELAY_CURL(시험용 curl 대체). 그 밖의 설정은 어댑터가 정한 이름으로 읽는다.
# 종료 코드: 0 성공(또는 판정 끝), 1 재시도 끝에 실패, 2 재시도하지 않는 거절, 3 사용법·설정 오류
#
# 실행 환경: bash 3.2 이상, jq(이벤트 JSON 읽기), tr, mktemp. relay_post 를 쓰는 어댑터는 curl 도.
#   GitHub 의 ubuntu-latest·windows-latest 러너에는 jq 가 들어 있다(확인: 이 리포 Actions 실행 50731383876 에서
#   jq 가 없으면 건너뛰는 시험이 건너뛰지 않고 돌았다). 없으면 해당 하위 명령이 설정 오류(3)로 멈춘다.
set -uo pipefail

die() { printf '%s\n' "$1" >&2; exit "${2:-3}"; }
here="$(cd "$(dirname "$0")" && pwd)"

# ============================================================ 이벤트 (코어)
require() { local t; for t in "$@"; do command -v "$t" >/dev/null 2>&1 || die "설정 오류: $t 가 필요하다 (머리말의 실행 환경)"; done; }
ev() { jq -r "$1 // \"\"" "$event"; }  # ev <jq 경로>: 없으면 빈 문자열

valid_id() { case "$1" in ''|*[!A-Za-z0-9_.-]*) return 1 ;; *) return 0 ;; esac; }

# 본문 첫 줄이 `agent: <id>` 인가. 앞 2000자만 보고 앞 공백·빈 줄, CR 줄끝, 대소문자 차이를 허용한다.
# 파이프 없이 셸 안에서만 판정해 큰 본문이나 pipefail 에서도 결과가 뒤집히지 않는다.
is_agent_post() { # is_agent_post <id> <본문>
  local b="${2:0:2000}" re
  b="${b//$'\r'/}"
  # id 의 . 은 정규식에서 아무 글자로 읽히지 않게 이스케이프한다(valid_id 가 허용하는 글자 중 특수 문자는 . 뿐).
  re='^[[:space:]]*agent:[[:space:]]*'"${1//./\\.}"'([[:space:]]|$)'
  shopt -s nocasematch
  if [[ $b =~ $re ]]; then shopt -u nocasematch; return 0; fi
  shopt -u nocasematch; return 1
}

summary_line() {
  printf '%s.%s thread=%s comment=%s by=%s' "$event_name" "$(ev .action)" "$(ev .issue.html_url)" \
    "$(ev .comment.html_url)" "$(ev .comment.user.login)"
}

# ============================================================ 어댑터가 쓰는 도우미
# 어댑터는 이 함수들을 써도 되고, 자기 방법으로 보내도 된다.

# relay_json_string <값>: JSON 문자열 내용. 줄바꿈·탭 밖의 제어 문자는 버리고, 역슬래시와 큰따옴표를 이스케이프한다.
relay_json_string() {
  local s
  s="$(printf '%s' "$1" | tr -d '\000-\010\013\014\016-\037')"
  s="${s//\\/\\\\}"; s="${s//\"/\\\"}"
  s="${s//$'\n'/\\n}"; s="${s//$'\r'/\\r}"; s="${s//$'\t'/\\t}"
  printf '%s' "$s"
}

# relay_post <주소> <비밀 값> <머리글 함수> <본문>: HTTP POST 와 재시도.
#   <머리글 함수> 는 비밀 값을 인자로 받아 머리글을 한 줄에 하나씩 쓰는 어댑터 함수다.
#   비밀 값이 프로세스 목록에 남지 않게 머리글은 권한 600 파일로 curl 에 넘긴다. --dry-run 이면 비밀 값 대신
#   *** 로 요청을 표준 출력에 쓰고 보내지 않는다. 응답 판정은 adapter_classify 가 있으면 그것, 없으면 기본값
#   (2xx ok, 429·5xx·연결 실패 retry, 그 밖 reject). retry 는 --backoff 초부터 두 배씩 늘려 --max-attempts 번까지.
relay_default_classify() {
  case "$1:$2" in
    0:2??) echo ok ;;
    0:429|0:5??|[1-9]*:*) echo retry ;;
    *) echo reject ;;
  esac
}
relay_post() {
  local url="$1" secret="$2" headers_fn="$3" body="$4" n=1 code rc verdict why curl_cmd="${RELAY_CURL:-curl}"
  if [ "$dry" = 1 ]; then
    printf 'POST %s\n' "$url"; "$headers_fn" '***'; printf '\n%s\n' "$body"; return 0
  fi
  require "$curl_cmd"
  # 끝날 때 지울 수 있게 임시 폴더 경로는 전역 변수에 둔다.
  tmp="$(mktemp -d)" && [ -n "$tmp" ] && [ -d "$tmp" ] || die "준비 실패: 임시 폴더"
  trap '[ -n "${tmp:-}" ] && [ -d "$tmp" ] && rm -rf -- "$tmp"' EXIT
  ( umask 077; "$headers_fn" "$secret" > "$tmp/h" )
  while :; do
    code="$("$curl_cmd" -sS -o "$tmp/resp" -w '%{http_code}' -X POST -H "@$tmp/h" --data-binary "$body" "$url")"
    rc=$?
    if declare -F adapter_classify >/dev/null; then verdict="$(adapter_classify "$rc" "$code")"; else verdict="$(relay_default_classify "$rc" "$code")"; fi
    why="HTTP ${code:-없음}, curl $rc"
    case "$verdict" in
      ok) printf '보냄 (시도 %s, HTTP %s)\n' "$n" "$code"; return 0 ;;
      retry) ;;
      reject) printf '거절됨 (%s), 재시도하지 않는다\n' "$why" >&2; return 2 ;;
      *) printf '어댑터 판정 오류 (%s): %s\n' "$why" "$verdict" >&2; return 2 ;;
    esac
    [ "$n" -ge "$max" ] && { printf '실패: %s번 시도, 마지막 %s\n' "$n" "$why" >&2; return 1; }
    printf '재시도 %s/%s (%s), %s초 뒤\n' "$n" "$max" "$why" "$wait_s" >&2
    sleep "$wait_s"
    wait_s=$((wait_s * 2)); n=$((n + 1))
  done
}

# ============================================================ 어댑터 읽기
load_adapter() { # load_adapter <폴더> <id>
  valid_id "$2" || die "설정 오류: --adapter 는 영문·숫자·_.- 만"
  local f="$1/$2.sh" fn
  [ -f "$f" ] || die "설정 오류: 어댑터 $f 가 없다"
  adapter_app=""
  # shellcheck source=/dev/null
  . "$f" || die "설정 오류: 어댑터를 읽지 못했다"
  for fn in adapter_ready adapter_send; do
    declare -F "$fn" >/dev/null || die "설정 오류: 어댑터에 $fn 가 없다"
  done
}

# ============================================================ 하위 명령
cmd_check() {
  require jq
  [ -n "$adapter" ] || die "사용법: check 에는 --adapter 가 필요하다"
  load_adapter "$adapter_dir" "$adapter"
  local assoc app body
  # 묶음에서 취소되는 실행도 어느 글의 실행인지 짝지을 수 있게, 판정 전에 요약을 로그(표준 오류)에 남긴다.
  printf '이벤트: %s\n' "$(summary_line)" >&2
  assoc="$(ev .comment.author_association)"
  case ",$allow," in *",$assoc,"*) ;; *) printf 'send=false\n'; die "보내지 않음: 작성자 연관($assoc)이 허용 목록에 없다" 0 ;; esac
  app="$(ev .comment.performed_via_github_app.slug)"
  if [ -n "$adapter_app" ] && [ "$app" = "$adapter_app" ]; then printf 'send=false\n'; die "보내지 않음: 받는 에이전트의 앱($app)이 쓴 글" 0; fi
  body="$(ev .comment.body)"
  if is_agent_post "$adapter" "$body"; then printf 'send=false\n'; die "보내지 않음: 받는 에이전트(agent: $adapter)가 쓴 글" 0; fi
  printf 'send=true\n'
}
cmd_summary() { require jq; summary_line; printf '\n'; }
cmd_send() {
  require jq
  [ -n "$adapter" ] || die "사용법: send 에는 --adapter 가 필요하다"
  case "$max$wait_s" in *[!0-9]*) die "설정 오류: --max-attempts, --backoff 는 숫자" ;; esac
  [ "$max" -ge 1 ] || die "설정 오류: --max-attempts 는 1 이상"
  load_adapter "$adapter_dir" "$adapter"
  local text
  text="$(summary_line)"
  printf '이벤트: %s\n' "$text"
  # 설정 전에는 드라이런이라도 보내지 않는다(설정 전 시험이 success 로 남는다).
  if ! adapter_ready; then
    printf '어댑터 %s 의 설정이 없어 보내지 않음 (어댑터 머리말의 설정)\n' "$adapter"; return 0
  fi
  adapter_send "$text"
}
cmd_is_agent_post() {
  valid_id "$agent" || die "설정 오류: --agent 는 영문·숫자·_.- 만"
  local body; body="$(cat)"
  is_agent_post "$agent" "$body"
}

# ============================================================ 옵션
sub="${1:-}"; [ $# -gt 0 ] && shift
event="" event_name="${GITHUB_EVENT_NAME:-issue_comment}" agent="" allow="OWNER,MEMBER,COLLABORATOR"
adapter="" adapter_dir="$here/adapters" adapter_app="" dry=1 max=4 wait_s=2
while [ $# -gt 0 ]; do
  case "$1" in
    --event) event="${2-}"; shift ;;
    --event-name) event_name="${2-}"; shift ;;
    --agent) agent="${2-}"; shift ;;
    --allow) allow="${2-}"; shift ;;
    --adapter) adapter="${2-}"; shift ;;
    --adapter-dir) adapter_dir="${2-}"; shift ;;
    --live) dry=0 ;;
    --dry-run) dry=1 ;;
    --max-attempts) max="${2-}"; shift ;;
    --backoff) wait_s="${2-}"; shift ;;
    *) die "사용법: 알 수 없는 옵션 $1 (relay.sh 머리말 참고)" ;;
  esac
  shift
done
case "$sub" in
  check|summary|send) [ -n "$event" ] && [ -f "$event" ] || die "사용법: $sub 에는 --event <이벤트 JSON 파일> 이 필요하다" ;;
esac
case "$sub" in
  check) cmd_check ;;
  summary) cmd_summary ;;
  send) cmd_send ;;
  is-agent-post) cmd_is_agent_post ;;
  *) die "사용법: relay.sh {check|summary|send|is-agent-post} [옵션] (머리말 참고)" ;;
esac
