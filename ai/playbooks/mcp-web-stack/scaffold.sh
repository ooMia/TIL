#!/usr/bin/env bash
# mcp-web-stack 배포 플레이북 스캐폴딩 스크립트
#
# 목적: ai/playbooks/mcp-web-stack/README.md의 모듈(01~07)을 VM에서 단계별로 다시
#       실행하거나, --dry-run으로 실행 순서만 확인한다. 비밀값은 환경변수로만 받고
#       어디에도 출력하지 않는다.
#
# 사용:
#   scaffold.sh --all [--dry-run]
#   scaffold.sh --modules swap,docker,stack,verify [--with-crawl4ai] [--dry-run]
#   scaffold.sh --modules tunnel,ci,gcp          (안내 출력만)
#
# 모듈: swap docker stack tunnel ci gcp verify
#   swap    : 01-swap.md    — 4GB swap + vm.swappiness 영구 등록 (root)
#   docker  : 02-docker.md  — Docker CE + compose plugin 설치 (root)
#   stack   : 03-deploy-stack.md — mcp-web-stack 동기화(.git 유지) + bootstrap.sh
#   tunnel  : 04-tunnel-auth.md — Quick Tunnel + Caddy Bearer 안내 출력
#   gcp     : 05-gcp-canary.md  — GCP 1-Gateway VM 안내 출력
#   ci      : 06-ci-secrets.md  — GitHub Actions Secrets/Variables 안내 출력
#   verify  : 07-verify.md  — 외부 HTTPS 검증 (MCP_BASE_URL + 토큰 환경변수)
#
# 환경변수:
#   SWAPFILE=/swapfile SWAP_SIZE_GB=4 SWAPPINESS=20
#   STACK_DIR=$HOME/mcp-web-stack MCP_WEB_STACK_REPO=https://github.com/ooMia/mcp-web-stack.git
#   WITH_CRAWL4AI=0|1   DEPLOY_USER=<docker 그룹에 넣을 사용자>
#   verify 전용: MCP_BASE_URL, MCP_BEARER_TOKEN
#
# 지원 OS: Linux(Ubuntu/Debian, Rocky/RHEL 계열). 다른 OS에서는 --dry-run을 포함한 모든 모듈이
#          시작 전에 멈춘다(--help와 사용법 오류 2는 어디서나 같다).
# 종료 코드: 0 성공, 1 실행·검증 실패, 2 사용법 오류, 3 비지원 OS
set -euo pipefail

DRY_RUN=0
ALL=0
WITH_CRAWL4AI="${WITH_CRAWL4AI:-0}"
SWAPFILE="${SWAPFILE:-/swapfile}"
SWAP_SIZE_GB="${SWAP_SIZE_GB:-4}"
SWAPPINESS="${SWAPPINESS:-20}"
STACK_DIR="${STACK_DIR:-$HOME/mcp-web-stack}"
REPO_URL="${MCP_WEB_STACK_REPO:-https://github.com/ooMia/mcp-web-stack.git}"
ALL_MODULES="swap,docker,stack,tunnel,ci,gcp,verify"
MODULES=""
WORK_TMP=""

log() { printf '%s\n' "$*"; }
die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

die_usage() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 2
}

usage() {
  cat <<'EOF'
Usage: scaffold.sh (--all | --modules <list>) [options]

Options:
  --modules <list>   쉼표 구분 모듈: swap,docker,stack,tunnel,ci,gcp,verify
                     (반복 지정 가능: --modules swap --modules verify)
  --all              swap,docker,stack,tunnel,ci,gcp,verify 순서로 실행
  --with-crawl4ai    stack 모듈에서 bootstrap.sh --with-crawl4ai 사용
  --swappiness <N>   swap 모듈의 vm.swappiness (기본 20, 환경변수 SWAPPINESS)
  --dry-run          아무것도 바꾸지 않고 실행 계획만 출력
  -h, --help         이 도움말

Environment:
  SWAPFILE, SWAP_SIZE_GB, SWAPPINESS, STACK_DIR, MCP_WEB_STACK_REPO,
  WITH_CRAWL4AI, DEPLOY_USER
  verify: MCP_BASE_URL, MCP_BEARER_TOKEN
EOF
}

require_root() {
  if [ "$(id -u)" -ne 0 ]; then
    die "module '$1' needs root. Re-run with sudo (e.g. sudo -E bash $0 ...) or add --dry-run."
  fi
}

# ---------------------------------------------------------------------------
# 01 swap
# ---------------------------------------------------------------------------
do_swap() {
  log "== [swap] ${SWAPFILE} (${SWAP_SIZE_GB}G) swappiness=${SWAPPINESS}"
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] require root"
    log "[dry-run] read /proc/meminfo MemTotal; swapon --show"
    log "[dry-run] if ${SWAPFILE} missing: fallocate -l ${SWAP_SIZE_GB}G ${SWAPFILE} || dd if=/dev/zero of=${SWAPFILE} bs=1M count=$((SWAP_SIZE_GB * 1024)) status=none; chmod 600 ${SWAPFILE}; mkswap ${SWAPFILE}"
    log "[dry-run] swapon ${SWAPFILE} (unless already active)"
    log "[dry-run] append '${SWAPFILE} none swap sw 0 0' to /etc/fstab once"
    log "[dry-run] write vm.swappiness=${SWAPPINESS} to /etc/sysctl.d/99-swap.conf; sysctl -w vm.swappiness=${SWAPPINESS}"
    log "[dry-run] verify with: free -h; swapon --show; sysctl vm.swappiness"
    return 0
  fi
  require_root swap

  local mem_kb="unknown"
  if [ -r /proc/meminfo ]; then
    mem_kb="$(awk '/^MemTotal:/ {print $2; exit}' /proc/meminfo)"
  fi
  log "== MemTotal: ${mem_kb} kB"

  local created=0 active=0
  if [ ! -f "$SWAPFILE" ]; then
    log "== creating ${SWAPFILE}"
    fallocate -l "${SWAP_SIZE_GB}G" "$SWAPFILE" 2>/dev/null \
      || dd if=/dev/zero of="$SWAPFILE" bs=1M count=$((SWAP_SIZE_GB * 1024)) status=none
    created=1
  fi
  chmod 600 "$SWAPFILE"
  if swapon --show=NAME --noheadings 2>/dev/null | grep -qx "$SWAPFILE"; then
    active=1
  fi
  if [ "$active" = "0" ]; then
    if [ "$created" = "1" ]; then
      mkswap "$SWAPFILE" >/dev/null
    fi
    swapon "$SWAPFILE"
  fi

  if ! grep -qE "^[[:space:]]*${SWAPFILE}[[:space:]]" /etc/fstab; then
    printf '%s none swap sw 0 0\n' "$SWAPFILE" >> /etc/fstab
  fi

  printf 'vm.swappiness=%s\n' "$SWAPPINESS" > /etc/sysctl.d/99-swap.conf
  sysctl -w "vm.swappiness=${SWAPPINESS}" >/dev/null 2>&1 || true

  log "== verification"
  free -h || true
  swapon --show || true
  log "== vm.swappiness=$(cat /proc/sys/vm/swappiness 2>/dev/null || echo unknown)"
}

# ---------------------------------------------------------------------------
# 02 docker
# ---------------------------------------------------------------------------
do_docker() {
  log "== [docker] Docker CE + compose plugin"
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] detect distro from /etc/os-release (ID): rocky/rhel/centos/almalinux -> dnf repo centos; debian/ubuntu -> apt repo"
    log "[dry-run] install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
    log "[dry-run] systemctl enable --now docker"
    log "[dry-run] usermod -aG docker \${DEPLOY_USER:-\${SUDO_USER:-\$USER}} (if not already in docker group)"
    log "[dry-run] verify: docker --version; docker compose version; docker info"
    return 0
  fi
  require_root docker

  local os_id="" os_codename=""
  if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    os_id="$(printf '%s' "${ID:-}" | tr '[:upper:]' '[:lower:]')"
    os_codename="${VERSION_CODENAME:-}"
  fi
  log "== detected ID=${os_id:-unknown}"

  case "$os_id" in
    rocky|rhel|centos|almalinux|ol)
      dnf install -y dnf-plugins-core ca-certificates curl
      dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
      dnf install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
      ;;
    debian|ubuntu)
      apt-get update
      apt-get install -y ca-certificates curl git openssl
      install -m 0755 -d /etc/apt/keyrings
      curl -fsSL "https://download.docker.com/linux/${os_id}/gpg" -o /etc/apt/keyrings/docker.asc
      chmod a+r /etc/apt/keyrings/docker.asc
      if [ -z "$os_codename" ]; then
        die "VERSION_CODENAME not found in /etc/os-release"
      fi
      printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
        "$(dpkg --print-architecture)" "$os_id" "$os_codename" > /etc/apt/sources.list.d/docker.list
      apt-get update
      apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
      ;;
    *)
      die "unsupported distro ID: ${os_id:-unknown}. See ai/playbooks/mcp-web-stack/02-docker.md"
      ;;
  esac

  systemctl enable --now docker

  local deploy_user="${DEPLOY_USER:-${SUDO_USER:-$(id -un)}}"
  if [ -n "$deploy_user" ] && id "$deploy_user" >/dev/null 2>&1; then
    if ! id -nG "$deploy_user" | tr ' ' '\n' | grep -qx docker; then
      usermod -aG docker "$deploy_user"
      log "== added ${deploy_user} to docker group (re-login or run: newgrp docker)"
    fi
  fi

  docker --version
  docker compose version
}

# ---------------------------------------------------------------------------
# 03 stack
# ---------------------------------------------------------------------------
do_stack() {
  local crawl_flag=""
  if [ "$WITH_CRAWL4AI" = "1" ] || [ "$WITH_CRAWL4AI" = "true" ]; then
    crawl_flag="--with-crawl4ai"
  fi
  log "== [stack] ${STACK_DIR} (bootstrap: ${crawl_flag:-base})"
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] if ${STACK_DIR}/.git exists: git -C ${STACK_DIR} fetch origin main && git checkout main && git pull --ff-only origin main"
    log "[dry-run] elif ${STACK_DIR} missing or empty: git clone --branch main ${REPO_URL} ${STACK_DIR}"
    log "[dry-run] else: stop (non-empty dir without .git would break git pull --ff-only)"
    log "[dry-run] cd ${STACK_DIR} && HIDE_SECRETS=1 bash scripts/bootstrap.sh ${crawl_flag}"
    log "[dry-run] docker compose ps (profile browser-tools when --with-crawl4ai); free -h; df -h /"
    log "[dry-run] secrets stay in .env and .runtime/connection-info.txt (chmod 600)"
    return 0
  fi

  command -v git >/dev/null 2>&1 || die "git is required for the stack module"

  if [ -d "$STACK_DIR/.git" ]; then
    log "== updating existing checkout"
    git -C "$STACK_DIR" fetch origin main
    git -C "$STACK_DIR" checkout main
    git -C "$STACK_DIR" pull --ff-only origin main
  elif [ ! -e "$STACK_DIR" ] || { [ -d "$STACK_DIR" ] && [ -z "$(ls -A "$STACK_DIR" 2>/dev/null)" ]; }; then
    log "== cloning ${REPO_URL}"
    git clone --branch main "$REPO_URL" "$STACK_DIR"
  else
    die "${STACK_DIR} exists but has no .git and is not empty. Keep .git (git pull --ff-only) or move the directory aside first. See 03-deploy-stack.md."
  fi

  log "== running bootstrap.sh (HIDE_SECRETS=1)"
  # shellcheck disable=SC2086
  ( cd "$STACK_DIR" && HIDE_SECRETS=1 bash scripts/bootstrap.sh $crawl_flag )

  log "== containers"
  if [ -n "$crawl_flag" ]; then
    ( cd "$STACK_DIR" && docker compose --profile browser-tools ps ) || true
  else
    ( cd "$STACK_DIR" && docker compose ps ) || true
  fi
  log "== memory / disk"
  free -h || true
  df -h / || true
}

# ---------------------------------------------------------------------------
# guide-only modules: tunnel / gcp / ci
# ---------------------------------------------------------------------------
do_tunnel() {
  cat <<'EOF'
== [tunnel] cloudflared Quick Tunnel + Caddy Bearer gateway (04-tunnel-auth.md)
- Host ports are not published; only cloudflared reaches caddy:8080 over mcp_net.
- Routes: GET /health -> 200 (no auth); /mcp, /mcp/* -> Bearer -> searxncrawl:9555;
  /crawl4ai/* -> Bearer -> crawl4ai:11235 (Caddy injects CRAWL4AI_API_TOKEN);
  anything else -> 404. 401 responses intentionally have no WWW-Authenticate header.
- Quick Tunnel limits: no uptime SLA, hostname changes on restart, 200 in-flight (429),
  no SSE, --allowed-mail is interactive only.
- After any cloudflared restart: read the new URL without printing tokens:
    cd "$HOME/mcp-web-stack" && HIDE_SECRETS=1 bash scripts/bootstrap.sh --print-guide
  or read .runtime/connection-info.txt (chmod 600).
EOF
}

do_gcp() {
  cat <<'EOF'
== [gcp] GCP one-gateway checklist (05-gcp-canary.md)
- e2-small (2 vCPU shared, 2 GB RAM), 30GB balanced PD, Debian 13 (trixie), ~US$15.23/mo always-on.
  (Seoul region basis; connected external IPv4 is billed separately: $0.005/hr ≈ $3.65/mo)
- Register the public key via instance metadata ssh-keys="<user>:<openssh-pubkey>" (never commit keys).
- On-demand option: stop -> TERMINATED (CPU/RAM $0; disk ~ $3/mo; ephemeral external IP released).
  After start, update GCP_GATEWAY_SSH_HOST and the new Quick Tunnel URL.
- Secret Manager option: Always Free tier 6 active versions / 10,000 access ops / 3 rotation alerts per month.
  References: https://cloud.google.com/secret-manager/pricing
              https://docs.cloud.google.com/compute/docs/instances/suspend-stop-reset-instances-overview
- Then run: swap (SWAPPINESS=10) -> docker -> stack -> verify.
EOF
}

do_ci() {
  cat <<'EOF'
== [ci] GitHub Actions Secrets/Variables in ooMia/mcp-web-stack (06-ci-secrets.md)
- Secrets: GCP_GATEWAY_SSH_HOST, GCP_GATEWAY_SSH_USER, GCP_GATEWAY_SSH_PORT(opt), GCP_GATEWAY_SSH_PRIVATE_KEY,
           GCP_GATEWAY_REPO_TOKEN(opt)
- Variables: GCP_GATEWAY_SSH_KNOWN_HOSTS(opt), DEPLOY_REPO_SLUG(opt), WITH_CRAWL4AI(opt)
- Standard names from ai/VAULT_NAMING.md (<SCOPE>_<SERVICE>_<ROLE>); old SSH_*/GCP_SSH_* names are retired.
- SSH keys must be multiline PEM text (not base64 one line).
- workflow_dispatch only -> deploy-gcp (single GCP gateway VM); no deploy-moduai fallback.
- Tokens are never printed: the workflow calls HIDE_SECRETS=1 bash scripts/bootstrap.sh.
EOF
}

# ---------------------------------------------------------------------------
# 07 verify
# ---------------------------------------------------------------------------
do_verify() {
  log "== [verify] external HTTPS checks (07-verify.md)"
  if [ "$DRY_RUN" = "1" ]; then
    log "[dry-run] requires env MCP_BASE_URL and MCP_BEARER_TOKEN"
    log "[dry-run] 1 GET  /health                           no auth -> 200"
    log "[dry-run] 2 POST /mcp initialize                   no auth -> 401"
    log "[dry-run] 3 POST /crawl4ai/md                      no auth -> 401"
    log "[dry-run] 4 POST /mcp initialize                   Bearer  -> 200 + Mcp-Session-Id"
    log "[dry-run] 5 POST /mcp notifications/initialized    Bearer  -> 2xx (202)"
    log "[dry-run] 6 POST /mcp tools/list                   Bearer  -> 200 (crawl, crawl_site, search)"
    log "[dry-run] 7 POST /mcp tools/call search            Bearer  -> 200, no error"
    log "[dry-run] 8 POST /crawl4ai/md example.com          Bearer  -> 200 success true"
    log "[dry-run] 9 GET  /                                 no auth -> 404"
    return 0
  fi

  local base="${MCP_BASE_URL:-}"
  local token="${MCP_BEARER_TOKEN:-}"
  [ -n "$base" ] || die "MCP_BASE_URL is required for verify (e.g. https://<random>.trycloudflare.com)"
  [ -n "$token" ] || die "MCP_BEARER_TOKEN is required for verify"
  base="${base%/}"
  command -v curl >/dev/null 2>&1 || die "curl is required for verify"

  WORK_TMP="$(mktemp -d)" || die "mktemp failed"
  trap 'if [ -n "${WORK_TMP:-}" ] && [ -d "${WORK_TMP}" ]; then rm -rf -- "${WORK_TMP}"; fi' EXIT

  local pass=0 fail=0 session=""
  HTTP_CODE=""

  # request <method> <path> <auth yes|no> [json body]
  request() {
    local method="$1" path="$2" auth="$3" body="${4:-}"
    : > "${WORK_TMP}/body"
    : > "${WORK_TMP}/hdr"
    local args=(-sS -m 90 -o "${WORK_TMP}/body" -D "${WORK_TMP}/hdr" -w '%{http_code}' -X "$method"
      -H "Accept: application/json, text/event-stream")
    if [ "$auth" = "yes" ]; then
      args+=(-H "Authorization: Bearer ${token}")
      if [ -n "$session" ]; then
        args+=(-H "Mcp-Session-Id: ${session}")
      fi
    fi
    if [ -n "$body" ]; then
      args+=(-H "Content-Type: application/json" --data-binary "$body")
    fi
    HTTP_CODE="$(curl "${args[@]}" "${base}${path}" || true)"
  }

  pass_line() { pass=$((pass + 1)); log "PASS  $1 (status ${HTTP_CODE})"; }
  fail_line() { fail=$((fail + 1)); log "FAIL  $1 (expected $2, got ${HTTP_CODE})"; }
  expect_code() {
    local name="$1" want="$2"
    if [ "$HTTP_CODE" = "$want" ]; then pass_line "$name"; else fail_line "$name" "$want"; fi
  }
  body_has() {
    local name="$1" pattern="$2"
    if grep -Eq "$pattern" "${WORK_TMP}/body"; then
      pass=$((pass + 1)); log "PASS  ${name} (body)"
    else
      fail=$((fail + 1)); log "FAIL  ${name} (body missing pattern: ${pattern})"
    fi
  }

  # 1) GET /health (no auth) -> 200
  request GET /health no
  expect_code "health" 200

  # 2) POST /mcp no auth -> 401
  request POST /mcp no '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'
  expect_code "mcp_noauth" 401

  # 3) POST /crawl4ai/md no auth -> 401
  request POST /crawl4ai/md no '{"url":"https://example.com"}'
  expect_code "crawl4ai_noauth" 401

  # 4) Bearer initialize -> 200 + session
  request POST /mcp yes '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"scaffold-verify","version":"0.1"}}}'
  expect_code "mcp_initialize" 200
  session="$(sed -n 's/^[Mm][Cc][Pp]-[Ss][Ee][Ss][Ss][Ii][Oo][Nn]-[Ii][Dd]:[[:space:]]*//p' "${WORK_TMP}/hdr" | tr -d '\r' | tail -n 1)"
  if [ -n "$session" ]; then
    pass=$((pass + 1)); log "PASS  mcp_session_header"
    body_has "mcp_initialize_serverInfo" '"serverInfo"'
  else
    fail=$((fail + 1)); log "FAIL  mcp_session_header (Mcp-Session-Id missing)"
  fi

  # 5) notifications/initialized -> 2xx
  request POST /mcp yes '{"jsonrpc":"2.0","method":"notifications/initialized"}'
  case "$HTTP_CODE" in
    2??) pass_line "mcp_initialized" ;;
    *) fail_line "mcp_initialized" "2xx" ;;
  esac

  # 6) tools/list -> 200 with crawl/search
  request POST /mcp yes '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'
  expect_code "mcp_tools_list" 200
  body_has "tools_has_crawl" '"crawl"'
  body_has "tools_has_search" '"search"'

  # 7) tools/call search -> 200 without JSON-RPC error
  request POST /mcp yes '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"search","arguments":{"query":"OpenAI official website"}}}'
  expect_code "mcp_search" 200
  if [ "$HTTP_CODE" != "200" ]; then
    fail=$((fail + 1)); log "FAIL  mcp_search_no_error (no JSON-RPC result at status ${HTTP_CODE})"
  elif grep -q '"error"' "${WORK_TMP}/body"; then
    fail=$((fail + 1)); log "FAIL  mcp_search_no_error (body contains \"error\")"
  else
    pass=$((pass + 1)); log "PASS  mcp_search_no_error"
  fi

  # 8) Bearer /crawl4ai/md -> 200 success true
  request POST /crawl4ai/md yes '{"url":"https://example.com"}'
  expect_code "crawl4ai_md" 200
  body_has "crawl4ai_success_true" '"success"[[:space:]]*:[[:space:]]*true'

  # 9) GET / -> 404
  request GET / no
  expect_code "root_404" 404

  if [ "$fail" -eq 0 ]; then
    log "verify: OK (${pass}/${pass})"
  else
    log "verify: FAILED (${pass} passed, ${fail} failed)"
    exit 1
  fi
}

# ---------------------------------------------------------------------------
# argument parsing
# ---------------------------------------------------------------------------
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --all) ALL=1 ;;
    --with-crawl4ai) WITH_CRAWL4AI=1 ;;
    --swappiness)
      [ "$#" -ge 2 ] || die_usage "--swappiness requires a value"
      SWAPPINESS="$2"
      shift
      ;;
    --swappiness=*) SWAPPINESS="${1#*=}" ;;
    --modules)
      [ "$#" -ge 2 ] || die_usage "--modules requires a value"
      MODULES="${MODULES:+${MODULES},}$2"
      shift
      ;;
    --modules=*) MODULES="${MODULES:+${MODULES},}${1#*=}" ;;
    -h|--help) usage; exit 0 ;;
    *)
      printf 'ERROR: unknown option: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

case "$SWAPPINESS" in
  ''|*[!0-9]*) printf 'ERROR: SWAPPINESS must be a number: %s\n' "$SWAPPINESS" >&2; exit 2 ;;
esac
case "$SWAP_SIZE_GB" in
  ''|*[!0-9]*) printf 'ERROR: SWAP_SIZE_GB must be a number: %s\n' "$SWAP_SIZE_GB" >&2; exit 2 ;;
esac

if [ "$ALL" = "1" ]; then
  if [ -n "$MODULES" ]; then
    printf 'ERROR: use either --all or --modules, not both\n' >&2
    exit 2
  fi
  MODULES="$ALL_MODULES"
fi
if [ -z "$MODULES" ]; then
  usage >&2
  exit 2
fi

IFS=',' read -r -a mod_list <<< "$MODULES"
# 모든 모듈 이름을 먼저 검증한다(하나라도 틀리면 아무 단계도 실행하지 않는다).
for m in "${mod_list[@]}"; do
  case "$m" in
    swap|docker|stack|tunnel|ci|gcp|verify) ;;
    *) printf 'ERROR: unknown module: %s (allowed: swap,docker,stack,tunnel,ci,gcp,verify)\n' "$m" >&2; exit 2 ;;
  esac
done

# 첫 모듈을 실행하기 전에 한 번만 확인한다.
os_name="$(uname -s 2>/dev/null || true)"
if [ "$os_name" != "Linux" ]; then
  printf 'ERROR: unsupported OS: %s\n' "${os_name:-unknown}" >&2
  printf 'Supported: Linux (distro: Ubuntu/Debian or Rocky/RHEL family). Run this on the target Linux VM or in WSL.\n' >&2
  exit 3
fi

seen=","
ran=""
for m in "${mod_list[@]}"; do
  case "$seen" in
    *",${m},"*) continue ;;
  esac
  seen="${seen}${m},"
  ran="${ran:+${ran},}${m}"
  case "$m" in
    swap) do_swap ;;
    docker) do_docker ;;
    stack) do_stack ;;
    tunnel) do_tunnel ;;
    ci) do_ci ;;
    gcp) do_gcp ;;
    verify) do_verify ;;
  esac
done

log "scaffold: done (modules: ${ran})"
