"""Read-only dashboard statistics contract for local harness task records."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness.observability import dashboard_stats


class HarnessStatsTests(unittest.TestCase):
    def test_aggregates_tiers_statuses_failures_without_event_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "task-1"
            state_dir.mkdir()
            (state_dir / "state.json").write_text(json.dumps({
                "execution_harness": {
                    "run_id": "run-1", "tier": "S", "status": "blocked",
                    "events": [{"kind": "failure", "payload": {
                        "code": "verification_failed", "output": "private command output"}}],
                },
            }), encoding="utf-8")
            result = dashboard_stats(Path(tmp))
            self.assertEqual(result["tasks"], 1)
            self.assertEqual(result["tiers"], {"S": 1})
            self.assertEqual(result["statuses"], {"blocked": 1})
            self.assertEqual(result["failures"], {"verification_failed": 1})
            self.assertIsNone(result["cost_usd"])
            self.assertEqual(result["cost_status"], "unknown_without_usage_evidence")
            self.assertNotIn("output", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
