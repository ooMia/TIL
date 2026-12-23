#!/usr/bin/env python3
"""Static checks for the Windows GCP/SSH bootstrap playbook.

Checks
  - README covers the four steps, placeholders, zone caveat, and key comment mapping
  - README and PowerShell script contain no real IPv4 literals, concrete Windows
    user paths, email addresses, private key material, or token-like values
  - no concrete GCP project ID is hardcoded in gcloud commands
  - PowerShell script keeps required safety options (-DryRun, StrictMode,
    parameter validation, tool checks, guarded takeown/icacls, no private key reads)
  - .gitignore ignores Python bytecode

Run
  python3 -m unittest discover -s ai/playbooks/windows-cloud-bootstrap/scripts -p "test_*.py" -v

Uses only the Python 3 standard library.
"""

from __future__ import annotations

import pathlib
import re
import sys
import unittest

sys.dont_write_bytecode = True

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
README = ROOT / "README.md"
SCRIPT = HERE / "bootstrap_windows_deploy.ps1"
GITIGNORE = ROOT / ".gitignore"

# Shapes of sensitive data. No real values are written in this file.
IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
CONCRETE_WIN_USER_RE = re.compile(r"(?i)C:\\Users\\(?![<\s])[A-Za-z0-9._-]+")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
TOKEN_RES = [
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"gho_[A-Za-z0-9]{20,}"),
    re.compile(r"ya29\.[A-Za-z0-9._-]{10,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{20,}"),
    re.compile(r"ssh-(?:ed25519|rsa)\s+AAAA[A-Za-z0-9+/]{20,}"),
]
CONCRETE_PROJECT_RE = re.compile(
    r"gcloud\s+config\s+set\s+project\s+(?!(?:<PROJECT_ID>|\$|['\"]))[A-Za-z0-9-]+"
)
CONCRETE_PROJECT_FLAG_RE = re.compile(
    r"--project(?:=|\s+)[\"']?(?!<PROJECT_ID>)\S+"
)

# Windows optional-feature note: capability names come from Get-WindowsCapability at runtime,
# so no version-like suffix needs to be written in the documents.

REQUIRED_PARAMS = [
    "ProjectId",
    "Region",
    "Zone",
    "KeyPath",
    "Repo",
    "SshHost",
    "SshUser",
    "DryRun",
    "FixSshConfig",
]
VALIDATED_PARAMS = ["ProjectId", "Region", "Zone", "KeyPath", "Repo", "SshHost", "SshUser"]
REQUIRED_TOOLS = ["gcloud", "ssh", "ssh-keygen", "gh"]


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


class BootstrapDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = read(README)
        cls.script = read(SCRIPT)
        cls.gitignore = read(GITIGNORE)

    # --- README structure ---------------------------------------------------
    def test_required_files_exist(self) -> None:
        self.assertTrue(README.is_file())
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(GITIGNORE.is_file())

    def test_readme_covers_four_steps_and_safety_notes(self) -> None:
        expected = [
            "## 1단계",
            "## 2단계",
            "## 3단계",
            "## 4단계",
            "gcloud init",
            "gcloud config set project <PROJECT_ID>",
            "takeown",
            "icacls",
            "ssh-keygen -t ed25519",
            "ssh-ed25519 <PUBLIC_KEY_BLOB> <SSH_USER>",
            "gh secret set",
            "Contents: Read-only",
            "--zone=<VM_ZONE>",
            "trailing comment",
            "Linux 계정명",
            "<PROJECT_ID>",
            "<REGION>",
            "<ZONE>",
            "<VM_NAME>",
            "<VM_PUBLIC_IP>",
            "<SSH_USER>",
            "<OWNER>/<REPO>",
            "$env:USERPROFILE",
            "$env:USERNAME",
        ]
        for token in expected:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_lists_script_options_and_test_command(self) -> None:
        for option in [
            "-DryRun",
            "-ProjectId",
            "-Region",
            "-Zone",
            "-KeyPath",
            "-Repo",
            "-SshHost",
            "-SshUser",
            "-FixSshConfig",
        ]:
            with self.subTest(option=option):
                self.assertIn(option, self.readme)
        self.assertIn(
            'python3 -m unittest discover -s ai/playbooks/windows-cloud-bootstrap/scripts -p "test_*.py" -v',
            self.readme,
        )

    def test_readme_links_are_https(self) -> None:
        self.assertNotRegex(self.readme, r"\]\(http://")
        for domain in [
            "https://cloud.google.com/sdk/docs/install",
            "https://cloud.google.com/compute/docs/connect/add-ssh-keys",
            "https://cli.github.com/manual/gh_secret_set",
            "https://docs.github.com/",
        ]:
            with self.subTest(domain=domain):
                self.assertIn(domain, self.readme)

    # --- no sensitive or concrete values ------------------------------------
    def test_no_ipv4_literals(self) -> None:
        for name, text in (("README.md", self.readme), ("script", self.script)):
            with self.subTest(file=name):
                self.assertEqual(IPV4_RE.findall(text), [])

    def test_no_concrete_windows_user_paths(self) -> None:
        for name, text in (("README.md", self.readme), ("script", self.script)):
            with self.subTest(file=name):
                self.assertEqual(CONCRETE_WIN_USER_RE.findall(text), [])

    def test_no_email_addresses(self) -> None:
        for name, text in (("README.md", self.readme), ("script", self.script)):
            with self.subTest(file=name):
                self.assertEqual(EMAIL_RE.findall(text), [])

    def test_no_private_key_or_token_material(self) -> None:
        for name, text in (("README.md", self.readme), ("script", self.script)):
            with self.subTest(file=name):
                self.assertIsNone(PRIVATE_KEY_RE.search(text))
                for regex in TOKEN_RES:
                    self.assertIsNone(regex.search(text), msg=regex.pattern)

    def test_no_concrete_project_id_in_gcloud_commands(self) -> None:
        for name, text in (("README.md", self.readme), ("script", self.script)):
            with self.subTest(file=name):
                self.assertEqual(CONCRETE_PROJECT_RE.findall(text), [])
                self.assertEqual(CONCRETE_PROJECT_FLAG_RE.findall(text), [])

    # --- PowerShell static safety checks ------------------------------------
    def test_script_has_strict_mode_and_stop_on_error(self) -> None:
        self.assertRegex(self.script, r"Set-StrictMode\s+-Version\s+Latest")
        self.assertRegex(self.script, r"\$ErrorActionPreference\s*=\s*['\"]Stop['\"]")

    def test_script_declares_required_parameters(self) -> None:
        self.assertIn("param(", self.script)
        for param in REQUIRED_PARAMS:
            with self.subTest(param=param):
                self.assertRegex(self.script, r"\$" + re.escape(param) + r"\b")
        self.assertRegex(self.script, r"\[switch\]\s*\$DryRun\b")
        self.assertRegex(self.script, r"\[switch\]\s*\$FixSshConfig\b")

    def test_script_validates_string_parameters(self) -> None:
        start = self.script.index("param(")
        end = self.script.index("Set-StrictMode")
        param_lines = [
            line.strip()
            for line in self.script[start:end].splitlines()
            if line.strip()
        ]
        self.assertGreaterEqual(self.script.count("[ValidatePattern("), 5)
        self.assertIn("[ValidateNotNullOrEmpty()]", self.script)
        for param in VALIDATED_PARAMS:
            with self.subTest(param=param):
                index = next(
                    i
                    for i, line in enumerate(param_lines)
                    if "[string]$" + param in line
                )
                self.assertTrue(
                    param_lines[index - 1].startswith("[Validate"),
                    msg=f"{param} needs a [Validate...] attribute",
                )

    def test_script_checks_required_tools(self) -> None:
        self.assertIn("Get-Command", self.script)
        for tool in REQUIRED_TOOLS:
            with self.subTest(tool=tool):
                self.assertRegex(
                    self.script,
                    r"Test-ToolExists\s+-Name\s+'" + re.escape(tool) + r"'",
                )

    def test_script_supports_dry_run_and_guards_state_changes(self) -> None:
        self.assertRegex(self.script, r"if\s*\(\s*\$DryRun\s*\)")
        self.assertGreaterEqual(
            len(re.findall(r"if\s*\(\s*-not\s+\$DryRun\s*\)", self.script)), 3
        )
        self.assertRegex(
            self.script,
            r"if\s*\(\s*\$FixSshConfig\s+-and\s+-not\s+\$DryRun\s*\)\s*\{\s*\n\s*Repair-SshPermissions\b",
        )
        self.assertRegex(
            self.script,
            r"elseif\s*\(\s*\$FixSshConfig\s+-and\s+\$DryRun\s*\)",
        )

    def test_script_takeown_and_icacls_only_inside_repair_function(self) -> None:
        start = self.script.index("function Repair-SshPermissions")
        end = self.script.index("# --- Step 1: gcloud", start)
        body = self.script[start:end]
        for tool in ("takeown", "icacls"):
            with self.subTest(tool=tool):
                self.assertIn(tool, body)
                self.assertEqual(
                    self.script.count("-FilePath '" + tool + "'"),
                    body.count("-FilePath '" + tool + "'"),
                )
        self.assertEqual(self.script.count("Repair-SshPermissions"), 2)

    def test_script_never_reads_or_prints_private_key_contents(self) -> None:
        self.assertNotIn("Get-Content", self.script)
        self.assertNotIn("-Raw", self.script)
        self.assertNotIn("BEGIN ", self.script)
        self.assertIn("$KeyPath + '.pub'", self.script)
        self.assertIn("Public key path", self.script)
        self.assertIn("contents are never displayed", self.script)

    def test_script_does_not_execute_gh_secret_set(self) -> None:
        for line in self.script.splitlines():
            if "-NativeArgs" in line:
                with self.subTest(line=line.strip()):
                    self.assertNotIn("secret", line.lower())

    def test_script_is_ascii_only_for_windows_powershell_51(self) -> None:
        self.script.encode("ascii")

    # --- gitignore ----------------------------------------------------------
    def test_gitignore_has_python_entries(self) -> None:
        entries = {line.strip() for line in self.gitignore.splitlines()}
        self.assertIn("__pycache__/", entries)
        self.assertIn("*.pyc", entries)


if __name__ == "__main__":
    unittest.main()
