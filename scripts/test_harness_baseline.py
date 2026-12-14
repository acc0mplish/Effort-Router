"""P0 guardrails for the frozen current-policy baseline cases."""
from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class BaselineFixtureTests(unittest.TestCase):
    def test_policy_cases_are_unique_and_have_explicit_expected_outcomes(self):
        fixture = json.loads((ROOT / "scripts/fixtures/policy-baseline.json").read_text(
            encoding="utf-8"))
        cases = fixture["cases"]
        self.assertGreaterEqual(len(cases), 10)
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        for case in cases:
            self.assertTrue(case["request"])
            self.assertIn(case["expected_tier"], {"S", "M", "L", "XL", "unverified"})
            self.assertTrue(case["required"])

    def test_policy_baseline_covers_existing_risk_floors_and_completion_blocks(self):
        fixture = json.loads((ROOT / "scripts/fixtures/policy-baseline.json").read_text(
            encoding="utf-8"))
        cases = {case["id"]: case for case in fixture["cases"]}
        for case_id in ("auth-change", "permission-change", "migration-change", "ci-gate-change"):
            self.assertEqual(cases[case_id]["expected_tier"], "L")
        self.assertEqual(cases["xl-core"]["expected_tier"], "XL")
        self.assertEqual(cases["no-start-finish"]["expected_tier"], "unverified")
        self.assertEqual(cases["missing-test-run"]["expected_tier"], "unverified")


if __name__ == "__main__":
    unittest.main()
