#!/usr/bin/env python3
"""ai/works/<id>.yaml 에 적은 작업 기록을 검사하고, 읽기 쉬운 목록과 질의용 색인을 만든다.

사용: python3 ai/scripts/works.py check [폴더]
      python3 ai/scripts/works.py build [폴더] [--public-only] [--out <파일>]
      python3 ai/scripts/works.py view [폴더] --by <축> [--where <축>=<값>[,<값>]]... [--once] [--public]
                                       [--name <저장한 묶음>] [--format table|json|md]
      python3 ai/scripts/works.py query [폴더] [--public] [--where <축>=<값>]... [--field <값>] [--type <값>]
                                        [--kind <값>] [--highlight] [--search <글>] [--stats]
                                        [--url <주소 앞부분>] [--past | --no-past]
                                        [--format table|json|md]
      python3 ai/scripts/works.py sync-visibility [폴더] [--from <gh 출력 파일>] [--owner ooMia]
      폴더의 기본값은 ai/works 다.
종료 코드: 0 통과(경고가 있어도 0), 1 위반 있음, 2 사용법이 틀림, 3 파일·명령을 읽거나 쓰지 못함.

- 분류 축은 form, domain, tech, problem, context 다섯이고 쓸 수 있는 값은 ai/works/_axes.json 에 있다.
  읽기와 검사와 묶기는 works_axes.py 가 한다. 목록에 없는 값과, 비웠는데 unverified 에 적지 않은 것은 위반이다.
- 지나간 것: 지워졌거나 보관됐거나 다른 것으로 바뀐 저장소, 글, 작업은 ai/works/_past.json 에 한 번만 적는다.
  기록은 고치지 않는다. 목록과 질의가 그 주소를 쓰는 기록마다 상태를 붙이고, records/past.md 에 모은다(works_past.py).
- view: 작업을 고른 축의 값마다 묶어 보여 준다. 값이 여럿인 작업은 그 값마다 나오고, --once 면 첫 값에만 나온다.
  자주 쓰는 묶음은 ai/works-views/<id>.yaml 에 저장하고, 목록 파일도 같은 정의로 만든다.
- check: 파일 하나만 보고 알 수 있는 잘못과 겹치는 제목(위반), 함께 고쳐야 풀리는 것(경고)을 본다.
  상위 폴더의 RECORDS.md, records/ 의 목록이 작업 파일에서 만든 것과 같은지도 본다. 로컬 색인이 있으면 그것도 본다.
- build: 검사를 통과하면 RECORDS.md(요약과 묶음별 안내), records/<분야>.md(분야별 전체 목록),
  records/by-<묶음>.md(나머지 묶음의 짧은 목록), works.index.json(query 용 정규화 JSON, gitignore 한 로컬 캐시)을 다시 만든다. --public-only 는
  공개 링크만 남긴 목록을 --out(기본: RECORDS.md 옆 RECORDS.public.md)에 쓴다.
- query: works.index.json 이 작업 파일보다 새것이면 그것을, 아니면 작업 파일을 직접 읽어 조건으로 찾는다.
  색인은 gitignore 한 로컬 캐시라 없어도 된다(작업 파일 200여 개를 읽는 데 0.3초 안쪽).
- sync-visibility: `gh repo list <owner> --limit 200 --json name,isPrivate` 로 비공개 저장소 이름을
  받아 gitignore 한 로컬 캐시 ai/works/.private-repos.local.json 에 적는다. 공개 저장소에는 적지 않는다.
- 비공개 판정: record.private == True, 또는 주소가 _visibility.json 의 private_url_patterns(없으면
  기본 규칙)에 맞거나, 로컬 캐시에 있는 비공개 저장소(owner/repo) 주소면 비공개다. --public 과
  --public-only 가 거르고, build/check 의 목록 표시에는 규칙(pattern)만 쓴다(환경마다 결과가 달라지지 않게).
- 네트워크와 비공개 저장소에 직접 접근하지 않는다. 예외는 sync-visibility 의 gh 호출과 --from 파일 읽기뿐이다.
- 비밀값 검사는 흔한 모양만 잡는다. 통과했다고 안전하다는 뜻은 아니다.
- 의존성: 표준 라이브러리만 쓴다. YAML 은 스키마에 필요한 문법만 읽는다. 키-값, `- ` 목록, `[a, b]`, `{a: b}`,
  따옴표, 주석을 받고, 여러 줄 문자열과 앵커, 태그는 막는다.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from urllib.parse import parse_qsl, unquote, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import works_axes as axes_lib  # noqa: E402
import works_past as past_lib  # noqa: E402
from works_axes import AXES, AxisError  # noqa: E402

# 예전 질의의 --type 값. 형태로 바꿔 찾는다.
OLD_TYPES = {"software": ("service", "tool", "environment"),
             "problem-solving": ("experiment", "guide", "study", "publication", "fix", "record")}
KINDS = {"code": "코드", "article": "글", "decision": "결정", "experiment": "실험·측정",
         "document": "문서", "note": "메모·대화"}
REQUIRED = ("id", "title", "summary", "records")
OPTIONAL = ("aliases", *AXES, "role", "award", "unverified", "period", "related", "highlight")
RECORD = ("title", "kind", "url", "private", "checked")
VISIBILITY_FILE = "_visibility.json"
LOCAL_REPOS_FILE = ".private-repos.local.json"
INDEX_FILE = "works.index.json"
# 이 폴더에서 작업 파일이 아닌 것으로 아는 파일. 점(.)으로 시작하는 파일은 로컬 전용이라 거른다.
OTHER_FILES = ("README.md", VISIBILITY_FILE, INDEX_FILE, axes_lib.AXES_FILE, past_lib.PAST_FILE)
# _visibility.json 이 없을 때 쓰는 비공개 URL 규칙. 공개 링크로 내보내면 안 되는 주소들이다.
DEFAULT_PRIVATE_PATTERNS = (
    r"^https?://chatgpt\.com/c/",
    r"^https?://chatgpt\.com/dots",
    r"^https?://app\.notion\.com/",
    r"^https?://(www\.)?notion\.so/",
    r"^https?://github\.com/users/[^/]+/projects/",
)
REPO_URL = re.compile(r"^https?://github\.com/([^/]+)/([^/#?]+)")
INDEX_ABOUT = "ai/scripts/works.py build 가 ai/works/*.yaml 에서 만든 질의용 색인이다. 직접 고치지 않는다."
BASE_MESSAGE = "`python3 ai/scripts/works.py build` 로 다시 만든다"
SECRET_KEYS = re.compile(r"(?i)^(.*[-_])?(token|sig|signature|key|apikey|secret|password|passwd|pwd|auth|code|"
                         r"session|credential|expires|policy)$")
LEAKS = (
    (re.compile(r"gh[pousr]_\w{20}|github_pat_\w{20}|\bsk-[\w-]{20}|\bAKIA[0-9A-Z]{16}|\bxox[abprs]-\w|"
                r"\beyJ[\w-]{10,}\.[\w-]{10}|-----BEGIN "), "비밀값"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]"), "이메일 주소"),
    (re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"), "IP 주소"),
    (re.compile(r"(?:^|[\s`(])(?:~|/home|/Users|/mnt|/root)/|\b[A-Za-z]:\\"), "개인 경로"),
)


class Invalid(ValueError):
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


# --- 비공개 판정 ---
def load_visibility(folder):
    """(_visibility.json 의 정규식 목록, 오류 목록). 파일이 없으면 기본 규칙을 쓴다."""
    path = os.path.join(folder, VISIBILITY_FILE)
    if not os.path.exists(path):
        return [re.compile(each) for each in DEFAULT_PRIVATE_PATTERNS], []
    try:
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return [], [(VISIBILITY_FILE, f"읽지 못했다: {error}")]
    if not isinstance(data, dict):
        return [], [(VISIBILITY_FILE, "최상위는 JSON 객체다")]
    raw = data.get("private_url_patterns")
    if not isinstance(raw, list) or not all(isinstance(each, str) and each.strip() for each in raw):
        return [], [(VISIBILITY_FILE, "private_url_patterns 는 빈 문자열이 아닌 문자열의 목록이다")]
    patterns, errors = [], []
    for text in raw:
        try:
            patterns.append(re.compile(text))
        except re.error as error:
            errors.append((VISIBILITY_FILE, f"정규식이 아니다: {text} ({error})"))
    return patterns, errors


def load_private_repos(folder):
    """로컬 캐시(.private-repos.local.json)의 비공개 저장소를 {'owner/repo'} 소문자 집합으로 준다."""
    path = os.path.join(folder, LOCAL_REPOS_FILE)
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8-sig") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("최상위는 JSON 객체다")
    owner = data.get("owner")
    names = data.get("private_repos")
    if not isinstance(owner, str) or not owner.strip() or not isinstance(names, list) \
            or not all(isinstance(each, str) and each.strip() for each in names):
        raise ValueError("owner 문자열과 private_repos 문자열 목록이 있어야 한다")
    return {f"{owner.strip().lower()}/{each.strip().lower()}" for each in names}


def is_private_record(record, patterns, local_private_repos=()):
    """record.private 가 True 이거나, 주소가 patterns 나 로컬 비공개 저장소(owner/repo)에 걸리면 True."""
    if record.get("private") is True:
        return True
    url = record.get("url")
    if not isinstance(url, str) or not url:
        return False
    for pattern in patterns or ():
        compiled = pattern if hasattr(pattern, "search") else re.compile(pattern)
        if compiled.search(url):
            return True
    if local_private_repos:
        wanted = {each.lower() for each in local_private_repos}
        match = REPO_URL.match(url)
        if match and f"{match.group(1)}/{match.group(2)}".lower() in wanted:
            return True
    return False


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
        if parts.scheme != "https" or not parts.hostname or re.search(r"[\s<>\"']", url):
            yield f"https 주소가 아니다: {url}"
        if parts.username or parts.password or "@" in parts.netloc:
            yield "주소에 계정이나 비밀번호가 들어 있다"
        for part in (parts.query, parts.fragment):
            for name, _ in parse_qsl(part, keep_blank_values=True):
                if SECRET_KEYS.match(name):
                    yield f"토큰이나 서명이 든 주소다: {name}="


def check_work(name, work, root, patterns=(), axes=None):
    """파일 하나만 보고 알 수 있는 위반을 차례로 준다."""
    for field in REQUIRED:
        if work.get(field) in (None, "", [], {}):
            yield f"필수 필드가 없거나 비었다: {field}"
    for field in work:
        if field not in REQUIRED + OPTIONAL + ("type", "fields"):
            yield f"모르는 필드다: {field}"
    if work.get("id") != name:
        yield f"id 는 파일 이름과 같아야 한다: {work.get('id')}"
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        yield "파일 이름은 영문 소문자, 숫자, 하이픈이다"
    for field in ("title", "summary"):
        if work.get(field) and not isinstance(work[field], str):
            yield f"{field} 는 문자열이다"
    if axes:
        yield from axes_lib.check(work, axes)
    if "highlight" in work and not isinstance(work["highlight"], bool):
        yield "highlight 는 true 나 false 다"
    for field in ("aliases", "related"):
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
        url = record.get("url")
        if isinstance(url, str) and record.get("private") is False \
                and any((p if hasattr(p, "search") else re.compile(p)).search(url) for p in patterns or ()):
            yield f"{where}비공개 URL 규칙에 걸리는데 private: false 다. private: true 로 고치거나 링크를 뺀다: {url}"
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


def load_past(folder, root):
    """(지나간 것, 위반 목록). 공개 저장소에 두는 글이므로 작업 파일과 같은 비밀값 검사를 한다."""
    past, errors = past_lib.load(folder, lambda url: check_url(url, root), is_date)
    for text in strings([past.states, past.items]):
        for pattern, what in LEAKS:
            if pattern.search(text) or pattern.search(unquote(text)):
                errors.append((past_lib.PAST_FILE, f"공개 저장소에 둘 수 없는 {what}처럼 보이는 글이 있다"))
    return past, errors


def inspect(folder, root):
    """(works, errors, warnings, patterns, local, axes, views, past) — 파일을 읽어 검사한다."""
    patterns, vis_errors = load_visibility(folder)
    errors = list(vis_errors)
    warnings = []
    axes, views = None, {}
    try:
        axes = axes_lib.load_axes(folder)
        views, view_errors = axes_lib.load_views(folder, axes, parse)
        errors += view_errors
    except AxisError as error:
        errors.append((axes_lib.AXES_FILE, str(error)))
    past, past_errors = load_past(folder, root)
    errors += past_errors
    works = {}
    files = sorted(os.listdir(folder))
    for file in files:
        if file in OTHER_FILES or file.startswith("."):
            continue
        name, extension = os.path.splitext(file)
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
        found = list(dict.fromkeys(check_work(name, work, root, patterns, axes)))
        errors += [(file, message) for message in found]
        if not found:
            works[name] = work
    for name, fatal, message in across(works):
        (errors if fatal else warnings).append((name + ".yaml", message))
    if not files or not (works or errors):
        errors.append((folder, "작업 파일이 없다"))
    local = set()
    try:
        local = load_private_repos(folder)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        warnings.append((LOCAL_REPOS_FILE, f"로컬 캐시를 읽지 못했다: {error}"))
    for name in sorted(works):
        for record in works[name]["records"]:
            if record.get("private") is False and is_private_record(record, (), local):
                warnings.append((name + ".yaml",
                                 f"로컬 캐시의 비공개 저장소 주소인데 private: false 다: {record.get('url')}"))
    if not errors:
        for target, used in past_lib.users(past, works).items():
            if "://" in target and not used:
                warnings.append((past_lib.PAST_FILE, f"이 주소를 쓰는 기록이 없다: {target}"))
    return works, errors, warnings, patterns, local, axes, views, past


# --- 목록 만들기 ---
def cell(text):
    return re.sub(r"([\\|\[\]<>])", r"\\\1", text)


NO_PAST = past_lib.Past()


def record_marks(record, private, past=NO_PAST):
    marks = [mark for mark, on in (("비공개", private), ("확인 안 함", not record.get("checked"))) if on]
    gone = past.mark(past.find(record["url"]))
    if gone:
        marks.append(gone)
    return f" ({', '.join(marks)})" if marks else ""


def link(record, base="", private=None, past=NO_PAST):
    """base 가 문자열이면 이 저장소 `ai/` 안 주소를 base 기준 상대 경로로 바꾼다. None 이면 그대로 둔다."""
    marks = record_marks(record, record["private"] if private is None else private, past)
    return f"[{cell(record['title'])}]({href(record['url'], base)}){marks}"


def href(url, base=""):
    if "://" not in url and base is not None:
        url = base + url[len("ai/"):]
    return url.replace("(", "%28").replace(")", "%29").replace("|", "%7C")


def title_of(name, work, past):
    """굵은 제목. 지나간 작업이면 상태를 붙인다."""
    mark = past.mark(past.work(name))
    return f"**{cell(work['title'])}**" + (f" ({mark})" if mark else "")


def labels(axes, work, *names):
    """고른 축의 값을 보여 줄 이름으로 이은 목록."""
    return [axes_lib.label(axes, axis, value) for axis in names for value in axes_lib.values(work, axis)]


def summarize(works, names, patterns, local=()):
    """(작업 수, 기록 수, 공개 기록 수, 비공개 기록 수)."""
    names = sorted(works) if names is None else names
    total = private = 0
    for name in names:
        for record in works[name]["records"]:
            total += 1
            if is_private_record(record, patterns, local):
                private += 1
    return len(names), total, total - private, private


def when(work):
    period = work.get("period") or {}
    start, end = period.get("start"), period.get("end")
    return f"{start}–{end}" if start and end and start != end else start or end


def row(name, work, records, base, works, patterns, axes, past=NO_PAST):
    about = ", ".join(filter(None, [*labels(axes, work, "form"), when(work),
                                    *labels(axes, work, "domain", "tech", "problem", "context")]))
    facts = "".join(f"<br>{what}: {cell(work[field])}" for field, what in (("role", "맡은 부분"), ("award", "수상"))
                    if work.get(field))
    parts = []
    for kind, label in KINDS.items():
        links = [link(record, base, is_private_record(record, patterns), past)
                 for record in records if record["kind"] == kind]
        if links:
            parts.append(f"{label}: " + " · ".join(links))
    related = [f"[{each}]({base}works/{each}.yaml)" for each in work.get("related") or [] if each in works]
    if related:
        parts.append("관련 작업: " + " · ".join(related))
    return (f"| {title_of(name, work, past)}<br>[{name}]({base}works/{name}.yaml) | "
            f"{cell(', '.join(work.get('aliases') or []))} | {cell(work['summary'])}{facts}<br>({cell(about)}) | "
            f"{'<br>'.join(parts)} |")


def view_note(view, axes):
    """묶음의 조건을 한 문장으로 쓴다."""
    parts = [f"{axes[view['by']]['label']}(`{view['by']}`)마다 묶었다."]
    if view["where"]:
        parts.append("고른 조건: " + ", ".join(f"`{each}`" for each in view["where"]) + ".")
    parts.append("값이 여럿인 작업은 첫 값에만 나온다." if view["once"] else "값이 여럿인 작업은 그 값마다 나온다.")
    return " ".join(parts)


def view_table(works, groups, patterns, link_of):
    """묶음마다 작업과 기록의 수를 세는 표. 끝줄은 자리의 합과 겹치지 않게 센 작업 수다."""
    out = ["| 묶음 | 작업 | 기록 | 공개 | 비공개 | 바로 가기 |", "| --- | ---: | ---: | ---: | ---: | --- |"]
    for value, label, names in groups:
        w, r, p, q = summarize(works, names, patterns)
        out.append(f"| {cell(label)} | {w} | {r} | {p} | {q} | {link_of(value, label)} |")
    return out


def counts(groups):
    placed = [name for _, _, names in groups for name in names]
    return f"작업 {len(set(placed))}개, 나온 자리 {len(placed)}곳"


def slug_of(value):
    return value or "none"


def render_records(works, patterns, axes, views, past=NO_PAST):
    """RECORDS.md — 요약, 저장한 묶음마다의 분포, 대표 작업만 두는 슬림한 첫 화면."""
    total_w, total_r, pub, priv = summarize(works, None, patterns)
    out = [
        "# ai/RECORDS — 해 온 작업의 기록 목록",
        "",
        "> **역할:** 작업 이름을 대충만 알아도 그 작업의 코드, 글, 결정, 문서, 대화가 있는 곳을 찾는다. "
        "이 파일에는 요약과 묶음별 안내만 있고, 작업마다의 링크는 분야별 파일에 있다.",
        "> **유지 규칙:** 이 파일과 [`records/`](records/)는 "
        "[`works/`](works/README.md)의 작업 파일에서 `python3 ai/scripts/works.py build` 로 만든다. 직접 고치지 않는다. "
        "찾는 법과 더하는 법은 [안내](works/README.md)에 있다.",
        "",
        f"작업 {total_w}개, 기록 {total_r}개 (공개 {pub}개, 비공개 {priv}개). "
        "`(비공개)`는 리포 주인의 계정으로 로그인해야 열린다. `(확인 안 함)`은 아직 열어 보지 못한 곳이다.",
        "",
        "다른 축으로 묶거나 골라 보려면 `python3 ai/scripts/works.py view --by tech --where form=tool` 처럼 쓴다.",
    ]
    ordered = sorted(views, key=lambda name: (views[name]["layout"] != "split", name))
    for name in ordered:
        view = views[name]
        chosen, groups = axes_lib.apply_view(works, axes, view)
        split = view["layout"] == "split"
        out += ["", f"## {cell(view['title'])} 목록", "", f"{counts(groups)}. {view_note(view, axes)}", ""]
        if split:
            out += view_table(chosen, groups, patterns,
                              lambda value, _: f"[records/{slug_of(value)}.md](records/{slug_of(value)}.md)")
        else:
            out.append(f"[records/by-{name}.md](records/by-{name}.md): "
                       + " · ".join(f"{cell(label)} {len(names)}" for _, label, names in groups))
    if past.items:
        states = [(about["label"], sum(item["state"] == state for item in past.items))
                  for state, about in past.states.items()]
        out += ["", "## 지나간 것", "",
                f"{len(past.items)}개. 지워졌거나 보관됐거나 다른 것으로 바뀐 저장소와 작업이다. 기록은 지우지 않고 상태만 붙인다.", "",
                "[records/past.md](records/past.md): " + " · ".join(f"{label} {n}" for label, n in states if n)]
    highlights = [name for name in sorted(works) if works[name].get("highlight") is True]
    if highlights:
        out += ["", "## 핵심 대표 작업", "", "| 작업 | 분야 | 요약 |", "| --- | --- | --- |"]
        for name in highlights:
            work = works[name]
            out.append(f"| **{cell(work['title'])}**<br>[{name}](works/{name}.yaml) | "
                       f"{cell(', '.join(labels(axes, work, 'domain')))} | {cell(work['summary'])} |")
    return "\n".join(out) + "\n"


GENERATED = ("> 이 파일은 [`ai/works/`](../works/README.md)의 작업 파일에서 `python3 ai/scripts/works.py build` 가 만든다. "
             "직접 고치지 않는다.")


def render_field(slug, label, names, works, patterns, axes, past=NO_PAST):
    w, r, p, q = summarize(works, names, patterns)
    out = [
        f"# ai/records/{slug} — {label}",
        "",
        f"[← ai/RECORDS.md](../RECORDS.md) · 작업 {w}개, 기록 {r}개 (공개 {p} · 비공개 {q})",
        "",
        GENERATED,
        "",
        "| 작업 | 다른 이름 | 요약 | 기록 |",
        "| --- | --- | --- | --- |",
    ]
    for name in names:
        out.append(row(name, works[name], works[name]["records"], "../", works, patterns, axes, past))
    return "\n".join(out) + "\n"


def render_view(name, view, works, axes):
    """records/by-<묶음>.md — 묶음마다 작업의 제목과 한 줄 요약만 적는다. 링크는 작업 파일에 있다."""
    chosen, groups = axes_lib.apply_view(works, axes, view)
    out = [f"# ai/records/by-{name} — {view['title']}", "",
           f"[← ai/RECORDS.md](../RECORDS.md) · {counts(groups)}. {view_note(view, axes)}", "", GENERATED]
    others = [axis for axis in ("form", "domain", "tech") if axis != view["by"]]
    for _, label, names in groups:
        out += ["", f"## {label} ({len(names)})", ""]
        for each in names:
            work = chosen[each]
            about = ", ".join(filter(None, [*labels(axes, work, *others), when(work)]))
            out.append(f"- [{cell(work['title'])}](../works/{each}.yaml): {cell(about)}")
    return "\n".join(out) + "\n"


def render_past(past, works, patterns):
    """records/past.md — 지나간 것을 상태마다 모아, 무엇이 뒤를 이었고 어느 작업이 그 주소를 쓰는지 보인다."""
    used = past_lib.users(past, works)
    private = {item["target"] for item in past.items for name, _ in used[item["target"]]
               for record in works[name]["records"]
               if past.find(record["url"]) is item and is_private_record(record, patterns)}

    def show(url):
        name = os.path.splitext(os.path.basename(url))[0]
        if url == f"ai/works/{name}.yaml" and name in works:
            return f"[{cell(works[name]['title'])}]({href(url, '../')})"
        text = re.sub(r"^https://(github\.com/)?", "", url)
        return f"[{cell(text)}]({href(url, '../')})" + (" (비공개)" if url in private else "")

    out = ["# ai/records/past — 지나간 것", "",
           f"[← ai/RECORDS.md](../RECORDS.md) · {len(past.items)}개. 기록은 지우지 않고 상태만 붙인다.", "",
           "> 이 파일은 [`ai/works/_past.json`](../works/_past.json)에서 `python3 ai/scripts/works.py build` 가 만든다. "
           "직접 고치지 않는다. 더하는 법은 [안내](../works/README.md#지나간-것-남기기)에 있다."]
    for state, about in past.states.items():
        items = sorted((item for item in past.items if item["state"] == state), key=lambda item: item["target"].casefold())
        if not items:
            continue
        out += ["", f"## {about['label']} ({len(items)})", "", f"{about['test']}.", "",
                "| 무엇 | 언제부터 | 까닭 | 지금은 | 기록으로 쓰는 작업 |", "| --- | --- | --- | --- | --- |"]
        for item in items:
            names = ", ".join(f"[{name}](../works/{name}.yaml) {count}" for name, count in used[item["target"]])
            out.append(f"| {show(item['target'])} | {item['since'] or '모름'} | {cell(item['why'])} | "
                       f"{show(item['now']) if item['now'] else ''} | {names} |")
    return "\n".join(out) + "\n"


def field_files(works, patterns, axes, views, past=NO_PAST):
    """{파일 이름: 내용} — records/ 에 둘 목록 전부."""
    files = {"past": render_past(past, works, patterns)} if past.items else {}
    for name, view in views.items():
        if view["layout"] == "split":
            chosen, groups = axes_lib.apply_view(works, axes, view)
            for value, label, names in groups:
                files[slug_of(value)] = render_field(slug_of(value), label, names, chosen, patterns, axes, past)
        else:
            files[f"by-{name}"] = render_view(name, view, works, axes)
    return files


def index_entry(name, work, records=None):
    item = {"id": name, "title": work["title"], "summary": work["summary"]}
    for optional in OPTIONAL:
        if work.get(optional) not in (None, [], {}):
            item[optional] = work[optional]
    item["records"] = [dict(record) for record in (work["records"] if records is None else records)]
    return item


def render_index(works):
    """works.index.json — 작업 하나를 한 줄로 쓴 정규화 JSON. 줄마다 바뀐 작업만 diff 로 보인다."""
    lines = [
        "{",
        f'  "about": {json.dumps(INDEX_ABOUT, ensure_ascii=False)},',
        '  "version": 2,',
        '  "works": [',
    ]
    items = [index_entry(name, works[name]) for name in sorted(works)]
    for position, item in enumerate(items):
        suffix = "," if position < len(items) - 1 else ""
        lines.append("    " + json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + suffix)
    lines += ["  ]", "}"]
    return "\n".join(lines) + "\n"


def load_index(folder):
    """works.index.json 을 읽어 works 사전으로 준다. 없거나 모양이 다르면 None."""
    path = os.path.join(folder, INDEX_FILE)
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != 2 or not isinstance(data.get("works"), list):
        return None
    works = {}
    for item in data["works"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return None
        if not all(part in item for part in ("title", "summary", "records")):
            return None
        if not isinstance(item["records"], list):
            return None
        works[item["id"]] = item
    # 삭제되거나 이름이 바뀐 파일은 수정 시각만으로 감지할 수 없다.
    names = {f[:-5] for f in os.listdir(folder) if f.endswith(".yaml") and not f.startswith(".")}
    return works if names == set(works) else None


def index_fresh(folder):
    """works.index.json 이 작업 파일보다 새것인가."""
    path = os.path.join(folder, INDEX_FILE)
    try:
        stamp = os.stat(path).st_mtime_ns
        names = os.listdir(folder)
    except OSError:
        return False
    for file in names:
        if file.endswith(".yaml") and file != "README.md":
            try:
                if os.stat(os.path.join(folder, file)).st_mtime_ns > stamp:
                    return False
            except OSError:
                return False
    return True


def parse_folder(folder):
    """작업 파일만 읽는다(검사는 하지 않는다). (works, [(파일, 오류)])"""
    works, errors = {}, []
    for file in sorted(os.listdir(folder)):
        if file in OTHER_FILES or file.startswith("."):
            continue
        name, extension = os.path.splitext(file)
        if extension != ".yaml":
            continue
        with open(os.path.join(folder, file), encoding="utf-8-sig") as stream:
            text = stream.read()
        try:
            works[name] = parse(text)
        except Invalid as error:
            errors.append((file, str(error)))
    return works, errors


def read_text(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as stream:
        return stream.read()


def write_text(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def output_paths(folder):
    """(RECORDS.md, records 폴더, works.index.json) — 모두 작업 폴더의 위치에서 정한다."""
    folder = os.path.abspath(folder)
    base_dir = os.path.dirname(folder)
    return os.path.join(base_dir, "RECORDS.md"), os.path.join(base_dir, "records"), os.path.join(folder, INDEX_FILE)


def public_records(works, patterns, local):
    """공개로 보여 줄 기록만 남긴 작업 {id: [기록]}. 공개 기록이 없는 작업은 뺀다."""
    kept = {}
    for name in sorted(works):
        records = [record for record in works[name]["records"] if not is_private_record(record, patterns, local)]
        if records:
            kept[name] = records
    return kept


def render_public(works, patterns, local, axes, base="", past=NO_PAST):
    selected = public_records(works, patterns, local)
    groups = axes_lib.group({name: works[name] for name in selected}, axes, "domain", once=True)
    total = sum(len(records) for records in selected.values())
    out = [
        "# 공개 작업 기록 목록",
        "",
        "> 인사 담당자 등 외부에 보여 줄 목적의 목록이다. `python3 ai/scripts/works.py build --public-only` 가 만든다. "
        "직접 고치지 않는다.",
        "> `private: true` 기록, 비공개 URL 규칙에 맞는 링크, 로컬 캐시의 비공개 저장소로 확인된 링크는 뺐다.",
        "",
        f"작업 {len(selected)}개, 공개 기록 {total}개. 공개 링크가 하나도 없는 작업은 뺐다. "
        "분야가 여럿인 작업은 첫 분야에만 적는다.",
    ]
    for _, label, names in groups:
        out += ["", f"## {cell(label)}", "", "| 작업 | 다른 이름 | 요약 | 공개 기록 |", "| --- | --- | --- | --- |"]
        for name in names:
            out.append(row(name, works[name], selected[name], base, selected, patterns, axes, past))
    return "\n".join(out) + "\n"


# --- 찾기 ---
def field_matches(axes, work, wanted):
    """--field: 분야나 기술의 값 또는 보여 줄 이름."""
    text = wanted.strip()
    return any(key(value) == key(text) or axes_lib.label(axes, axis, value) == text
               for axis in ("domain", "tech") for value in axes_lib.values(work, axis))


def select_entries(works, args, patterns, local, axes, past=NO_PAST):
    entries = []
    if args.type:
        forms = OLD_TYPES.get(args.type) or (axes_lib.resolve(axes, "form", args.type),)
    needle = (args.search or "").casefold()
    wheres = axes_lib.parse_where(axes, args.where)
    for name in sorted(works):
        work = works[name]
        if args.field and not field_matches(axes, work, args.field):
            continue
        if args.type and work.get("form") not in forms:
            continue
        if not axes_lib.matches(work, wheres):
            continue
        if args.highlight and work.get("highlight") is not True:
            continue
        work_hit = True
        if needle:
            texts_ = [name, work.get("title") or "", work.get("summary") or ""] \
                + [str(each) for each in (work.get("aliases") or [])]
            work_hit = any(needle in str(text).casefold() for text in texts_)
            if not work_hit and not any(needle in str(record.get("title") or "").casefold()
                                        for record in work.get("records") or []):
                continue
        work_past = past.work(name)
        kept = []
        for record in work.get("records") or []:
            if args.public and is_private_record(record, patterns, local):
                continue
            if args.kind and record.get("kind") != args.kind:
                continue
            if args.url and not past_lib.covers(args.url, record["url"]):
                continue
            if (args.past or args.no_past) and bool(work_past or past.find(record["url"])) != args.past:
                continue
            if needle and not work_hit and needle not in str(record.get("title") or "").casefold():
                continue
            kept.append(record)
        if kept:
            entries.append({"id": name, "work": {k: v for k, v in work.items() if k != "records"}, "records": kept})
    if args.public:
        visible = set(public_records(works, patterns, local))
        for entry in entries:
            work = entry["work"]
            if work.get("related"):
                work["related"] = [other for other in work["related"] if other in visible]
    return entries


def query_table(entries, patterns, local, axes, past=NO_PAST):
    def clean(text):
        return re.sub(r"[\t\r\n]+", " ", str(text))

    lines = ["id\t제목\t분야\t형태\t기록"]
    for entry in entries:
        work = entry["work"]
        records = []
        for record in entry["records"]:
            private = is_private_record(record, patterns, local)
            records.append(f"[{KINDS[record['kind']]}] {record['title']} {record['url']}{record_marks(record, private, past)}")
        lines.append("\t".join([
            entry["id"], clean(work["title"]) + (f" ({past.mark(past.work(entry['id']))})" if past.work(entry["id"]) else ""),
            clean(", ".join(labels(axes, work, "domain"))),
            clean(", ".join(labels(axes, work, "form"))),
            clean(" · ".join(records)),
        ]))
    return "\n".join(lines) + "\n"


def query_md(entries, patterns, local, axes, past=NO_PAST):
    total = sum(len(entry["records"]) for entry in entries)
    out = [f"작업 {len(entries)}개, 기록 {total}개.", "", "| 작업 | 분야 | 형태 | 기록 |", "| --- | --- | --- | --- |"]
    for entry in entries:
        work = entry["work"]
        parts = []
        for kind, label in KINDS.items():
            links = [link(record, None, is_private_record(record, patterns, local), past)
                     for record in entry["records"] if record["kind"] == kind]
            if links:
                parts.append(f"{label}: " + " · ".join(links))
        out.append(f"| {title_of(entry['id'], work, past)}<br>[{entry['id']}](ai/works/{entry['id']}.yaml) | "
                   f"{cell(', '.join(labels(axes, work, 'domain')))} | {cell(', '.join(labels(axes, work, 'form')))} | "
                   f"{'<br>'.join(parts)} |")
    return "\n".join(out) + "\n"


def query_json(entries, past=NO_PAST):
    payload = {
        "counts": {"works": len(entries), "records": sum(len(entry["records"]) for entry in entries)},
        "works": [index_entry(entry["id"], entry["work"], entry["records"]) for entry in entries],
    }
    for work in payload["works"]:
        for each, item in [(work, past.work(work["id"]))] + [(r, past.find(r["url"])) for r in work["records"]]:
            if item:
                each["past"] = item["state"]
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def stats_for(entries, patterns, local, axes):
    """분야는 값마다 세므로 합이 작업 수보다 클 수 있다."""
    stats = {"works": len(entries), "records": 0, "public": 0, "private": 0, "highlight": 0,
             "domain": {}, "form": {}, "kinds": {}}
    for entry in entries:
        work = entry["work"]
        buckets = [stats["domain"].setdefault(label, {"works": 0, "records": 0, "public": 0, "private": 0})
                   for label in labels(axes, work, "domain") or [axes_lib.NOTHING]]
        for bucket in buckets:
            bucket["works"] += 1
        if work.get("highlight") is True:
            stats["highlight"] += 1
        for label in labels(axes, work, "form") or [axes_lib.NOTHING]:
            stats["form"][label] = stats["form"].get(label, 0) + 1
        for record in entry["records"]:
            private = is_private_record(record, patterns, local)
            stats["records"] += 1
            stats["private" if private else "public"] += 1
            for bucket in buckets:
                bucket["records"] += 1
                bucket["private" if private else "public"] += 1
            stats["kinds"][record["kind"]] = stats["kinds"].get(record["kind"], 0) + 1
    return stats


def stats_table(stats):
    lines = [f"작업\t{stats['works']}", f"기록\t{stats['records']}", f"공개\t{stats['public']}",
             f"비공개\t{stats['private']}", f"대표 작업\t{stats['highlight']}", "",
             "분야\t작업\t기록\t공개\t비공개"]
    for label in sorted(stats["domain"]):
        bucket = stats["domain"][label]
        lines.append(f"{label}\t{bucket['works']}\t{bucket['records']}\t{bucket['public']}\t{bucket['private']}")
    lines += ["", "형태\t작업"]
    lines += [f"{label}\t{number}" for label, number in stats["form"].items()]
    lines += ["", "종류\t기록"]
    for code, label in KINDS.items():
        if code in stats["kinds"]:
            lines.append(f"{label}\t{stats['kinds'][code]}")
    return "\n".join(lines) + "\n"


def stats_md(stats):
    out = [f"작업 {stats['works']}개, 기록 {stats['records']}개 (공개 {stats['public']}개 · 비공개 {stats['private']}개), "
           f"대표 작업 {stats['highlight']}개.", "",
           "| 분야 | 작업 | 기록 | 공개 | 비공개 |", "| --- | ---: | ---: | ---: | ---: |"]
    for label in sorted(stats["domain"]):
        bucket = stats["domain"][label]
        out.append(f"| {cell(label)} | {bucket['works']} | {bucket['records']} | {bucket['public']} | {bucket['private']} |")
    out += ["", "| 형태 | 작업 |", "| --- | ---: |"]
    out += [f"| {cell(label)} | {number} |" for label, number in stats["form"].items()]
    out += ["", "| 종류 | 기록 |", "| --- | ---: |"]
    for code, label in KINDS.items():
        if code in stats["kinds"]:
            out.append(f"| {label} | {stats['kinds'][code]} |")
    return "\n".join(out) + "\n"


def view_groups(works, wheres, args, patterns, local, axes):
    """view 가 보여 줄 (고른 작업, 묶음 목록). --public 이면 공개 기록이 있는 작업만 남긴다."""
    chosen = {name: works[name] for name in works if axes_lib.matches(works[name], wheres)}
    if args.public:
        shown = public_records(chosen, patterns, local)
        chosen = {name: dict(chosen[name], records=records) for name, records in shown.items()}
    return chosen, axes_lib.group(chosen, axes, args.by, args.once)


def view_text(chosen, groups, args, axes):
    placed = sum(len(names) for _, _, names in groups)
    if args.format == "json":
        payload = {"by": args.by, "once": args.once, "counts": {"works": len(chosen), "placements": placed},
                   "groups": [{"value": value, "label": label, "works": names} for value, label, names in groups]}
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    out = [f"{counts(groups)}."] if args.format == "md" else ["묶음\tid\t제목\t분야\t기술"]
    for _, label, names in groups:
        if args.format == "md":
            out += ["", f"## {label} ({len(names)})", ""]
        for name in names:
            work = chosen[name]
            if args.format == "md":
                out.append(f"- [{cell(work['title'])}](ai/works/{name}.yaml): {cell(work['summary'])}")
            else:
                out.append("\t".join([label, name, work["title"], ", ".join(labels(axes, work, "domain")),
                                      ", ".join(labels(axes, work, "tech"))]))
    return "\n".join(out) + "\n"


# --- 명령 ---
def report(errors, warnings, works):
    for kind, messages in (("위반", errors), ("경고", warnings)):
        for file, message in messages:
            print(f"{kind}: {file}: {message}", file=sys.stderr)
    print(f"{'실패' if errors else '통과'}: 작업 {len(works)}개, "
          f"기록 {sum(len(work['records']) for work in works.values())}개, 위반 {len(errors)}개, 경고 {len(warnings)}개")


def cmd_check(folder, root):
    works, errors, warnings, patterns, local, axes, views, past = inspect(folder, root)
    if not errors:
        listing, records_dir, index_path = output_paths(folder)
        if read_text(listing) != render_records(works, patterns, axes, views, past):
            warnings.append(("RECORDS.md", f"목록이 작업 파일과 다르다. {BASE_MESSAGE}"))
        expected = field_files(works, patterns, axes, views, past)
        for slug, text in expected.items():
            if read_text(os.path.join(records_dir, slug + ".md")) != text:
                warnings.append((f"records/{slug}.md", f"목록이 작업 파일과 다르다. {BASE_MESSAGE}"))
        if os.path.isdir(records_dir):
            for file in sorted(os.listdir(records_dir)):
                if file.endswith(".md") and file[:-3] not in expected:
                    warnings.append((f"records/{file}", f"작업 파일에 없는 목록이 남아 있다. {BASE_MESSAGE}"))
        if os.path.isfile(index_path) and read_text(index_path) != render_index(works):
            warnings.append((INDEX_FILE, f"색인이 작업 파일과 다르다. {BASE_MESSAGE}"))
    report(errors, warnings, works)
    return 1 if errors else 0


def cmd_build(folder, root, public_only, out):
    works, errors, warnings, patterns, local, axes, views, past = inspect(folder, root)
    if not errors:
        listing, records_dir, index_path = output_paths(folder)
        if public_only:
            out_path = os.path.abspath(out) if out else os.path.join(os.path.dirname(listing), "RECORDS.public.md")
            ai_dir = os.path.dirname(os.path.abspath(folder))
            relative = os.path.relpath(ai_dir, os.path.dirname(out_path)).replace(os.sep, "/")
            base = "" if relative == "." else relative + "/"
            selected = public_records(works, patterns, local)
            write_text(out_path, render_public(works, patterns, local, axes, base, past))
            report(errors, warnings, works)
            print(f"공개 목록: {out_path} (작업 {len(selected)}개, 공개 기록 "
                  f"{sum(len(records) for records in selected.values())}개)")
            return 0
        write_text(listing, render_records(works, patterns, axes, views, past))
        expected = field_files(works, patterns, axes, views, past)
        for slug, text in expected.items():
            write_text(os.path.join(records_dir, slug + ".md"), text)
        if os.path.isdir(records_dir):
            for file in sorted(os.listdir(records_dir)):
                if file.endswith(".md") and file[:-3] not in expected:
                    path = os.path.join(records_dir, file)
                    head = read_text(path) or ""
                    if "works.py build" in head[:300]:
                        os.remove(path)
        write_text(index_path, render_index(works))
    report(errors, warnings, works)
    return 1 if errors else 0


def read_works(folder):
    """질의에 쓸 (works, patterns, local, axes, 종료 코드). 읽지 못하면 works 가 None 이다."""
    patterns, vis_errors = load_visibility(folder)
    if vis_errors:
        for file, message in vis_errors:
            print(f"위반: {file}: {message}", file=sys.stderr)
        return None, None, None, None, 1
    try:
        local = load_private_repos(folder)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        print(f"오류: {LOCAL_REPOS_FILE}: 로컬 캐시를 읽지 못했다: {error}", file=sys.stderr)
        return None, None, None, None, 3
    try:
        axes = axes_lib.load_axes(folder)
    except AxisError as error:
        print(f"위반: {axes_lib.AXES_FILE}: {error}", file=sys.stderr)
        return None, None, None, None, 1
    works = load_index(folder) if index_fresh(folder) else None
    if works is None:
        works, parse_errors = parse_folder(folder)
        if parse_errors:
            for file, message in parse_errors:
                print(f"위반: {file}: {message}", file=sys.stderr)
            return None, None, None, None, 1
    return works, patterns, local, axes, 0


def cmd_view(folder, args):
    works, patterns, local, axes, code = read_works(folder)
    if works is None:
        return code
    if args.name:
        views, errors = axes_lib.load_views(folder, axes, parse)
        for file, message in errors:
            print(f"위반: {file}: {message}", file=sys.stderr)
        if args.name not in views:
            raise AxisError(f"저장한 묶음이 없다: {args.name} (있는 묶음: {', '.join(sorted(views))})")
        view = views[args.name]
        args.by = args.by or view["by"]
        args.where = view["where"] + (args.where or [])
        args.once = args.once or view["once"]
    if not args.by:
        raise AxisError("--by 나 --name 이 있어야 한다")
    chosen, groups = view_groups(works, axes_lib.parse_where(axes, args.where), args, patterns, local, axes)
    sys.stdout.write(view_text(chosen, groups, args, axes))
    if args.format == "table":
        print(counts(groups), file=sys.stderr)
    return 0


def cmd_query(folder, root, args):
    works, patterns, local, axes, code = read_works(folder)
    if works is None:
        return code
    past, past_errors = load_past(folder, root)
    if past_errors:
        for file, message in past_errors:
            print(f"위반: {file}: {message}", file=sys.stderr)
        return 1
    entries = select_entries(works, args, patterns, local, axes, past)
    if args.stats:
        stats = stats_for(entries, patterns, local, axes)
        if args.format == "json":
            sys.stdout.write(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
        elif args.format == "md":
            sys.stdout.write(stats_md(stats))
        else:
            sys.stdout.write(stats_table(stats))
        return 0
    if args.format == "json":
        sys.stdout.write(query_json(entries, past))
    elif args.format == "md":
        sys.stdout.write(query_md(entries, patterns, local, axes, past))
    else:
        sys.stdout.write(query_table(entries, patterns, local, axes, past))
        print(f"작업 {len(entries)}개, 기록 {sum(len(entry['records']) for entry in entries)}개", file=sys.stderr)
    return 0


def cmd_sync(folder, args):
    if args.from_file:
        try:
            with open(args.from_file, encoding="utf-8-sig") as stream:
                raw = stream.read()
        except (OSError, UnicodeDecodeError) as error:
            print(f"오류: 파일을 읽지 못했다: {error}", file=sys.stderr)
            return 3
    else:
        command = ["gh", "repo", "list", args.owner, "--limit", str(args.limit), "--json", "name,isPrivate"]
        try:
            done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, encoding="utf-8")
        except OSError as error:
            print(f"오류: gh 를 실행하지 못했다: {error}", file=sys.stderr)
            return 3
        if done.returncode != 0:
            print(f"오류: gh repo list 가 실패했다(종료 코드 {done.returncode}): {done.stderr.strip()[:200]}",
                  file=sys.stderr)
            return 3
        raw = done.stdout
    try:
        data = json.loads(raw)
    except ValueError as error:
        print(f"오류: gh 출력을 JSON 으로 읽지 못했다: {error}", file=sys.stderr)
        return 3
    if not isinstance(data, list) or not all(isinstance(each, dict) and isinstance(each.get("name"), str)
                                             and isinstance(each.get("isPrivate"), bool) for each in data):
        print("오류: gh 출력은 name 문자열과 isPrivate 참·거짓을 가진 목록이다", file=sys.stderr)
        return 3
    private = sorted({each["name"].lower() for each in data if each["isPrivate"]})
    cache = {
        "about": "로컬 전용 캐시다. 공개 저장소에 올리지 않는다(ai/works/.gitignore). "
                 "`python3 ai/scripts/works.py sync-visibility` 로 갱신한다.",
        "owner": args.owner,
        "synced_at": datetime.date.today().isoformat(),
        "private_repos": private,
    }
    path = os.path.join(folder, LOCAL_REPOS_FILE)
    write_text(path, json.dumps(cache, ensure_ascii=False, indent=2) + "\n")
    print(f"저장: {path} (비공개 저장소 {len(private)}개, 전체 {len(data)}개)")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="works.py", description="ai/works 작업 기록 검사·목록·질의")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="작업 기록의 형식과 목록을 검사한다")
    check.add_argument("folder", nargs="?")

    build = commands.add_parser("build", help="RECORDS.md, records/<분야>.md, works.index.json 을 만든다")
    build.add_argument("folder", nargs="?")
    build.add_argument("--public-only", action="store_true", help="공개 링크만 남긴 목록을 --out 에 쓴다")
    build.add_argument("--out", help="--public-only 결과를 쓸 파일. 기본은 RECORDS.md 옆 RECORDS.public.md")

    query = commands.add_parser("query", help="작업을 조건으로 찾는다")
    query.add_argument("folder", nargs="?")
    query.add_argument("--public", action="store_true", help="비공개·규칙에 걸린 링크를 뺀다")
    query.add_argument("--where", action="append", metavar="축=값", help="축의 값으로 고른다. 쉼표는 또는, 여러 번 쓰면 그리고")
    query.add_argument("--field", help="분야나 기술의 이름 또는 값 (예: agents, 웹, java)")
    query.add_argument("--type", help="형태. software, problem-solving 은 형태 여럿을 묶은 말이다")
    query.add_argument("--kind", choices=list(KINDS), help="기록 종류")
    query.add_argument("--highlight", action="store_true", help="대표 작업만")
    query.add_argument("--search", help="id·제목·다른 이름·요약·기록 제목에서 부분일치")
    query.add_argument("--url", help="이 주소와 그 아래를 쓰는 기록만. 저장소를 지우기 전에 영향을 볼 때 쓴다")
    when_past = query.add_mutually_exclusive_group()
    when_past.add_argument("--past", action="store_true", help="지나간 것(_past.json)에 걸리는 기록만")
    when_past.add_argument("--no-past", action="store_true", help="지나간 것을 뺀다")
    query.add_argument("--stats", action="store_true", help="목록 대신 통계를 보여 준다")
    query.add_argument("--format", choices=["table", "json", "md"], default="table", help="출력 형식")

    view = commands.add_parser("view", help="작업을 고른 축의 값마다 묶어 보여 준다")
    view.add_argument("folder", nargs="?")
    view.add_argument("--by", choices=AXES, help="묶는 축")
    view.add_argument("--where", action="append", metavar="축=값", help="축의 값으로 고른다. 쉼표는 또는, 여러 번 쓰면 그리고")
    view.add_argument("--once", action="store_true", help="값이 여럿이어도 첫 값에만 넣는다")
    view.add_argument("--name", help="ai/works-views 에 저장한 묶음의 id")
    view.add_argument("--public", action="store_true", help="공개 기록이 있는 작업만")
    view.add_argument("--format", choices=["table", "json", "md"], default="table", help="출력 형식")

    sync = commands.add_parser("sync-visibility", help="비공개 저장소 목록을 로컬 캐시로 갱신한다")
    sync.add_argument("folder", nargs="?")
    sync.add_argument("--from", dest="from_file", help="gh repo list JSON 출력을 파일에서 읽는다")
    sync.add_argument("--owner", default="ooMia", help="gh repo list 에 넘길 소유자")
    sync.add_argument("--limit", type=int, default=200, help="gh repo list 에 넘길 개수 한도")
    return parser


def main(args):
    # Windows 기본 코드 페이지에서도 한글 메시지가 깨지거나 예외로 끝나지 않게 한다.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    options = build_parser().parse_args(args)
    scripts = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(scripts))
    folder = os.path.abspath(options.folder) if options.folder else os.path.join(root, "ai", "works")
    try:
        if options.command == "check":
            return cmd_check(folder, root)
        if options.command == "build":
            return cmd_build(folder, root, options.public_only, options.out)
        if options.command == "view":
            return cmd_view(folder, options)
        if options.command == "query":
            return cmd_query(folder, root, options)
        return cmd_sync(folder, options)
    except AxisError as error:
        print(f"사용법: {error}", file=sys.stderr)
        return 2
    except (OSError, UnicodeDecodeError) as error:
        print(f"오류: 파일을 읽거나 쓰지 못했다: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
