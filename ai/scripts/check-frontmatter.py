#!/usr/bin/env python3
"""md 파일의 YAML frontmatter 가 어느 YAML 파서에서나 적은 그대로 읽히는지 검사한다.

사용: python3 ai/scripts/check-frontmatter.py [파일...]
      인자가 없으면 이 저장소에서 git 이 아는 모든 *.md 를 본다(커밋 전 새 파일 포함, ignore 제외).
종료 코드: 0 통과, 1 위반 있음, 3 파일이나 저장소를 읽지 못함. 파일은 바꾸지 않는다.

- 대상: 첫 줄이 `---` 인 파일의 다음 `---` 까지. 본문과 frontmatter 없는 문서는 보지 않는다.
- 의존성: 표준 라이브러리만으로 판정하므로 PyYAML 이 없어도 동작한다. PyYAML 이 있으면
  safe_load 로 한 번 더 확인하고, 거기서 실패해도 위반이다(예: 없는 시각처럼 드문 값).
  어느 쪽으로 돌았는지 마지막 줄에 적는다.
- 허용 문법: 키-값, 들여쓴 매핑, `- ` 목록, 한 줄 따옴표, 블록 스칼라(`>-`, `|` 등), 빈 `[]`·`{}`, 주석.
  그 밖의 문법은 올바른 YAML 이어도 막는다(예: `[a, b]`, 따옴표 없이 여러 줄로 이은 값, 앵커, 태그).
  문장이 조용히 목록이나 주석으로 바뀌는 것과 구분할 수 없기 때문이다.
- 한계: CI 는 ai/ 와 최상위 파일만 체크아웃한다. 체크아웃되지 않은 md 는 건너뛴 수로 알린다.
"""
import datetime
import os
import re
import subprocess
import sys

try:
    import yaml
except ImportError:
    yaml = None

KEY = re.compile(r"([^\W\d][\w.-]*):(?:\s+(.*))?$")
DOUBLE = re.compile(
    r'"(?:[^"\\]|\\(?:[0abtnvfre "/\\N_LP]|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}))*"'
)
SINGLE = re.compile(r"'(?:[^']|'')*'")
BLOCK_HEADER = re.compile(r"[|>][+-]?(?:\s+#.*)?$")
AFTER_VALUE = re.compile(r"\s*$|\s+#")
CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x84\x86-\x9f\u2028\u2029\ufeff\ufffe\uffff]")
QUOTE_HINT = "값을 큰따옴표로 감싸거나 `>-` 블록으로 적는다"


class Violation(Exception):
    def __init__(self, line, message):
        super().__init__(message)
        self.line = line


class Parser:
    """허용 문법만 받는 재귀 하강 검사기. lines 는 (파일 기준 줄 번호, 내용) 목록이다."""

    def __init__(self, lines):
        self.lines = lines
        self.pos = 0

    def peek(self):
        """빈 줄과 주석을 넘기고 다음 줄의 (번호, 들여쓰기, 내용)을 준다. 끝이면 None."""
        while self.pos < len(self.lines):
            number, text = self.lines[self.pos]
            body = text.lstrip(" ")
            if body.strip() and not body.startswith("#"):
                return number, len(text) - len(body), body.rstrip()
            self.pos += 1
        return None

    def document(self):
        first = self.peek()
        if first is None:
            return
        number, indent, body = first
        if indent or not KEY.match(body):
            raise Violation(number, "최상위는 들여쓰지 않은 `키: 값` 이어야 한다")
        self.mapping(0)

    def mapping(self, indent):
        seen = set()
        while True:
            line = self.peek()
            if line is None or line[1] < indent:
                return
            number, column, body = line
            if column > indent:
                raise Violation(number, "들여쓰기가 앞줄과 맞지 않는다. 긴 값은 `>-` 블록으로 적는다")
            match = KEY.match(body)
            if not match:
                if indent and body.startswith("-"):
                    return  # 바깥 목록의 다음 항목. 아니면 바깥에서 위반으로 잡힌다.
                raise Violation(number, "`키: 값` 형식이 아니다. 콜론 뒤에는 공백을 둔다")
            key, value = match.groups()
            if key in seen:
                raise Violation(number, "같은 키가 두 번 나온다")
            seen.add(key)
            self.pos += 1
            self.value(number, value or "", indent, in_mapping=True)

    def sequence(self, indent):
        while True:
            line = self.peek()
            if line is None or line[1] < indent:
                return
            number, column, body = line
            if column > indent:
                raise Violation(number, "들여쓰기가 앞줄과 맞지 않는다")
            if not re.match(r"-(\s|$)", body):
                return
            item = body[1:].lstrip()
            if KEY.match(item):
                # `- 키: 값` 은 `- ` 를 공백으로 바꿔 한 단계 안쪽의 매핑으로 읽는다.
                inner = column + len(body) - len(item)
                self.lines[self.pos] = (number, " " * inner + item)
                self.mapping(inner)
            else:
                self.pos += 1
                self.value(number, item, indent, in_mapping=False)

    def value(self, number, text, indent, in_mapping):
        if not text or text.startswith("#"):
            self.nested(indent, in_mapping)
        elif BLOCK_HEADER.match(text):
            self.block_scalar(indent)
        else:
            check_scalar(number, text)

    def nested(self, indent, in_mapping):
        line = self.peek()
        if line is None:
            return
        _, column, body = line
        is_item = re.match(r"-(\s|$)", body)
        if is_item and (column > indent or (in_mapping and column == indent)):
            self.sequence(column)
        elif column > indent:
            self.mapping(column)

    def block_scalar(self, parent):
        indent = None
        blank = 0
        while self.pos < len(self.lines):
            number, text = self.lines[self.pos]
            column = len(text) - len(text.lstrip(" "))
            if not text.strip(" "):
                blank = max(blank, column)
            elif column <= parent:
                return
            elif indent is None:
                if blank > column:
                    raise Violation(number, "블록 앞 빈 줄이 내용보다 깊게 들여써져 있다")
                indent = column
            elif column < indent:
                if text.lstrip(" ").startswith("#"):
                    return
                raise Violation(number, "블록 안의 들여쓰기가 첫 줄보다 얕다")
            self.pos += 1


def check_scalar(number, text):
    if text[0] in "\"'":
        match = (DOUBLE if text[0] == '"' else SINGLE).match(text)
        if not match:
            raise Violation(number, "따옴표가 같은 줄에서 닫히지 않았거나 이스케이프가 잘못됐다")
        if not AFTER_VALUE.match(text, match.end()):
            raise Violation(number, "닫는 따옴표 뒤에 글자가 남았다. 안쪽 따옴표는 이스케이프한다")
        return
    if re.match(r"(\[\]|\{\})\s*$", text):
        return
    if text == "=" or text[0] in ",[]{}#&*!|>%@`" or re.match(r"[-?:](\s|$)", text):
        raise Violation(number, "따옴표 없는 값이 YAML 특수문자로 시작한다. " + QUOTE_HINT)
    if re.search(r":(\s|$)", text):
        raise Violation(number, "따옴표 없는 값에 `: ` 이 있거나 값이 콜론으로 끝난다. " + QUOTE_HINT)
    if re.search(r"\s#", text):
        raise Violation(number, "따옴표 없는 값의 ` #` 뒤는 주석으로 잘린다. " + QUOTE_HINT)
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text, re.ASCII):
        try:
            datetime.date.fromisoformat(text)
        except ValueError:
            raise Violation(number, "없는 날짜다") from None


def check_text(text):
    """frontmatter 가 있으면 True, 없으면 False. 위반이면 Violation."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0].rstrip() != "---":
        return False
    end = next((i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)
    if end is None:
        raise Violation(1, "첫 줄 `---` 를 닫는 `---` 가 없다")
    body = lines[1:end]
    for number, line in enumerate(body, 2):
        if CONTROL.search(line):
            raise Violation(number, "탭이나 제어 문자가 있다. 공백으로 바꾼다")
    Parser(list(enumerate(body, 2))).document()
    if yaml is not None:
        try:
            yaml.safe_load("\n".join(body))
        except (yaml.YAMLError, ValueError) as error:
            mark = getattr(error, "problem_mark", None)
            raise Violation(mark.line + 2 if mark else 1, "PyYAML 이 읽지 못한다") from error
    return True


def repository_files():
    def git(*args):
        return subprocess.run(
            ["git", "-C", *args], check=True, stdout=subprocess.PIPE
        ).stdout.decode("utf-8")

    here = os.path.dirname(os.path.abspath(__file__))
    root = git(here, "rev-parse", "--show-toplevel").rstrip("\r\n")
    listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    names = sorted({name for name in listed.split("\0") if name.lower().endswith(".md")})
    present = [name for name in names if os.path.isfile(os.path.join(root, name))]
    return root, present, len(names) - len(present)


def main(args):
    # Windows 기본 코드 페이지에서도 한글 메시지가 깨지거나 예외로 끝나지 않게 한다.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    root, skipped = "", 0
    try:
        if args:
            names = args
        else:
            root, names, skipped = repository_files()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"오류: git 으로 md 목록을 가져오지 못했다: {error}", file=sys.stderr)
        return 3
    found = violations = 0
    for name in names:
        try:
            with open(os.path.join(root, name), encoding="utf-8-sig", newline="") as file:
                text = file.read()
        except (OSError, UnicodeDecodeError) as error:
            print(f"오류: {name} 을 읽지 못했다: {error}", file=sys.stderr)
            return 3
        try:
            found += check_text(text)
        except Violation as violation:
            found += 1
            violations += 1
            print(f"{name}:{violation.line}: {violation}", file=sys.stderr)
    engine = f"표준 라이브러리 + PyYAML {yaml.__version__}" if yaml else "표준 라이브러리(PyYAML 없음)"
    print(
        f"{'실패' if violations else '통과'}: md {len(names)}개, frontmatter {found}개, "
        f"위반 {violations}개, 체크아웃되지 않아 건너뜀 {skipped}개, 판정 {engine}"
    )
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
