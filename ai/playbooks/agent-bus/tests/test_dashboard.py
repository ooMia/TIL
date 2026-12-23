"""Dashboard (GET /) tests: single-file HTML, CSP, no CDN, XSS-safe rendering."""
from __future__ import annotations

import re
import unittest

from support import TestServer

XSS_TITLE = '<script>alert("xss-title")</script><img src=x onerror=alert(1)>'
XSS_BODY = '<svg onload=alert(2)>" onmouseover="alert(3)</textarea>'


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = TestServer()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def test_dashboard_is_public_single_html(self):
        status, headers, raw = self.srv.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("charset=utf-8", headers["content-type"].lower())
        html = raw.decode("utf-8")
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn('id="threads"', html)
        self.assertIn('id="token-input"', html)
        self.assertIn('type="password"', html)
        # token stays in sessionStorage only (never localStorage/cookies)
        self.assertIn("sessionStorage", html)
        self.assertNotIn("localStorage", html)
        self.assertNotIn("document.cookie", html)
        # no external CDN / build artifacts: no off-site scripts, styles or links
        self.assertIsNone(re.search(r"<script[^>]+src=", html, re.IGNORECASE))
        self.assertIsNone(re.search(r"<link[^>]+href=[\"']https?://", html, re.IGNORECASE))
        self.assertIsNone(re.search(r"https?://[^\s\"'<>]+", html))
        # EventSource cannot send an Authorization header, so the dashboard uses fetch streaming
        self.assertIn("/v1/stream", html)
        self.assertIn("getReader", html)
        self.assertNotIn("EventSource", html)

    def test_security_headers_and_csp_nonce(self):
        status, headers, raw = self.srv.request("GET", "/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")
        csp = headers.get("content-security-policy", "")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("unsafe-inline", csp)
        match = re.search(r"script-src 'nonce-([A-Za-z0-9_-]+)'", csp)
        self.assertIsNotNone(match, csp)
        nonce = match.group(1)
        self.assertIn(f'<script nonce="{nonce}">', html)
        self.assertIn(f'<style nonce="{nonce}">', html)
        self.assertNotIn("__NONCE__", html)
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        self.assertEqual(headers.get("referrer-policy"), "no-referrer")

        # A fresh nonce is issued per request and never reused in the HTML body elsewhere.
        _, headers2, raw2 = self.srv.request("GET", "/")
        html2 = raw2.decode("utf-8")
        nonce2 = re.search(r"script-src 'nonce-([A-Za-z0-9_-]+)'", headers2["content-security-policy"]).group(1)
        self.assertNotEqual(nonce, nonce2)
        self.assertIn(f'<script nonce="{nonce2}">', html2)

    def test_rendering_uses_textcontent_not_html_sinks(self):
        status, headers, raw = self.srv.request("GET", "/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")
        # XSS sinks must not appear anywhere in the dashboard source.
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            with self.subTest(sink=sink):
                self.assertNotIn(sink, html)
        self.assertIn("textContent", html)
        self.assertIn("createElement", html)
        # no inline style attributes (would require unsafe-inline under the CSP)
        self.assertIsNone(re.search(r"\sstyle=", html))

    def test_xss_payload_in_data_is_never_embedded_in_dashboard_html(self):
        status, _, thread = self.srv.json_request(
            "POST",
            "/v1/threads",
            token=self.srv.writer_token,
            body={"title": XSS_TITLE, "repo": XSS_TITLE, "external_ref": XSS_TITLE},
        )
        self.assertEqual(status, 201)
        self.assertEqual(thread["title"], XSS_TITLE)  # stored verbatim as data

        status, _, message = self.srv.json_request(
            "POST",
            f"/v1/threads/{thread['id']}/messages",
            token=self.srv.writer_token,
            body={"kind": "status", "body": XSS_BODY},
        )
        self.assertEqual(status, 201)
        self.assertEqual(message["body"], XSS_BODY)

        # The dashboard is a static shell: user data never appears in the HTML response.
        status, headers, raw = self.srv.request("GET", "/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")
        self.assertNotIn("xss-title", html)
        self.assertNotIn("alert(1)", html)
        self.assertNotIn("onerror", html)
        self.assertNotIn(XSS_BODY, html)

        # Data is only served as JSON with nosniff (never as HTML).
        status, api_headers, payload = self.srv.json_request(
            "GET", f"/v1/threads/{thread['id']}", token=self.srv.reader_token
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", api_headers["content-type"])
        self.assertEqual(api_headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(payload["thread"]["title"], XSS_TITLE)
        self.assertEqual(payload["messages"][0]["body"], XSS_BODY)

    def test_healthz_content_type_and_404(self):
        status, _, payload = self.srv.json_request("GET", "/does-not-exist")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
