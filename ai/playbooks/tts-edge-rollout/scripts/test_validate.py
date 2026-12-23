#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_rollout_config.py 단위·재현 테스트 (Python 3 표준 라이브러리만 사용).

실행:
  cd ai/playbooks/tts-edge-rollout/scripts
  python3 test_validate.py -v
  python3 -m unittest -v test_validate

누출 스캔 테스트 입력은 소스 자체가 스캔에 걸리지 않도록 문자열을 이어 붙여 만든다.
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLAYBOOK_DIR = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import validate_rollout_config as vrc  # noqa: E402

README = PLAYBOOK_DIR / "README.md"
STAGE1_DOC = PLAYBOOK_DIR / "01-stage1-cf-named-tunnel.md"
STAGE2_DOC = PLAYBOOK_DIR / "02-stage2-workers-canary.md"
STAGE3_DOC = PLAYBOOK_DIR / "03-stage3-gcp-caddy-dnsonly.md"
SCRIPT = HERE / "validate_rollout_config.py"


def cfg_of(name: str) -> dict:
    return copy.deepcopy(vrc.EXAMPLES[name])


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


class LeakScanTests(unittest.TestCase):
    def test_allows_placeholders_and_loopback(self):
        text = "\n".join(
            [
                "host: tts.example.com",
                "token: <CF_TUNNEL_TTS_LOCAL_TOKEN>",
                "ip: <VM_PUBLIC_IP>",
                "listen: 127.0.0.1:9880",
                "bind: 0.0.0.0:9880",
                "id: 00000000-0000-0000-0000-000000000000",
                "Authorization: Bearer $TTS_BEARER_TOKEN",
                'header Authorization "Bearer {$TTS_BEARER_TOKEN}"',
                "Authorization: Bearer <TTS_BEARER_TOKEN>",
            ]
        )
        self.assertEqual(vrc.scan_text(text), [])

    def test_detects_ipv4_except_allowed(self):
        ip = ".".join(["10", "20", "30", "40"])
        findings = vrc.scan_text(f"origin {ip}")
        self.assertEqual([f["kind"] for f in findings], ["IPv4 주소"])

    def test_detects_email(self):
        email = "someone" + "@" + "corp.invalid"
        findings = vrc.scan_text(f"contact {email}")
        self.assertEqual([f["kind"] for f in findings], ["이메일 주소"])

    def test_detects_32hex_account_or_token(self):
        token = "a1b2" * 8
        findings = vrc.scan_text(f"account {token}")
        self.assertIn("32자 이상 hex(계정 ID·토큰)", [f["kind"] for f in findings])

    def test_detects_jwt_like_tunnel_token(self):
        token = "eyJ" + "A" * 24
        findings = vrc.scan_text(f"--token {token}")
        self.assertIn("Cloudflare 터널 토큰(JWT 유사)", [f["kind"] for f in findings])

    def test_detects_access_client_secret_prefix(self):
        secret = "cfast_" + "B" * 40
        findings = vrc.scan_text(f"secret {secret}")
        self.assertIn("Cloudflare Access Client Secret", [f["kind"] for f in findings])

    def test_detects_uuid_tunnel_id(self):
        tunnel_id = "-".join(["12345678", "1234", "1234", "1234", "1234567890ab"])
        findings = vrc.scan_text(f"tunnel {tunnel_id}")
        self.assertIn("UUID(터널·계정 ID)", [f["kind"] for f in findings])

    def test_detects_private_key_and_api_keys(self):
        pem = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIE...\n"
        sk = "sk" + "-" + "x" * 24
        ghp = "ghp" + "_" + "y" * 24
        kinds = [f["kind"] for f in vrc.scan_text(pem + "\n" + sk + "\n" + ghp)]
        self.assertIn("PEM 개인키", kinds)
        self.assertIn("API 키", kinds)

    def test_detects_literal_bearer_token(self):
        header = "Authorization: Bearer " + "Z" * 30
        findings = vrc.scan_text(header)
        self.assertIn("리터럴 Bearer 토큰", [f["kind"] for f in findings])

    def test_detects_real_domain(self):
        domain = "tts." + "oom" + "ia" + ".click"
        findings = vrc.scan_text(domain)
        self.assertIn("실제 도메인", [f["kind"] for f in findings])

    def test_finding_preview_is_masked(self):
        token = "eyJ" + "Q" * 30
        findings = vrc.scan_text(f"--token {token}")
        self.assertTrue(findings)
        self.assertNotIn("Q" * 10, findings[0]["preview"])

    def test_allows_pinned_github_commit_links(self):
        sha1 = "0123456789abcdef" * 2 + "01234567"
        sha256 = "0123456789abcdef" * 4
        for sha in (sha1, sha256):
            with self.subTest(length=len(sha)):
                url = f"https://github.com/example-org/example-repo/blob/{sha}/README.md"
                self.assertEqual(vrc.scan_text(url), [])
                self.assertTrue(vrc.scan_text(f"account {sha}"))

    def test_scan_path_on_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.md"
            path.write_text("host: tts.example.com\n", encoding="utf-8")
            self.assertEqual(vrc.scan_path(tmp), [])
            path.write_text("ip: " + ".".join(["192", "0", "2", "10"]) + "\n", encoding="utf-8")
            self.assertEqual(len(vrc.scan_path(tmp)), 1)

    def test_scan_path_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            vrc.scan_path(str(HERE / "no-such-file-xyz"))


class TransitionTests(unittest.TestCase):
    def test_allowed_transitions(self):
        for pair in [(1, 1), (1, 2), (2, 1), (2, 2), (2, 3), (3, 2), (3, 3)]:
            with self.subTest(pair=pair):
                self.assertEqual(vrc.validate_transition(*pair), [])

    def test_skip_forward_rejected(self):
        errors = vrc.validate_transition(1, 3)
        self.assertTrue(errors)
        self.assertIn("건너뛰기", errors[0])

    def test_skip_backward_rejected(self):
        errors = vrc.validate_transition(3, 1)
        self.assertTrue(errors)

    def test_invalid_stage_values_rejected(self):
        for pair in [(0, 1), (1, 4), ("1", 2), (True, 2)]:
            with self.subTest(pair=pair):
                self.assertTrue(vrc.validate_transition(*pair))

    def test_previous_stage_checked_in_config(self):
        cfg = cfg_of("stage3")
        cfg["previous_stage"] = 1
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("건너뛰기" in e for e in errors))


class Stage1ConfigTests(unittest.TestCase):
    def test_example_valid(self):
        errors, warnings = vrc.validate_config(cfg_of("stage1"))
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_invalid_stage_rejected(self):
        cfg = cfg_of("stage1")
        cfg["stage"] = 4
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("stage" in e for e in errors))

    def test_hostname_must_be_dns_name(self):
        cfg = cfg_of("stage1")
        cfg["hostname"] = "https://tts.example.com/path"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("hostname" in e for e in errors))

    def test_real_domain_hostname_rejected(self):
        cfg = cfg_of("stage1")
        cfg["hostname"] = "tts." + "oom" + "ia" + ".click"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("플레이스홀더" in e for e in errors))

    def test_auth_required(self):
        cfg = cfg_of("stage1")
        cfg["origin"]["auth_enabled"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("auth_enabled" in e for e in errors))

    def test_auth_mode_must_be_known(self):
        cfg = cfg_of("stage1")
        cfg["origin"]["auth_mode"] = "none"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("auth_mode" in e for e in errors))

    def test_raw_api_exposure_rejected(self):
        cfg = cfg_of("stage1")
        cfg["origin"]["expose_raw_api"] = True
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("expose_raw_api" in e for e in errors))

    def test_missing_expose_raw_api_rejected(self):
        cfg = cfg_of("stage1")
        del cfg["origin"]["expose_raw_api"]
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("expose_raw_api" in e for e in errors))

    def test_synthesis_at_or_over_125s_rejected_without_async(self):
        cfg = cfg_of("stage1")
        cfg["synthesis"]["expected_seconds"] = 125
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("125" in e and "524" in e for e in errors))

    def test_synthesis_over_125s_allowed_with_origin_async_jobs(self):
        cfg = cfg_of("stage1")
        cfg["synthesis"]["expected_seconds"] = 180
        cfg["origin"]["async_jobs_enabled"] = True
        errors, warnings = vrc.validate_config(cfg)
        self.assertEqual(errors, [])
        self.assertTrue(any("비동기" in w for w in warnings))

    def test_synthesis_between_100_and_125_warns_only(self):
        cfg = cfg_of("stage1")
        cfg["synthesis"]["expected_seconds"] = 110
        errors, warnings = vrc.validate_config(cfg)
        self.assertEqual(errors, [])
        self.assertTrue(any("여유" in w for w in warnings))

    def test_proxy_read_timeout_over_125_rejected(self):
        cfg = cfg_of("stage1")
        cfg["cloudflare"]["proxy_read_timeout_seconds"] = 200
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("Proxy Read Timeout" in e for e in errors))

    def test_proxy_write_timeout_over_30_rejected(self):
        cfg = cfg_of("stage1")
        cfg["cloudflare"]["proxy_write_timeout_seconds"] = 60
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("Proxy Write Timeout" in e for e in errors))

    def test_workers_enabled_in_stage1_rejected(self):
        cfg = cfg_of("stage1")
        cfg["workers"] = {"enabled": True}
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("stage=2" in e for e in errors))

    def test_gcp_enabled_in_stage1_rejected(self):
        cfg = cfg_of("stage1")
        cfg["gcp"] = {"enabled": True}
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("stage=3" in e for e in errors))

    def test_does_not_mutate_input(self):
        cfg = cfg_of("stage1")
        before = copy.deepcopy(cfg)
        vrc.validate_config(cfg)
        self.assertEqual(cfg, before)


class Stage2ConfigTests(unittest.TestCase):
    def test_example_valid(self):
        errors, warnings = vrc.validate_config(cfg_of("stage2"))
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_workers_must_be_enabled(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["enabled"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("workers.enabled" in e for e in errors))

    def test_free_cpu_limit_over_10ms_rejected(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["cpu_ms_limit"] = 20
        cfg["synthesis"]["expected_cpu_ms"] = 5
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("10 ms" in e for e in errors))

    def test_paid_cpu_limit_over_10ms_allowed(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["plan"] = "paid"
        cfg["workers"]["cpu_ms_limit"] = 20
        cfg["synthesis"]["expected_cpu_ms"] = 15
        errors, _ = vrc.validate_config(cfg)
        self.assertEqual(errors, [])

    def test_expected_cpu_ms_over_limit_rejected(self):
        cfg = cfg_of("stage2")
        cfg["synthesis"]["expected_cpu_ms"] = 8
        cfg["workers"]["cpu_ms_limit"] = 5
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("expected_cpu_ms" in e for e in errors))

    def test_free_daily_requests_over_100000_rejected(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["requests_per_day_budget"] = 100001
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("100,000" in e for e in errors))

    def test_free_daily_requests_at_limit_allowed(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["requests_per_day_budget"] = 100000
        errors, _ = vrc.validate_config(cfg)
        self.assertEqual(errors, [])

    def test_free_subrequests_over_50_rejected(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["subrequests_per_request"] = 51
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("subrequest" in e for e in errors))

    def test_kv_ttl_below_minimum_30_rejected(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["kv_cache_ttl_seconds"] = 29
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("cacheTtl" in e for e in errors))

    def test_kv_ttl_at_minimum_30_allowed(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["kv_cache_ttl_seconds"] = 30
        errors, _ = vrc.validate_config(cfg)
        self.assertEqual(errors, [])

    def test_kv_sub_10s_rollback_rejected(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["require_sub_10s_global_rollback"] = True
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("eventually consistent" in e for e in errors))

    def test_durable_object_sub_10s_rollback_allowed(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["require_sub_10s_global_rollback"] = True
        cfg["workers"]["routing_state_backend"] = "durable_object"
        errors, _ = vrc.validate_config(cfg)
        self.assertEqual(errors, [])

    def test_unknown_routing_backend_rejected(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["routing_state_backend"] = "sqlite-on-disk"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("routing_state_backend" in e for e in errors))

    def test_canary_percent_range(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["canary_percent"] = 150
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("canary_percent" in e for e in errors))

    def test_public_hostname_must_not_equal_origin(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["origin_hostnames"][0] = cfg["workers"]["public_hostname"]
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("루프" in e for e in errors))

    def test_origin_hostnames_required(self):
        cfg = cfg_of("stage2")
        cfg["workers"]["origin_hostnames"] = []
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("origin_hostnames" in e for e in errors))

    def test_long_synthesis_without_async_rejected(self):
        cfg = cfg_of("stage2")
        cfg["synthesis"]["expected_seconds"] = 130
        cfg["workers"]["async_job_fallback"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("524" in e for e in errors))

    def test_long_synthesis_allowed_with_async_fallback(self):
        cfg = cfg_of("stage2")
        cfg["synthesis"]["expected_seconds"] = 130
        cfg["workers"]["async_job_fallback"] = True
        errors, warnings = vrc.validate_config(cfg)
        self.assertEqual(errors, [])
        self.assertTrue(any("비동기" in w for w in warnings))


class Stage3ConfigTests(unittest.TestCase):
    def test_vm_caddy_example_valid(self):
        errors, warnings = vrc.validate_config(cfg_of("stage3"))
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_cloud_run_example_valid(self):
        errors, warnings = vrc.validate_config(cfg_of("stage3_cloud_run"))
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_dns_proxied_rejected(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["dns_proxy_status"] = "proxied"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("dns_only" in e for e in errors))

    def test_access_service_token_rejected_in_stage3(self):
        cfg = cfg_of("stage3")
        cfg["origin"]["auth_mode"] = "access_service_token"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("bearer_proxy" in e for e in errors))

    def test_tls_required(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["tls_enabled"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("tls_enabled" in e for e in errors))

    def test_firewall_hardening_required(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["firewall_http_https_only"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("firewall" in e for e in errors))

    def test_active_health_check_required(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["active_health_check"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("active_health_check" in e for e in errors))

    def test_caddy_timeout_must_exceed_synthesis(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["caddy_read_timeout_seconds"] = 240
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("caddy_read_timeout_seconds" in e for e in errors))

    def test_caddy_timeout_range(self):
        for value in (0, 3601):
            cfg = cfg_of("stage3")
            cfg["gcp"]["caddy_read_timeout_seconds"] = value
            errors, _ = vrc.validate_config(cfg)
            self.assertTrue(any("3600" in e for e in errors))

    def test_rollback_over_1s_rejected(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["rollback_seconds"] = 5
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("rollback_seconds" in e for e in errors))

    def test_unattached_static_ip_rejected(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["static_ip_attached"] = False
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("$0.010" in e for e in errors))

    def test_stopped_vm_with_attached_static_ip_warns(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["vm_state"] = "stopped"
        errors, warnings = vrc.validate_config(cfg)
        self.assertEqual(errors, [])
        self.assertTrue(any("$0.005" in w for w in warnings))

    def test_ephemeral_ip_warns(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["static_ip_reserved"] = False
        errors, warnings = vrc.validate_config(cfg)
        self.assertEqual(errors, [])
        self.assertTrue(any("임시 외부 IP" in w for w in warnings))

    def test_upstream_via_cloudflare_proxy_with_long_synthesis_rejected(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["upstream_path"] = "cloudflare_proxy"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("direct_mesh_or_ssh" in e for e in errors))

    def test_upstream_via_cloudflare_proxy_with_short_synthesis_warns(self):
        cfg = cfg_of("stage3")
        cfg["synthesis"]["expected_seconds"] = 60
        cfg["gcp"]["upstream_path"] = "cloudflare_proxy"
        errors, warnings = vrc.validate_config(cfg)
        self.assertEqual(errors, [])
        self.assertTrue(any("Cloudflare 125초" in w for w in warnings))

    def test_unknown_upstream_path_rejected(self):
        cfg = cfg_of("stage3")
        cfg["gcp"]["upstream_path"] = "carrier-pigeon"
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("upstream_path" in e for e in errors))

    def test_cloud_run_timeout_over_3600_rejected(self):
        cfg = cfg_of("stage3_cloud_run")
        cfg["gcp"]["cloud_run_timeout_seconds"] = 3601
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("3600" in e for e in errors))

    def test_cloud_run_timeout_must_exceed_synthesis(self):
        cfg = cfg_of("stage3_cloud_run")
        cfg["synthesis"]["expected_seconds"] = 300
        errors, _ = vrc.validate_config(cfg)
        self.assertTrue(any("504" in e for e in errors))

    def test_cloud_run_timeout_can_be_raised_to_max(self):
        cfg = cfg_of("stage3_cloud_run")
        cfg["synthesis"]["expected_seconds"] = 900
        cfg["gcp"]["cloud_run_timeout_seconds"] = 3600
        errors, _ = vrc.validate_config(cfg)
        self.assertEqual(errors, [])


class PlaybookDocsTests(unittest.TestCase):
    REQUIRED_FILES = [
        README,
        STAGE1_DOC,
        STAGE2_DOC,
        STAGE3_DOC,
        SCRIPT,
        HERE / "test_validate.py",
    ]

    @classmethod
    def setUpClass(cls):
        cls.docs = {}
        for path in (README, STAGE1_DOC, STAGE2_DOC, STAGE3_DOC):
            if path.exists():
                cls.docs[path.name] = path.read_text(encoding="utf-8")

    def test_required_files_exist(self):
        for path in self.REQUIRED_FILES:
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file(), f"missing {path}")

    def test_playbook_dir_has_no_leaks(self):
        findings = vrc.scan_path(str(PLAYBOOK_DIR))
        self.assertEqual(findings, [], f"leaks: {findings[:3]}")

    def test_official_urls_cited(self):
        combined = "\n".join(self.docs.values())
        urls = [
            "https://developers.cloudflare.com/workers/platform/limits/",
            "https://developers.cloudflare.com/kv/api/read-key-value-pairs/",
            "https://developers.cloudflare.com/fundamentals/reference/connection-limits/",
            "https://developers.cloudflare.com/dns/proxy-status/",
            "https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/",
            "https://developers.cloudflare.com/tunnel/reference/run-parameters/",
            "https://cloud.google.com/run/docs/configuring/request-timeout",
            "https://cloud.google.com/vpc/pricing",
            "https://cloud.google.com/compute/docs/internal-dns",
            "https://caddyserver.com/docs/caddyfile/directives/reverse_proxy",
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertIn(url, combined)

    def test_key_limits_documented(self):
        combined = "\n".join(self.docs.values())
        facts = ["100,000", "10 ms", "125초", "30초", "60초", "30초", "300초", "3,600초", "$0.005", "$0.010"]
        for fact in facts:
            with self.subTest(fact=fact):
                self.assertIn(fact, combined)

    def test_placeholders_documented(self):
        combined = "\n".join(self.docs.values())
        for placeholder in [
            "<CF_TUNNEL_TTS_LOCAL_TOKEN>",
            "<VM_PUBLIC_IP>",
            "tts.example.com",
            "<TTS_BEARER_TOKEN>",
        ]:
            with self.subTest(placeholder=placeholder):
                self.assertIn(placeholder, combined)

    def test_module_navigation_links_exist(self):
        self.assertIn("01-stage1-cf-named-tunnel.md", self.docs["README.md"])
        self.assertIn("02-stage2-workers-canary.md", self.docs["README.md"])
        self.assertIn("03-stage3-gcp-caddy-dnsonly.md", self.docs["README.md"])
        self.assertIn("README.md", self.docs["01-stage1-cf-named-tunnel.md"])
        self.assertIn("02-stage2-workers-canary.md", self.docs["01-stage1-cf-named-tunnel.md"])
        self.assertIn("01-stage1-cf-named-tunnel.md", self.docs["02-stage2-workers-canary.md"])
        self.assertIn("03-stage3-gcp-caddy-dnsonly.md", self.docs["02-stage2-workers-canary.md"])
        self.assertIn("README.md", self.docs["03-stage3-gcp-caddy-dnsonly.md"])
        self.assertIn("02-stage2-workers-canary.md", self.docs["03-stage3-gcp-caddy-dnsonly.md"])

    def test_relative_markdown_links_resolve(self):
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for name, text in self.docs.items():
            for target in link_re.findall(text):
                if target.startswith(("http://", "https://", "#", "mailto:", "pickle://")):
                    continue
                path_part = target.split("#", 1)[0]
                if not path_part:
                    continue
                if path_part.startswith("scripts/"):
                    resolved = PLAYBOOK_DIR / path_part
                elif path_part.startswith("../"):
                    resolved = (PLAYBOOK_DIR / path_part).resolve()
                else:
                    resolved = PLAYBOOK_DIR / path_part
                with self.subTest(doc=name, target=target):
                    self.assertTrue(
                        resolved.exists(),
                        f"{name}: relative link target missing: {target} -> {resolved}",
                    )

    def test_cloudflare_kv_caveat_documented(self):
        text = self.docs["02-stage2-workers-canary.md"]
        self.assertIn("eventually consistent", text.lower())
        self.assertIn("cacheTtl", text)
        self.assertIn("10초", text)

    def test_static_ip_pricing_note_documented(self):
        text = self.docs["03-stage3-gcp-caddy-dnsonly.md"]
        self.assertIn("$0.005", text)
        self.assertIn("$0.010", text)
        self.assertIn("RESERVED", text)

    def test_api_v2_paths_documented(self):
        text = self.docs["01-stage1-cf-named-tunnel.md"]
        self.assertIn("/tts", text)
        self.assertIn("/v1/audio/speech", text)
        self.assertIn("POST /jobs", text)
        self.assertIn("GET /jobs/{id}/audio", text)

    def test_dns_only_full_hop_caveat_documented(self):
        text = self.docs["03-stage3-gcp-caddy-dnsonly.md"]
        self.assertIn("direct_mesh_or_ssh", text)
        self.assertIn("125초", text)

    def test_validator_usage_documented_in_readme(self):
        text = self.docs["README.md"]
        self.assertIn("validate_rollout_config.py", text)
        self.assertIn("--scan", text)
        self.assertIn("--check-transition", text)
        self.assertIn("--example", text)


class CliTests(unittest.TestCase):
    def test_example_outputs_valid_configs(self):
        for name in ("stage1", "stage2", "stage3", "stage3_cloud_run"):
            with self.subTest(name=name):
                proc = run_cli("--example", name)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                cfg = json.loads(proc.stdout)
                errors, _ = vrc.validate_config(cfg)
                self.assertEqual(errors, [])

    def test_valid_config_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout.json"
            path.write_text(json.dumps(cfg_of("stage1")), encoding="utf-8")
            proc = run_cli(str(path))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("OK", proc.stdout)

    def test_invalid_config_exit_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = cfg_of("stage1")
            cfg["synthesis"]["expected_seconds"] = 200
            path = Path(tmp) / "rollout.json"
            path.write_text(json.dumps(cfg), encoding="utf-8")
            proc = run_cli(str(path))
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("ERROR", proc.stdout)

    def test_missing_config_exit_two(self):
        proc = run_cli(str(HERE / "no-such-config.json"))
        self.assertEqual(proc.returncode, 2)

    def test_broken_json_exit_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout.json"
            path.write_text("{not json", encoding="utf-8")
            proc = run_cli(str(path))
            self.assertEqual(proc.returncode, 2)

    def test_no_args_exit_two(self):
        proc = run_cli()
        self.assertEqual(proc.returncode, 2)

    def test_check_transition_cli(self):
        ok = run_cli("--check-transition", "1", "2")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        bad = run_cli("--check-transition", "1", "3")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("ERROR", bad.stdout)

    def test_scan_cli_on_playbook_dir(self):
        proc = run_cli("--scan", str(PLAYBOOK_DIR))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("0건", proc.stdout)

    def test_scan_cli_detects_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "leak.md"
            path.write_text("ip: " + ".".join(["203", "0", "113", "9"]) + "\n", encoding="utf-8")
            proc = run_cli("--scan", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("IPv4", proc.stdout)

    def test_scan_cli_missing_path_exit_two(self):
        proc = run_cli("--scan", str(HERE / "no-such-dir"))
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
