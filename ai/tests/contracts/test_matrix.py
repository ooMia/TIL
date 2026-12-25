# -*- coding: utf-8 -*-
"""매트릭스 선언과 실제 테스트 클래스 수를 대조한다.

설계 정본 §5·§6 의 집계(공통 6계약 × 18묶음 = 75건, 옵션 B 4항목 × 7묶음 = 28검사)와
`matrix.py` 선언, `test_k_contracts.py`·`test_option_b.py` 의 테스트 메서드 수가 모두 같아야 한다.
"""
from __future__ import annotations

import inspect
import re
import unittest
from collections import Counter
from pathlib import Path

import matrix
import test_k_contracts
import test_option_b
from harness import CONTRACTS_DIR


def _classes(module, attr):
    out = []
    for _name, obj in inspect.getmembers(module, inspect.isclass):
        if obj.__module__ == module.__name__ and hasattr(obj, attr):
            out.append(obj)
    return out


class MatrixTests(unittest.TestCase):
    def test_matrix_counts_match_design(self):
        self.assertEqual(len(matrix.MATRIX), 18)
        instances = matrix.contract_instances()
        self.assertEqual(len(instances), matrix.EXPECTED_CONTRACT_TOTAL)
        per = Counter(contract for _bundle, contract in instances)
        self.assertEqual(dict(per), matrix.EXPECTED_PER_CONTRACT)
        self.assertEqual(set(per), set(matrix.K_CONTRACTS))
        statuses = Counter(row[3] for row in matrix.MATRIX)
        self.assertEqual(dict(statuses), matrix.EXPECTED_OPTION_B)
        self.assertEqual(len(matrix.option_b_bundles()), 7)
        self.assertEqual(len(matrix.option_b_bundles()) * len(matrix.OPTION_B_ITEMS), matrix.EXPECTED_OPTION_B_CHECKS)

    def test_k_test_classes_match_matrix(self):
        classes = _classes(test_k_contracts, "BUNDLE_ID")
        by_id = {c.BUNDLE_ID: c for c in classes}
        self.assertEqual(set(by_id), {row[0] for row in matrix.MATRIX})
        total = 0
        for bundle_id, _label, contracts, _status, _doc in matrix.MATRIX:
            cls = by_id[bundle_id]
            self.assertEqual(tuple(cls.CONTRACTS), tuple(contracts), bundle_id)
            methods = [n for n in dir(cls) if n.startswith("test_k")]
            self.assertEqual(len(methods), len(contracts), (bundle_id, methods))
            # 메서드 이름의 계약 번호 집합이 선언과 같다
            got = {re.match(r"test_(k\d+)", n).group(1).upper().replace("K", "K-") for n in methods}
            self.assertEqual(got, set(contracts), (bundle_id, got))
            total += len(methods)
        self.assertEqual(total, matrix.EXPECTED_CONTRACT_TOTAL)

    def test_option_b_classes_match_matrix(self):
        classes = _classes(test_option_b, "OPTION_B_ID")
        by_id = {c.OPTION_B_ID: c for c in classes}
        expected = {row[0]: row[3] for row in matrix.MATRIX if row[3] != "none"}
        self.assertEqual(set(by_id), set(matrix.option_b_bundles()))
        total = 0
        for bundle_id, status in expected.items():
            cls = by_id[bundle_id]
            self.assertEqual(cls.OPTION_B_STATUS, status, bundle_id)
            methods = [n for n in dir(cls) if n.startswith("test_b")]
            self.assertEqual(len(methods), 4, (bundle_id, methods))
            total += len(methods)
        self.assertEqual(total, matrix.EXPECTED_OPTION_B_CHECKS)

    def test_no_legacy_owner_marker_in_contract_sources(self):
        marker = "oomia" + "-dev"
        hits = []
        for path in CONTRACTS_DIR.rglob("*"):
            if path.is_file() and path.suffix in (".py", ".sh", ".md", ".json"):
                if marker in path.read_text(encoding="utf-8", errors="replace"):
                    hits.append(path.relative_to(CONTRACTS_DIR).as_posix())
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
