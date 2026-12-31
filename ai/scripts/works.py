#!/usr/bin/env python3
"""ai/works/<id>.yaml 에 적은 작업 기록을 검사하고, 읽기 쉬운 목록 ai/RECORDS.md 를 만든다.

사용: python3 ai/scripts/works.py check [폴더]   형식을 검사한다. 파일은 바꾸지 않는다.
      python3 ai/scripts/works.py build [폴더]   검사를 통과하면 목록을 다시 만든다.
      폴더의 기본값은 ai/works, 목록은 그 폴더와 나란한 RECORDS.md 다.
종료 코드: 0 통과(경고가 있어도 0), 1 위반 있음, 2 사용법이 틀림, 3 파일을 읽거나 쓰지 못함.

- 네트워크와 비공개 저장소에 접근하지 않는다. 외부 링크가 지금 열리는지는 `checked` 날짜로만 남긴다.
- 위반: 파일 하나만 보고 알 수 있는 잘못과, 겹치는 제목. 필드의 뜻은 ai/works/README.md 가 기준이다.
- 경고: 여러 파일이 함께 병합돼야 풀리는 것(낡은 목록, 겹치는 다른 이름, 아직 없는 related 등).
  작업 파일만 더하는 PR 이 목록이나 다른 PR 때문에 막히지 않게 하려는 것이다.
- 비밀값 검사는 흔한 모양만 잡는다. 통과했다고 안전하다는 뜻은 아니다.
- 의존성: 표준 라이브러리만 쓴다. YAML 은 스키마에 필요한 문법만 읽는다. 키-값, `- ` 목록, `[a, b]`, `{a: b}`,
  따옴표, 주석을 받고, 여러 줄 문자열과 앵커, 태그는 막는다.
"""
import datetime
import json
import os
import re
import sys
from urllib.parse import parse_qsl, unquote, urlsplit

TYPES = {"software": "소프트웨어", "problem-solving": "문제 해결"}
KINDS = {"code": "코드", "article": "글", "decision": "결정", "experiment": "실험·측정",
         "document": "문서", "note": "메모·대화"}
# 목록에서 묶음 제목으로 보여 줄 말. 여기에 없는 값도 쓸 수 있고, 그때는 값을 그대로 보여 준다.
FIELDS = {"agents": "AI 에이전트", "infra": "인프라", "security": "보안", "publishing": "글과 발행", "voice": "음성과 아바타",
          "web3": "Web3", "java": "Java", "web": "웹", "mobile": "모바일", "learning": "학습", "unsorted": "미분류"}
REQUIRED = ("id", "title", "type", "fields", "summary", "records")
OPTIONAL = ("aliases", "period", "related")
RECORD = ("title", "kind", "url", "private", "checked")
SECRET_KEYS = re.compile(r"(?i)^(.*[-_])?(token|sig|signature|key|apikey|secret|password|passwd|pwd|auth|code|"
                         r"session|credential|expires|policy)$")
LEAKS = (
    (re.compile(r"gh[pousr]_\w{20}|github_pat_\w{20}|\bsk-[\w-]{20}|\bAKIA[0-9A-Z]{16}|\bxox[abprs]-\w|"
                r"\beyJ[\w-]{10,}\.[\w-]{10}|-----BEGIN "), "비밀값"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]"), "이메일 주소"),
    (re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"), "IP 주소"),
    (re.compile(r"(?:^|[\s`(])(?:~|/home|/Users|/mnt|/root)/|\b[A-Za-z]:\\"), "개인 경로"),
)


class Invalid(Exception):
    pass


# --- YAML 읽기 ---
def strip_comment(text):
    """따옴표 밖의 ` #` 뒤를 지운다."""
    quote = ""
    i = 0
    while i < len(text):
        char = text[i]
        if quote:
            if quote == '"' and char == "\\":
                i += 1
            elif char == quote:
                quote = ""
        elif char in "\"'" and (i == 0 or text[i - 1] in " [{,"):
            quote = char
        elif char == "#" and (i == 0 or text[i - 1] == " "):
            return text[:i].rstrip()
        i += 1
    if quote:
        raise Invalid("따옴표가 같은 줄에서 닫히지 않았다")
    return text.rstrip()


def split_flow(text):
    """`a, "b, c"` 를 따옴표 밖의 쉼표로 나눈다."""
    parts = re.findall(r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^,])+""", text)
    return [part.strip() for part in parts if part.strip()]


def scalar(text):
    if text in ("", "null", "~", "Null", "NULL"):
        return None
    if text[0] == '"':
        try:
            return json.loads(text)
        except ValueError:
            raise Invalid(f"큰따옴표 문자열을 읽지 못한다: {text[:40]}") from None
    if text[0] == "'":
        if not re.fullmatch(r"'(?:[^']|'')*'", text):
            raise Invalid(f"작은따옴표 문자열을 읽지 못한다: {text[:40]}")
        return text[1:-1].replace("''", "'")
    if text[0] == "[":
        if text[-1] != "]":
            raise Invalid("`[ ]` 목록은 한 줄에 적는다")
        return [scalar(part) for part in split_flow(text[1:-1])]
    if text[0] == "{":
        if text[-1] != "}":
            raise Invalid("`{ }` 묶음은 한 줄에 적는다")
        return dict(pair(part) for part in split_flow(text[1:-1]))
    if text[0] in "&*!|>%@`" or re.search(r":(\s|$)", text):
        raise Invalid(f"값을 큰따옴표로 감싼다: {text[:40]}")
    return {"true": True, "false": False}.get(text.lower(), text)


def pair(text):
    match = re.match(r"([A-Za-z_][\w-]*):(?:\s+(.*))?$", text)
    if not match:
        raise Invalid(f"`키: 값` 형식이 아니다: {text[:40]}")
    return match.group(1), scalar((match.group(2) or "").strip())


def parse(text):
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        if "\t" in line:
            raise Invalid(f"{number}번째 줄에 탭이 있다")
        try:
            body = strip_comment(line)
        except Invalid as error:
            raise Invalid(f"{number}번째 줄: {error}") from None
        if body.strip() and body.strip() != "---":
            lines.append((number, len(body) - len(body.lstrip()), body.strip()))
    value, rest = block(lines, 0)
    if rest < len(lines):
        raise Invalid(f"{lines[rest][0]}번째 줄의 들여쓰기가 맞지 않는다")
    if not isinstance(value, dict):
        raise Invalid("최상위는 `키: 값` 이어야 한다")
    return value


def block(lines, at):
    """같은 들여쓰기의 목록이나 묶음 하나를 읽고 (값, 다음 위치)를 준다."""
    if at >= len(lines):
        return {}, at
    indent = lines[at][1]
    is_list = re.match(r"-(\s|$)", lines[at][2])
    result = [] if is_list else {}
    while at < len(lines) and lines[at][1] == indent:
        number, _, body = lines[at]
        try:
            if bool(re.match(r"-(\s|$)", body)) != bool(is_list):
                if not is_list:
                    raise Invalid("목록과 `키: 값` 이 섞였다")
                break
            if is_list:
                item = body[1:].lstrip()
                if re.match(r"[A-Za-z_][\w-]*:(\s|$)", item):
                    lines[at] = (number, indent + len(body) - len(item), item)
                    value, at = block(lines, at)
                else:
                    value, at = scalar(item), at + 1
                result.append(value)
                continue
            key, value = pair(body)
            at += 1
            if value is None and body.endswith(":") and at < len(lines):
                deeper = lines[at][1] > indent
                if deeper or (lines[at][1] == indent and re.match(r"-(\s|$)", lines[at][2])):
                    value, at = block(lines, at)
            if key in result:
                raise Invalid(f"같은 키가 두 번 나온다: {key}")
            result[key] = value
        except Invalid as error:
            message = str(error)
            raise Invalid(message if "번째 줄" in message else f"{number}번째 줄: {message}") from None
    return result, at


# --- 검사 ---
def key(name):
    return "".join(name.split()).casefold()


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for each in value.values():
            yield from strings(each)
    elif isinstance(value, list):
        for each in value:
            yield from strings(each)


def is_date(value, form):
    try:
        return bool(datetime.datetime.strptime(value, form)) and len(value) == (7 if form == "%Y-%m" else 10)
    except (TypeError, ValueError):
        return False


def texts(value):
    return isinstance(value, list) and all(isinstance(each, str) and each.strip() for each in value)


def check_url(url, root):
    if not isinstance(url, str) or not url:
        yield "url 이 비었다"
    elif "://" not in url:
        path = url.split("#")[0]
        if not path.startswith("ai/") or ".." in path.split("/"):
            yield f"url 은 https 주소이거나 이 저장소의 `ai/` 로 시작하는 경로다: {url}"
        elif not os.path.exists(os.path.join(root, path)):
            yield f"이 저장소에 없는 경로다: {url}"
    else:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or re.search(r"[\s<>\"]", url):
            yield f"https 주소가 아니다: {url}"
        if parts.username or parts.password or "@" in parts.netloc:
            yield "주소에 계정이나 비밀번호가 들어 있다"
        for part in (parts.query, parts.fragment):
            for name, _ in parse_qsl(part, keep_blank_values=True):
                if SECRET_KEYS.match(name):
                    yield f"토큰이나 서명이 든 주소다: {name}="


def check_work(name, work, root):
    """파일 하나만 보고 알 수 있는 위반을 차례로 준다."""
    for field in REQUIRED:
        if work.get(field) in (None, "", [], {}):
            yield f"필수 필드가 없거나 비었다: {field}"
    for field in work:
        if field not in REQUIRED + OPTIONAL:
            yield f"모르는 필드다: {field}"
    if work.get("id") != name:
        yield f"id 는 파일 이름과 같아야 한다: {work.get('id')}"
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        yield "파일 이름은 영문 소문자, 숫자, 하이픈이다"
    for field in ("title", "summary"):
        if work.get(field) and not isinstance(work[field], str):
            yield f"{field} 는 문자열이다"
    if work.get("type") and work["type"] not in TYPES:
        yield f"type 은 {', '.join(TYPES)} 가운데 하나다"
    for field in ("fields", "aliases", "related"):
        if work.get(field) and not texts(work[field]):
            yield f"{field} 는 문자열 목록이다"
    period = work.get("period") or {}
    if not isinstance(period, dict) or set(period) - {"start", "end"}:
        yield "period 는 start 와 end 만 갖는다"
    else:
        known = [value for value in (period.get("start"), period.get("end")) if value is not None]
        if not all(is_date(value, "%Y-%m") for value in known):
            yield "period 의 값은 YYYY-MM 이고, 모르면 비운다"
        elif known != sorted(known):
            yield "period 의 끝이 시작보다 앞선다"
    records = work.get("records") or []
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        yield "records 는 기록의 목록이다"
        records = []
    urls = set()
    for number, record in enumerate(records, 1):
        where = f"{number}번째 기록: "
        for field in RECORD:
            if field not in record:
                yield f"{where}필수 필드가 없다: {field}"
        for field in record:
            if field not in RECORD:
                yield f"{where}모르는 필드다: {field}"
        title = record.get("title")
        if not isinstance(title, str) or not title.strip() or re.match(r"(?i)\S+://|www\.", title):
            yield f"{where}title 은 주소가 아니라 보여 줄 글이다"
        if record.get("kind") not in KINDS:
            yield f"{where}kind 는 {', '.join(KINDS)} 가운데 하나다"
        if not isinstance(record.get("private"), bool):
            yield f"{where}private 은 true 나 false 다"
        if record.get("checked") is not None and not is_date(record["checked"], "%Y-%m-%d"):
            yield f"{where}checked 는 YYYY-MM-DD 이고, 열지 못했으면 null 이다"
        for message in check_url(record.get("url"), root):
            yield where + message
        if record.get("url") in urls:
            yield f"{where}같은 url 이 두 번 나온다"
        urls.add(record.get("url"))
    for text in strings(work):
        for pattern, what in LEAKS:
            if pattern.search(text) or pattern.search(unquote(text)):
                yield f"공개 저장소에 둘 수 없는 {what}처럼 보이는 글이 있다"


def across(works):
    """(파일, 위반인가, 메시지)를 준다. 여러 파일을 함께 봐야 아는 것이다."""
    titles, names, repos = {}, {}, {}
    for name, work in works.items():
        if titles.setdefault(key(work["title"]), name) != name:
            yield name, True, f"{titles[key(work['title'])]} 와 title 이 같다. 있는 작업이면 그 파일의 records 에 더한다"
    for name, work in works.items():
        for each in {key(each) for each in [name, work["title"]] + (work.get("aliases") or [])}:
            if names.setdefault(each, name) != name:
                yield name, False, f"{names[each]} 와 이름이 겹친다. 같은 작업인지 확인한다: {each}"
        for other in work.get("related") or []:
            if other not in works or other == name:
                yield name, False, f"related 에 없는 작업이 있다: {other}"
        for record in work["records"]:
            repo = re.match(r"https://github\.com/([^/]+/[^/#?]+)", record["url"])
            if repo and repos.setdefault(repo.group(1).lower(), record["private"]) != record["private"]:
                yield name, False, f"같은 저장소의 private 이 서로 다르다: {repo.group(1)}"
            if re.search(r"github\.com/[^/]+/[^/]+/(blob|tree)/(main|master)/", record["url"]):
                yield name, False, f"움직이는 브랜치 대신 커밋 해시로 고정한다: {record['title']}"


# --- 목록 만들기 ---
def cell(text):
    return re.sub(r"([\\|\[\]<>])", r"\\\1", text)


def link(record):
    url = record["url"]
    if "://" not in url:
        url = url[len("ai/"):]
    url = url.replace("(", "%28").replace(")", "%29").replace("|", "%7C")
    marks = [mark for mark, on in (("비공개", record["private"]), ("확인 안 함", not record["checked"])) if on]
    return f"[{cell(record['title'])}]({url})" + (f" ({', '.join(marks)})" if marks else "")


def field(value):
    return FIELDS.get(key(value), value)


def render(works):
    groups = {}
    for name in sorted(works):
        groups.setdefault(field(works[name]["fields"][0]), []).append(name)
    out = [
        "# ai/RECORDS — 해 온 작업의 기록 목록",
        "",
        "> **역할:** 작업 이름을 대충만 알아도 그 작업의 코드, 글, 결정, 문서, 대화가 있는 곳을 한 줄에서 찾는다.",
        "> **유지 규칙:** 이 파일은 [`works/`](works/README.md)의 작업 파일에서 만든다. 직접 고치지 않는다. "
        "찾는 법과 더하는 법은 [안내](works/README.md)에 있다.",
        "",
        f"작업 {len(works)}개, 기록 {sum(len(work['records']) for work in works.values())}개. "
        "`(비공개)`는 리포 주인의 계정으로 로그인해야 열린다. `(확인 안 함)`은 아직 열어 보지 못한 곳이다.",
    ]
    for group in sorted(groups):
        out += ["", f"## {cell(group)}", "", "| 작업 | 다른 이름 | 요약 | 기록 |", "| --- | --- | --- | --- |"]
        for name in groups[group]:
            work = works[name]
            period = work.get("period") or {}
            start, end = period.get("start"), period.get("end")
            when = f"{start}–{end}" if start and end and start != end else start or end
            about = ", ".join(filter(None, [TYPES[work["type"]], when, *(cell(field(each)) for each in work["fields"][1:])]))
            records = []
            for kind, label in KINDS.items():
                links = [link(record) for record in work["records"] if record["kind"] == kind]
                if links:
                    records.append(f"{label}: " + " · ".join(links))
            related = [f"[{each}](works/{each}.yaml)" for each in work.get("related") or [] if each in works]
            if related:
                records.append("관련 작업: " + " · ".join(related))
            out.append(f"| **{cell(work['title'])}**<br>[{name}](works/{name}.yaml) | "
                       f"{cell(', '.join(work.get('aliases') or []))} | {cell(work['summary'])}<br>({about}) | "
                       f"{'<br>'.join(records)} |")
    return "\n".join(out) + "\n"


def main(args):
    # Windows 기본 코드 페이지에서도 한글 메시지가 깨지거나 예외로 끝나지 않게 한다.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if not args or args[0] not in ("check", "build") or len(args) > 2:
        print("사용: works.py check|build [폴더]", file=sys.stderr)
        return 2
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    folder = args[1] if len(args) > 1 else os.path.join(root, "ai", "works")
    listing = os.path.join(os.path.dirname(os.path.abspath(folder)), "RECORDS.md")
    works, errors, warnings = {}, [], []
    try:
        files = sorted(os.listdir(folder))
        for file in files:
            name, extension = os.path.splitext(file)
            if file == "README.md":
                continue
            if extension != ".yaml":
                errors.append((file, "이 폴더에는 작업 파일 <id>.yaml 만 둔다"))
                continue
            with open(os.path.join(folder, file), encoding="utf-8-sig") as stream:
                text = stream.read()
            try:
                work = parse(text)
            except Invalid as error:
                errors.append((file, str(error)))
                continue
            found = list(dict.fromkeys(check_work(name, work, root)))
            errors += [(file, message) for message in found]
            if not found:
                works[name] = work
        for name, fatal, message in across(works):
            (errors if fatal else warnings).append((name + ".yaml", message))
        old = None
        if os.path.exists(listing):
            with open(listing, encoding="utf-8") as stream:
                old = stream.read()
        if not files or not (works or errors):
            errors.append((folder, "작업 파일이 없다"))
        if args[0] == "build" and not errors:
            with open(listing, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(render(works))
        elif not errors and old != render(works):
            warnings.append(("RECORDS.md", "목록이 작업 파일과 다르다. `python3 ai/scripts/works.py build` 로 다시 만든다"))
    except (OSError, UnicodeDecodeError) as error:
        print(f"오류: 파일을 읽거나 쓰지 못했다: {error}", file=sys.stderr)
        return 3
    for kind, messages in (("위반", errors), ("경고", warnings)):
        for file, message in messages:
            print(f"{kind}: {file}: {message}", file=sys.stderr)
    print(f"{'실패' if errors else '통과'}: 작업 {len(works)}개, "
          f"기록 {sum(len(work['records']) for work in works.values())}개, 위반 {len(errors)}개, 경고 {len(warnings)}개")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
