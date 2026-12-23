#!/usr/bin/env bash
# deploy-gcp-gateway.sh 가 ssh 표준입력으로 보내는 원격 스크립트(GCP 게이트웨이 VM 에서 실행).
# 표준입력 첫 줄: REPO_TOKEN. 앞서 export 된 REPO_SLUG, WITH_CRAWL4AI 를 쓴다.
set -euo pipefail

[ -n "${REPO_TOKEN:-}" ] || { echo "ERROR: REPO_TOKEN was not passed" >&2; exit 1; }
: "${REPO_SLUG:?REPO_SLUG is required}"

REPO_DIR="${HOME}/mcp-web-stack"
ASKPASS="$(mktemp)"
trap 'rm -f -- "$ASKPASS"' EXIT
cat > "$ASKPASS" <<'EOF_ASKPASS'
#!/bin/sh
case "$1" in
  *sername*) printf '%s\n' "x-access-token" ;;
  *) printf '%s\n' "${REPO_TOKEN:-}" ;;
esac
EOF_ASKPASS
chmod 700 "$ASKPASS"
export GIT_ASKPASS="$ASKPASS"
export GIT_TERMINAL_PROMPT=0
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0=credential.helper
export GIT_CONFIG_VALUE_0=

REPO_URL="https://github.com/${REPO_SLUG}.git"
if [ ! -d "$REPO_DIR/.git" ]; then
  echo "==> cloning ${REPO_SLUG} into ${REPO_DIR}"
  git clone --branch main "$REPO_URL" "$REPO_DIR"
fi
cd "$REPO_DIR"
git fetch origin main
git checkout main
git pull --ff-only origin main

if [ "${WITH_CRAWL4AI:-false}" = "true" ]; then
  HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai
else
  HIDE_SECRETS=1 bash scripts/bootstrap.sh
fi

ls -l "${REPO_DIR}/.runtime/connection-info.txt"
