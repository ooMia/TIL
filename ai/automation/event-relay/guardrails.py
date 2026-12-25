#!/usr/bin/env python3
"""event-relay 저빈도 배치 가드레일 엔진.

정책 변경 기록: event-relay-policy-2026-12-24-01 (README.md "전달 방식" 절).
이 모듈은 `relay.sh` 의 이벤트 판정 `check` 와 같은 규칙으로 댓글을 거르고, 아래 5개
가드레일을 오프라인으로 계산·기록한다.

1. 묶음 대기(window): 스레드별 5분(300초) trailing 창. 창이 끝나기 전에는 보내지 않고,
   창 안 새 이벤트가 만료 시각을 뒤로 민다.
2. 배치 전송(flush/idempotency): 창이 끝나면 커서 이후 적격 댓글을 배치 봉투 1개로 보낸다.
   `batch=<owner/repo>#<issue>@<첫 id>-<마지막 id>` 가 멱등 키이고, 원장에 `ok` 로 남은
   같은 batch id 는 다시 보내지 않는다. 모호한 실패(연결 끊김·5xx 소진)는 눈 먼 재시도를
   하지 않고 `inflight` 로 남긴 뒤 다음 flush 에서 수신 에이전트 답글 유무로 조정한다.
3. 드라이런 기본값(dry_run=true): `live=False`(기본)이면 transport 를 호출하지 않는다(HTTP 0).
   요청 미리보기만 출력하고 비밀값은 `***` 로 가린다. 실제 전송은 `live=True` 명시일 때만.
4. 즉시 예외 분리: 댓글 첫 줄의 명시 머리글 `relay-priority: immediate <category>`
   (category ∈ 5xx|401|secret-leak|data-loss|blocker) 또는 전송 계층 실패(401·403 거절,
   5xx 재시도 소진)만 창·상한을 우회해 즉시 보낸다. 별도 칸 3/시간·10/일. 키워드 탐지는
   쓰지 않는다(오분류 방지).
5. 상한: 어댑터당 시간당 전송 12 · HTTP 호출 24 · 하루(전송) 60 (KST 기준). 도달하면
   차단이 아니라 이월(커서 유지)이고 다음 허용 창에서 모아 1배치로 보낸다. 호출 상한을
   넘길 재시도도 하지 않는다.

원장(JSON) 구조:
    {"version": 1, "adapter": "claude",
     "threads": {"7": {"cursor_comment_id": 9000003, "cursor_updated_at": "..."}},
     "batches": {"owner/repo#7@9000001-9000003": {"count": 3, "attempts": 1, "outcome": "ok"}},
     "counters": {"2026-12-24T15": {"sends": 1, "attempts": 1}, "2026-12-24": {"sends": 1}},
     "immediate": {"2026-12-24T15": 0, "2026-12-24": 0},
     "immediate_done": {"<comment id>": {"category": "...", "sent_at": "..."}},
     "inflight": {}, "held_immediate": [], "halt_batch_date": ""}

사용:
    python3 guardrails.py simulate --ledger <원장 JSON> --adapter <id> --events <이벤트 JSON> --now <ISO 시각>
        이벤트 JSON 은 GitHub `issue_comment` 웹훅 페이로드 1개, 그 목록, 또는 평평한 댓글
        객체 목록이다. 오프라인 리허설(드라이런)만 한다(실제 HTTP 없음).
    python3 guardrails.py policy
        정책 상수와 관계식 위반 여부를 출력한다(위반 0 이면 종료 코드 0).
종료 코드: 0 정상, 1 정책 위반, 3 사용법·입력 오류.

실제 HTTP 시도 1회는 `transport(text, meta) -> Attempt` 콜러블로 주입한다(시험은 가짜
transport, 실배선은 소유자 승인 뒤 어댑터와 잇는다). Python 3.12 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

# ============================================================ 정책 상수
POLICY_ID = "event-relay-policy-2026-12-24-01"
WINDOW_SECONDS = 300          # W: 같은 스레드 이벤트를 합쳐 기다리는 초(5분)
HOURLY_SEND_LIMIT = 12        # H_send: 시간당 배치 전송 상한 = 60분 / W
HOURLY_CALL_LIMIT = 24        # H_call: 시간당 HTTP 시도 상한 = 2 x H_send (정상 1 + 재시도 예비 1)
DAILY_SEND_LIMIT = 60         # D_send: 하루(전송) 상한 = 5 x H_send (KST 날짜)
IMMEDIATE_HOURLY_LIMIT = 3    # I_hour: 즉시 예외 별도 칸(시간당)
IMMEDIATE_DAILY_LIMIT = 10    # I_day: 즉시 예외 별도 칸(하루)
NO_CURSOR_LOOKBACK_MINUTES = 20  # 커서가 없을 때(첫 실행·캐시 소실) 읽는 하한
IMMEDIATE_CATEGORIES = ("5xx", "401", "secret-leak", "data-loss", "blocker")
DEFAULT_ALLOW = ("OWNER", "MEMBER", "COLLABORATOR")
MAX_ATTEMPTS = 4              # relay_post 기본값과 같다(2·4·8초 백오프)
BACKOFF_SECONDS = (2, 4, 8)

# 수신 한도(Claude 예약 작업 /fire): 예약 작업당 시간당 30회. 과거 하루 무대기 실측 120회.
RECEIVER_HOURLY_LIMIT = 30
PAST_DAILY_UNBATCHED = 120

KST = timezone(timedelta(hours=9))


def policy_violations() -> list[str]:
    """§4.3 관계식과 제약을 검사해 위반 목록을 돌려준다. 비어 있으면 계약 충족."""
    v: list[str] = []
    if HOURLY_SEND_LIMIT != 60 * 60 // WINDOW_SECONDS:
        v.append("H_send != 60분 / W")
    if HOURLY_CALL_LIMIT != 2 * HOURLY_SEND_LIMIT:
        v.append("H_call != 2 x H_send")
    if DAILY_SEND_LIMIT != 5 * HOURLY_SEND_LIMIT:
        v.append("D_send != 5 x H_send")
    if HOURLY_CALL_LIMIT > int(0.8 * RECEIVER_HOURLY_LIMIT):
        v.append("H_call > 0.8 x 수신 시간한도(30)")
    if DAILY_SEND_LIMIT > int(0.5 * PAST_DAILY_UNBATCHED):
        v.append("D_send > 0.5 x 과거 하루 무대기(120)")
    if not (HOURLY_SEND_LIMIT < HOURLY_CALL_LIMIT <= DAILY_SEND_LIMIT <= 24 * HOURLY_SEND_LIMIT):
        v.append("대소 관계 H_send < H_call <= D_send <= 24 x H_send 위반")
    if not (0 < IMMEDIATE_HOURLY_LIMIT < IMMEDIATE_DAILY_LIMIT):
        v.append("즉시 예외 상한 대소 관계 위반")
    return v


# ============================================================ 시각
def parse_time(value: Any) -> datetime:
    """ISO 8601 문자열·datetime 을 UTC aware datetime 으로 바꾼다."""
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip()
        if s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return parse_time(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def hour_key(dt: Any) -> str:
    """KST 시간 키. 예: 2026-12-24T15 (원장 counters·immediate 의 시간 칸)."""
    return parse_time(dt).astimezone(KST).strftime("%Y-%m-%dT%H")


def day_key(dt: Any) -> str:
    """KST 날짜 키. 예: 2026-12-24 (원장 counters·immediate 의 하루 칸)."""
    return parse_time(dt).astimezone(KST).strftime("%Y-%m-%d")


# ============================================================ 이벤트와 판정
@dataclass(frozen=True)
class Comment:
    """issue_comment 이벤트 하나(또는 REST 댓글 하나)를 정규화한 것.

    created_at 은 이벤트 활동 시각이다. edited 이벤트면 comment.updated_at 을 쓴다.
    """
    id: int
    issue_number: int
    issue_url: str
    comment_url: str
    author: str
    author_association: str
    body: str
    created_at: datetime
    action: str = "created"
    app_slug: str = ""
    repo: str = "o/r"


def _repo_from_issue_url(issue_url: str) -> str:
    parts = issue_url.rstrip("/").split("/")
    if len(parts) >= 5:
        return f"{parts[-4]}/{parts[-3]}"
    return ""


def comment_from_event(payload: Mapping[str, Any], fallback_time: Any = None) -> Comment:
    """GitHub issue_comment 웹훅 페이로드를 Comment 로 바꾼다."""
    issue = payload.get("issue") or {}
    comment = payload.get("comment") or {}
    action = str(payload.get("action") or "created")
    repo = str((payload.get("repository") or {}).get("full_name") or "")
    issue_url = str(issue.get("html_url") or "")
    if not repo:
        repo = _repo_from_issue_url(issue_url)
    raw_at = comment.get("updated_at") if action == "edited" else comment.get("created_at")
    if not raw_at:
        raw_at = comment.get("updated_at") or comment.get("created_at") or fallback_time
    if raw_at is None:
        raise ValueError("이벤트에 시각(created_at/updated_at)이 없다")
    app = comment.get("performed_via_github_app") or {}
    return Comment(
        id=int(comment.get("id")),
        issue_number=int(issue.get("number")),
        issue_url=issue_url,
        comment_url=str(comment.get("html_url") or ""),
        author=str((comment.get("user") or {}).get("login") or ""),
        author_association=str(comment.get("author_association") or ""),
        body=str(comment.get("body") or ""),
        created_at=parse_time(raw_at),
        action=action,
        app_slug=str(app.get("slug") or "") if isinstance(app, Mapping) else "",
        repo=repo,
    )


def comment_from_dict(obj: Mapping[str, Any]) -> Comment:
    """평평한 댓글 객체(시험·리허설 입력용)를 Comment 로 바꾼다."""
    if "comment" in obj and "issue" in obj:
        return comment_from_event(obj)
    return Comment(
        id=int(obj.get("id")),
        issue_number=int(obj.get("issue_number")),
        issue_url=str(obj.get("issue_url") or ""),
        comment_url=str(obj.get("comment_url") or ""),
        author=str(obj.get("author") or ""),
        author_association=str(obj.get("author_association") or ""),
        body=str(obj.get("body") or ""),
        created_at=parse_time(obj.get("created_at")),
        action=str(obj.get("action") or "created"),
        app_slug=str(obj.get("app_slug") or ""),
        repo=str(obj.get("repo") or "o/r"),
    )


def _first_2000(body: str) -> str:
    # relay.sh 와 같다: 앞 2000자만 보고 CR 줄끝을 없앤다.
    return str(body or "")[:2000].replace("\r", "")


def is_agent_post(agent_id: str, body: str) -> bool:
    """본문 첫 줄이 `agent: <id>` 인가. 앞 공백·빈 줄, CRLF, 대소문자 차이를 허용한다."""
    b = _first_2000(body)
    pat = r"^[ \t\n]*agent:[ \t]*" + re.escape(agent_id) + r"(?:[ \t\n]|$)"
    return re.match(pat, b, flags=re.IGNORECASE) is not None


_IMMEDIATE_RE = re.compile(
    r"^[ \t\n]*relay-priority:[ \t]*immediate[ \t]+([A-Za-z0-9_-]+)(?:[ \t\n]|$)",
    flags=re.IGNORECASE,
)


def immediate_category(body: str) -> str | None:
    """명시 머리글 `relay-priority: immediate <category>` 의 category. 없거나 모르는 값이면 None."""
    m = _IMMEDIATE_RE.match(_first_2000(body))
    if not m:
        return None
    cat = m.group(1).lower()
    return cat if cat in IMMEDIATE_CATEGORIES else None


def check_comment(
    comment: Comment,
    adapter_id: str,
    adapter_app: str = "",
    allow: Sequence[str] = DEFAULT_ALLOW,
) -> tuple[bool, str]:
    """relay.sh `check` 와 같은 규칙. (보낼지, 이유) 를 돌려준다."""
    allowed = {a.strip() for a in allow if a and a.strip()}
    if comment.author_association not in allowed:
        return False, f"association-not-allowed({comment.author_association})"
    if adapter_app and comment.app_slug == adapter_app:
        return False, f"adapter-app({comment.app_slug})"
    if is_agent_post(adapter_id, comment.body):
        return False, f"agent-self(agent: {adapter_id})"
    return True, "ok"


# ============================================================ 창·배치 봉투
def window_due_at(comments: Iterable[Comment], window_seconds: int = WINDOW_SECONDS) -> datetime:
    """trailing 창의 만료 시각 = 가장 최근 이벤트 시각 + W."""
    items = list(comments)
    if not items:
        raise ValueError("창을 계산할 이벤트가 없다")
    return max(c.created_at for c in items) + timedelta(seconds=window_seconds)


def make_batch_id(repo: str, issue_number: int, first_comment_id: int, last_comment_id: int) -> str:
    return f"{repo}#{issue_number}@{first_comment_id}-{last_comment_id}"


def format_batch_envelope(comments: Sequence[Comment], batch_id: str) -> str:
    """배치 봉투. 첫 줄은 스레드 링크·count·batch id·마지막 글, 이후 한 줄에 댓글 하나."""
    ordered = sorted(comments, key=lambda c: c.id)
    first, last = ordered[0], ordered[-1]
    lines = [
        f"issue_comment.batch thread={first.issue_url} count={len(ordered)} batch={batch_id} "
        f"comment={last.comment_url} by={last.author}"
    ]
    for c in ordered:
        lines.append(f"{c.action} comment={c.comment_url} by={c.author}")
    return "\n".join(lines)


def format_immediate_line(comment: Comment, category: str) -> str:
    return (
        f"issue_comment.immediate thread={comment.issue_url} category={category} "
        f"comment={comment.comment_url} by={comment.author}"
    )


def format_transport_alert(issue_url: str, category: str, batch_id: str, detail: str) -> str:
    return f"relay.immediate thread={issue_url} category={category} batch={batch_id} detail={detail}"


# ============================================================ transport
@dataclass
class Attempt:
    """HTTP 시도 1회의 결과. status 가 있으면 HTTP 응답, network_error 는 연결 계층 실패."""
    status: int | None = None
    network_error: str | None = None  # "ambiguous"(끊김·타임아웃) 또는 "connect"(연결 실패)
    detail: str = ""


Transport = Callable[[str, Mapping[str, Any]], Attempt]


def default_classify(att: Attempt) -> str:
    """relay_post 기본 판정과 같은 분류: ok / retry / reject / ambiguous."""
    if att.network_error == "ambiguous":
        return "ambiguous"
    if att.network_error:
        return "retry"
    code = att.status or 0
    if 200 <= code < 300:
        return "ok"
    if code in (401, 403):
        return "reject"
    if code == 429 or 500 <= code < 600:
        return "retry"
    return "reject"


# ============================================================ 원장
def new_ledger(adapter: str) -> dict[str, Any]:
    return {
        "version": 1,
        "adapter": adapter,
        "threads": {},
        "batches": {},
        "counters": {},
        "immediate": {},
        "immediate_done": {},
        "inflight": {},
        "held_immediate": [],
        "halt_batch_date": "",
    }


def _ensure_shape(ledger: dict[str, Any], adapter: str) -> dict[str, Any]:
    if ledger.get("version") != 1:
        raise ValueError(f"원장 version 은 1 이어야 한다: {ledger.get('version')!r}")
    if ledger.get("adapter") not in (None, adapter):
        raise ValueError(f"원장 adapter({ledger.get('adapter')}) 가 요청 adapter({adapter}) 와 다르다")
    base = new_ledger(adapter)
    for k, v in base.items():
        if k not in ledger:
            ledger[k] = v
    ledger["adapter"] = adapter
    return ledger


def load_ledger(path: os.PathLike[str] | str, adapter: str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return new_ledger(adapter)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("원장은 JSON 객체여야 한다")
    return _ensure_shape(data, adapter)


def save_ledger(path: os.PathLike[str] | str, ledger: Mapping[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(ledger, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# ============================================================ 엔진
class GuardrailEngine:
    """한 어댑터의 배치 가드레일 엔진. 원장 하나를 받아 스레드별로 처리한다."""

    def __init__(
        self,
        ledger: dict[str, Any],
        adapter: str,
        adapter_app: str = "",
        allow: Sequence[str] = DEFAULT_ALLOW,
        transport: Transport | None = None,
        live: bool = False,
        secrets: Iterable[str] = (),
        window_seconds: int = WINDOW_SECONDS,
        max_attempts: int = MAX_ATTEMPTS,
        backoff: Sequence[int] = BACKOFF_SECONDS,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.ledger = _ensure_shape(ledger, adapter)
        self.adapter = adapter
        self.adapter_app = adapter_app
        self.allow = tuple(allow)
        self.transport = transport
        self.live = bool(live)
        self.secrets = tuple(s for s in secrets if s)
        self.window_seconds = int(window_seconds)
        self.max_attempts = int(max_attempts)
        self.backoff = tuple(backoff)
        if sleep_fn is not None:
            self.sleep_fn = sleep_fn
        elif self.live:
            self.sleep_fn = time.sleep
        else:
            self.sleep_fn = lambda _seconds: None

    # ---------------- 카운터·가림
    def mask_secrets(self, text: str) -> str:
        for s in sorted(self.secrets, key=len, reverse=True):
            text = text.replace(s, "***")
        return text

    def preview_request(self, text: str, meta: Mapping[str, Any]) -> str:
        kind = meta.get("kind", "batch")
        return (
            f"POST adapter={self.adapter} kind={kind} (dry-run)\n"
            "Authorization: Bearer ***\n\n"
            f"{self.mask_secrets(text)}"
        )

    def _hour_counters(self, now: datetime) -> dict[str, Any]:
        return self.ledger["counters"].setdefault(hour_key(now), {"sends": 0, "attempts": 0})

    def _day_counters(self, now: datetime) -> dict[str, Any]:
        return self.ledger["counters"].setdefault(day_key(now), {"sends": 0})

    def _inc_send(self, now: datetime) -> None:
        hc = self._hour_counters(now)
        hc["sends"] = int(hc.get("sends", 0)) + 1
        dc = self._day_counters(now)
        dc["sends"] = int(dc.get("sends", 0)) + 1

    def _budget_reason(self, now: datetime) -> str:
        hc = self.ledger["counters"].get(hour_key(now), {})
        dc = self.ledger["counters"].get(day_key(now), {})
        if int(hc.get("sends", 0)) >= HOURLY_SEND_LIMIT:
            return "hourly-send-limit"
        if int(dc.get("sends", 0)) >= DAILY_SEND_LIMIT:
            return "daily-send-limit"
        if int(hc.get("attempts", 0)) >= HOURLY_CALL_LIMIT:
            return "hourly-call-limit"
        return ""

    def _imm_hour(self, now: datetime) -> int:
        return int(self.ledger["immediate"].get(hour_key(now), 0))

    def _imm_day(self, now: datetime) -> int:
        return int(self.ledger["immediate"].get(day_key(now), 0))

    def _inc_immediate(self, now: datetime) -> None:
        for k in (hour_key(now), day_key(now)):
            self.ledger["immediate"][k] = int(self.ledger["immediate"].get(k, 0)) + 1

    def _immediate_caps_left(self, now: datetime) -> bool:
        return self._imm_hour(now) < IMMEDIATE_HOURLY_LIMIT and self._imm_day(now) < IMMEDIATE_DAILY_LIMIT

    # ---------------- HTTP 시도 1회
    def _attempt(
        self, text: str, meta: Mapping[str, Any], now: datetime, count_call: bool = True
    ) -> tuple[Attempt | None, str]:
        """시도 1회. 호출 상한에 막히면 (None, reason). 드라이런은 transport 를 부르지 않는다."""
        if count_call:
            hc = self._hour_counters(now)
            if int(hc.get("attempts", 0)) >= HOURLY_CALL_LIMIT:
                return None, "hourly-call-limit"
            hc["attempts"] = int(hc.get("attempts", 0)) + 1
        if not self.live:
            return Attempt(status=200, detail="dry-run"), ""
        if self.transport is None:
            raise RuntimeError("live 모드에는 transport 가 필요하다")
        att = self.transport(text, meta)
        if att is None:
            att = Attempt(status=200)
        return att, ""

    # ---------------- 즉시 예외
    def _hold_immediate(self, entry: dict[str, Any], now: datetime, result: dict[str, Any], halt: bool) -> None:
        cid = entry.get("comment_id")
        dup = cid is not None and any(e.get("comment_id") == cid for e in self.ledger["held_immediate"])
        if not dup:
            self.ledger["held_immediate"].append(entry)
        if halt:
            self.ledger["halt_batch_date"] = day_key(now)
        result["alerts"].append({
            "held": True,
            "reason": "immediate-limit" if halt else entry.get("reason", "send-failed"),
            "category": entry.get("category"),
            "comment_id": cid,
            "batch_id": entry.get("batch_id"),
        })

    def _process_immediate_comment(
        self, c: Comment, category: str, now: datetime, result: dict[str, Any]
    ) -> None:
        key = str(c.id)
        if key in self.ledger["immediate_done"]:
            result["skipped"].append({"id": c.id, "reason": "immediate-done"})
            return
        text = format_immediate_line(c, category)
        if not self._immediate_caps_left(now):
            self._hold_immediate({
                "comment_id": c.id, "category": category, "thread": c.issue_number,
                "text": text, "held_at": iso(now),
            }, now, result, halt=True)
            return
        meta = {
            "kind": "immediate", "adapter": self.adapter, "comment_id": c.id,
            "thread": c.issue_number, "category": category,
        }
        if not self.live:
            result["preview"].append(self.preview_request(text, meta))
            ok = True
        else:
            att = self.transport(text, meta) if self.transport else Attempt(status=200)
            ok = default_classify(att if att is not None else Attempt(status=200)) == "ok"
        if ok:
            self._inc_immediate(now)
            self.ledger["immediate_done"][key] = {
                "category": category, "thread": c.issue_number, "sent_at": iso(now),
            }
            result["immediate"].append({"comment_id": c.id, "category": category, "outcome": "ok"})
        else:
            self._hold_immediate({
                "comment_id": c.id, "category": category, "thread": c.issue_number,
                "text": text, "held_at": iso(now), "reason": "send-failed",
            }, now, result, halt=False)

    def _drain_held_immediate(self, now: datetime, result: dict[str, Any]) -> None:
        """상한이 풀린 즉시 예외 보류분을 보낸다. 상한이 차 있으면 순서대로 남겨 둔다(미유실)."""
        pending: list[dict[str, Any]] = []
        for entry in self.ledger["held_immediate"]:
            if not self._immediate_caps_left(now):
                pending.append(entry)
                continue
            text = str(entry.get("text") or "")
            meta = {
                "kind": "alert" if entry.get("alert") else "immediate",
                "adapter": self.adapter, "comment_id": entry.get("comment_id"),
                "thread": entry.get("thread"), "category": entry.get("category"),
            }
            if not self.live:
                result["preview"].append(self.preview_request(text, meta))
                ok = True
            else:
                att = self.transport(text, meta) if self.transport else Attempt(status=200)
                ok = default_classify(att if att is not None else Attempt(status=200)) == "ok"
            if not ok:
                pending.append(entry)
                continue
            self._inc_immediate(now)
            cid = entry.get("comment_id")
            if cid is not None and not entry.get("alert"):
                self.ledger["immediate_done"][str(cid)] = {
                    "category": entry.get("category"), "thread": entry.get("thread"),
                    "sent_at": iso(now), "from_held": True,
                }
            result["immediate"].append({
                "comment_id": cid, "category": entry.get("category"),
                "outcome": "ok", "from_held": True, "batch_id": entry.get("batch_id"),
            })
        self.ledger["held_immediate"] = pending

    def _emit_transport_alert(
        self, text: str, now: datetime, category: str, batch_id: str, issue_number: int,
        result: dict[str, Any],
    ) -> bool:
        if not self._immediate_caps_left(now):
            self._hold_immediate({
                "comment_id": None, "category": category, "thread": issue_number,
                "text": text, "held_at": iso(now), "batch_id": batch_id, "alert": True,
            }, now, result, halt=True)
            return False
        meta = {
            "kind": "alert", "adapter": self.adapter, "batch_id": batch_id,
            "thread": issue_number, "category": category,
        }
        if not self.live:
            result["preview"].append(self.preview_request(text, meta))
            ok = True
        else:
            att = self.transport(text, meta) if self.transport else Attempt(status=200)
            ok = default_classify(att if att is not None else Attempt(status=200)) == "ok"
        if ok:
            self._inc_immediate(now)
            result["alerts"].append({
                "category": category, "batch_id": batch_id, "held": False, "text": text,
            })
            return True
        self._hold_immediate({
            "comment_id": None, "category": category, "thread": issue_number,
            "text": text, "held_at": iso(now), "batch_id": batch_id, "alert": True,
            "reason": "send-failed",
        }, now, result, halt=False)
        return False

    # ---------------- inflight 조정·커서
    def _advance_cursor(self, issue_number: int, comment_id: int, now: datetime) -> None:
        t = self.ledger["threads"].setdefault(str(issue_number), {})
        cur = t.get("cursor_comment_id")
        if cur is None or comment_id > int(cur):
            t["cursor_comment_id"] = int(comment_id)
            t["cursor_updated_at"] = iso(now)

    def _reconcile_inflight(
        self, issue_number: int, comments: Sequence[Comment], now: datetime, result: dict[str, Any]
    ) -> None:
        """모호한 실패로 inflight 인 배치를 수신 에이전트 답글 유무로 조정한다."""
        for bid, info in list(self.ledger["inflight"].items()):
            if int(info.get("thread", -1)) != int(issue_number):
                continue
            last_id = int(info.get("last_comment_id", 0))
            replied = any(is_agent_post(self.adapter, c.body) and c.id > last_id for c in comments)
            batch = self.ledger["batches"].setdefault(bid, {
                "count": info.get("count", 0), "attempts": info.get("attempts", 0),
            })
            if replied:
                batch["outcome"] = "ok"
                batch["reconciled"] = "agent-reply"
                batch["reconciled_at"] = iso(now)
                self._advance_cursor(issue_number, last_id, now)
                del self.ledger["inflight"][bid]
                result["reconciled"].append({"batch_id": bid, "result": "sent"})
            else:
                batch["outcome"] = "retry"
                batch["reconciled"] = "no-reply"
                del self.ledger["inflight"][bid]
                result["reconciled"].append({"batch_id": bid, "result": "retry-once"})

    # ---------------- 배치 제출
    def _record_deferred(
        self, batch_id: str, eligible: Sequence[Comment], now: datetime, reason: str
    ) -> None:
        b = self.ledger["batches"].setdefault(batch_id, {"count": len(eligible), "attempts": 0})
        if b.get("outcome") == "ok":
            return
        b.update({
            "count": len(eligible), "outcome": "deferred", "reason": reason,
            "deferred_at": iso(now), "comment_ids": [c.id for c in eligible],
            "thread": eligible[0].issue_number,
        })
        b.setdefault("attempts", 0)

    def _submit_batch(
        self, issue_number: int, eligible: Sequence[Comment], batch_id: str,
        now: datetime, result: dict[str, Any],
    ) -> dict[str, Any]:
        first, last = eligible[0], eligible[-1]
        text = format_batch_envelope(eligible, batch_id)
        comment_ids = [c.id for c in eligible]
        self.ledger["inflight"][batch_id] = {
            "thread": issue_number, "comment_ids": comment_ids, "count": len(eligible),
            "last_comment_id": last.id, "started_at": iso(now), "attempts": 0,
        }
        if self.window_seconds < 0:
            raise ValueError("window_seconds 는 0 이상이어야 한다")
        self._inc_send(now)  # 배치 봉투 1개 = 전송 1회
        attempts = 0
        outcome = ""
        last_status: int | None = None
        while attempts < self.max_attempts:
            meta = {
                "kind": "batch", "adapter": self.adapter, "batch_id": batch_id,
                "thread": issue_number, "attempt": attempts + 1,
            }
            att, blocked = self._attempt(text, meta, now, count_call=True)
            if blocked:  # 호출 상한(24/h)에 막힘 → 재시도 중지·이월
                self.ledger["inflight"].pop(batch_id, None)
                self.ledger["batches"][batch_id] = {
                    "count": len(eligible), "attempts": attempts, "outcome": "deferred",
                    "reason": blocked, "deferred_at": iso(now),
                    "comment_ids": comment_ids, "thread": issue_number,
                }
                result["batch"] = {
                    "batch_id": batch_id, "count": len(eligible), "attempts": attempts,
                    "outcome": "deferred", "reason": blocked,
                }
                result["action"] = "deferred"
                result["reason"] = blocked
                return result
            attempts += 1
            if not self.live:
                result["preview"].append(self.preview_request(text, meta))
            assert att is not None
            last_status = att.status
            verdict = default_classify(att)
            if verdict == "ok":
                outcome = "ok"
                break
            if verdict == "reject":
                outcome = "rejected"
                break
            if verdict == "ambiguous":
                outcome = "ambiguous"
                break
            # retry
            if attempts >= self.max_attempts:
                outcome = "rate-limited" if att.status == 429 else "ambiguous"
                break
            if self.live and self.backoff:
                self.sleep_fn(self.backoff[min(attempts - 1, len(self.backoff) - 1)])

        if outcome == "ok":
            self.ledger["batches"][batch_id] = {
                "count": len(eligible), "attempts": attempts, "outcome": "ok",
                "sent_at": iso(now), "comment_ids": comment_ids, "thread": issue_number,
            }
            self.ledger["inflight"].pop(batch_id, None)
            self._advance_cursor(issue_number, last.id, now)
            result["batch"] = {
                "batch_id": batch_id, "count": len(eligible), "attempts": attempts, "outcome": "ok",
            }
            result["action"] = "sent"
            return result

        if outcome == "rate-limited":  # 429 소진 → 다음 허용 시간으로 이월(즉시 예외 아님)
            self.ledger["batches"][batch_id] = {
                "count": len(eligible), "attempts": attempts, "outcome": "deferred",
                "reason": "rate-limited-429", "deferred_at": iso(now),
                "comment_ids": comment_ids, "thread": issue_number,
            }
            self.ledger["inflight"].pop(batch_id, None)
            result["batch"] = {
                "batch_id": batch_id, "count": len(eligible), "attempts": attempts,
                "outcome": "deferred", "reason": "rate-limited-429",
            }
            result["action"] = "deferred"
            result["reason"] = "rate-limited-429"
            return result

        if outcome == "rejected":
            self.ledger["batches"][batch_id] = {
                "count": len(eligible), "attempts": attempts, "outcome": "rejected",
                "status": last_status, "rejected_at": iso(now),
                "comment_ids": comment_ids, "thread": issue_number,
            }
            self.ledger["inflight"].pop(batch_id, None)
            result["batch"] = {
                "batch_id": batch_id, "count": len(eligible), "attempts": attempts,
                "outcome": "rejected", "status": last_status,
            }
            result["action"] = "rejected"
            if last_status in (401, 403):
                alert = format_transport_alert(
                    last.issue_url, "401", batch_id, f"HTTP {last_status}"
                )
                self._emit_transport_alert(alert, now, "401", batch_id, issue_number, result)
            return result

        # ambiguous: 연결 끊김·5xx 소진. 눈 먼 재시도 없이 inflight 유지 + 즉시 경로 알림 1회.
        self.ledger["batches"][batch_id] = {
            "count": len(eligible), "attempts": attempts, "outcome": "ambiguous",
            "status": last_status, "comment_ids": comment_ids, "thread": issue_number,
            "last_comment_id": last.id,
        }
        self.ledger["inflight"][batch_id] = {
            "thread": issue_number, "comment_ids": comment_ids, "count": len(eligible),
            "last_comment_id": last.id, "started_at": iso(now), "attempts": attempts,
        }
        result["batch"] = {
            "batch_id": batch_id, "count": len(eligible), "attempts": attempts,
            "outcome": "ambiguous", "status": last_status,
        }
        result["action"] = "ambiguous"
        alert = format_transport_alert(
            last.issue_url, "5xx", batch_id,
            f"attempts={attempts} status={last_status if last_status is not None else 'connect'}",
        )
        self._emit_transport_alert(alert, now, "5xx", batch_id, issue_number, result)
        return result

    # ---------------- 스레드 처리
    def process_thread(
        self, issue_number: int, comments: Sequence[Comment], now: Any, repo: str | None = None
    ) -> dict[str, Any]:
        now_dt = parse_time(now)
        ordered = sorted({int(c.id): c for c in comments}.values(), key=lambda c: c.id)
        repo = repo or (ordered[0].repo if ordered else "o/r")
        result: dict[str, Any] = {
            "thread": issue_number, "action": "noop", "reason": "", "batch": None,
            "immediate": [], "alerts": [], "skipped": [], "reconciled": [],
            "preview": [], "due_at": None, "lookback": False,
        }
        self._drain_held_immediate(now_dt, result)
        self._reconcile_inflight(issue_number, ordered, now_dt, result)

        state = self.ledger["threads"].get(str(issue_number), {})
        cursor = state.get("cursor_comment_id")
        cursor = int(cursor) if cursor is not None else None
        aux_cursor = 0
        floor_time: datetime | None = None
        if cursor is None:
            # 첫 실행·캐시 소실: now-20분 하한 + 보조 커서(마지막 수신 에이전트 댓글 id)
            result["lookback"] = True
            floor_time = now_dt - timedelta(minutes=NO_CURSOR_LOOKBACK_MINUTES)
            agent_ids = [c.id for c in ordered if is_agent_post(self.adapter, c.body)]
            aux_cursor = max(agent_ids) if agent_ids else 0

        immediate_items: list[tuple[Comment, str]] = []
        eligible: list[Comment] = []
        for c in ordered:
            if cursor is not None:
                if c.id <= cursor:
                    continue
            else:
                if c.id <= aux_cursor:
                    continue
                if floor_time is not None and c.created_at < floor_time:
                    continue
            ok, reason = check_comment(c, self.adapter, self.adapter_app, self.allow)
            if not ok:
                result["skipped"].append({"id": c.id, "reason": reason})
                continue
            cat = immediate_category(c.body)
            if cat is not None:
                immediate_items.append((c, cat))
            else:
                eligible.append(c)

        for c, cat in immediate_items:
            self._process_immediate_comment(c, cat, now_dt, result)

        if eligible:
            due = window_due_at(eligible, self.window_seconds)
            result["due_at"] = iso(due)
            if now_dt < due:  # trailing 창이 아직 열려 있다
                result["action"] = "immediate" if result["immediate"] else "waiting"
                result["reason"] = "window-open"
                result["batch"] = {"status": "waiting", "due_at": iso(due), "count": len(eligible)}
                return result
            first, last = eligible[0], eligible[-1]
            batch_id = make_batch_id(repo, issue_number, first.id, last.id)
            existing = self.ledger["batches"].get(batch_id)
            if existing and existing.get("outcome") == "ok":
                self._advance_cursor(issue_number, last.id, now_dt)
                result["action"] = "noop"
                result["reason"] = "duplicate-batch"
                return result
            if self.ledger.get("halt_batch_date") == day_key(now_dt):
                self._record_deferred(batch_id, eligible, now_dt, "batch-halted")
                result["batch"] = {
                    "batch_id": batch_id, "count": len(eligible),
                    "outcome": "deferred", "reason": "batch-halted",
                }
                result["action"] = "deferred"
                result["reason"] = "batch-halted"
                return result
            budget = self._budget_reason(now_dt)
            if budget:
                self._record_deferred(batch_id, eligible, now_dt, budget)
                result["batch"] = {
                    "batch_id": batch_id, "count": len(eligible),
                    "outcome": "deferred", "reason": budget,
                }
                result["action"] = "deferred"
                result["reason"] = budget
                return result
            return self._submit_batch(issue_number, eligible, batch_id, now_dt, result)

        if result["immediate"]:
            result["action"] = "immediate"
        elif result["alerts"]:
            result["action"] = "alert"
        elif not ordered and not result["reconciled"]:
            result["action"] = "noop"
        return result

    def process(self, comments: Sequence[Comment], now: Any) -> list[dict[str, Any]]:
        """여러 스레드 이벤트를 스레드(이슈 번호)별로 나눠 처리한다."""
        now_dt = parse_time(now)
        by_issue: dict[int, list[Comment]] = {}
        for c in comments:
            by_issue.setdefault(int(c.issue_number), []).append(c)
        return [
            self.process_thread(issue, by_issue[issue], now_dt)
            for issue in sorted(by_issue)
        ]


# ============================================================ CLI (오프라인 리허설)
def _load_events(path: os.PathLike[str] | str) -> list[Comment]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("events"), list):
        data = data["events"]
    items = data if isinstance(data, list) else [data]
    out: list[Comment] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("이벤트 항목은 JSON 객체여야 한다")
        out.append(comment_from_dict(item))
    return out


def _cmd_simulate(args: argparse.Namespace) -> int:
    if args.live:
        print("오류: CLI 는 오프라인 리허설(드라이런)만 한다. 실제 전송은 transport 를 주입해 쓴다.", file=sys.stderr)
        return 3
    try:
        comments = _load_events(args.events)
        ledger = load_ledger(args.ledger, args.adapter)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"입력 오류: {exc}", file=sys.stderr)
        return 3
    allow = tuple(a.strip() for a in args.allow.split(",") if a.strip())
    engine = GuardrailEngine(
        ledger, args.adapter, adapter_app=args.adapter_app or "", allow=allow,
        live=False, window_seconds=args.window,
    )
    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    results = engine.process(comments, now)
    try:
        save_ledger(args.ledger, ledger)
    except OSError as exc:
        print(f"원장 저장 실패: {exc}", file=sys.stderr)
        return 3
    print(json.dumps({"policy_id": POLICY_ID, "now": iso(now), "results": results,
                      "ledger_path": str(args.ledger)}, ensure_ascii=False, indent=2))
    return 0


def _cmd_policy(args: argparse.Namespace) -> int:
    violations = policy_violations()
    print(json.dumps({
        "policy_id": POLICY_ID,
        "window_seconds": WINDOW_SECONDS,
        "hourly_send_limit": HOURLY_SEND_LIMIT,
        "hourly_call_limit": HOURLY_CALL_LIMIT,
        "daily_send_limit": DAILY_SEND_LIMIT,
        "immediate_hourly_limit": IMMEDIATE_HOURLY_LIMIT,
        "immediate_daily_limit": IMMEDIATE_DAILY_LIMIT,
        "no_cursor_lookback_minutes": NO_CURSOR_LOOKBACK_MINUTES,
        "immediate_categories": list(IMMEDIATE_CATEGORIES),
        "violations": violations,
    }, ensure_ascii=False, indent=2))
    return 1 if violations else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="event-relay 배치 가드레일 오프라인 엔진")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sim = sub.add_parser("simulate", help="이벤트 JSON 을 원장에 비추어 드라이런으로 처리한다")
    sim.add_argument("--ledger", required=True, help="원장 JSON 파일(없으면 새로 만든다)")
    sim.add_argument("--adapter", required=True, help="어댑터 id(예: claude)")
    sim.add_argument("--adapter-app", default="", help="어댑터의 GitHub 앱 slug(되돌이 방지)")
    sim.add_argument("--allow", default=",".join(DEFAULT_ALLOW), help="허용 author_association 목록")
    sim.add_argument("--events", required=True, help="이벤트 JSON 파일(웹훅 페이로드 목록 등)")
    sim.add_argument("--now", default="", help="기준 시각 ISO 8601(없으면 현재 UTC)")
    sim.add_argument("--window", type=int, default=WINDOW_SECONDS, help="묶음 창 초(기본 300)")
    sim.add_argument("--live", action="store_true", help="(허용하지 않음) 실제 전송은 transport 주입으로만")
    sim.set_defaults(func=_cmd_simulate)

    pol = sub.add_parser("policy", help="정책 상수와 관계식 위반 여부를 출력한다")
    pol.set_defaults(func=_cmd_policy)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
