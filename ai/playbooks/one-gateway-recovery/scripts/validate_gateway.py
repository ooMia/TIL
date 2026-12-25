#!/usr/bin/env python3
"""1-Gateway 복구 플레이북의 정적 검증기 (Python 3 표준 라이브러리만 사용).

검사 항목
  1. files      : 필수 파일 존재 (README, RUNBOOK, terraform, gateway, scripts, .env.example, .gitignore)
  2. leak       : 실제 비밀값·실도메인·공인 IP·실제 이메일 누출 스캔
  3. compose    : docker-compose.yml 의 모든 서비스에 restart: unless-stopped 와 healthcheck 필수,
                  gateway 의 80/443·Caddyfile 마운트, 필수 환경변수 :? (미설정 시 실패) 확인
  4. caddyfile  : 중괄호 균형, {$GATEWAY_DOMAIN} 사이트 블록, Tier 0 Bearer 검증,
                  JSON 로깅(format json), 업스트림 타임아웃(dial_timeout·response_header_timeout)
  5. terraform  : google_compute_instance, machine_type 기본 e2-small, 80/443 방화벽,
                  SSH 는 var.ssh_source_ranges 만(0.0.0.0/0 금지), startup.sh 연결,
                  고정 외부 IP, 사설 Worker VM 옵션(enable_private_worker 기본 false,
                  worker_spot 기본 true, access_config 없음, 같은 존 var.zone, IAP SSH 전용),
                  tfvars.example 플레이스홀더
  6. startup    : bash -n 구문 검사, set -euo pipefail, git clone, docker compose up -d
  7. env        : infra/.env.example 필수 키와 플레이스홀더 값
  8. gitignore  : .env, *.tfstate*, .terraform/, *.tfvars, __pycache__/
  9. link       : 마크다운 상대 링크 대상 파일과 #앵커(제목 슬러그) 존재 확인

사용법
  python3 validate_gateway.py [--root <플레이북 폴더>] [--json]

종료 코드
  0 ERROR 없음 (WARN·안내만 있을 수 있음)
  1 ERROR 있음
  2 준비 오류 (root 없음·잘못된 인자)
  3 비지원 환경 (Linux 가 아니거나 bash 가 없음). 검사를 일부만 하고 통과로 끝내지 않는다.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import pathlib
import platform
import re
import shutil
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent

REQUIRED_FILES = (
    "README.md",
    "RUNBOOK.md",
    ".gitignore",
    "infra/.env.example",
    "infra/gateway/Caddyfile",
    "infra/gateway/docker-compose.yml",
    "infra/terraform/main.tf",
    "infra/terraform/variables.tf",
    "infra/terraform/outputs.tf",
    "infra/terraform/terraform.tfvars.example",
    "infra/terraform/startup.sh",
    "scripts/validate_gateway.py",
    "scripts/test_validate_gateway.py",
)

# 비밀값 패턴은 파일 자체가 누출 스캔에 걸리지 않도록 조각을 이어 붙여 만든다.
SECRET_PATTERNS = (
    ("private-key", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("google-api-key", re.compile(r"(?<![A-Za-z0-9_-])AI" + r"za[0-9A-Za-z_\-]{35}")),
    ("google-oauth-secret", re.compile(r"GOCS" + r"PX-[0-9A-Za-z_\-]{20,}")),
    ("github-token", re.compile(r"(?<![A-Za-z0-9_])gh" + r"[pousr]_[A-Za-z0-9]{36,}")),
    ("github-pat", re.compile(r"github_" + r"pat_[A-Za-z0-9_]{20,}")),
    ("openai-anthropic-key", re.compile(r"(?<![A-Za-z0-9_])sk" + r"-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}")),
    ("slack-token", re.compile(r"xox" + r"[bpars]-[0-9A-Za-z\-]{10,}")),
    ("aws-access-key", re.compile(r"(?<![A-Z0-9])AK" + r"IA[0-9A-Z]{16}")),
    ("google-refresh-token", re.compile(r"(?<![0-9])1/" + r"/0[A-Za-z0-9_\-]{20,}")),
    ("jwt", re.compile(r"(?<![A-Za-z0-9_])eyJ" + r"[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
)

# 실제 도메인은 조각을 이어 붙여 패턴을 만든다.
REAL_DOMAIN_RE = re.compile(r"(?<![a-z0-9-])" + "oom" + r"ia\.click(?![a-z0-9-])", re.IGNORECASE)

EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,}))")
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "example.invalid")

IPV4_RE = re.compile(r"(?<![0-9.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![0-9.])")
# 문서용·루프백·와일드카드·GCP IAP 공식 범위만 허용한다.
ALLOWED_IP_NETS = [
    ipaddress.ip_network("0.0.0.0/32"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("35.235.240.0/20"),  # GCP IAP TCP 전달 공식 범위
]

# KEY=VALUE(.env)와 KEY: VALUE(compose) 형태만 본다. Python 의 `NAME = value` 줄은 공백 때문에 걸리지 않는다.
SECRET_KEY_PATTERN = (
    r"[A-Z][A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY|CREDENTIALS|MASTER_KEY)[A-Z0-9_]*"
)
ENV_ASSIGN_RE = re.compile(rf"^\s*(?:export\s+)?({SECRET_KEY_PATTERN})=(.+?)\s*$")
YAML_ENV_RE = re.compile(rf"^\s*({SECRET_KEY_PATTERN}):\s+(\S.*?)\s*$")
PLACEHOLDER_VALUE_RE = re.compile(r"^(?:<[^<>\s]+>|\$.*)$")
PLACEHOLDER_WORDS = {"change-me", "changeme", "placeholder", "example", "redacted", "todo"}

SKIP_DIR_NAMES = {".git", "__pycache__", ".terraform", ".pytest_cache"}


class Report:
    def __init__(self) -> None:
        self.findings: list[dict] = []
        self.notes: list[str] = []

    def error(self, check: str, rel: str, line: int | None, message: str) -> None:
        self.findings.append({"level": "ERROR", "check": check, "file": rel, "line": line, "message": message})

    def warn(self, check: str, rel: str, line: int | None, message: str) -> None:
        self.findings.append({"level": "WARN", "check": check, "file": rel, "line": line, "message": message})

    def note(self, message: str) -> None:
        self.notes.append(message)

    @property
    def errors(self) -> list[dict]:
        return [f for f in self.findings if f["level"] == "ERROR"]

    @property
    def warnings(self) -> list[dict]:
        return [f for f in self.findings if f["level"] == "WARN"]


def read_text(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- files


def check_files(root: pathlib.Path, r: Report) -> None:
    for rel in REQUIRED_FILES:
        if not (root / rel).is_file():
            r.error("files", rel, None, "필수 파일이 없다")
    for rel in ("infra/terraform/main.tf", "infra/gateway/Caddyfile", "infra/gateway/docker-compose.yml"):
        p = root / rel
        if p.is_file() and not read_text(p).strip():
            r.error("files", rel, None, "파일이 비어 있다")


# ---------------------------------------------------------------- leak


def _ip_allowed(ip: ipaddress.IPv4Address) -> bool:
    return any(ip in net for net in ALLOWED_IP_NETS)


def leak_scan_text(rel: str, text: str, r: Report) -> None:
    for lineno, line in enumerate(text.splitlines(), 1):
        for name, pat in SECRET_PATTERNS:
            if pat.search(line):
                r.error("leak", rel, lineno, f"비밀값으로 보이는 문자열({name})이 있다")
        for m in REAL_DOMAIN_RE.finditer(line):
            r.error("leak", rel, lineno, f"실제 도메인으로 보이는 값({m.group(0)})이 있다. example.com 또는 플레이스홀더를 쓴다")
        for m in EMAIL_RE.finditer(line):
            domain = m.group(2).lower()
            if not any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS):
                r.error("leak", rel, lineno, f"실제 이메일로 보이는 값({m.group(0)})이 있다. example.com 또는 플레이스홀더를 쓴다")
        for m in IPV4_RE.finditer(line):
            parts = [int(x) for x in m.groups()]
            if any(p > 255 for p in parts):
                continue
            ip = ipaddress.IPv4Address(".".join(str(p) for p in parts))
            if not _ip_allowed(ip):
                r.error("leak", rel, lineno, f"실제 IP 로 보이는 값({ip})이 있다. <VM_PUBLIC_IP> 같은 플레이스홀더를 쓴다")
        if line.lstrip().startswith("#"):
            continue
        for assign_re in (ENV_ASSIGN_RE, YAML_ENV_RE):
            em = assign_re.match(line)
            if not em:
                continue
            var, value = em.group(1), em.group(2).strip().strip("'\"")
            if not value or PLACEHOLDER_VALUE_RE.match(value) or value.lower() in PLACEHOLDER_WORDS:
                continue
            if not value.startswith("${"):
                r.error("leak", rel, lineno, f"{var} 에 플레이스홀더가 아닌 값이 직접 적혀 있다")


def check_leak(root: pathlib.Path, r: Report) -> None:
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(p in SKIP_DIR_NAMES for p in rel_parts):
            continue
        if path.suffix in {".pyc", ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip"}:
            continue
        try:
            if path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        leak_scan_text(path.relative_to(root).as_posix(), text, r)


# ---------------------------------------------------------------- compose


def _service_blocks(text: str) -> list[tuple[str, list[tuple[int, str]]]]:
    """services: 아래의 2칸 들여쓰기 서비스 블록을 (이름, [(줄번호, 줄)]) 로 나눈다."""
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if re.match(r"^services:\s*(#.*)?$", ln):
            start = i + 1
            break
    if start is None:
        return []
    services: list[tuple[str, list[tuple[int, str]]]] = []
    cur_name = None
    cur_lines: list[tuple[int, str]] = []
    for idx in range(start, len(lines)):
        ln = lines[idx]
        if ln and not ln.startswith(" ") and not ln.lstrip().startswith("#"):
            break
        m = re.match(r"^  ([A-Za-z0-9_.-]+):\s*(#.*)?$", ln)
        if m:
            if cur_name is not None:
                services.append((cur_name, cur_lines))
            cur_name = m.group(1)
            cur_lines = []
        elif cur_name is not None:
            cur_lines.append((idx + 1, ln))
    if cur_name is not None:
        services.append((cur_name, cur_lines))
    return services


def check_compose(root: pathlib.Path, r: Report) -> None:
    rel = "infra/gateway/docker-compose.yml"
    path = root / rel
    if not path.is_file():
        return
    text = read_text(path)
    services = _service_blocks(text)
    if not services:
        r.error("compose", rel, None, "services: 블록을 찾지 못했다")
        return
    for name, block in services:
        block_text = "\n".join(ln for _, ln in block)
        restart_m = re.search(r"^\s+restart:\s*['\"]?([A-Za-z0-9_-]+)['\"]?\s*$", block_text, re.MULTILINE)
        if not restart_m:
            r.error("compose", rel, None, f"서비스 '{name}' 에 restart 가 없다(restart: unless-stopped 필요)")
        elif restart_m.group(1) != "unless-stopped":
            r.error("compose", rel, None, f"서비스 '{name}' 의 restart 가 '{restart_m.group(1)}' 이다(unless-stopped 필요)")

        hc_lines = [(no, ln) for no, ln in block if re.match(r"^\s{4}healthcheck:\s*(\S.*)?$", ln)]
        if not hc_lines:
            r.error("compose", rel, None, f"서비스 '{name}' 에 healthcheck 가 없다")
        else:
            hc_lineno, hc_line = hc_lines[0]
            inline = re.sub(r"^\s*healthcheck:\s*", "", hc_line).split("#", 1)[0]
            has_test = "test" in inline
            if not has_test:
                # healthcheck 블록 안의 test: 줄을 찾는다
                after = text.splitlines()[hc_lineno:]
                for ln in after:
                    if ln.strip() and not ln.startswith("      ") and not ln.strip().startswith("#"):
                        break
                    if re.match(r"^\s+test:", ln):
                        has_test = True
                        break
            if not has_test:
                r.error("compose", rel, hc_lineno, f"서비스 '{name}' 의 healthcheck 에 test 가 없다")

    gateway = next((b for n, b in services if n == "gateway"), None)
    if gateway is None:
        r.error("compose", rel, None, "gateway 서비스가 없다")
        return
    gw_text = "\n".join(ln for _, ln in gateway)
    for port in ("80:80", "443:443"):
        if port not in gw_text:
            r.error("compose", rel, None, f"gateway 에 포트 매핑 '{port}' 이 없다")
    if "./Caddyfile:/etc/caddy/Caddyfile:ro" not in gw_text:
        r.error("compose", rel, None, "gateway 에 Caddyfile 읽기 전용 마운트가 없다")
    for var in ("GATEWAY_DOMAIN", "ACME_EMAIL", "TIER0_MASTER_TOKEN"):
        if not re.search(rf"{var}:\s*\$\{{{var}:\?", gw_text):
            r.error("compose", rel, None, f"gateway 환경변수 {var} 가 :? 로 강제되지 않는다(미설정 시 기동 실패 필요)")


# ---------------------------------------------------------------- caddyfile


def _caddy_code_lines(text: str) -> list[tuple[int, str]]:
    """주석과 큰따옴표 안 문자열을 비운 (줄번호, 코드) 목록."""
    out: list[tuple[int, str]] = []
    for i, raw in enumerate(text.splitlines(), 1):
        buf = []
        in_str = False
        escaped = False
        for ch in raw:
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
                buf.append(" ")
                continue
            if ch == '"':
                in_str = True
                buf.append(" ")
            elif ch == "#":
                break
            else:
                buf.append(ch)
        out.append((i, "".join(buf)))
    return out


def check_caddyfile(root: pathlib.Path, r: Report) -> None:
    rel = "infra/gateway/Caddyfile"
    path = root / rel
    if not path.is_file():
        return
    text = read_text(path)
    code_lines = _caddy_code_lines(text)

    depth = 0
    for lineno, code in code_lines:
        for ch in code:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    r.error("caddyfile", rel, lineno, "닫는 중괄호가 여는 중괄호보다 많다")
                    depth = 0
    if depth != 0:
        r.error("caddyfile", rel, None, f"중괄호가 균형을 이루지 않는다(남은 열림 {depth})")

    if not re.search(r"Bearer\s+\{\$TIER0_MASTER_TOKEN\}", text):
        r.error("caddyfile", rel, None, "Tier 0 마스터 Bearer 검증($TIER0_MASTER_TOKEN)이 없다")
    if not any(re.match(r"^\{\$GATEWAY_DOMAIN\}\s*\{\s*$", code) for _, code in code_lines):
        r.error("caddyfile", rel, None, "사이트 블록 주소가 {$GATEWAY_DOMAIN} 플레이스홀더가 아니다")
    if not re.search(r"^\s*format\s+json\s*$", text, re.MULTILINE):
        r.error("caddyfile", rel, None, "구조화 JSON 로깅(format json)이 없다")
    for opt in ("dial_timeout", "response_header_timeout"):
        if opt not in text:
            r.error("caddyfile", rel, None, f"업스트림 타임아웃 '{opt}' 이 없다")
    if "reverse_proxy" not in text:
        r.error("caddyfile", rel, None, "reverse_proxy 라우트가 없다")

    # 최상위 블록 헤더(사이트 주소)는 플레이스홀더나 example.com 만 허용한다.
    allowed_site = re.compile(
        r"^(?:\{\$[A-Z][A-Z0-9_]*\}|example\.(?:com|org|net)(?::\d+)?|:80|:443)$"
    )
    for lineno, code in code_lines:
        m = re.match(r"^([^\s].*?)\s*\{\s*$", code)
        if not m:
            continue
        header = m.group(1).strip()
        if header == "{" or header.startswith("("):
            continue  # 전역 옵션 블록·스니펫
        if not allowed_site.match(header):
            r.error("caddyfile", rel, lineno, f"사이트 주소 '{header}' 는 플레이스홀더 또는 example.com 이어야 한다")


# ---------------------------------------------------------------- terraform


def _hcl_resource_blocks(text: str, kind: str) -> list[tuple[str, str, int]]:
    """resource '<kind>' '<name>' { ... } 블록을 (name, 본문+헤더, 시작 줄번호) 로 모은다."""
    lines = text.splitlines()
    out: list[tuple[str, str, int]] = []
    i = 0
    pat = re.compile(rf'^resource\s+"{re.escape(kind)}"\s+"([^"]+)"\s*\{{\s*$')
    while i < len(lines):
        m = pat.match(lines[i])
        if not m:
            i += 1
            continue
        name = m.group(1)
        start = i
        depth = 0
        buf = []
        while i < len(lines):
            buf.append(lines[i])
            depth += lines[i].count("{") - lines[i].count("}")
            i += 1
            if depth <= 0:
                break
        out.append((name, "\n".join(buf), start + 1))
    return out


def _hcl_variable_block(text: str, name: str) -> str | None:
    m = re.search(rf'^variable\s+"{re.escape(name)}"\s*\{{', text, re.MULTILINE)
    if not m:
        return None
    start = m.start()
    depth = 0
    for idx in range(start, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:idx + 1]
    return text[start:]


def check_terraform(root: pathlib.Path, r: Report) -> None:
    main_rel = "infra/terraform/main.tf"
    var_rel = "infra/terraform/variables.tf"
    out_rel = "infra/terraform/outputs.tf"
    tfvars_rel = "infra/terraform/terraform.tfvars.example"
    main_path, var_path, out_path, tfvars_path = (
        root / main_rel, root / var_rel, root / out_rel, root / tfvars_rel
    )
    if not main_path.is_file():
        return
    main = read_text(main_path)
    variables = read_text(var_path) if var_path.is_file() else ""
    outputs = read_text(out_path) if out_path.is_file() else ""

    if not re.search(r'required_providers\s*\{', main) or not re.search(r'google\s*=\s*\{', main):
        r.error("terraform", main_rel, None, "required_providers 에 google 공급자 선언이 없다")

    instances = _hcl_resource_blocks(main, "google_compute_instance")
    if not instances:
        r.error("terraform", main_rel, None, 'resource "google_compute_instance" 가 없다')
    else:
        name, block, start = instances[0]
        if name != "gateway":
            r.error("terraform", main_rel, start, f"인스턴스 리소스 이름이 'gateway' 가 아니다: {name}")
        if not re.search(r"machine_type\s*=\s*var\.machine_type", block):
            r.error("terraform", main_rel, start, "인스턴스 machine_type 이 var.machine_type 을 쓰지 않는다")
        if "metadata_startup_script" not in block or "startup.sh" not in block:
            r.error("terraform", main_rel, start, "인스턴스가 startup.sh 를 metadata_startup_script 로 연결하지 않는다")
        if "access_config" not in block or "nat_ip" not in block:
            r.error("terraform", main_rel, start, "인스턴스에 고정 외부 IP(nat_ip) 연결이 없다")
        for key, needle in (
            ("repo_url 메타데이터", "repo_url"),
            ("compose_dir 메타데이터", "compose_dir"),
            ("one-gateway 태그", '"one-gateway"'),
        ):
            if needle not in block:
                r.error("terraform", main_rel, start, f"인스턴스에 {key} 가 없다")

    # machine_type 기본값 e2-small
    mt_block = _hcl_variable_block(variables, "machine_type") if variables else None
    if not mt_block or not re.search(r'default\s*=\s*"e2-small"', mt_block):
        r.error("terraform", var_rel, None, 'variable "machine_type" 기본값이 "e2-small" 이 아니다')

    # 사설 Worker VM 옵션: enable_private_worker 기본 false, worker_spot 기본 true
    epw_block = _hcl_variable_block(variables, "enable_private_worker") if variables else None
    if not epw_block:
        r.error("terraform", var_rel, None, 'variable "enable_private_worker" 가 없다')
    elif not re.search(r"default\s*=\s*false\b", epw_block):
        r.error("terraform", var_rel, None, 'variable "enable_private_worker" 기본값이 false 가 아니다')

    wsp_block = _hcl_variable_block(variables, "worker_spot") if variables else None
    if not wsp_block:
        r.error("terraform", var_rel, None, 'variable "worker_spot" 가 없다')
    elif not re.search(r"default\s*=\s*true\b", wsp_block):
        r.error("terraform", var_rel, None, 'variable "worker_spot" 기본값이 true 가 아니다')

    workers = [x for x in instances if x[0] == "worker"]
    if not workers:
        r.error("terraform", main_rel, None, '사설 Worker VM resource "google_compute_instance" "worker" 가 없다')
    else:
        _, wblock, wstart = workers[0]
        # 주석 문구에 access_config 단어가 있어도 위반으로 보지 않도록 HCL 주석을 걷어낸다.
        wcode = "\n".join(ln.split("#", 1)[0] for ln in wblock.splitlines())
        if not re.search(r"count\s*=\s*var\.enable_private_worker\s*\?\s*1\s*:\s*0", wcode):
            r.error("terraform", main_rel, wstart, "Worker VM 이 var.enable_private_worker 로 켜지지 않는다(count = ... ? 1 : 0 필요)")
        if not re.search(r"zone\s*=\s*var\.zone\b", wcode):
            r.error("terraform", main_rel, wstart, "Worker VM 이 게이트웨이와 같은 존(var.zone)에 있지 않다")
        if "access_config" in wcode:
            r.error("terraform", main_rel, wstart, "Worker VM 에 access_config(외부 IPv4)가 있다. 외부 IP 없이 사설 IP 만 쓴다")
        if not re.search(r'provisioning_model\s*=\s*var\.worker_spot\s*\?\s*"SPOT"\s*:\s*"STANDARD"', wcode):
            r.error("terraform", main_rel, wstart, "Worker VM 에 worker_spot 기반 Spot scheduling 이 없다")
        if '"one-gateway-worker"' not in wcode:
            r.error("terraform", main_rel, wstart, 'Worker VM 에 "one-gateway-worker" 태그가 없다')
        if "metadata_startup_script" not in wcode or "startup.sh" not in wcode:
            r.error("terraform", main_rel, wstart, "Worker VM 이 startup.sh 를 metadata_startup_script 로 연결하지 않는다")

    # 고정 외부 IP
    addrs = _hcl_resource_blocks(main, "google_compute_address")
    if not addrs:
        r.error("terraform", main_rel, None, 'resource "google_compute_address" 가 없다')
    elif not re.search(r'address_type\s*=\s*"EXTERNAL"', addrs[0][1]):
        r.error("terraform", main_rel, addrs[0][2], '고정 IP 리소스에 address_type = "EXTERNAL" 이 없다')

    # 방화벽
    firewalls = _hcl_resource_blocks(main, "google_compute_firewall")
    web_ok = False
    ssh_ok = False
    for fname, block, start in firewalls:
        ports: set[str] = set()
        for pm in re.finditer(r"ports\s*=\s*\[([^\]]*)\]", block):
            ports.update(re.findall(r'"(\d+)"', pm.group(1)))
        sr = re.search(r"source_ranges\s*=\s*(.+)", block)
        source_expr = sr.group(1).strip() if sr else ""
        if "22" in ports:
            if "0.0.0.0/0" in source_expr:
                r.error("terraform", main_rel, start, f"SSH 방화벽 '{fname}' 이 0.0.0.0/0 에 열려 있다")
            if "var.ssh_source_ranges" not in source_expr:
                r.error("terraform", main_rel, start, f"SSH 방화벽 '{fname}' 이 var.ssh_source_ranges 를 쓰지 않는다")
            if "0.0.0.0/0" not in source_expr and "var.ssh_source_ranges" in source_expr:
                ssh_ok = True
        if "80" in ports and "443" in ports:
            if "0.0.0.0/0" in source_expr:
                web_ok = True
            else:
                r.error("terraform", main_rel, start, f"웹 방화벽 '{fname}' 의 source_ranges 에 0.0.0.0/0 이 없다")
    if not web_ok:
        r.error("terraform", main_rel, None, "80/443 을 모두 허용하는 웹 방화벽 규칙이 없다")
    if not ssh_ok:
        r.error("terraform", main_rel, None, "22 를 var.ssh_source_ranges 로 제한한 SSH 방화벽 규칙이 없다")

    # 사설 Worker 방화벽: 22 번을 var.ssh_source_ranges(IAP) 로만 열고 0.0.0.0/0 공개 금지
    worker_ssh_ok = False
    for fname, block, start in firewalls:
        if '"one-gateway-worker"' not in block:
            continue
        wsr = re.search(r"source_ranges\s*=\s*(.+)", block)
        wsource = wsr.group(1).strip() if wsr else ""
        wports: set[str] = set()
        for pm in re.finditer(r"ports\s*=\s*\[([^\]]*)\]", block):
            wports.update(re.findall(r'"(\d+)"', pm.group(1)))
        if "0.0.0.0/0" in wsource:
            r.error("terraform", main_rel, start, f"Worker 방화벽 '{fname}' 이 0.0.0.0/0 에 열려 있다")
        if wsource and "var.ssh_source_ranges" not in wsource:
            r.error("terraform", main_rel, start, f"Worker 방화벽 '{fname}' 이 var.ssh_source_ranges 를 쓰지 않는다")
        if wports and wports != {"22"}:
            r.error("terraform", main_rel, start, f"Worker 방화벽 '{fname}' 이 22 번 이외의 포트를 연다: {sorted(wports)}")
        if "22" in wports and "var.ssh_source_ranges" in wsource:
            worker_ssh_ok = True
    if not worker_ssh_ok:
        r.error("terraform", main_rel, None, "사설 Worker 의 22 번을 var.ssh_source_ranges(IAP)로 제한한 방화벽 규칙이 없다")

    # variables.tf 의 SSH 0.0.0.0/0 금지 validation
    ssh_var = _hcl_variable_block(variables, "ssh_source_ranges") if variables else None
    if ssh_var and 'contains(var.ssh_source_ranges, "0.0.0.0/0")' not in ssh_var:
        r.warn("terraform", var_rel, None, "ssh_source_ranges 에 0.0.0.0/0 을 막는 validation 이 보이지 않는다")

    # outputs
    if "gateway_public_ip" not in outputs:
        r.error("terraform", out_rel, None, "output gateway_public_ip 가 없다")

    # tfvars.example 은 플레이스홀더만
    if tfvars_path.is_file():
        tfvars = read_text(tfvars_path)
        for lineno, line in enumerate(tfvars.splitlines(), 1):
            stripped = line.split("#", 1)[0].strip()
            if not stripped:
                continue
            assign = re.match(r"^([a-z0-9_]+)\s*=\s*\"(.*)\"\s*$", stripped)
            if not assign:
                continue
            key, value = assign.group(1), assign.group(2)
            if key in {"project_id", "repo_url"}:
                if "<" not in value or ">" not in value:
                    r.error("terraform", tfvars_rel, lineno, f"{key} 값이 플레이스홀더(<...>)가 아니다")
            if key == "ssh_source_ranges" and "0.0.0.0/0" in stripped:
                r.error("terraform", tfvars_rel, lineno, "ssh_source_ranges 에 0.0.0.0/0 이 있다")


# ---------------------------------------------------------------- startup.sh


def check_startup(root: pathlib.Path, r: Report, bash: str) -> None:
    rel = "infra/terraform/startup.sh"
    path = root / rel
    if not path.is_file():
        return
    text = read_text(path)
    lines = text.splitlines()
    if not lines or not lines[0].startswith("#!/usr/bin/env bash"):
        r.error("startup", rel, 1, "셰bang 이 #!/usr/bin/env bash 가 아니다")
    for needle, label in (
        ("set -euo pipefail", "set -euo pipefail"),
        ("git clone", "git clone"),
        ("docker compose", "docker compose"),
        ("up -d", "compose up -d"),
    ):
        if needle not in text:
            r.error("startup", rel, None, f"필수 구문 '{label}' 이 없다")

    proc = subprocess.run([bash, "-n", str(path)], capture_output=True, text=True)
    if proc.returncode != 0:
        msg = (proc.stderr or "구문 오류").strip().splitlines()
        r.error("startup", rel, None, "bash -n 실패: " + (msg[0] if msg else "구문 오류"))


# ---------------------------------------------------------------- env & gitignore


def check_env(root: pathlib.Path, r: Report) -> None:
    rel = "infra/.env.example"
    path = root / rel
    if not path.is_file():
        return
    values: dict[str, tuple[int, str]] = {}
    for lineno, line in enumerate(read_text(path).splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", stripped)
        if not m:
            r.error("env", rel, lineno, f"KEY=VALUE 형식이 아니다: {stripped[:40]}")
            continue
        values[m.group(1)] = (lineno, m.group(2).strip())
    for key in ("GATEWAY_DOMAIN", "ACME_EMAIL", "TIER0_MASTER_TOKEN"):
        if key not in values:
            r.error("env", rel, None, f"{key} 키가 없다")
            continue
        lineno, value = values[key]
        if not (re.match(r"^<[^<>\s]+>$", value) or value in {"example.com", "ops@example.com"}):
            r.error("env", rel, lineno, f"{key} 값이 플레이스홀더가 아니다")


def check_gitignore(root: pathlib.Path, r: Report) -> None:
    rel = ".gitignore"
    path = root / rel
    if not path.is_file():
        return
    lines = [ln.strip() for ln in read_text(path).splitlines() if ln.strip() and not ln.strip().startswith("#")]
    joined = "\n".join(lines)
    for pat, label in (
        (".env", ".env"),
        ("*.tfstate*", "*.tfstate*"),
        (".terraform/", ".terraform/"),
        ("*.tfvars", "*.tfvars"),
        ("__pycache__/", "__pycache__/"),
    ):
        if pat not in joined:
            r.error("gitignore", rel, None, f"{label} 무시 규칙이 없다")


# ---------------------------------------------------------------- markdown links

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _github_slug(text: str) -> str:
    """GitHub 제목 앵커: 소문자로 바꾸고 문자·숫자·한글·_·-·공백만 남긴 뒤 공백을 하이픈으로."""
    text = text.strip().lower()
    kept = [ch for ch in text if ch.isalnum() or ch in "-_ "]
    return "".join(kept).replace(" ", "-")


def _markdown_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    fence_char = ""
    fence_len = 0
    for raw in text.splitlines():
        stripped = raw.strip()
        fence = re.match(r"^(`{3,}|~{3,})", stripped)
        if fence:
            marker = fence.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        hm = HEADING_RE.match(stripped)
        if not hm:
            continue
        base = _github_slug(hm.group(2))
        if base in counts:
            counts[base] += 1
            anchors.add(f"{base}-{counts[base]}")
        else:
            counts[base] = 0
            anchors.add(base)
    return anchors


def check_markdown_links(root: pathlib.Path, r: Report) -> None:
    """플레이북의 마크다운 상대 링크(파일 존재·#앵커)를 검사한다. 외부 URL 은 건너뛴다."""
    root_resolved = root.resolve()
    anchor_cache: dict[pathlib.Path, set[str]] = {}
    for md in sorted(root.rglob("*.md")):
        if not md.is_file():
            continue
        rel_parts = md.relative_to(root).parts
        if any(p in SKIP_DIR_NAMES for p in rel_parts):
            continue
        rel = md.relative_to(root).as_posix()
        in_fence = False
        fence_char = ""
        fence_len = 0
        for lineno, raw in enumerate(read_text(md).splitlines(), 1):
            stripped = raw.strip()
            fence = re.match(r"^(`{3,}|~{3,})", stripped)
            if fence:
                marker = fence.group(1)
                if not in_fence:
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                elif marker[0] == fence_char and len(marker) >= fence_len:
                    in_fence = False
                continue
            if in_fence:
                continue
            for lm in MD_LINK_RE.finditer(raw):
                target = lm.group(1).strip("<>")
                if not target or target.startswith(("http://", "https://", "mailto:", "tel:")):
                    continue
                if target.startswith("#"):
                    path_part, anchor = "", target[1:]
                elif "#" in target:
                    path_part, anchor = target.split("#", 1)
                else:
                    path_part, anchor = target, ""
                if path_part == "":
                    target_path = md
                else:
                    target_path = (md.parent / urllib.parse.unquote(path_part)).resolve()
                    try:
                        target_path.relative_to(root_resolved)
                    except ValueError:
                        r.error("link", rel, lineno, f"상대 링크가 플레이북 폴더 밖을 가리킨다: {target}")
                        continue
                    if not target_path.exists():
                        r.error("link", rel, lineno, f"상대 링크 대상 파일이 없다: {target}")
                        continue
                if anchor and target_path.is_file() and target_path.suffix == ".md":
                    anchors = anchor_cache.get(target_path)
                    if anchors is None:
                        anchors = _markdown_anchors(read_text(target_path))
                        anchor_cache[target_path] = anchors
                    if urllib.parse.unquote(anchor) not in anchors:
                        r.error("link", rel, lineno, f"상대 링크 앵커를 찾을 수 없다: {target}")


# ---------------------------------------------------------------- main


class UnsupportedEnvironment(Exception):
    """모든 검사를 할 수 없는 환경(종료 코드 3)."""


def detect_os() -> str:
    """`uname -s` 결과를 돌려준다. uname 이 없는 환경(Windows 등)에서는 파이썬이 아는 이름을 쓴다."""
    uname = shutil.which("uname")
    if uname:
        proc = subprocess.run([uname, "-s"], capture_output=True, text=True)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return platform.system() or "확인 불가"


def require_supported_environment() -> str:
    """Linux 와 bash 를 확인하고 bash 경로를 돌려준다. 아니면 UnsupportedEnvironment 를 낸다."""
    os_name = detect_os()
    if os_name != "Linux":
        raise UnsupportedEnvironment(
            f"지원하지 않는 OS다: {os_name}\n"
            "지원 OS: Linux(bash 필요). Linux VM, WSL, Linux CI 러너 가운데 한 곳에서 다시 실행한다."
        )
    bash = shutil.which("bash")
    if not bash:
        raise UnsupportedEnvironment(
            "bash 가 없어 startup.sh 구문 검사(bash -n)를 할 수 없다\n"
            "지원 환경: Linux + bash. bash 를 설치하거나 PATH 에 넣고 다시 실행한다."
        )
    return bash


def validate(root: pathlib.Path, bash: str) -> Report:
    r = Report()
    check_files(root, r)
    check_leak(root, r)
    check_compose(root, r)
    check_caddyfile(root, r)
    check_terraform(root, r)
    check_startup(root, r, bash)
    check_env(root, r)
    check_gitignore(root, r)
    check_markdown_links(root, r)

    missing_cli = [c for c in ("terraform", "docker", "caddy") if not shutil.which(c)]
    if missing_cli:
        r.note("외부 CLI 미설치로 실제 검증 생략: " + ", ".join(missing_cli) + " — 이 검증기는 정적 검사만 한다")
    return r


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="1-Gateway 복구 플레이북 정적 검증기")
    parser.add_argument("--root", type=pathlib.Path, default=DEFAULT_ROOT, help="플레이북 폴더 (기본: 이 스크립트의 상위 폴더)")
    parser.add_argument("--json", action="store_true", help="결과를 JSON 으로 출력")
    args = parser.parse_args(argv)
    try:
        bash = require_supported_environment()
    except UnsupportedEnvironment as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    root = args.root.resolve()
    if not root.is_dir():
        print(f"준비 오류: root 폴더가 없다: {root}", file=sys.stderr)
        return 2
    report = validate(root, bash)
    ok = not report.errors
    if args.json:
        payload = {
            "ok": ok,
            "errors": len(report.errors),
            "warnings": len(report.warnings),
            "findings": report.findings,
            "notes": report.notes,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for f in report.findings:
            loc = f["file"] + (f":{f['line']}" if f["line"] else "")
            print(f"[{f['level']}] {f['check']} {loc} — {f['message']}")
        for n in report.notes:
            print(f"[안내] {n}")
        if ok:
            print(f"통과: ERROR 0, WARN {len(report.warnings)}, 안내 {len(report.notes)}")
        else:
            print(f"실패: ERROR {len(report.errors)}, WARN {len(report.warnings)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
