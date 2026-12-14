"""P1 persistence, idempotency, conflict, and recovery contracts."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import Capability, HarnessError, TaskStore, recover_task
from harness import state as harness_state


class TaskStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = TaskStore(self.tmp.name, "task-1")
        self.state = self.store.create(
            run_id="run-1", base_commit="abc123", initial_changes=["README.md"],
            policy_version="p1", capabilities={
                "edit_hook": Capability("edit_hook", "unknown"),
                "cli": Capability("cli", "available", "manual invocation tested"),
            }, allowed_paths=["README.md"], requirements=["R1"],
        )

    def test_create_persists_start_contract_and_unknown_capabilities(self):
        stored = self.store.load()
        self.assertEqual(stored["generation"], 1)
        self.assertEqual(stored["status"], "active")
        self.assertEqual(stored["capabilities"]["edit_hook"]["status"], "unknown")
        self.assertEqual(stored["initial_changes"], ["README.md"])

    def test_event_is_atomic_versioned_and_idempotent(self):
        once = self.store.append_event("e1", "failure", {"code": "test_failed"})
        twice = self.store.append_event("e1", "failure", {"code": "different"})
        self.assertEqual(once["generation"], 2)
        self.assertEqual(twice["generation"], 2)
        self.assertEqual(len(twice["events"]), 1)
        self.assertEqual(twice["events"][0]["payload"]["code"], "test_failed")
        self.assertEqual(twice["status"], "blocked")

    def test_failed_atomic_replace_preserves_previous_generation(self):
        with patch.object(harness_state.os, "replace", side_effect=OSError("simulated stop")):
            with self.assertRaisesRegex(OSError, "simulated stop"):
                self.store.append_event("e1", "changed", {"paths": ["README.md"]})
        current = self.store.load()
        self.assertEqual(current["generation"], 1)
        self.assertEqual(current["events"], [])
        self.assertEqual(list(self.store.path.parent.glob(".harness-state-*")), [])

    def test_generation_conflict_does_not_overwrite_newer_state(self):
        self.store.append_event("e1", "changed", {"paths": ["README.md"]})
        with self.assertRaisesRegex(HarnessError, "generation conflict"):
            self.store.update({"tier": "M"}, expected_generation=1)
        self.assertEqual(self.store.load()["tier"], "unknown")

    def test_immutable_fields_cannot_be_changed_through_projection_api(self):
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.store.update({"events": []}, expected_generation=1)
        with self.assertRaisesRegex(ValueError, "finish event"):
            self.store.update({"status": "verified"}, expected_generation=1)

    def test_recovery_requires_matching_identity_fingerprint_and_policy(self):
        self.store.update({"change_fingerprint": "same"}, expected_generation=1)
        ok = recover_task(self.store, run_id="run-1", current_fingerprint="same",
                          policy_version="p1", required_requirements=["R1"])
        self.assertTrue(ok.recoverable)
        stale = recover_task(self.store, run_id="run-1", current_fingerprint="changed",
                             policy_version="p1", required_requirements=["R1"])
        self.assertEqual(stale.reason, "change_fingerprint_changed")
        policy = recover_task(self.store, run_id="run-1", current_fingerprint="same",
                              policy_version="p2", required_requirements=["R1"])
        self.assertEqual(policy.reason, "policy_version_changed")
        wrong_run = recover_task(self.store, run_id="other", current_fingerprint="same",
                                 policy_version="p1", required_requirements=["R1"])
        self.assertEqual(wrong_run.reason, "run_id_mismatch")

    def test_missing_start_cannot_recover(self):
        missing = TaskStore(self.tmp.name, "missing")
        result = recover_task(missing, run_id="run-1", current_fingerprint="x",
                              policy_version="p1", required_requirements=[])
        self.assertFalse(result.recoverable)
        self.assertEqual(result.reason, "task start record is missing")

    def test_truncated_state_is_rejected_as_unverified(self):
        self.store.path.write_text("{", encoding="utf-8")
        result = recover_task(self.store, run_id="run-1", current_fingerprint="x",
                              policy_version="p1", required_requirements=[])
        self.assertFalse(result.recoverable)
        self.assertEqual(result.reason, "task state is unreadable")

    def test_unlinked_evidence_does_not_restore_completion(self):
        self.store.update({"evidence_event_id": "lost", "change_fingerprint": "same"},
                          expected_generation=1)
        result = recover_task(self.store, run_id="run-1", current_fingerprint="same",
                              policy_version="p1", required_requirements=["R1"])
        self.assertEqual(result.reason, "unlinked_evidence")


if __name__ == "__main__":
    unittest.main()
