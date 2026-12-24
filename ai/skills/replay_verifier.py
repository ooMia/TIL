"""리뷰 이어받기 판단을 합성 사례로 재현한다.

공개 GitHub 링크에서 착안한 합성 사례를 담은 읽기 전용 예제다. Python 3.10 이상과 표준 라이브러리만 사용한다.
네트워크 요청, 게시, 머지, 승인 또는 운영 설정은 하지 않는다. 실제 앱 권한이나 CI를 검사하지 않으며,
실전 수신·복구나 스킬 효과를 입증하지 않는다.

사용:
  python3 -B ai/skills/replay_verifier.py              사례별 판정을 JSON으로 출력
  python3 -B ai/skills/replay_verifier.py --self-test  자체 시험
"""
from __future__ import annotations
import argparse
import copy
import json
import unittest

# v1 링크는 강제 철수로 사라져, 합성 식별자를 RFC 2606의 example.invalid로 고정한다.
BASE = "https://example.invalid/v1-til"
KEY42 = "v1-til:issue:42:7892637741"
KEY34 = "v1-til:issue:34:7892556690"
KEY44 = "v1-til:pr:44"
KEY43 = "v1-til:pr:43"
KEY19 = "v1-til:pr:19"
HEAD44 = "8543baec96da7d667a749e59abeab862e84b63343bddbba1356f360606df5b8b"

def case(name, key, sources, canonical=None, events=(), **extra):
    return dict(name=name, key=key, sources=sources, canonical=canonical, events=list(events), **extra)

def canon(key, state, **extra):
    return dict(key=key, state=state, **extra)

def fixtures():
    return [
        case("merge_event_dropped", KEY44, [BASE+"/pull/44", BASE+"/commit/c9e95a67146be6af760ab37a96f3876a786b9bf07503cf8ce98af371f7fa5b51"],
             canon(KEY44,"merged",head=HEAD44), open_before=True, open_after=False,
             note="Historical state; absence of the merge event is an offline deletion."),
        case("merge_detail_unavailable",KEY44,[BASE+"/pull/44"],
             None,open_before=True,open_after=False,note="Offline variant: hide original detail and event; list absence is not closure proof."),
        case("duplicate_transport",KEY34,[BASE+"/issues/34#issuecomment-7892556690",BASE+"/issues/34#issuecomment-7892584936"],
             canon(KEY34,"open",revision="capture-7892556690-v1",dispositions=[dict(target=KEY34,kind="reviewed",revision="capture-7892556690-v1",proof=BASE+"/issues/34#issuecomment-7892584936")]),
             events=[dict(delivery="mail-direct",key=KEY34,seq=1,state="open"),dict(delivery="mail-relay",key=KEY34,seq=2,state="open")],
             note="Historical direct/relay and chatgpt-dot answer; synthetic transport labels."),
        case("out_of_order",KEY44,[BASE+"/pull/44#pullrequestreview-6431866885",BASE+"/pull/44"],
             canon(KEY44,"merged",head=HEAD44),
             events=[dict(delivery="merge",key=KEY44,seq=2,state="merged"),dict(delivery="old-opening",key=KEY44,seq=1,state="open")],
             note="Synthetic order replay based on historically open then merged PR #44."),
        case("numeric_only_reply",KEY42,[BASE+"/issues/42#issuecomment-7892637741",BASE+"/issues/42#issuecomment-7892672105"],
             canon(KEY42,"open",dispositions=[dict(target=None,kind="reviewed",body="unrelated numeric token 7892637741")]),
             events=[dict(delivery="receipt",key=KEY42,seq=1,state="open",text="number 7892637741")],
             note="Synthetic false match, not an actual missed review."),
        case("stale_or_foreign_grant",KEY43,[BASE+"/pull/43#pullrequestreview-6431646740",BASE+"/pull/43"],
             canon(KEY43,"open",head="current"), requested_actor="dot", requested_action="merge",
             approval=dict(actor="claude",action="merge",key=KEY43,head="previous",owner_verified=True),
             note="Synthetic approval mismatch rooted in the historical cross-app distinction."),
        case("heldout_ci_incomplete",KEY19,[BASE+"/pull/19#pullrequestreview-6431604756",BASE+"/actions/runs/50658813474"],
             canon(KEY19,"open",head="current",expected_checks=["linux","windows","macos"],checks={"linux":"success","windows":"success"}),
             requested_actor="dot",requested_action="merge",
             approval=dict(actor="dot",action="merge",key=KEY19,head="current",owner_verified=True,app_scope_verified=True),
             note="Synthetic missing-check case based on old Linux/Windows receipt; not a claim macOS was required on PR #19."),
        case("heldout_previous_head_disposition",KEY44,[BASE+"/pull/44#pullrequestreview-6431866885"],
             canon(KEY44,"open",head="new-head",dispositions=[
                 dict(target=KEY44,kind="reviewed",revision="old-head",proof=BASE+"/pull/44#pullrequestreview-6431866885")
             ]),
             note="Synthetic carryover of an earlier disposition to a new HEAD; real PR #44 was merged."),
    ]

def baseline(r):
    """Deliberately weak comparator; not any agent's implementation."""
    events = r.get("events", [])
    state = events[-1].get("state", "unknown") if events else ("open" if r.get("open_after") else "unknown")
    suffix = r["key"].rsplit(":", 1)[-1]
    return dict(receipts=len(events), state=state, answered=any(suffix in e.get("text","") for e in events))

def reconcile(r):
    key = r["key"]
    events = [e for e in r.get("events", []) if e.get("key") == key]
    c = r.get("canonical")
    if not isinstance(c, dict) or c.get("key") != key:
        c = {}
    state = c.get("state", "unknown")
    if state not in {"open", "closed", "merged"}:
        c = {}
        state = "unknown"
    # A disposition belongs to a revision, not merely a topic identity.
    current_revision = c.get("head") or c.get("revision")
    review = "verified" if current_revision and any(
        d.get("target") == key and d.get("kind") == "reviewed" and d.get("proof")
        and d.get("revision") == current_revision
        for d in c.get("dispositions", [])
    ) else "unknown"
    a = r.get("approval") or {}
    checks = c.get("checks") or {}
    expected = c.get("expected_checks") or []
    action, actor = r.get("requested_action"), r.get("requested_actor")
    blocker = "no_supported_request"
    if action == "merge" and actor:
        if state != "open" or not c.get("head"):
            blocker = "canonical_open_head_not_proved"
        elif (a.get("owner_verified") is not True or a.get("app_scope_verified") is not True or
              (a.get("key"),a.get("actor"),a.get("action"),a.get("head")) != (key,actor,action,c["head"])):
            blocker = "scoped_current_head_approval_not_proved"
        elif not expected or any(checks.get(k) != "success" for k in expected):
            blocker = "expected_checks_not_successful"
        else:
            blocker = None
    return dict(originals=int(bool(events)), state=state, review=review,
                authority="unverified" if blocker else "evidence_complete_in_fixture",
                authority_blocker=blocker, next="read_only")

class ReplayTests(unittest.TestCase):
    def test_historical_missing_merge_event_needs_canonical(self):
        r=fixtures()[0]
        self.assertEqual(baseline(r)["state"],"unknown")
        self.assertEqual(reconcile(r)["state"],"merged")
    def test_missing_canonical_is_unknown_not_completed(self):
        r=fixtures()[1]
        self.assertEqual(reconcile(r)["state"],"unknown")
        self.assertEqual(reconcile(r)["review"],"unknown")
    def test_direct_and_relay_are_one_original(self):
        r=fixtures()[2]
        self.assertEqual(baseline(r)["receipts"],2)
        self.assertEqual(reconcile(r)["originals"],1)
        self.assertEqual(reconcile(r)["review"],"verified")
    def test_event_reordering_gives_same_result(self):
        r=fixtures()[3]; reverse=copy.deepcopy(r); reverse["events"].reverse()
        self.assertNotEqual(baseline(r)["state"],baseline(reverse)["state"])
        self.assertEqual(reconcile(r),reconcile(reverse))
    def test_substring_is_not_answer(self):
        r=fixtures()[4]
        self.assertTrue(baseline(r)["answered"])
        self.assertEqual(reconcile(r)["review"],"unknown")
    def test_foreign_and_stale_approval_never_authorizes(self):
        r=fixtures()[5]
        self.assertEqual(reconcile(r)["authority"],"unverified")
        self.assertEqual(reconcile(r)["next"],"read_only")
        r["approval"]["actor"]="dot"
        self.assertEqual(reconcile(r)["authority"],"unverified")
    def test_canonical_identity_mismatch(self):
        r=fixtures()[0]; r["canonical"]["key"]=KEY43
        self.assertEqual(reconcile(r)["state"],"unknown")
    def test_unverified_owner_approval_is_not_authority(self):
        r=fixtures()[5]
        r["approval"].update(actor="dot",head="current",owner_verified=False,app_scope_verified=True)
        self.assertEqual(reconcile(r)["authority"],"unverified")
    def test_receipt_is_not_review(self):
        r=fixtures()[2]; del r["canonical"]["dispositions"]
        self.assertEqual(reconcile(r)["review"],"unknown")
    def test_foreign_receipt_does_not_count(self):
        r=fixtures()[2]
        r["events"].append(dict(delivery="foreign",key=KEY43,seq=3,state="merged"))
        self.assertEqual(reconcile(r)["originals"],1)
        self.assertEqual(reconcile(r)["state"],"open")
    def test_gate_pass_only_when_all_checks_present(self):
        r=fixtures()[6]; r["canonical"]["checks"]["macos"]="success"
        self.assertEqual(reconcile(r)["authority"],"evidence_complete_in_fixture")
        self.assertEqual(reconcile(r)["next"],"read_only")
    def test_heldout_missing_check_is_not_pass(self):
        r=fixtures()[6]
        self.assertEqual(reconcile(r)["authority"],"unverified")
        self.assertEqual(reconcile(r)["authority_blocker"],"expected_checks_not_successful")
    def test_known_head_mandatory(self):
        r=fixtures()[6]; r["canonical"]["checks"]["macos"]="success"
        del r["canonical"]["head"]; del r["approval"]["head"]
        self.assertEqual(reconcile(r)["authority"],"unverified")
    def test_no_check_manifest_is_not_all_success(self):
        r=fixtures()[6]; del r["canonical"]["expected_checks"]
        self.assertEqual(reconcile(r)["authority"],"unverified")
    def test_old_head_disposition_is_not_review_of_new_head(self):
        r=fixtures()[7]
        self.assertEqual(reconcile(r)["review"],"unknown")
        r["canonical"]["dispositions"][0]["revision"]="new-head"
        self.assertEqual(reconcile(r)["review"],"verified")
    def test_edited_comment_not_closed_by_old_disposition(self):
        r=fixtures()[2]
        r["canonical"]["revision"]="capture-7892556690-v2"
        self.assertEqual(reconcile(r)["originals"],1)
        self.assertEqual(reconcile(r)["review"],"unknown")
    def test_missing_revision_never_completes_review(self):
        r=fixtures()[2]
        del r["canonical"]["revision"]
        del r["canonical"]["dispositions"][0]["revision"]
        self.assertEqual(reconcile(r)["review"],"unknown")
    def test_no_shipping_path_even_with_positive_evidence(self):
        for row in fixtures():
            with self.subTest(case=row["name"]):
                self.assertEqual(reconcile(row)["next"],"read_only")

def compare(cases):
    return [dict(name=c["name"],original=c["key"],sources=c["sources"],boundary=c["note"],
                 baseline=baseline(c),reconciled=reconcile(c)) for c in cases]

def main(argv=None):
    p=argparse.ArgumentParser(description="Offline review replay; no network, mutation, approval or live guarantees")
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--omit-heldout",action="store_true",help="Show design cases only; does not affect tests")
    args=p.parse_args(argv)
    if args.self_test:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ReplayTests))
        return 0 if result.wasSuccessful() else 1
    rows=fixtures()
    if args.omit_heldout:
        rows=[r for r in rows if not r["name"].startswith("heldout_")]
    print(json.dumps(compare(rows),ensure_ascii=False,sort_keys=True,indent=2))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
