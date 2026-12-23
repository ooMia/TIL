#!/usr/bin/env python3
"""router.py 단위·통합 테스트 (표준 라이브러리 unittest만 사용).

실제 TCP mock 업스트림 서버와 라우터 HTTP 서버를 띄워 검증한다.

실행:
  python3 test_router.py -v
  python3 -m unittest -v test_router
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import router  # noqa: E402

ROUTER_TOKEN = "router-secret-token-0123456789"
GEMINI_KEY = "test-gemini-key-abcdef1234567890"
OPENROUTER_KEY = "test-openrouter-key-abcdef1234567890"
CF_TOKEN = "test-cf-aig-token-abcdef1234567890"

FIXED_NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc).timestamp()  # 04:00 PST
NEXT_PACIFIC_MIDNIGHT = datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc).timestamp()


class FakeClock:
    def __init__(self, now: float = FIXED_NOW):
        self.now = float(now)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


# ---------------------------------------------------------------------------
# mock 업스트림 서버
# ---------------------------------------------------------------------------


class MockUpstream:
    """실제 TCP로 요청을 받아 기록하고 responder 결과를 돌려주는 HTTP 서버."""

    def __init__(self):
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        self.responder = lambda req: (200, {}, gemini_ok())
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # 테스트 출력 조용히
                pass

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = raw.decode("utf-8", "replace")
                record = {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                    "raw": raw,
                }
                with owner.lock:
                    owner.requests.append(record)
                    responder = owner.responder
                status, headers, payload = responder(record)
                if isinstance(payload, (bytes, bytearray)):
                    data = bytes(payload)
                else:
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                for key, value in (headers or {}).items():
                    self.send_header(key, str(value))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except BrokenPipeError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.05), daemon=True
        )
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def request_list(self, needle: str = "") -> list[dict]:
        with self.lock:
            items = list(self.requests)
        if not needle:
            return items
        return [item for item in items if needle in item["path"]]


def gemini_ok(text: str = "hello", model: str = "model-a") -> dict:
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": text}]},
                "finishReason": "STOP",
                "index": 0,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 10,
            "candidatesTokenCount": 5,
            "totalTokenCount": 15,
        },
        "modelVersion": model,
    }


def gemini_429_minute(retry_delay: str | None = "7.5s", quota: bool = True) -> dict:
    details: list[dict] = []
    if quota:
        details.append(
            {
                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                "violations": [
                    {
                        "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                        "quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier",
                        "quotaValue": "15",
                    }
                ],
            }
        )
    if retry_delay is not None:
        details.append(
            {
                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                "retryDelay": retry_delay,
            }
        )
    return {
        "error": {
            "code": 429,
            "message": "Resource has been exhausted (e.g. check quota).",
            "status": "RESOURCE_EXHAUSTED",
            "details": details,
        }
    }


def gemini_429_day() -> dict:
    return {
        "error": {
            "code": 429,
            "message": "Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 500",
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {
                            "quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                            "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                            "quotaDimensions": {"location": "global", "model": "model-a"},
                            "quotaValue": "500",
                        }
                    ],
                },
                {
                    "@type": "type.googleapis.com/google.rpc.Help",
                    "links": [
                        {
                            "description": "Learn more about Gemini API quotas",
                            "url": "https://ai.google.dev/gemini-api/docs/rate-limits",
                        }
                    ],
                },
            ],
        }
    }


def gemini_402() -> dict:
    return {
        "error": {
            "code": 402,
            "message": "Your prepayment credits are depleted. Add credits to continue.",
            "status": "FAILED_PRECONDITION",
        }
    }


def gemini_404() -> dict:
    return {
        "error": {
            "code": 404,
            "message": "models/model-a is not found for API version v1beta",
            "status": "NOT_FOUND",
        }
    }


def openrouter_ok(content: str = "from openrouter", model: str = "vendor/actual-free-model:free") -> dict:
    return {
        "id": "gen-test-1",
        "object": "chat.completion",
        "created": int(FIXED_NOW),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
    }


def model_from_gemini_path(path: str) -> str:
    tail = path.split("/models/", 1)[1]
    return urllib.parse.unquote(tail.split(":", 1)[0])


# ---------------------------------------------------------------------------
# 테스트 베이스
# ---------------------------------------------------------------------------


class RouterTestCase(unittest.TestCase):
    def setUp(self):
        self.upstream = MockUpstream()
        self.addCleanup(self.upstream.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = FakeClock()
        self.state_path = os.path.join(self.tmp.name, "state.json")

    def make_config(self, **overrides) -> router.Config:
        defaults = dict(
            bearer_token=ROUTER_TOKEN,
            gemini_api_key=GEMINI_KEY,
            openrouter_api_key="",
            models_chain=["model-a", "model-b"],
            gemini_api_base=self.upstream.base_url,
            openrouter_api_base=self.upstream.base_url + "/api/v1",
            state_path=self.state_path,
            quarantine_seconds=300.0,
            upstream_timeout=5.0,
        )
        defaults.update(overrides)
        return router.Config(**defaults)

    def start_router(self, config: router.Config | None = None, clock=None):
        if config is None:
            config = self.make_config()
        clock = clock or self.clock
        core = router.GeminiFreeRouter(config, clock=clock)
        server = router.create_server(core, "127.0.0.1", 0)
        thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return core, f"http://127.0.0.1:{server.server_address[1]}"

    def responder(
        self,
        gemini_handler=None,
        openrouter_handler=None,
    ):
        def handle(record: dict):
            path = record["path"]
            if "generateContent" in path:
                model = model_from_gemini_path(path)
                if gemini_handler:
                    return gemini_handler(model, record)
                return 200, {}, gemini_ok(f"answer from {model}", model)
            if path.endswith("/chat/completions"):
                if openrouter_handler:
                    return openrouter_handler(record)
                return 200, {}, openrouter_ok()
            return 404, {}, {"error": {"message": f"unexpected mock path: {path}"}}

        return handle

    def http_json(
        self,
        url: str,
        method: str = "GET",
        body=None,
        token: str | None = ROUTER_TOKEN,
        raw_auth: str | None = None,
    ):
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if raw_auth is not None:
            headers["Authorization"] = raw_auth
        elif token is not None:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                raw = response.read().decode("utf-8")
                return response.status, response.headers, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            return exc.code, exc.headers, raw

    def chat(self, base_url: str, payload: dict, **kwargs):
        status, headers, raw = self.http_json(
            base_url + "/v1/chat/completions", method="POST", body=payload, **kwargs
        )
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = raw
        return status, headers, parsed

    def chat_body(self, model: str = "auto", content: str = "안녕") -> dict:
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are a concise assistant."},
                {"role": "user", "content": content},
            ],
        }


# ---------------------------------------------------------------------------
# 1. 인증·헬스·llms.txt
# ---------------------------------------------------------------------------


class AuthAndMetaTests(RouterTestCase):
    def test_health_and_llms_are_public_and_protected_endpoints_require_bearer(self):
        _, base = self.start_router()

        status, headers, raw = self.http_json(base + "/health", token=None)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["status"], "ok")

        status, headers, raw = self.http_json(base + "/llms.txt", token=None)
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("text/plain; charset=utf-8"))
        self.assertIn("POST /v1/chat/completions", raw)
        self.assertIn("X-Router-Gateway", raw)
        self.assertIn("Authorization: Bearer $ROUTER_BEARER_TOKEN", raw)
        for secret in (ROUTER_TOKEN, GEMINI_KEY, OPENROUTER_KEY, CF_TOKEN):
            self.assertNotIn(secret, raw)

        for method, path, body in (
            ("GET", "/status", None),
            ("GET", "/v1/models", None),
            ("POST", "/v1/chat/completions", self.chat_body()),
        ):
            for kwargs in (
                {"token": None},
                {"token": "wrong-token"},
                {"raw_auth": f"Basic {ROUTER_TOKEN}"},
                {"raw_auth": "Bearer"},
                {"raw_auth": f"Bearer {ROUTER_TOKEN}-extra"},
            ):
                with self.subTest(method=method, path=path, kwargs=kwargs):
                    status, headers, raw = self.http_json(
                        base + path, method=method, body=body, **kwargs
                    )
                    self.assertEqual(status, 401)
                    self.assertIn("Bearer", headers.get("WWW-Authenticate", ""))
                    self.assertEqual(json.loads(raw)["error"]["type"], "authentication_error")

        status, _, raw = self.http_json(base + "/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["service"], "gemini-free-router")

    def test_unknown_paths_and_methods(self):
        _, base = self.start_router()
        status, _, _ = self.http_json(base + "/nope")
        self.assertEqual(status, 404)
        status, headers, _ = self.http_json(base + "/health", method="POST", body={})
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("Allow"), "GET")
        status, _, _ = self.http_json(base + "/v1/chat/completions", method="GET")
        self.assertEqual(status, 404)

    def test_malformed_and_unsupported_requests(self):
        _, base = self.start_router()
        status, _, body = self.chat(base, {"model": "auto", "messages": []})
        self.assertEqual(status, 400)
        self.assertIn("messages", body["error"]["message"])

        status, _, body = self.chat(base, {"model": "auto", "messages": [{"role": "user", "content": "hi"}], "stream": True})
        self.assertEqual(status, 400)
        self.assertIn("stream=true", body["error"]["message"])

        status, _, body = self.chat(
            base,
            {
                "model": "auto",
                "messages": [{"role": "user", "content": "hi"}],
                "tools": [{"type": "function", "function": {"name": "x"}}],
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("tools", body["error"]["message"])

        status, _, body = self.chat(base, self.chat_body(model="../bad"))
        self.assertEqual(status, 400)

        status, _, body = self.chat(base, self.chat_body(model="openrouter/free"))
        self.assertEqual(status, 400)
        self.assertIn("openrouter/free is not enabled", body["error"]["message"])

        # JSON 오류 (직접 POST)
        request = urllib.request.Request(
            base + "/v1/chat/completions",
            data=b"{not-json",
            headers={"Authorization": f"Bearer {ROUTER_TOKEN}", "Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        self.assertEqual(self.upstream.request_list(), [])


# ---------------------------------------------------------------------------
# 2. 정상 응답 + 헤더 + 변환
# ---------------------------------------------------------------------------


class SuccessTests(RouterTestCase):
    def test_chat_success_headers_and_openai_gemini_translation(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (200, {}, gemini_ok("안녕하세요", "model-a"))
        )
        _, base = self.start_router()

        payload = self.chat_body()
        payload["temperature"] = 0.2
        payload["max_tokens"] = 64
        payload["stop"] = ["END"]
        status, headers, body = self.chat(base, payload)

        self.assertEqual(status, 200)
        self.assertEqual(body["object"], "chat.completion")
        self.assertEqual(body["model"], "model-a")
        self.assertEqual(body["choices"][0]["message"], {"role": "assistant", "content": "안녕하세요"})
        self.assertEqual(body["choices"][0]["finish_reason"], "stop")
        self.assertEqual(
            body["usage"], {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        )
        self.assertEqual(headers.get("X-Router-Provider"), "gemini")
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
        self.assertEqual(headers.get("X-Router-Gateway"), "direct")
        self.assertEqual(headers.get("X-Upstream-Model"), "model-a")

        requests = self.upstream.request_list()
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["path"], "/v1beta/models/model-a:generateContent")
        self.assertEqual(requests[0]["headers"].get("x-goog-api-key"), GEMINI_KEY)
        sent = requests[0]["body"]
        self.assertNotIn("model", sent)
        self.assertEqual(sent["systemInstruction"]["parts"][0]["text"], "You are a concise assistant.")
        self.assertEqual(sent["contents"], [{"role": "user", "parts": [{"text": "안녕"}]}])
        self.assertEqual(sent["generationConfig"]["temperature"], 0.2)
        self.assertEqual(sent["generationConfig"]["maxOutputTokens"], 64)
        self.assertEqual(sent["generationConfig"]["stopSequences"], ["END"])

    def test_explicit_model_calls_that_model_first(self):
        _, base = self.start_router()
        status, headers, body = self.chat(base, self.chat_body(model="model-b"))
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
        self.assertEqual(self.upstream.request_list()[0]["path"], "/v1beta/models/model-b:generateContent")

    def test_models_endpoint_lists_alias_chain_and_availability(self):
        core, base = self.start_router()
        status, _, raw = self.http_json(base + "/v1/models")
        self.assertEqual(status, 200)
        parsed = json.loads(raw)
        ids = [item["id"] for item in parsed["data"]]
        self.assertEqual(ids, ["auto", "gemini-free", "model-a", "model-b"])
        self.assertEqual(parsed["router"]["gateway"], "direct")
        self.assertFalse(parsed["router"]["openrouter_fallback"])
        for item in parsed["data"][2:]:
            self.assertTrue(item["router"]["available"])
            self.assertFalse(item["router"]["cooldown_active"])

        # 쿨다운을 만든 뒤 /v1/models 에 반영되는지 확인
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (429, {}, gemini_429_minute("12s"))
        )
        self.chat(base, self.chat_body())
        status, _, raw = self.http_json(base + "/v1/models")
        parsed = json.loads(raw)
        model_a = next(item for item in parsed["data"] if item["id"] == "model-a")
        self.assertFalse(model_a["router"]["available"])
        self.assertTrue(model_a["router"]["cooldown_active"])
        self.assertIn(model_a["router"]["cooldown_remaining_seconds"], (11, 12))
        self.assertEqual(model_a["router"]["cooldown_kind"], "minute")
        self.assertEqual(core.gateway_mode, "direct")


# ---------------------------------------------------------------------------
# 3. 429 PerMinute / PerDay
# ---------------------------------------------------------------------------


class RateLimitTests(RouterTestCase):
    def test_429_per_minute_uses_retry_delay_then_falls_back_and_recovers(self):
        calls = {"model-a": 0}

        def gemini_handler(model, rec):
            if model == "model-a":
                calls["model-a"] += 1
                if calls["model-a"] == 1:
                    return 429, {}, gemini_429_minute("7.5s")
                return 200, {}, gemini_ok("recovered", "model-a")
            return 200, {}, gemini_ok("fallback-b", "model-b")

        self.upstream.responder = self.responder(gemini_handler=gemini_handler)
        _, base = self.start_router()

        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(body["model"], "model-b")
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        self.assertEqual(headers.get("X-Upstream-Model"), "model-b")
        self.assertEqual(
            [rec["path"] for rec in self.upstream.request_list()],
            [
                "/v1beta/models/model-a:generateContent",
                "/v1beta/models/model-b:generateContent",
            ],
        )

        status, _, raw = self.http_json(base + "/status")
        status_body = json.loads(raw)
        model_a = status_body["models"]["model-a"]
        self.assertTrue(model_a["cooldown"]["active"])
        self.assertEqual(model_a["cooldown"]["kind"], "minute")
        self.assertEqual(model_a["cooldown"]["remaining_seconds"], 8)  # ceil(7.5)
        self.assertEqual(model_a["cooldown"]["until"], router._iso_utc(FIXED_NOW + 7.5))
        self.assertEqual(model_a["counters"]["rate_limit_minute"], 1)
        self.assertEqual(model_a["last_status"], 429)
        self.assertEqual(status_body["models"]["model-b"]["counters"]["success"], 1)

        # 즉시 재요청: model-a 는 쿨다운으로 건너뛰고 추가 호출되지 않는다.
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        self.assertEqual(len(self.upstream.request_list()), 3)

        # retryDelay 경과 후에는 model-a 가 다시 호출되어 성공한다.
        self.clock.advance(8)
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
        self.assertEqual(body["choices"][0]["message"]["content"], "recovered")
        self.assertEqual(len(self.upstream.request_list()), 4)

    def test_429_per_minute_without_retry_delay_defaults_to_60_seconds(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (
                (429, {}, gemini_429_minute(None)) if model == "model-a" else (200, {}, gemini_ok("b", "model-b"))
            )
        )
        _, base = self.start_router()
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")

        _, _, raw = self.http_json(base + "/status")
        cooldown = json.loads(raw)["models"]["model-a"]["cooldown"]
        self.assertEqual(cooldown["kind"], "minute")
        self.assertEqual(cooldown["remaining_seconds"], 60)
        self.assertEqual(cooldown["until"], router._iso_utc(FIXED_NOW + 60))

    def test_429_per_day_cools_until_pacific_midnight_and_resets_after_it(self):
        calls = {"model-a": 0}

        def gemini_handler(model, rec):
            if model == "model-a":
                calls["model-a"] += 1
                if calls["model-a"] == 1:
                    return 429, {}, gemini_429_day()
                return 200, {}, gemini_ok("next day", "model-a")
            return 200, {}, gemini_ok("b", "model-b")

        self.upstream.responder = self.responder(gemini_handler=gemini_handler)
        _, base = self.start_router()

        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")

        _, _, raw = self.http_json(base + "/status")
        status_body = json.loads(raw)
        cooldown = status_body["models"]["model-a"]["cooldown"]
        self.assertTrue(cooldown["active"])
        self.assertEqual(cooldown["kind"], "day")
        self.assertEqual(cooldown["until"], "2026-12-23T08:00:00Z")
        self.assertEqual(cooldown["remaining_seconds"], 20 * 3600)
        self.assertIn("America/Los_Angeles midnight", cooldown["reset_basis"])
        self.assertEqual(status_body["models"]["model-a"]["counters"]["rate_limit_day"], 1)
        self.assertEqual(status_body["next_pacific_midnight"], "2026-12-23T08:00:00Z")

        # 자정 직전에는 여전히 건너뛴다.
        self.clock.now = NEXT_PACIFIC_MIDNIGHT - 1
        status, headers, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(calls["model-a"], 1)

        # 태평양 자정이 지나면 model-a 를 다시 시도한다.
        self.clock.now = NEXT_PACIFIC_MIDNIGHT + 1
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
        self.assertEqual(calls["model-a"], 2)
        self.assertEqual(body["choices"][0]["message"]["content"], "next day")

    def test_pacific_midnight_handles_dst_for_zoneinfo_and_fallback(self):
        cases = [
            # (UTC 시각, 다음 태평양 자정 UTC)
            ("2026-12-22T12:00:00+00:00", "2026-12-23T08:00:00Z"),  # PST (UTC-8)
            ("2026-07-01T12:00:00+00:00", "2026-07-02T07:00:00Z"),  # PDT (UTC-7)
            ("2026-03-08T09:00:00+00:00", "2026-03-09T07:00:00Z"),  # DST 시작일(23시간일)
            ("2026-11-01T08:00:00+00:00", "2026-11-02T08:00:00Z"),  # DST 종료일(25시간일)
        ]
        for iso, expected_iso in cases:
            with self.subTest(iso=iso):
                epoch = datetime.fromisoformat(iso).timestamp()
                self.assertEqual(router._iso_utc(router.next_pacific_midnight_epoch(epoch)), expected_iso)
                self.assertEqual(
                    router._iso_utc(router._next_pacific_midnight_fallback(epoch)), expected_iso
                )
                decision = router.classify_429(
                    json.dumps(gemini_429_day()), {}, epoch
                )
                self.assertEqual(decision.kind, "day")
                self.assertEqual(router._iso_utc(decision.until), expected_iso)

        # DST 시작일에는 자정까지 남은 시간이 24시간이 아니라 22시간(09:00 UTC 기준)이다.
        spring_epoch = datetime.fromisoformat("2026-03-08T09:00:00+00:00").timestamp()
        self.assertEqual(
            router.classify_429(json.dumps(gemini_429_day()), {}, spring_epoch).seconds,
            22 * 3600,
        )

    def test_429_keyword_variants_parse_retry_delay(self):
        # PerMinute quotaId + RetryInfo.retryDelay "1m30s"
        decision = router.classify_429(
            json.dumps(gemini_429_minute("1m30s")), {}, FIXED_NOW
        )
        self.assertEqual((decision.kind, decision.seconds), ("minute", 90.0))

        # RetryInfo 없이 메시지의 "Please retry in 2.5s"
        body = {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "message": "Please retry in 2.5s.",
                "details": [],
            }
        }
        decision = router.classify_429(json.dumps(body), {}, FIXED_NOW)
        self.assertEqual((decision.kind, decision.seconds), ("minute", 2.5))

        # HTTP Retry-After 헤더
        decision = router.classify_429(
            json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}),
            {"retry-after": "12"},
            FIXED_NOW,
        )
        self.assertEqual((decision.kind, decision.seconds), ("minute", 12.0))

        # TPM (PerMinute) 키워드만 있는 본문 -> 기본 60초
        decision = router.classify_429(
            "quotaId: GenerateContentInputTokensPerModelPerMinute-FreeTier", {}, FIXED_NOW
        )
        self.assertEqual((decision.kind, decision.seconds), ("minute", 60.0))

        # 분류 단서가 없는 429 -> 기본 60초
        decision = router.classify_429("RESOURCE_EXHAUSTED", {}, FIXED_NOW)
        self.assertEqual((decision.kind, decision.seconds), ("minute", 60.0))

        # PerDay 와 RetryInfo 가 함께 있어도 PerDay(태평양 자정)가 우선한다.
        mixed = gemini_429_minute("34s")
        mixed["error"]["details"][0]["violations"][0]["quotaId"] = (
            "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
        )
        decision = router.classify_429(json.dumps(mixed), {}, FIXED_NOW)
        self.assertEqual(decision.kind, "day")
        self.assertEqual(router._iso_utc(decision.until), "2026-12-23T08:00:00Z")

        # 오류 코드 quota_exceeded (공식 문서: 일일 할당) -> day
        body = {"error": {"code": "quota_exceeded", "message": "daily quota exceeded"}}
        self.assertEqual(router.classify_429(json.dumps(body), {}, FIXED_NOW).kind, "day")

        # duration 파서
        self.assertEqual(router.parse_duration_seconds("34.074824224s"), 34.074824224)
        self.assertEqual(router.parse_duration_seconds("500ms"), 0.5)
        self.assertEqual(router.parse_duration_seconds("1m30s"), 90.0)
        self.assertEqual(router.parse_duration_seconds("12"), 12.0)
        self.assertIsNone(router.parse_duration_seconds("soon"))

    def test_all_models_cooling_down_returns_429_with_retry_after(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (429, {}, gemini_429_minute("5s"))
        )
        config = self.make_config(models_chain=["model-a"])
        _, base = self.start_router(config)

        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 429)
        self.assertEqual(headers.get("Retry-After"), "5")
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        self.assertEqual(body["error"]["type"], "rate_limit_error")
        self.assertEqual(len(self.upstream.request_list()), 1)

        # 쿨다운 중 재요청: 업스트림 호출 없이 429 + Retry-After
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 429)
        self.assertEqual(headers.get("Retry-After"), "5")
        self.assertEqual(len(self.upstream.request_list()), 1)

        self.clock.advance(6)
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 429)
        self.assertEqual(len(self.upstream.request_list()), 2)


# ---------------------------------------------------------------------------
# 4. 상태 영속화
# ---------------------------------------------------------------------------


class StatePersistenceTests(RouterTestCase):
    def test_cooldown_survives_restart_from_state_json(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (
                (429, {}, gemini_429_day())
                if model == "model-a"
                else (200, {}, gemini_ok("b", "model-b"))
            )
        )
        config = self.make_config()
        _, base1 = self.start_router(config)
        status, headers, _ = self.chat(base1, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")

        self.assertTrue(os.path.exists(self.state_path))
        with open(self.state_path, "r", encoding="utf-8") as handle:
            state_text = handle.read()
        state = json.loads(state_text)
        self.assertEqual(state["models"]["model-a"]["cooldown_kind"], "day")
        self.assertEqual(state["models"]["model-a"]["cooldown_until"], NEXT_PACIFIC_MIDNIGHT)
        for secret in (ROUTER_TOKEN, GEMINI_KEY, OPENROUTER_KEY, CF_TOKEN):
            self.assertNotIn(secret, state_text)

        # 새 Router 인스턴스(재시작)가 같은 state.json 을 읽어 쿨다운을 유지한다.
        _, base2 = self.start_router(config, clock=FakeClock(FIXED_NOW + 60))
        status, headers, _ = self.chat(base2, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        # model-a 에 대한 업스트림 호출은 최초 1회뿐이다.
        model_a_requests = [
            rec for rec in self.upstream.request_list() if rec["path"].endswith("model-a:generateContent")
        ]
        self.assertEqual(len(model_a_requests), 1)

        status, _, raw = self.http_json(base2 + "/status", token=ROUTER_TOKEN)
        cooldown = json.loads(raw)["models"]["model-a"]["cooldown"]
        self.assertTrue(cooldown["active"])
        self.assertEqual(cooldown["kind"], "day")
        self.assertEqual(cooldown["remaining_seconds"], 20 * 3600 - 60)

    def test_corrupt_state_file_does_not_prevent_startup(self):
        with open(self.state_path, "w", encoding="utf-8") as handle:
            handle.write("{not valid json")
        _, base = self.start_router()
        status, headers, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        # 다음 상태 저장이 손상된 파일을 정상 JSON 으로 덮어쓴다.
        with open(self.state_path, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["version"], 1)


# ---------------------------------------------------------------------------
# 5. 402 격리 + OpenRouter 폴백 / OpenRouter 429
# ---------------------------------------------------------------------------


class PaymentAndOpenRouterTests(RouterTestCase):
    def test_402_quarantines_gemini_and_immediately_uses_openrouter_free_fallback(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (402, {}, gemini_402()),
            openrouter_handler=lambda rec: (200, {}, openrouter_ok()),
        )
        config = self.make_config(openrouter_api_key=OPENROUTER_KEY)
        core, base = self.start_router(config)

        with self.assertLogs("gemini-free-router", level="WARNING") as logs:
            status, headers, body = self.chat(base, self.chat_body())
        log_text = "\n".join(logs.output)
        self.assertIn("PROVIDER QUARANTINED", log_text)
        self.assertIn("402", log_text)
        self.assertIn("gemini", log_text)
        for secret in (ROUTER_TOKEN, GEMINI_KEY, OPENROUTER_KEY):
            self.assertNotIn(secret, log_text)

        self.assertEqual(status, 200)
        self.assertEqual(body["model"], "vendor/actual-free-model:free")
        self.assertEqual(body["choices"][0]["message"]["content"], "from openrouter")
        self.assertEqual(headers.get("X-Router-Provider"), "openrouter")
        self.assertEqual(headers.get("X-Router-Model"), "openrouter/free")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        self.assertEqual(headers.get("X-Upstream-Model"), "vendor/actual-free-model:free")
        self.assertEqual(headers.get("X-Router-Gateway"), "direct")

        gemini_requests = [rec for rec in self.upstream.request_list() if "generateContent" in rec["path"]]
        openrouter_requests = [
            rec for rec in self.upstream.request_list() if rec["path"].endswith("/chat/completions")
        ]
        # 402 를 받은 model-a 만 호출되고, 같은 프로바이더의 model-b 는 바로 건너뛴다.
        self.assertEqual(len(gemini_requests), 1)
        self.assertIn("model-a:generateContent", gemini_requests[0]["path"])
        self.assertEqual(len(openrouter_requests), 1)
        self.assertEqual(openrouter_requests[0]["path"], "/api/v1/chat/completions")
        self.assertEqual(
            openrouter_requests[0]["headers"].get("authorization"), f"Bearer {OPENROUTER_KEY}"
        )
        self.assertEqual(openrouter_requests[0]["body"]["model"], "openrouter/free")
        self.assertFalse(openrouter_requests[0]["body"]["stream"])

        status, _, raw = self.http_json(base + "/status")
        status_body = json.loads(raw)
        self.assertTrue(status_body["providers"]["gemini"]["quarantined"])
        self.assertEqual(status_body["providers"]["gemini"]["remaining_seconds"], 300)
        self.assertIn("402", status_body["providers"]["gemini"]["reason"])
        self.assertFalse(status_body["models"]["model-a"]["available"])
        self.assertTrue(status_body["models"]["model-a"]["provider_quarantined"])
        self.assertEqual(status_body["models"]["model-a"]["counters"]["payment_required"], 1)
        self.assertTrue(status_body["openrouter_fallback"]["enabled"])

        # 두 번째 요청은 Gemini 호출 0회 추가, OpenRouter 만 호출
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Provider"), "openrouter")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
        self.assertEqual(len(self.upstream.request_list("generateContent")), 1)
        self.assertEqual(len(self.upstream.request_list("/chat/completions")), 2)

        # 격리 시간이 지나면 Gemini 를 다시 한 번 시도하고, 여전히 402 면 재격리한다.
        self.clock.advance(301)
        status, headers, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Provider"), "openrouter")
        self.assertEqual(len(self.upstream.request_list("generateContent")), 2)
        self.assertEqual(
            core.state.provider_snapshot("gemini", self.clock())["remaining_seconds"], 300
        )

    def test_402_without_openrouter_returns_503_with_retry_after(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (402, {}, gemini_402())
        )
        config = self.make_config(models_chain=["model-a"])
        _, base = self.start_router(config)
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 503)
        self.assertEqual(body["error"]["type"], "upstream_unavailable")
        self.assertEqual(headers.get("Retry-After"), "300")
        self.assertIn("402", body["error"]["message"])

    def test_openrouter_429_after_gemini_402_returns_429_with_retry_after(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (402, {}, gemini_402()),
            openrouter_handler=lambda rec: (
                429,
                {"Retry-After": "30"},
                {"error": {"message": "Rate limit exceeded", "code": 429}},
            ),
        )
        config = self.make_config(models_chain=["model-a"], openrouter_api_key=OPENROUTER_KEY)
        _, base = self.start_router(config)

        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 429)
        self.assertEqual(headers.get("Retry-After"), "30")
        self.assertEqual(headers.get("X-Router-Provider"), "openrouter")
        self.assertEqual(headers.get("X-Router-Model"), "openrouter/free")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "2")
        self.assertEqual(body["error"]["type"], "rate_limit_error")

        _, _, raw = self.http_json(base + "/status")
        status_body = json.loads(raw)
        cooldown = status_body["models"]["openrouter/free"]["cooldown"]
        self.assertTrue(cooldown["active"])
        self.assertEqual(cooldown["kind"], "minute")
        self.assertEqual(cooldown["remaining_seconds"], 30)
        self.assertEqual(status_body["models"]["openrouter/free"]["counters"]["rate_limit_minute"], 1)
        self.assertTrue(status_body["providers"]["gemini"]["quarantined"])

        # 쿨다운 중에는 양쪽 모두 호출 없이 429
        status, headers, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 429)
        self.assertEqual(headers.get("Retry-After"), "30")
        self.assertEqual(len(self.upstream.request_list("generateContent")), 1)
        self.assertEqual(len(self.upstream.request_list("/chat/completions")), 1)


# ---------------------------------------------------------------------------
# 6. 400 / 401 / 403 / 404 처리
# ---------------------------------------------------------------------------


class ClientAndModelErrorTests(RouterTestCase):
    def test_400_returns_immediately_without_fallback_and_redacts_secrets(self):
        def gemini_handler(model, rec):
            key = rec["headers"].get("x-goog-api-key", "")
            return (
                400,
                {},
                {
                    "error": {
                        "code": 400,
                        "status": "INVALID_ARGUMENT",
                        "message": f"invalid argument: bad field (echo {key})",
                    }
                },
            )

        self.upstream.responder = self.responder(gemini_handler=gemini_handler)
        config = self.make_config(openrouter_api_key=OPENROUTER_KEY)
        _, base = self.start_router(config)

        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["type"], "invalid_request_error")
        self.assertEqual(body["error"]["upstream_status"], 400)
        self.assertIn("invalid argument: bad field", body["error"]["message"])
        self.assertNotIn(GEMINI_KEY, json.dumps(body))
        self.assertIn("[redacted]", body["error"]["message"])
        self.assertEqual(headers.get("X-Router-Provider"), "gemini")
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
        # 재시도·다음 모델·OpenRouter 폴백이 전혀 없다.
        self.assertEqual(len(self.upstream.request_list()), 1)

        _, _, raw = self.http_json(base + "/status")
        status_body = json.loads(raw)
        self.assertEqual(status_body["models"]["model-a"]["counters"]["client_error"], 1)

    def test_401_and_403_return_immediately_without_retry_or_fallback(self):
        for code, err_type in ((401, "authentication_error"), (403, "permission_error")):
            with self.subTest(code=code):
                self.upstream.requests.clear()
                self.upstream.responder = self.responder(
                    gemini_handler=lambda model, rec, code=code: (
                        code,
                        {},
                        {"error": {"code": code, "message": f"upstream {code}"}},
                    )
                )
                config = self.make_config(openrouter_api_key=OPENROUTER_KEY)
                _, base = self.start_router(config)
                status, headers, body = self.chat(base, self.chat_body())
                self.assertEqual(status, code)
                self.assertEqual(body["error"]["type"], err_type)
                self.assertEqual(headers.get("X-Router-Fallbacks"), "0")
                self.assertEqual(len(self.upstream.request_list()), 1)

    def test_404_skips_to_next_model(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (
                (404, {}, gemini_404())
                if model == "model-a"
                else (200, {}, gemini_ok("b", "model-b"))
            )
        )
        _, base = self.start_router()
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(body["model"], "model-b")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        self.assertEqual(len(self.upstream.request_list()), 2)

        _, _, raw = self.http_json(base + "/status")
        self.assertEqual(json.loads(raw)["models"]["model-a"]["counters"]["not_found"], 1)

    def test_explicit_model_outside_chain_is_rejected_without_upstream_call(self):
        _, base = self.start_router()
        status, headers, body = self.chat(base, self.chat_body(model="model-c"))
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["message"], "model is not in MODELS_CHAIN")
        self.assertEqual(self.upstream.request_list(), [])
        self.assertEqual(headers.get("X-Router-Fallbacks"), "0")

        # 체인 안 모델은 그대로 호출한다.
        status, headers, body = self.chat(base, self.chat_body(model="model-b"))
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(
            [rec["path"] for rec in self.upstream.request_list()],
            ["/v1beta/models/model-b:generateContent"],
        )

    def test_all_network_errors_return_502_not_404(self):
        config = self.make_config(
            models_chain=["model-a", "model-b"],
            gemini_api_base="http://127.0.0.1:1",
            openrouter_api_key="",
        )
        _, base = self.start_router(config)
        status, _, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 502)
        self.assertEqual(body["error"]["message"], "all upstream attempts failed")

    def test_429_on_explicit_model_falls_back_to_other_chain_models(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (
                (429, {}, gemini_429_minute("3s"))
                if model == "model-b"
                else (200, {}, gemini_ok("a", "model-a"))
            )
        )
        _, base = self.start_router()
        status, headers, _ = self.chat(base, self.chat_body(model="model-b"))
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-a")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "1")
        self.assertEqual(
            [rec["path"] for rec in self.upstream.request_list()],
            [
                "/v1beta/models/model-b:generateContent",
                "/v1beta/models/model-a:generateContent",
            ],
        )

    def test_5xx_and_network_errors_fall_back_without_infinite_retry(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (
                (503, {}, {"error": {"code": 503, "message": "overloaded"}})
                if model == "model-a"
                else (200, {}, gemini_ok("b", "model-b"))
            )
        )
        _, base = self.start_router()
        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Model"), "model-b")
        self.assertEqual(len(self.upstream.request_list()), 2)

        # 연결 불가 주소(포트 폐쇄) -> 네트워크 오류 후 다음 모델로 폴백
        self.upstream.requests.clear()
        dead_base = "http://127.0.0.1:1"
        config = self.make_config(
            models_chain=["model-a", "model-b"],
            gemini_api_base=dead_base,
            openrouter_api_key=OPENROUTER_KEY,
            openrouter_api_base=self.upstream.base_url + "/api/v1",
        )
        _, base_url = self.start_router(config)
        status, headers, body = self.chat(base_url, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Provider"), "openrouter")
        self.assertEqual(headers.get("X-Router-Fallbacks"), "2")
        self.assertEqual(len(self.upstream.request_list("/chat/completions")), 1)


# ---------------------------------------------------------------------------
# 7. Cloudflare AI Gateway 경유
# ---------------------------------------------------------------------------


class CloudflareGatewayTests(RouterTestCase):
    def test_cf_gateway_url_join_headers_and_byok(self):
        self.upstream.responder = self.responder()
        cf_base = self.upstream.base_url + "/gw"
        config = self.make_config(
            gemini_api_key="",
            openrouter_api_key="",
            openrouter_byok=True,
            cf_gateway_base_url=cf_base,
            cf_aig_token=CF_TOKEN,
            cf_cache_ttl=300,
            models_chain=["model-a"],
        )
        core, base = self.start_router(config)

        status, headers, body = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Gateway"), "cf")
        self.assertEqual(headers.get("X-Router-Provider"), "gemini")
        self.assertEqual(headers.get("X-Router-Model"), "model-a")

        gemini_requests = self.upstream.request_list("generateContent")
        self.assertEqual(len(gemini_requests), 1)
        self.assertEqual(
            gemini_requests[0]["path"],
            "/gw/google-ai-studio/v1beta/models/model-a:generateContent",
        )
        self.assertEqual(gemini_requests[0]["headers"].get("cf-aig-authorization"), f"Bearer {CF_TOKEN}")
        self.assertEqual(gemini_requests[0]["headers"].get("cf-aig-cache-ttl"), "300")
        self.assertNotIn("x-goog-api-key", gemini_requests[0]["headers"])

        # OpenRouter 최종 폴백도 같은 Gateway base 아래 /openrouter 로 경유한다.
        status, headers, body = self.chat(base, self.chat_body(model="openrouter/free"))
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Router-Provider"), "openrouter")
        self.assertEqual(headers.get("X-Router-Gateway"), "cf")
        self.assertEqual(headers.get("X-Upstream-Model"), "vendor/actual-free-model:free")
        openrouter_requests = self.upstream.request_list("/chat/completions")
        self.assertEqual(len(openrouter_requests), 1)
        self.assertEqual(openrouter_requests[0]["path"], "/gw/openrouter/chat/completions")
        self.assertEqual(
            openrouter_requests[0]["headers"].get("cf-aig-authorization"), f"Bearer {CF_TOKEN}"
        )
        self.assertEqual(openrouter_requests[0]["headers"].get("cf-aig-cache-ttl"), "300")
        self.assertNotIn("authorization", openrouter_requests[0]["headers"])

        status, _, raw = self.http_json(base + "/status")
        status_body = json.loads(raw)
        self.assertEqual(status_body["gateway"]["mode"], "cf")
        self.assertEqual(status_body["gateway"]["cache_ttl_seconds"], 300)
        self.assertFalse(status_body["auth"]["gemini_api_key_set"])
        self.assertFalse(status_body["auth"]["openrouter_api_key_set"])
        self.assertTrue(status_body["auth"]["cf_aig_token_set"])
        self.assertTrue(status_body["auth"]["openrouter_byok"])
        self.assertTrue(core.openrouter_enabled)

    def test_cf_gateway_with_provider_keys_passes_provider_key_headers(self):
        cf_base = self.upstream.base_url + "/gw"
        config = self.make_config(
            gemini_api_key=GEMINI_KEY,
            cf_gateway_base_url=cf_base,
            cf_aig_token=CF_TOKEN,
            models_chain=["model-a"],
        )
        _, base = self.start_router(config)
        status, headers, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        req = self.upstream.request_list("generateContent")[0]
        self.assertEqual(req["headers"].get("x-goog-api-key"), GEMINI_KEY)
        self.assertEqual(req["headers"].get("cf-aig-authorization"), f"Bearer {CF_TOKEN}")
        self.assertNotIn("cf-aig-cache-ttl", req["headers"])

    def test_user_agent_header_is_explicit_for_direct_and_gateway_calls(self):
        self.upstream.responder = self.responder()
        config = self.make_config(
            openrouter_api_key=OPENROUTER_KEY,
            cf_gateway_base_url="",
            cf_aig_token="",
            models_chain=["model-a"],
        )
        _, base = self.start_router(config)
        status, _, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        status, _, _ = self.chat(base, self.chat_body(model="openrouter/free"))
        self.assertEqual(status, 200)

        cf_config = self.make_config(
            cf_gateway_base_url=self.upstream.base_url + "/gw",
            cf_aig_token=CF_TOKEN,
            cf_cache_ttl=300,
            models_chain=["model-a"],
        )
        _, cf_base = self.start_router(cf_config)
        status, _, _ = self.chat(cf_base, self.chat_body())
        self.assertEqual(status, 200)

        gemini_requests = self.upstream.request_list("generateContent")
        openrouter_requests = self.upstream.request_list("/chat/completions")
        self.assertEqual(len(gemini_requests), 2)  # 직접 호출 1 + Gateway 경유 1
        self.assertEqual(len(openrouter_requests), 1)
        for record in gemini_requests + openrouter_requests:
            ua = record["headers"].get("user-agent", "")
            self.assertEqual(ua, router.USER_AGENT)
            self.assertEqual(ua, "gemini-free-router/1.0.0")
            self.assertNotIn("python-urllib", ua.lower())

    def test_cf_gateway_omits_authorization_header_when_token_unset(self):
        self.upstream.responder = self.responder()
        config = self.make_config(
            cf_gateway_base_url=self.upstream.base_url + "/gw",
            cf_aig_token="",
            models_chain=["model-a"],
        )
        _, base = self.start_router(config)
        status, _, _ = self.chat(base, self.chat_body())
        self.assertEqual(status, 200)
        req = self.upstream.request_list("generateContent")[0]
        self.assertNotIn("cf-aig-authorization", req["headers"])
        self.assertEqual(req["headers"].get("user-agent"), router.USER_AGENT)

    def test_cf_gateway_cache_status_miss_then_hit_is_exposed(self):
        statuses = iter(["MISS", "HIT"])

        def handler(model, rec):
            return 200, {"cf-aig-cache-status": next(statuses)}, gemini_ok("GW_OK", model)

        self.upstream.responder = self.responder(gemini_handler=handler)
        config = self.make_config(
            cf_gateway_base_url=self.upstream.base_url + "/gw",
            cf_aig_token=CF_TOKEN,
            cf_cache_ttl=300,
            models_chain=["model-a"],
        )
        _, base = self.start_router(config)

        status1, headers1, body1 = self.chat(base, self.chat_body())
        status2, headers2, body2 = self.chat(base, self.chat_body())
        self.assertEqual(status1, 200)
        self.assertEqual(status2, 200)
        self.assertEqual(headers1.get("X-Router-Cache"), "MISS")
        self.assertEqual(headers2.get("X-Router-Cache"), "HIT")
        self.assertEqual(body1["choices"][0]["message"]["content"], "GW_OK")
        self.assertEqual(body2["choices"][0]["message"]["content"], "GW_OK")
        for record in self.upstream.request_list("generateContent"):
            self.assertEqual(record["headers"].get("cf-aig-cache-ttl"), "300")
            self.assertEqual(record["headers"].get("cf-aig-authorization"), f"Bearer {CF_TOKEN}")

    def test_url_builders_direct_and_cf(self):
        direct = router.GeminiFreeRouter(
            router.Config(
                bearer_token=ROUTER_TOKEN,
                gemini_api_key=GEMINI_KEY,
                models_chain=["gemini-3.5-flash-lite"],
            ),
            clock=self.clock,
        )
        self.assertEqual(
            direct.gemini_url("gemini-3.5-flash-lite"),
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        )
        self.assertEqual(direct.openrouter_url(), "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(direct.gateway_mode, "direct")

        via_cf = router.GeminiFreeRouter(
            router.Config(
                bearer_token=ROUTER_TOKEN,
                models_chain=["gemini-3.5-flash-lite"],
                cf_gateway_base_url="https://gateway.ai.cloudflare.com/v1/account-id/gateway-id/",
            ),
            clock=self.clock,
        )
        self.assertEqual(
            via_cf.gemini_url("gemini-3.5-flash-lite"),
            "https://gateway.ai.cloudflare.com/v1/account-id/gateway-id"
            "/google-ai-studio/v1beta/models/gemini-3.5-flash-lite:generateContent",
        )
        self.assertEqual(
            via_cf.openrouter_url(),
            "https://gateway.ai.cloudflare.com/v1/account-id/gateway-id/openrouter/chat/completions",
        )
        self.assertEqual(via_cf.gateway_mode, "cf")


# ---------------------------------------------------------------------------
# 8. /status 시크릿 비노출·카운터
# ---------------------------------------------------------------------------


class StatusAndSecurityTests(RouterTestCase):
    def test_status_reports_required_fields_without_plaintext_keys(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (
                (429, {}, gemini_429_minute("9s"))
                if model == "model-a"
                else (200, {}, gemini_ok("b", "model-b"))
            )
        )
        config = self.make_config(
            openrouter_api_key=OPENROUTER_KEY,
            cf_gateway_base_url="",
            cf_aig_token="",
        )
        _, base = self.start_router(config)
        self.chat(base, self.chat_body())

        status, _, raw = self.http_json(base + "/status")
        self.assertEqual(status, 200)
        for secret in (ROUTER_TOKEN, GEMINI_KEY, OPENROUTER_KEY, CF_TOKEN):
            self.assertNotIn(secret, raw)
        body = json.loads(raw)
        self.assertEqual(body["service"], "gemini-free-router")
        self.assertIn("version", body)
        self.assertEqual(body["pacific_timezone"], "America/Los_Angeles")
        self.assertEqual(body["next_pacific_midnight"], "2026-12-23T08:00:00Z")
        self.assertEqual(body["gateway"]["mode"], "direct")
        self.assertEqual(body["chain"], ["model-a", "model-b"])
        self.assertTrue(body["openrouter_fallback"]["enabled"])
        self.assertEqual(body["openrouter_fallback"]["model"], "openrouter/free")
        self.assertIn("gemini", body["providers"])
        self.assertIn("openrouter", body["providers"])
        model_a = body["models"]["model-a"]
        self.assertEqual(model_a["provider"], "gemini")
        self.assertEqual(model_a["cooldown"]["remaining_seconds"], 9)
        self.assertEqual(model_a["cooldown"]["kind"], "minute")
        self.assertEqual(model_a["cooldown"]["reset_basis"], "retryDelay / Retry-After")
        self.assertEqual(model_a["counters"]["rate_limit_minute"], 1)
        self.assertEqual(model_a["counters"]["success"], 0)
        self.assertEqual(body["models"]["model-b"]["counters"]["success"], 1)
        self.assertIn("openrouter/free", body["models"])
        self.assertTrue(body["auth"]["gemini_api_key_set"])
        self.assertTrue(body["auth"]["openrouter_api_key_set"])

    def test_state_file_never_contains_secret_values(self):
        self.upstream.responder = self.responder(
            gemini_handler=lambda model, rec: (429, {}, gemini_429_day())
        )
        config = self.make_config(
            openrouter_api_key=OPENROUTER_KEY,
            cf_gateway_base_url=self.upstream.base_url + "/gw",
            cf_aig_token=CF_TOKEN,
        )
        _, base = self.start_router(config)
        self.chat(base, self.chat_body())
        with open(self.state_path, "r", encoding="utf-8") as handle:
            state_text = handle.read()
        for secret in (ROUTER_TOKEN, GEMINI_KEY, OPENROUTER_KEY, CF_TOKEN):
            self.assertNotIn(secret, state_text)
        self.assertIn("model-a", state_text)


# ---------------------------------------------------------------------------
# 9. 설정 파싱
# ---------------------------------------------------------------------------


class ConfigTests(unittest.TestCase):
    def base_env(self):
        return {
            "ROUTER_BEARER_TOKEN": ROUTER_TOKEN,
            "GEMINI_API_KEY": GEMINI_KEY,
        }

    def test_models_chain_parsing(self):
        self.assertEqual(
            router.parse_models_chain("gemini-3.5-flash-lite, gemini-3.1-flash-lite"),
            ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )
        self.assertEqual(
            router.parse_models_chain('["models/gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]'),
            ["gemini-3.5-flash-lite"],
        )
        self.assertEqual(
            router.parse_models_chain('[{"model": "gemini-3.5-flash-lite"}, {"id": "gemini-3.1-flash-lite"}]'),
            ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )
        self.assertEqual(router.parse_models_chain('{"models": ["gemini-3.5-flash-lite"]}'), ["gemini-3.5-flash-lite"])
        with self.assertRaises(ValueError):
            router.parse_models_chain("[bad json")
        with self.assertRaises(ValueError):
            router.normalize_gemini_model("../bad")
        with self.assertRaises(ValueError):
            router.parse_models_chain("bad/model")
        with self.assertRaises(ValueError):
            router.parse_models_chain('[{"model": "gemini-3.5-flash-lite", "provider": "openrouter"}]')

    def test_from_env_validation_and_defaults(self):
        env = self.base_env()
        env["MODELS_CHAIN"] = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
        config = router.Config.from_env(env)
        self.assertEqual(config.gemini_api_base, "https://generativelanguage.googleapis.com")
        self.assertEqual(config.openrouter_api_base, "https://openrouter.ai/api/v1")
        self.assertEqual(config.models_chain, ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
        self.assertEqual(config.cf_gateway_base_url, "")
        self.assertEqual(config.quarantine_seconds, router.DEFAULT_QUARANTINE_SECONDS)

        missing_token = self.base_env()
        missing_token.pop("ROUTER_BEARER_TOKEN")
        with self.assertRaises(ValueError):
            router.Config.from_env(missing_token)

        missing_key = {"ROUTER_BEARER_TOKEN": ROUTER_TOKEN, "MODELS_CHAIN": "gemini-3.5-flash-lite"}
        with self.assertRaises(ValueError):
            router.Config.from_env(missing_key)

        # CF AI Gateway 경유면 GEMINI_API_KEY 없이도( BYOK ) 설정 가능
        cf_env = {
            "ROUTER_BEARER_TOKEN": ROUTER_TOKEN,
            "MODELS_CHAIN": "gemini-3.5-flash-lite",
            "CF_AI_GATEWAY_BASE_URL": "https://gateway.ai.cloudflare.com/v1/acct/gw/",
            "CF_AIG_TOKEN": CF_TOKEN,
            "CF_AIG_CACHE_TTL": "60",
        }
        config = router.Config.from_env(cf_env)
        self.assertEqual(config.cf_gateway_base_url, "https://gateway.ai.cloudflare.com/v1/acct/gw")
        self.assertEqual(config.cf_cache_ttl, 60)
        self.assertEqual(config.gemini_api_key, "")

        only_openrouter = {
            "ROUTER_BEARER_TOKEN": ROUTER_TOKEN,
            "OPENROUTER_API_KEY": OPENROUTER_KEY,
        }
        config = router.Config.from_env(only_openrouter)
        self.assertEqual(config.models_chain, [])
        self.assertEqual(config.openrouter_api_key, OPENROUTER_KEY)

        byok_without_cf = {
            "ROUTER_BEARER_TOKEN": ROUTER_TOKEN,
            "OPENROUTER_BYOK": "1",
            "OPENROUTER_API_KEY": OPENROUTER_KEY,
        }
        with self.assertRaises(ValueError):
            router.Config.from_env(byok_without_cf)

        bad_ttl = dict(cf_env)
        bad_ttl["CF_AIG_CACHE_TTL"] = "soon"
        with self.assertRaises(ValueError):
            router.Config.from_env(bad_ttl)

        for too_small in ("30", "59", "0", "-10"):
            with self.subTest(ttl=too_small):
                small_ttl = dict(cf_env)
                small_ttl["CF_AIG_CACHE_TTL"] = too_small
                with self.assertRaises(ValueError):
                    router.Config.from_env(small_ttl)

    def test_default_model_chain_excludes_retired_gemini_2_5_flash(self):
        config = router.Config.from_env(self.base_env())
        self.assertEqual(config.models_chain, router.DEFAULT_MODELS_CHAIN)
        self.assertEqual(config.models_chain[0], "gemini-3.5-flash-lite")
        self.assertEqual(config.models_chain[1], "gemini-3.1-flash-lite")
        self.assertIn("gemini-3.5-flash", config.models_chain)
        self.assertNotIn("gemini-2.5-flash", config.models_chain)

    def test_cf_aig_token_aliases_and_bearer_prefix(self):
        for name in ("CF_AI_GATEWAY_TOKEN", "CF_AIG_AUTHORIZATION"):
            with self.subTest(name=name):
                env = self.base_env()
                env["MODELS_CHAIN"] = "gemini-3.5-flash-lite"
                env["CF_AI_GATEWAY_BASE_URL"] = "https://gateway.ai.cloudflare.com/v1/<CF_ACCOUNT_ID>/<gateway_id>"
                env[name] = CF_TOKEN
                config = router.Config.from_env(env)
                self.assertEqual(config.cf_aig_token, CF_TOKEN)

        env = self.base_env()
        env["MODELS_CHAIN"] = "gemini-3.5-flash-lite"
        env["CF_AI_GATEWAY_BASE_URL"] = "https://gateway.ai.cloudflare.com/v1/<CF_ACCOUNT_ID>/<gateway_id>"
        env["CF_AIG_TOKEN"] = "primary-token-1234567890"
        env["CF_AIG_AUTHORIZATION"] = f"Bearer {CF_TOKEN}"
        config = router.Config.from_env(env)
        self.assertEqual(config.cf_aig_token, "primary-token-1234567890")

        env.pop("CF_AIG_TOKEN")
        config = router.Config.from_env(env)
        self.assertEqual(config.cf_aig_token, CF_TOKEN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
