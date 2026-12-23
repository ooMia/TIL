#!/usr/bin/env python3
"""OpenRouter Free Models Router (`openrouter/free`) 기반 GitHub Webhook 리뷰어.

표준 라이브러리만 사용한다(pip 의존성 0개). Python 3.9+.

주요 기능
- GitHub Webhook 수신(`--serve`)과 저장된 JSON 페이로드 재현(`--replay`)
- `X-Hub-Signature-256` HMAC-SHA256 상수시간 검증(`hmac.compare_digest`)
- `X-GitHub-Delivery` 기반 SQLite 중복 차단
- `(repo, issue/pr number, head_oid)` 키 기준 30초 디바운스(마지막 이벤트 1건만 모델 호출)
- `agent: openrouter` 자기 루프 방지(`200 ignored`)
- OpenRouter 응답의 `model` 필드(실제 선택된 무료 모델 ID)를 코멘트 하단에 표기
- `--dry-run`: 모델 호출은 하되 GitHub 게시는 하지 않음
- `--check-limits`: `GET /api/v1/key`로 무료 모델 일일 한도 점검

비밀값은 환경변수로만 받는다. 어떤 경로로도 키 평문을 출력하지 않는다.
  GITHUB_WEBHOOK_SECRET, OPENROUTER_API_KEY, GITHUB_TOKEN,
  REVIEWER_BOT_LOGIN, REVIEWER_STATE_DIR, REVIEWER_DEBOUNCE_SECONDS,
  OPENROUTER_API_URL, OPENROUTER_KEY_URL, GITHUB_API_URL
"""

from __future__ import annotations

import argparse
import datetime
import email.utils
import hashlib
import hmac
import json
import logging
import os
import random
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional, Tuple

AGENT_ID = "openrouter"
OPENROUTER_MODEL = "openrouter/free"
DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"
DEFAULT_GITHUB_API_URL = "https://api.github.com"
DEBOUNCE_SECONDS = 30.0
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_PROMPT_CHARS = 4000

SUPPORTED_ACTIONS = {
    "issue_comment": {"created", "edited"},
    "pull_request": {"opened", "reopened", "synchronize", "edited", "ready_for_review"},
    "pull_request_review": {"submitted", "edited"},
    "pull_request_review_comment": {"created", "edited"},
    "issues": {"opened", "edited", "reopened"},
}

LOG = logging.getLogger("openrouter-reviewer")


# ---------------------------------------------------------------------------
# 비밀값 가리기 · 서명 검증
# ---------------------------------------------------------------------------
def redact_secrets(text: str, secrets: list) -> str:
    """오류 메시지 등에 섞일 수 있는 비밀값을 지운다."""
    out = "" if text is None else str(text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED]")
    return out


def sign_payload(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return "sha256=" + digest


def verify_signature(secret: str, body: bytes, signature_header: Optional[str]) -> bool:
    """X-Hub-Signature-256 헤더를 상수시간 비교로 검증한다."""
    if not secret or not signature_header or not isinstance(signature_header, str):
        return False
    expected = sign_payload(secret, body)
    try:
        return hmac.compare_digest(
            expected.encode("ascii"), signature_header.strip().encode("ascii")
        )
    except UnicodeEncodeError:
        return False


# ---------------------------------------------------------------------------
# 이벤트 해석
# ---------------------------------------------------------------------------
def infer_event_type(payload: dict) -> str:
    if "comment" in payload and "issue" in payload:
        return "issue_comment"
    if "review" in payload and "pull_request" in payload:
        return "pull_request_review"
    if "comment" in payload and "pull_request" in payload:
        return "pull_request_review_comment"
    if "pull_request" in payload and "action" in payload:
        return "pull_request"
    if "issue" in payload and "action" in payload:
        return "issues"
    return "unknown"


def repo_full_name(payload: dict) -> str:
    repo = payload.get("repository") or {}
    return str(repo.get("full_name") or "unknown/unknown")


def event_number(event_type: str, payload: dict) -> Optional[int]:
    if event_type in ("issue_comment", "issues"):
        number = (payload.get("issue") or {}).get("number")
        if number is not None:
            return int(number)
    if event_type in ("pull_request", "pull_request_review", "pull_request_review_comment"):
        number = (payload.get("pull_request") or {}).get("number")
        if number is not None:
            return int(number)
    number = payload.get("number")
    return int(number) if isinstance(number, int) else None


def event_head_oid(event_type: str, payload: dict) -> str:
    pr = payload.get("pull_request")
    if isinstance(pr, dict):
        head = pr.get("head")
        if isinstance(head, dict) and head.get("sha"):
            return str(head["sha"])
    issue = payload.get("issue")
    if isinstance(issue, dict):
        issue_pr = issue.get("pull_request")
        if isinstance(issue_pr, dict):
            head = issue_pr.get("head")
            if isinstance(head, dict) and head.get("sha"):
                return str(head["sha"])
    return "nohead"


def debounce_key(event_type: str, payload: dict) -> str:
    number = event_number(event_type, payload)
    number_text = str(number) if number is not None else "0"
    return f"{repo_full_name(payload)}#{number_text}:{event_head_oid(event_type, payload)}"


def event_body_text(event_type: str, payload: dict) -> str:
    if event_type == "issue_comment":
        return str((payload.get("comment") or {}).get("body") or "")
    if event_type == "pull_request_review_comment":
        return str((payload.get("comment") or {}).get("body") or "")
    if event_type == "pull_request_review":
        return str((payload.get("review") or {}).get("body") or "")
    if event_type == "pull_request":
        return str((payload.get("pull_request") or {}).get("body") or "")
    if event_type == "issues":
        return str((payload.get("issue") or {}).get("body") or "")
    return ""


def first_nonempty_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def is_self_loop(event_type: str, payload: dict, bot_login: str = "") -> bool:
    """자기 자신(봇 계정) 또는 `agent: openrouter` 첫 줄 이벤트인지 판별한다."""
    sender = payload.get("sender") or {}
    if sender.get("type") == "Bot" and bot_login and sender.get("login") == bot_login:
        return True
    first = first_nonempty_line(event_body_text(event_type, payload)).lower()
    return f"agent: {AGENT_ID}" in first


def is_reviewable_event(event_type: str, payload: dict) -> bool:
    actions = SUPPORTED_ACTIONS.get(event_type)
    if not actions:
        return False
    return payload.get("action") in actions


# ---------------------------------------------------------------------------
# 상태 저장(SQLite): 전달 ID 중복 차단 · 디바운스 대기열
# ---------------------------------------------------------------------------
class StateStore:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            parent = os.path.dirname(os.path.abspath(path))
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        if self.path != ":memory:":
            conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS deliveries ("
                "delivery_id TEXT PRIMARY KEY, received_at REAL NOT NULL, outcome TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS pending ("
                "key TEXT PRIMARY KEY, due_at REAL NOT NULL, event_type TEXT NOT NULL, "
                "delivery_id TEXT, payload TEXT NOT NULL, received_at REAL NOT NULL)"
            )

    def seen_delivery(self, delivery_id: str) -> bool:
        if not delivery_id:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM deliveries WHERE delivery_id = ?", (delivery_id,)
            ).fetchone()
            return row is not None

    def mark_delivery(self, delivery_id: str, outcome: str, now: Optional[float] = None) -> None:
        if not delivery_id:
            return
        now = time.time() if now is None else float(now)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO deliveries(delivery_id, received_at, outcome) "
                "VALUES (?, ?, ?)",
                (delivery_id, now, outcome),
            )

    def set_delivery_outcome(self, delivery_id: str, outcome: str) -> None:
        if not delivery_id:
            return
        with self._connect() as conn:
            conn.execute(
                "UPDATE deliveries SET outcome = ? WHERE delivery_id = ?",
                (outcome, delivery_id),
            )


@dataclass
class PendingEvent:
    key: str
    event_type: str
    delivery_id: str
    payload: dict
    due_at: float


class DebounceQueue:
    """같은 키의 연속 이벤트를 창(window_seconds) 동안 하나로 합친다.

    마지막 이벤트가 도착하면 due_at을 now + window로 다시 잡고 페이로드를 덮어쓴다.
    pop_due는 due_at이 지난 키만 꺼내므로, 연타 이벤트 중 마지막 1건만 처리된다.
    """

    def __init__(
        self,
        store: StateStore,
        window_seconds: float = DEBOUNCE_SECONDS,
        now_fn: Callable[[], float] = time.time,
    ):
        if window_seconds < 0:
            raise ValueError("window_seconds must be >= 0")
        self.store = store
        self.window_seconds = float(window_seconds)
        self.now_fn = now_fn

    def enqueue(
        self,
        key: str,
        event_type: str,
        delivery_id: str,
        payload: dict,
        now: Optional[float] = None,
    ) -> PendingEvent:
        now = self.now_fn() if now is None else float(now)
        due_at = now + self.window_seconds
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self.store._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO pending(key, due_at, event_type, delivery_id, payload, received_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (key, due_at, event_type, delivery_id or "", payload_json, now),
            )
        return PendingEvent(key, event_type, delivery_id or "", payload, due_at)

    def pop_due(self, now: Optional[float] = None) -> list:
        now = self.now_fn() if now is None else float(now)
        with self.store._connect() as conn:
            rows = conn.execute(
                "SELECT key, due_at, event_type, delivery_id, payload FROM pending "
                "WHERE due_at <= ? ORDER BY due_at",
                (now,),
            ).fetchall()
            for row in rows:
                conn.execute("DELETE FROM pending WHERE key = ?", (row[0],))
        events = []
        for key, due_at, event_type, delivery_id, payload_json in rows:
            events.append(
                PendingEvent(key, event_type, delivery_id, json.loads(payload_json), due_at)
            )
        return events

    def pending_count(self) -> int:
        with self.store._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM pending").fetchone()
            return int(row[0]) if row else 0


# ---------------------------------------------------------------------------
# OpenRouter 호출
# ---------------------------------------------------------------------------
class OpenRouterError(RuntimeError):
    pass


@dataclass
class ReviewResult:
    content: str
    model: str
    usage: dict


def _header_get(headers: Any, name: str) -> Optional[str]:
    if headers is None:
        return None
    try:
        value = headers.get(name)
        if value is not None:
            return value
    except AttributeError:
        pass
    try:
        for key, value in headers.items():
            if str(key).lower() == name.lower():
                return value
    except AttributeError:
        pass
    return None


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Retry-After 헤더(초 또는 HTTP-date)를 초 단위 대기 시간으로 바꾼다."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return max(0.0, dt.timestamp() - time.time())


class OpenRouterClient:
    def __init__(
        self,
        api_key: str,
        url: Optional[str] = None,
        model: str = OPENROUTER_MODEL,
        timeout: float = 60.0,
        max_retries: int = 3,
        base_backoff: float = 1.0,
        max_delay: float = 60.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        opener: Optional[Callable] = None,
        log: Optional[logging.Logger] = None,
    ):
        if not api_key:
            raise ValueError("OPENROUTER_API_KEY is not set")
        self.api_key = api_key
        self.url = url or os.environ.get("OPENROUTER_API_URL") or DEFAULT_OPENROUTER_URL
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self.max_delay = max_delay
        self.sleep_fn = sleep_fn
        self._opener = opener or urllib.request.urlopen
        self._rng = random.Random()
        self.log = log or LOG

    def _send(self, req: urllib.request.Request) -> Tuple[int, Any, bytes]:
        try:
            resp = self._opener(req, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()
        status = getattr(resp, "status", None)
        if status is None:
            status = resp.getcode()
        return int(status), getattr(resp, "headers", None), resp.read()

    def _parse(self, raw: bytes) -> ReviewResult:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise OpenRouterError("OpenRouter response is not valid JSON") from exc
        if not isinstance(data, dict):
            raise OpenRouterError("OpenRouter response is not a JSON object")
        if data.get("error"):
            err = data["error"]
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise OpenRouterError(
                redact_secrets(f"OpenRouter error: {message}", [self.api_key])
            )
        choices = data.get("choices") or []
        if not choices:
            raise OpenRouterError("OpenRouter response has no choices")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    parts.append(str(part.get("text") or ""))
                else:
                    parts.append(str(part))
            content = "".join(parts)
        content = str(content or "").strip()
        if not content:
            raise OpenRouterError("OpenRouter response has empty content")
        model = data.get("model")
        if not model:
            model = "unknown"
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return ReviewResult(content=content, model=str(model), usage=usage)

    def review(self, messages: list) -> ReviewResult:
        payload = {"model": self.model, "messages": messages}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        last_error = "OpenRouter request failed"
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
            try:
                status, resp_headers, raw = self._send(req)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = redact_secrets(f"OpenRouter network error: {exc}", [self.api_key])
                if attempt >= self.max_retries:
                    break
                delay = min(self.max_delay, self.base_backoff * (2 ** attempt))
                self.log.warning("OpenRouter network error; retry in %.2fs", delay)
                self.sleep_fn(delay)
                continue

            if status == 200:
                return self._parse(raw)

            if status == 429:
                retry_after = parse_retry_after(_header_get(resp_headers, "Retry-After"))
                if attempt >= self.max_retries:
                    last_error = "OpenRouter 429 rate limited after retries"
                    break
                if retry_after is not None:
                    delay = min(self.max_delay, retry_after)
                else:
                    delay = self.base_backoff * (2 ** attempt) + self._rng.uniform(0, 0.25)
                    delay = min(self.max_delay, delay)
                self.log.warning(
                    "OpenRouter 429 rate limited; retry in %.2fs (attempt %d/%d)",
                    delay,
                    attempt + 1,
                    self.max_retries,
                )
                self.sleep_fn(delay)
                continue

            if status in (500, 502, 503, 504) and attempt < self.max_retries:
                delay = min(self.max_delay, self.base_backoff * (2 ** attempt))
                self.log.warning("OpenRouter HTTP %d; retry in %.2fs", status, delay)
                self.sleep_fn(delay)
                continue

            snippet = redact_secrets(raw.decode("utf-8", "replace")[:300], [self.api_key])
            last_error = f"OpenRouter HTTP {status}: {snippet}"
            break

        raise OpenRouterError(last_error)


def fetch_key_limits(
    api_key: str,
    url: Optional[str] = None,
    timeout: float = 15.0,
    opener: Optional[Callable] = None,
) -> dict:
    """GET /api/v1/key 응답에서 무료 모델 한도 관련 필드만 골라 돌려준다."""
    if not api_key:
        raise ValueError("OPENROUTER_API_KEY is not set")
    url = url or os.environ.get("OPENROUTER_KEY_URL") or DEFAULT_OPENROUTER_KEY_URL
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
        },
        method="GET",
    )
    opener = opener or urllib.request.urlopen
    try:
        resp = opener(req, timeout=timeout)
        status = getattr(resp, "status", None) or resp.getcode()
        raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise OpenRouterError(f"GET /api/v1/key failed: HTTP {exc.code}") from exc
    if int(status) != 200:
        raise OpenRouterError(f"GET /api/v1/key failed: HTTP {status}")
    data = json.loads(raw.decode("utf-8")).get("data") or {}
    daily = data.get("free_model_daily_requests") or {}
    return {
        "is_free_tier": data.get("is_free_tier"),
        "free_model_daily_requests": {
            "used": daily.get("used"),
            "limit": daily.get("limit"),
            "remaining": daily.get("remaining"),
        },
        "usage_daily": data.get("usage_daily"),
        "limit": data.get("limit"),
        "limit_remaining": data.get("limit_remaining"),
    }


# ---------------------------------------------------------------------------
# 프롬프트 · 코멘트 포맷
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "You are a concise, careful GitHub review assistant. "
    "Write one review comment in Korean (존댓말) based only on the provided event data. "
    "Do not invent file contents, test results, or facts that are not in the event data. "
    "If something cannot be verified from the event data, say so explicitly. "
    "Keep the comment short and actionable. "
    "Do not begin the comment with an 'agent:' header; the system adds the header and model footer."
)


def _clip(text: str, limit: int = MAX_PROMPT_CHARS) -> str:
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...(truncated)"


def build_messages(event_type: str, payload: dict) -> list:
    number = event_number(event_type, payload)
    action = payload.get("action")
    lines = [
        f"event_type: {event_type}",
        f"action: {action}",
        f"repository: {repo_full_name(payload)}",
        f"number: {number}",
    ]
    sender = payload.get("sender") or {}
    if sender.get("login"):
        lines.append(f"sender: {sender.get('login')} ({sender.get('type')})")

    if event_type == "issue_comment":
        issue = payload.get("issue") or {}
        comment = payload.get("comment") or {}
        lines.append(f"issue_title: {issue.get('title')}")
        lines.append("issue_body:\n" + _clip(issue.get("body") or "(empty)"))
        lines.append("comment_body:\n" + _clip(comment.get("body") or "(empty)"))
    elif event_type == "pull_request":
        pr = payload.get("pull_request") or {}
        lines.append(f"pr_title: {pr.get('title')}")
        lines.append(f"head_sha: {event_head_oid(event_type, payload)}")
        lines.append(f"changed_files: {pr.get('changed_files')}")
        lines.append(f"additions: {pr.get('additions')} deletions: {pr.get('deletions')}")
        lines.append("pr_body:\n" + _clip(pr.get("body") or "(empty)"))
    elif event_type == "pull_request_review":
        pr = payload.get("pull_request") or {}
        review = payload.get("review") or {}
        lines.append(f"pr_title: {pr.get('title')}")
        lines.append(f"review_state: {review.get('state')}")
        lines.append("review_body:\n" + _clip(review.get("body") or "(empty)"))
    elif event_type == "pull_request_review_comment":
        pr = payload.get("pull_request") or {}
        comment = payload.get("comment") or {}
        lines.append(f"pr_title: {pr.get('title')}")
        lines.append(f"path: {comment.get('path')}")
        lines.append("comment_body:\n" + _clip(comment.get("body") or "(empty)"))
    elif event_type == "issues":
        issue = payload.get("issue") or {}
        lines.append(f"issue_title: {issue.get('title')}")
        lines.append("issue_body:\n" + _clip(issue.get("body") or "(empty)"))

    lines.append(
        "Write a GitHub review comment in Korean. "
        "You may include a short summary, what you could not verify, and what the maintainer should decide."
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def format_comment(content: str, model: str) -> str:
    """`agent: openrouter` 첫 줄과 실제 모델 ID 하단 표기를 붙인 코멘트를 만든다."""
    body = str(content or "").strip()
    prefix = f"agent: {AGENT_ID}"
    if body.lower().startswith(prefix):
        rest = body[len(prefix):].lstrip("\r\n").lstrip()
        if not rest and "\n" in body:
            rest = body.split("\n", 1)[1].lstrip()
        body = rest
    model_name = str(model or "unknown").replace("`", "'").strip() or "unknown"
    footer = (
        f"\n\n---\n<sub>model: `{model_name}` · "
        f"OpenRouter Free Models Router (`{OPENROUTER_MODEL}`)</sub>"
    )
    return f"{prefix}\n\n{body}{footer}"


# ---------------------------------------------------------------------------
# GitHub 게시
# ---------------------------------------------------------------------------
class GitHubPostError(RuntimeError):
    pass


class GitHubPoster:
    def __init__(
        self,
        token: str,
        api_base: Optional[str] = None,
        timeout: float = 30.0,
        opener: Optional[Callable] = None,
        dry_run: bool = False,
        log: Optional[logging.Logger] = None,
    ):
        self.token = token or ""
        self.api_base = (api_base or os.environ.get("GITHUB_API_URL") or DEFAULT_GITHUB_API_URL).rstrip("/")
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen
        self.dry_run = dry_run
        self.log = log or LOG

    def post_comment(self, repo: str, number: int, body: str) -> dict:
        if self.dry_run:
            return {"dry_run": True, "repo": repo, "number": number}
        if not self.token:
            raise GitHubPostError("GITHUB_TOKEN is not set")
        url = f"{self.api_base}/repos/{repo}/issues/{number}/comments"
        data = json.dumps({"body": body}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2026-03-10",
                "User-Agent": "openrouter-reviewer",
            },
            method="POST",
        )
        try:
            resp = self._opener(req, timeout=self.timeout)
            status = getattr(resp, "status", None) or resp.getcode()
            raw = resp.read()
        except urllib.error.HTTPError as exc:
            snippet = redact_secrets(
                exc.read().decode("utf-8", "replace")[:300], [self.token]
            )
            raise GitHubPostError(f"GitHub comment failed: HTTP {exc.code}: {snippet}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GitHubPostError(
                redact_secrets(f"GitHub comment network error: {exc}", [self.token])
            ) from exc
        if int(status) not in (200, 201):
            snippet = redact_secrets(raw.decode("utf-8", "replace")[:300], [self.token])
            raise GitHubPostError(f"GitHub comment failed: HTTP {status}: {snippet}")
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {"status": int(status)}


# ---------------------------------------------------------------------------
# 수신 파이프라인
# ---------------------------------------------------------------------------
@dataclass
class IngestResult:
    status: str  # "queued" | "ignored"
    reason: str = ""
    key: str = ""
    http_status: int = 200


class Reviewer:
    def __init__(
        self,
        store: StateStore,
        debounce: Optional[DebounceQueue],
        client: Optional[OpenRouterClient] = None,
        poster: Optional[GitHubPoster] = None,
        bot_login: str = "",
        secret: str = "",
        dry_run: bool = True,
        log: Optional[logging.Logger] = None,
    ):
        self.store = store
        self.debounce = debounce
        self.client = client
        self.poster = poster
        self.bot_login = bot_login or ""
        self.secret = secret or ""
        self.dry_run = dry_run
        self.log = log or LOG
        self._secrets = [s for s in (secret, getattr(client, "api_key", ""), getattr(poster, "token", "")) if s]

    def _redact(self, text: str) -> str:
        return redact_secrets(text, self._secrets)

    def ingest(
        self,
        event_type: str,
        payload: dict,
        delivery_id: str = "",
        body_bytes: Optional[bytes] = None,
        signature_header: Optional[str] = None,
        now: Optional[float] = None,
        replay: bool = False,
    ) -> IngestResult:
        # 1) 서명 검증
        if self.secret:
            if not verify_signature(self.secret, body_bytes or b"", signature_header):
                self.log.warning("rejected webhook: invalid signature (event=%s)", event_type)
                return IngestResult("ignored", "invalid_signature", http_status=401)
        # 2) X-GitHub-Delivery 중복 차단
        if delivery_id and self.store.seen_delivery(delivery_id):
            self.log.info("ignored webhook: duplicate delivery (%s)", delivery_id)
            return IngestResult("ignored", "duplicate_delivery", http_status=200)
        # 3) 자기 루프 방지
        if is_self_loop(event_type, payload, self.bot_login):
            self.store.mark_delivery(delivery_id, "ignored_self_loop", now)
            self.log.info("ignored webhook: self loop (event=%s)", event_type)
            return IngestResult("ignored", "self_loop", http_status=200)
        # 4) 검토 대상 이벤트인지
        if not is_reviewable_event(event_type, payload):
            self.store.mark_delivery(delivery_id, "ignored_event", now)
            self.log.info(
                "ignored webhook: unsupported event (%s action=%s)",
                event_type,
                payload.get("action"),
            )
            return IngestResult("ignored", "unsupported_event", http_status=200)

        key = debounce_key(event_type, payload)
        if replay or self.debounce is None:
            self.store.mark_delivery(delivery_id, "accepted_replay", now)
            return IngestResult("queued", "replay", key=key, http_status=202)
        # 5) 디바운스 대기열에 넣는다(마지막 이벤트가 앞선 대기를 덮어쓴다)
        self.debounce.enqueue(key, event_type, delivery_id, payload, now=now)
        self.store.mark_delivery(delivery_id, "queued", now)
        self.log.info(
            "queued webhook: key=%s window=%.1fs delivery=%s",
            key,
            self.debounce.window_seconds,
            delivery_id or "-",
        )
        return IngestResult("queued", "", key=key, http_status=202)

    def review_event(self, event_type: str, payload: dict) -> Tuple[ReviewResult, str]:
        if self.client is None:
            raise OpenRouterError("OpenRouter client is not configured")
        messages = build_messages(event_type, payload)
        result = self.client.review(messages)
        comment = format_comment(result.content, result.model)
        return result, comment

    def publish(self, event_type: str, payload: dict, comment: str) -> dict:
        if self.dry_run or self.poster is None:
            return {"dry_run": True}
        number = event_number(event_type, payload)
        if number is None:
            raise GitHubPostError("event has no issue/PR number")
        return self.poster.post_comment(repo_full_name(payload), number, comment)

    def process_event(self, event_type: str, payload: dict, delivery_id: str = "") -> Tuple[ReviewResult, str, dict]:
        result, comment = self.review_event(event_type, payload)
        posted = self.publish(event_type, payload, comment)
        if delivery_id:
            self.store.set_delivery_outcome(delivery_id, "processed")
        return result, comment, posted


# ---------------------------------------------------------------------------
# HTTP 서버
# ---------------------------------------------------------------------------
def make_handler(reviewer: Reviewer):
    class WebhookHandler(BaseHTTPRequestHandler):
        server_version = "openrouter-reviewer"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
            LOG.info("http %s - %s", self.address_string(), fmt % args)

        def _send_json(self, status: int, body: dict) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except BrokenPipeError:
                pass

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in ("/healthz", "/health"):
                self._send_json(200, {"status": "ok"})
            else:
                self._send_json(404, {"status": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path not in ("/webhook", "/"):
                self._send_json(404, {"status": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send_json(411, {"status": "error", "reason": "length_required"})
                return
            if length < 0 or length > MAX_BODY_BYTES:
                self._send_json(413, {"status": "error", "reason": "payload_too_large"})
                return
            body = self.rfile.read(length)
            event_type = self.headers.get("X-GitHub-Event", "")
            delivery_id = self.headers.get("X-GitHub-Delivery", "")
            signature = self.headers.get("X-Hub-Signature-256")
            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._send_json(400, {"status": "error", "reason": "invalid_json"})
                return
            if not isinstance(payload, dict):
                self._send_json(400, {"status": "error", "reason": "invalid_json"})
                return
            result = reviewer.ingest(
                event_type,
                payload,
                delivery_id=delivery_id,
                body_bytes=body,
                signature_header=signature,
            )
            response = {"status": result.status}
            if result.reason:
                response["reason"] = result.reason
            if result.key:
                response["key"] = result.key
            self._send_json(result.http_status, response)

    return WebhookHandler


def worker_loop(
    reviewer: Reviewer,
    stop_event: threading.Event,
    poll_interval: float = 0.5,
) -> None:
    while not stop_event.is_set():
        try:
            due = reviewer.debounce.pop_due() if reviewer.debounce else []
            for event in due:
                try:
                    result, comment, posted = reviewer.process_event(
                        event.event_type, event.payload, event.delivery_id
                    )
                    if reviewer.dry_run:
                        LOG.info(
                            "dry-run review ready key=%s model=%s chars=%d (GitHub post skipped)",
                            event.key,
                            result.model,
                            len(comment),
                        )
                        print(f"--- dry-run comment ({result.model}) ---")
                        print(comment)
                        sys.stdout.flush()
                    else:
                        LOG.info(
                            "posted review key=%s model=%s posted=%s",
                            event.key,
                            result.model,
                            bool(posted),
                        )
                except Exception as exc:  # noqa: BLE001
                    LOG.error(
                        "review failed key=%s error=%s",
                        event.key,
                        reviewer._redact(str(exc)),
                    )
        except Exception as exc:  # noqa: BLE001
            LOG.error("worker error: %s", reviewer._redact(str(exc)))
        stop_event.wait(poll_interval)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reviewer.py",
        description="OpenRouter Free Models Router (openrouter/free) GitHub Webhook reviewer",
    )
    parser.add_argument("--serve", action="store_true", help="웹훅 HTTP 서버 실행(기본 동작)")
    parser.add_argument("--replay", metavar="PAYLOAD.json", help="저장된 GitHub Webhook 페이로드를 재현")
    parser.add_argument("--check-limits", action="store_true", help="GET /api/v1/key로 무료 모델 한도 점검")
    parser.add_argument("--dry-run", action="store_true", help="GitHub에 게시하지 않음(모델 호출은 함)")
    parser.add_argument("--post", action="store_true", help="--replay에서도 GitHub에 실제 게시(기본은 게시 안 함)")
    parser.add_argument("--event", default=None, help="--replay의 이벤트 종류 강제 지정")
    parser.add_argument("--delivery-id", default="", help="--replay에서 X-GitHub-Delivery 값으로 사용")
    parser.add_argument("--signature", default=None, help="--replay에서 X-Hub-Signature-256 값으로 사용")
    parser.add_argument("--host", default=os.environ.get("REVIEWER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("REVIEWER_PORT", "8080")))
    parser.add_argument(
        "--debounce-seconds",
        type=float,
        default=float(os.environ.get("REVIEWER_DEBOUNCE_SECONDS", str(DEBOUNCE_SECONDS))),
        help=f"같은 키 이벤트를 합치는 창(기본 {DEBOUNCE_SECONDS:.0f}초)",
    )
    parser.add_argument("--poll-seconds", type=float, default=0.5, help="디바운스 대기열 확인 주기")
    parser.add_argument(
        "--state-dir",
        default=os.environ.get("REVIEWER_STATE_DIR", ""),
        help="SQLite 상태 파일 폴더(서버 기본 ./state)",
    )
    parser.add_argument(
        "--bot-login",
        default=os.environ.get("REVIEWER_BOT_LOGIN", ""),
        help="자기 자신으로 볼 GitHub 봇 login(예: openrouter-reviewer[bot])",
    )
    parser.add_argument("--log-level", default=os.environ.get("REVIEWER_LOG_LEVEL", "INFO"))
    return parser


def setup_logging(level: str) -> None:
    numeric = getattr(logging, str(level).upper(), logging.INFO)
    logging.basicConfig(level=numeric, format="%(asctime)s %(levelname)s %(message)s")


def run_check_limits() -> int:
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        print("ERROR: OPENROUTER_API_KEY is not set", file=sys.stderr)
        return 2
    try:
        info = fetch_key_limits(api_key)
    except (OpenRouterError, ValueError) as exc:
        print(f"ERROR: {redact_secrets(str(exc), [api_key])}", file=sys.stderr)
        return 1
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def run_replay(args: argparse.Namespace) -> int:
    try:
        with open(args.replay, "rb") as handle:
            body = handle.read()
    except OSError as exc:
        print(f"ERROR: cannot read payload: {exc}", file=sys.stderr)
        return 2
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        print(f"ERROR: payload is not valid JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(payload, dict):
        print("ERROR: payload must be a JSON object", file=sys.stderr)
        return 2
    event_type = args.event or infer_event_type(payload)

    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
    if args.signature and not secret:
        print("ERROR: --signature requires GITHUB_WEBHOOK_SECRET", file=sys.stderr)
        return 2
    # 서명은 --signature를 준 경우에만 검사한다(로컬 재현은 저장된 페이로드를 그대로 재생).
    verify_secret = secret if args.signature else ""

    dry_run = True if not args.post else bool(args.dry_run)
    temp_dir = None
    if args.state_dir:
        store = StateStore(os.path.join(args.state_dir, "state.sqlite3"))
    else:
        temp_dir = tempfile.TemporaryDirectory(prefix="openrouter-reviewer-")
        store = StateStore(os.path.join(temp_dir.name, "state.sqlite3"))
    poster = GitHubPoster(token=os.environ.get("GITHUB_TOKEN", ""), dry_run=dry_run)
    reviewer = Reviewer(
        store=store,
        debounce=None,
        client=None,
        poster=poster,
        bot_login=args.bot_login,
        secret=verify_secret,
        dry_run=dry_run,
    )
    try:
        ingest = reviewer.ingest(
            event_type,
            payload,
            delivery_id=args.delivery_id,
            body_bytes=body,
            signature_header=args.signature,
            replay=True,
        )
        if ingest.status == "ignored":
            print(f"ignored: {ingest.reason} (event={event_type})")
            return 0
        if not api_key:
            print("ERROR: OPENROUTER_API_KEY is not set", file=sys.stderr)
            return 2
        reviewer.client = OpenRouterClient(api_key=api_key)
        reviewer._secrets.append(api_key)
        result, comment, posted = reviewer.process_event(event_type, payload, args.delivery_id)
        print(f"event: {event_type}")
        print(f"repo: {repo_full_name(payload)}")
        print(f"number: {event_number(event_type, payload)}")
        print(f"model: {result.model}")
        print(f"dry_run: {str(dry_run).lower()}")
        print("--- comment ---")
        print(comment)
        if not dry_run:
            print("--- posted ---")
            print(f"posted: {json.dumps(posted, ensure_ascii=False)[:200]}")
        return 0
    except (OpenRouterError, GitHubPostError, ValueError) as exc:
        print(f"ERROR: {reviewer._redact(str(exc))}", file=sys.stderr)
        return 1
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()


def run_serve(args: argparse.Namespace) -> int:
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
    if not secret:
        print("ERROR: GITHUB_WEBHOOK_SECRET is required for --serve", file=sys.stderr)
        return 2
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        print("ERROR: OPENROUTER_API_KEY is required for --serve", file=sys.stderr)
        return 2
    dry_run = bool(args.dry_run)
    token = os.environ.get("GITHUB_TOKEN", "")
    if not dry_run and not token:
        print("ERROR: GITHUB_TOKEN is required unless --dry-run", file=sys.stderr)
        return 2
    state_dir = args.state_dir or "state"
    store = StateStore(os.path.join(state_dir, "state.sqlite3"))
    debounce = DebounceQueue(store, window_seconds=args.debounce_seconds)
    client = OpenRouterClient(api_key=api_key)
    poster = GitHubPoster(token=token, dry_run=dry_run)
    reviewer = Reviewer(
        store=store,
        debounce=debounce,
        client=client,
        poster=poster,
        bot_login=args.bot_login,
        secret=secret,
        dry_run=dry_run,
    )
    stop_event = threading.Event()
    worker = threading.Thread(
        target=worker_loop,
        args=(reviewer, stop_event, args.poll_seconds),
        daemon=True,
        name="reviewer-worker",
    )
    worker.start()
    handler = make_handler(reviewer)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    LOG.info(
        "listening on http://%s:%d (dry_run=%s debounce=%.1fs)",
        args.host,
        args.port,
        dry_run,
        args.debounce_seconds,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOG.info("shutting down")
    finally:
        stop_event.set()
        server.server_close()
        worker.join(timeout=2)
    return 0


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.log_level)
    if args.check_limits:
        return run_check_limits()
    if args.replay:
        return run_replay(args)
    return run_serve(args)


if __name__ == "__main__":
    sys.exit(main())
