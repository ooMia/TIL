"""작업 기록의 분류 축(form, domain, tech, problem, context)을 읽고, 검사하고, 축으로 묶는다.

- 값의 목록은 작업 폴더의 _axes.json 에 있다. 그 폴더에 없으면 이 저장소의 ai/works/_axes.json 을 쓴다.
- 모르는 것은 비우고 unverified 에 이름을 적는다. 비운 자리와 unverified 가 맞지 않으면 위반이다.
- 저장한 묶음은 작업 폴더 옆 works-views/<id>.yaml 이다. 폴더가 없으면 분야별 묶음 하나로 본다.
- works.py 가 불러 쓴다. 직접 실행하지 않는다. 표준 라이브러리만 쓴다.
"""
import json
import os

AXES_FILE = "_axes.json"
VIEWS_DIR = "works-views"
AXES = ("form", "domain", "tech", "problem", "context")
MEMBERS = ("solo", "team")           # context 에서 혼자였는지 팀이었는지 말하는 값
NO_PROBLEM = "record"                # 문제가 없는 형태
# unverified 에 적을 수 있는 이름. team 은 혼자였는지 팀이었는지 모른다는 뜻이다.
UNKNOWNS = ("period", "form", "domain", "problem", "context", "team", "role")
VIEW_KEYS = ("title", "by", "where", "once", "layout")
LAYOUTS = ("split", "single")
DEFAULT_VIEWS = {"domain": {"title": "분야별", "by": "domain", "where": [], "once": False, "layout": "split"}}
NOTHING = "값 없음"
OLD_FIELDS = "type 과 fields 는 없어졌다. form, domain, tech, problem, context 로 나눠 적는다(ai/works/README.md)"


class AxisError(ValueError):
    pass


# --- 값 목록 ---
def load_axes(folder):
    path = os.path.join(folder, AXES_FILE)
    if not os.path.exists(path):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "works", AXES_FILE)
    try:
        with open(path, encoding="utf-8-sig") as stream:
            axes = json.load(stream)["axes"]
        for axis in AXES:
            for value in axes[axis]["values"].values():
                if not value["label"].strip():
                    raise ValueError("빈 label")
            axes[axis]["min"], axes[axis]["max"]
        if set(axes) != set(AXES):
            raise ValueError(f"축은 {', '.join(AXES)} 다")
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise AxisError(f"분류 값 목록을 읽지 못했다: {error!r}") from None
    return axes


def label(axes, axis, value):
    return axes[axis]["values"].get(value, {}).get("label", value)


def resolve(axes, axis, text):
    """값이나 보여 줄 이름을 값으로 바꾼다. 없으면 AxisError."""
    wanted = "".join(text.split()).casefold()
    for value, about in axes[axis]["values"].items():
        if wanted in (value, "".join(about["label"].split()).casefold()):
            return value
    raise AxisError(f"{axis} 에 없는 값이다: {text} (쓸 수 있는 값: {', '.join(axes[axis]['values'])})")


def values(work, axis):
    got = work.get(axis)
    return [] if got is None else got if isinstance(got, list) else [got]


def known(work):
    """기록에 적힌 것의 이름. unverified 와 겹치면 안 된다."""
    names = {name for name in ("form", "domain", "problem", "role") if work.get(name)}
    if work.get("period"):
        names.add("period")
    context = values(work, "context")
    if set(context) & set(MEMBERS):
        names.add("team")
    if set(context) - set(MEMBERS):
        names.add("context")
    return names


def needed(work):
    names = {"period", "form", "domain", "context", "team"}
    if work.get("form") != NO_PROBLEM:
        names.add("problem")
    if "team" in values(work, "context"):
        names.add("role")
    return names


# --- 검사 ---
def check(work, axes):
    """파일 하나의 분류에서 찾은 위반을 차례로 준다."""
    if "type" in work or "fields" in work:
        yield OLD_FIELDS
        return
    for axis in AXES:
        got = work.get(axis)
        if got is None:
            continue
        if axis == "form":
            if not isinstance(got, str):
                yield "form 은 값 하나다"
                continue
            got = [got]
        if not isinstance(got, list) or not got or not all(isinstance(each, str) and each for each in got):
            yield f"{axis} 는 비어 있지 않은 문자열 목록이다. 모르면 필드를 지운다"
            continue
        for each in got:
            if each not in axes[axis]["values"]:
                yield f"{axis} 에 없는 값이다: {each}. {AXES_FILE} 에서 고른다"
        if len(set(got)) != len(got):
            yield f"{axis} 에 같은 값이 두 번 있다"
        if axes[axis]["max"] and len(got) > axes[axis]["max"]:
            yield f"{axis} 는 {axes[axis]['max']}개까지 적는다"
    if work.get("form") == NO_PROBLEM and work.get("problem"):
        yield f"form 이 {NO_PROBLEM} 면 problem 을 적지 않는다"
    if set(MEMBERS) <= set(values(work, "context")):
        yield "context 에 solo 와 team 을 함께 적지 않는다"
    for name in ("role", "award"):
        if name in work and (not isinstance(work[name], str) or not work[name].strip()):
            yield f"{name} 는 비어 있지 않은 문자열이다"
    if work.get("role") and "solo" in values(work, "context"):
        yield "혼자 한 작업(solo)에는 role 을 적지 않는다"
    unknown = work.get("unverified", [])
    if not isinstance(unknown, list) or not all(isinstance(each, str) for each in unknown) \
            or ("unverified" in work and not unknown):
        yield "unverified 는 비어 있지 않은 문자열 목록이다"
        return
    for each in unknown:
        if each not in UNKNOWNS:
            yield f"unverified 에 적을 수 없는 이름이다: {each} (쓸 수 있는 이름: {', '.join(UNKNOWNS)})"
        elif each in known(work):
            yield f"{each} 를 적었으면 unverified 에서 지운다"
    for each in UNKNOWNS:
        if each in needed(work) - known(work) and each not in unknown:
            what = "context 에 solo 나 team" if each == "team" else each
            yield f"{what} 이(가) 없다. 확인하지 못했으면 unverified 에 {each} 를 적는다"


# --- 묶기 ---
def parse_where(axes, items):
    """['domain=web3,security', 'form=tool'] → [(축, {값})]. 쉼표는 또는, 여러 조건은 그리고."""
    wheres = []
    for item in items or []:
        axis, equal, text = item.partition("=")
        axis = axis.strip()
        if not equal or axis not in AXES or not text.strip():
            raise AxisError(f"조건은 `축=값` 이고 축은 {', '.join(AXES)} 가운데 하나다: {item}")
        wheres.append((axis, {resolve(axes, axis, each) for each in text.split(",") if each.strip()}))
    return wheres


def matches(work, wheres):
    return all(set(values(work, axis)) & wanted for axis, wanted in wheres)


def group(works, axes, by, once=False):
    """[(값 또는 None, 보여 줄 이름, [작업 id])] — 값 목록의 순서. 값이 여럿이면 여러 묶음에 들어간다."""
    if by not in AXES:
        raise AxisError(f"묶는 축은 {', '.join(AXES)} 가운데 하나다: {by}")
    buckets = {}
    for name in sorted(works):
        got = values(works[name], by) or [None]
        for value in got[:1] if once else got:
            buckets.setdefault(value, []).append(name)
    order = [value for value in axes[by]["values"] if value in buckets] + ([None] if None in buckets else [])
    return [(value, NOTHING if value is None else label(axes, by, value), buckets[value]) for value in order]


# --- 저장한 묶음 ---
def load_views(folder, axes, parse):
    """({id: 묶음}, [(파일, 오류)]). parse 는 YAML 글을 사전으로 바꾸는 함수다."""
    where = os.path.join(os.path.dirname(os.path.abspath(folder)), VIEWS_DIR)
    if not os.path.isdir(where):
        return dict(DEFAULT_VIEWS), []
    views, errors = {}, []
    for file in sorted(os.listdir(where)):
        name, extension = os.path.splitext(file)
        if file == "README.md" or file.startswith("."):
            continue
        shown = f"{VIEWS_DIR}/{file}"
        try:
            if extension != ".yaml":
                raise AxisError("이 폴더에는 묶음 파일 <id>.yaml 만 둔다")
            with open(os.path.join(where, file), encoding="utf-8-sig") as stream:
                view = parse(stream.read())
            unknown = set(view) - set(VIEW_KEYS)
            if unknown:
                raise AxisError(f"모르는 필드다: {', '.join(sorted(unknown))}")
            view = {"title": view.get("title"), "by": view.get("by"), "where": view.get("where") or [],
                    "once": view.get("once", False), "layout": view.get("layout", "single")}
            if not isinstance(view["title"], str) or not isinstance(view["once"], bool) \
                    or view["layout"] not in LAYOUTS or not isinstance(view["where"], list):
                raise AxisError("title 은 문자열, once 는 true 나 false, layout 은 split 이나 single, where 는 목록이다")
            group({}, axes, view["by"])
            parse_where(axes, view["where"])
            views[name] = view
        except (OSError, ValueError, RuntimeError) as error:
            errors.append((shown, str(error)))
    if sum(view["layout"] == "split" for view in views.values()) > 1:
        errors.append((VIEWS_DIR, "layout: split 인 묶음은 하나만 둔다"))
    return views, errors


def apply_view(works, axes, view):
    """저장한 묶음을 작업에 적용한 (고른 작업, 묶음 목록)."""
    wheres = parse_where(axes, view["where"])
    chosen = {name: works[name] for name in works if matches(works[name], wheres)}
    return chosen, group(chosen, axes, view["by"], view["once"])
