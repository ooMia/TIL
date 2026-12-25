#!/usr/bin/env python3
"""ooMia/TIL 파일 churn 기준선(Hot / Cold / append-only) 리포트.

저장소 전체에 `git log` 를 한 번만 실행해 파일별 수정 이력을 집계하고, 정돈(분리·
슬림화) 작업의 시작점이 되는 인사이트를 Markdown 또는 JSON 으로 출력한다.
CI 에서 수정의 valid/invalid 를 판정하는 검증기가 아니라 기준선 리포트다.

- Hot 후보: 수정 커밋이 `--hot-min`(기본 4) 이상이고 append-only 예외가 아닌 파일
- append-only 예외: 수정 커밋이 2회 이상이고 삭제 줄이 0줄인 파일(Hot 분리 제외)
- Cold 후보: 생성 뒤 한 번도 수정되지 않은 파일(커밋 1회)
- 트리거 대상 경로: 어떤 경로의 수정을 보고 이 기준선을 다시 보는지(`TRIGGER_PATHS`)

사용:
  python3 ai/analytics/churn-baseline/churn_baseline.py [--rev HEAD] [--scope ai]...
종료 코드: 0 성공, 2 사용법 오류, 3 git 조회·검증 실패
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field

DEFAULT_REV = "HEAD"
DEFAULT_SCOPE = ("ai",)
DEFAULT_HOT_MIN = 4
DEFAULT_TOP = 10

# 어떤 경로의 수정을 트리거 대상으로 보는지: (경로 패턴, 이유)
TRIGGER_PATHS = (
    ("ai/*.md", "운영 규칙·판단 기준 문서 — 규칙 본문과 날짜 박힌 상태가 섞이면 Hot 이 된다"),
    ("ai/playbooks/*/README.md", "플레이북 진입점 — 실측·상태 표가 본문에 섞이는지 본다"),
    ("ai/playbooks/*/MEASUREMENTS.md", "실측 기준선 — 날짜가 박힌 수치만 갱신되어야 한다"),
    ("ai/agents/*.md", "에이전트 등록부 — 헤더·동작 규칙이 자주 바뀌는지 본다"),
    ("ai/skills/*/SKILL.md", "스킬 후보 — 지혜 추출 대상"),
    ("ai/analytics/**", "분석 도구"),
    ("ai/automation/**", "자동화·가드레일"),
    ("ai/tests/**", "계약·회귀 테스트"),
)


class GitError(RuntimeError):
    """git 명령이 실패했거나 대상이 git 저장소가 아닐 때."""


@dataclass
class FileStats:
    path: str
    commits: int = 0
    created: str = ""
    last_modified: str = ""
    additions: int = 0
    deletions: int = 0
    rewrite_commits: int = 0
    binary_commits: int = 0
    in_head: bool = True

    @property
    def append_only(self) -> bool:
        """수정 커밋이 2회 이상이고 삭제 줄이 0줄인 '단순 추가형' 예외."""
        return self.commits >= 2 and self.deletions == 0

    @property
    def del_ratio(self) -> float:
        total = self.additions + self.deletions
        return (self.deletions / total) if total else 0.0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["append_only"] = self.append_only
        data["del_ratio"] = round(self.del_ratio, 4)
        return data


@dataclass
class Analysis:
    rev: str
    scopes: tuple[str, ...]
    since: str | None
    hot_min: int
    top: int
    commit_count: int
    files: list[FileStats] = field(default_factory=list)

    def hot(self) -> list[FileStats]:
        picked = [
            f for f in self.files
            if f.in_head and f.commits >= self.hot_min and not f.append_only
        ]
        return sorted(picked, key=lambda f: (-f.commits, f.path))

    def append_only(self) -> list[FileStats]:
        picked = [f for f in self.files if f.append_only]
        return sorted(picked, key=lambda f: (-f.commits, f.path))

    def cold(self) -> list[FileStats]:
        picked = [f for f in self.files if f.in_head and f.commits == 1]
        return sorted(picked, key=lambda f: f.path)

    def trigger_counts(self) -> list[dict]:
        counts = []
        for pattern, reason in TRIGGER_PATHS:
            rx = glob_regex(pattern)
            matched = sum(1 for f in self.files if f.in_head and rx.match(f.path))
            counts.append({"pattern": pattern, "reason": reason, "matched": matched})
        return counts

    def to_dict(self) -> dict:
        return {
            "rev": self.rev,
            "scopes": list(self.scopes),
            "since": self.since,
            "hot_min": self.hot_min,
            "top": self.top,
            "commit_count": self.commit_count,
            "file_count": len(self.files),
            "in_head_count": sum(1 for f in self.files if f.in_head),
            "deleted_count": sum(1 for f in self.files if not f.in_head),
            "hot": [f.to_dict() for f in self.hot()],
            "append_only": [f.to_dict() for f in self.append_only()],
            "cold_count": len(self.cold()),
            "cold": [f.to_dict() for f in self.cold()],
            "trigger_paths": self.trigger_counts(),
        }


def glob_regex(pattern: str) -> re.Pattern:
    """`*` 는 `/` 를 넘지 않고 `**` 는 `/` 를 넘는 경로 패턴 정규식."""
    out = ["^"]
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "*":
            if i + 1 < len(pattern) and pattern[i + 1] == "*":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
        i += 1
    out.append("$")
    return re.compile("".join(out))


def _git(args: list[str], cwd: str | None) -> str:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise GitError(detail[-1] if detail else f"git 종료 코드 {proc.returncode}")
    return proc.stdout


def _parse_log(text: str) -> tuple[int, dict[str, FileStats]]:
    records = text.split("\x1e")
    commit_count = 0
    files: dict[str, FileStats] = {}
    for record in records:
        if not record.strip():
            continue
        head, _, body = record.partition("\n")
        hash_and_date = head.split("\x1f")
        if len(hash_and_date) != 2:
            continue
        date = hash_and_date[1].strip()[:10]
        if not date:
            continue
        commit_count += 1
        seen_in_commit = set()
        for line in body.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t", 2)
            if len(parts) != 3:
                continue
            adds, dels, path = parts
            stat = files.setdefault(path, FileStats(path=path))
            if path not in seen_in_commit:
                stat.commits += 1
                seen_in_commit.add(path)
            if not stat.created or date < stat.created:
                stat.created = date
            if not stat.last_modified or date > stat.last_modified:
                stat.last_modified = date
            if adds == "-" or dels == "-":
                stat.binary_commits += 1
                continue
            added = int(adds)
            deleted = int(dels)
            stat.additions += added
            stat.deletions += deleted
            if deleted > 0:
                stat.rewrite_commits += 1
    return commit_count, files


def analyze(
    rev: str = DEFAULT_REV,
    scopes: tuple[str, ...] = DEFAULT_SCOPE,
    since: str | None = None,
    hot_min: int = DEFAULT_HOT_MIN,
    top: int = DEFAULT_TOP,
    cwd: str | None = None,
) -> Analysis:
    if not scopes:
        scopes = DEFAULT_SCOPE
    try:
        _git(["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], cwd)
    except GitError as exc:
        raise GitError(f"대상 커밋을 찾을 수 없다: {rev} ({exc})") from exc

    log_args = [
        "log", rev, "--no-merges", "--no-renames",
        "--format=\x1e%H\x1f%ad", "--date=short", "--numstat",
    ]
    if since:
        log_args.append(f"--since={since}")
    log_args += ["--", *scopes]
    commit_count, files = _parse_log(_git(log_args, cwd))

    head_args = ["ls-tree", "-r", "--name-only", "-z", rev, "--", *scopes]
    head_files = {p for p in _git(head_args, cwd).split("\0") if p}
    for path, stat in files.items():
        stat.in_head = path in head_files

    return Analysis(
        rev=rev,
        scopes=tuple(scopes),
        since=since,
        hot_min=hot_min,
        top=top,
        commit_count=commit_count,
        files=[files[p] for p in sorted(files)],
    )


def _fmt_churn(stat: FileStats) -> str:
    return f"+{stat.additions}/-{stat.deletions}"


def render_markdown(analysis: Analysis) -> str:
    hot = analysis.hot()
    append_only = analysis.append_only()
    cold = analysis.cold()
    scope_label = ", ".join(f"`{s}`" for s in analysis.scopes)
    lines: list[str] = []
    lines.append(f"# churn baseline — `{analysis.rev}` (scope: {scope_label})")
    lines.append("")
    lines.append("> `git log` 한 번으로 뽑은 파일별 수정 빈도 기준선이다. CI 판정기가 아니라 정돈(분리·슬림화)의 시작점이다.")
    lines.append("")
    lines.append("## 요약")
    lines.append("")
    lines.append("| 항목 | 결과 |")
    lines.append("| --- | ---: |")
    lines.append(f"| 커밋(머지 제외) | {analysis.commit_count} |")
    lines.append(f"| 분석 파일 | {len(analysis.files)} (HEAD 존재 {sum(1 for f in analysis.files if f.in_head)}, 삭제 {sum(1 for f in analysis.files if not f.in_head)}) |")
    lines.append(f"| Hot 후보 (`commits >= {analysis.hot_min}`, append-only 제외) | {len(hot)} |")
    lines.append(f"| `append-only` 예외 (`commits >= 2`, 삭제 0줄) | {len(append_only)} |")
    lines.append(f"| Cold 후보 (생성 뒤 0회 수정, `commits == 1`) | {len(cold)} |")
    if analysis.since:
        lines.append(f"| `--since` | {analysis.since} |")
    lines.append("")

    lines.append(f"## Hot 후보 (상위 {analysis.top}개)")
    lines.append("")
    if hot:
        lines.append("| # | 파일 | commits | created~last | +/− | rewrite 커밋 | del 비율 |")
        lines.append("| ---: | --- | ---: | --- | --- | ---: | ---: |")
        for i, stat in enumerate(hot[: analysis.top], start=1):
            lines.append(
                f"| {i} | `{stat.path}` | {stat.commits} | {stat.created}~{stat.last_modified} "
                f"| {_fmt_churn(stat)} | {stat.rewrite_commits} | {stat.del_ratio * 100:.1f}% |"
            )
    else:
        lines.append(f"없음 (`--hot-min {analysis.hot_min}` 이상 수정된 파일이 없다).")
    lines.append("")

    lines.append("## `append-only` 예외 (Hot 분리 제외)")
    lines.append("")
    if append_only:
        lines.append("| 파일 | commits | +/− |")
        lines.append("| --- | ---: | --- |")
        for stat in append_only[: analysis.top]:
            lines.append(f"| `{stat.path}` | {stat.commits} | {_fmt_churn(stat)} |")
    else:
        lines.append("없음.")
    lines.append("")

    lines.append("## Cold 후보 (생성 뒤 0회 수정)")
    lines.append("")
    if cold:
        lines.append(f"총 {len(cold)}개. 상위 {analysis.top}개만 나열한다.")
        lines.append("")
        lines.append("| 파일 | created | +/− |")
        lines.append("| --- | --- | --- |")
        for stat in cold[: analysis.top]:
            lines.append(f"| `{stat.path}` | {stat.created} | {_fmt_churn(stat)} |")
    else:
        lines.append("없음.")
    lines.append("")
    lines.append("> Cold 는 지우거나 `legacy` 로 옮기는 판정이 아니다. 링크·테스트 참조 여부는 이 스크립트가 보지 않는다.")
    lines.append("")

    lines.append("## 트리거 대상 경로")
    lines.append("")
    lines.append("이 경로 패턴에 해당하는 파일이 바뀌면 정돈 작업에서 이 기준선을 다시 본다.")
    lines.append("")
    lines.append("| 경로 패턴 | 트리거 이유 | 현재 일치 파일 |")
    lines.append("| --- | --- | ---: |")
    for item in analysis.trigger_counts():
        lines.append(f"| `{item['pattern']}` | {item['reason']} | {item['matched']} |")
    lines.append("")
    return "\n".join(lines)


def render_trigger_paths() -> str:
    lines = ["| 경로 패턴 | 트리거 이유 |", "| --- | --- |"]
    for pattern, reason in TRIGGER_PATHS:
        lines.append(f"| `{pattern}` | {reason} |")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="churn_baseline.py",
        description="git log 한 번으로 Hot / Cold / append-only churn 기준선을 출력한다.",
    )
    parser.add_argument("--rev", default=DEFAULT_REV, help="분석할 커밋·범위 (기본 HEAD)")
    parser.add_argument(
        "--scope", action="append", metavar="PATHSPEC",
        help="분석할 경로 pathspec (여러 번 지정 가능, 기본 ai)",
    )
    parser.add_argument("--since", default=None, help="이 날짜 이후 커밋만 본다 (git --since, YYYY-MM-DD)")
    parser.add_argument("--hot-min", type=int, default=DEFAULT_HOT_MIN, help="Hot 후보 최소 수정 커밋 수 (기본 4)")
    parser.add_argument("--top", type=int, default=DEFAULT_TOP, help="표에 나열할 최대 행 수 (기본 10)")
    parser.add_argument("--json", action="store_true", help="Markdown 대신 JSON 으로 출력")
    parser.add_argument("--trigger-paths", action="store_true", help="트리거 대상 경로 표만 출력하고 끝낸다")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.hot_min < 2:
        parser.error("--hot-min 은 2 이상이어야 한다")
    if args.top < 1:
        parser.error("--top 은 1 이상이어야 한다")
    if args.trigger_paths:
        sys.stdout.write(render_trigger_paths())
        return 0
    scopes = tuple(args.scope) if args.scope else DEFAULT_SCOPE
    try:
        analysis = analyze(
            rev=args.rev, scopes=scopes, since=args.since,
            hot_min=args.hot_min, top=args.top,
        )
    except GitError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(analysis.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(render_markdown(analysis))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
