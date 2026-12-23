#!/usr/bin/env python3
"""웹 배포 컨벤션(에이전트·검색 친화) 자동 점검 스크립트.

Python 3.9+ 표준 라이브러리만 사용한다(설치할 패키지 없음).

점검 대상(모두 GET):
  필수  /robots.txt                          -> 200 text/plain
  필수  /llms.txt                            -> 200 text/plain; charset=utf-8
  필수  /.well-known/nonexistent-check.txt   -> 404 (SPA HTML fallback 금지)
  필수  /nonexistent-sitemap-check.xml       -> 404 (SPA HTML fallback 금지)
  권장  /sitemap.xml                         -> 200 application/xml
  권장  /.well-known/security.txt            -> 200 text/plain

경고(종료 코드를 바꾸지 않음):
  - robots.txt 가 주요 AI 봇 또는 전체 크롤러를 Disallow: / 로 차단
  - robots.txt 에 Cloudflare 관리형 robots(# BEGIN Cloudflare Managed content)가 포함
  - 권장 파일 누락, 권장 파일의 Content-Type·본문 형식 문제, 보조 필드 누락
  - 리디렉션 발생

실패(종료 코드 1):
  - 필수 파일 없음(404/410 등), 200 이 아닌 응답, 엣지 차단 추정
  - Content-Type 불일치(/llms.txt 는 charset=utf-8 까지 확인)
  - 200 응답이 HTML(SPA index.html fallback)이거나 본문이 HTML
  - 없는 프로브 경로가 404 가 아닌 2xx(soft 200) 또는 그 밖의 상태
  - 요청 실패(연결 오류·타임아웃)

사용:
  python3 check_deploy_convention.py --base-url https://example.com
  python3 check_deploy_convention.py --base-url https://example.com --format json

종료 코드: 0 필수 점검 통과(경고 허용), 1 필수 실패 있음, 2 사용법 오류
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_USER_AGENT = "web-deploy-convention-check/1.0 (+https://github.com/ooMia/TIL)"
DEFAULT_TIMEOUT = 10.0
MAX_BODY_BYTES = 256 * 1024

# 주요 AI 크롤러·에이전트 User-agent 토큰(소문자). Display 이름은 대소문자를 보존한다.
# Cloudflare 관리형 robots.txt 예시에도 등장하는 이름(Amazonbot, Applebot-Extended,
# Bytespider, CCBot, ClaudeBot, Diffbot, Google-Extended, GPTBot, meta-externalagent,
# omgili, anthropic-ai, Claude-Web)을 포함했다.
AI_BOTS: Dict[str, str] = {
    "gptbot": "GPTBot",
    "oai-searchbot": "OAI-SearchBot",
    "chatgpt-user": "ChatGPT-User",
    "claudebot": "ClaudeBot",
    "claude-user": "Claude-User",
    "claude-searchbot": "Claude-SearchBot",
    "claude-web": "Claude-Web",
    "anthropic-ai": "anthropic-ai",
    "google-extended": "Google-Extended",
    "applebot-extended": "Applebot-Extended",
    "perplexitybot": "PerplexityBot",
    "perplexity-user": "Perplexity-User",
    "ccbot": "CCBot",
    "bytespider": "Bytespider",
    "amazonbot": "Amazonbot",
    "meta-externalagent": "Meta-ExternalAgent",
    "meta-externalfetcher": "Meta-ExternalFetcher",
    "cohere-ai": "cohere-ai",
    "ai2bot": "AI2Bot",
    "diffbot": "Diffbot",
    "duckassistbot": "DuckAssistBot",
    "mistralai-user": "MistralAI-User",
    "omgili": "omgili",
}

# (check id, path, requirement, analyzer 종류)
CHECK_TARGETS: Tuple[Tuple[str, str, str, str], ...] = (
    ("robots_txt", "/robots.txt", "required", "robots"),
    ("llms_txt", "/llms.txt", "required", "llms"),
    ("probe_well_known", "/.well-known/nonexistent-check.txt", "required", "probe"),
    ("probe_sitemap", "/nonexistent-sitemap-check.xml", "required", "probe"),
    ("sitemap_xml", "/sitemap.xml", "recommended", "sitemap"),
    ("security_txt", "/.well-known/security.txt", "recommended", "security"),
)

SEVERITY_RANK = {"pass": 0, "warn": 1, "fail": 2}

EDGE_HINT = (
    "Cloudflare Security 설정의 Bot Fight Mode, Browser Integrity Check, WAF/관리형 챌린지, "
    "AI Crawl Control(봇 정책)을 확인하세요. 봇 차단이면 점검·API 클라이언트용 예외 규칙이 필요합니다."
)
SPA_HINT = (
    "SPA 의 history fallback(try_files ... /index.html 등)이 .txt/.xml/.well-known/* 까지 "
    "가로채지 않도록 예외 라우팅을 두고, 없는 파일은 404 를 반환하세요. 02 모듈을 참고하세요."
)

CF_BODY_MARKERS = (
    "attention required! | cloudflare",
    "just a moment",
    "sorry, you have been blocked",
    "you are unable to access",
    "cloudflare ray id",
    "cf-error-details",
    "error code: 1020",
    "error code: 1010",
)


@dataclass
class HttpResult:
    path: str
    url: str
    status: Optional[int] = None
    headers: Dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    truncated: bool = False
    final_url: Optional[str] = None
    error: Optional[str] = None

    @property
    def content_type(self) -> Optional[str]:
        return self.headers.get("content-type")


def accept_for(path: str) -> str:
    if path.endswith(".xml"):
        return "application/xml, text/xml, */*;q=0.1"
    if path.endswith(".txt"):
        return "text/plain, */*;q=0.1"
    return "*/*"


def fetch(
    base_url: str,
    path: str,
    timeout: float = DEFAULT_TIMEOUT,
    user_agent: str = DEFAULT_USER_AGENT,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> HttpResult:
    """단일 GET 요청. HTTP 오류(4xx/5xx)도 응답으로 돌려주고 연결 오류만 error 에 담는다."""
    url = base_url.rstrip("/") + path
    headers = {
        "User-Agent": user_agent,
        "Accept": accept_for(path),
        "Cache-Control": "no-cache",
    }
    request = urllib.request.Request(url, headers=headers, method="GET")
    active_opener = opener or urllib.request.build_opener()
    try:
        with active_opener.open(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            response_headers = {k.lower(): v for k, v in response.headers.items()}
            raw = response.read(MAX_BODY_BYTES + 1)
            truncated = len(raw) > MAX_BODY_BYTES
            body = raw[:MAX_BODY_BYTES]
            final_url = response.geturl()
            return HttpResult(
                path=path,
                url=url,
                status=int(status),
                headers=response_headers,
                body=body,
                truncated=truncated,
                final_url=final_url,
            )
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_BODY_BYTES + 1)
            truncated = len(raw) > MAX_BODY_BYTES
            body = raw[:MAX_BODY_BYTES]
        except Exception:  # noqa: BLE001 - 오류 페이지를 못 읽어도 상태는 보고한다
            body = b""
            truncated = False
        response_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        final_url = exc.geturl() if hasattr(exc, "geturl") else url
        try:
            exc.close()
        except Exception:  # noqa: BLE001
            pass
        return HttpResult(
            path=path,
            url=url,
            status=int(exc.code) if exc.code is not None else None,
            headers=response_headers,
            body=body,
            truncated=truncated,
            final_url=final_url,
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", exc)
        return HttpResult(path=path, url=url, error=str(reason))


def parse_content_type(value: Optional[str]) -> Tuple[str, Dict[str, str]]:
    if not value:
        return "", {}
    parts = [part.strip() for part in value.split(";")]
    media = parts[0].lower()
    params: Dict[str, str] = {}
    for part in parts[1:]:
        if "=" in part:
            key, val = part.split("=", 1)
            params[key.strip().lower()] = val.strip().strip('"').strip("'").lower()
    return media, params


def decode_body(res: HttpResult, default: str = "utf-8") -> str:
    if not res.body:
        return ""
    _, params = parse_content_type(res.content_type)
    charset = params.get("charset") or default
    try:
        return res.body.decode(charset, errors="replace")
    except LookupError:
        return res.body.decode(default, errors="replace")


def body_looks_like_html(body: bytes) -> bool:
    head = body[:2048].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def is_html_result(res: HttpResult) -> bool:
    media, _ = parse_content_type(res.content_type)
    if media in ("text/html", "application/xhtml+xml"):
        return True
    return body_looks_like_html(res.body)


def is_edge_blocked(res: HttpResult) -> bool:
    """Cloudflare 챌린지·차단 페이지(403/429/503)로 보이는지 판별한다."""
    if res.status is None or res.status not in (403, 429, 503):
        return False
    mitigated = res.headers.get("cf-mitigated", "").lower()
    if "challenge" in mitigated:
        return True
    server = res.headers.get("server", "").lower()
    has_cf = "cloudflare" in server or "cf-ray" in res.headers or "cf-mitigated" in res.headers
    if not has_cf:
        return False
    body = decode_body(res).lower()
    return any(marker in body for marker in CF_BODY_MARKERS)


def finding(code: str, severity: str, message: str, hint: Optional[str] = None) -> Dict[str, str]:
    item = {"code": code, "severity": severity, "message": message}
    if hint:
        item["hint"] = hint
    return item


def with_pass(findings: List[Dict[str, str]], message: str) -> List[Dict[str, str]]:
    if not any(item["severity"] in ("warn", "fail") for item in findings):
        findings.append(finding("ok", "pass", message))
    return findings


# ---------------------------------------------------------------------------
# robots.txt
# ---------------------------------------------------------------------------


def parse_robots_groups(text: str) -> List[Dict[str, object]]:
    """robots.txt(RFC 9309)의 group 목록을 느슨하게 파싱한다.

    - '#' 뒤는 주석으로 버린다. CRLF 는 splitlines() 가 처리한다.
    - 규칙 뒤에 다시 User-agent 가 나오면 새 group 이다.
    - 빈 줄과 주석만 있는 줄은 group 을 끝내지 않는다(RFC 9309 §2.2 ABNF 의 emptyline).
    - Sitemap·Content-Signal 같은 다른 레코드는 group 을 끝내지 않고 무시한다.
    """
    groups: List[Dict[str, object]] = []
    current: Optional[Dict[str, object]] = None
    seen_rule = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            # RFC 9309 §2.2 ABNF: emptyline 은 group 안에 올 수 있으므로 group 을 끝내지 않는다.
            continue
        if ":" not in line:
            continue
        field_name, value = line.split(":", 1)
        field_name = field_name.strip().lower()
        value = value.strip()
        if field_name == "user-agent":
            if current is None or seen_rule:
                current = {"agents": [], "rules": []}
                groups.append(current)
                seen_rule = False
            current["agents"].append(value.lower())  # type: ignore[union-attr]
        elif field_name in ("allow", "disallow"):
            if current is None:
                continue
            current["rules"].append((field_name, value))  # type: ignore[union-attr]
            seen_rule = True
    return groups


def merge_robots_rules(groups: Sequence[Dict[str, object]]) -> Dict[str, List[Tuple[str, str]]]:
    """같은 User-agent 토큰이 여러 group 에 나오면 규칙을 합친다."""
    merged: Dict[str, List[Tuple[str, str]]] = {}
    for group in groups:
        agents = group.get("agents", [])
        rules = group.get("rules", [])
        for agent in agents:  # type: ignore[union-attr]
            merged.setdefault(agent, []).extend(rules)  # type: ignore[arg-type]
    return merged


def _is_root_path(value: str) -> bool:
    return value.strip() in ("/", "/*")


def _is_root_block(rules: Sequence[Tuple[str, str]]) -> bool:
    disallow_len = max((len(p.strip()) for d, p in rules if d == "disallow" and _is_root_path(p)), default=0)
    allow_len = max((len(p.strip()) for d, p in rules if d == "allow" and _is_root_path(p)), default=0)
    # octet 수가 가장 많은 규칙이 이기고, 길이가 같으면 Allow 가 우선한다(RFC 9309 2.2.2).
    return disallow_len > allow_len


def _rules_for_bot(merged: Dict[str, List[Tuple[str, str]]], token: str) -> Optional[List[Tuple[str, str]]]:
    if token in merged:
        return merged[token]
    for key, rules in merged.items():
        if key.split("/", 1)[0] == token:
            return rules
    return None


def analyze_robots_text(text: str) -> List[Dict[str, str]]:
    findings: List[Dict[str, str]] = []
    merged = merge_robots_rules(parse_robots_groups(text))

    star_rules = merged.get("*")
    if star_rules and _is_root_block(star_rules):
        findings.append(
            finding(
                "all_bots_disallowed",
                "warn",
                "User-agent: * 그룹이 Disallow: / 로 모든 크롤러를 차단한다",
                "검색 엔진과 AI 에이전트 모두 접근할 수 없다. 의도한 것이면 차단할 경로를 좁히고, 아니면 Disallow: / 를 제거하세요.",
            )
        )

    blocked: List[str] = []
    for token, display in AI_BOTS.items():
        rules = _rules_for_bot(merged, token)
        if rules is not None and _is_root_block(rules):
            blocked.append(display)
    if blocked:
        findings.append(
            finding(
                "ai_bot_disallowed",
                "warn",
                "주요 AI 봇이 Disallow: / 로 차단되어 있다: " + ", ".join(blocked),
                "에이전트·AI 검색에서 이 사이트를 쓰게 하려면 해당 User-agent 규칙을 검토하세요. "
                "Cloudflare AI Crawl Control(Managed robots.txt)이 엣지에서 붙인 규칙일 수 있습니다.",
            )
        )

    if "cloudflare managed" in text.lower():
        findings.append(
            finding(
                "cloudflare_managed_robots",
                "warn",
                "Cloudflare 관리형 robots.txt 내용(# BEGIN Cloudflare Managed content)이 포함되어 있다",
                "Cloudflare 대시보드 AI Crawl Control / Bot Preference Sync 설정과 오리진의 robots.txt 를 함께 확인하세요.",
            )
        )
    return findings


def analyze_robots(res: HttpResult) -> List[Dict[str, str]]:
    if res.error:
        return [finding("request_error", "fail", "요청 실패: " + res.error)]
    if is_edge_blocked(res):
        return [finding("edge_blocked", "fail", "HTTP %s — 엣지/방화벽이 요청을 차단한 것으로 보인다" % res.status, EDGE_HINT)]
    if res.status != 200:
        if res.status in (404, 410):
            return [finding("missing_required", "fail", "필수 파일이 없다 (HTTP %s)" % res.status, SPA_HINT)]
        return [finding("unexpected_status", "fail", "HTTP %s — 200 을 기대한다" % res.status)]
    if is_html_result(res):
        return [
            finding(
                "spa_html_fallback",
                "fail",
                "200 응답이 HTML 이다 — robots.txt 대신 SPA index.html 이 반환됐다",
                SPA_HINT,
            )
        ]

    findings: List[Dict[str, str]] = []
    media, _ = parse_content_type(res.content_type)
    if media != "text/plain":
        findings.append(
            finding("content_type_mismatch", "fail", "Content-Type 이 %r 이다 — text/plain 을 기대한다" % res.content_type)
        )
    text = decode_body(res).lstrip("\ufeff")
    if res.truncated:
        findings.append(finding("body_prefix_only", "warn", "응답 크기 제한에 닿아 robots.txt 앞부분만 확인했다"))
    if not text.strip():
        findings.append(finding("empty_body", "warn", "robots.txt 가 비어 있다 (규칙 없음 = 모든 크롤러 허용)"))
    else:
        findings.extend(analyze_robots_text(text))
    return with_pass(findings, "HTTP 200 %s, AI 봇 전체 차단 규칙 없음" % (res.content_type or "text/plain"))


# ---------------------------------------------------------------------------
# llms.txt
# ---------------------------------------------------------------------------


def analyze_llms(res: HttpResult) -> List[Dict[str, str]]:
    if res.error:
        return [finding("request_error", "fail", "요청 실패: " + res.error)]
    if is_edge_blocked(res):
        return [finding("edge_blocked", "fail", "HTTP %s — 엣지/방화벽이 요청을 차단한 것으로 보인다" % res.status, EDGE_HINT)]
    if res.status != 200:
        if res.status in (404, 410):
            return [finding("missing_required", "fail", "필수 파일이 없다 (HTTP %s)" % res.status, SPA_HINT)]
        return [finding("unexpected_status", "fail", "HTTP %s — 200 을 기대한다" % res.status)]
    if is_html_result(res):
        return [
            finding(
                "spa_html_fallback",
                "fail",
                "200 응답이 HTML 이다 — llms.txt 대신 SPA index.html 이 반환됐다",
                SPA_HINT,
            )
        ]

    findings: List[Dict[str, str]] = []
    media, params = parse_content_type(res.content_type)
    if media != "text/plain":
        findings.append(
            finding(
                "content_type_mismatch",
                "fail",
                "Content-Type 이 %r 이다 — text/plain; charset=utf-8 을 기대한다" % res.content_type,
            )
        )
    else:
        charset = params.get("charset")
        if charset is None:
            findings.append(
                finding(
                    "charset_missing",
                    "fail",
                    "Content-Type 에 charset=utf-8 이 없다 (%r)" % res.content_type,
                )
            )
        elif charset.replace("_", "-") not in ("utf-8", "utf8"):
            findings.append(
                finding("charset_mismatch", "fail", "charset 이 utf-8 이 아니다 (%r)" % charset)
            )

    try:
        text = res.body.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        if res.truncated and exc.reason == "unexpected end of data":
            text = res.body[:exc.start].decode("utf-8-sig")
        else:
            findings.append(finding("invalid_utf8_body", "fail", "llms.txt 본문이 UTF-8 이 아니다"))
            return findings
    if res.truncated:
        findings.append(finding("body_prefix_only", "warn", "응답 크기 제한에 닿아 본문 앞부분만 확인했다"))
    if not text.strip():
        findings.append(finding("empty_body", "fail", "llms.txt 본문이 비어 있다"))
    else:
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if not first_line.startswith("# "):
            findings.append(
                finding(
                    "missing_title",
                    "warn",
                    "첫 비어 있지 않은 줄이 '# 제목' H1 이 아니다 (llms.txt 형식 권장사항)",
                )
            )
    return with_pass(findings, "HTTP 200 %s, llms.txt 본문 확인" % res.content_type)


# ---------------------------------------------------------------------------
# sitemap.xml (권장)
# ---------------------------------------------------------------------------


def analyze_sitemap(res: HttpResult) -> List[Dict[str, str]]:
    if res.error:
        return [finding("request_error", "warn", "요청 실패: " + res.error)]
    if is_edge_blocked(res):
        return [
            finding(
                "edge_blocked",
                "warn",
                "HTTP %s — 엣지가 요청을 차단해 권장 파일(sitemap.xml)을 확인하지 못했다" % res.status,
                EDGE_HINT,
            )
        ]
    if res.status in (404, 410):
        return [finding("missing_recommended", "warn", "권장 파일이 없다 (HTTP %s)" % res.status)]
    if res.status != 200:
        return [finding("unexpected_status", "warn", "HTTP %s — 200 을 기대한다" % res.status)]
    if is_html_result(res):
        return [
            finding(
                "spa_html_fallback",
                "fail",
                "200 응답이 HTML 이다 — sitemap.xml 대신 SPA index.html 이 반환됐다",
                SPA_HINT,
            )
        ]

    findings: List[Dict[str, str]] = []
    media, _ = parse_content_type(res.content_type)
    if media not in ("application/xml", "text/xml"):
        findings.append(
            finding(
                "content_type_mismatch",
                "warn",
                "Content-Type 이 %r 이다 — application/xml 을 기대한다" % res.content_type,
            )
        )
    text = decode_body(res).lower()
    if "<urlset" not in text and "<sitemapindex" not in text:
        findings.append(
            finding("invalid_sitemap_body", "warn", "본문에 <urlset> 또는 <sitemapindex> 가 없다")
        )
    return with_pass(findings, "HTTP 200 %s, sitemap.xml 형식 확인" % res.content_type)


# ---------------------------------------------------------------------------
# security.txt (권장)
# ---------------------------------------------------------------------------


def analyze_security_txt(res: HttpResult) -> List[Dict[str, str]]:
    if res.error:
        return [finding("request_error", "warn", "요청 실패: " + res.error)]
    if is_edge_blocked(res):
        return [
            finding(
                "edge_blocked",
                "warn",
                "HTTP %s — 엣지가 요청을 차단해 권장 파일(security.txt)을 확인하지 못했다" % res.status,
                EDGE_HINT,
            )
        ]
    if res.status in (404, 410):
        return [finding("missing_recommended", "warn", "권장 파일이 없다 (HTTP %s)" % res.status)]
    if res.status != 200:
        return [finding("unexpected_status", "warn", "HTTP %s — 200 을 기대한다" % res.status)]
    if is_html_result(res):
        return [
            finding(
                "spa_html_fallback",
                "fail",
                "200 응답이 HTML 이다 — security.txt 대신 SPA index.html 이 반환됐다",
                SPA_HINT,
            )
        ]

    findings: List[Dict[str, str]] = []
    media, _ = parse_content_type(res.content_type)
    if media != "text/plain":
        findings.append(
            finding(
                "content_type_mismatch",
                "warn",
                "Content-Type 이 %r 이다 — text/plain 을 기대한다" % res.content_type,
            )
        )
    fields = set()
    for raw in decode_body(res).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        fields.add(line.split(":", 1)[0].strip().lower())
    if "contact" not in fields:
        findings.append(
            finding("missing_contact", "warn", "RFC 9116 필수 필드 Contact 가 없다")
        )
    if "expires" not in fields:
        findings.append(
            finding("missing_expires", "warn", "RFC 9116 필수 필드 Expires 가 없다")
        )
    return with_pass(findings, "HTTP 200 %s, Contact·Expires 확인" % res.content_type)


# ---------------------------------------------------------------------------
# 없는 경로 프로브 (필수: 진짜 404)
# ---------------------------------------------------------------------------


def analyze_probe(res: HttpResult) -> List[Dict[str, str]]:
    if res.error:
        return [finding("request_error", "fail", "요청 실패: " + res.error)]
    if is_edge_blocked(res):
        return [
            finding(
                "edge_blocked",
                "fail",
                "HTTP %s — 엣지/방화벽이 없는 경로 요청을 차단해 진짜 404 여부를 확인하지 못했다" % res.status,
                EDGE_HINT,
            )
        ]
    if res.status in (404, 410):
        return [finding("status_404", "pass", "HTTP %s — 없는 경로에 진짜 404 를 반환한다" % res.status)]
    if res.status == 200:
        if is_html_result(res):
            return [
                finding(
                    "spa_html_fallback",
                    "fail",
                    "없는 경로인데 200 HTML 을 반환한다 (SPA index.html fallback)",
                    SPA_HINT,
                )
            ]
        return [
            finding(
                "soft_200",
                "fail",
                "없는 경로인데 200 (%s) 을 반환한다 — 404 를 기대한다" % (res.content_type or "Content-Type 없음"),
                SPA_HINT,
            )
        ]
    if res.status is not None and 200 <= res.status < 300:
        return [
            finding(
                "soft_200",
                "fail",
                "없는 경로인데 HTTP %s 를 반환한다 — 404 를 기대한다" % res.status,
                SPA_HINT,
            )
        ]
    hint = None
    if res.status in (401, 403, 429, 503):
        hint = "봇 차단(Bot Fight Mode·WAF 등) 또는 인증 요구일 수 있다. 엣지 설정을 확인하세요."
    return [
        finding(
            "unexpected_status",
            "fail",
            "없는 경로에 HTTP %s 를 반환한다 — 404 를 기대한다" % res.status,
            hint,
        )
    ]


ANALYZERS: Dict[str, Callable[[HttpResult], List[Dict[str, str]]]] = {
    "robots": analyze_robots,
    "llms": analyze_llms,
    "sitemap": analyze_sitemap,
    "security": analyze_security_txt,
    "probe": analyze_probe,
}


# ---------------------------------------------------------------------------
# 보고서
# ---------------------------------------------------------------------------


def build_report(
    base_url: str,
    timeout: float = DEFAULT_TIMEOUT,
    user_agent: str = DEFAULT_USER_AGENT,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> Dict[str, object]:
    base = base_url.rstrip("/")
    checks: List[Dict[str, object]] = []
    for check_id, path, requirement, kind in CHECK_TARGETS:
        res = fetch(base, path, timeout=timeout, user_agent=user_agent, opener=opener)
        findings = ANALYZERS[kind](res)
        if res.error is None and res.final_url and res.final_url != res.url:
            findings.append(
                finding(
                    "redirected",
                    "warn",
                    "요청이 리디렉션됐다: %s → %s (최종 HTTP %s)" % (res.url, res.final_url, res.status),
                )
            )
        status = "pass"
        for item in findings:
            if SEVERITY_RANK[item["severity"]] > SEVERITY_RANK[status]:
                status = item["severity"]
        checks.append(
            {
                "id": check_id,
                "path": path,
                "requirement": requirement,
                "status": status,
                "http_status": res.status,
                "content_type": res.content_type,
                "final_url": res.final_url,
                "findings": findings,
            }
        )

    check_counts = {"total": len(checks), "pass": 0, "warn": 0, "fail": 0}
    finding_counts = {"fail": 0, "warn": 0, "pass": 0}
    for check in checks:
        check_counts[str(check["status"])] += 1
        for item in check["findings"]:  # type: ignore[union-attr]
            finding_counts[item["severity"]] += 1
    ok = finding_counts["fail"] == 0
    return {
        "base_url": base,
        "user_agent": user_agent,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "counts": {"checks": check_counts, "findings": finding_counts},
        "checks": checks,
    }


STATUS_KO = {"pass": "통과", "warn": "경고", "fail": "실패"}
REQUIREMENT_KO = {"required": "필수", "recommended": "권장"}


def _md_cell(value: str) -> str:
    return str(value).replace("|", "\\|")


def format_markdown(report: Dict[str, object]) -> str:
    counts = report["counts"]  # type: ignore[index]
    check_counts = counts["checks"]  # type: ignore[index]
    finding_counts = counts["findings"]  # type: ignore[index]

    lines: List[str] = []
    lines.append("# 웹 배포 컨벤션 점검 결과")
    lines.append("")
    lines.append("- 대상: `%s`" % report["base_url"])
    lines.append("- 점검 시각(UTC): %s" % report["checked_at"])
    if report["ok"]:
        lines.append("- 결과: 통과 (필수 실패 0, 경고 %s)" % finding_counts["warn"])
    else:
        lines.append("- 결과: 실패 (필수 실패 %s, 경고 %s)" % (finding_counts["fail"], finding_counts["warn"]))
    lines.append("")
    lines.append("| 구분 | 경로 | 필요 | HTTP | Content-Type | 상태 |")
    lines.append("| --- | --- | --- | ---: | --- | --- |")
    for check in report["checks"]:  # type: ignore[union-attr]
        http_status = "-" if check["http_status"] is None else str(check["http_status"])
        content_type = check["content_type"] or "-"
        lines.append(
            "| `%s` | `%s` | %s | %s | %s | %s |"
            % (
                check["id"],
                check["path"],
                REQUIREMENT_KO[str(check["requirement"])],
                http_status,
                _md_cell(content_type),
                STATUS_KO[str(check["status"])],
            )
        )
    lines.append("")

    problems = [
        (check, item)
        for check in report["checks"]  # type: ignore[union-attr]
        for item in check["findings"]
        if item["severity"] in ("warn", "fail")
    ]
    if not problems:
        lines.append("문제 항목 없음.")
        lines.append("")
    else:
        lines.append("## 문제 항목")
        lines.append("")
        for severity, label in (("fail", "실패"), ("warn", "경고")):
            group = [(check, item) for check, item in problems if item["severity"] == severity]
            if not group:
                continue
            lines.append("### %s" % label)
            lines.append("")
            for check, item in group:
                lines.append(
                    "- `%s` `%s` — `%s`: %s" % (check["id"], check["path"], item["code"], item["message"])
                )
                if item.get("hint"):
                    lines.append("  - 힌트: %s" % item["hint"])
            lines.append("")

    lines.append(
        "점검 %s개 · 상태(통과 %s, 경고 %s, 실패 %s) · 발견(실패 %s, 경고 %s, 통과 %s)"
        % (
            check_counts["total"],
            check_counts["pass"],
            check_counts["warn"],
            check_counts["fail"],
            finding_counts["fail"],
            finding_counts["warn"],
            finding_counts["pass"],
        )
    )
    return "\n".join(lines) + "\n"


def format_json(report: Dict[str, object]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)


def validate_base_url(value: str) -> str:
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise argparse.ArgumentTypeError(
            "--base-url 은 http:// 또는 https:// 로 시작하는 절대 URL 이어야 한다: %r" % value
        )
    return value.rstrip("/")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="웹 배포 컨벤션(robots.txt, llms.txt, sitemap.xml, security.txt, SPA 404 예외)을 점검한다."
    )
    parser.add_argument(
        "--base-url",
        required=True,
        type=validate_base_url,
        help="점검 대상 사이트의 기본 URL (예: https://example.com)",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="출력 형식 (기본 markdown)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="요청 타임아웃 초 (기본 %s)" % DEFAULT_TIMEOUT,
    )
    parser.add_argument(
        "--user-agent",
        default=DEFAULT_USER_AGENT,
        help="요청에 보낼 User-Agent. 기본값은 라이브러리 기본 UA 가 아닌 명시적 UA 다(CF 1010 방지).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout 은 0 보다 커야 한다")
    report = build_report(args.base_url, timeout=args.timeout, user_agent=args.user_agent)
    if args.format == "json":
        sys.stdout.write(format_json(report) + "\n")
    else:
        sys.stdout.write(format_markdown(report))
    return int(report["exit_code"])


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    sys.exit(main())
