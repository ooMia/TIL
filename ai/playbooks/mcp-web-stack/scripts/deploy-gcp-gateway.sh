#!/usr/bin/env bash
# deploy.yaml "Deploy over SSH" 단계.
# GCP 게이트웨이 VM 에 SSH 로 접속해 저장소를 최신 main 으로 갱신하고 bootstrap.sh 를 실행한다.
# 입력 환경변수:
#   GCP_GATEWAY_SSH_HOST, GCP_GATEWAY_SSH_USER, GCP_GATEWAY_SSH_PRIVATE_KEY (필수)
#   GCP_GATEWAY_SSH_PORT (선택, 기본 22)
#   GCP_GATEWAY_SSH_KNOWN_HOSTS (선택, vars: 호스트 키를 미리 고정. 비면 ssh-keyscan)
#   GCP_GATEWAY_REPO_TOKEN (선택: 저장소 clone 토큰. 비면 GITHUB_TOKEN)
#   REPO_SLUG (대상 저장소 owner/name), WITH_CRAWL4AI ("true" 면 --with-crawl4ai)
# 개인키·토큰은 로그·명령줄 인자에 남기지 않는다. 토큰은 ssh 표준입력 첫 줄로만 보낸다.
set -euo pipefail

: "${GCP_GATEWAY_SSH_HOST:?GCP_GATEWAY_SSH_HOST is required}"
: "${GCP_GATEWAY_SSH_USER:?GCP_GATEWAY_SSH_USER is required}"
: "${GCP_GATEWAY_SSH_PRIVATE_KEY:?GCP_GATEWAY_SSH_PRIVATE_KEY is required}"
: "${REPO_SLUG:?REPO_SLUG is required}"
port="${GCP_GATEWAY_SSH_PORT:-22}"
with_crawl4ai="${WITH_CRAWL4AI:-false}"

if ! [[ "$REPO_SLUG" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "::error title=REPO_SLUG 형식 오류::owner/name 형식이어야 합니다." >&2
  exit 2
fi
case "$with_crawl4ai" in
  true|false) ;;
  *) echo "::error title=WITH_CRAWL4AI 형식 오류::true 또는 false 여야 합니다." >&2; exit 2 ;;
esac

script_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
remote_script="$script_dir/remote-bootstrap.sh"
[ -r "$remote_script" ] || { echo "::error::remote script not readable: $remote_script" >&2; exit 2; }

work_dir="$(mktemp -d)"
cleanup() { rm -rf -- "$work_dir"; }
trap cleanup EXIT HUP INT TERM

umask 077
key_file="$work_dir/deploy_key"
known_hosts="$work_dir/known_hosts"
printf '%s\n' "$GCP_GATEWAY_SSH_PRIVATE_KEY" > "$key_file"
chmod 600 "$key_file"

if [ -n "${GCP_GATEWAY_SSH_KNOWN_HOSTS:-}" ]; then
  printf '%s\n' "$GCP_GATEWAY_SSH_KNOWN_HOSTS" > "$known_hosts"
else
  ssh-keyscan -p "$port" -T 10 "$GCP_GATEWAY_SSH_HOST" >> "$known_hosts" 2>/dev/null || true
fi
if [ ! -s "$known_hosts" ]; then
  echo "::error title=SSH 호스트 키 확인 실패::${GCP_GATEWAY_SSH_HOST}:${port} 에서 SSH 호스트 키를 받지 못했습니다. 호스트/포트/방화벽을 확인하세요."
  exit 1
fi

SSH_OPTS=(
  -i "$key_file"
  -p "$port"
  -o BatchMode=yes
  -o ConnectTimeout=20
  -o StrictHostKeyChecking=yes
  -o UserKnownHostsFile="$known_hosts"
)

# 토큰은 암호화된 SSH 채널의 표준입력 첫 줄로만 보낸다(명령줄·로그에 남기지 않는다).
{
  printf '%s\n' "${GCP_GATEWAY_REPO_TOKEN:-}"
  printf "export REPO_SLUG='%s'\n" "$REPO_SLUG"
  printf "export WITH_CRAWL4AI='%s'\n" "$with_crawl4ai"
  cat -- "$remote_script"
} | ssh "${SSH_OPTS[@]}" "${GCP_GATEWAY_SSH_USER}@${GCP_GATEWAY_SSH_HOST}" \
    'IFS= read -r REPO_TOKEN; export REPO_TOKEN; bash -s'
