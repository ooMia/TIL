#!/usr/bin/env bash
# deploy.yaml "Check required secrets" 단계.
# 필수 시크릿(표준 이름)이 있는지 확인하고, 성공하면 ssh_port 를 GITHUB_OUTPUT 에 쓴다.
# 입력 환경변수: GCP_GATEWAY_SSH_HOST, GCP_GATEWAY_SSH_USER, GCP_GATEWAY_SSH_PRIVATE_KEY (필수)
#               GCP_GATEWAY_SSH_PORT (선택, 기본 22)
#               GITHUB_STEP_SUMMARY, GITHUB_OUTPUT (Actions 가 제공)
# 종료 코드: 0 통과, 1 누락·형식 오류, 2 출력 경로 오류
set -euo pipefail

missing=()
[ -n "${GCP_GATEWAY_SSH_HOST:-}" ] || missing+=("GCP_GATEWAY_SSH_HOST")
[ -n "${GCP_GATEWAY_SSH_USER:-}" ] || missing+=("GCP_GATEWAY_SSH_USER")
[ -n "${GCP_GATEWAY_SSH_PRIVATE_KEY:-}" ] || missing+=("GCP_GATEWAY_SSH_PRIVATE_KEY")

if [ "${#missing[@]}" -gt 0 ]; then
  {
    echo "### GCP VM 배포를 건너뜁니다 — GCP SSH Secrets가 아직 설정되지 않았습니다"
    echo ""
    echo "누락된 Secrets: \`${missing[*]}\`"
    echo ""
    echo "등록할 Secrets: \`GCP_GATEWAY_SSH_HOST\`, \`GCP_GATEWAY_SSH_USER\`, \`GCP_GATEWAY_SSH_PORT\`(선택, 기본 22), \`GCP_GATEWAY_SSH_PRIVATE_KEY\`"
  } >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
  echo "::notice title=GCP SSH Secrets 미설정::GCP VM 배포를 건너뜁니다. Settings → Secrets에 GCP_GATEWAY_SSH_HOST, GCP_GATEWAY_SSH_USER, GCP_GATEWAY_SSH_PRIVATE_KEY를 등록하세요."
  exit 1
fi

port="${GCP_GATEWAY_SSH_PORT:-22}"
case "$port" in
  ''|*[!0-9]*)
    echo "::error title=GCP_GATEWAY_SSH_PORT 형식 오류::숫자만 써야 합니다: ${port}" >&2
    exit 1
    ;;
esac
if [ "${#port}" -gt 5 ] || [ "$((10#$port))" -lt 1 ] || [ "$((10#$port))" -gt 65535 ]; then
  echo "::error title=GCP_GATEWAY_SSH_PORT 형식 오류::1–65535 범위의 포트여야 합니다: ${port}" >&2
  exit 1
fi

if [ -z "${GITHUB_OUTPUT:-}" ]; then
  echo "::error::GITHUB_OUTPUT is not set" >&2
  exit 2
fi
echo "ssh_port=${port}" >> "$GITHUB_OUTPUT"
