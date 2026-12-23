#!/usr/bin/env bash
# one-gateway VM 부팅 스크립트: Docker 설치 → 설정 저장소 clone/pull → compose up
# 인스턴스 메타데이터(repo_url, repo_ref, compose_dir)만 읽는다.
# 비밀값(infra/.env)은 메타데이터·저장소에 두지 않는다. 없으면 Docker·저장소까지만 준비하고 안내 후 끝낸다.
set -euo pipefail

log() { printf '[one-gateway-startup] %s\n' "$*"; }
die() { printf '[one-gateway-startup] 오류: %s\n' "$*" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive

# 1) 기본 도구 준비 (이미 있으면 그대로 둔다)
if ! command -v curl >/dev/null 2>&1 || ! command -v git >/dev/null 2>&1; then
  apt-get update -y
  apt-get install -y ca-certificates curl git
fi

META_URL="http://metadata.google.internal/computeMetadata/v1/instance/attributes"
meta() {
  curl -fsSL -H 'Metadata-Flavor: Google' "$META_URL/$1" 2>/dev/null || true
}

REPO_URL="$(meta repo_url)"
REPO_REF="$(meta repo_ref)"
COMPOSE_DIR="$(meta compose_dir)"
REPO_REF="${REPO_REF:-main}"
COMPOSE_DIR="${COMPOSE_DIR:-ai/playbooks/one-gateway-recovery/infra/gateway}"
[ -n "$REPO_URL" ] || die "인스턴스 메타데이터 repo_url 이 비어 있다 (terraform.tfvars 의 repo_url 확인)"

# 2) Docker Engine 과 compose 플러그인 설치 (Docker 공식 apt 저장소, Debian/Ubuntu 자동 선택)
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-debian}" in
    ubuntu) DOCKER_DISTRO="ubuntu" ;;
    *) DOCKER_DISTRO="debian" ;;
  esac
  curl -fsSL "https://download.docker.com/linux/${DOCKER_DISTRO}/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
    "$(dpkg --print-architecture)" "$DOCKER_DISTRO" "${VERSION_CODENAME:-bookworm}" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
  systemctl enable --now docker
fi

# 3) 설정 저장소 clone 또는 origin/$REPO_REF 로 강제 동기화
APP_DIR="/opt/one-gateway/repo"
mkdir -p "$(dirname "$APP_DIR")"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch --depth 1 --prune origin "$REPO_REF"
  git -C "$APP_DIR" checkout --force -B "$REPO_REF" "origin/$REPO_REF"
else
  git clone --depth 1 --branch "$REPO_REF" "$REPO_URL" "$APP_DIR"
fi

GATEWAY_DIR="$APP_DIR/$COMPOSE_DIR"
ENV_FILE="$GATEWAY_DIR/../.env"
[ -f "$GATEWAY_DIR/docker-compose.yml" ] || die "compose 파일이 없다: $GATEWAY_DIR/docker-compose.yml"

# 4) 비밀값 파일 확인 후 기동
if [ ! -f "$ENV_FILE" ]; then
  log "Docker 와 저장소는 준비됐지만 .env 가 없다: $ENV_FILE"
  log "비밀값은 git·메타데이터에 넣지 않는다. 로컬 보관본을 VM 으로 복사한 뒤 아래를 실행한다:"
  log "  cd $GATEWAY_DIR && docker compose --env-file ../.env up -d"
  exit 0
fi

cd "$GATEWAY_DIR"
docker compose --env-file ../.env up -d --remove-orphans
log "gateway 기동 완료: $GATEWAY_DIR"
