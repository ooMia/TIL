# -*- coding: utf-8 -*-
"""T4 오프라인 가드(감사 훅·프록시 고정·PATH shim) 자체 시험.

이 파일이 통과해야 "비-loopback 네트워크 호출 0건" 판정을 신뢰할 수 있다.
"""
from __future__ import annotations

import ipaddress
import re
import unittest
from pathlib import Path

from harness import (
    CONTRACTS_DIR,
    GUARD_DIR,
    NO_PROXY_VALUE,
    CLOSED_PORT_PROXY,
    ContractTestCase,
    LoopbackServer,
    http_request,
)

# 정적 스캔에서 허용하는 호스트(loopback + 문서용 예약 도메인 + 테스트 fixture 전용 문자열).
# github.com 은 fde-experience-sync fixture 의 discussion URL 문자열일 뿐 실제로 호출하지 않는다
# (감사 훅·프록시 고정이 런타임에 호출을 막는다).
ALLOWED_HOSTS = {
    "127.0.0.1",
    "localhost",
    "example.com",
    "www.example.com",
    "example.org",
    "example.invalid",
    "github.com",
    # sitemap XML 네임스페이스 문자열(요청 대상 아님)
    "www.sitemaps.org",
}

URL_HOST_RE = re.compile(r"https?://([A-Za-z0-9_.\-]+)")

# RFC 5737 문서·테스트용 주소 대역(TEST-NET). 실제 인터넷으로 라우팅되지 않는다.
_DOC_NETS = tuple(
    ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")
)


def _host_allowed(host: str) -> bool:
    if host in ALLOWED_HOSTS:
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_loopback or any(addr in net for net in _DOC_NETS)


class OfflineGuardTests(ContractTestCase, unittest.TestCase):
    sandbox_name = "guard"

    def test_audit_hook_blocks_non_loopback_connect(self):
        box = self.make_sandbox()
        proc = box.py_c(
            "import socket\n"
            "s = socket.socket()\n"
            "s.settimeout(2)\n"
            "try:\n"
            "    s.connect(('192.0.2.1', 80))\n"
            "except Exception as exc:\n"
            "    print(type(exc).__name__, exc)\n"
            "    raise SystemExit(9)\n"
        )
        self.assertEqual(proc.returncode, 9, proc.stdout + proc.stderr)
        self.assertIn("T4 offline guard", proc.stdout + proc.stderr)
        self.assertTrue(any("socket.connect 192.0.2.1" in line for line in box.egress()), box.egress())
        box.egress_log.write_text("", encoding="utf-8")  # 차단 시도는 이 테스트가 의도한 것

    def test_audit_hook_blocks_non_loopback_dns(self):
        box = self.make_sandbox()
        proc = box.py_c(
            "import socket\n"
            "try:\n"
            "    socket.getaddrinfo('example.com', 443)\n"
            "except Exception as exc:\n"
            "    print(type(exc).__name__, exc)\n"
            "    raise SystemExit(9)\n"
        )
        self.assertEqual(proc.returncode, 9, proc.stdout + proc.stderr)
        self.assertIn("non-loopback DNS blocked", proc.stdout + proc.stderr)
        self.assertTrue(any("socket.getaddrinfo example.com" in line for line in box.egress()))
        box.egress_log.write_text("", encoding="utf-8")  # 차단 시도는 이 테스트가 의도한 것

    def test_audit_hook_allows_loopback_http(self):
        box = self.make_sandbox()
        with LoopbackServer(lambda rec: (200, {"Content-Type": "text/plain"}, b"ok")) as srv:
            proc = box.run(
                [
                    __import__("sys").executable,
                    "-c",
                    "import urllib.request, sys\nprint(urllib.request.urlopen(sys.argv[1], timeout=5).read().decode())",
                    srv.base_url + "/health",
                ]
            )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")
        self.assertEqual(box.egress(), [])

    def test_proxy_env_forces_closed_loopback_and_allows_loopback(self):
        box = self.make_sandbox()
        env = box.env()
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            self.assertEqual(env[key], CLOSED_PORT_PROXY)
        self.assertEqual(env["NO_PROXY"], NO_PROXY_VALUE)
        self.assertIn("127.0.0.1", env["NO_PROXY"])
        self.assertIn("localhost", env["NO_PROXY"])

    def test_non_python_http_client_cannot_escape_via_proxy(self):
        """감사 훅이 없는 자식(PYTHONPATH 비움)도 프록시 고정 때문에 외부 HTTP 가 막힌다."""
        box = self.make_sandbox()
        env = box.env()
        env["PYTHONPATH"] = ""
        proc = box.run(
            [
                __import__("sys").executable,
                "-c",
                "import urllib.request, sys\n"
                "try:\n"
                "    urllib.request.urlopen('http://192.0.2.1/', timeout=3)\n"
                "    raise SystemExit(0)\n"
                "except Exception as exc:\n"
                "    print(type(exc).__name__, exc)\n"
                "    raise SystemExit(7)\n",
            ],
            env=env,
        )
        self.assertEqual(proc.returncode, 7, proc.stdout + proc.stderr)
        self.assertEqual(box.egress(), [])

    def test_path_shim_records_calls(self):
        box = self.make_sandbox()
        box.shim("ssh", 'printf "shim-ssh-run\\n"')
        proc = box.run(["ssh", "example-host", "echo hi"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "shim-ssh-run")
        calls = box.calls("ssh")
        self.assertEqual(len(calls), 1)
        self.assertIn("example-host", calls[0])

    def test_contract_sources_have_no_non_loopback_urls(self):
        pattern = URL_HOST_RE
        offenders = []
        files = list(CONTRACTS_DIR.glob("*.py")) + list(CONTRACTS_DIR.glob("*.sh"))
        files += list((GUARD_DIR).glob("*.py"))
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in pattern.finditer(text):
                host = match.group(1).lower()
                if not _host_allowed(host):
                    offenders.append("%s: %s" % (path.name, host))
        self.assertEqual(offenders, [], "허용 목록 밖 호스트가 계약 테스트 소스에 있다")


if __name__ == "__main__":
    unittest.main(verbosity=2)
