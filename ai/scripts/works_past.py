"""지나간 것(보관, 사라짐, 대체, 접음, 낡음)의 목록 _past.json 을 읽고, 검사하고, 기록에 표시할 상태를 찾는다.

- 목록은 작업 폴더의 _past.json 에 있다. 파일이 없으면 지나간 것이 없는 것으로 본다.
- target 은 https 주소의 앞부분이거나 이 저장소의 `ai/` 경로다. 주소는 그 아래 모든 주소에, `ai/works/<id>.yaml` 은 그 작업에 걸린다.
  여러 개가 걸리면 가장 긴 target 을 쓴다. 저장소 이름처럼 대소문자만 다른 주소는 같다고 본다.
- works.py 가 불러 쓴다. 직접 실행하지 않는다. 표준 라이브러리만 쓴다.
"""
import json
import os

PAST_FILE = "_past.json"
ITEM = ("target", "state", "since", "why", "now")
NEEDS_NOW = "superseded"  # 뒤를 이은 것을 꼭 적는 상태


def covers(target, url):
    """url 이 target 이거나 그 아래인가. 이름이 앞부분만 같은 다른 저장소는 걸리지 않는다."""
    target, url = target.rstrip("/").casefold(), url.casefold()
    return url.startswith(target) and url[len(target):len(target) + 1] in ("", "/", "#", "?")


class Past:
    def __init__(self, states=None, items=()):
        self.states = states or {}
        self.items = list(items)
        self._ordered = sorted(self.items, key=lambda item: -len(item["target"]))

    def find(self, url):
        """이 주소나 경로에 걸리는 항목. 없으면 None."""
        return next((item for item in self._ordered if covers(item["target"], url)), None)

    def work(self, name):
        return self.find(f"ai/works/{name}.yaml")

    def mark(self, item):
        """목록에 붙일 말. 예: 보관됨."""
        return self.states[item["state"]]["label"] if item else None


def load(folder, check_url, is_date):
    """(Past, [(파일, 위반)]). check_url(url) 은 위반 글을 차례로 주고, is_date(글, 형식)은 날짜인지 답한다."""
    path = os.path.join(folder, PAST_FILE)
    if not os.path.exists(path):
        return Past(), []
    try:
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream)
        states, items = data["states"], data["items"]
        if not isinstance(items, list) or not all(each["label"].strip() and each["test"].strip()
                                                  for each in states.values()):
            raise ValueError("states 에는 label 과 test 가, items 에는 목록이 있어야 한다")
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError) as error:
        return Past(), [(PAST_FILE, f"읽지 못했다: {error!r}")]
    errors, seen = [], set()
    for number, item in enumerate(items, 1):
        where = f"{number}번째 항목: "
        if not isinstance(item, dict) or set(item) != set(ITEM):
            errors.append((PAST_FILE, f"{where}필드는 {', '.join(ITEM)} 다. 모르면 null 로 둔다"))
            continue
        found = list(check_url(item["target"]))
        if not found and item["target"].rstrip("/").casefold() in seen:
            found.append(f"같은 target 이 두 번 나온다: {item['target']}")
        if not found:
            seen.add(item["target"].rstrip("/").casefold())
        if not isinstance(item["state"], str) or item["state"] not in states:
            found.append(f"state 는 {', '.join(states)} 가운데 하나다")
        if item["since"] is not None and not (is_date(item["since"], "%Y-%m-%d") or is_date(item["since"], "%Y-%m")):
            found.append("since 는 YYYY-MM 이나 YYYY-MM-DD 이고, 모르면 null 이다")
        if not isinstance(item["why"], str) or not item["why"].strip():
            found.append("why 가 비었다")
        if item["now"] is not None:
            found += [f"now: {message}" for message in check_url(item["now"])]
        elif item["state"] == NEEDS_NOW:
            found.append(f"state 가 {NEEDS_NOW} 면 뒤를 이은 것을 now 에 적는다")
        errors += [(PAST_FILE, where + message) for message in found]
    return (Past() if errors else Past(states, items)), errors


def users(past, works):
    """{target: [(작업 id, 기록 수)]} — 항목마다 그 주소를 기록으로 쓰는 작업."""
    found = {item["target"]: {} for item in past.items}
    for name in sorted(works):
        for record in works[name]["records"]:
            item = past.find(record["url"])
            if item:
                counts = found[item["target"]]
                counts[name] = counts.get(name, 0) + 1
    return {target: sorted(counts.items()) for target, counts in found.items()}
