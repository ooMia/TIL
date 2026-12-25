#!/usr/bin/env python3
"""test_guardrails.py: ../guardrails.py 의 오프라인 계약 시험.

설계 정본 drafts/track3-batch-guardrails.md §6.2 의 케이스(W·B·D·E·C)와 정책 관계식,
원장·멱등·이월·커서 복구를 가짜 transport 와 주입한 시계로 검증한다.
네트워크·실제 GitHub·외부 발송은 쓰지 않는다.

사용: python3 test_guardrails.py            (종료 코드 0 모두 통과, 1 실패)
      python3 test_guardrails.py -v         (unittest 상세)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import guardrails as g  # noqa: E402

# 2026-12-24 06:00:00Z = 15:00 KST (KST 시간 키 2026-12-24T15, 날짜 키 2026-12-24)
BASE = g.parse_time("2026-12-24T06:00:00Z")


def mk(
    cid: int,
    *,
    issue: int = 7,
    assoc: str = "OWNER",
    app: str = "",
    author: str = "someone",
    body: str = "사람 글",
    at=None,
    action: str = "created",
    repo: str = "o/r",
) -> g.Comment:
    issue_url = f"https://github.com/{repo}/issues/{issue}"
    return g.Comment(
        id=cid,
        issue_number=issue,
        issue_url=issue_url,
        comment_url=f"{issue_url}#issuecomment-{cid}",
        author=author,
        author_association=assoc,
        body=body,
        created_at=g.parse_time(at) if at is not None else BASE,
        action=action,
        app_slug=app,
        repo=repo,
    )


class FakeTransport:
    """가짜 transport. kind=batch 인 호출만 batch_outcomes 큐에서 응답을 꺼낸다.

    즉시 예외·경보(kind=immediate/alert)는 기본 200 을 돌려준다. HTTP 호출 수를 센다.
    """

    def __init__(self, batch_outcomes=None, alert_outcome=None):
        self.calls = []
        self.batch_outcomes = list(batch_outcomes or [])
        self.alert_outcome = alert_outcome or g.Attempt(status=200)

    def __call__(self, text, meta):
        self.calls.append({"text": text, "meta": dict(meta)})
        if meta.get("kind") != "batch":
            return self.alert_outcome
        out = self.batch_outcomes.pop(0) if self.batch_outcomes else g.Attempt(status=200)
        if callable(out):
            out = out()
        return out

    @property
    def batch_calls(self):
        return [c for c in self.calls if c["meta"].get("kind") == "batch"]

    @property
    def other_calls(self):
        return [c for c in self.calls if c["meta"].get("kind") != "batch"]


def make_engine(ledger=None, *, adapter="claude", adapter_app="claude", transport=None, live=False, **kw):
    ledger = ledger if ledger is not None else g.new_ledger(adapter)
    return g.GuardrailEngine(
        ledger, adapter, adapter_app=adapter_app, transport=transport, live=live, **kw
    ), ledger


def ok_batches(ledger):
    return [b for b in ledger["batches"].values() if b.get("outcome") == "ok"]


# ============================================================ P: 정책 상수·판정
class PolicyAndCheckTests(unittest.TestCase):
    def test_p01_policy_constants_and_invariants(self):
        self.assertEqual(g.POLICY_ID, "event-relay-policy-2026-12-24-01")
        self.assertEqual(g.WINDOW_SECONDS, 300)
        self.assertEqual(g.HOURLY_SEND_LIMIT, 12)
        self.assertEqual(g.HOURLY_CALL_LIMIT, 24)
        self.assertEqual(g.DAILY_SEND_LIMIT, 60)
        self.assertEqual(g.IMMEDIATE_HOURLY_LIMIT, 3)
        self.assertEqual(g.IMMEDIATE_DAILY_LIMIT, 10)
        self.assertEqual(g.NO_CURSOR_LOOKBACK_MINUTES, 20)
        self.assertEqual(g.policy_violations(), [])

    def test_p02_check_parity_with_relay_rules(self):
        # 작성자 연관이 허용 목록 밖이면 거름
        self.assertFalse(g.check_comment(mk(1, assoc="NONE"), "claude", "claude")[0])
        # 받는 앱이 쓴 글은 거름
        self.assertFalse(g.check_comment(mk(2, app="claude"), "claude", "claude")[0])
        # 받는 에이전트 자신의 머리글(앞 공백·빈 줄·CRLF·대소문자 허용)
        self.assertFalse(g.check_comment(mk(3, body="\n  AGENT: Claude\r\n본문"), "claude", "claude")[0])
        # 다른 에이전트 글·더 긴 id 는 보낸다
        self.assertTrue(g.check_comment(mk(4, body="agent: codex\n본문"), "claude", "claude")[0])
        self.assertTrue(g.check_comment(mk(5, body="agent: claude-x\n본문"), "claude", "claude")[0])
        # allow 목록은 바꿀 수 있다
        self.assertTrue(g.check_comment(mk(6, assoc="NONE"), "claude", "claude", allow=("NONE",))[0])
        # 앱 slug 가 다르면 그 어댑터에게는 보낸다
        self.assertTrue(g.check_comment(mk(7, app="codex"), "claude", "claude")[0])

    def test_p03_webhook_normalization(self):
        payload = {
            "action": "edited",
            "repository": {"full_name": "o/r"},
            "issue": {"number": 7, "html_url": "https://github.com/o/r/issues/7"},
            "comment": {
                "id": 9000001,
                "html_url": "https://github.com/o/r/issues/7#issuecomment-9000001",
                "user": {"login": "alice"},
                "author_association": "OWNER",
                "body": "고친 글",
                "created_at": "2026-12-24T06:00:00Z",
                "updated_at": "2026-12-24T06:05:00Z",
                "performed_via_github_app": None,
            },
        }
        c = g.comment_from_event(payload)
        self.assertEqual(c.id, 9000001)
        self.assertEqual(c.issue_number, 7)
        self.assertEqual(c.repo, "o/r")
        self.assertEqual(c.author, "alice")
        self.assertEqual(c.action, "edited")
        # edited 이벤트는 활동 시각으로 updated_at 을 쓴다(창 갱신 근거)
        self.assertEqual(c.created_at, g.parse_time("2026-12-24T06:05:00Z"))
        payload["action"] = "created"
        payload["comment"]["performed_via_github_app"] = {"slug": "claude"}
        c2 = g.comment_from_event(payload)
        self.assertEqual(c2.created_at, g.parse_time("2026-12-24T06:00:00Z"))
        self.assertEqual(c2.app_slug, "claude")
        # repository 없이 issue 링크만 있어도 repo 를 유도한다
        payload.pop("repository")
        self.assertEqual(g.comment_from_event(payload).repo, "o/r")

    def test_p04_batch_envelope_format_and_id(self):
        comments = [
            mk(101, author="alice"),
            mk(102, author="bob"),
        ]
        bid = g.make_batch_id("o/r", 7, 101, 102)
        self.assertEqual(bid, "o/r#7@101-102")
        text = g.format_batch_envelope(comments, bid)
        lines = text.split("\n")
        self.assertEqual(lines[0], (
            "issue_comment.batch thread=https://github.com/o/r/issues/7 count=2 "
            "batch=o/r#7@101-102 comment=https://github.com/o/r/issues/7#issuecomment-102 by=bob"
        ))
        self.assertEqual(lines[1], "created comment=https://github.com/o/r/issues/7#issuecomment-101 by=alice")
        self.assertEqual(lines[2], "created comment=https://github.com/o/r/issues/7#issuecomment-102 by=bob")
        self.assertEqual(len(lines), 1 + len(comments))


# ============================================================ W: 묶음 대기
class WindowTests(unittest.TestCase):
    def test_w01_no_flush_before_window(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=299))
        self.assertEqual(r["action"], "waiting")
        self.assertEqual(r["reason"], "window-open")
        self.assertEqual(r["due_at"], g.iso(BASE + g.timedelta(seconds=300)))
        self.assertEqual(tr.calls, [])
        self.assertEqual(ledger["counters"], {})
        self.assertEqual(ledger["threads"], {})

    def test_w02_trailing_window_renewed_by_new_event(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        events = [
            mk(101, at=BASE),
            mk(102, at=BASE + g.timedelta(seconds=70)),
        ]
        # 101 만 있으면 만료 300초지만, 102 가 창을 370초로 민다(trailing)
        r1 = eng.process_thread(7, events, BASE + g.timedelta(seconds=300))
        self.assertEqual(r1["reason"], "window-open")
        self.assertEqual(r1["due_at"], g.iso(BASE + g.timedelta(seconds=370)))
        self.assertEqual(tr.calls, [])
        r2 = eng.process_thread(7, events, BASE + g.timedelta(seconds=369))
        self.assertEqual(r2["reason"], "window-open")
        self.assertEqual(tr.calls, [])
        # 만료 시각(370초)에 정확히 1회 flush
        r3 = eng.process_thread(7, events, BASE + g.timedelta(seconds=370))
        self.assertEqual(r3["action"], "sent")
        self.assertEqual(r3["batch"]["count"], 2)
        self.assertEqual(len(tr.batch_calls), 1)

    def test_w03_flush_after_window_one_batch_one_call(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        events = [mk(101, at=BASE), mk(102, at=BASE + g.timedelta(seconds=10))]
        r = eng.process_thread(7, events, BASE + g.timedelta(seconds=310))
        self.assertEqual(r["action"], "sent")
        self.assertEqual(r["batch"]["batch_id"], "o/r#7@101-102")
        self.assertEqual(r["batch"]["count"], 2)
        self.assertEqual(r["batch"]["attempts"], 1)
        self.assertEqual(len(tr.batch_calls), 1)
        # 봉투 줄 수 = 1(머리) + 2(댓글) = count + 1
        self.assertEqual(len(tr.batch_calls[0]["text"].split("\n")), 3)
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 102)
        self.assertEqual(ledger["counters"][g.hour_key(BASE)], {"sends": 1, "attempts": 1})
        self.assertEqual(ledger["counters"][g.day_key(BASE)], {"sends": 1})
        self.assertEqual(ledger["batches"]["o/r#7@101-102"]["outcome"], "ok")
        self.assertEqual(ledger["inflight"], {})


# ============================================================ B: 배치 전송·멱등
class BatchTests(unittest.TestCase):
    def test_b01_same_batch_id_is_idempotent(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        events = [mk(101), mk(102)]
        now = BASE + g.timedelta(seconds=300)
        r1 = eng.process_thread(7, events, now)
        self.assertEqual(r1["action"], "sent")
        # 커서를 잃어 같은 범위를 다시 계산해도 이미 ok 인 batch id 는 다시 보내지 않는다
        ledger["threads"].pop("7", None)
        r2 = eng.process_thread(7, events, now)
        self.assertEqual(r2["action"], "noop")
        self.assertEqual(r2["reason"], "duplicate-batch")
        self.assertEqual(len(tr.batch_calls), 1)
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 102)

    def test_b02_cursor_and_thread_separation(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        ledger["threads"]["7"] = {"cursor_comment_id": 101}
        events = [mk(101, issue=7), mk(102, issue=7), mk(201, issue=8)]
        results = eng.process(events, BASE + g.timedelta(seconds=300))
        self.assertEqual([r["thread"] for r in results], [7, 8])
        r7, r8 = results
        self.assertEqual(r7["batch"]["batch_id"], "o/r#7@102-102")
        self.assertEqual(r7["batch"]["count"], 1)
        self.assertEqual(r8["batch"]["batch_id"], "o/r#8@201-201")
        self.assertEqual(r8["batch"]["count"], 1)
        texts = [c["text"] for c in tr.batch_calls]
        self.assertNotIn("comment-101", texts[0])
        self.assertNotIn("issues/8", texts[0])
        self.assertNotIn("issues/7", texts[1])
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 102)
        self.assertEqual(ledger["threads"]["8"]["cursor_comment_id"], 201)

    def test_b03_ambiguous_no_blind_retry_then_reconcile(self):
        # 1차: 연결이 끊겼다(모호한 실패) → 자동 재시도 0, inflight 기록, 즉시 경보 1
        tr = FakeTransport([g.Attempt(network_error="ambiguous", detail="timeout")])
        eng, ledger = make_engine(transport=tr, live=True)
        events = [mk(101)]
        now = BASE + g.timedelta(seconds=300)
        r1 = eng.process_thread(7, events, now)
        self.assertEqual(r1["action"], "ambiguous")
        self.assertEqual(r1["batch"]["attempts"], 1)
        self.assertEqual(len(tr.batch_calls), 1)
        self.assertEqual(len(r1["alerts"]), 1)
        self.assertIn("o/r#7@101-101", ledger["inflight"])
        self.assertEqual(ledger["threads"].get("7", {}).get("cursor_comment_id"), None)
        self.assertEqual(ledger["immediate"][g.hour_key(BASE)], 1)

        # 2차(수신 에이전트 답글이 있음): 보냈던 것으로 조정 → sent, 커서 전진, 재전송 0
        reply = mk(102, author="claude", body="agent: claude\n답변", at=BASE + g.timedelta(seconds=400))
        r2 = eng.process_thread(7, [mk(101), reply], BASE + g.timedelta(seconds=420))
        self.assertEqual(r2["reconciled"], [{"batch_id": "o/r#7@101-101", "result": "sent"}])
        self.assertEqual(ledger["batches"]["o/r#7@101-101"]["outcome"], "ok")
        self.assertEqual(ledger["batches"]["o/r#7@101-101"]["reconciled"], "agent-reply")
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 101)
        self.assertEqual(ledger["inflight"], {})
        self.assertEqual(len(tr.batch_calls), 1)  # 재전송 없음

    def test_b03_ambiguous_no_reply_allows_one_retry(self):
        tr = FakeTransport([g.Attempt(network_error="ambiguous"), g.Attempt(status=200)])
        eng, ledger = make_engine(transport=tr, live=True)
        events = [mk(101)]
        r1 = eng.process_thread(7, events, BASE + g.timedelta(seconds=300))
        self.assertEqual(r1["action"], "ambiguous")
        # 다음 flush(답글 없음): retry 로 조정한 뒤 1회 재시도
        r2 = eng.process_thread(7, events, BASE + g.timedelta(seconds=600))
        self.assertEqual(r2["reconciled"], [{"batch_id": "o/r#7@101-101", "result": "retry-once"}])
        self.assertEqual(r2["action"], "sent")
        self.assertEqual(len(tr.batch_calls), 2)
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 101)
        self.assertEqual(ledger["inflight"], {})

    def test_b04_401_no_retry_immediate_alert(self):
        tr = FakeTransport([g.Attempt(status=401)])
        eng, ledger = make_engine(transport=tr, live=True)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "rejected")
        self.assertEqual(r["batch"]["attempts"], 1)
        self.assertEqual(len(tr.batch_calls), 1)
        self.assertEqual(len(r["alerts"]), 1)
        self.assertEqual(r["alerts"][0]["category"], "401")
        self.assertFalse(r["alerts"][0]["held"])
        self.assertEqual(ledger["batches"]["o/r#7@101-101"]["outcome"], "rejected")
        self.assertEqual(ledger["threads"].get("7", {}).get("cursor_comment_id"), None)
        self.assertEqual(ledger["inflight"], {})

    def test_b05_5xx_exhausted_immediate_alert(self):
        sleeps = []
        tr = FakeTransport([g.Attempt(status=503)] * 4 + [g.Attempt(status=200)])
        eng, ledger = make_engine(transport=tr, live=True, sleep_fn=sleeps.append)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["batch"]["attempts"], 4)
        self.assertEqual(len(tr.batch_calls), 4)  # 5번째 시도 없음
        self.assertEqual(r["action"], "ambiguous")
        self.assertEqual(len(r["alerts"]), 1)
        self.assertEqual(r["alerts"][0]["category"], "5xx")
        self.assertEqual(sleeps, [2, 4, 8])
        self.assertIn("o/r#7@101-101", ledger["inflight"])

    def test_b06_429_retries_then_ok(self):
        sleeps = []
        tr = FakeTransport([g.Attempt(status=429), g.Attempt(status=429), g.Attempt(status=200)])
        eng, ledger = make_engine(transport=tr, live=True, sleep_fn=sleeps.append)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "sent")
        self.assertEqual(r["batch"]["attempts"], 3)
        self.assertEqual(len(tr.batch_calls), 3)
        self.assertEqual(r["alerts"], [])
        self.assertEqual(sleeps, [2, 4])

    def test_b07_429_exhausted_defers_without_immediate_alert(self):
        tr = FakeTransport([g.Attempt(status=429)] * 4)
        eng, ledger = make_engine(transport=tr, live=True, sleep_fn=lambda _s: None)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "deferred")
        self.assertEqual(r["reason"], "rate-limited-429")
        self.assertEqual(r["alerts"], [])
        self.assertEqual(ledger["inflight"], {})
        self.assertEqual(ledger["batches"]["o/r#7@101-101"]["outcome"], "deferred")
        self.assertEqual(ledger["threads"].get("7", {}).get("cursor_comment_id"), None)


# ============================================================ D: 드라이런 기본값
class DryRunTests(unittest.TestCase):
    def test_d01_default_dry_run_no_http_masks_secret(self):
        tr = FakeTransport()
        secret = "s3cr3t-token-value"
        eng, ledger = make_engine(transport=tr, live=False, secrets=(secret,))
        # 마스킹 자체
        self.assertEqual(eng.mask_secrets(f"token={secret}"), "token=***")
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "sent")
        self.assertEqual(tr.calls, [])  # HTTP 요청 0
        self.assertEqual(len(r["preview"]), 1)
        self.assertIn("(dry-run)", r["preview"][0])
        self.assertIn("Authorization: Bearer ***", r["preview"][0])
        self.assertIn("***", r["preview"][0])
        self.assertNotIn(secret, r["preview"][0])
        self.assertEqual(len(r["preview"][0].split("\n")), 5)  # POST + 머리글 + 빈 줄 + 봉투 머리 + 댓글 1줄
        # 드라이런도 상한·원장 계수는 시뮬레이션한다(리허설에서 상한을 검증할 수 있게)
        self.assertEqual(ledger["counters"][g.hour_key(BASE)], {"sends": 1, "attempts": 1})

    def test_d02_live_flag_makes_one_call(self):
        tr = FakeTransport([g.Attempt(status=200)])
        eng, ledger = make_engine(transport=tr, live=True)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "sent")
        self.assertEqual(len(tr.batch_calls), 1)
        self.assertEqual(r["preview"], [])

    def test_d03_preview_masks_secret_inside_text(self):
        eng, _ = make_engine(live=False, secrets=("abc123",))
        text = "첫 줄\nsecret=abc123"
        preview = eng.preview_request(text, {"kind": "batch"})
        self.assertNotIn("abc123", preview)
        self.assertIn("secret=***", preview)


# ============================================================ E: 즉시 예외 분리
class ImmediateTests(unittest.TestCase):
    def test_e01_to_e05_five_categories_bypass_window(self):
        for cat in g.IMMEDIATE_CATEGORIES:
            with self.subTest(category=cat):
                tr = FakeTransport()
                eng, ledger = make_engine(transport=tr, live=False)
                body = f"relay-priority: immediate {cat}\n긴급 본문"
                # 창(300초)이 전혀 지나지 않은 시점에도 즉시 처리
                r = eng.process_thread(7, [mk(101, body=body)], BASE + g.timedelta(seconds=10))
                self.assertEqual(r["action"], "immediate")
                self.assertEqual(len(r["immediate"]), 1)
                self.assertEqual(r["immediate"][0]["category"], cat)
                self.assertEqual(r["immediate"][0]["outcome"], "ok")
                self.assertEqual(len(r["preview"]), 1)
                self.assertIn(f"category={cat}", r["preview"][0])
                self.assertIn("issue_comment.immediate", r["preview"][0])
                self.assertEqual(ledger["immediate"][g.hour_key(BASE)], 1)
                self.assertEqual(ledger["immediate"][g.day_key(BASE)], 1)
                # 즉시 예외는 전송/호출 상한 칸에 들지 않는다(별도 칸)
                self.assertEqual(ledger["counters"], {})
                self.assertEqual(ledger["batches"], {})
                self.assertNotIn("7", ledger["threads"])
                self.assertEqual(tr.calls, [])

    def test_e05_header_tolerates_case_crlf_whitespace(self):
        body = "  \nRELAY-PRIORITY:   Immediate   BLOCKER\r\n본문"
        self.assertEqual(g.immediate_category(body), "blocker")
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        r = eng.process_thread(7, [mk(101, body=body)], BASE + g.timedelta(seconds=1))
        self.assertEqual(len(r["immediate"]), 1)
        self.assertEqual(r["immediate"][0]["category"], "blocker")
        self.assertEqual(len(tr.other_calls), 1)
        self.assertEqual(tr.batch_calls, [])

    def test_e06_keywords_without_header_go_to_batch_not_immediate(self):
        body = "5xx 401 secret-leak data-loss blocker 장애 이야기이지만 머리글이 없다"
        self.assertIsNone(g.immediate_category(body))
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        r0 = eng.process_thread(7, [mk(101, body=body)], BASE + g.timedelta(seconds=10))
        self.assertEqual(r0["action"], "waiting")
        self.assertEqual(r0["immediate"], [])
        r1 = eng.process_thread(7, [mk(101, body=body)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r1["action"], "sent")
        self.assertEqual(r1["immediate"], [])
        self.assertEqual(ledger["immediate"], {})
        self.assertEqual(ledger["counters"][g.hour_key(BASE)]["sends"], 1)

    def test_e07_unknown_category_or_outsider_is_not_immediate(self):
        # 모르는 category → 즉시 아님(배치 경로)
        self.assertIsNone(g.immediate_category("relay-priority: immediate urgent\n본문"))
        # 작성자 연관이 허용 밖이면 즉시도 거름
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        r = eng.process_thread(
            7, [mk(101, assoc="NONE", body="relay-priority: immediate blocker\n본문")],
            BASE + g.timedelta(seconds=10),
        )
        self.assertEqual(r["immediate"], [])
        self.assertEqual(r["skipped"], [{"id": 101, "reason": "association-not-allowed(NONE)"}])
        self.assertEqual(ledger["immediate"], {})
        self.assertEqual(tr.calls, [])

    def test_e08_immediate_cap_holds_exception_halts_batch_drains_later(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        immediates = [
            mk(101 + i, body=f"relay-priority: immediate blocker\n긴급 {i}", at=BASE + g.timedelta(seconds=i))
            for i in range(4)
        ]
        normal = mk(200, body="보통 글", at=BASE + g.timedelta(seconds=20))
        events = immediates + [normal]
        now = BASE + g.timedelta(seconds=400)

        # 같은 시간 4번째 즉시 예외: 별도 칸 3/시간을 넘어 보류, 그날 배치 중지 + 경보
        r1 = eng.process_thread(7, events, now)
        self.assertEqual(len(r1["immediate"]), 3)
        self.assertEqual(ledger["immediate"][g.hour_key(BASE)], 3)
        self.assertEqual(ledger["immediate"][g.day_key(BASE)], 3)
        self.assertEqual(len(ledger["held_immediate"]), 1)
        self.assertEqual(ledger["held_immediate"][0]["comment_id"], 104)
        self.assertEqual(ledger["halt_batch_date"], g.day_key(BASE))
        held_alerts = [a for a in r1["alerts"] if a.get("held")]
        self.assertEqual(len(held_alerts), 1)
        self.assertEqual(held_alerts[0]["reason"], "immediate-limit")
        # 보통 글은 창이 지났는데도 그날 배치 중지로 이월(커서 유지, 누락 없음)
        self.assertEqual(r1["action"], "deferred")
        self.assertEqual(r1["reason"], "batch-halted")
        self.assertEqual(r1["batch"]["count"], 1)
        self.assertEqual(ledger["threads"].get("7", {}).get("cursor_comment_id"), None)

        # 같은 시간 안에서 다시 처리해도 보류분은 그대로(중복 보류 없음)
        r2 = eng.process_thread(7, events, BASE + g.timedelta(seconds=500))
        self.assertEqual(len(ledger["held_immediate"]), 1)
        self.assertEqual(r2["immediate"], [])
        self.assertEqual(r2["reason"], "batch-halted")

        # 다음 시간: 즉시 상한이 풀려 보류분(104)이 나간다. 배치는 아직 그날 중지.
        events2 = events + [mk(300, body="시간 바뀐 뒤", at=BASE + g.timedelta(seconds=3000))]
        r3 = eng.process_thread(7, events2, BASE + g.timedelta(seconds=3700))
        flushed = [x for x in r3["immediate"] if x.get("from_held")]
        self.assertEqual(len(flushed), 1)
        self.assertEqual(flushed[0]["comment_id"], 104)
        self.assertEqual(ledger["held_immediate"], [])
        self.assertEqual(ledger["immediate_done"]["104"]["from_held"], True)
        self.assertEqual(ledger["immediate"][g.hour_key(BASE + g.timedelta(seconds=3700))], 1)
        self.assertEqual(r3["reason"], "batch-halted")  # 같은 KST 날짜라 배치는 계속 중지

        # 다음 날: 배치 재개. 보류됐던 보통 글 200 이 새 글 300 과 함께 1배치로 나간다.
        next_day = BASE + g.timedelta(hours=24)
        ledger["threads"]["7"] = {"cursor_comment_id": 0}
        r4 = eng.process_thread(7, events2, next_day + g.timedelta(seconds=60))
        self.assertEqual(r4["action"], "sent")
        self.assertEqual(r4["batch"]["count"], 2)
        sent = tr.batch_calls[-1]["text"]
        self.assertIn("comment-200", sent)
        self.assertIn("comment-300", sent)

    def test_e09_immediate_comment_is_never_resent_by_batch(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        imm = mk(101, body="relay-priority: immediate data-loss\n본문", at=BASE)
        normal = mk(102, at=BASE + g.timedelta(seconds=30))
        r1 = eng.process_thread(7, [imm, normal], BASE + g.timedelta(seconds=10))
        self.assertEqual(len(r1["immediate"]), 1)
        r2 = eng.process_thread(7, [imm, normal], BASE + g.timedelta(seconds=360))
        self.assertEqual(r2["action"], "sent")
        self.assertEqual(r2["batch"]["count"], 1)  # normal 102 만 배치에
        self.assertNotIn("comment-101", tr.batch_calls[0]["text"])
        self.assertEqual(len(r2["immediate"]), 0)
        self.assertEqual(ledger["immediate"][g.hour_key(BASE)], 1)


# ============================================================ C: 상한과 이월
class CapTests(unittest.TestCase):
    def test_c01_hourly_send_limit_13th_deferred_then_sent_next_hour(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        events = [mk(100 + i, issue=i, at=BASE) for i in range(1, 14)]
        now = BASE + g.timedelta(seconds=300)
        results = eng.process(events, now)
        sent = [r for r in results if r["action"] == "sent"]
        deferred = [r for r in results if r["action"] == "deferred"]
        self.assertEqual(len(sent), 12)
        self.assertEqual(len(deferred), 1)
        self.assertEqual(deferred[0]["thread"], 13)
        self.assertEqual(deferred[0]["reason"], "hourly-send-limit")
        self.assertEqual(ledger["counters"][g.hour_key(BASE)]["sends"], 12)
        self.assertEqual(ledger["counters"][g.day_key(BASE)]["sends"], 12)
        self.assertEqual(ledger["threads"].get("13", {}).get("cursor_comment_id"), None)
        self.assertEqual(len(tr.batch_calls), 12)

        # 다음 시간: 이월분 1건이 나간다(커서 0 으로 두어 20분 하한 밖의 오래된 글도 대상)
        ledger["threads"]["13"] = {"cursor_comment_id": 0}
        eng2, _ = make_engine(ledger, adapter="claude", transport=tr, live=True)
        r = eng2.process_thread(13, [mk(113, issue=13, at=BASE)], BASE + g.timedelta(seconds=3600))
        self.assertEqual(r["action"], "sent")
        self.assertEqual(r["batch"]["batch_id"], "o/r#13@113-113")
        self.assertEqual(len(tr.batch_calls), 13)
        # 13개 댓글 모두 정확히 1개 배치에만 나타난다(누락·중복 0)
        seen = []

        def collect(outcome_batches):
            for b in outcome_batches:
                seen.extend(b.get("comment_ids", []))
        collect(ok_batches(ledger))
        self.assertEqual(sorted(seen), list(range(101, 114)))

    def test_c02_hourly_call_limit_stops_retry_and_carries_over(self):
        sleeps = []
        tr = FakeTransport([g.Attempt(status=503)])
        ledger = g.new_ledger("claude")
        ledger["threads"]["7"] = {"cursor_comment_id": 0}
        ledger["counters"][g.hour_key(BASE)] = {"sends": 1, "attempts": 23}
        ledger["counters"][g.day_key(BASE)] = {"sends": 1}
        eng = g.GuardrailEngine(ledger, "claude", adapter_app="claude", transport=tr, live=True,
                                sleep_fn=sleeps.append)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "deferred")
        self.assertEqual(r["reason"], "hourly-call-limit")
        self.assertEqual(r["batch"]["attempts"], 1)   # 24번째 시도까지는 함
        self.assertEqual(len(tr.batch_calls), 1)      # 25번째 재시도는 안 함
        self.assertEqual(ledger["counters"][g.hour_key(BASE)]["attempts"], 24)
        self.assertEqual(r["alerts"], [])
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 0)

    def test_c02b_call_limit_already_full_blocks_before_send(self):
        tr = FakeTransport()
        ledger = g.new_ledger("claude")
        ledger["threads"]["7"] = {"cursor_comment_id": 0}
        ledger["counters"][g.hour_key(BASE)] = {"sends": 0, "attempts": 24}
        eng = g.GuardrailEngine(ledger, "claude", adapter_app="claude", transport=tr, live=True)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "deferred")
        self.assertEqual(r["reason"], "hourly-call-limit")
        self.assertEqual(tr.calls, [])
        self.assertEqual(ledger["counters"][g.hour_key(BASE)]["sends"], 0)

    def test_c03_daily_send_limit_61st_deferred_then_next_day(self):
        tr = FakeTransport()
        ledger = g.new_ledger("claude")
        ledger["threads"]["7"] = {"cursor_comment_id": 0}
        ledger["counters"][g.day_key(BASE)] = {"sends": 60}
        ledger["counters"][g.hour_key(BASE)] = {"sends": 0, "attempts": 0}
        eng = g.GuardrailEngine(ledger, "claude", adapter_app="claude", transport=tr, live=True)
        r = eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
        self.assertEqual(r["action"], "deferred")
        self.assertEqual(r["reason"], "daily-send-limit")
        self.assertEqual(tr.calls, [])
        self.assertEqual(ledger["batches"]["o/r#7@101-101"]["outcome"], "deferred")

        # 다음 날(KST 날짜가 바뀜): 이월분이 1배치로 나간다
        next_day = BASE + g.timedelta(hours=24)
        eng2 = g.GuardrailEngine(ledger, "claude", adapter_app="claude", transport=tr, live=True)
        r2 = eng2.process_thread(7, [mk(101)], next_day + g.timedelta(seconds=60))
        self.assertEqual(r2["action"], "sent")
        self.assertEqual(len(tr.batch_calls), 1)
        self.assertEqual(ledger["counters"][g.day_key(next_day)]["sends"], 1)

    def test_c04_carry_over_combined_into_one_new_batch_zero_missing(self):
        tr = FakeTransport()
        ledger = g.new_ledger("claude")
        ledger["threads"]["7"] = {"cursor_comment_id": 0}
        ledger["counters"][g.hour_key(BASE)] = {"sends": 12, "attempts": 12}
        ledger["counters"][g.day_key(BASE)] = {"sends": 12}
        eng = g.GuardrailEngine(ledger, "claude", adapter_app="claude", transport=tr, live=True)
        events = [mk(101, at=BASE), mk(102, at=BASE + g.timedelta(seconds=100))]
        r1 = eng.process_thread(7, events, BASE + g.timedelta(seconds=400))
        self.assertEqual(r1["action"], "deferred")
        self.assertEqual(r1["reason"], "hourly-send-limit")
        self.assertEqual(r1["batch"]["count"], 2)
        self.assertEqual(ledger["batches"]["o/r#7@101-102"]["outcome"], "deferred")
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 0)
        self.assertEqual(len(tr.batch_calls), 0)

        # 다음 시간에 새 댓글 103 이 오면 이월분 101·102 와 합쳐 새 batch id 1개로 1회 전송
        events2 = events + [mk(103, at=BASE + g.timedelta(seconds=2400))]
        r2 = eng.process_thread(7, events2, BASE + g.timedelta(seconds=3600))
        self.assertEqual(r2["action"], "sent")
        self.assertEqual(r2["batch"]["batch_id"], "o/r#7@101-103")
        self.assertEqual(r2["batch"]["count"], 3)
        self.assertEqual(r2["batch"]["attempts"], 1)
        self.assertEqual(len(tr.batch_calls), 1)
        self.assertEqual(ledger["threads"]["7"]["cursor_comment_id"], 103)
        self.assertEqual(ledger["batches"]["o/r#7@101-103"]["comment_ids"], [101, 102, 103])
        self.assertEqual(ok_batches(ledger)[0]["comment_ids"], [101, 102, 103])


# ============================================================ X: 커서 복구·기타
class RecoveryTests(unittest.TestCase):
    def test_x01_no_cursor_uses_20min_floor_and_agent_cursor(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        now = BASE + g.timedelta(seconds=300)
        events = [
            mk(10, at=BASE - g.timedelta(minutes=30)),                        # 오래돼서 제외
            mk(11, author="claude", body="agent: claude\n이전 답변", at=BASE - g.timedelta(minutes=5)),
            mk(12, at=BASE - g.timedelta(minutes=4)),
            mk(13, at=BASE - g.timedelta(minutes=3)),
        ]
        r = eng.process_thread(7, events, now)
        self.assertTrue(r["lookback"])
        self.assertEqual(r["action"], "sent")
        self.assertEqual(r["batch"]["batch_id"], "o/r#7@12-13")
        self.assertEqual(r["batch"]["count"], 2)
        text = tr.batch_calls[0]["text"]
        self.assertNotIn("comment-10", text)  # 20분 하한 밖
        self.assertNotIn("comment-11", text)  # 보조 커서(마지막 수신 에이전트 댓글) 이하

    def test_x02_no_cursor_floor_alone(self):
        tr = FakeTransport()
        eng, ledger = make_engine(transport=tr, live=True)
        events = [
            mk(20, issue=9, at=BASE - g.timedelta(minutes=30)),
            mk(21, issue=9, at=BASE - g.timedelta(minutes=10)),
        ]
        r = eng.process_thread(9, events, BASE)
        self.assertEqual(r["action"], "sent")
        self.assertEqual(r["batch"]["batch_id"], "o/r#9@21-21")
        self.assertEqual(len(tr.batch_calls), 1)

    def test_x03_ledger_roundtrip_and_adapter_guard(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.json"
            ledger = g.load_ledger(path, "claude")
            self.assertEqual(ledger, g.new_ledger("claude"))
            eng = g.GuardrailEngine(ledger, "claude", adapter_app="claude", live=False)
            eng.process_thread(7, [mk(101)], BASE + g.timedelta(seconds=300))
            g.save_ledger(path, ledger)
            loaded = g.load_ledger(path, "claude")
            self.assertEqual(loaded["batches"]["o/r#7@101-101"]["outcome"], "ok")
            with self.assertRaises(ValueError):
                g.load_ledger(path, "codex")  # 다른 어댑터 원장은 거부
            bad = json.loads(path.read_text(encoding="utf-8"))
            bad["version"] = 2
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                g.load_ledger(path, "claude")


# ============================================================ CLI
class CliTests(unittest.TestCase):
    def test_cli_simulate_dry_run_and_policy(self):
        with tempfile.TemporaryDirectory() as d:
            ledger_path = Path(d) / "ledger.json"
            events_path = Path(d) / "events.json"
            payload = {
                "action": "created",
                "repository": {"full_name": "o/r"},
                "issue": {"number": 7, "html_url": "https://github.com/o/r/issues/7"},
                "comment": {
                    "id": 101,
                    "html_url": "https://github.com/o/r/issues/7#issuecomment-101",
                    "user": {"login": "alice"},
                    "author_association": "OWNER",
                    "body": "사람 글",
                    "created_at": g.iso(BASE),
                    "updated_at": g.iso(BASE),
                    "performed_via_github_app": None,
                },
            }
            events_path.write_text(json.dumps([payload], ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable, str(HERE.parent / "guardrails.py"), "simulate",
                    "--ledger", str(ledger_path), "--adapter", "claude",
                    "--adapter-app", "claude", "--events", str(events_path),
                    "--now", g.iso(BASE + g.timedelta(seconds=300)),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["policy_id"], g.POLICY_ID)
            self.assertEqual(out["results"][0]["action"], "sent")
            self.assertIn("(dry-run)", out["results"][0]["preview"][0])
            saved = json.loads(ledger_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["batches"]["o/r#7@101-101"]["outcome"], "ok")

            # --live 는 CLI 에서 거부한다(오프라인 리허설 전용)
            proc2 = subprocess.run(
                [
                    sys.executable, str(HERE.parent / "guardrails.py"), "simulate",
                    "--ledger", str(ledger_path), "--adapter", "claude",
                    "--events", str(events_path), "--now", g.iso(BASE), "--live",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc2.returncode, 3)

            proc3 = subprocess.run(
                [sys.executable, str(HERE.parent / "guardrails.py"), "policy"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc3.returncode, 0, proc3.stderr)
            self.assertEqual(json.loads(proc3.stdout)["violations"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
