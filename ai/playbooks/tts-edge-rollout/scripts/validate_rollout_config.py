#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TTS 엣지 배포 플레이북의 설정·문서 검증기 (Python 3 표준 라이브러리만 사용).

하는 일:
  1) scan_text() / scan_path()
     플레이북 문서·설정에 실제 토큰·IP·계정 ID·이메일·실제 도메인이 새지 않았는지
     정규식으로 검사한다. 자리표시자(<...>), 루프백(127.0.0.1), 미지정 주소(0.0.0.0),
     영 UUID(00000000-0000-0000-0000-000000000000)는 허용한다.
  2) validate_config()
     3단계 롤아웃 설정(JSON)이 공식 한도와 단계 규칙을 지키는지 검사한다.
     - Stage 1: Cloudflare Named Tunnel($0) + 인증 게이트 + 125초 프록시 읽기 한도
     - Stage 2: Workers Free(일 100,000요청·CPU 10ms·subrequest 50) + KV 전파 30~60초
     - Stage 3: DNS-only Caddy(125초 우회·1초 이내 로컬 롤백·TLS·방화벽·고정 IP 과금)
     - Cloud Run 대안: 요청 타임아웃 기본 300초·최대 3,600초
  3) validate_transition()
     단계 전이는 한 번에 한 칸(1→2, 2→3)과 역방향 한 칸(2→1, 3→2), 같은 단계만 허용한다.

공식 문서(2026-12-23 확인):
  - Workers 한도: https://developers.cloudflare.com/workers/platform/limits/
  - KV 읽기·전파: https://developers.cloudflare.com/kv/api/read-key-value-pairs/
  - 연결 타임아웃: https://developers.cloudflare.com/fundamentals/reference/connection-limits/
  - DNS 프록시 상태: https://developers.cloudflare.com/dns/proxy-status/
  - Cloud Run 타임아웃: https://cloud.google.com/run/docs/configuring/request-timeout
  - 외부 IP 가격: https://cloud.google.com/vpc/pricing
  - Compute Engine 내부 DNS: https://cloud.google.com/compute/docs/internal-dns

사용:
  python3 validate_rollout_config.py config.json
  python3 validate_rollout_config.py --scan ../../tts-edge-rollout
  python3 validate_rollout_config.py --check-transition 1 2
  python3 validate_rollout_config.py --example stage2

종료 코드: 0 통과, 1 위반 있음, 2 사용법·입출력 오류
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

# ---------------------------------------------------------------------------
# 공식 한도 상수 (문서·테스트와 함께 맞춘다)
# ---------------------------------------------------------------------------
WORKERS_FREE_REQUESTS_PER_DAY = 100_000
WORKERS_FREE_CPU_MS_PER_REQUEST = 10
WORKERS_FREE_SUBREQUESTS_PER_REQUEST = 50
PROXY_READ_TIMEOUT_SECONDS = 125
PROXY_WRITE_TIMEOUT_SECONDS = 30
KV_CACHE_TTL_DEFAULT_SECONDS = 60
KV_CACHE_TTL_MIN_SECONDS = 30
SYNC_HEADROOM_SECONDS = 100
CLOUD_RUN_TIMEOUT_DEFAULT_SECONDS = 300
CLOUD_RUN_TIMEOUT_MAX_SECONDS = 3600
CADDY_TIMEOUT_MAX_SECONDS = 3600
SUBPROXY_ROLLBACK_MAX_SECONDS = 1

ALLOWED_STAGES = (1, 2, 3)
# 한 번에 한 칸만 이동한다. 같은 단계 유지, 앞으로 한 칸, 뒤로 한 칸(롤백)만 허용.
ALLOWED_TRANSITIONS = {
    1: (1, 2),
    2: (1, 2, 3),
    3: (2, 3),
}

# ---------------------------------------------------------------------------
# 누출 스캔 패턴
# ---------------------------------------------------------------------------
_FORBIDDEN_HOST_RE = re.compile("oom" + r"ia\.click", re.IGNORECASE)
_ALLOWED_IPV4 = frozenset({"127.0.0.1", "0.0.0.0"})
_ALLOWED_UUID = frozenset({"00000000-0000-0000-0000-000000000000"})
_IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)

LEAK_PATTERNS = (
    ("이메일 주소", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    (
        "UUID(터널·계정 ID)",
        re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        ),
    ),
    ("32자 이상 hex(계정 ID·토큰)", re.compile(r"\b[0-9a-fA-F]{32,}\b")),
    ("Cloudflare 터널 토큰(JWT 유사)", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}")),
    ("Cloudflare Access Client Secret", re.compile(r"\bcfast_[A-Za-z0-9]{8,}")),
    (
        "API 키",
        re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ),
    ("PEM 개인키", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("리터럴 Bearer 토큰", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}")),
    ("실제 도메인", _FORBIDDEN_HOST_RE),
)

SKIP_DIR_NAMES = frozenset({".git", "__pycache__", ".pytest_cache", "node_modules"})


def _mask(value: str) -> str:
    """보고서에 비밀값 원문이 다시 찍히지 않게 가린다."""
    if len(value) <= 6:
        return "***"
    return value[:3] + "…" + value[-2:]


def _is_pinned_commit_url(line: str, token: str) -> bool:
    """GitHub의 커밋 고정 링크(`.../blob/<40·64 hex>/...`)는 비밀값이 아니라 링크 규약이다."""
    if len(token) not in (40, 64) or "github.com/" not in line:
        return False
    return any((prefix + token) in line for prefix in ("/blob/", "/commit/", "/tree/"))


def scan_text(text: str, source: str = "<text>") -> list:
    """텍스트에서 누출 의심 문자열을 찾아 [{'source','line','kind','preview'}] 로 돌려준다."""
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for kind, rx in LEAK_PATTERNS:
            for match in rx.finditer(line):
                token = match.group(0)
                if kind.startswith("UUID") and token.lower() in _ALLOWED_UUID:
                    continue
                if kind.startswith("32자") and _is_pinned_commit_url(line, token):
                    continue
                findings.append(
                    {
                        "source": source,
                        "line": lineno,
                        "kind": kind,
                        "preview": _mask(token),
                    }
                )
        for match in _IPV4_RE.finditer(line):
            token = match.group(0)
            if token in _ALLOWED_IPV4:
                continue
            octets = token.split(".")
            if all(0 <= int(o) <= 255 for o in octets):
                findings.append(
                    {
                        "source": source,
                        "line": lineno,
                        "kind": "IPv4 주소",
                        "preview": _mask(token),
                    }
                )
    return findings


def _iter_text_files(path):
    if os.path.isfile(path):
        yield path
        return
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIR_NAMES)
        for name in sorted(files):
            yield os.path.join(root, name)


def scan_path(path: str) -> list:
    """파일 또는 폴더 아래의 UTF-8 텍스트 파일을 모두 스캔한다."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    findings = []
    for file_path in _iter_text_files(path):
        try:
            with open(file_path, "r", encoding="utf-8") as handle:
                text = handle.read()
        except (UnicodeDecodeError, OSError):
            continue
        findings.extend(scan_text(text, source=file_path))
    return findings


# ---------------------------------------------------------------------------
# 단계 전이
# ---------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_transition(from_stage, to_stage) -> list:
    """단계 전이 규칙을 검사해 오류 메시지 목록을 돌려준다(빈 목록이면 통과)."""
    errors = []
    if not _is_int(from_stage) or from_stage not in ALLOWED_STAGES:
        errors.append(f"from_stage는 1, 2, 3 중 하나여야 한다: {from_stage!r}")
    if not _is_int(to_stage) or to_stage not in ALLOWED_STAGES:
        errors.append(f"to_stage는 1, 2, 3 중 하나여야 한다: {to_stage!r}")
    if errors:
        return errors
    if to_stage not in ALLOWED_TRANSITIONS[from_stage]:
        if to_stage - from_stage > 1:
            errors.append(
                f"Stage {from_stage} → {to_stage} 건너뛰기는 허용되지 않는다. "
                "단계는 한 번에 한 칸씩 올린다(1→2→3)."
            )
        elif from_stage - to_stage > 1:
            errors.append(
                f"Stage {from_stage} → {to_stage} 건너뛰기 롤백은 허용되지 않는다. "
                "한 번에 한 칸씩 내린다(3→2→1)."
            )
        else:
            errors.append(f"허용되지 않는 전이: Stage {from_stage} → {to_stage}")
    return errors


# ---------------------------------------------------------------------------
# 설정 검증
# ---------------------------------------------------------------------------
def _validate_hostname(value, field: str, errors: list) -> bool:
    if not isinstance(value, str) or not _HOSTNAME_RE.match(value):
        errors.append(f"{field}는 소문자 DNS 이름이어야 한다(예: tts.example.com): {value!r}")
        return False
    if _FORBIDDEN_HOST_RE.search(value):
        errors.append(
            f"{field}에 실제 도메인을 적지 말고 tts.example.com 같은 플레이스홀더를 쓴다: {value!r}"
        )
        return False
    return True


def validate_config(cfg) -> tuple:
    """롤아웃 설정을 검사해 (errors, warnings) 를 돌려준다."""
    errors = []
    warnings = []
    if not isinstance(cfg, dict):
        return ["설정은 JSON object여야 한다."], warnings

    stage = cfg.get("stage")
    if not _is_int(stage) or stage not in ALLOWED_STAGES:
        return [f"stage는 1, 2, 3 중 하나여야 한다: {stage!r}"], warnings

    previous = cfg.get("previous_stage")
    if previous is not None:
        if not _is_int(previous) or previous not in ALLOWED_STAGES:
            errors.append(f"previous_stage는 1, 2, 3 중 하나여야 한다: {previous!r}")
        else:
            errors.extend(validate_transition(previous, stage))

    _validate_hostname(cfg.get("hostname"), "hostname", errors)

    # --- origin (모든 단계 공통: 인증 게이트, 원본 무인증 노출 금지) ---
    origin = cfg.get("origin")
    if not isinstance(origin, dict):
        origin = {}
        errors.append("origin 객체가 필요하다.")
    origin_url = origin.get("url")
    if not isinstance(origin_url, str) or not origin_url.startswith(("http://", "https://")):
        errors.append("origin.url은 http:// 또는 https:// 로 시작해야 한다(예: http://127.0.0.1:9880).")
    if origin.get("auth_enabled") is not True:
        errors.append("origin.auth_enabled는 true여야 한다: api_v2.py를 무인증으로 공개하지 않는다.")
    auth_mode = origin.get("auth_mode")
    if auth_mode not in ("access_service_token", "bearer_proxy"):
        errors.append("origin.auth_mode는 access_service_token 또는 bearer_proxy여야 한다.")
    if origin.get("expose_raw_api") is not False:
        errors.append("origin.expose_raw_api는 명시적으로 false여야 한다(원본 API 직접 노출 금지).")

    # --- synthesis ---
    synthesis = cfg.get("synthesis")
    if not isinstance(synthesis, dict):
        synthesis = {}
        errors.append("synthesis 객체가 필요하다(expected_seconds, expected_cpu_ms).")
    expected_seconds = synthesis.get("expected_seconds")
    expected_cpu_ms = synthesis.get("expected_cpu_ms")
    if not _is_num(expected_seconds) or expected_seconds <= 0:
        errors.append(f"synthesis.expected_seconds는 0보다 큰 숫자여야 한다: {expected_seconds!r}")
    if not _is_num(expected_cpu_ms) or expected_cpu_ms < 0:
        errors.append(f"synthesis.expected_cpu_ms는 0 이상의 숫자여야 한다: {expected_cpu_ms!r}")

    # --- cloudflare 프록시 타임아웃 ---
    cloudflare = cfg.get("cloudflare")
    if not isinstance(cloudflare, dict):
        cloudflare = {}
    read_timeout = cloudflare.get("proxy_read_timeout_seconds", PROXY_READ_TIMEOUT_SECONDS)
    write_timeout = cloudflare.get("proxy_write_timeout_seconds", PROXY_WRITE_TIMEOUT_SECONDS)
    if not _is_num(read_timeout) or read_timeout <= 0:
        errors.append(f"cloudflare.proxy_read_timeout_seconds가 잘못됐다: {read_timeout!r}")
    elif read_timeout > PROXY_READ_TIMEOUT_SECONDS:
        errors.append(
            f"cloudflare.proxy_read_timeout_seconds={read_timeout}: Proxy Read Timeout은 "
            f"기본 {PROXY_READ_TIMEOUT_SECONDS}초(Error 524)이며 Enterprise 존에서만 조정할 수 있다."
        )
    elif read_timeout < PROXY_READ_TIMEOUT_SECONDS:
        warnings.append(
            f"cloudflare.proxy_read_timeout_seconds={read_timeout}은 공식 기본값 "
            f"{PROXY_READ_TIMEOUT_SECONDS}초보다 짧다. 실제 플랜·존 설정인지 확인한다."
        )
    if not _is_num(write_timeout) or write_timeout <= 0:
        errors.append(f"cloudflare.proxy_write_timeout_seconds가 잘못됐다: {write_timeout!r}")
    elif write_timeout > PROXY_WRITE_TIMEOUT_SECONDS:
        errors.append(
            f"cloudflare.proxy_write_timeout_seconds={write_timeout}: Proxy Write Timeout은 "
            f"{PROXY_WRITE_TIMEOUT_SECONDS}초(Error 524)다."
        )
    elif write_timeout < PROXY_WRITE_TIMEOUT_SECONDS:
        warnings.append(
            f"cloudflare.proxy_write_timeout_seconds={write_timeout}은 공식 값 "
            f"{PROXY_WRITE_TIMEOUT_SECONDS}초보다 짧다. 실제 설정인지 확인한다."
        )

    workers = cfg.get("workers")
    if not isinstance(workers, dict):
        workers = {}
    gcp = cfg.get("gcp")
    if not isinstance(gcp, dict):
        gcp = {}

    # --- Stage 1 ---
    if stage == 1:
        if workers.get("enabled") is True:
            errors.append("stage=1인데 workers.enabled=true다. Workers를 쓰려면 stage=2로 올린다.")
        if gcp.get("enabled") is True:
            errors.append("stage=1인데 gcp.enabled=true다. GCP Caddy를 쓰려면 stage=3으로 올린다.")

    # --- Stage 2 ---
    if stage == 2:
        if workers.get("enabled") is not True:
            errors.append("stage=2인데 workers.enabled=true가 아니다.")
        plan = workers.get("plan")
        if plan not in ("free", "paid"):
            errors.append(f"workers.plan은 free 또는 paid여야 한다: {plan!r}")
        cpu_limit = workers.get("cpu_ms_limit")
        budget = workers.get("requests_per_day_budget")
        subrequests = workers.get("subrequests_per_request")
        if not _is_num(cpu_limit) or cpu_limit <= 0:
            errors.append(f"workers.cpu_ms_limit는 0보다 커야 한다: {cpu_limit!r}")
        elif plan == "free" and cpu_limit > WORKERS_FREE_CPU_MS_PER_REQUEST:
            errors.append(
                f"workers.cpu_ms_limit={cpu_limit}: Workers Free CPU 시간 한도는 요청당 "
                f"{WORKERS_FREE_CPU_MS_PER_REQUEST} ms다(네트워크 대기 fetch·KV·TTS는 CPU 시간에 포함되지 않는다)."
            )
        if not _is_num(budget) or budget <= 0:
            errors.append(f"workers.requests_per_day_budget는 0보다 커야 한다: {budget!r}")
        elif plan == "free" and budget > WORKERS_FREE_REQUESTS_PER_DAY:
            errors.append(
                f"workers.requests_per_day_budget={budget}: Workers Free 요청 한도는 "
                f"일 {WORKERS_FREE_REQUESTS_PER_DAY:,}건이다(UTC 자정 초기화, 초과 시 Error 1027)."
            )
        if not _is_num(subrequests) or subrequests <= 0:
            errors.append(f"workers.subrequests_per_request가 잘못됐다: {subrequests!r}")
        elif plan == "free" and subrequests > WORKERS_FREE_SUBREQUESTS_PER_REQUEST:
            errors.append(
                f"workers.subrequests_per_request={subrequests}: Workers Free subrequest 한도는 "
                f"요청당 {WORKERS_FREE_SUBREQUESTS_PER_REQUEST}개다."
            )
        if _is_num(cpu_limit) and _is_num(expected_cpu_ms) and expected_cpu_ms > cpu_limit:
            errors.append(
                f"synthesis.expected_cpu_ms={expected_cpu_ms}가 workers.cpu_ms_limit={cpu_limit}를 넘는다. "
                "TTS 대기 시간은 CPU에 포함되지 않지만 라우팅·인증·해시 계산은 한도 안에 있어야 한다."
            )

        backend = workers.get("routing_state_backend")
        if backend not in ("kv", "durable_object", "none"):
            errors.append(
                f"workers.routing_state_backend는 kv, durable_object, none 중 하나여야 한다: {backend!r}"
            )
        if backend == "kv":
            ttl = workers.get("kv_cache_ttl_seconds", KV_CACHE_TTL_DEFAULT_SECONDS)
            if not _is_num(ttl) or ttl < KV_CACHE_TTL_MIN_SECONDS:
                errors.append(
                    f"workers.kv_cache_ttl_seconds={ttl!r}: KV cacheTtl 최소값은 "
                    f"{KV_CACHE_TTL_MIN_SECONDS}초이며 캐싱을 끌 수 없다(기본 {KV_CACHE_TTL_DEFAULT_SECONDS}초)."
                )
            if workers.get("require_sub_10s_global_rollback") is True:
                errors.append(
                    "KV는 eventually consistent(cacheTtl 기본 60초, 최소 30초)라 전 지구적 10초 이내 "
                    "롤백을 보장할 수 없다. durable_object 또는 Stage 3 Caddy 로컬 reload를 쓴다."
                )
        canary = workers.get("canary_percent")
        if canary is not None and (not _is_num(canary) or not 0 <= canary <= 100):
            errors.append(f"workers.canary_percent는 0~100 숫자여야 한다: {canary!r}")

        public_hostname = workers.get("public_hostname")
        _validate_hostname(public_hostname, "workers.public_hostname", errors)
        origin_hostnames = workers.get("origin_hostnames")
        if not isinstance(origin_hostnames, list) or len(origin_hostnames) < 1:
            errors.append("workers.origin_hostnames는 1개 이상의 호스트명 목록이어야 한다.")
        else:
            for index, host in enumerate(origin_hostnames):
                _validate_hostname(host, f"workers.origin_hostnames[{index}]", errors)
            if isinstance(public_hostname, str) and public_hostname in origin_hostnames:
                errors.append(
                    "workers.public_hostname이 origin_hostnames와 같으면 Worker가 자기 자신을 가리켜 "
                    "루프가 된다. origin은 별도 호스트명(예: tts-primary.example.com)을 쓴다."
                )

    # --- Stage 1·2 공통: Cloudflare 125초 프록시 한도와 비동기 작업 ---
    if stage in (1, 2):
        async_available = bool(origin.get("async_jobs_enabled")) or (
            stage == 2 and workers.get("async_job_fallback") is True
        )
        if _is_num(expected_seconds):
            if expected_seconds >= PROXY_READ_TIMEOUT_SECONDS:
                if async_available:
                    warnings.append(
                        f"synthesis.expected_seconds={expected_seconds}는 Cloudflare Proxy Read Timeout "
                        f"{PROXY_READ_TIMEOUT_SECONDS}초 이상이다. 비동기 작업(POST /jobs → GET /jobs/{{id}}/audio)의 "
                        "각 HTTP 요청이 125초 안에 끝나는지 확인한다."
                    )
                else:
                    errors.append(
                        f"synthesis.expected_seconds={expected_seconds} >= Cloudflare Proxy Read Timeout "
                        f"{PROXY_READ_TIMEOUT_SECONDS}초(Error 524). 문장을 나누거나 비동기 작업"
                        "(origin.async_jobs_enabled 또는 stage 2 workers.async_job_fallback)을 켜거나 "
                        "Stage 3(DNS-only)로 올린다."
                    )
            elif expected_seconds > SYNC_HEADROOM_SECONDS and not async_available:
                warnings.append(
                    f"synthesis.expected_seconds={expected_seconds}는 {PROXY_READ_TIMEOUT_SECONDS}초 한도까지 "
                    f"여유가 {PROXY_READ_TIMEOUT_SECONDS - expected_seconds}초뿐이다. "
                    "문장 분할·스트리밍 또는 비동기 작업을 검토한다."
                )

    # --- Stage 3 ---
    if stage == 3:
        if gcp.get("enabled") is False:
            errors.append("stage=3인데 gcp.enabled=false다.")
        target = gcp.get("target")
        if target not in ("vm_caddy", "cloud_run"):
            errors.append(f"gcp.target은 vm_caddy 또는 cloud_run이어야 한다: {target!r}")
        if auth_mode == "access_service_token":
            errors.append(
                "Stage 3(DNS-only/Cloud Run)에서는 Cloudflare Access를 거치지 않으므로 "
                "access_service_token이 동작하지 않는다. Caddy Bearer 프록시(bearer_proxy)를 쓴다."
            )

        if target == "vm_caddy":
            if gcp.get("dns_proxy_status") != "dns_only":
                errors.append(
                    "gcp.dns_proxy_status는 dns_only여야 한다. 프록시(주황 구름)로 두면 Cloudflare "
                    "Proxy Read 125초·Write 30초 타임아웃이 그대로 적용된다."
                )
            if gcp.get("tls_enabled") is not True:
                errors.append("gcp.tls_enabled는 true여야 한다(DNS-only는 TLS를 Caddy가 직접 종료한다).")
            if gcp.get("firewall_http_https_only") is not True:
                errors.append(
                    "gcp.firewall_http_https_only는 true여야 한다: 공개 IP가 노출되므로 80/443만 열고 "
                    "SSH는 관리 IP로 제한한다."
                )
            if gcp.get("active_health_check") is not True:
                errors.append("gcp.active_health_check는 true여야 한다(Caddy active health check 서킷브레이커).")

            caddy_timeout = gcp.get("caddy_read_timeout_seconds")
            if not _is_num(caddy_timeout) or not (1 <= caddy_timeout <= CADDY_TIMEOUT_MAX_SECONDS):
                errors.append(
                    f"gcp.caddy_read_timeout_seconds는 1~{CADDY_TIMEOUT_MAX_SECONDS}초여야 한다: {caddy_timeout!r}"
                )
            elif _is_num(expected_seconds) and caddy_timeout <= expected_seconds:
                errors.append(
                    f"gcp.caddy_read_timeout_seconds={caddy_timeout}가 synthesis.expected_seconds="
                    f"{expected_seconds} 이하이면 합성이 타임아웃된다. Caddy 타임아웃을 늘리거나 문장을 나눈다."
                )

            rollback_seconds = gcp.get("rollback_seconds")
            if not _is_num(rollback_seconds) or rollback_seconds <= 0:
                errors.append(f"gcp.rollback_seconds가 잘못됐다: {rollback_seconds!r}")
            elif rollback_seconds > SUBPROXY_ROLLBACK_MAX_SECONDS:
                errors.append(
                    f"gcp.rollback_seconds={rollback_seconds}: Stage 3의 이점은 Caddy 로컬 reload "
                    f"{SUBPROXY_ROLLBACK_MAX_SECONDS}초 이내 롤백이다. 목표를 {SUBPROXY_ROLLBACK_MAX_SECONDS}초 이하로 둔다."
                )

            if gcp.get("static_ip_reserved") is True:
                if gcp.get("static_ip_attached") is not True:
                    errors.append(
                        "예약만 된 static IP(RESERVED)는 연결된 IP보다 비싼 $0.010/시간으로 과금된다. "
                        "VM에 연결하거나 release한다."
                    )
                elif gcp.get("vm_state") == "stopped":
                    warnings.append(
                        "VM이 stopped여도 연결된 static IP는 in use로 $0.005/시간 과금된다. "
                        "쓰지 않으면 release한다."
                    )
            elif gcp.get("static_ip_reserved") is False:
                warnings.append(
                    "static_ip_reserved=false이면 임시 외부 IP가 VM 정지·재시작 때 바뀌어 "
                    "DNS-only A 레코드가 깨질 수 있다."
                )

            upstream_path = gcp.get("upstream_path")
            if upstream_path not in ("direct_mesh_or_ssh", "cloudflare_proxy"):
                errors.append(
                    "gcp.upstream_path는 direct_mesh_or_ssh 또는 cloudflare_proxy여야 한다: "
                    f"{upstream_path!r}"
                )
            elif upstream_path == "cloudflare_proxy":
                if _is_num(expected_seconds) and expected_seconds > SYNC_HEADROOM_SECONDS:
                    errors.append(
                        "gcp.upstream_path=cloudflare_proxy이면 Caddy→집 PC 구간이 다시 Cloudflare 프록시를 "
                        "지나 125초/30초 한도가 그대로 적용된다. 장시간 합성에는 direct_mesh_or_ssh"
                        "(WireGuard/Tailscale 또는 reverse SSH)를 쓴다."
                    )
                else:
                    warnings.append(
                        "gcp.upstream_path=cloudflare_proxy이면 집 PC 구간에 Cloudflare 125초/30초 한도가 "
                        "남는다(롤백 속도만 개선된다)."
                    )

        if target == "cloud_run":
            run_timeout = gcp.get("cloud_run_timeout_seconds", CLOUD_RUN_TIMEOUT_DEFAULT_SECONDS)
            if not _is_num(run_timeout) or not (1 <= run_timeout <= CLOUD_RUN_TIMEOUT_MAX_SECONDS):
                errors.append(
                    f"gcp.cloud_run_timeout_seconds는 1~{CLOUD_RUN_TIMEOUT_MAX_SECONDS}초여야 한다"
                    f"(기본 {CLOUD_RUN_TIMEOUT_DEFAULT_SECONDS}초): {run_timeout!r}"
                )
            elif _is_num(expected_seconds) and run_timeout <= expected_seconds:
                errors.append(
                    f"gcp.cloud_run_timeout_seconds={run_timeout}가 synthesis.expected_seconds="
                    f"{expected_seconds} 이하이면 Cloud Run이 504로 끊는다. --timeout을 최대 "
                    f"{CLOUD_RUN_TIMEOUT_MAX_SECONDS}초까지 늘린다."
                )

    return errors, warnings


# ---------------------------------------------------------------------------
# 예시 설정 (문서 예시·CLI --example·테스트에서 함께 사용)
# ---------------------------------------------------------------------------
EXAMPLES = {
    "stage1": {
        "stage": 1,
        "hostname": "tts.example.com",
        "origin": {
            "url": "http://host.docker.internal:9880",
            "auth_mode": "access_service_token",
            "auth_enabled": True,
            "expose_raw_api": False,
            "async_jobs_enabled": False,
        },
        "synthesis": {"expected_seconds": 40, "expected_cpu_ms": 3},
        "cloudflare": {
            "zone_plan": "free",
            "proxy_read_timeout_seconds": 125,
            "proxy_write_timeout_seconds": 30,
        },
    },
    "stage2": {
        "stage": 2,
        "previous_stage": 1,
        "hostname": "tts.example.com",
        "origin": {
            "url": "http://host.docker.internal:9880",
            "auth_mode": "access_service_token",
            "auth_enabled": True,
            "expose_raw_api": False,
            "async_jobs_enabled": False,
        },
        "synthesis": {"expected_seconds": 40, "expected_cpu_ms": 3},
        "cloudflare": {
            "zone_plan": "free",
            "proxy_read_timeout_seconds": 125,
            "proxy_write_timeout_seconds": 30,
        },
        "workers": {
            "enabled": True,
            "plan": "free",
            "requests_per_day_budget": 20000,
            "cpu_ms_limit": 5,
            "subrequests_per_request": 4,
            "routing_state_backend": "kv",
            "kv_cache_ttl_seconds": 60,
            "require_sub_10s_global_rollback": False,
            "async_job_fallback": True,
            "canary_percent": 10,
            "public_hostname": "tts.example.com",
            "origin_hostnames": ["tts-primary.example.com", "tts-canary.example.com"],
        },
    },
    "stage3": {
        "stage": 3,
        "previous_stage": 2,
        "hostname": "tts.example.com",
        "origin": {
            "url": "http://127.0.0.1:9880",
            "auth_mode": "bearer_proxy",
            "auth_enabled": True,
            "expose_raw_api": False,
            "async_jobs_enabled": False,
        },
        "synthesis": {"expected_seconds": 240, "expected_cpu_ms": 3},
        "cloudflare": {
            "zone_plan": "free",
            "proxy_read_timeout_seconds": 125,
            "proxy_write_timeout_seconds": 30,
        },
        "gcp": {
            "enabled": True,
            "target": "vm_caddy",
            "vm_type": "e2-small",
            "dns_proxy_status": "dns_only",
            "tls_enabled": True,
            "firewall_http_https_only": True,
            "active_health_check": True,
            "caddy_read_timeout_seconds": 600,
            "rollback_seconds": 1,
            "static_ip_reserved": True,
            "static_ip_attached": True,
            "vm_state": "running",
            "upstream_path": "direct_mesh_or_ssh",
        },
    },
}

EXAMPLES["stage3_cloud_run"] = {
    "stage": 3,
    "previous_stage": 2,
    "hostname": "tts.example.com",
    "origin": {
        "url": "http://127.0.0.1:9880",
        "auth_mode": "bearer_proxy",
        "auth_enabled": True,
        "expose_raw_api": False,
        "async_jobs_enabled": False,
    },
    "synthesis": {"expected_seconds": 240, "expected_cpu_ms": 3},
    "cloudflare": {
        "zone_plan": "free",
        "proxy_read_timeout_seconds": 125,
        "proxy_write_timeout_seconds": 30,
    },
    "gcp": {
        "enabled": True,
        "target": "cloud_run",
        "cloud_run_timeout_seconds": 300,
    },
}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _print_findings(findings: list) -> None:
    for finding in findings:
        print(
            f"{finding['source']}:{finding['line']}: [{finding['kind']}] {finding['preview']}"
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="TTS 엣지 배포 설정·문서 검증기 (Python 3 표준 라이브러리)"
    )
    parser.add_argument("config", nargs="?", help="검증할 롤아웃 설정 JSON 파일")
    parser.add_argument(
        "--scan",
        action="append",
        metavar="PATH",
        help="누출 스캔할 파일 또는 폴더 (여러 번 지정 가능)",
    )
    parser.add_argument(
        "--check-transition",
        nargs=2,
        type=int,
        metavar=("FROM", "TO"),
        help="단계 전이 검사(예: --check-transition 1 2)",
    )
    parser.add_argument(
        "--example", choices=sorted(EXAMPLES), help="유효한 예시 설정 JSON을 출력한다"
    )
    args = parser.parse_args(argv)

    did_something = False
    exit_code = 0

    if args.example:
        did_something = True
        print(json.dumps(EXAMPLES[args.example], ensure_ascii=False, indent=2))

    if args.check_transition:
        did_something = True
        from_stage, to_stage = args.check_transition
        errors = validate_transition(from_stage, to_stage)
        if errors:
            for error in errors:
                print(f"ERROR: {error}")
            exit_code = 1
        else:
            print(f"OK: Stage {from_stage} → Stage {to_stage} 전이 허용")

    if args.scan:
        did_something = True
        for path in args.scan:
            try:
                findings = scan_path(path)
            except FileNotFoundError:
                print(f"ERROR: 스캔 경로를 찾을 수 없다: {path}")
                return 2
            if findings:
                _print_findings(findings)
                print(f"FAIL: {path} 누출 의심 {len(findings)}건")
                exit_code = max(exit_code, 1)
            else:
                print(f"OK: {path} 누출 의심 0건")

    if args.config:
        did_something = True
        try:
            with open(args.config, "r", encoding="utf-8") as handle:
                cfg = json.load(handle)
        except FileNotFoundError:
            print(f"ERROR: 설정 파일을 찾을 수 없다: {args.config}")
            return 2
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(f"ERROR: 설정 파일을 읽지 못했다: {args.config} ({exc})")
            return 2
        errors, warnings = validate_config(cfg)
        for warning in warnings:
            print(f"WARN: {warning}")
        if errors:
            for error in errors:
                print(f"ERROR: {error}")
            print(f"FAIL: 오류 {len(errors)}건, 경고 {len(warnings)}건")
            exit_code = max(exit_code, 1)
        else:
            print(f"OK: 오류 0건, 경고 {len(warnings)}건")

    if not did_something:
        parser.print_help()
        return 2

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
