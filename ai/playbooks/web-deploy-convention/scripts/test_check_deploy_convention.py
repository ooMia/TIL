#!/usr/bin/env python3
"""check_deploy_convention.py 단위 테스트 (표준 라이브러리 unittest + 로컬 mock HTTP 서버).

실행:
  python3 test_check_deploy_convention.py -v
  python3 -m unittest -v test_check_deploy_convention
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import check_deploy_convention as checker  # noqa: E402

INDEX_HTML = (
    '<!DOCTYPE html><html><head><title>App</title></head>'
    '<body><div id="root"></div></body></html>'
)
CF_CHALLENGE_HTML = (
    "<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
    "<body>Attention Required! | Cloudflare</body></html>"
)
NOT_FOUND_HTML = (
    "<!DOCTYPE html><html><head><title>404 Not Found</title></head>"
    "<body>404</body></html>"
)

GOOD_ROBOTS = """# example robots.txt
User-agent: *
Allow: /
Disallow: /admin
Sitemap: https://example.com/sitemap.xml
"""

GOOD_LLMS = """# Example Service

> Example service documentation for agents.

Base URL: https://example.com/

## Docs

- [Quick start](docs/quick-start.md): 설치와 첫 요청
- [API](docs/api.md): API 레퍼런스
"""

GOOD_SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/</loc></url>
  <url><loc>https://example.com/docs/</loc></url>
</urlset>
"""

GOOD_SECURITY = """Contact: mailto:security@example.com
Expires: 2027-12-31T00:00:00Z
Preferred-Languages: ko, en
"""

# 2026-12-22 Cloudflare 관리형 robots.txt 예시와 같은 형태
CF_ROBOTS = """# BEGIN Cloudflare Managed content

User-Agent: *
Content-Signal: search=yes, ai-train=no, use=reference
Allow: /

User-agent: Amazonbot
Disallow: /

User-agent: Applebot-Extended
Disallow: /

User-agent: CCBot
Disallow: /

User-agent: ClaudeBot
Disallow: /

User-agent: Google-Extended
Disallow: /

User-agent: GPTBot
Disallow: /

# END Cloudflare Managed Content

User-agent: *
Disallow: /private
"""


def standard_routes():
    return {
        "/robots.txt": (200, {"Content-Type": "text/plain; charset=utf-8"}, GOOD_ROBOTS),
        "/llms.txt": (200, {"Content-Type": "text/plain; charset=utf-8"}, GOOD_LLMS),
        "/sitemap.xml": (200, {"Content-Type": "application/xml; charset=utf-8"}, GOOD_SITEMAP),
        "/.well-known/security.txt": (200, {"Content-Type": "text/plain; charset=utf-8"}, GOOD_SECURITY),
    }


class MockServer:
    """routes: path -> (status, headers, body). '*' 는 경로별 항목이 없을 때 쓰는 catch-all.
    routes 에 없는 경로는 HTML 404 페이지(일반적인 서버의 404 오류 페이지)를 돌려준다."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # 테스트 출력 정리
                return

            def do_GET(self):
                outer.requests.append((self.path, dict(self.headers.items())))
                spec = outer.routes.get(self.path)
                if spec is None:
                    spec = outer.routes.get("*")
                if spec is None:
                    spec = (
                        404,
                        {"Content-Type": "text/html; charset=utf-8"},
                        NOT_FOUND_HTML,
                    )
                status, headers, body = spec
                if isinstance(body, str):
                    body = body.encode("utf-8")
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()
        self.base_url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


def check_by_id(report, check_id):
    for check in report["checks"]:
        if check["id"] == check_id:
            return check
    raise AssertionError("check 가 없다: %s" % check_id)


def codes(check):
    return [item["code"] for item in check["findings"]]


def header_value(headers, name):
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None


class DeployConventionTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in ("NO_PROXY", "no_proxy")}
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        os.environ["no_proxy"] = "127.0.0.1,localhost"
        self._servers = []
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        for server in self._servers:
            server.close()
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def start(self, routes):
        server = MockServer(routes)
        self._servers.append(server)
        return server

    def build(self, routes, user_agent=checker.DEFAULT_USER_AGENT):
        server = self.start(routes)
        report = checker.build_report(server.base_url, user_agent=user_agent, opener=self.opener)
        return server, report

    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checker.main(args)
        return code, out.getvalue(), err.getvalue()

    # --- 정상 ---

    def test_healthy_site_passes(self):
        _, report = self.build(standard_routes())
        self.assertTrue(report["ok"])
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["counts"]["checks"], {"total": 6, "pass": 6, "warn": 0, "fail": 0})
        self.assertEqual(report["counts"]["findings"]["fail"], 0)
        self.assertEqual(report["counts"]["findings"]["warn"], 0)
        for check in report["checks"]:
            self.assertEqual(check["status"], "pass", check)

    def test_check_targets_shape(self):
        _, report = self.build(standard_routes())
        got = [(c["id"], c["path"], c["requirement"]) for c in report["checks"]]
        self.assertEqual(
            got,
            [
                ("robots_txt", "/robots.txt", "required"),
                ("llms_txt", "/llms.txt", "required"),
                ("probe_well_known", "/.well-known/nonexistent-check.txt", "required"),
                ("probe_sitemap", "/nonexistent-sitemap-check.xml", "required"),
                ("sitemap_xml", "/sitemap.xml", "recommended"),
                ("security_txt", "/.well-known/security.txt", "recommended"),
            ],
        )

    def test_404_html_page_is_not_spa_fallback(self):
        """일반적인 HTML 404 오류 페이지는 fallback 오탐이 아니다."""
        _, report = self.build(standard_routes())
        for probe_id in ("probe_well_known", "probe_sitemap"):
            check = check_by_id(report, probe_id)
            self.assertEqual(check["status"], "pass")
            self.assertEqual(check["http_status"], 404)
            self.assertIn("status_404", codes(check))
            self.assertNotIn("spa_html_fallback", codes(check))

    def test_missing_recommended_warns_but_passes(self):
        """누락 404 정상 판정: 필수 파일은 있고 권장 파일만 없으면 경고만 남기고 통과한다."""
        routes = standard_routes()
        del routes["/sitemap.xml"]
        del routes["/.well-known/security.txt"]
        _, report = self.build(routes)
        self.assertTrue(report["ok"])
        self.assertEqual(report["exit_code"], 0)
        sitemap = check_by_id(report, "sitemap_xml")
        self.assertEqual(sitemap["status"], "warn")
        self.assertIn("missing_recommended", codes(sitemap))
        security = check_by_id(report, "security_txt")
        self.assertEqual(security["status"], "warn")
        self.assertIn("missing_recommended", codes(security))

    def test_missing_required_files_fail(self):
        _, report = self.build({})
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 1)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "fail")
        self.assertIn("missing_required", codes(robots))
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "fail")
        self.assertIn("missing_required", codes(llms))
        # 없는 프로브 경로는 404 이므로 통과
        self.assertEqual(check_by_id(report, "probe_well_known")["status"], "pass")
        self.assertEqual(check_by_id(report, "probe_sitemap")["status"], "pass")

    # --- robots.txt ---

    def test_cloudflare_style_ai_bot_block_warns(self):
        routes = standard_routes()
        routes["/robots.txt"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, CF_ROBOTS)
        _, report = self.build(routes)
        self.assertTrue(report["ok"])  # 경고는 필수 실패가 아니다
        self.assertEqual(report["exit_code"], 0)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "warn")
        got = codes(robots)
        self.assertIn("ai_bot_disallowed", got)
        self.assertIn("cloudflare_managed_robots", got)
        self.assertNotIn("all_bots_disallowed", got)
        message = next(i["message"] for i in robots["findings"] if i["code"] == "ai_bot_disallowed")
        for bot in ("ClaudeBot", "GPTBot", "Google-Extended", "CCBot"):
            self.assertIn(bot, message)
        self.assertAlmostEqual(report["counts"]["findings"]["fail"], 0)

    def test_all_bots_disallowed_warns_and_specific_allow_is_respected(self):
        routes = standard_routes()
        routes["/robots.txt"] = (
            200,
            {"Content-Type": "text/plain"},
            "User-agent: *\nDisallow: /\n\nUser-agent: GPTBot\nAllow: /\n",
        )
        _, report = self.build(routes)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "warn")
        self.assertIn("all_bots_disallowed", codes(robots))
        # GPTBot 은 별도 그룹에서 Allow: / 이므로 차단 목록에 없어야 한다
        self.assertNotIn("ai_bot_disallowed", codes(robots))

    def test_allow_overrides_disallow_in_same_group(self):
        routes = standard_routes()
        routes["/robots.txt"] = (
            200,
            {"Content-Type": "text/plain"},
            "User-agent: ClaudeBot\nDisallow: /\nAllow: /\n",
        )
        _, report = self.build(routes)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "pass")
        self.assertIn("ok", codes(robots))

    def test_robots_bom_is_ignored(self):
        for body, code in (
            ("User-agent: GPTBot\nDisallow: /\n", "ai_bot_disallowed"),
            ("User-agent: *\nDisallow: /\n", "all_bots_disallowed"),
        ):
            with self.subTest(code=code):
                routes = standard_routes()
                routes["/robots.txt"] = (
                    200,
                    {"Content-Type": "text/plain; charset=utf-8"},
                    ("\ufeff" + body).encode("utf-8"),
                )
                _, report = self.build(routes)
                robots = check_by_id(report, "robots_txt")
                self.assertIn(code, codes(robots))

    def test_robots_over_body_limit_warns_prefix_only(self):
        routes = standard_routes()
        routes["/robots.txt"] = (
            200,
            {"Content-Type": "text/plain; charset=utf-8"},
            b"#" * (checker.MAX_BODY_BYTES + 10) + b"\nUser-agent: GPTBot\nDisallow: /\n",
        )
        _, report = self.build(routes)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "warn", robots)
        self.assertIn("body_prefix_only", codes(robots))

    def test_robots_crlf_comments_and_multiple_user_agents(self):
        text = "User-agent: GPTBot\r\nUser-agent: ClaudeBot\r\nDisallow: /  # training\r\n"
        findings = checker.analyze_robots_text(text)
        by_code = {item["code"]: item for item in findings}
        self.assertIn("ai_bot_disallowed", by_code)
        self.assertIn("GPTBot", by_code["ai_bot_disallowed"]["message"])
        self.assertIn("ClaudeBot", by_code["ai_bot_disallowed"]["message"])

    def test_robots_blank_and_comment_lines_do_not_split_group(self):
        for text in (
            "User-agent: GPTBot\n# note\nDisallow: /\n",
            "User-agent: GPTBot\n\nDisallow: /\n",
            "User-agent: GPTBot\n\n\nDisallow: /\n\n",
        ):
            with self.subTest(text=text):
                codes = [item["code"] for item in checker.analyze_robots_text(text)]
                self.assertIn("ai_bot_disallowed", codes)

    def test_longest_root_rule_wins(self):
        blocked = [
            item["code"]
            for item in checker.analyze_robots_text(
                "User-agent: GPTBot\nDisallow: /*\nAllow: /\n"
            )
        ]
        self.assertIn("ai_bot_disallowed", blocked)
        allowed = [
            item["code"]
            for item in checker.analyze_robots_text(
                "User-agent: GPTBot\nDisallow: /\nAllow: /*\n"
            )
        ]
        self.assertNotIn("ai_bot_disallowed", allowed)

    def test_robots_wrong_content_type_fails(self):
        routes = standard_routes()
        routes["/robots.txt"] = (200, {"Content-Type": "application/octet-stream"}, GOOD_ROBOTS)
        _, report = self.build(routes)
        self.assertEqual(report["exit_code"], 1)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "fail")
        self.assertIn("content_type_mismatch", codes(robots))

    # --- llms.txt ---

    def test_llms_content_type_errors(self):
        cases = [
            ("application/octet-stream", "fail", "content_type_mismatch"),
            ("text/plain", "fail", "charset_missing"),
            ("text/plain; charset=iso-8859-1", "fail", "charset_mismatch"),
            ("text/plain; charset=UTF-8", "pass", "ok"),
        ]
        for content_type, want_status, want_code in cases:
            with self.subTest(content_type=content_type):
                routes = standard_routes()
                routes["/llms.txt"] = (200, {"Content-Type": content_type}, GOOD_LLMS)
                _, report = self.build(routes)
                llms = check_by_id(report, "llms_txt")
                self.assertEqual(llms["status"], want_status, llms)
                self.assertIn(want_code, codes(llms))
                self.assertEqual(report["exit_code"], 0 if want_status == "pass" else 1)

    def test_llms_bom_ok_and_missing_title_warns(self):
        routes = standard_routes()
        routes["/llms.txt"] = (
            200,
            {"Content-Type": "text/plain; charset=utf-8"},
            b"\xef\xbb\xbf# Example Service\n\n> Summary\n",
        )
        _, report = self.build(routes)
        self.assertEqual(check_by_id(report, "llms_txt")["status"], "pass")

        routes = standard_routes()
        routes["/llms.txt"] = (
            200,
            {"Content-Type": "text/plain; charset=utf-8"},
            "#NoSpaceHeading\n\n- [Home](https://example.com/)\n",
        )
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "warn")
        self.assertIn("missing_title", codes(llms))
        self.assertTrue(report["ok"])

    def test_llms_empty_body_fails(self):
        routes = standard_routes()
        routes["/llms.txt"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, "   \n")
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "fail")
        self.assertIn("empty_body", codes(llms))
        self.assertEqual(report["exit_code"], 1)

    def test_llms_utf8_body_is_validated(self):
        # 정상 한글 본문은 통과한다.
        routes = standard_routes()
        routes["/llms.txt"] = (
            200,
            {"Content-Type": "text/plain; charset=utf-8"},
            (GOOD_LLMS + "\n- 한글 설명\n").encode("utf-8"),
        )
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "pass", llms)

        # 헤더가 UTF-8 이어도 본문 바이트가 잘못됐으면 실패한다.
        routes = standard_routes()
        routes["/llms.txt"] = (
            200,
            {"Content-Type": "text/plain; charset=utf-8"},
            b"# Example Service\n\n\xff\xfe not utf-8\n",
        )
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "fail")
        self.assertIn("invalid_utf8_body", codes(llms))
        self.assertEqual(report["exit_code"], 1)

    def test_llms_truncated_body_warns_prefix_only(self):
        # MAX_BODY_BYTES 경계에서 문자 중간이 잘리는 경우는 앞부분만 확인했다고 경고한다.
        prefix = b"# Example Service\n\n"
        body = prefix + b"a" * (checker.MAX_BODY_BYTES - len(prefix) - 1) + "가".encode("utf-8")
        routes = standard_routes()
        routes["/llms.txt"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, body)
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "warn", llms)
        self.assertIn("body_prefix_only", codes(llms))
        self.assertNotIn("invalid_utf8_body", codes(llms))
        self.assertTrue(report["ok"])

    def test_llms_exact_limit_body_is_not_marked_truncated(self):
        prefix = b"# Example Service\n\n"
        exact = prefix + b"a" * (checker.MAX_BODY_BYTES - len(prefix))
        routes = standard_routes()
        routes["/llms.txt"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, exact)
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "pass", llms)
        self.assertNotIn("body_prefix_only", codes(llms))

        over = exact + b"a"
        routes["/llms.txt"] = (200, {"Content-Type": "text/plain; charset=utf-8"}, over)
        _, report = self.build(routes)
        llms = check_by_id(report, "llms_txt")
        self.assertEqual(llms["status"], "warn", llms)
        self.assertIn("body_prefix_only", codes(llms))

    # --- SPA HTML fallback ---

    def test_spa_html_fallback_detected_everywhere(self):
        html = {"Content-Type": "text/html; charset=utf-8"}
        routes = {
            "/robots.txt": (200, html, INDEX_HTML),
            "/llms.txt": (200, html, INDEX_HTML),
            "/.well-known/nonexistent-check.txt": (200, html, INDEX_HTML),
            "/nonexistent-sitemap-check.xml": (200, html, INDEX_HTML),
            "/sitemap.xml": (200, html, INDEX_HTML),
            "/.well-known/security.txt": (200, html, INDEX_HTML),
        }
        _, report = self.build(routes)
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 1)
        for check in report["checks"]:
            self.assertEqual(check["status"], "fail", check)
            self.assertIn("spa_html_fallback", codes(check), check)

    def test_html_body_with_text_plain_content_type_is_sniffed(self):
        routes = standard_routes()
        routes["/robots.txt"] = (200, {"Content-Type": "text/plain"}, INDEX_HTML)
        _, report = self.build(routes)
        robots = check_by_id(report, "robots_txt")
        self.assertEqual(robots["status"], "fail")
        self.assertIn("spa_html_fallback", codes(robots))
        self.assertEqual(report["exit_code"], 1)

    def test_probe_soft_200_fails(self):
        routes = standard_routes()
        routes["/.well-known/nonexistent-check.txt"] = (200, {"Content-Type": "text/plain"}, "not found")
        routes["/nonexistent-sitemap-check.xml"] = (204, {}, b"")
        _, report = self.build(routes)
        for probe_id in ("probe_well_known", "probe_sitemap"):
            probe = check_by_id(report, probe_id)
            self.assertEqual(probe["status"], "fail", probe)
            self.assertIn("soft_200", codes(probe))
        self.assertEqual(report["exit_code"], 1)

    def test_probe_redirect_to_spa_fallback_is_detected(self):
        routes = standard_routes()
        routes["/.well-known/nonexistent-check.txt"] = (
            302,
            {"Location": "/index.html", "Content-Type": "text/html"},
            b"",
        )
        routes["/index.html"] = (200, {"Content-Type": "text/html; charset=utf-8"}, INDEX_HTML)
        _, report = self.build(routes)
        probe = check_by_id(report, "probe_well_known")
        self.assertEqual(probe["status"], "fail")
        self.assertTrue(probe["final_url"].endswith("/index.html"))
        self.assertIn("spa_html_fallback", codes(probe))
        self.assertIn("redirected", codes(probe))
        # 다른 경로는 정상
        self.assertEqual(check_by_id(report, "probe_sitemap")["status"], "pass")
        self.assertEqual(report["exit_code"], 1)

    # --- 엣지 차단 ---

    def test_edge_block_detected_on_all_paths(self):
        routes = {
            "*": (
                403,
                {
                    "Server": "cloudflare",
                    "CF-Ray": "test-ray",
                    "Content-Type": "text/html; charset=utf-8",
                },
                CF_CHALLENGE_HTML,
            )
        }
        _, report = self.build(routes)
        self.assertEqual(report["exit_code"], 1)
        for check_id in ("robots_txt", "llms_txt", "probe_well_known", "probe_sitemap"):
            check = check_by_id(report, check_id)
            self.assertEqual(check["status"], "fail", check)
            self.assertIn("edge_blocked", codes(check))
        for check_id in ("sitemap_xml", "security_txt"):
            check = check_by_id(report, check_id)
            self.assertEqual(check["status"], "warn", check)
            self.assertIn("edge_blocked", codes(check))

    def test_is_edge_blocked_units(self):
        challenge = checker.HttpResult(
            path="/robots.txt",
            url="https://example.com/robots.txt",
            status=403,
            headers={"server": "cloudflare", "cf-mitigated": "challenge"},
            body=b"blocked",
        )
        self.assertTrue(checker.is_edge_blocked(challenge))

        plain_403 = checker.HttpResult(
            path="/robots.txt",
            url="https://example.com/robots.txt",
            status=403,
            headers={"content-type": "text/plain"},
            body=b"forbidden",
        )
        self.assertFalse(checker.is_edge_blocked(plain_403))

        ok_200 = checker.HttpResult(
            path="/robots.txt",
            url="https://example.com/robots.txt",
            status=200,
            headers={"server": "cloudflare"},
            body=b"User-agent: *\nAllow: /\n",
        )
        self.assertFalse(checker.is_edge_blocked(ok_200))

    # --- 권장 파일 경고 ---

    def test_sitemap_warnings(self):
        with self.subTest(case="wrong content-type"):
            routes = standard_routes()
            routes["/sitemap.xml"] = (200, {"Content-Type": "text/plain"}, GOOD_SITEMAP)
            _, report = self.build(routes)
            sitemap = check_by_id(report, "sitemap_xml")
            self.assertEqual(sitemap["status"], "warn")
            self.assertIn("content_type_mismatch", codes(sitemap))
            self.assertTrue(report["ok"])
        with self.subTest(case="invalid body"):
            routes = standard_routes()
            routes["/sitemap.xml"] = (200, {"Content-Type": "application/xml"}, "not a sitemap")
            _, report = self.build(routes)
            sitemap = check_by_id(report, "sitemap_xml")
            self.assertEqual(sitemap["status"], "warn")
            self.assertIn("invalid_sitemap_body", codes(sitemap))
            self.assertTrue(report["ok"])

    def test_security_txt_warnings(self):
        with self.subTest(case="missing expires"):
            routes = standard_routes()
            routes["/.well-known/security.txt"] = (
                200,
                {"Content-Type": "text/plain"},
                "Contact: mailto:security@example.com\n",
            )
            _, report = self.build(routes)
            security = check_by_id(report, "security_txt")
            self.assertEqual(security["status"], "warn")
            self.assertIn("missing_expires", codes(security))
            self.assertNotIn("missing_contact", codes(security))
            self.assertTrue(report["ok"])
        with self.subTest(case="missing contact and expires"):
            routes = standard_routes()
            routes["/.well-known/security.txt"] = (
                200,
                {"Content-Type": "text/plain"},
                "# only comments\n\n",
            )
            _, report = self.build(routes)
            security = check_by_id(report, "security_txt")
            self.assertEqual(security["status"], "warn")
            self.assertIn("missing_contact", codes(security))
            self.assertIn("missing_expires", codes(security))

    # --- User-Agent ---

    def test_explicit_user_agent_is_sent(self):
        custom = "my-checker/2.0 (+https://example.com/checker)"
        server, report = self.build(standard_routes(), user_agent=custom)
        self.assertTrue(report["ok"])
        self.assertEqual(len(server.requests), 6)
        for path, headers in server.requests:
            sent = header_value(headers, "User-Agent")
            self.assertEqual(sent, custom, path)
            self.assertNotIn("python-urllib", (sent or "").lower(), path)
        # 기본 UA 도 라이브러리 기본값이 아닌 명시적 UA 다
        self.assertNotIn("python-urllib", checker.DEFAULT_USER_AGENT.lower())
        self.assertIn("web-deploy-convention-check", checker.DEFAULT_USER_AGENT)

    # --- CLI ---

    def test_cli_markdown_and_exit_code(self):
        server = self.start(standard_routes())
        code, out, _ = self.run_cli(["--base-url", server.base_url])
        self.assertEqual(code, 0)
        self.assertIn("결과: 통과", out)
        self.assertIn("| `robots_txt` | `/robots.txt` | 필수 | 200 |", out)
        self.assertIn("`probe_well_known`", out)
        self.assertIn("문제 항목 없음", out)

        failing = self.start({"*": (200, {"Content-Type": "text/html"}, INDEX_HTML)})
        code, out, _ = self.run_cli(["--base-url", failing.base_url])
        self.assertEqual(code, 1)
        self.assertIn("결과: 실패", out)
        self.assertIn("spa_html_fallback", out)
        self.assertIn("### 실패", out)

    def test_cli_json_output_and_custom_user_agent(self):
        custom = "ci-checker/1.0"
        server = self.start(standard_routes())
        code, out, _ = self.run_cli(
            ["--base-url", server.base_url, "--format", "json", "--user-agent", custom]
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["base_url"], server.base_url)
        self.assertEqual(report["user_agent"], custom)
        self.assertTrue(report["ok"])
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(len(report["checks"]), 6)
        self.assertEqual(report["counts"]["checks"]["total"], 6)
        self.assertEqual(report["counts"]["findings"]["fail"], 0)
        for _, headers in server.requests:
            self.assertEqual(header_value(headers, "User-Agent"), custom)

    def test_cli_rejects_invalid_base_url(self):
        for argv in (["--base-url", "ftp://example.com"], ["--base-url", "example.com"], []):
            with self.subTest(argv=argv):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        checker.main(argv)
                self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
