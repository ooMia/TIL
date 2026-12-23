#!/usr/bin/env bash
# OpenRouter 무료 라우터 Webhook 리뷰어 스캐폴딩 스크립트
#
# 목적: ai/playbooks/openrouter-reviewer/ 플레이북을 로컬(local) · 클라우드(cloud) ·
#       페이로드 재현(replay) 세 방식으로 바로 재현한다. 비밀값은 환경변수로만 받고
#       어디에도 출력하지 않는다.
#
# 사용:
#   scaffold.sh [--mode local|cloud|replay] [--dry-run] [--help]
#   scaffold.sh --mode local --dry-run
#   scaffold.sh --mode cloud --target ./openrouter-reviewer-deploy [--dry-run]
#   scaffold.sh --mode replay [--fixture fixtures/sample-issue-comment.json] [--dry-run]
#
# 모드:
#   local  : Python 3 확인 + 단위 테스트 실행 + 로컬 서버·cloudflared 명령 안내 (기본)
#   cloud  : --target 폴더에 reviewer.py·Dockerfile·docker-compose.yml 복사,
#            .env 템플릿(빈 값) 생성, docker compose·cloudflared 실행 순서 안내
#   replay : 저장된 Webhook 페이로드를 reviewer.py --replay ... --dry-run 으로 재현
#
# 환경변수(값은 출력하지 않음):
#   OPENROUTER_API_KEY, GITHUB_WEBHOOK_SECRET, GITHUB_TOKEN,
#   REVIEWER_BOT_LOGIN, REVIEWER_DEBOUNCE_SECONDS, TARGET
#
# 종료 코드: 0 성공, 1 실행·검증 실패, 2 사용법 오류
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
MODE=""
DRY_RUN=0
TARGET="${TARGET:-}"
FIXTURE="$SCRIPT_DIR/fixtures/sample-issue-comment.json"
PORT="${REVIEWER_PORT:-8080}"
DEBOUNCE_SECONDS="${REVIEWER_DEBOUNCE_SECONDS:-30}"

log() { printf '%s\n' "$*"; }
die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}
usage_error() {
  printf 'ERROR: %s\n' "$*" >&2
  printf 'Usage: %s [--mode local|cloud|replay] [--dry-run] [--help]\n' "$0" >&2
  exit 2
}

usage() {
  cat <<'EOF'
Usage: scaffold.sh [--mode local|cloud|replay] [options]

Options:
  --mode <local|cloud|replay>  실행 방식(기본 local)
  --dry-run                    어떤 것도 바꾸지 않고 실행 계획만 출력
  --target <dir>               cloud 모드 배포 폴더(기본 ./openrouter-reviewer-deploy)
  --fixture <file>             replay 모드 페이로드(기본 fixtures/sample-issue-comment.json)
  -h, --help                   이 도움말

Environment:
  OPENROUTER_API_KEY, GITHUB_WEBHOOK_SECRET, GITHUB_TOKEN,
  REVIEWER_BOT_LOGIN, REVIEWER_DEBOUNCE_SECONDS, TARGET

Modes:
  local   단위 테스트 실행 + 로컬 서버·cloudflared 안내
  cloud   배포 폴더 준비(.env 템플릿 포함) + docker compose·cloudflared 안내
  replay  저장된 Webhook JSON 을 reviewer.py --replay ... --dry-run 으로 재현
EOF
}

run_step() {
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] $*"
  else
    log "+ $*"
    "$@"
  fi
}

check_python() {
  command -v python3 >/dev/null 2>&1 || die "python3 가 필요하다"
  local ver
  ver="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
  log "python3: $ver"
}

print_env_status() {
  local name
  for name in OPENROUTER_API_KEY GITHUB_WEBHOOK_SECRET GITHUB_TOKEN; do
    if [ -n "${!name:-}" ]; then
      log "env ${name}: set"
    else
      log "env ${name}: unset"
    fi
  done
}

mode_local() {
  log "== [local] OpenRouter 무료 라우터 리뷰어 로컬 모드"
  check_python
  print_env_status
  run_step python3 "$SCRIPT_DIR/test_reviewer.py"
  log ""
  log "다음 명령으로 로컬 웹훅 서버를 시작한다(비밀값은 셸 환경변수로 주입):"
  log "  OPENROUTER_API_KEY=... GITHUB_WEBHOOK_SECRET=... GITHUB_TOKEN=... \\"
  log "    python3 $SCRIPT_DIR/reviewer.py --serve --host 127.0.0.1 --port $PORT --debounce-seconds $DEBOUNCE_SECONDS"
  log ""
  log "로그 없는 --dry-run 확인:"
  log "  python3 $SCRIPT_DIR/reviewer.py --replay $FIXTURE --dry-run"
  log ""
  log "외부에서 받으려면 별도 터미널에서 Quick Tunnel 실행 후 그 공개 URL을 GitHub Webhook Payload URL 로 쓴다:"
  log "  cloudflared tunnel --url http://localhost:$PORT"
}

copy_file() {
  local src="$1" dst="$2"
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] copy $src -> $dst"
  else
    cp "$src" "$dst"
    log "copied: $dst"
  fi
}

mode_cloud() {
  local target="${TARGET:-$PWD/openrouter-reviewer-deploy}"
  log "== [cloud] OpenRouter 무료 라우터 리뷰어 클라우드(cloudflared + Docker Compose) 모드"
  log "target: $target"
  check_python
  print_env_status
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] mkdir -p $target/fixtures $target/state"
  else
    mkdir -p "$target/fixtures" "$target/state"
    log "created: $target/fixtures $target/state"
  fi
  copy_file "$SCRIPT_DIR/reviewer.py" "$target/reviewer.py"
  copy_file "$SCRIPT_DIR/Dockerfile" "$target/Dockerfile"
  copy_file "$SCRIPT_DIR/docker-compose.yml" "$target/docker-compose.yml"
  local fixture
  for fixture in "$SCRIPT_DIR"/fixtures/*.json; do
    [ -f "$fixture" ] || continue
    copy_file "$fixture" "$target/fixtures/$(basename "$fixture")"
  done
  if [ -e "$target/.env" ]; then
    log "기존 $target/.env 는 덮어쓰지 않는다."
  elif [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] create $target/.env (빈 값 템플릿, chmod 600)"
  else
    cat >"$target/.env" <<'EOF'
# 값을 채운 뒤 chmod 600 .env 로 보호한다. 이 파일을 커밋하지 않는다.
OPENROUTER_API_KEY=
GITHUB_WEBHOOK_SECRET=
GITHUB_TOKEN=
REVIEWER_BOT_LOGIN=
REVIEWER_DEBOUNCE_SECONDS=30
REVIEWER_STATE_DIR=/data
REVIEWER_LOG_LEVEL=INFO
EOF
    chmod 600 "$target/.env"
    log "created: $target/.env (빈 값 템플릿, chmod 600)"
  fi
  log ""
  log "다음 순서로 배포한다:"
  log "  1) $target/.env 에 OPENROUTER_API_KEY, GITHUB_WEBHOOK_SECRET, GITHUB_TOKEN 값 입력"
  log "  2) cd $target && docker compose up -d --build"
  log "  3) curl -sf http://127.0.0.1:$PORT/healthz   # {\"status\": \"ok\"}"
  log "  4) cloudflared tunnel --url http://localhost:$PORT"
  log "  5) GitHub 저장소 Webhook 설정: Payload URL https://<cloudflared-호스트>/webhook,"
  log "     Content type application/json, Secret = GITHUB_WEBHOOK_SECRET,"
  log "     Events: issue_comment, pull_request, pull_request_review, pull_request_review_comment, issues"
  log "  6) 먼저 --dry-run 으로 운영 확인 후 게시를 켠다."
}

mode_replay() {
  log "== [replay] 저장된 Webhook 페이로드 재현 (GitHub 게시 없음)"
  [ -f "$FIXTURE" ] || die "fixture 파일이 없다: $FIXTURE"
  check_python
  if [ -z "${OPENROUTER_API_KEY:-}" ]; then
    log "env OPENROUTER_API_KEY: unset (실제 호출에는 필요)"
  else
    log "env OPENROUTER_API_KEY: set"
  fi
  log "fixture: $FIXTURE"
  run_step python3 "$SCRIPT_DIR/reviewer.py" --replay "$FIXTURE" --dry-run
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --mode)
      [ "$#" -ge 2 ] || usage_error "--mode 값이 필요하다"
      MODE="$2"
      shift 2
      ;;
    --mode=*)
      MODE="${1#--mode=}"
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --target)
      [ "$#" -ge 2 ] || usage_error "--target 값이 필요하다"
      TARGET="$2"
      shift 2
      ;;
    --target=*)
      TARGET="${1#--target=}"
      shift
      ;;
    --fixture)
      [ "$#" -ge 2 ] || usage_error "--fixture 값이 필요하다"
      FIXTURE="$2"
      shift 2
      ;;
    --fixture=*)
      FIXTURE="${1#--fixture=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      usage_error "알 수 없는 인자: $1"
      ;;
  esac
done

MODE="${MODE:-local}"
case "$MODE" in
  local) mode_local ;;
  cloud) mode_cloud ;;
  replay) mode_replay ;;
  *) usage_error "알 수 없는 모드: $MODE (local|cloud|replay)" ;;
esac
