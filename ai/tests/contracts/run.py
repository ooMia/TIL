#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T4 오프라인 계약 테스트 실행기 (ai/tests/contracts).

사용: python3 ai/tests/contracts/run.py [unittest 필터...]
종료 코드: 0 모두 통과(예상 실패 포함), 1 실패 있음, 2 준비 실패
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    loader = unittest.TestLoader()
    if argv:
        loader.testNamePatterns = argv
    try:
        suite = loader.discover(str(HERE), pattern="test_*.py", top_level_dir=str(HERE))
    except Exception as exc:  # noqa: BLE001 - 준비 실패는 2
        print("준비 실패: %s" % (exc,), file=sys.stderr)
        return 2
    if loader.errors:
        for err in loader.errors:
            print(err, file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
    xfail = len(result.expectedFailures)
    unexpected = len(result.unexpectedSuccesses)
    failed = len(result.failures) + len(result.errors)
    total = result.testsRun
    passed = total - failed - xfail - unexpected
    print()
    print(
        "통과 %d, 예상 실패 %d, 실패 %d, 예상 밖 성공 %d" % (passed, xfail, failed, unexpected)
    )
    if unexpected:
        print("알림: 예상 밖 성공은 보완 가드가 구현된 신호다 — 해당 expectedFailure 표식을 제거한다.")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
