#!/usr/bin/env bash
# audit-vm-finops.sh — 소형 Linux VM의 FinOps 점검 항목을 읽기 전용으로 수집한다.
#
# 수집 항목: 루트 디스크 사용률, 메모리·swap, Docker `system df`,
#            실행 중 컨테이너의 메모리 사용량, cloudflared 중복 실행 여부.
# 원칙: 파일·컨테이너·이미지·설정을 바꾸지 않는다. `docker stats --no-stream`은
#       한 번 측정하고 끝나며, 출력은 텍스트 또는 JSON으로만 내보낸다.
# 사용: audit-vm-finops.sh [--json|--text] [--strict] [--disk-path PATH]
#                          [--disk-warn-pct N] [--disk-crit-pct N] [--swap-warn-pct N]
# 종료 코드: 0 점검 성공(경고는 warnings에 기록), 1 --strict에서 경고 있음,
#            2 사용법·디스크 경로 오류, 3 비지원 OS
# 지원 OS: Linux. 다른 OS에서는 수집을 시작하기 전에 멈춘다(--help는 어디서나 동작).
# 의존성: bash 3.2+, df, free, ps. docker는 있으면 사용하고 없으면 건너뛴다.
set -u

MODE="text"
STRICT=0
DISK_PATH="/"
DISK_WARN_PCT=80
DISK_CRIT_PCT=90
SWAP_WARN_PCT=80

usage() {
  cat <<'EOF'
사용법: audit-vm-finops.sh [옵션]

읽기 전용 GCP FinOps VM 점검 도구. 아무것도 변경하지 않는다.

옵션:
  --json                 결과를 JSON(gcp-finops-vm-audit/v1)으로 출력
  --text                 결과를 사람이 읽는 텍스트로 출력 (기본)
  --strict               warnings가 하나라도 있으면 종료 코드 1
  --disk-path PATH       점검할 마운트 경로 (기본 /)
  --disk-warn-pct N      디스크 경고 기준 사용률 %, 기본 80
  --disk-crit-pct N      디스크 심각 기준 사용률 %, 기본 90
  --swap-warn-pct N      swap 경고 기준 사용률 %, 기본 80
  -h, --help             이 도움말

예:
  bash ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh
  bash ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh --json --strict
EOF
}

die_usage() {
  printf '오류: %s\n' "$1" >&2
  printf '도움말: --help\n' >&2
  exit 2
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --json) MODE="json" ;;
    --text) MODE="text" ;;
    --strict) STRICT=1 ;;
    --disk-path)
      [ "$#" -ge 2 ] || die_usage "--disk-path 값이 없다"
      DISK_PATH="$2"; shift ;;
    --disk-warn-pct)
      [ "$#" -ge 2 ] || die_usage "--disk-warn-pct 값이 없다"
      DISK_WARN_PCT="$2"; shift ;;
    --disk-crit-pct)
      [ "$#" -ge 2 ] || die_usage "--disk-crit-pct 값이 없다"
      DISK_CRIT_PCT="$2"; shift ;;
    --swap-warn-pct)
      [ "$#" -ge 2 ] || die_usage "--swap-warn-pct 값이 없다"
      SWAP_WARN_PCT="$2"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die_usage "알 수 없는 옵션: $1" ;;
  esac
  shift
done

is_pct() {
  case "$1" in
    ''|*[!0-9]*) return 1 ;;
  esac
  [ "$1" -ge 0 ] && [ "$1" -le 100 ]
}
is_pct "$DISK_WARN_PCT" || die_usage "--disk-warn-pct는 0–100 정수여야 한다"
is_pct "$DISK_CRIT_PCT" || die_usage "--disk-crit-pct는 0–100 정수여야 한다"
is_pct "$SWAP_WARN_PCT" || die_usage "--swap-warn-pct는 0–100 정수여야 한다"

# 수집 명령보다 먼저 확인한다. macOS에는 free가 없어 메모리 항목이 빈 채로 성공할 수 있었다.
# uname 명령이 없는 최소 환경에서만 커널이 알려 주는 이름을 읽는다. 그것도 없으면 비지원으로 본다.
OS_NAME=""
if command -v uname >/dev/null 2>&1; then
  OS_NAME="$(uname -s)"
elif [ -r /proc/sys/kernel/ostype ]; then
  read -r OS_NAME </proc/sys/kernel/ostype
fi
if [ "$OS_NAME" != "Linux" ]; then
  printf '오류: 지원하지 않는 OS다: %s\n' "${OS_NAME:-확인 불가}" >&2
  printf '지원 OS: Linux. 점검할 Linux VM에 SSH로 접속해 다시 실행한다.\n' >&2
  exit 3
fi

json_escape() {
  printf '%s' "$1" | tr '\r\n\t' '   ' | sed 's/\\/\\\\/g; s/"/\\"/g'
}

json_array_from_lines() {
  first=1
  printf '['
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    if [ "$first" -eq 1 ]; then first=0; else printf ','; fi
    printf '"%s"' "$(json_escape "$line")"
  done
  printf ']'
}

num_or_null() {
  case "$1" in
    ''|*[!0-9-]*) printf 'null' ;;
    -*) printf 'null' ;;
    *) printf '%s' "$1" ;;
  esac
}

WARNINGS_JSON=""
WARNINGS_TEXT=""
WARNING_COUNT=0
add_warning() {
  if [ -n "$WARNINGS_JSON" ]; then WARNINGS_JSON="$WARNINGS_JSON,"; fi
  WARNINGS_JSON="$WARNINGS_JSON\"$(json_escape "$1")\""
  WARNINGS_TEXT="${WARNINGS_TEXT}- $1
"
  WARNING_COUNT=$((WARNING_COUNT + 1))
}

HOST_NAME="$(hostname 2>/dev/null || printf 'unknown')"
GENERATED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || printf 'unknown')"

# --- 1. 디스크 ---
disk_raw="$(df -Pk "$DISK_PATH" 2>/dev/null | awk 'NR==2 {print $1 "\t" $2 "\t" $3 "\t" $4 "\t" $5; exit}')"
if [ -z "$disk_raw" ]; then
  printf '오류: 디스크 경로를 읽지 못했다: %s\n' "$DISK_PATH" >&2
  exit 2
fi
d_fs="$(printf '%s\n' "$disk_raw" | awk -F'\t' '{print $1}')"
d_size="$(printf '%s\n' "$disk_raw" | awk -F'\t' '{print $2}')"
d_used="$(printf '%s\n' "$disk_raw" | awk -F'\t' '{print $3}')"
d_avail="$(printf '%s\n' "$disk_raw" | awk -F'\t' '{print $4}')"
d_pct_raw="$(printf '%s\n' "$disk_raw" | awk -F'\t' '{print $5}')"
d_pct="${d_pct_raw%\%}"
if ! is_pct "$d_pct"; then
  add_warning "디스크 사용률을 해석하지 못했다: $d_pct_raw"
elif [ "$d_pct" -ge "$DISK_CRIT_PCT" ]; then
  add_warning "디스크 심각: ${d_pct}% 사용 (기준 ${DISK_CRIT_PCT}%) — df -h '$DISK_PATH', docker system df 확인"
elif [ "$d_pct" -ge "$DISK_WARN_PCT" ]; then
  add_warning "디스크 경고: ${d_pct}% 사용 (기준 ${DISK_WARN_PCT}%) — docker system df로 회수 가능량 확인"
fi

# --- 2. 메모리·swap (MiB) ---
mem_line="$(free -m 2>/dev/null | awk '$1=="Mem:" {print $2 "\t" $3 "\t" $4 "\t" ($7=="" ? "" : $7); exit}')"
swap_line="$(free -m 2>/dev/null | awk '$1=="Swap:" {print $2 "\t" $3 "\t" $4; exit}')"
m_total="$(printf '%s\n' "$mem_line" | awk -F'\t' '{print $1}')"
m_used="$(printf '%s\n' "$mem_line" | awk -F'\t' '{print $2}')"
m_free="$(printf '%s\n' "$mem_line" | awk -F'\t' '{print $3}')"
m_avail="$(printf '%s\n' "$mem_line" | awk -F'\t' '{print $4}')"
s_total="$(printf '%s\n' "$swap_line" | awk -F'\t' '{print $1}')"
s_used="$(printf '%s\n' "$swap_line" | awk -F'\t' '{print $2}')"
s_free="$(printf '%s\n' "$swap_line" | awk -F'\t' '{print $3}')"
if [ -z "$mem_line" ]; then
  add_warning "free -m 출력을 해석하지 못했다"
fi
s_pct=""
if [ -n "$s_total" ] && [ "$s_total" -gt 0 ] 2>/dev/null; then
  s_pct=$(( s_used * 100 / s_total ))
  if [ "$s_pct" -ge "$SWAP_WARN_PCT" ]; then
    add_warning "swap 경고: ${s_pct}% 사용 (기준 ${SWAP_WARN_PCT}%) — free -m, 컨테이너 메모리 한도 확인"
  fi
fi

# --- 3. Docker ---
DOCKER_AVAILABLE="false"
DOCKER_PS_OK="false"
DOCKER_ERROR=""
DF_JSON="[]"
CONTAINERS_JSON="[]"
CONTAINER_COUNT=0
CF_CONTAINER_NAMES=""

if ! command -v docker >/dev/null 2>&1; then
  DOCKER_ERROR="docker 명령 없음"
elif ! docker info >/dev/null 2>&1; then
  DOCKER_ERROR="docker daemon에 연결할 수 없다"
else
  DOCKER_AVAILABLE="true"

  if df_lines="$(docker system df --format '{{.Type}}|{{.TotalCount}}|{{.Size}}|{{.Reclaimable}}' 2>/dev/null)"; then
    df_json=""
    while IFS='|' read -r c_type c_count c_size c_reclaim; do
      [ -n "$c_type" ] || continue
      [ -n "$df_json" ] && df_json="$df_json,"
      df_json="$df_json{\"type\":\"$(json_escape "$c_type")\",\"total_count\":$(num_or_null "$c_count"),\"size\":\"$(json_escape "$c_size")\",\"reclaimable\":\"$(json_escape "$c_reclaim")\"}"
    done <<EOF
$df_lines
EOF
    DF_JSON="[$df_json]"
  else
    DOCKER_ERROR="docker system df 실패"
    add_warning "docker system df 출력을 가져오지 못했다"
  fi

  if ps_lines="$(docker ps --format '{{.Names}}|{{.Status}}|{{.Image}}' 2>/dev/null)"; then
    CONTAINER_COUNT="$(printf '%s\n' "$ps_lines" | awk 'NF {n++} END {print n+0}')"
    DOCKER_PS_OK="true"
  else
    ps_lines=""
    DOCKER_ERROR="${DOCKER_ERROR:+$DOCKER_ERROR; }docker ps 실패"
    add_warning "docker ps 출력을 가져오지 못했다"
  fi

  if ! stats_lines="$(docker stats --no-stream --format '{{.Name}}|{{.MemUsage}}|{{.MemPerc}}' 2>/dev/null)"; then
    stats_lines=""
    DOCKER_ERROR="${DOCKER_ERROR:+$DOCKER_ERROR; }docker stats 실패"
    add_warning "docker stats 출력을 가져오지 못했다"
  fi
  names_for_cf=""
  containers_json_body=""
  while IFS='|' read -r c_name c_status c_image; do
    [ -n "$c_name" ] || continue
    c_mem_usage=""; c_mem_pct=""
    stats_match="$(printf '%s\n' "$stats_lines" | awk -F'|' -v n="$c_name" '$1==n {print $2 "|" $3; exit}')"
    if [ -n "$stats_match" ]; then
      c_mem_usage="$(printf '%s\n' "$stats_match" | awk -F'|' '{print $1}')"
      c_mem_pct="$(printf '%s\n' "$stats_match" | awk -F'|' '{print $2}')"
    fi
    [ -n "$containers_json_body" ] && containers_json_body="$containers_json_body,"
    containers_json_body="$containers_json_body{\"name\":\"$(json_escape "$c_name")\",\"status\":\"$(json_escape "$c_status")\",\"image\":\"$(json_escape "$c_image")\",\"mem_usage\":\"$(json_escape "$c_mem_usage")\",\"mem_percent\":\"$(json_escape "$c_mem_pct")\"}"
    case "$(printf '%s %s' "$c_name" "$c_image" | tr '[:upper:]' '[:lower:]')" in
      *cloudflared*)
        if [ -n "$names_for_cf" ]; then names_for_cf="$names_for_cf
$c_name"; else names_for_cf="$c_name"; fi ;;
    esac
  done <<EOF
$ps_lines
EOF
  CONTAINERS_JSON="[$containers_json_body]"
  CF_CONTAINER_NAMES="$names_for_cf"
fi

# --- 4. 호스트의 cloudflared 프로세스 ---
# 호스트의 ps에는 컨테이너 안 프로세스도 보인다. 위에서 컨테이너로 센 것은 cgroup으로 걸러 두 번 세지 않는다.
CF_HOST_PROCS="$(ps -eo pid=,comm=,cgroup= 2>/dev/null | awk -v skip="${DOCKER_PS_OK:-false}" 'tolower($2) ~ /^cloudflared/ && !(skip == "true" && $3 ~ /docker/) {print $1 ":" $2}' || true)"
cf_container_count=0
if [ -n "$CF_CONTAINER_NAMES" ]; then
  cf_container_count="$(printf '%s\n' "$CF_CONTAINER_NAMES" | awk 'NF {n++} END {print n+0}')"
fi
cf_host_count=0
if [ -n "$CF_HOST_PROCS" ]; then
  cf_host_count="$(printf '%s\n' "$CF_HOST_PROCS" | awk 'NF {n++} END {print n+0}')"
fi
CF_TOTAL=$((cf_container_count + cf_host_count))
CF_DUPLICATE="false"
if [ "$CF_TOTAL" -ge 2 ]; then
  CF_DUPLICATE="true"
  add_warning "cloudflared 중복 후보 ${CF_TOTAL}개(컨테이너 ${cf_container_count}, 호스트 프로세스 ${cf_host_count}) — Named Tunnel로 통일했는지 확인"
fi

CF_CONTAINER_JSON="$(printf '%s\n' "$CF_CONTAINER_NAMES" | json_array_from_lines)"
CF_HOST_JSON="$(printf '%s\n' "$CF_HOST_PROCS" | json_array_from_lines)"

if [ "$MODE" = "json" ]; then
  printf '{\n'
  printf '  "schema": "gcp-finops-vm-audit/v1",\n'
  printf '  "generated_at": "%s",\n' "$(json_escape "$GENERATED_AT")"
  printf '  "host": "%s",\n' "$(json_escape "$HOST_NAME")"
  printf '  "read_only": true,\n'
  printf '  "thresholds": {"disk_warn_pct": %s, "disk_crit_pct": %s, "swap_warn_pct": %s},\n' "$DISK_WARN_PCT" "$DISK_CRIT_PCT" "$SWAP_WARN_PCT"
  printf '  "disk": {"path": "%s", "filesystem": "%s", "size_kib": %s, "used_kib": %s, "avail_kib": %s, "use_pct": %s},\n' \
    "$(json_escape "$DISK_PATH")" "$(json_escape "$d_fs")" "$(num_or_null "$d_size")" "$(num_or_null "$d_used")" "$(num_or_null "$d_avail")" "$(num_or_null "$d_pct")"
  printf '  "memory": {"total_mib": %s, "used_mib": %s, "free_mib": %s, "available_mib": %s},\n' \
    "$(num_or_null "$m_total")" "$(num_or_null "$m_used")" "$(num_or_null "$m_free")" "$(num_or_null "$m_avail")"
  printf '  "swap": {"total_mib": %s, "used_mib": %s, "free_mib": %s, "used_pct": %s},\n' \
    "$(num_or_null "$s_total")" "$(num_or_null "$s_used")" "$(num_or_null "$s_free")" "$(num_or_null "$s_pct")"
  printf '  "docker": {"available": %s, "error": "%s", "system_df": %s, "containers": %s},\n' \
    "$DOCKER_AVAILABLE" "$(json_escape "$DOCKER_ERROR")" "$DF_JSON" "$CONTAINERS_JSON"
  printf '  "cloudflared": {"container_names": %s, "host_processes": %s, "count": %s, "duplicate": %s},\n' \
    "$CF_CONTAINER_JSON" "$CF_HOST_JSON" "$CF_TOTAL" "$CF_DUPLICATE"
  printf '  "warning_count": %s,\n' "$WARNING_COUNT"
  printf '  "warnings": [%s]\n' "$WARNINGS_JSON"
  printf '}\n'
else
  printf 'GCP FinOps VM audit (read-only)\n'
  printf 'host: %s\n' "$HOST_NAME"
  printf 'time: %s\n' "$GENERATED_AT"
  printf '\n[disk] path=%s fs=%s size=%s KiB used=%s avail=%s use=%s%%\n' \
    "$DISK_PATH" "$d_fs" "$d_size" "$d_used" "$d_avail" "$d_pct"
  printf '[memory] total=%s MiB used=%s MiB free=%s MiB available=%s MiB\n' \
    "$m_total" "$m_used" "$m_free" "$m_avail"
  printf '[swap] total=%s MiB used=%s MiB free=%s MiB' "$s_total" "$s_used" "$s_free"
  [ -n "$s_pct" ] && printf ' (%s%%)' "$s_pct"
  printf '\n'
  printf '\n[docker] available=%s' "$DOCKER_AVAILABLE"
  [ -n "$DOCKER_ERROR" ] && printf ' error=%s' "$DOCKER_ERROR"
  printf ' running_containers=%s\n' "$CONTAINER_COUNT"
  if [ "$DOCKER_AVAILABLE" = "true" ]; then
    printf '  system df:\n'
    if [ -n "${df_lines:-}" ]; then
      while IFS='|' read -r c_type c_count c_size c_reclaim; do
        [ -n "$c_type" ] || continue
        printf '    %s: count=%s size=%s reclaimable=%s\n' "$c_type" "$c_count" "$c_size" "$c_reclaim"
      done <<EOF
$df_lines
EOF
    fi
    printf '  containers:\n'
    if [ "$CONTAINER_COUNT" -gt 0 ]; then
      while IFS='|' read -r c_name c_status c_image; do
        [ -n "$c_name" ] || continue
        stats_match="$(printf '%s\n' "$stats_lines" | awk -F'|' -v n="$c_name" '$1==n {print $2 "|" $3; exit}')"
        c_mem_usage="$(printf '%s\n' "${stats_match:-|}" | awk -F'|' '{print $1}')"
        c_mem_pct="$(printf '%s\n' "${stats_match:-|}" | awk -F'|' '{print $2}')"
        printf '    %s: status=%s mem=%s (%s) image=%s\n' "$c_name" "$c_status" "$c_mem_usage" "$c_mem_pct" "$c_image"
      done <<EOF
$ps_lines
EOF
    else
      printf '    (없음)\n'
    fi
  fi
  printf '[cloudflared] containers=%s host_processes=%s total=%s duplicate=%s\n' \
    "$cf_container_count" "$cf_host_count" "$CF_TOTAL" "$CF_DUPLICATE"
  printf '\n[warnings] %s\n' "$WARNING_COUNT"
  if [ "$WARNING_COUNT" -eq 0 ]; then
    printf '  (없음)\n'
  else
    printf '%s' "$WARNINGS_TEXT" | sed 's/^/  /'
  fi
fi

if [ "$STRICT" -eq 1 ] && [ "$WARNING_COUNT" -gt 0 ]; then
  exit 1
fi
exit 0
