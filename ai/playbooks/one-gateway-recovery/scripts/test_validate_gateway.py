#!/usr/bin/env python3
"""validate_gateway.py 단위 테스트.

실제 플레이북 폴더를 임시 폴더로 복사한 뒤 한 군데씩 망가뜨려 검증기가 잡는지 확인한다.
  - 현재 플레이북은 ERROR 0 으로 통과
  - 누출 스캔: 비밀값 토큰, 실제 도메인, 공인 IP, 실제 이메일, .env 직접 값
  - compose: restart 누락·always, healthcheck 누락, :? 강제 누락
  - Caddyfile: 중괄호 불균형, Bearer 검증 누락, JSON 로그 누락, 타임아웃 누락, 비플레이스홀더 사이트 주소
  - Terraform: machine_type 기본값, 80/443 방화벽, SSH 0.0.0.0/0, startup 연결, tfvars 플레이스홀더,
    사설 Worker VM(enable_private_worker 기본 false·worker_spot 기본 true·access_config 없음·같은 존·IAP SSH)
  - startup.sh: bash -n 구문 오류(셸이 있을 때), set -euo pipefail 누락
  - .env.example 플레이스홀더, .gitignore 규칙, 필수 파일 누락
  - 마크다운 상대 링크·#앵커 존재
  - CLI 종료 코드 0/1/2 와 --json 출력

실행
  python3 -m unittest discover -s ai/playbooks/one-gateway-recovery/scripts -p "test_*.py" -v
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
VALIDATOR = HERE / "validate_gateway.py"


def run_validator(root: pathlib.Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(VALIDATOR), "--root", str(root), *extra],
        capture_output=True,
        text=True,
    )


class PlaybookCopyMixin(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name) / "one-gateway-recovery"
        shutil.copytree(
            ROOT,
            self.root,
            ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".terraform"),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def write(self, rel: str, text: str) -> None:
        (self.root / rel).write_text(text, encoding="utf-8")

    def replace(self, rel: str, old: str, new: str) -> None:
        text = self.read(rel)
        self.assertIn(old, text, f"{rel} 에 바꿀 문자열이 없다: {old!r}")
        self.write(rel, text.replace(old, new, 1))

    def append(self, rel: str, extra: str) -> None:
        text = self.read(rel)
        self.write(rel, text + "\n" + extra + "\n")

    def assert_fails(self, needle: str, check: str | None = None) -> str:
        proc = run_validator(self.root)
        self.assertNotEqual(proc.returncode, 0, f"실패를 기대했지만 통과했다\n{proc.stdout}")
        self.assertIn(needle, proc.stdout)
        if check is not None:
            self.assertIn(f"[ERROR] {check} ", proc.stdout)
        return proc.stdout


class TestRealPlaybook(PlaybookCopyMixin):
    def test_current_playbook_passes(self) -> None:
        proc = run_validator(ROOT)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("ERROR 0", proc.stdout)

    def test_json_output_is_valid(self) -> None:
        proc = run_validator(ROOT, "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], 0)
        self.assertIsInstance(data["findings"], list)

    def test_missing_root_is_exit_2(self) -> None:
        proc = run_validator(self.root / "no-such-folder")
        self.assertEqual(proc.returncode, 2)


class TestLeakScan(PlaybookCopyMixin):
    def test_secret_token(self) -> None:
        fake = "gh" + "p_" + "A" * 36
        self.append("README.md", "token: " + fake)
        self.assert_fails("비밀값", "leak")

    def test_private_key_header(self) -> None:
        self.append("RUNBOOK.md", "-----BEGIN " + "PRIVATE KEY-----")
        self.assert_fails("비밀값", "leak")

    def test_real_domain(self) -> None:
        domain = "sub." + "oom" + "ia" + "." + "click"
        self.append("README.md", f"https://{domain}/app")
        self.assert_fails("실제 도메인", "leak")

    def test_public_ip(self) -> None:
        ip = ".".join(["8", "8", "8", "8"])
        self.append("README.md", f"origin {ip}")
        self.assert_fails("실제 IP", "leak")

    def test_documentation_ip_is_allowed(self) -> None:
        self.append("README.md", "예시 IP: 203.0.113.10")
        proc = run_validator(self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_real_email(self) -> None:
        email = "someone@" + "gmail" + ".com"
        self.append("README.md", f"문의: {email}")
        self.assert_fails("실제 이메일", "leak")

    def test_env_secret_not_placeholder(self) -> None:
        self.append("infra/.env.example", "EXTRA_TOKEN=not-a-placeholder-value")
        self.assert_fails("EXTRA_TOKEN", "leak")

    def test_compose_env_reference_is_allowed(self) -> None:
        proc = run_validator(ROOT)
        self.assertEqual(proc.returncode, 0, proc.stdout)


class TestCompose(PlaybookCopyMixin):
    def test_missing_restart(self) -> None:
        self.replace(
            "infra/gateway/docker-compose.yml",
            "    image: nginx:1.27-alpine\n    restart: unless-stopped\n",
            "    image: nginx:1.27-alpine\n",
        )
        self.assert_fails("restart 가 없다", "compose")

    def test_restart_always_is_rejected(self) -> None:
        self.replace(
            "infra/gateway/docker-compose.yml",
            "    image: nginx:1.27-alpine\n    restart: unless-stopped\n",
            "    image: nginx:1.27-alpine\n    restart: always\n",
        )
        self.assert_fails("unless-stopped 필요", "compose")

    def test_missing_healthcheck(self) -> None:
        text = self.read("infra/gateway/docker-compose.yml")
        lines = [ln for ln in text.splitlines() if "healthcheck: { test:" not in ln]
        self.write("infra/gateway/docker-compose.yml", "\n".join(lines) + "\n")
        self.assert_fails("healthcheck 가 없다", "compose")

    def test_missing_required_env_interpolation(self) -> None:
        self.replace(
            "infra/gateway/docker-compose.yml",
            "${TIER0_MASTER_TOKEN:?TIER0_MASTER_TOKEN 을 infra/.env 에 설정하세요}",
            "${TIER0_MASTER_TOKEN}",
        )
        self.assert_fails("TIER0_MASTER_TOKEN 가 :? 로 강제되지 않는다", "compose")

    def test_missing_https_port(self) -> None:
        self.replace("infra/gateway/docker-compose.yml", '      - "443:443"\n', "")
        self.assert_fails("443:443", "compose")


class TestCaddyfile(PlaybookCopyMixin):
    def test_unbalanced_braces(self) -> None:
        self.replace(
            "infra/gateway/Caddyfile",
            '\thandle {\n\t\trespond "Not Found" 404\n\t}\n}',
            '\thandle {\n\t\trespond "Not Found" 404\n\t}',
        )
        self.assert_fails("중괄호", "caddyfile")

    def test_missing_bearer_guard(self) -> None:
        self.replace(
            "infra/gateway/Caddyfile",
            'not header Authorization "Bearer {$TIER0_MASTER_TOKEN}"',
            'not header Authorization "Bearer fixed"',
        )
        self.assert_fails("Bearer", "caddyfile")

    def test_missing_json_log(self) -> None:
        text = self.read("infra/gateway/Caddyfile").replace("format json", "format console")
        self.write("infra/gateway/Caddyfile", text)
        self.assert_fails("format json", "caddyfile")

    def test_missing_timeout(self) -> None:
        self.replace("infra/gateway/Caddyfile", "\t\tresponse_header_timeout 15s\n", "")
        self.assert_fails("response_header_timeout", "caddyfile")

    def test_non_placeholder_site_address(self) -> None:
        self.replace(
            "infra/gateway/Caddyfile",
            "{$GATEWAY_DOMAIN} {",
            "mysite.test {",
        )
        self.assert_fails("사이트 주소", "caddyfile")


class TestTerraform(PlaybookCopyMixin):
    def test_machine_type_default(self) -> None:
        self.replace('infra/terraform/variables.tf', 'default     = "e2-small"', 'default     = "e2-medium"')
        self.assert_fails("e2-small", "terraform")

    def test_web_firewall_missing_443(self) -> None:
        self.replace("infra/terraform/main.tf", 'ports    = ["80", "443"]', 'ports    = ["80"]')
        self.assert_fails("80/443", "terraform")

    def test_ssh_open_to_world(self) -> None:
        self.replace(
            "infra/terraform/main.tf",
            "source_ranges = var.ssh_source_ranges",
            'source_ranges = ["0.0.0.0/0"]',
        )
        self.assert_fails("0.0.0.0/0", "terraform")

    def test_missing_startup_script_link(self) -> None:
        self.replace(
            "infra/terraform/main.tf",
            '  metadata_startup_script = file("${path.module}/startup.sh")\n',
            "",
        )
        self.assert_fails("startup.sh", "terraform")

    def test_tfvars_project_not_placeholder(self) -> None:
        self.replace("infra/terraform/terraform.tfvars.example", 'project_id = "<PROJECT_ID>"', 'project_id = "my-real-project-123"')
        self.assert_fails("플레이스홀더", "terraform")

    def test_missing_static_ip(self) -> None:
        text = self.read("infra/terraform/main.tf")
        start = text.index('resource "google_compute_address" "gateway"')
        end = text.index("}", text.index("address_type", start)) + 1
        self.write("infra/terraform/main.tf", text[:start] + text[end:])
        self.assert_fails("google_compute_address", "terraform")

    def test_private_worker_default_false(self) -> None:
        self.replace('infra/terraform/variables.tf', "  default     = false\n", "  default     = true\n")
        self.assert_fails("enable_private_worker", "terraform")

    def test_worker_spot_default_true(self) -> None:
        self.replace('infra/terraform/variables.tf', "  default     = true\n", "  default     = false\n")
        self.assert_fails("worker_spot", "terraform")

    def test_private_worker_no_external_ip(self) -> None:
        self.replace(
            "infra/terraform/main.tf",
            '  network_interface {\n    network = "default"\n  }\n',
            '  network_interface {\n    network = "default"\n    access_config {}\n  }\n',
        )
        self.assert_fails("access_config", "terraform")

    def test_private_worker_same_zone(self) -> None:
        self.replace(
            "infra/terraform/main.tf",
            "  machine_type              = var.worker_machine_type\n  zone                      = var.zone\n",
            '  machine_type              = var.worker_machine_type\n  zone                      = "asia-northeast3-b"\n',
        )
        self.assert_fails("var.zone", "terraform")

    def test_private_worker_gated_by_flag(self) -> None:
        self.replace(
            "infra/terraform/main.tf",
            'resource "google_compute_instance" "worker" {\n  count = var.enable_private_worker ? 1 : 0\n',
            'resource "google_compute_instance" "worker" {\n  count = 1\n',
        )
        self.assert_fails("enable_private_worker", "terraform")

    def test_private_worker_ssh_not_public(self) -> None:
        self.replace(
            "infra/terraform/main.tf",
            '  source_ranges = var.ssh_source_ranges\n  target_tags   = ["one-gateway-worker"]\n',
            '  source_ranges = ["0.0.0.0/0"]\n  target_tags   = ["one-gateway-worker"]\n',
        )
        self.assert_fails("0.0.0.0/0", "terraform")


class TestStartup(PlaybookCopyMixin):
    def test_missing_set_e(self) -> None:
        self.replace("infra/terraform/startup.sh", "set -euo pipefail\n", "")
        self.assert_fails("set -euo pipefail", "startup")

    @unittest.skipUnless(shutil.which("bash"), "bash 미설치")
    def test_bash_syntax_error(self) -> None:
        self.append("infra/terraform/startup.sh", "if [ -f /tmp/never-closed ;")
        self.assert_fails("bash -n 실패", "startup")

    def test_missing_shebang(self) -> None:
        text = self.read("infra/terraform/startup.sh").splitlines()
        self.write("infra/terraform/startup.sh", "\n".join(text[1:]) + "\n")
        self.assert_fails("셰bang", "startup")


class TestEnvAndGitignore(PlaybookCopyMixin):
    def test_env_value_not_placeholder(self) -> None:
        self.replace("infra/.env.example", "GATEWAY_DOMAIN=<GATEWAY_DOMAIN>", "GATEWAY_DOMAIN=my-domain")
        self.assert_fails("플레이스홀더", "env")

    def test_env_key_missing(self) -> None:
        text = self.read("infra/.env.example").replace("ACME_EMAIL=<ACME_EMAIL>\n", "")
        self.write("infra/.env.example", text)
        self.assert_fails("ACME_EMAIL", "env")

    def test_gitignore_tfstate_missing(self) -> None:
        text = self.read(".gitignore").replace("*.tfstate*\n", "")
        self.write(".gitignore", text)
        self.assert_fails("*.tfstate*", "gitignore")

    def test_required_file_missing(self) -> None:
        (self.root / "RUNBOOK.md").unlink()
        self.assert_fails("필수 파일이 없다", "files")


class TestMarkdownLinks(PlaybookCopyMixin):
    def test_missing_relative_file(self) -> None:
        self.replace(
            "README.md",
            "| [`RUNBOOK.md`](RUNBOOK.md) |",
            "| [`RUNBOOK.md`](RUNBOOK-NOPE.md) |",
        )
        self.assert_fails("상대 링크 대상 파일이 없다", "link")

    def test_broken_anchor(self) -> None:
        self.replace("README.md", "(RUNBOOK.md#1-앱-사망)", "(RUNBOOK.md#1-없는-절차)")
        self.assert_fails("상대 링크 앵커를 찾을 수 없다", "link")

    def test_anchor_in_other_document(self) -> None:
        self.replace("RUNBOOK.md", "(README.md#terraform-vs-docker-역할-구분)", "(README.md#no-such-heading)")
        self.assert_fails("상대 링크 앵커를 찾을 수 없다", "link")

    def test_external_links_are_skipped(self) -> None:
        self.append("README.md", "[예시](https://example.com/no-such-page#missing)")
        proc = run_validator(self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout)


if __name__ == "__main__":
    unittest.main()
