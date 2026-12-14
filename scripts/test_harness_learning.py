"""P6/P7 regression coverage for ledger aggregation and offline rule lifecycle."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from harness import Capability, TaskStore
from harness.observability import dashboard_stats
from learning.engine import extract, evaluate_candidate, approve, rollback
from router import route_task


class LearningAndStatsTests(unittest.TestCase):
    def test_failure_retransmission_is_deduped_and_dashboard_is_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            store = TaskStore(root, "task-a")
            store.create(run_id="run", base_commit="abc", initial_changes=[], policy_version="p",
                         capabilities={"cli": Capability("cli", "available")},
                         allowed_paths=["scripts/"])
            event = store.append_event("failure-1", "failure", {"code": "risk_floor_missed",
                                           "step": "route", "signal": "migration"})
            duplicate = store.append_event("failure-1", "failure", {"code": "different"})
            self.assertEqual(event["generation"], duplicate["generation"])
            store.append_event("failure-2", "failure", {"code": "risk_floor_missed",
                                  "step": "route", "signal": "migration"})
            before = (root / "task-a" / "state.json").read_bytes()
            stats = dashboard_stats(root)
            after = (root / "task-a" / "state.json").read_bytes()
            self.assertEqual(before, after)
            self.assertEqual(stats["failures"], {"risk_floor_missed": 2})
            self.assertIsNone(stats["cost_usd"])

    def test_candidate_requires_replay_explicit_approval_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task_root = root / "docs" / "task-id"
            store = TaskStore(task_root, "task-a")
            store.create(run_id="run", base_commit="abc", initial_changes=[], policy_version="p",
                         capabilities={}, allowed_paths=["scripts/"])
            for event_id in ("f1", "f2"):
                store.append_event(event_id, "failure", {"code": "risk_floor_missed",
                                   "step": "route", "signal": "migration"})
            candidate_file = root / "candidate.json"
            result = extract(task_root, candidate_file)
            self.assertEqual(len(result["candidates"]), 1)
            candidate = result["candidates"][0]
            self.assertEqual(candidate["kind"], "risk_floor")
            evaluation = evaluate_candidate(candidate_file)
            self.assertEqual(evaluation["status"], "PASSED")
            approved = approve(candidate_file, candidate["id"], task_root, approved_by="operator")
            self.assertEqual(approved["status"], "approved")
            rule_file = task_root / ".learning" / "approved-rules.json"
            rules = json.loads(rule_file.read_text(encoding="utf-8"))["rules"]
            self.assertEqual(route_task("ordinary maintenance", learned_rules=rules)["tier"], "S")
            self.assertEqual(route_task("migration refactor", learned_rules=rules)["tier"], "L")
            self.assertEqual(rollback(task_root)["status"], "rolled_back")
            self.assertEqual(json.loads(rule_file.read_text(encoding="utf-8"))["rules"], [])

    def test_unapproved_or_unbounded_candidate_cannot_be_applied(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task_root = root / "tasks"
            candidate = root / "candidate.json"
            candidate.write_text(json.dumps({"candidate_id": "c1", "candidates": [{
                "id": "arbitrary", "kind": "shell", "rule": {"trigger": "x"}}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "pass replay evaluation"):
                approve(candidate, "arbitrary", task_root, approved_by="operator")
            self.assertFalse((task_root / ".learning" / "approved-rules.json").exists())

    def test_merge_and_deprecation_require_replay_and_are_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            task_root = root / "docs" / "task-id"
            learning_dir = task_root / ".learning"
            learning_dir.mkdir(parents=True)
            rules_path = learning_dir / "approved-rules.json"
            rules_path.write_text(json.dumps({"schema_version": 1, "rules": [{
                "id": "migration-rule", "trigger": "migration", "risk_floor": "L",
                "approved_by": "operator", "candidate_id": "prior"}]}), encoding="utf-8")
            store = TaskStore(task_root, "task-a")
            store.create(run_id="run", base_commit="abc", initial_changes=[], policy_version="p",
                         capabilities={}, allowed_paths=["scripts/"])
            for event_id, code, extra in (("f1", "risk_floor_missed", {"signal": "migration"}),
                                          ("f2", "risk_floor_missed", {"signal": "migration"})):
                store.append_event(event_id, "failure", {"code": code, "step": "route", **extra})
            candidate_file = learning_dir / "candidates.json"
            candidates = extract(task_root, candidate_file)["candidates"]
            merge = next(item for item in candidates if item["kind"] == "merge")
            evaluation = evaluate_candidate(candidate_file)
            self.assertEqual(evaluation["status"], "PASSED")
            self.assertEqual(approve(candidate_file, merge["id"], task_root,
                                     approved_by="operator")["action"], "merge")
            current = json.loads(rules_path.read_text(encoding="utf-8"))["rules"]
            self.assertIn(merge["id"], current[0]["merged_candidate_ids"])

            for event_id in ("d1", "d2"):
                store.append_event(event_id, "failure", {"code": "rule_deprecation_recommended",
                                      "step": "batch_review", "rule_id": "migration-rule"})
            candidate_file = learning_dir / "deprecations.json"
            candidates = extract(task_root, candidate_file)["candidates"]
            deprecate = next(item for item in candidates if item["kind"] == "deprecate")
            evaluation = evaluate_candidate(candidate_file)
            self.assertEqual(evaluation["status"], "PASSED")
            self.assertEqual(approve(candidate_file, deprecate["id"], task_root,
                                     approved_by="operator")["action"], "deprecate")
            self.assertEqual(json.loads(rules_path.read_text(encoding="utf-8"))["rules"], [])

    def test_replay_rejects_rules_that_promote_normal_counterexamples(self):
        with tempfile.TemporaryDirectory() as temp:
            candidate = Path(temp) / "broad.json"
            candidate.write_text(json.dumps({"candidate_id": "broad-1", "candidates": [{
                "id": "too-broad", "kind": "risk_floor", "rule": {
                    "risk_floor": "L", "trigger": "change"}}]}), encoding="utf-8")
            result = evaluate_candidate(candidate)
            self.assertEqual(result["status"], "FAILED")
            self.assertTrue(result["results"][0]["false_positives"])

    def test_replay_rejects_rules_that_promote_normal_counterexamples(self):
        with tempfile.TemporaryDirectory() as temp:
            candidate = Path(temp) / "broad.json"
            candidate.write_text(json.dumps({"candidate_id": "broad-1", "candidates": [{
                "id": "too-broad", "kind": "risk_floor", "rule": {
                    "risk_floor": "L", "trigger": "change"}}]}), encoding="utf-8")
            result = evaluate_candidate(candidate)
            self.assertNotEqual(result["status"], "PASSED")
            self.assertTrue(result["results"][0]["false_positives"])


if __name__ == "__main__":
    unittest.main()
