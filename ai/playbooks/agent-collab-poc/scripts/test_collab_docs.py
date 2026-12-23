#!/usr/bin/env python3
"""Pickle × Claude Duet 로컬-원격 협업 PoC 플레이북의 정적 검증 테스트.

검사
  - README·FAILURE_FIRST_CHECKLIST·COMMANDS_LOG·.gitignore 존재와 필수 섹션·표현
  - 사전 점검표가 "로컬에서 제일 안 될 것 같은 순서" ①→④로 정렬돼 있는지
  - 세 문서에 실제 IPv4·이메일·개인키·토큰·구체적 Windows 사용자 경로·드라이브 문자
    경로·실제 프로젝트 ID·개인 계정/도메인 문자열이 0건인지
  - PowerShell 코드 블록에 비밀값을 출력하는 금지 명령이나 `gh secret set ... --body`
    시크릿 값 전달이 없는지
  - .gitignore 가 Python 바이트코드를 무시하는지

실행
  python3 -m unittest discover -s ai/playbooks/agent-collab-poc/scripts -p "test_*.py" -v

Python 3 표준 라이브러리만 쓴다. 실제 비밀값·계정명·도메인은 이 파일에도 직접 쓰지 않고
조각을 조합해 검사한다.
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
CHECKLIST = ROOT / "FAILURE_FIRST_CHECKLIST.md"
LOG = ROOT / "COMMANDS_LOG.md"
GITIGNORE = ROOT / ".gitignore"

# 민감값의 모양. 실제 값은 이 파일에 적지 않는다.
IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
TOKEN_RES = [
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"gho_[A-Za-z0-9]{20,}"),
    re.compile(r"ya29\.[A-Za-z0-9._-]{10,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{20,}"),
    re.compile(r"ssh-(?:ed25519|rsa)\s+AAAA[A-Za-z0-9+/]{20,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}"),
]
CONCRETE_WIN_USER_RE = re.compile(r"(?i)users\\(?![<\s])[A-Za-z0-9._-]+")
DRIVE_PATH_RE = re.compile(r"(?<![A-Za-z0-9<])[A-Za-z]:\\")
CONCRETE_PROJECT_RE = re.compile(
    r"gcloud\s+config\s+set\s+project\s+(?!(?:<PROJECT_ID>|[$\"']))\S+"
    r"|--project(?:=|\s+)[\"']?(?!<PROJECT_ID>)[^\s\"'`]+"
)


def _joined(*parts: str) -> str:
    """실제 계정명·도메인 조각을 이 파일에 한 덩어리로 적지 않기 위해 잇는다."""
    return "".join(parts)


# 실제 개인 핸들·계정 도메인·도메인 TLD·프로젝트 접두어는 조각으로 조합해 검사한다.
FORBIDDEN_SUBSTRINGS = [
    _joined("oo", "mia"),
    _joined("SEAN", "\\"),
    _joined("gen-", "lang-client-"),
    _joined(".", "click"),
    _joined("try", "cloudflare"),
]

FENCE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
FORBIDDEN_CODE_RES = [
    re.compile(r"gh\s+auth\s+token", re.IGNORECASE),
    re.compile(r"print-access-token", re.IGNORECASE),
    re.compile(r"print-identity-token", re.IGNORECASE),
    re.compile(r"Get-ChildItem\s+Env:", re.IGNORECASE),
    re.compile(r"^\s*set\s*$", re.MULTILINE),
]
SECRET_BODY_RE = re.compile(r"gh\s+secret\s+set[^\n]*--body", re.IGNORECASE)


def read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def code_blocks(text: str) -> list[str]:
    return FENCE_RE.findall(text)


class CollabDocsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.readme = read(README)
        cls.checklist = read(CHECKLIST)
        cls.log = read(LOG)
        cls.gitignore = read(GITIGNORE)
        cls.docs = {
            "README.md": cls.readme,
            "FAILURE_FIRST_CHECKLIST.md": cls.checklist,
            "COMMANDS_LOG.md": cls.log,
        }

    # --- 파일 존재 ---------------------------------------------------------
    def test_required_files_exist(self) -> None:
        for path in (README, CHECKLIST, LOG, GITIGNORE):
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file())

    # --- README 구조 -------------------------------------------------------
    def test_readme_has_required_sections(self) -> None:
        for heading in [
            "## 작전 구조",
            "## 1사이클 PoC 범위",
            "## 상태 전이",
            "## PoC 성공 / 실패 기준",
            "## 승인 경계",
            "## 보안 경계",
            "## 로컬 환경 힌트",
            "## 사전 점검 · 명령 기록",
            "## 파일 구성",
            "## 검증 방법",
        ]:
            with self.subTest(heading=heading):
                self.assertIn(heading, self.readme)

    def test_readme_describes_roles_and_chain(self) -> None:
        for token in [
            "Pickle",
            "Claude Duet",
            "Claude Code",
            "원격",
            "로컬 오케스트레이션",
            "종속",
            "1:1",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_covers_one_cycle_scope(self) -> None:
        for token in [
            "W-07",
            "echo OK",
            "GCP_GATEWAY_SSH_HOST",
            "deploy-one-gateway.yml",
            "dry_run=true",
            "dry_run=false",
            "workflow_dispatch",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_covers_state_transition(self) -> None:
        for token in [
            "Draft PR",
            "Ready for review",
            "gh pr ready",
            "[HANDOFF]",
            "agent: <id>",
            "owner: pickle",
            "owner: claude-code",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_covers_success_and_failure_criteria(self) -> None:
        for token in [
            "중간 사용자 호출",
            "핸드오프",
            "성공 기준",
            "실패 기준",
            "사용자 호출이 반복",
            "인계가 막힌",
            "완료",
            "오류 0건",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_covers_approval_boundaries(self) -> None:
        for token in [
            "파괴적 삭제",
            "과금",
            "플랜 변경",
            "`main` 머지",
            "외부 공개 URL 컷오버",
            "새 권한 부여",
            "명시 승인",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_covers_local_hints(self) -> None:
        for token in [
            "<WORK_DRIVE>:\\",
            "<WORK_DRIVE>:\\FDE\\GPT-SoVITS",
            "Win-Secret-Create.cmd",
            "Win-Secret-Read.cmd",
            "Win-Secret-Delete.cmd",
            "Win-Secret-Update.cmd",
            "먼저 읽고 점검",
            "Duet/Code가 먼저",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    def test_readme_links_sibling_docs_and_test_command(self) -> None:
        for token in [
            "[FAILURE_FIRST_CHECKLIST.md](FAILURE_FIRST_CHECKLIST.md)",
            "[COMMANDS_LOG.md](COMMANDS_LOG.md)",
            "python3 -m unittest discover -s ai/playbooks/agent-collab-poc/scripts",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.readme)

    # --- 사전 점검표 -------------------------------------------------------
    def test_checklist_is_ordered_failure_first(self) -> None:
        markers = ["## ① ", "## ② ", "## ③ ", "## ④ "]
        positions = []
        for marker in markers:
            with self.subTest(marker=marker):
                self.assertIn(marker, self.checklist)
            positions.append(self.checklist.index(marker))
        self.assertEqual(positions, sorted(positions))
        self.assertIn("로컬에서 제일 안 될 것 같은 순서", self.checklist)

    def test_checklist_covers_four_steps(self) -> None:
        for token in [
            "Bad owner or permissions",
            "ed25519",
            "passphrase",
            "host key",
            "Git Bash",
            "gh auth status",
            "gh secret list",
            "Win-Secret-*.cmd",
            "gcloud config list",
            "--zone=<VM_ZONE>",
            "Test-Path",
            "docker version",
            "nvidia-smi",
            "echo OK",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.checklist)

    def test_checklist_links_back_to_log_and_readme(self) -> None:
        self.assertIn("[COMMANDS_LOG.md](COMMANDS_LOG.md)", self.checklist)
        self.assertIn("[README.md](README.md)", self.checklist)

    # --- 명령 기록 템플릿 --------------------------------------------------
    def test_commands_log_has_template_columns_and_states(self) -> None:
        for token in [
            "| 날짜(KST) | 주체 | 목적 | 익명화한 명령 | 결과 상태 | 배운 점 |",
            "통과",
            "실패",
            "보류",
            "미실행",
            "익명화",
            "<NEW_VM_IP>",
            "<PROJECT_ID>",
            "<SSH_USER>",
            "<OWNER>/<REPO>",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, self.log)

    # --- 플레이스홀더 ------------------------------------------------------
    def test_placeholders_are_documented(self) -> None:
        joined = "\n".join(self.docs.values())
        for token in [
            "<NEW_VM_IP>",
            "<PROJECT_ID>",
            "<ZONE>",
            "<SSH_USER>",
            "<OWNER>/<REPO>",
            "<WORK_DRIVE>",
            "<PR_NUMBER>",
            "$env:USERPROFILE",
            "$env:USERNAME",
        ]:
            with self.subTest(token=token):
                self.assertIn(token, joined)

    # --- 민감값 0건 --------------------------------------------------------
    def test_no_ipv4_literals(self) -> None:
        for name, text in self.docs.items():
            with self.subTest(file=name):
                self.assertEqual(IPV4_RE.findall(text), [])

    def test_no_email_addresses(self) -> None:
        for name, text in self.docs.items():
            with self.subTest(file=name):
                self.assertEqual(EMAIL_RE.findall(text), [])

    def test_no_private_key_material(self) -> None:
        for name, text in self.docs.items():
            with self.subTest(file=name):
                self.assertIsNone(PRIVATE_KEY_RE.search(text))

    def test_no_token_shapes(self) -> None:
        for name, text in self.docs.items():
            for regex in TOKEN_RES:
                with self.subTest(file=name, pattern=regex.pattern):
                    self.assertIsNone(regex.search(text))

    def test_no_concrete_windows_user_paths(self) -> None:
        for name, text in self.docs.items():
            with self.subTest(file=name):
                self.assertEqual(CONCRETE_WIN_USER_RE.findall(text), [])

    def test_no_drive_letter_paths(self) -> None:
        for name, text in self.docs.items():
            with self.subTest(file=name):
                self.assertEqual(DRIVE_PATH_RE.findall(text), [])

    def test_no_concrete_project_ids(self) -> None:
        for name, text in self.docs.items():
            with self.subTest(file=name):
                self.assertEqual(CONCRETE_PROJECT_RE.findall(text), [])

    def test_no_personal_identifiers_or_domains(self) -> None:
        for name, text in self.docs.items():
            lowered = text.lower()
            for needle in FORBIDDEN_SUBSTRINGS:
                with self.subTest(file=name, needle=needle):
                    self.assertNotIn(needle.lower(), lowered)

    # --- 코드 블록 안전성 --------------------------------------------------
    def test_powershell_blocks_do_not_expose_secrets(self) -> None:
        for required in ("README.md", "FAILURE_FIRST_CHECKLIST.md"):
            with self.subTest(required=required):
                self.assertTrue(code_blocks(self.docs[required]), msg="코드 블록이 하나도 없다")
        for name, text in self.docs.items():
            blocks = code_blocks(text)
            for i, block in enumerate(blocks):
                for regex in FORBIDDEN_CODE_RES:
                    with self.subTest(file=name, block=i, pattern=regex.pattern):
                        self.assertIsNone(regex.search(block))
                with self.subTest(file=name, block=i, pattern="secret --body"):
                    self.assertIsNone(SECRET_BODY_RE.search(block))

    def test_secret_set_reads_from_stdin(self) -> None:
        joined = "\n".join(self.docs.values())
        self.assertIn("gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO>", joined)
        self.assertIn("표준입력", joined)

    # --- .gitignore --------------------------------------------------------
    def test_gitignore_ignores_python_bytecode(self) -> None:
        lines = [line.strip() for line in self.gitignore.splitlines()]
        self.assertIn("__pycache__/", lines)
        self.assertIn("*.pyc", lines)


if __name__ == "__main__":
    unittest.main()
