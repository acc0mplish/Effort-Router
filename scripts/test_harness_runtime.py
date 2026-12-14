"""P2/P4/P5 deterministic runtime policy and evidence tests."""
from __future__ import annotations
import os
import sys
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from router import route_task
from harness.evidence import evaluate
from harness.scope import check_scope, snapshot
from harness.impact import analyze
from harness.contracts import check_contracts
from harness.test_selector import select_tests
import run_harness
import worker_supervision

class RouterTests(unittest.TestCase):
    def test_router_promotes_risk_and_legacy_delegates(self):
        legacy = run_harness.legacy_route_task("change authentication behavior", ["auth.py"])
        opted_in = route_task("change authentication behavior", ["auth.py"])
        self.assertEqual(legacy["tier"], "S")
        self.assertEqual(opted_in["tier"], "L")
        self.assertEqual(legacy["model"]["source"], "legacy_main_session")

    def test_frozen_baseline_routes_and_decisions(self):
        cases = [
            ("README typo only", ["README.md"], "S", False, False),
            ("Change one local calculation", ["scripts/calc.py"], "S", False, False),
            ("Extract existing logic across two files; keep external contract", ["src/a.py", "src/b.py"], "M", False, False),
            ("Change authentication behavior", ["src/auth.py"], "L", True, True),
            ("Change authorization behavior", ["src/authz.py"], "L", True, True),
            ("Change a database migration", ["db/migration.sql"], "L", True, True),
            ("Change a CI gate", [".github/workflows/ci.yml"], "L", True, True),
            ("Change XL core behavior", ["src/core.py"], "XL", True, True),
        ]
        for request, paths, tier, plan, adversarial in cases:
            with self.subTest(request=request):
                result = route_task(request, paths, explicit_tier=tier if tier == "XL" else None,
                                    size="M" if request.startswith("Extract") else None)
                self.assertEqual(result["tier"], tier)
                self.assertEqual(result["decisions"]["plan"], plan)
                self.assertEqual(result["decisions"]["adversarial_review"], adversarial)
                self.assertFalse(result["decisions"]["agent_calls_authorized"])
                self.assertFalse(result["decisions"]["full_graph"])

    def test_m_optional_decisions_are_independent(self):
        plan = route_task("Extract logic with sequence dependency", size="M")
        review = route_task("Extract logic; external compatibility review", size="M")
        both = route_task("Sequence dependency and external compatibility review", size="M")
        for actual, expected in ((plan, (True, False)), (review, (False, True)), (both, (True, True))):
            self.assertEqual((actual["decisions"]["plan"], actual["decisions"]["adversarial_review"]), expected)

    def test_unresolved_risk_promotes_and_never_auto_lowers(self):
        self.assertEqual(route_task("small edit", size="S", resolved_risk="UNKNOWN")["tier"], "L")
        self.assertEqual(route_task("change auth", size="XL")["tier"], "XL")

    def test_actual_changed_content_lines_and_file_count_recompute_tier(self):
        self.assertEqual(route_task("small edit", ["a.py", "b.py"])["tier"], "M")
        self.assertEqual(route_task("small edit", [f"{n}.py" for n in range(10)])["tier"], "M")
        self.assertEqual(route_task("small edit", [f"{n}.py" for n in range(11)])["tier"], "L")
        self.assertEqual(route_task("small edit", ["src/check.py"],
                                    changed_text="def check_access_control(): pass")["tier"], "L")
        self.assertEqual(route_task("small edit", ["one.py"], changed_lines=1001)["tier"], "L")
        self.assertEqual(route_task("small edit", ["a.py", "b.py"], explicit_tier="S")["tier"], "M")
        self.assertEqual(route_task("authentication behavior", ["auth.py"], explicit_tier="S")["tier"], "L")

    def test_learned_xl_floor_and_non_codex_model_mapping(self):
        learned = [{"id": "strict-review", "trigger": "sensitive", "risk_floor": "XL"}]
        self.assertEqual(route_task("sensitive change", learned_rules=learned)["tier"], "XL")
        result = route_task("small edit", platform="gemini")
        self.assertIsNone(result["model"]["model"])
        self.assertFalse(result["model"]["available"])


class ScopeAndEvidenceTests(unittest.TestCase):
    def test_scope_requires_explicit_allowlist_and_detects_escape(self):
        self.assertEqual(check_scope([], ["README.md"])["status"], "scope_violation")
        self.assertEqual(check_scope(["scripts/"], ["scripts/a.py"])["status"], "allowed")
        self.assertEqual(check_scope(["scripts/"], ["README.md"])["outside"], ["README.md"])

    def test_evidence_has_all_six_states_and_zero_tests_is_not_pass(self):
        fp = "same"
        result = evaluate(["missing", "fail", "stale", "incomplete", "unavailable", "passed"], {
            "fail": {"status": "FAILED", "fingerprint": fp},
            "stale": {"status": "PASSED", "fingerprint": "old"},
            "incomplete": {"status": "INCOMPLETE", "fingerprint": fp},
            "unavailable": {"status": "UNAVAILABLE", "fingerprint": fp},
            "passed": {"status": "PASSED", "fingerprint": fp}}, current_fingerprint=fp,
            started=True, scope_ok=True, mandatory_stages=["plan"], completed_stages=[])
        self.assertEqual([result["requirements"][key]["status"] for key in
                          ("missing", "fail", "stale", "incomplete", "unavailable", "passed")],
                         ["NOT_RUN", "FAILED", "STALE", "INCOMPLETE", "UNAVAILABLE", "PASSED"])
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(run_harness._test_status(0, "Ran 0 tests in 0.0s\n\nOK"), ("INCOMPLETE", 0))
        self.assertEqual(run_harness._test_status(0, "Ran 4 tests in 0.1s\n\nOK"), ("PASSED", 4))
        self.assertEqual(run_harness._test_status(1, "Ran 4 tests\nFAILED"), ("FAILED", 4))
        self.assertEqual(run_harness._test_status(0, "Ran 2 tests (2 skipped) in 0.1s\nOK"), ("INCOMPLETE", 2))
        self.assertEqual(run_harness._test_status(0, "done"), ("INCOMPLETE", None))
        self.assertEqual(run_harness._test_status(0, "No errors", ["npx", "tsc", "--noEmit"]),
                         ("INCOMPLETE", None))
        rust = ("test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n"
                "test result: ok. 3 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out\n")
        self.assertEqual(run_harness._test_status(0, rust, ["cargo", "test"]), ("PASSED", 5))
        go = ('{"Action":"run","Test":"TestOne"}\n'
              '{"Action":"pass","Test":"TestOne","Elapsed":0.01}\n'
              '{"Action":"pass","Package":"example/pkg"}\n')
        self.assertEqual(run_harness._test_status(0, go, ["go", "test", "-json", "./..."]),
                         ("PASSED", 1))
        failed_go = ('{"Action":"run","Test":"TestOne"}\n'
                     '{"Action":"run","Test":"TestTwo"}\n'
                     '{"Action":"fail","Test":"TestTwo"}\n')
        self.assertEqual(run_harness._test_status(1, failed_go, ["go", "test", "-json", "./..."]),
                         ("FAILED", 2))
        self.assertEqual(run_harness._test_status(0, "ok example/pkg 0.01s",
                                                  ["go", "test", "./..."]), ("INCOMPLETE", None))

    def test_profiles_find_repository_python_tests_and_contracts(self):
        impact = analyze(ROOT, ["scripts/router/policy.py", "scripts/test_harness_runtime.py"], "S")
        self.assertIn("python", impact["profiles"])
        self.assertIn("scripts/test_harness_runtime.py", impact["related_tests"])
        self.assertTrue(check_contracts(analyze(ROOT, ["pyproject.toml"], "M"))["changed_contract_candidates"])
        selection = select_tests(ROOT, impact, "S")
        self.assertTrue(selection["commands"])
        self.assertEqual(selection["commands"][0]["reason"], "local_related_tests")

    def test_unsupported_language_is_unknown_and_keeps_fallback_unavailable(self):
        impact = analyze(ROOT, ["native/engine.c"], "S")
        self.assertEqual(impact["risk"], "UNKNOWN")
        self.assertEqual(impact["impact"], "repository")
        self.assertEqual(select_tests(ROOT, impact, "L")["status"], "unavailable")

    def test_document_only_cli_flow_and_existing_state_preservation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            (root / "README.md").write_text("before\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    started = run_harness.main(["start", "doc-task", "Fix a README typo", "--allow", "README.md"])
                self.assertEqual(started, 0)
                (root / "README.md").write_text("after\n", encoding="utf-8")
                with redirect_stdout(StringIO()):
                    finished = run_harness.main(["finish", "doc-task", "--wording-compared"])
                self.assertEqual(finished, 0)
            state = (root / "docs/task-id/doc-task/state.json").read_text(encoding="utf-8")
            self.assertIn('"status": "verified"', state)
            self.assertIn('"policy": "router"', state)
            legacy = root / "docs/task-id/legacy/state.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text('{"phase":"implement","custom":"keep"}', encoding="utf-8")
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    status = run_harness.main(["start", "legacy", "any task", "--allow", "README.md"])
                self.assertEqual(status, 0)
            stored = __import__("json").loads(legacy.read_text(encoding="utf-8"))
            self.assertEqual((stored["phase"], stored["custom"]), ("implement", "keep"))
            self.assertIn("execution_harness", stored)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "no-op", "README typo",
                                                       "--allow", "README.md"]), 0)
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "no-op", "--wording-compared"]), 1)
                self.assertEqual(json.loads(output.getvalue())["requirements"]["changes"]["status"],
                                 "INCOMPLETE")

    def test_cli_finish_without_start_is_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(run_harness, "ROOT", Path(directory)):
                self.assertEqual(run_harness.main(["finish", "missing"]), 2)

    def test_finish_is_blocked_by_supervision_flag_then_rechecks_after_ack(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            (root / "README.md").write_text("before\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "supervised", "Fix README wording",
                                                       "--allow", "README.md"]), 0)
                (root / "README.md").write_text("after\n", encoding="utf-8")
                run_dir = root / "docs/task-id/supervised/codex-exec/worker-1"
                inbox = run_dir / "worker-supervision"
                run_dir.mkdir(parents=True)
                (run_dir / "codex.pid").write_text(json.dumps({"pid": 12345, "pgid": 12345}), encoding="utf-8")
                worker_supervision._append(inbox / "reports.jsonl", {
                    "run_id": "worker-1", "sequence": 1, "kind": "start",
                    "role": "implement-med", "pid": 12345, "timestamp_utc": "2026-12-14T00:00:00Z"})
                worker_supervision._append(inbox / "reports.jsonl", {
                    "run_id": "worker-1", "sequence": 2, "kind": "final", "status": "completed",
                    "role": "implement-med", "pid": 12345, "timestamp_utc": "2026-12-14T00:01:00Z"})
                worker_supervision._append(inbox / "events.jsonl", {
                    "run_id": "worker-1", "event_id": "worker-1:1",
                    "kind": "supervisor_started", "flags": [], "timestamp_utc": "2026-12-14T00:00:00Z"})
                worker_supervision._append(inbox / "events.jsonl", {
                    "run_id": "worker-1", "event_id": "worker-1:2",
                    "kind": "supervisor_tick", "flags": ["worktree_stalled"],
                    "timestamp_utc": "2026-12-14T00:01:00Z"})
                worker_supervision._append(inbox / "events.jsonl", {
                    "run_id": "worker-1", "event_id": "worker-1:3",
                    "kind": "supervisor_stopped", "flags": [],
                    "timestamp_utc": "2026-12-14T00:02:00Z"})
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "supervised", "--wording-compared"]), 1)
                self.assertEqual(json.loads(output.getvalue())["status"], "supervision_review_required")
                ack = subprocess.run([sys.executable, str(ROOT / "scripts/worker_supervision.py"), "ack",
                                      "--task-dir", str(root / "docs/task-id/supervised"),
                                      "--run-id", "worker-1", "--event-id", "worker-1:2",
                                      "--decision", "resolved", "--reason", "Reviewed and resolved"],
                                     capture_output=True, text=True)
                self.assertEqual(ack.returncode, 0, ack.stderr)
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["finish", "supervised", "--wording-compared"]), 0)

    def test_acknowledged_generic_worker_artifacts_do_not_escape_readme_scope_without_gitignore(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            (root / "README.md").write_text("before\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            task_dir = root / "docs/task-id/demo"
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "demo", "Fix README typo",
                                                       "--allow", "README.md"]), 0)
                (root / "README.md").write_text("after\n", encoding="utf-8")
                env = os.environ.copy()
                env["EFFORT_ROUTER_WORKER_REPORT_INTERVAL"] = "0.15"
                worker = subprocess.run([sys.executable, str(ROOT / "scripts/worker_supervision.py"), "run",
                                         "--task-dir", str(task_dir), "--workdir", str(root),
                                         "--role", "test", "--", sys.executable, "-c",
                                         "import time; time.sleep(1)"], cwd=root, env=env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(worker.returncode, 1, worker.stderr)
                check = worker_supervision.check_task(task_dir)
                self.assertEqual(len(check["pending_alerts"]), 1, check)
                alert = check["pending_alerts"][0]
                ack = subprocess.run([sys.executable, str(ROOT / "scripts/worker_supervision.py"), "ack",
                                      "--task-dir", str(task_dir), "--run-id", alert["run_id"],
                                      "--event-id", alert["event_id"], "--decision", "resolved",
                                      "--reason", "Reviewed inactivity; README change is complete"],
                                     capture_output=True, text=True)
                self.assertEqual(ack.returncode, 0, ack.stderr)
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "demo", "--wording-compared"]), 0)
                result = json.loads(output.getvalue())
                self.assertEqual(result["status"], "verified")
                self.assertEqual(result["scope"]["outside"], [])
                self.assertEqual(result["scope"]["actual_paths"], ["README.md"])

    def test_cli_script_uses_project_cwd_and_runs_local_tests_end_to_end(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "scripts" / "foo.py").write_text("def value(): return 1\n", encoding="utf-8")
            (root / "scripts" / "test_foo.py").write_text(
                "import unittest\nfrom scripts.foo import value\n"
                "class TestFoo(unittest.TestCase):\n def test_value(self): self.assertEqual(value(), 2)\n",
                encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "scripts"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            cli = Path(run_harness.__file__).resolve()
            started = subprocess.run([sys.executable, str(cli), "start", "end-to-end", "local test edit",
                                      "--allow", "scripts/foo.py"], cwd=root, text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
            source = root / "scripts" / "foo.py"
            source.write_text("def value(): return 2\n", encoding="utf-8")
            finished = subprocess.run([sys.executable, str(cli), "finish", "end-to-end", "--run-tests"],
                                      cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(finished.returncode, 0, finished.stdout + finished.stderr)
            state = json.loads((root / "docs/task-id/end-to-end/state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["execution_harness"]["evidence"]["tests"]["status"], "PASSED")
            self.assertTrue((root / "docs/task-id/end-to-end/state.json").is_file())

    def test_before_edit_checks_proposed_scope_and_finish_recomputes_content_risk(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "check.py").write_text("def check(): return True\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "src/check.py"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "scope-task", "small code edit",
                                                       "--allow", "src/"]), 0)
                output = StringIO()
                with redirect_stdout(output):
                    result = run_harness.main(["before-edit", "scope-task", "--proposed",
                                               ".github/workflows/ci.yml"])
                self.assertEqual(result, 1)
                self.assertIn("scope_violation", output.getvalue())
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "risk-task", "small code edit",
                                                       "--allow", "src/check.py", "--policy", "router"]), 0)
                (root / "src" / "check.py").write_text(
                    "def check_access_control(): return True\n", encoding="utf-8")
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "risk-task"]), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["tier"], "L")
                stored = run_harness._store("risk-task").load()
                self.assertIn("authorization", stored["route"]["risk"]["signals"])

    def test_legacy_finish_uses_actual_diff_to_block_high_risk_s_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src").mkdir()
            source = root / "src" / "worker.py"
            source.write_text("def run(): return True\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "src"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "legacy-risk", "small helper edit", "--policy", "legacy",
                                                       "--allow", "src/worker.py"]), 0)
                source.write_text("def run(): return check_access_control()\n", encoding="utf-8")
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "legacy-risk"]), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["tier"], "L")
                self.assertNotEqual(result["status"], "verified")

    def test_late_m_promotion_keeps_conditional_plan_stage_mandatory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            src = root / "src"
            src.mkdir()
            for name in ("a.py", "b.py"):
                (src / name).write_text("value = 1\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "src"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "late-m", "implementation order sequence dependency",
                                                       "--allow", "src/", "--policy", "router"]), 0)
                (src / "a.py").write_text("value = 2\n", encoding="utf-8")
                (src / "b.py").write_text("value = 2\n", encoding="utf-8")
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "late-m"]), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["tier"], "M")
                self.assertIn("plan", result["missing_mandatory_stages"])

    def test_preexisting_dirty_file_reverted_after_start_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / "README.md"
            file.write_text("committed\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            file.write_text("pre-existing local edit\n", encoding="utf-8")
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "revert-task", "README wording",
                                                       "--allow", "README.md"]), 0)
                file.write_text("committed\n", encoding="utf-8")
                state = run_harness._store("revert-task").load()
                paths = run_harness._task_changes("revert-task", state["base_commit"],
                                                  state["initial_snapshot"])
                self.assertEqual(paths, ["README.md"])

    def test_finish_executes_every_selected_command_and_records_each_result(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "calc.py"
            source.write_text("value = 1\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "calc.py"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "multi-command", "local change",
                                                       "--allow", "calc.py"]), 0)
                source.write_text("value = 2\n", encoding="utf-8")
                selection = {"status": "selected", "commands": [
                    {"command": ["python3", "-c", "print('Ran 1 tests in 0.01s')"]},
                    {"command": ["python3", "-c", "print('Ran 2 tests in 0.01s')"]}],
                    "reason": "focused_test"}
                with patch.object(run_harness, "select_tests", return_value=selection):
                    output = StringIO()
                    with redirect_stdout(output):
                        self.assertEqual(run_harness.main(["finish", "multi-command", "--run-tests"]), 0)
                result = json.loads(output.getvalue())
                tests = result["requirements"]["tests"]
                self.assertEqual(tests["status"], "PASSED")
                self.assertEqual(tests["selected_count"], 2)
                self.assertEqual(tests["executed_count"], 2)
                self.assertEqual([command["tests_run"] for command in tests["commands"]], [1, 2])

    def test_stage_attestations_require_refs_and_bind_to_run_fingerprints(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "auth.py"
            source.write_text("def authenticate(user): return bool(user)\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "auth.py"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "stage-task", "Authentication behavior",
                                                       "--allow", "auth.py", "--allow",
                                                       "docs/task-id/stage-task/", "--policy", "router"]), 0)
                plan = root / "docs/task-id/stage-task/plan.md"
                plan.parent.mkdir(parents=True, exist_ok=True)
                plan.write_text("Plan: preserve existing authentication behavior.\n", encoding="utf-8")
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["attest-stage", "stage-task", "plan",
                                                       "docs/task-id/stage-task/plan.md"]), 0)
                source.write_text("def authenticate(user): return user is not None\n", encoding="utf-8")
                (root / "docs/task-id/stage-task/review.md").write_text(
                    "Reviewed authentication compatibility.\n", encoding="utf-8")
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(run_harness.main(["finish", "stage-task",
                                                       "--completed-stage", "adversarial_review=docs/task-id/stage-task/review.md"]), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["requirements"]["plan"]["status"], "PASSED")
                self.assertEqual(result["requirements"]["plan"]["evidence_ref"],
                                 "docs/task-id/stage-task/plan.md")
                self.assertEqual(result["requirements"]["adversarial_review"]["status"], "PASSED")
                self.assertEqual(result["requirements"]["adversarial_review"]["evidence_ref"],
                                 "docs/task-id/stage-task/review.md")

    def test_finish_marks_evidence_stale_if_a_test_changes_its_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "calc.py"
            source.write_text("value = 1\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Harness Test"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "calc.py"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
            with patch.object(run_harness, "ROOT", root):
                with redirect_stdout(StringIO()):
                    self.assertEqual(run_harness.main(["start", "stale-test", "local calculation",
                                                       "--allow", "calc.py"]), 0)
                source.write_text("value = 2\n", encoding="utf-8")
                command = ["python3", "-c", "from pathlib import Path; Path('calc.py').write_text('value = 3\\n'); print('Ran 1 tests in 0.01s')"]
                with patch.object(run_harness, "select_tests", return_value={
                    "status": "selected", "commands": [{"command": command}],
                    "reason": "mutating test"}):
                    output = StringIO()
                    with redirect_stdout(output):
                        self.assertEqual(run_harness.main(["finish", "stale-test", "--run-tests"]), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["requirements"]["tests"]["status"], "STALE")
                self.assertEqual(result["requirements"]["scope"]["status"], "STALE")




if __name__ == "__main__":
    unittest.main()
