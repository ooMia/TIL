#!/usr/bin/env python3
"""Gemini 무료 티어 라우터 (Python 3.12 표준 라이브러리만 사용).

OpenAI 호환 `POST /v1/chat/completions` 요청을 Gemini API(Free Tier 프로젝트)
로 넘기면서 모델별 429 쿨다운을 정밀하게 추적한다.

- 429 응답 본문의 quotaId / RetryInfo / retryDelay / PerDay vs PerMinute 분석
  - PerDay / RPD  -> 다음 태평양 시간 자정(America/Los_Angeles 00:00)까지 쿨다운
  - PerMinute / RPM / TPM -> retryDelay(없으면 60초) 동안 쿨다운
- 402 Prepay 크레딧 고갈 -> 해당 프로바이더를 격리하고 다음 폴백으로 전환
- 400 / 401 / 403 -> 재시도·폴백 없이 즉시 반환
- 404(모델 없음) -> 선택적 스킵 후 다음 모델
- 최후 폴백: OPENROUTER_API_KEY(또는 CF AI Gateway BYOK)가 있으면 openrouter/free

환경변수 이름만 문서화하며, 값(키·토큰)은 어떤 응답에도 평문으로 내보내지 않는다.
"""

from __future__ import annotations

import argparse
import email.utils
import hmac
import json
import logging
import math
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        _PACIFIC_TZ: Any = ZoneInfo("America/Los_Angeles")
    except (ZoneInfoNotFoundError, KeyError, ValueError):  # pragma: no cover - slim 이미지 대비
        _PACIFIC_TZ = None
except ImportError:  # pragma: no cover
    _PACIFIC_TZ = None

ROUTER_VERSION = "1.0.0"
SERVICE_NAME = "gemini-free-router"
# Cloudflare AI Gateway 는 Python urllib 기본 User-Agent 를 403 error code 1010 으로 차단한다.
# 업스트림 요청에는 항상 이 명시적 User-Agent 를 보낸다(2026-12-22 실측).
USER_AGENT = f"{SERVICE_NAME}/{ROUTER_VERSION}"
OPENROUTER_FALLBACK_MODEL = "openrouter/free"
# 2026-12-22 실측: gemini-2.5-flash 는 신규 사용자에게 HTTP 404(더 이상 제공되지 않음)이고
# gemini-3.5-flash-lite 와 gemini-3.1-flash-lite 가 200 OK 로 동작했다.
# gemini-3.5-flash 는 실측 시 일시 503(high demand)이었으므로 보조 후순위로 둔다.
DEFAULT_MODELS_CHAIN = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]
GEMINI_PROVIDER = "gemini"
OPENROUTER_PROVIDER = "openrouter"
PACIFIC_TZ_NAME = "America/Los_Angeles"

# 기본 업스트림 엔드포인트 (테스트에서는 환경변수로 로컬 mock 서버를 가리킨다).
DEFAULT_GEMINI_API_BASE = "https://generativelanguage.googleapis.com"
DEFAULT_GEMINI_API_VERSION = "v1beta"
DEFAULT_OPENROUTER_API_BASE = "https://openrouter.ai/api/v1"
DEFAULT_UPSTREAM_TIMEOUT = 120.0
DEFAULT_QUARANTINE_SECONDS = 300.0
DEFAULT_MINUTE_COOLDOWN_SECONDS = 60.0
DEFAULT_MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MiB

# 429 본문 분류용 키워드 (대소문자 무시).
# Gemini API 공식 오류 페이지: 429 rate_limit_exceeded=분 단위, quota_exceeded=일일 할당.
_DAY_429_RE = re.compile(r"(PerDay|\bRPD\b|quota_exceeded|per[\s_-]*day)", re.IGNORECASE)
_MINUTE_429_RE = re.compile(
    r"(PerMinute|\bRPM\b|\bTPM\b|rate_limit_exceeded|per[\s_-]*minute)", re.IGNORECASE
)
_RETRY_DELAY_JSON_RE = re.compile(r'"retryDelay"\s*:\s*"([^"]+)"')
_RETRY_IN_MESSAGE_RE = re.compile(
    r"Please retry in\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s)\b", re.IGNORECASE
)
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

_COUNTER_KEYS = (
    "success",
    "rate_limit_minute",
    "rate_limit_day",
    "payment_required",
    "client_error",
    "not_found",
    "auth_error",
    "upstream_error",
    "network_error",
)

logger = logging.getLogger(SERVICE_NAME)


# ---------------------------------------------------------------------------
# 시간·태평양 자정 계산
# ---------------------------------------------------------------------------


def _iso_utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _nth_weekday_utc_epoch(year: int, month: int, weekday: int, nth: int, hour_utc: int) -> float:
    """해당 월의 N번째 요일(월=0)을 UTC epoch로 반환한다."""
    first = datetime(year, month, 1, hour_utc, tzinfo=timezone.utc)
    days_ahead = (weekday - first.weekday()) % 7
    day = 1 + days_ahead + (nth - 1) * 7
    return datetime(year, month, day, hour_utc, tzinfo=timezone.utc).timestamp()


def _pacific_offset_seconds(epoch: float) -> int:
    """America/Los_Angeles 오프셋(초). tzdata가 없을 때 쓰는 미국 DST 규칙(2007+)."""
    year = datetime.fromtimestamp(epoch, tz=timezone.utc).year
    # DST 시작: 3월 두 번째 일요일 02:00 PST(10:00 UTC)
    # DST 종료: 11월 첫 번째 일요일 02:00 PDT(09:00 UTC)
    dst_start = _nth_weekday_utc_epoch(year, 3, 6, 2, 10)
    dst_end = _nth_weekday_utc_epoch(year, 11, 6, 1, 9)
    return -7 * 3600 if dst_start <= epoch < dst_end else -8 * 3600


def _next_pacific_midnight_fallback(now_epoch: float) -> float:
    offset = _pacific_offset_seconds(now_epoch)
    now_pt = datetime.fromtimestamp(now_epoch + offset, tz=timezone.utc)
    next_date = now_pt.date() + timedelta(days=1)
    local_midnight_as_utc = datetime(
        next_date.year, next_date.month, next_date.day, tzinfo=timezone.utc
    ).timestamp()
    # 그 날 자정의 실제 오프셋을 구해 UTC로 되돌린다.
    approx_utc = local_midnight_as_utc + 8 * 3600
    offset_at_midnight = _pacific_offset_seconds(approx_utc)
    return local_midnight_as_utc - offset_at_midnight


def next_pacific_midnight_epoch(now_epoch: float) -> float:
    """now_epoch 이후의 다음 America/Los_Angeles 00:00을 UTC epoch로 반환한다."""
    if _PACIFIC_TZ is not None:
        now_pt = datetime.fromtimestamp(now_epoch, tz=timezone.utc).astimezone(_PACIFIC_TZ)
        next_date = now_pt.date() + timedelta(days=1)
        midnight = datetime(
            next_date.year,
            next_date.month,
            next_date.day,
            tzinfo=_PACIFIC_TZ,
        )
        return midnight.timestamp()
    return _next_pacific_midnight_fallback(now_epoch)


# ---------------------------------------------------------------------------
# 429 / retryDelay 분석
# ---------------------------------------------------------------------------


@dataclass
class CooldownDecision:
    kind: str  # "day" | "minute"
    until: float  # UTC epoch
    seconds: float
    reason: str
    retry_delay: float | None = None


def parse_duration_seconds(raw: Any) -> float | None:
    """protobuf duration 문자열("34s", "1m30s", "500ms")을 초로 바꾼다."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if not text:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)ms", text)
    if match:
        return float(match.group(1)) / 1000.0
    match = re.fullmatch(r"(?:(\d+(?:\.\d+)?)m)?(\d+(?:\.\d+)?)s", text)
    if match:
        minutes = float(match.group(1)) if match.group(1) else 0.0
        seconds = float(match.group(2))
        return minutes * 60.0 + seconds
    match = re.fullmatch(r"\d+(?:\.\d+)?", text)
    if match:
        return float(text)
    return None


def _walk_error_signals(
    obj: Any, quota_signals: list[str], retry_delays: list[str]
) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            lkey = str(key).lower()
            if lkey in (
                "quotaid",
                "quota_limit",
                "quota_limit_value",
                "quota_metric",
                "quota_metric_id",
                "reason",
                "code",
                "status",
                "message",
            ) and isinstance(value, str):
                quota_signals.append(value)
            if lkey == "retrydelay" and isinstance(value, str):
                retry_delays.append(value)
            _walk_error_signals(value, quota_signals, retry_delays)
    elif isinstance(obj, list):
        for item in obj:
            _walk_error_signals(item, quota_signals, retry_delays)


def extract_retry_delay(
    body_text: str, headers: Mapping[str, str] | None = None
) -> float | None:
    """RetryInfo.retryDelay -> 본문 문구 -> Retry-After 헤더 순으로 지연(초)을 찾는다."""
    delays: list[str] = []
    try:
        parsed = json.loads(body_text) if body_text else None
    except (ValueError, TypeError):
        parsed = None
    if parsed is not None:
        quota_signals: list[str] = []
        _walk_error_signals(parsed, quota_signals, delays)
        for raw in delays:
            seconds = parse_duration_seconds(raw)
            if seconds is not None and seconds > 0:
                return seconds

    for match in _RETRY_DELAY_JSON_RE.finditer(body_text or ""):
        seconds = parse_duration_seconds(match.group(1))
        if seconds is not None and seconds > 0:
            return seconds

    for match in _RETRY_IN_MESSAGE_RE.finditer(body_text or ""):
        seconds = float(match.group(1))
        if match.group(2).lower() == "ms":
            seconds /= 1000.0
        if seconds > 0:
            return seconds

    if headers:
        retry_after = None
        for key, value in headers.items():
            if str(key).lower() == "retry-after":
                retry_after = value
                break
        if retry_after:
            text = str(retry_after).strip()
            if re.fullmatch(r"\d+(?:\.\d+)?", text):
                seconds = float(text)
                if seconds > 0:
                    return seconds
            try:
                when = email.utils.parsedate_to_datetime(text)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                seconds = when.timestamp() - time.time()
                if seconds > 0:
                    return seconds
            except (TypeError, ValueError):
                pass
    return None


def classify_429(
    body_text: str,
    headers: Mapping[str, str] | None,
    now_epoch: float,
    default_minute_seconds: float = DEFAULT_MINUTE_COOLDOWN_SECONDS,
) -> CooldownDecision:
    """Gemini 429 응답을 PerDay(태평양 자정) 또는 PerMinute(retryDelay)로 분류한다."""
    quota_signals: list[str] = []
    retry_delays: list[str] = []
    try:
        parsed = json.loads(body_text) if body_text else None
    except (ValueError, TypeError):
        parsed = None
    if parsed is not None:
        _walk_error_signals(parsed, quota_signals, retry_delays)

    combined = "\n".join([body_text or "", *quota_signals])
    delay = None
    for raw in retry_delays:
        delay = parse_duration_seconds(raw)
        if delay is not None and delay > 0:
            break
        delay = None
    if delay is None:
        delay = extract_retry_delay(body_text, headers)

    day_match = _DAY_429_RE.search(combined)
    if day_match:
        until = next_pacific_midnight_epoch(now_epoch)
        seconds = max(1.0, until - now_epoch)
        reason = (
            f"daily quota exhausted ({day_match.group(0)}); "
            f"resets at {PACIFIC_TZ_NAME} midnight"
        )
        return CooldownDecision("day", until, seconds, reason, delay)

    minute_match = _MINUTE_429_RE.search(combined)
    if delay is None:
        delay = default_minute_seconds
    delay = max(1.0, float(delay))
    if minute_match:
        reason = f"per-minute limit ({minute_match.group(0)}); wait {delay:g}s"
    else:
        reason = f"429 retry delay {delay:g}s"
    return CooldownDecision("minute", now_epoch + delay, delay, reason, delay)


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------


@dataclass
class Config:
    bearer_token: str
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    models_chain: list[str] = field(default_factory=list)
    cf_gateway_base_url: str = ""
    cf_aig_token: str = ""
    cf_cache_ttl: int | None = None
    gemini_api_base: str = DEFAULT_GEMINI_API_BASE
    gemini_api_version: str = DEFAULT_GEMINI_API_VERSION
    openrouter_api_base: str = DEFAULT_OPENROUTER_API_BASE
    state_path: str = ""
    upstream_timeout: float = DEFAULT_UPSTREAM_TIMEOUT
    quarantine_seconds: float = DEFAULT_QUARANTINE_SECONDS
    openrouter_byok: bool = False
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Config":
        source = os.environ if env is None else env
        token = (source.get("ROUTER_BEARER_TOKEN") or "").strip()
        if not token:
            raise ValueError("ROUTER_BEARER_TOKEN is required")

        gemini_key = (source.get("GEMINI_API_KEY") or "").strip()
        openrouter_key = (source.get("OPENROUTER_API_KEY") or "").strip()
        cf_base = (source.get("CF_AI_GATEWAY_BASE_URL") or "").strip().rstrip("/")
        # 인증된 Cloudflare AI Gateway 토큰. CF_AIG_TOKEN 을 우선하고 별칭도 받는다.
        cf_token_raw = (
            source.get("CF_AIG_TOKEN")
            or source.get("CF_AI_GATEWAY_TOKEN")
            or source.get("CF_AIG_AUTHORIZATION")
            or ""
        ).strip()
        if cf_token_raw.lower().startswith("bearer "):
            cf_token_raw = cf_token_raw[len("bearer ") :].strip()
        cf_token = cf_token_raw
        openrouter_byok = _parse_bool((source.get("OPENROUTER_BYOK") or "").strip())

        if openrouter_byok and not cf_base:
            raise ValueError(
                "OPENROUTER_BYOK=1 requires CF_AI_GATEWAY_BASE_URL (BYOK is a Cloudflare AI Gateway feature)"
            )

        chain = parse_models_chain((source.get("MODELS_CHAIN") or "").strip())
        # MODELS_CHAIN 을 비워 두고 Gemini 접근이 가능하면 실측으로 확인한 기본 체인을 쓴다.
        if not chain and (gemini_key or cf_base):
            chain = list(DEFAULT_MODELS_CHAIN)
        if not chain and not openrouter_key and not (cf_base and openrouter_byok):
            raise ValueError(
                "MODELS_CHAIN is empty and the OpenRouter free fallback is not enabled"
            )
        if chain and not gemini_key and not cf_base:
            raise ValueError(
                "GEMINI_API_KEY is required for direct Gemini API calls; "
                "set CF_AI_GATEWAY_BASE_URL to use Cloudflare AI Gateway BYOK instead"
            )

        return cls(
            bearer_token=token,
            gemini_api_key=gemini_key,
            openrouter_api_key=openrouter_key,
            models_chain=chain,
            cf_gateway_base_url=cf_base,
            cf_aig_token=cf_token,
            cf_cache_ttl=_parse_optional_int(source.get("CF_AIG_CACHE_TTL")),
            gemini_api_base=(source.get("GEMINI_API_BASE") or DEFAULT_GEMINI_API_BASE).strip(),
            gemini_api_version=(
                source.get("GEMINI_API_VERSION") or DEFAULT_GEMINI_API_VERSION
            ).strip(),
            openrouter_api_base=(
                source.get("OPENROUTER_API_BASE") or DEFAULT_OPENROUTER_API_BASE
            ).strip(),
            state_path=(source.get("STATE_PATH") or "").strip(),
            upstream_timeout=_parse_positive_float(
                source.get("UPSTREAM_TIMEOUT"), DEFAULT_UPSTREAM_TIMEOUT
            ),
            quarantine_seconds=_parse_positive_float(
                source.get("PROVIDER_QUARANTINE_SECONDS"), DEFAULT_QUARANTINE_SECONDS
            ),
            openrouter_byok=openrouter_byok,
            max_body_bytes=_parse_positive_int(
                source.get("MAX_BODY_BYTES"), DEFAULT_MAX_BODY_BYTES
            ),
        )


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _parse_optional_int(value: str | None) -> int | None:
    if value is None or not str(value).strip():
        return None
    try:
        parsed = int(str(value).strip())
    except ValueError as exc:
        raise ValueError("CF_AIG_CACHE_TTL must be an integer number of seconds") from exc
    if parsed < 60:
        raise ValueError("CF_AIG_CACHE_TTL must be at least 60 seconds")
    return parsed


def _parse_positive_float(value: str | None, default: float) -> float:
    if value is None or not str(value).strip():
        return default
    try:
        parsed = float(str(value).strip())
    except ValueError as exc:
        raise ValueError("numeric environment variable is not a number") from exc
    if parsed <= 0:
        raise ValueError("numeric environment variable must be greater than 0")
    return parsed


def _parse_positive_int(value: str | None, default: int) -> int:
    if value is None or not str(value).strip():
        return default
    try:
        parsed = int(str(value).strip())
    except ValueError as exc:
        raise ValueError("numeric environment variable is not an integer") from exc
    if parsed <= 0:
        raise ValueError("numeric environment variable must be greater than 0")
    return parsed


def normalize_gemini_model(name: str) -> str:
    text = str(name).strip()
    if text.startswith("models/"):
        text = text[len("models/") :]
    if not text or not _MODEL_NAME_RE.fullmatch(text):
        raise ValueError(f"invalid Gemini model name: {name!r}")
    return text


def parse_models_chain(raw: str) -> list[str]:
    """MODELS_CHAIN: 콤마 구분 목록 또는 JSON 배열(문자열/{"model": ...})을 받는다."""
    if not raw:
        return []
    items: Any
    if raw.startswith("[") or raw.startswith("{"):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"MODELS_CHAIN is not valid JSON: {exc}") from exc
        if isinstance(parsed, dict):
            parsed = parsed.get("models", [])
        if not isinstance(parsed, list):
            raise ValueError("MODELS_CHAIN JSON must be an array or an object with a models array")
        items = parsed
    else:
        items = [part.strip() for part in raw.split(",") if part.strip()]

    models: list[str] = []
    for item in items:
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            provider_name = str(item.get("provider") or "").strip().lower()
            if provider_name and provider_name not in ("gemini", "google", "google-ai-studio"):
                raise ValueError("MODELS_CHAIN only supports Gemini provider entries")
            name = item.get("model") or item.get("id") or ""
        else:
            raise ValueError("MODELS_CHAIN entries must be strings or objects with a model field")
        model = normalize_gemini_model(str(name))
        if model not in models:
            models.append(model)
    return models


# ---------------------------------------------------------------------------
# 상태 저장 (state.json 영속화)
# ---------------------------------------------------------------------------


class RouterState:
    def __init__(self, path: str, clock: Callable[[], float]):
        self.path = path
        self.clock = clock
        self.lock = threading.RLock()
        self.data: dict[str, Any] = {
            "version": 1,
            "models": {},
            "providers": {},
            "counters": {},
        }
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                if isinstance(loaded, dict):
                    for section in ("models", "providers", "counters"):
                        if isinstance(loaded.get(section), dict):
                            self.data[section] = loaded[section]
            except (OSError, ValueError) as exc:
                logger.warning("state file could not be loaded; starting with empty state: %s", exc)

    def _model_entry(self, model: str) -> dict[str, Any]:
        entry = self.data["models"].setdefault(model, {})
        if not isinstance(entry, dict):
            entry = {}
            self.data["models"][model] = entry
        return entry

    def _provider_entry(self, provider: str) -> dict[str, Any]:
        entry = self.data["providers"].setdefault(provider, {})
        if not isinstance(entry, dict):
            entry = {}
            self.data["providers"][provider] = entry
        return entry

    def cooldown_snapshot(self, model: str, now: float | None = None) -> dict[str, Any]:
        now = self.clock() if now is None else now
        with self.lock:
            entry = dict(self._model_entry(model))
        until = _as_float(entry.get("cooldown_until"))
        remaining = max(0.0, until - now)
        if remaining <= 0:
            return {
                "active": False,
                "kind": "",
                "until": None,
                "remaining_seconds": 0,
                "reason": "",
                "reset_basis": "",
            }
        kind = str(entry.get("cooldown_kind") or "")
        return {
            "active": True,
            "kind": kind,
            "until": _iso_utc(until),
            "until_epoch": until,
            "remaining_seconds": int(math.ceil(remaining)),
            "reason": str(entry.get("reason") or ""),
            "reset_basis": (
                f"{PACIFIC_TZ_NAME} midnight"
                if kind == "day"
                else "retryDelay / Retry-After"
            ),
        }

    def set_cooldown(self, model: str, until: float, kind: str, reason: str) -> None:
        with self.lock:
            entry = self._model_entry(model)
            entry["cooldown_until"] = float(until)
            entry["cooldown_kind"] = kind
            entry["reason"] = reason
            entry["updated_at"] = self.clock()
            self._save_locked()

    def provider_snapshot(self, provider: str, now: float | None = None) -> dict[str, Any]:
        now = self.clock() if now is None else now
        with self.lock:
            entry = dict(self._provider_entry(provider))
        until = _as_float(entry.get("quarantined_until"))
        remaining = max(0.0, until - now)
        active = remaining > 0
        return {
            "quarantined": active,
            "until": _iso_utc(until) if active else None,
            "remaining_seconds": int(math.ceil(remaining)) if active else 0,
            "reason": str(entry.get("reason") or "") if active else "",
            "last_status": entry.get("last_status"),
        }

    def quarantine_provider(self, provider: str, seconds: float, reason: str) -> float:
        now = self.clock()
        until = now + max(1.0, float(seconds))
        with self.lock:
            entry = self._provider_entry(provider)
            entry["quarantined_until"] = until
            entry["reason"] = reason
            entry["last_status"] = 402
            entry["updated_at"] = now
            self._save_locked()
        return until

    def record(self, model: str, outcome: str, status: int | None = None) -> None:
        now = self.clock()
        with self.lock:
            counters = self.data["counters"].setdefault(model, {})
            if not isinstance(counters, dict):
                counters = {}
                self.data["counters"][model] = counters
            counters[outcome] = int(counters.get(outcome, 0) or 0) + 1
            entry = self._model_entry(model)
            if status is not None:
                entry["last_status"] = status
            entry["updated_at"] = now
            self._save_locked()

    def counters_snapshot(self, model: str) -> dict[str, int]:
        with self.lock:
            raw = self.data["counters"].get(model, {})
            if not isinstance(raw, dict):
                raw = {}
            snapshot = {key: 0 for key in _COUNTER_KEYS}
            for key, value in raw.items():
                try:
                    snapshot[str(key)] = int(value)
                except (TypeError, ValueError):
                    continue
            return snapshot

    def last_status(self, model: str) -> int | None:
        with self.lock:
            value = self._model_entry(model).get("last_status")
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _save_locked(self) -> None:
        if not self.path:
            return
        directory = os.path.dirname(os.path.abspath(self.path)) or "."
        tmp_path = ""
        try:
            os.makedirs(directory, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=directory)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self.path)
            tmp_path = ""
        except OSError as exc:
            logger.warning("could not persist state file: %s", exc)
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass


def _as_float(value: Any) -> float:
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------------------
# OpenAI <-> Gemini 변환
# ---------------------------------------------------------------------------


def _content_to_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            if isinstance(part, str):
                pieces.append(part)
            elif isinstance(part, dict):
                ptype = str(part.get("type") or "text")
                if ptype != "text" and "text" not in part:
                    raise ValueError(f"only text message content is supported (got {ptype!r})")
                pieces.append(str(part.get("text") or ""))
            else:
                raise ValueError("message content parts must be strings or objects")
        return "".join(pieces)
    raise ValueError("message content must be a string or an array of text parts")


def openai_to_gemini_request(body: Mapping[str, Any]) -> dict[str, Any]:
    """OpenAI Chat Completions 요청을 Gemini generateContent 요청으로 바꾼다."""
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty array")

    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            raise ValueError(f"messages[{index}] must be an object")
        role = str(message.get("role") or "user").strip().lower()
        text = _content_to_text(message.get("content"))
        if role in ("system", "developer"):
            system_parts.append(text)
        elif role == "user":
            contents.append({"role": "user", "parts": [{"text": text}]})
        elif role in ("assistant", "model"):
            contents.append({"role": "model", "parts": [{"text": text}]})
        else:
            raise ValueError(f"unsupported message role: {role}")

    if not contents:
        raise ValueError("at least one user or assistant message is required")

    request: dict[str, Any] = {"contents": contents}
    if system_parts:
        request["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

    generation: dict[str, Any] = {}
    simple_map = {
        "temperature": "temperature",
        "top_p": "topP",
        "top_k": "topK",
        "presence_penalty": "presencePenalty",
        "frequency_penalty": "frequencyPenalty",
        "seed": "seed",
    }
    for openai_key, gemini_key in simple_map.items():
        if openai_key in body and body[openai_key] is not None:
            generation[gemini_key] = body[openai_key]

    max_tokens = body.get("max_completion_tokens", body.get("max_tokens"))
    if max_tokens is not None:
        generation["maxOutputTokens"] = max_tokens

    stop = body.get("stop")
    if isinstance(stop, str) and stop:
        generation["stopSequences"] = [stop]
    elif isinstance(stop, list) and stop:
        generation["stopSequences"] = [str(item) for item in stop if str(item)]

    if generation:
        request["generationConfig"] = generation
    return request


def _finish_reason_to_openai(reason: Any) -> str:
    text = str(reason or "").upper()
    if text == "MAX_TOKENS":
        return "length"
    if text in {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
    }:
        return "content_filter"
    return "stop"


def gemini_to_openai_response(
    gemini_body: Mapping[str, Any], requested_model: str, now_epoch: float
) -> tuple[dict[str, Any], str]:
    """Gemini generateContent 응답을 OpenAI Chat Completions 응답으로 바꾼다."""
    candidates = gemini_body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        feedback = gemini_body.get("promptFeedback")
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            raise ValueError(f"Gemini blocked the prompt: {feedback['blockReason']}")
        raise ValueError("Gemini response did not contain any candidates")

    first = candidates[0] if isinstance(candidates[0], dict) else {}
    content = first.get("content") if isinstance(first.get("content"), dict) else {}
    parts = content.get("parts") if isinstance(content.get("parts"), list) else []
    text_pieces: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("thought") is True:
            continue
        if "text" in part:
            text_pieces.append(str(part.get("text") or ""))

    usage = gemini_body.get("usageMetadata")
    usage = usage if isinstance(usage, dict) else {}
    prompt_tokens = int(usage.get("promptTokenCount") or 0)
    candidates_tokens = int(usage.get("candidatesTokenCount") or 0)
    thoughts_tokens = int(usage.get("thoughtsTokenCount") or 0)
    completion_tokens = candidates_tokens + thoughts_tokens
    total_tokens = int(usage.get("totalTokenCount") or (prompt_tokens + completion_tokens))

    actual_model = str(gemini_body.get("modelVersion") or requested_model)
    response = {
        "id": "chatcmpl-" + uuid.uuid4().hex[:24],
        "object": "chat.completion",
        "created": int(now_epoch),
        "model": actual_model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "".join(text_pieces)},
                "finish_reason": _finish_reason_to_openai(first.get("finishReason")),
                "logprobs": None,
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        },
    }
    return response, actual_model


def openai_error(
    message: str, err_type: str = "invalid_request_error", code: Any = None, **extra: Any
) -> dict[str, Any]:
    error: dict[str, Any] = {"message": message, "type": err_type}
    if code is not None:
        error["code"] = code
    error.update(extra)
    return {"error": error}


def _extract_upstream_error_message(body_text: str) -> str:
    try:
        parsed = json.loads(body_text) if body_text else None
    except (ValueError, TypeError):
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str) and message:
                return message
        if isinstance(error, str) and error:
            return error
        message = parsed.get("message")
        if isinstance(message, str) and message:
            return message
    return ""


# ---------------------------------------------------------------------------
# 라우터 본체
# ---------------------------------------------------------------------------


@dataclass
class UpstreamResult:
    status: int
    headers: dict[str, str]
    body_text: str
    network_error: str = ""


@dataclass
class RouteResponse:
    status: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)


class GeminiFreeRouter:
    def __init__(
        self,
        config: Config,
        clock: Callable[[], float] = time.time,
        state: RouterState | None = None,
        opener: Callable[..., Any] | None = None,
    ):
        if not config.bearer_token:
            raise ValueError("bearer_token must not be empty")
        self.config = config
        self.clock = clock
        self.state = state or RouterState(config.state_path, clock)
        self._opener = opener or urllib.request.urlopen
        self.chain = [normalize_gemini_model(model) for model in config.models_chain]
        self.openrouter_enabled = bool(config.openrouter_api_key) or bool(
            config.cf_gateway_base_url and config.openrouter_byok
        )

    # ---- URL 조합 ---------------------------------------------------------

    @property
    def gateway_mode(self) -> str:
        return "cf" if self.config.cf_gateway_base_url else "direct"

    def gemini_url(self, model: str) -> str:
        quoted = urllib.parse.quote(model, safe="")
        version = self.config.gemini_api_version.strip("/")
        if self.config.cf_gateway_base_url:
            base = self.config.cf_gateway_base_url.rstrip("/")
            return f"{base}/google-ai-studio/{version}/models/{quoted}:generateContent"
        base = self.config.gemini_api_base.rstrip("/")
        return f"{base}/{version}/models/{quoted}:generateContent"

    def openrouter_url(self) -> str:
        if self.config.cf_gateway_base_url:
            base = self.config.cf_gateway_base_url.rstrip("/")
            return f"{base}/openrouter/chat/completions"
        base = self.config.openrouter_api_base.rstrip("/")
        return f"{base}/chat/completions"

    # ---- 시크릿 가리기 -----------------------------------------------------

    def _secret_values(self) -> list[str]:
        candidates = (
            self.config.bearer_token,
            self.config.gemini_api_key,
            self.config.openrouter_api_key,
            self.config.cf_aig_token,
        )
        return [value for value in candidates if value and len(value) >= 4]

    def redact(self, text: str) -> str:
        result = text
        for secret in self._secret_values():
            result = result.replace(secret, "[redacted]")
        return result

    # ---- 업스트림 호출 -----------------------------------------------------

    def _http_post(
        self, url: str, headers: Mapping[str, str], payload: Mapping[str, Any]
    ) -> UpstreamResult:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
        try:
            with self._opener(request, timeout=self.config.upstream_timeout) as response:
                raw = response.read().decode("utf-8", "replace")
                resp_headers = {k.lower(): v for k, v in response.headers.items()}
                return UpstreamResult(int(response.status), resp_headers, raw)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8", "replace")
            except Exception:  # pragma: no cover - 방어
                raw = ""
            resp_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
            return UpstreamResult(int(exc.code), resp_headers, raw)
        except Exception as exc:  # 네트워크 오류·타임아웃
            return UpstreamResult(0, {}, "", f"{type(exc).__name__}: {exc}")

    def _gateway_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.config.cf_gateway_base_url:
            if self.config.cf_aig_token:
                headers["cf-aig-authorization"] = f"Bearer {self.config.cf_aig_token}"
            if self.config.cf_cache_ttl:
                headers["cf-aig-cache-ttl"] = str(self.config.cf_cache_ttl)
        return headers

    def _call_gemini(self, model: str, gemini_request: Mapping[str, Any]) -> UpstreamResult:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self.config.gemini_api_key:
            headers["x-goog-api-key"] = self.config.gemini_api_key
        headers.update(self._gateway_headers())
        return self._http_post(self.gemini_url(model), headers, gemini_request)

    def _call_openrouter(self, payload: Mapping[str, Any]) -> UpstreamResult:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self.config.openrouter_api_key:
            headers["Authorization"] = f"Bearer {self.config.openrouter_api_key}"
        headers.update(self._gateway_headers())
        return self._http_post(self.openrouter_url(), headers, payload)

    # ---- 응답 헤더 ---------------------------------------------------------

    def _route_headers(
        self,
        provider: str | None = None,
        model: str | None = None,
        fallbacks: int = 0,
        upstream_model: str | None = None,
        cache_status: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "X-Router-Gateway": self.gateway_mode,
            "X-Router-Fallbacks": str(max(0, int(fallbacks))),
        }
        if provider:
            headers["X-Router-Provider"] = provider
        if model:
            headers["X-Router-Model"] = model
        if upstream_model:
            headers["X-Upstream-Model"] = upstream_model
        if cache_status and str(cache_status).strip():
            headers["X-Router-Cache"] = str(cache_status).strip()
        return headers

    def _upstream_error_response(
        self,
        status: int,
        err_type: str,
        upstream: UpstreamResult,
        provider: str,
        model: str,
        fallbacks: int,
    ) -> RouteResponse:
        upstream_message = self.redact(_extract_upstream_error_message(upstream.body_text))
        message = upstream_message or f"upstream returned HTTP {status}"
        return RouteResponse(
            status=status,
            body=openai_error(
                message,
                err_type,
                status,
                upstream_status=status,
                provider=provider,
                model=model,
            ),
            headers=self._route_headers(provider=provider, model=model, fallbacks=fallbacks),
        )

    # ---- 채팅 라우팅 -------------------------------------------------------

    def handle_chat(self, body: Any) -> RouteResponse:
        if not isinstance(body, dict):
            return RouteResponse(400, openai_error("request body must be a JSON object"))
        if body.get("stream") is True:
            return RouteResponse(
                400,
                openai_error("stream=true is not supported by this router; send stream=false"),
                headers=self._route_headers(),
            )
        tools = body.get("tools")
        functions = body.get("functions")
        if (isinstance(tools, list) and tools) or (isinstance(functions, list) and functions):
            return RouteResponse(
                400,
                openai_error("tools/function calling are not supported by this router"),
                headers=self._route_headers(),
            )
        try:
            gemini_request = openai_to_gemini_request(body)
        except ValueError as exc:
            return RouteResponse(
                400,
                openai_error(str(exc)),
                headers=self._route_headers(),
            )

        requested = str(body.get("model") or "auto").strip()
        if requested in ("auto", "gemini-free", "free"):
            candidates: list[tuple[str, str]] = [
                (GEMINI_PROVIDER, model) for model in self.chain
            ]
        elif requested == OPENROUTER_FALLBACK_MODEL or requested.startswith("openrouter/"):
            if not self.openrouter_enabled:
                return RouteResponse(
                    400,
                    openai_error(
                        "openrouter/free is not enabled; set OPENROUTER_API_KEY or "
                        "OPENROUTER_BYOK=1 with CF_AI_GATEWAY_BASE_URL",
                        "invalid_request_error",
                        400,
                    ),
                    headers=self._route_headers(),
                )
            candidates = [(OPENROUTER_PROVIDER, OPENROUTER_FALLBACK_MODEL)]
        else:
            try:
                explicit = normalize_gemini_model(requested)
            except ValueError as exc:
                return RouteResponse(400, openai_error(str(exc)))
            if explicit not in self.chain:
                return RouteResponse(
                    400,
                    openai_error("model is not in MODELS_CHAIN", "invalid_request_error", 400),
                    headers=self._route_headers(),
                )
            candidates = [(GEMINI_PROVIDER, explicit)]
            for model in self.chain:
                if model != explicit:
                    candidates.append((GEMINI_PROVIDER, model))

        if (
            self.openrouter_enabled
            and not any(provider == OPENROUTER_PROVIDER for provider, _ in candidates)
        ):
            candidates.append((OPENROUTER_PROVIDER, OPENROUTER_FALLBACK_MODEL))

        if not candidates:
            return RouteResponse(
                503,
                openai_error(
                    "no models are configured; set MODELS_CHAIN or OPENROUTER_API_KEY",
                    "configuration_error",
                    503,
                ),
                headers=self._route_headers(),
            )

        fallbacks = 0
        failures: list[dict[str, Any]] = []
        last_failure: dict[str, Any] | None = None
        last_provider: str | None = None
        last_model: str | None = None

        for provider, model in candidates:
            now = self.clock()
            if provider == GEMINI_PROVIDER:
                if not self.config.gemini_api_key and not self.config.cf_gateway_base_url:
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 0,
                        "reason": "GEMINI_API_KEY is not configured",
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue

                quarantine = self.state.provider_snapshot(GEMINI_PROVIDER, now)
                if quarantine["quarantined"]:
                    last_failure = {
                        "provider": provider,
                        "model": model,
                        "status": 402,
                        "reason": "provider quarantined",
                    }
                    continue

                cooldown = self.state.cooldown_snapshot(model, now)
                if cooldown["active"]:
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 429,
                        "reason": "cooldown active",
                        "cooldown_remaining_seconds": cooldown["remaining_seconds"],
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue

                last_provider, last_model = provider, model
                upstream = self._call_gemini(model, gemini_request)

                if upstream.status == 0:
                    self.state.record(model, "network_error", None)
                    logger.warning("gemini model %s network error: %s", model, upstream.network_error)
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 0,
                        "reason": "network error",
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue

                if upstream.status == 200:
                    try:
                        parsed = json.loads(upstream.body_text)
                        if not isinstance(parsed, dict):
                            raise ValueError("upstream body is not a JSON object")
                        openai_body, actual_model = gemini_to_openai_response(
                            parsed, model, self.clock()
                        )
                    except (ValueError, TypeError, json.JSONDecodeError) as exc:
                        self.state.record(model, "upstream_error", 200)
                        logger.warning("gemini model %s returned an invalid 200 body: %s", model, exc)
                        failure = {
                            "provider": provider,
                            "model": model,
                            "status": 200,
                            "reason": "invalid upstream response",
                        }
                        failures.append(failure)
                        last_failure = failure
                        fallbacks += 1
                        continue
                    self.state.record(model, "success", 200)
                    return RouteResponse(
                        status=200,
                        body=openai_body,
                        headers=self._route_headers(
                            provider=provider,
                            model=model,
                            fallbacks=fallbacks,
                            upstream_model=actual_model,
                            cache_status=upstream.headers.get("cf-aig-cache-status"),
                        ),
                    )

                if upstream.status == 429:
                    decision = classify_429(
                        upstream.body_text, upstream.headers, now, DEFAULT_MINUTE_COOLDOWN_SECONDS
                    )
                    self.state.set_cooldown(
                        model, decision.until, decision.kind, decision.reason
                    )
                    self.state.record(
                        model,
                        "rate_limit_day" if decision.kind == "day" else "rate_limit_minute",
                        429,
                    )
                    logger.warning(
                        "gemini model %s rate limited (%s, %ss): %s",
                        model,
                        decision.kind,
                        int(math.ceil(decision.seconds)),
                        decision.reason,
                    )
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 429,
                        "reason": decision.reason,
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue

                if upstream.status == 402:
                    until = self.state.quarantine_provider(
                        GEMINI_PROVIDER,
                        self.config.quarantine_seconds,
                        "HTTP 402 payment required (Prepay credits depleted?)",
                    )
                    self.state.record(model, "payment_required", 402)
                    logger.warning(
                        "PROVIDER QUARANTINED: provider=%s returned HTTP 402 (prepay credits depleted?); "
                        "isolating it for %ss until %s and falling back",
                        GEMINI_PROVIDER,
                        int(self.config.quarantine_seconds),
                        _iso_utc(until),
                    )
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 402,
                        "reason": "payment required; provider quarantined",
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue

                if upstream.status == 400:
                    self.state.record(model, "client_error", 400)
                    return self._upstream_error_response(
                        400, "invalid_request_error", upstream, provider, model, fallbacks
                    )

                if upstream.status in (401, 403):
                    self.state.record(model, "auth_error", upstream.status)
                    err_type = (
                        "authentication_error" if upstream.status == 401 else "permission_error"
                    )
                    return self._upstream_error_response(
                        upstream.status, err_type, upstream, provider, model, fallbacks
                    )

                if upstream.status == 404:
                    self.state.record(model, "not_found", 404)
                    detail = self.redact(_extract_upstream_error_message(upstream.body_text))
                    logger.warning(
                        "gemini model %s not found (HTTP 404); trying next candidate: %s",
                        model,
                        detail or "(no message)",
                    )
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 404,
                        "reason": "model not found",
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue

                self.state.record(model, "upstream_error", upstream.status)
                logger.warning("gemini model %s returned HTTP %s; trying next candidate", model, upstream.status)
                failure = {
                    "provider": provider,
                    "model": model,
                    "status": upstream.status,
                    "reason": "upstream error",
                }
                failures.append(failure)
                last_failure = failure
                fallbacks += 1
                continue

            # ---- OpenRouter free fallback ----
            if not self.openrouter_enabled:
                continue
            quarantine = self.state.provider_snapshot(OPENROUTER_PROVIDER, now)
            if quarantine["quarantined"]:
                last_failure = {
                    "provider": provider,
                    "model": model,
                    "status": 402,
                    "reason": "provider quarantined",
                }
                continue
            cooldown = self.state.cooldown_snapshot(model, now)
            if cooldown["active"]:
                failure = {
                    "provider": provider,
                    "model": model,
                    "status": 429,
                    "reason": "cooldown active",
                    "cooldown_remaining_seconds": cooldown["remaining_seconds"],
                }
                failures.append(failure)
                last_failure = failure
                fallbacks += 1
                continue

            last_provider, last_model = provider, model
            payload = dict(body)
            payload["model"] = OPENROUTER_FALLBACK_MODEL
            payload["stream"] = False
            upstream = self._call_openrouter(payload)

            if upstream.status == 0:
                self.state.record(model, "network_error", None)
                logger.warning("openrouter network error: %s", upstream.network_error)
                failure = {
                    "provider": provider,
                    "model": model,
                    "status": 0,
                    "reason": "network error",
                }
                failures.append(failure)
                last_failure = failure
                fallbacks += 1
                continue

            if upstream.status == 200:
                try:
                    parsed = json.loads(upstream.body_text)
                    if not isinstance(parsed, dict):
                        raise ValueError("upstream body is not a JSON object")
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self.state.record(model, "upstream_error", 200)
                    logger.warning("openrouter returned an invalid 200 body: %s", exc)
                    failure = {
                        "provider": provider,
                        "model": model,
                        "status": 200,
                        "reason": "invalid upstream response",
                    }
                    failures.append(failure)
                    last_failure = failure
                    fallbacks += 1
                    continue
                actual_model = str(parsed.get("model") or OPENROUTER_FALLBACK_MODEL)
                self.state.record(model, "success", 200)
                return RouteResponse(
                    status=200,
                    body=parsed,
                    headers=self._route_headers(
                        provider=provider,
                        model=model,
                        fallbacks=fallbacks,
                        upstream_model=actual_model,
                        cache_status=upstream.headers.get("cf-aig-cache-status"),
                    ),
                )

            if upstream.status == 429:
                retry_after = extract_retry_delay(upstream.body_text, upstream.headers)
                wait = max(1.0, float(retry_after) if retry_after is not None else DEFAULT_MINUTE_COOLDOWN_SECONDS)
                reason = f"openrouter/free rate limited; wait {wait:g}s"
                self.state.set_cooldown(model, now + wait, "minute", reason)
                self.state.record(model, "rate_limit_minute", 429)
                logger.warning("openrouter/free rate limited; cooling down %ss", int(math.ceil(wait)))
                failure = {
                    "provider": provider,
                    "model": model,
                    "status": 429,
                    "reason": reason,
                }
                failures.append(failure)
                last_failure = failure
                fallbacks += 1
                continue

            if upstream.status == 402:
                until = self.state.quarantine_provider(
                    OPENROUTER_PROVIDER,
                    self.config.quarantine_seconds,
                    "HTTP 402 payment required",
                )
                self.state.record(model, "payment_required", 402)
                logger.warning(
                    "PROVIDER QUARANTINED: provider=%s returned HTTP 402; isolated until %s",
                    OPENROUTER_PROVIDER,
                    _iso_utc(until),
                )
                failure = {
                    "provider": provider,
                    "model": model,
                    "status": 402,
                    "reason": "payment required; provider quarantined",
                }
                failures.append(failure)
                last_failure = failure
                fallbacks += 1
                continue

            if upstream.status == 400:
                self.state.record(model, "client_error", 400)
                return self._upstream_error_response(
                    400, "invalid_request_error", upstream, provider, model, fallbacks
                )

            if upstream.status in (401, 403):
                self.state.record(model, "auth_error", upstream.status)
                err_type = "authentication_error" if upstream.status == 401 else "permission_error"
                return self._upstream_error_response(
                    upstream.status, err_type, upstream, provider, model, fallbacks
                )

            if upstream.status == 404:
                self.state.record(model, "not_found", 404)
                failure = {
                    "provider": provider,
                    "model": model,
                    "status": 404,
                    "reason": "not found",
                }
                failures.append(failure)
                last_failure = failure
                fallbacks += 1
                continue

            self.state.record(model, "upstream_error", upstream.status)
            logger.warning("openrouter returned HTTP %s", upstream.status)
            failure = {
                "provider": provider,
                "model": model,
                "status": upstream.status,
                "reason": "upstream error",
            }
            failures.append(failure)
            last_failure = failure
            fallbacks += 1
            continue

        # 모든 후보 실패/스킵
        headers = self._route_headers(
            provider=last_provider or (last_failure or {}).get("provider"),
            model=last_model or (last_failure or {}).get("model"),
            fallbacks=fallbacks,
        )
        remaining: list[float] = []
        now = self.clock()
        for provider, model in candidates:
            if provider == GEMINI_PROVIDER:
                quarantine = self.state.provider_snapshot(GEMINI_PROVIDER, now)
                if quarantine["quarantined"]:
                    remaining.append(float(quarantine["remaining_seconds"]))
                cooldown = self.state.cooldown_snapshot(model, now)
                if cooldown["active"]:
                    remaining.append(float(cooldown["remaining_seconds"]))
            elif self.openrouter_enabled:
                quarantine = self.state.provider_snapshot(OPENROUTER_PROVIDER, now)
                if quarantine["quarantined"]:
                    remaining.append(float(quarantine["remaining_seconds"]))
                cooldown = self.state.cooldown_snapshot(model, now)
                if cooldown["active"]:
                    remaining.append(float(cooldown["remaining_seconds"]))

        statuses = [int(item.get("status") or 0) for item in failures]
        any_429 = any(status == 429 for status in statuses)
        any_cooldown_active = any(
            self.state.cooldown_snapshot(model, now)["active"]
            for provider, model in candidates
            if provider == GEMINI_PROVIDER or self.openrouter_enabled
        )
        any_quarantined = any(
            self.state.provider_snapshot(provider, now)["quarantined"]
            for provider, _ in candidates
            if provider == GEMINI_PROVIDER or self.openrouter_enabled
        )

        if any_429 or any_cooldown_active:
            retry_after = max(1, int(math.ceil(min(remaining)))) if remaining else None
            if retry_after is not None:
                headers["Retry-After"] = str(retry_after)
            message = "all configured models are cooling down or rate limited"
            if any_quarantined:
                message = "upstream providers are quarantined or rate limited"
            return RouteResponse(
                429,
                openai_error(
                    message,
                    "rate_limit_error",
                    429,
                    attempts=failures,
                    retry_after_seconds=retry_after,
                ),
                headers=headers,
            )

        if any(status == 402 for status in statuses) or any_quarantined:
            retry_after = max(1, int(math.ceil(min(remaining)))) if remaining else None
            if retry_after is not None:
                headers["Retry-After"] = str(retry_after)
            message = (
                "upstream provider is quarantined after HTTP 402; add credits or configure "
                "the openrouter/free fallback"
            )
            return RouteResponse(
                503,
                openai_error(
                    message,
                    "upstream_unavailable",
                    503,
                    attempts=failures,
                    retry_after_seconds=retry_after,
                ),
                headers=headers,
            )

        if statuses and all(status == 404 for status in statuses):
            return RouteResponse(
                404,
                openai_error("no configured model was found upstream", "invalid_request_error", 404),
                headers=headers,
            )

        last_status = statuses[-1] if statuses else 0
        return RouteResponse(
            502,
            openai_error(
                "all upstream attempts failed",
                "upstream_error",
                502,
                upstream_status=last_status,
                attempts=failures,
            ),
            headers=headers,
        )

    # ---- 상태 스냅샷 -------------------------------------------------------

    def _model_status(self, provider: str, model: str, now: float) -> dict[str, Any]:
        cooldown = self.state.cooldown_snapshot(model, now)
        quarantine = self.state.provider_snapshot(provider, now)
        return {
            "id": model,
            "provider": provider,
            "available": not cooldown["active"] and not quarantine["quarantined"],
            "cooldown": cooldown,
            "provider_quarantined": quarantine["quarantined"],
            "counters": self.state.counters_snapshot(model),
            "last_status": self.state.last_status(model),
        }

    def models_snapshot(self) -> dict[str, Any]:
        now = self.clock()
        data: list[dict[str, Any]] = [
            {
                "id": "auto",
                "object": "model",
                "owned_by": SERVICE_NAME,
                "router": {"alias": True, "chain": list(self.chain)},
            },
            {
                "id": "gemini-free",
                "object": "model",
                "owned_by": SERVICE_NAME,
                "router": {"alias": True, "chain": list(self.chain)},
            },
        ]
        for model in self.chain:
            status = self._model_status(GEMINI_PROVIDER, model, now)
            data.append(
                {
                    "id": model,
                    "object": "model",
                    "owned_by": "google",
                    "router": {
                        "provider": GEMINI_PROVIDER,
                        "available": status["available"],
                        "cooldown_active": status["cooldown"]["active"],
                        "cooldown_kind": status["cooldown"]["kind"],
                        "cooldown_remaining_seconds": status["cooldown"]["remaining_seconds"],
                        "quarantined": status["provider_quarantined"],
                    },
                }
            )
        if self.openrouter_enabled:
            status = self._model_status(OPENROUTER_PROVIDER, OPENROUTER_FALLBACK_MODEL, now)
            data.append(
                {
                    "id": OPENROUTER_FALLBACK_MODEL,
                    "object": "model",
                    "owned_by": "openrouter",
                    "router": {
                        "provider": OPENROUTER_PROVIDER,
                        "available": status["available"],
                        "cooldown_active": status["cooldown"]["active"],
                        "cooldown_kind": status["cooldown"]["kind"],
                        "cooldown_remaining_seconds": status["cooldown"]["remaining_seconds"],
                        "quarantined": status["provider_quarantined"],
                    },
                }
            )
        return {
            "object": "list",
            "data": data,
            "router": {
                "gateway": self.gateway_mode,
                "chain": list(self.chain),
                "openrouter_fallback": self.openrouter_enabled,
            },
        }

    def status_snapshot(self) -> dict[str, Any]:
        now = self.clock()
        models: dict[str, Any] = {}
        for model in self.chain:
            models[model] = self._model_status(GEMINI_PROVIDER, model, now)
        if self.openrouter_enabled:
            models[OPENROUTER_FALLBACK_MODEL] = self._model_status(
                OPENROUTER_PROVIDER, OPENROUTER_FALLBACK_MODEL, now
            )
        return {
            "service": SERVICE_NAME,
            "version": ROUTER_VERSION,
            "time": _iso_utc(now),
            "pacific_timezone": PACIFIC_TZ_NAME,
            "next_pacific_midnight": _iso_utc(next_pacific_midnight_epoch(now)),
            "gateway": {
                "mode": self.gateway_mode,
                "cache_ttl_seconds": self.config.cf_cache_ttl,
            },
            "chain": list(self.chain),
            "openrouter_fallback": {
                "enabled": self.openrouter_enabled,
                "model": OPENROUTER_FALLBACK_MODEL,
            },
            "auth": {
                "gemini_api_key_set": bool(self.config.gemini_api_key),
                "openrouter_api_key_set": bool(self.config.openrouter_api_key),
                "cf_aig_token_set": bool(self.config.cf_aig_token),
                "openrouter_byok": self.config.openrouter_byok,
            },
            "providers": {
                GEMINI_PROVIDER: self.state.provider_snapshot(GEMINI_PROVIDER, now),
                OPENROUTER_PROVIDER: self.state.provider_snapshot(OPENROUTER_PROVIDER, now),
            },
            "models": models,
        }

    def llms_txt(self) -> str:
        chain_lines = "\n".join(f"- {model}" for model in self.chain) or "- (none configured)"
        fallback_line = (
            f"- {OPENROUTER_FALLBACK_MODEL} (final fallback)"
            if self.openrouter_enabled
            else "- (disabled)"
        )
        return f"""# {SERVICE_NAME}

OpenAI-compatible free-tier Gemini router with precise 429 cooldowns (Pacific-midnight RPD reset) and an optional {OPENROUTER_FALLBACK_MODEL} final fallback.

## Endpoints
- GET /health (no auth): liveness probe, returns 200.
- GET /llms.txt (no auth): this guide (text/plain; charset=utf-8).
- POST /v1/chat/completions (auth): OpenAI-compatible chat completions. model="auto" or "gemini-free" walks the chain; an explicit Gemini model id must be in MODELS_CHAIN (otherwise 400).
- GET /v1/models (auth): chain models with current cooldown state.
- GET /status (auth): model-by-model cooldown, reset basis, counters, gateway mode. Secret values are never returned.

## Auth
Send `Authorization: Bearer $ROUTER_BEARER_TOKEN` on /v1/* and /status. /health and /llms.txt need no auth.

## Example
```bash
curl -sS http://127.0.0.1:8080/v1/chat/completions \\
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{{"model":"auto","messages":[{{"role":"user","content":"Hello"}}]}}'
```

## Configured chain (MODELS_CHAIN)
{chain_lines}

## Final fallback
{fallback_line}

## Response headers
- X-Router-Provider: gemini | openrouter
- X-Router-Model: chain model that produced the response
- X-Router-Fallbacks: number of skipped/failed upstream candidates before this response
- X-Router-Gateway: cf | direct
- X-Router-Cache: cf-aig-cache-status from Cloudflare AI Gateway (HIT | MISS) when present
- X-Upstream-Model: model reported by the upstream response (useful for openrouter/free)

## Behavior notes
- 429 with PerDay/RPD quota -> cooldown until the next {PACIFIC_TZ_NAME} midnight.
- 429 with PerMinute/RPM/TPM quota -> cooldown for retryDelay seconds (default 60).
- 402 payment required -> provider quarantined, next fallback tried immediately.
- 400/401/403 -> returned immediately without retry or fallback. 404 -> next model.
- Non-streaming text chat only; stream=true and tools are rejected with 400.
"""


# ---------------------------------------------------------------------------
# HTTP 서버
# ---------------------------------------------------------------------------


class RouterRequestHandler(BaseHTTPRequestHandler):
    server_version = f"{SERVICE_NAME}/{ROUTER_VERSION}"

    @property
    def router(self) -> GeminiFreeRouter:
        return self.server.router  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003 - stdlib signature
        logger.info("%s %s", self.address_string(), fmt % args)

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization")
        if not header:
            return False
        parts = header.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return False
        provided = parts[1].strip().encode("utf-8")
        expected = self.router.config.bearer_token.encode("utf-8")
        return hmac.compare_digest(provided, expected)

    def _send_bytes(
        self, status: int, data: bytes, content_type: str, headers: Mapping[str, str] | None
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if headers:
                for key, value in headers.items():
                    clean_key = str(key).replace("\r", "").replace("\n", "")
                    clean_value = str(value).replace("\r", "").replace("\n", "")
                    self.send_header(clean_key, clean_value)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(
        self, status: int, payload: Mapping[str, Any], headers: Mapping[str, str] | None = None
    ) -> None:
        rendered = self.router.redact(json.dumps(payload, ensure_ascii=False))
        self._send_bytes(
            status,
            rendered.encode("utf-8"),
            "application/json; charset=utf-8",
            headers,
        )

    def _send_text(self, status: int, text: str, content_type: str) -> None:
        self._send_bytes(status, self.router.redact(text).encode("utf-8"), content_type, None)

    def _unauthorized(self) -> None:
        self._send_json(
            401,
            openai_error("unauthorized: missing or invalid bearer token", "authentication_error", 401),
            {"WWW-Authenticate": 'Bearer realm="gemini-free-router"'},
        )

    def do_GET(self) -> None:  # noqa: N802 - stdlib signature
        path = urllib.parse.urlsplit(self.path).path
        if path == "/health":
            self._send_json(
                200,
                {"status": "ok", "service": SERVICE_NAME, "version": ROUTER_VERSION},
            )
            return
        if path == "/llms.txt":
            self._send_text(200, self.router.llms_txt(), "text/plain; charset=utf-8")
            return
        if path in ("/status", "/v1/models"):
            if not self._authorized():
                self._unauthorized()
                return
            if path == "/status":
                self._send_json(200, self.router.status_snapshot())
            else:
                self._send_json(200, self.router.models_snapshot())
            return
        self._send_json(404, openai_error("not found", "invalid_request_error", 404))

    def do_POST(self) -> None:  # noqa: N802 - stdlib signature
        path = urllib.parse.urlsplit(self.path).path
        if path != "/v1/chat/completions":
            if path in ("/health", "/llms.txt", "/status", "/v1/models"):
                self._send_json(
                    405,
                    openai_error("method not allowed", "invalid_request_error", 405),
                    {"Allow": "GET"},
                )
            else:
                self._send_json(404, openai_error("not found", "invalid_request_error", 404))
            return
        if not self._authorized():
            self._unauthorized()
            return

        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            length = -1
        if length < 0:
            self._send_json(
                400, openai_error("Content-Length header is required", "invalid_request_error", 400)
            )
            return
        if length > self.router.config.max_body_bytes:
            self._send_json(
                413,
                openai_error("request body is too large", "invalid_request_error", 413),
            )
            return
        if length == 0:
            self._send_json(
                400, openai_error("request body is empty", "invalid_request_error", 400)
            )
            return
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(
                400, openai_error("request body must be valid JSON", "invalid_request_error", 400)
            )
            return

        try:
            result = self.router.handle_chat(body)
        except Exception as exc:  # pragma: no cover - 방어적 처리
            logger.error("unhandled router error: %s", type(exc).__name__)
            self._send_json(
                500, openai_error("internal router error", "server_error", 500)
            )
            return
        self._send_json(result.status, result.body, result.headers)


class RouterHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], router: GeminiFreeRouter):
        self.router = router
        super().__init__(address, RouterRequestHandler)


def create_server(router: GeminiFreeRouter, host: str, port: int) -> RouterHTTPServer:
    return RouterHTTPServer((host, port), router)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gemini free-tier OpenAI-compatible router")
    parser.add_argument("--host", default=os.environ.get("ROUTER_HOST", "127.0.0.1"))
    try:
        default_port = int(os.environ.get("ROUTER_PORT", "8080"))
    except ValueError:
        print("config error: ROUTER_PORT must be an integer", file=sys.stderr)
        return 2
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument(
        "--log-level", default=os.environ.get("ROUTER_LOG_LEVEL", "INFO").upper()
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    try:
        config = Config.from_env()
        router = GeminiFreeRouter(config)
    except ValueError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    try:
        server = create_server(router, args.host, args.port)
    except OSError as exc:
        print(f"server error: {exc}", file=sys.stderr)
        return 1

    logger.info(
        "%s %s listening on http://%s:%s (gateway=%s, chain=%s, openrouter_fallback=%s)",
        SERVICE_NAME,
        ROUTER_VERSION,
        args.host,
        args.port,
        router.gateway_mode,
        ",".join(router.chain) or "(none)",
        router.openrouter_enabled,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("shutting down")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
