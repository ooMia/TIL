#!/usr/bin/env python3
"""ai/RECORDS.md 가 약속한 형식을 지키는지 검사한다. 네트워크와 비공개 저장소에 접근하지 않는다.

사용: python3 ai/scripts/check-records.py [파일 [기준 폴더]]
      파일의 기본값은 ai/RECORDS.md, 상대 링크를 푸는 기준 폴더의 기본값은 ai/ 다.
종료 코드: 0 통과, 1 위반 있음, 3 파일을 읽지 못함. 파일은 바꾸지 않는다.

- 표: `## 기록이 있는 곳` 과 `## 작업` 아래의 표만 본다. 열 이름과 순서가 PLACE, WORK 와 같고 빈 칸이 없어야 한다.
- 이름: 곳, id, 작업 이름, 다른 이름이 서로 겹치지 않아야 한다. 대소문자와 공백은 구분하지 않는다.
- 기록: `종류: 위치 · 위치` 를 `<br>` 로 잇는다. 종류는 문서의 `**종류:**` 줄에 있는 것만 쓴다.
  위치는 링크이거나, 공개가 아닌 곳의 이름(백틱)이다. 뒤에 `(확인 안 함)` 을 붙일 수 있다.
- 링크: 상대 링크는 파일이 있어야 한다. 외부 링크는 공개인 곳의 주소로 시작해야 하고,
  비공개인 곳과 이름이 같은 저장소를 가리키면 안 된다.
- 한계: 외부 링크가 지금 열리는지, 상대 링크의 앵커가 있는지는 보지 않는다. 직접 열어 본 날짜를 `확인` 칸에 적는다.
  표에 이름이 없는 비공개 저장소로 가는 링크는 알아내지 못한다.
"""
import datetime
import os
import re
import sys

PLACE = ["곳", "담긴 기록", "여는 사람", "위치", "확인"]
WORK = ["작업", "id", "다른 이름", "기록", "확인"]
ACCESS = ("공개", "비공개", "닫힘")
UNCHECKED = "확인 안 함"
LINK = re.compile(r"\[([^\[\]]+)\]\(([^()\s]+)\)")
TARGET = re.compile(rf"(?:{LINK.pattern}|`([^`]+)`)(?: \({UNCHECKED}\))?")
LEAKS = (
    (re.compile(r"[\w.+-]+@[\w-]+\.\w"), "이메일 주소"),
    (re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"), "IP 주소"),
    (re.compile(r"(?:^|[\s`(])(?:~|/home|/Users|/mnt|/root)/|\b[A-Za-z]:\\"), "개인 경로"),
)


def key(name):
    return "".join(name.split()).casefold()


def tables(lines):
    """(구역 제목, 줄 번호, 칸 목록)을 차례로 준다. 구분선은 뺀다."""
    section = ""
    for number, line in enumerate(lines, 1):
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("|") and not re.fullmatch(r"\|(\s*:?-+:?\s*\|)+", line):
            yield section, number, [cell.strip() for cell in line.strip("|").split("|")]


class Checker:
    def __init__(self, text, base):
        self.lines = text.splitlines()
        self.base = base
        self.errors = []
        self.places = {}  # 곳 이름 -> 여는 사람
        self.prefixes = []  # 공개인 곳의 외부 주소
        self.names = {}  # 정규화한 이름 -> 처음 나온 줄
        self.works = 0

    def error(self, number, message):
        self.errors.append((number, message))

    def unique(self, number, name):
        first = self.names.setdefault(key(name), number)
        if first != number:
            self.error(number, f"이름이 {first}번째 줄과 겹친다: {name}")

    def date(self, number, cell):
        value = cell[len(UNCHECKED):].strip() if cell.startswith(UNCHECKED) else cell
        try:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", value, re.ASCII):
                raise ValueError
            datetime.date.fromisoformat(value)
        except ValueError:
            self.error(number, "확인 칸은 `YYYY-MM-DD` 또는 `확인 안 함 YYYY-MM-DD` 다")

    def link(self, number, url):
        if "://" not in url:
            path = os.path.join(self.base, url.split("#")[0])
            if not os.path.exists(path):
                self.error(number, f"상대 링크의 파일이 없다: {url}")
            return
        if "?" in url or not any(
            url == prefix or url.startswith(prefix.rstrip("/") + "/") for prefix in self.prefixes
        ):
            self.error(number, f"공개인 곳의 주소가 아니다: {url}")
        repo = re.match(r"https://github\.com/[^/]+/([^/#]+)", url)
        if repo and self.closed(repo.group(1)):
            self.error(number, f"비공개인 곳은 링크하지 않고 이름만 적는다: {url}")

    def closed(self, name):
        return any(key(p) == key(name) and a != "공개" for p, a in self.places.items())

    def place(self, number, cells):
        name, _, access, where, checked = cells
        plain = name.strip("`")
        if name != f"`{plain}`":
            self.error(number, "곳의 이름은 백틱으로 감싼다")
        if key(plain) in map(key, self.places):
            self.error(number, f"같은 곳이 두 번 나온다: {plain}")
        self.places[plain] = access
        links = [url for _, url in LINK.findall(where)]
        if access not in ACCESS:
            self.error(number, f"여는 사람은 {', '.join(ACCESS)} 가운데 하나다")
        elif access == "공개":
            if not links:
                self.error(number, "공개인 곳에는 링크가 있어야 한다")
            self.prefixes += [url for url in links if url.startswith("https://")]
            for url in links:
                self.link(number, url)
        elif links or "://" in where:
            self.error(number, "공개가 아닌 곳에는 링크를 두지 않는다")
        self.date(number, checked)

    def work(self, number, cells, kinds):
        name, ident, others, records, checked = cells
        self.works += 1
        plain = ident.strip("`")
        if not re.fullmatch(r"`[a-z0-9]+(-[a-z0-9]+)*`", ident):
            self.error(number, "id 는 백틱 안의 영문 소문자, 숫자, 하이픈이다")
        for each in [name, plain] + [other.strip() for other in others.split(",")]:
            if not each:
                self.error(number, "다른 이름에 빈 항목이 있다")
            else:
                self.unique(number, each)
        seen = set()
        for record in records.split("<br>"):
            kind, colon, targets = record.partition(": ")
            if not colon or kind not in kinds:
                self.error(number, f"`종류: 위치` 가 아니거나 없는 종류다: {record[:40]}")
                continue
            if kind in seen:
                self.error(number, f"같은 종류가 두 번 나온다: {kind}")
            seen.add(kind)
            for target in targets.split(" · "):
                match = TARGET.fullmatch(target)
                if not match:
                    self.error(number, f"위치는 링크나 백틱으로 감싼 곳의 이름이다: {target[:60]}")
                elif match.group(2):
                    self.link(number, match.group(2))
                elif match.group(3) not in self.places:
                    self.error(number, f"표에 없는 곳이다: {match.group(3)}")
                elif not self.closed(match.group(3)):
                    self.error(number, f"공개인 곳은 이름 대신 링크로 적는다: {match.group(3)}")
        self.date(number, checked)

    def run(self):
        kinds = []
        for line in self.lines:
            if line.startswith("**종류:** "):
                kinds = [kind.strip() for kind in line[len("**종류:** "):].split(",")]
        if not kinds:
            self.error(1, "`**종류:**` 줄이 없다")
        expected = {"기록이 있는 곳": PLACE, "작업": WORK}
        rows = {section: [] for section in expected}
        header = 0  # 표가 이어지는 동안의 마지막 줄 번호
        for section, number, cells in tables(self.lines):
            if section not in expected:
                continue
            starts = number > header + 2 or not header
            header = number
            if starts:
                if cells != expected[section]:
                    self.error(number, f"열은 {' | '.join(expected[section])} 이다")
            elif len(cells) != len(expected[section]):
                self.error(number, f"칸이 {len(expected[section])}개가 아니다")
            elif not all(cells):
                self.error(number, "빈 칸이 있다")
            else:
                rows[section].append((number, cells))
        # 작업 줄이 곳의 이름을 쓰므로 곳을 먼저 읽는다.
        for number, cells in rows["기록이 있는 곳"]:
            self.place(number, cells)
        for number, cells in rows["작업"]:
            self.work(number, cells, kinds)
        for section in expected:
            if not rows[section]:
                self.error(1, f"`## {section}` 표에 읽을 수 있는 줄이 없다")
        for number, line in enumerate(self.lines, 1):
            for pattern, what in LEAKS:
                if pattern.search(line):
                    self.error(number, f"공개 문서에 둘 수 없는 {what}가 있다")
        return sorted(self.errors)


def main(args):
    # Windows 기본 코드 페이지에서도 한글 메시지가 깨지거나 예외로 끝나지 않게 한다.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    name = args[0] if args else os.path.join(root, "RECORDS.md")
    base = args[1] if len(args) > 1 else root
    try:
        with open(name, encoding="utf-8-sig") as file:
            text = file.read()
    except (OSError, UnicodeDecodeError) as error:
        print(f"오류: {name} 을 읽지 못했다: {error}", file=sys.stderr)
        return 3
    checker = Checker(text, base)
    errors = checker.run()
    for number, message in errors:
        print(f"{name}:{number}: {message}", file=sys.stderr)
    print(
        f"{'실패' if errors else '통과'}: 곳 {len(checker.places)}개, "
        f"작업 {checker.works}개, 위반 {len(errors)}개"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
