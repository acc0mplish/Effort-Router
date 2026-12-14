#!/usr/bin/env python3
"""Local task router and verification harness. No model calls."""

import sys

# Avoid probing a cross-filesystem scripts directory for every stdlib import.
if __name__ == "__main__" and sys.path and not getattr(sys.flags, "safe_path", False):
    _script_dir = sys.path.pop(0)

import argparse
import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

def _project_root() -> Path:
    cwd = Path.cwd()
    if (cwd / ".git").exists() and not (os.getenv("GIT_DIR") or os.getenv("GIT_WORK_TREE")):
        return cwd
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=Path.cwd(),
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 else Path.cwd().resolve()

ROOT = _project_root()


# The checkout can be on a high-latency shared drive. Resolve only our own
# modules, without a directory scan or bytecode-cache probes on every import.
if __name__ == "__main__":
    from importlib.machinery import ModuleSpec, SourceFileLoader
    from importlib.util import spec_from_file_location

    class _LocalSource(SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    class _HarnessImports:
        root = globals().get("_script_dir") or os.path.dirname(os.path.realpath(__file__))
        packages = {"harness", "learning", "router"}
        modules = {"intake_gate", "worker_registry", "worker_supervision"}

        @classmethod
        def find_spec(cls, fullname, path=None, target=None):
            if fullname.split(".", 1)[0] not in cls.packages and fullname not in cls.modules:
                return None
            name = fullname.replace(".", os.sep)
            if fullname in cls.packages:
                # The CLI imports concrete modules, not the public re-export facades.
                spec = ModuleSpec(fullname, loader=None, is_package=True)
                spec.submodule_search_locations = [os.path.join(cls.root, name)]
                return spec
            source = os.path.join(cls.root, name + ".py")
            return spec_from_file_location(fullname, source, loader=_LocalSource(fullname, source))

    sys.meta_path.insert(0, _HarnessImports)

from router.policy import route_task as _route_task
from router.policy import classify_risk
from harness.state import Capability, HarnessError, TaskStore
from harness.scope import working_tree, check_scope, git, snapshot, task_changes


def select_tests(*args, **kwargs):
    from harness.test_selector import select_tests as select
    return select(*args, **kwargs)


def _generated(path):
    if not path.startswith("docs/task-id/") or ("/codex-exec/" not in path and not path.endswith("/worker-runs.jsonl")):
        return False
    import worker_supervision
    return worker_supervision._is_generated(path, ROOT)


POLICY_VERSION = "execution-layers-2026-12-14-v1"
LEGACY_POLICY_VERSION = "legacy-session-routing-v1"

def route_task(*args, **kwargs):
    rules_path = ROOT / "docs" / "task-id" / ".learning" / "approved-rules.json"
    try:
        document = json.loads(rules_path.read_text(encoding="utf-8"))
        rules = document.get("rules", []) if isinstance(document, dict) else []
        if not isinstance(rules, list): rules = []
    except (OSError, json.JSONDecodeError):
        rules = []
    return _route_task(*args, learned_rules=rules, **kwargs)

def legacy_route_task(request: str, paths=(), *, size=None, platform="codex",
                      explicit_tier=None, changed_text="", changed_lines=None, **_kwargs):
    """Represent existing main-session routing without activating new risk rules."""
    tier = explicit_tier if explicit_tier in {"S", "M", "L", "XL"} else (size or "S")
    return {"tier": tier, "requested_tier": tier,
            "risk": {"level": "UNKNOWN", "signals": [], "reason": "legacy_policy_delegates_to_main_session"},
            "changed_file_count": len(tuple(paths)), "changed_lines": changed_lines,
            "model": {"platform": platform, "model": None, "source": "legacy_main_session",
                      "available": False},
            "decisions": {"plan": tier in {"L", "XL"},
                          "adversarial_review": tier in {"L", "XL"},
                          "implementation_agent": False, "independent_review": tier == "XL",
                          "agent_calls_authorized": False, "full_graph": False},
            "reason": "legacy_main_session_routing"}

def _policy_route(policy: str, *args, **kwargs):
    return route_task(*args, **kwargs) if policy == "router" else legacy_route_task(*args, **kwargs)

def _store(task_id: str) -> TaskStore:
    return TaskStore(ROOT / "docs" / "task-id", task_id)

def _event_id() -> str:
    return str(uuid.uuid4())

def _task_changes(task_id: str, base: str, initial: dict) -> list[str]:
    owned = {f"docs/task-id/{task_id}/state.json",
             f"docs/task-id/{task_id}/.state.json.lock"}
    return [path for path in task_changes(ROOT, base, initial)
            if path not in owned and not _generated(path)]

def _diff_facts(paths: list[str], base: str) -> tuple[str, int]:
    result = subprocess.run(["git", "-C", str(ROOT), "diff", "--no-ext-diff", "--unified=0", base, "--", *paths],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise RuntimeError("could not inspect changed lines")
    text = result.stdout.decode("utf-8", "replace")
    changed_lines = sum(1 for line in text.splitlines()
                        if (line.startswith("+") and not line.startswith("+++")) or
                           (line.startswith("-") and not line.startswith("---")))
    tracked = set(git(ROOT, "--literal-pathspecs", "ls-files", "-z", "--", *paths).split("\0"))
    for name in paths:
        target = ROOT / name
        if name not in tracked and not target.is_symlink() and target.is_file():
            try:
                contents = target.read_text(encoding="utf-8")
                text += "\n" + contents
                changed_lines += len(contents.splitlines())
            except (OSError, UnicodeDecodeError):
                pass
    return text, changed_lines

def _requirements(paths: list[str], route: dict, previous: list[str] | None = None) -> list[str]:
    docs_only = bool(paths) and all(Path(path).suffix.lower() in {".md", ".rst", ".txt"} for path in paths)
    values = ["scope", "changes"] + (["wording_comparison"] if docs_only else ["impact", "contracts", "tests"])
    if route["decisions"]["plan"]: values.append("plan")
    if route["decisions"]["adversarial_review"]: values.append("adversarial_review")
    if route["decisions"]["independent_review"]: values.append("independent_review")
    return list(dict.fromkeys((previous or []) + values))

def _head():
    return git(ROOT, "rev-parse", "--verify", "HEAD").strip()

def _valid_stages(state: dict, current_fingerprint: str, head=None) -> list[str]:
    valid = []
    for stage, item in state.get("stage_attestations", {}).items():
        if stage != "plan":
            head = head or _head()
            if item.get("head") != head:
                continue
        expected = state.get("initial_fingerprint") if stage == "plan" else current_fingerprint
        if (item.get("attestation_id") and item.get("run_id") == state.get("run_id") and item.get("fingerprint") == expected
                and isinstance(item.get("evidence_ref"), str) and item["evidence_ref"].strip()):
            try:
                if _evidence_digest(item["evidence_ref"]) == item.get("evidence_sha256"):
                    valid.append(stage)
            except (OSError, ValueError):
                pass
    return valid

def _evidence_digest(reference: str) -> str:
    rel = Path(reference)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("evidence reference must be a safe project-relative file")
    target = ROOT / rel
    if target.is_symlink() or not target.is_file():
        raise ValueError("evidence reference must name an existing regular file")
    resolved = target.resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise ValueError("evidence reference escapes the project root") from exc
    return hashlib.sha256(target.read_bytes()).hexdigest()

def _print(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))

def _test_status(returncode: int, output: str, command: list[str] | None = None) -> tuple[str, int | None]:
    ran = 0
    skipped = 0
    observed = False
    unittest_summary = False
    for line in output.splitlines():
        if line.startswith("Ran "):
            try: ran = int(line.split()[1]); observed = unittest_summary = True
            except (ValueError, IndexError): pass
        match = re.search(r"test result: .*?(\d+) passed; (\d+) failed; (\d+) ignored", line)
        if match:
            ran += int(match.group(1)) + int(match.group(2))
            skipped += int(match.group(3))
            observed = True
        match = re.search(r"^(\d+) passing(?: \(.*\))?$", line.strip())
        if match:
            ran += int(match.group(1))
            observed = True
    joined_command = " ".join(command or [])
    if "go test" in joined_command:
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("Test") is None:
                continue
            if event.get("Action") == "run":
                ran += 1
                observed = True
            elif event.get("Action") == "skip":
                skipped += 1
                observed = True
            elif event.get("Action") in {"pass", "fail"}:
                observed = True
    if returncode:
        return "FAILED", ran if observed else None
    if not observed:
        return "INCOMPLETE", None
    if ran == 0:
        return "INCOMPLETE", ran
    if "go test" in joined_command and ran <= skipped:
        return "INCOMPLETE", ran
    if unittest_summary and ran <= _skipped_count(output):
        return "INCOMPLETE", ran
    return "PASSED", ran

def _skipped_count(output: str) -> int:
    total = 0
    for line in output.splitlines():
        if line.startswith("Ran ") and " skipped" in line:
            try: total += int(line.split(" skipped")[0].rsplit("(", 1)[1])
            except (ValueError, IndexError): pass
        match = re.search(r"test result: .*?\d+ passed; \d+ failed; (\d+) ignored", line)
        if match: total += int(match.group(1))
    return total

def start(args) -> int:
    from intake_gate import classify as classify_intake
    task_id = args.task_id
    if args.workers < 0:
        raise ValueError('workers must be non-negative')
    store = _store(task_id)
    head, dirty = working_tree(ROOT)
    initial = [path for path in dirty if not _generated(path)]
    route = _policy_route(args.policy, args.request, args.allow, size=args.size,
                          platform=args.platform, explicit_tier=args.tier)
    intake = classify_intake(args.request, "", False, False, source="run_harness")
    planned_paths = args.allow
    if not planned_paths:
        return _print({"status": "unverified", "reason": "allowed_paths_required"}) or 2
    actual = check_scope(planned_paths, [], ROOT)
    requirements = _requirements(planned_paths, route)
    run_id = args.run_id or str(uuid.uuid4())
    initial_snapshot = snapshot(ROOT, initial)
    state = store.create(run_id=run_id, base_commit=head,
                         initial_changes=initial, policy_version=(POLICY_VERSION if args.policy == "router"
                                                                 else LEGACY_POLICY_VERSION),
                         capabilities={"edit_hook": Capability("edit_hook", "unavailable"),
                                       "cli": Capability("cli", "available", "run_harness.py")},
                         allowed_paths=planned_paths, tier=route["tier"], requirements=requirements,
                         initial_fields={"expected_workers": args.workers, "request": args.request, "intake": intake, "route": route,
                          "initial_fingerprint": initial_snapshot["fingerprint"],
                          "initial_snapshot": initial_snapshot,
                          "mandatory_stages": [s for s, enabled in route["decisions"].items()
                                               if enabled and s in {"plan", "adversarial_review", "independent_review"}],
                          "requested_tier": args.tier or args.size or "S", "policy": args.policy,
                         "completed_stages": [], "stage_attestations": {}, "evidence": {}, "base_changes": initial},
                         start_event={"tier": route["tier"], "risk": route["risk"],
                                      "scope": actual["status"]})
    from harness.observability import _publish
    _publish(store.path.parent, "waiting" if args.workers else "working", start=True)
    _print({"status": "started", "task_id": task_id, "run_id": run_id,
            "tier": route["tier"], "route": route, "intake": intake, "scope": actual,
            "requirements": requirements,
            "calls": {"harness_models": 0, "harness_agents": 0,
                      "external_models": "unknown", "external_agents": "unknown",
                      "cost_usd": None, "cost_status": "unknown_without_usage_evidence"}})
    return 0

def inspect(args, event: str) -> int:
    from harness.impact import analyze
    from harness.contracts import check_contracts
    store = _store(args.task_id)
    state = store.load()
    all_paths = _task_changes(args.task_id, state["base_commit"], state.get("initial_snapshot", {}))
    proposed = getattr(args, "proposed", []) or []
    prior_tier = state["tier"]
    scope_paths = sorted(set(all_paths) | set(proposed)) if event == "before-edit" else all_paths
    scope = check_scope(state["allowed_paths"], scope_paths, ROOT)
    diff_text, changed_lines = _diff_facts(all_paths, state["base_commit"]) if all_paths else ("", 0)
    route = _policy_route(state.get("policy", "legacy"), state.get("request", ""), scope_paths, size=state.get("requested_tier", "S"),
                       platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                       changed_text=diff_text, changed_lines=changed_lines)
    # A run may promote based on new facts, but its established tier never falls.
    if ("S", "M", "L", "XL").index(route["tier"]) < ("S", "M", "L", "XL").index(state["tier"]):
        route = _policy_route(state.get("policy", "legacy"), state.get("request", ""), scope_paths, size=state["tier"],
                           platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                           changed_text=diff_text, changed_lines=changed_lines)
    if route["tier"] != state["tier"]:
        conditional_stages = [stage for stage in ("plan", "adversarial_review", "independent_review")
                              if route["decisions"].get(stage)]
        state = store.update({"tier": route["tier"], "route": route,
                              "requirements": list(dict.fromkeys(state["requirements"] +
                                  conditional_stages)),
                              "mandatory_stages": sorted(set(state.get("mandatory_stages", [])) |
                                  set(conditional_stages))},
                             expected_generation=state["generation"])
    requirements = list(state["requirements"])
    if any(Path(path).suffix.lower() in {".py", ".pyi", ".rs", ".go", ".ts", ".tsx", ".js", ".java", ".sql"}
           for path in all_paths):
        requirements = list(dict.fromkeys(requirements + ["impact", "contracts", "tests"]))
    if requirements != state["requirements"]:
        state = store.update({"requirements": requirements}, expected_generation=state["generation"])
    impact = analyze(ROOT, all_paths, route["tier"])
    if impact["risk"] == "UNKNOWN" and state.get("policy") == "router":
        route = _policy_route(state.get("policy", "legacy"), state.get("request", ""), scope_paths, size=state["tier"],
                           platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                           resolved_risk="UNKNOWN", changed_text=diff_text, changed_lines=changed_lines)
        if route["tier"] != state["tier"]:
            state = store.update({"tier": route["tier"], "route": route,
                                  "requirements": list(dict.fromkeys(state["requirements"] + ["plan", "adversarial_review"])),
                                  "mandatory_stages": sorted(set(state.get("mandatory_stages", [])) |
                                                              {"plan", "adversarial_review"})},
                                 expected_generation=state["generation"])
            impact = analyze(ROOT, all_paths, route["tier"])
    contracts = check_contracts(impact, ROOT, state["base_commit"])
    tests = select_tests(ROOT, impact, route["tier"])
    state = store.update({"last_changes": all_paths, "change_fingerprint": snapshot(ROOT, all_paths)["fingerprint"],
                          "last_scope": scope, "impact": impact, "contracts": contracts,
                          "test_selection": tests}, expected_generation=state["generation"])
    state = store.append_event(_event_id(), event, {"paths": all_paths, "scope": scope["status"],
                                                     "tier": route["tier"], "impact": impact["impact"]})
    if scope["outside"]:
        state = store.append_event(_event_id(), "failure", {"code": "scope_violation",
                                    "step": "scope_guard", "attempt_id": _event_id()})
    elif event == "changed" and ("S", "M", "L", "XL").index(route["tier"]) > ("S", "M", "L", "XL").index(prior_tier):
        signal = next((value for value in route["risk"].get("signals", [])
                       if value in {"authentication", "authorization", "migration", "ci_gate", "security_control"}), None)
        state = store.append_event(_event_id(), "failure", {"code": "risk_floor_missed",
                                    "step": "changed_scope_reassessment", "signal": signal,
                                    "attempt_id": _event_id()})
    from harness.observability import _publish
    if scope["outside"]:
        _publish(store.path.parent, "failed")
    elif event == "before-edit" and not state.get("expected_workers"):
        _publish(store.path.parent, "working")
    _print({"status": "scope_violation" if scope["outside"] else "updated", "scope": scope,
            "tier": route["tier"], "risk": route["risk"], "impact": impact,
            "contracts": contracts, "tests": tests, "mandatory_stages": state.get("mandatory_stages", [])})
    plan_missing = "plan" in state.get("mandatory_stages", []) and "plan" not in _valid_stages(
        state, snapshot(ROOT, all_paths)["fingerprint"])
    return 1 if scope["outside"] or ("S", "M", "L", "XL").index(route["tier"]) > ("S", "M", "L", "XL").index(prior_tier) or (event == "before-edit" and plan_missing) else 0

def finish(args) -> int:
    from harness.observability import _publish
    task = ROOT / "docs/task-id" / args.task_id
    code = None
    try:
        code = _finish(args)
        return code
    finally:
        if (task / "state.json").is_file():
            _publish(task, "completed" if code == 0 else "failed")


def _finish(args):
    import worker_supervision
    from harness.impact import analyze
    from harness.contracts import check_contracts
    from harness.evidence import evaluate
    store = _store(args.task_id)
    state = store.load()
    supervision = worker_supervision.check_task(ROOT / "docs" / "task-id" / args.task_id)
    if not supervision["ok"]:
        store.append_event(_event_id(), "failure", {"code": "supervision_review_required",
                            "pending_alerts": supervision["pending_alerts"],
                            "issues": supervision["issues"]})
        _print({"status": "supervision_review_required", "reason": "worker_supervision_incomplete",
                "supervision": supervision, "task_id": args.task_id})
        return 1
    head = _head()
    paths = _task_changes(args.task_id, state["base_commit"], state.get("initial_snapshot", {}))
    diff_text, changed_lines = _diff_facts(paths, state["base_commit"]) if paths else ("", 0)
    route = _policy_route(state.get("policy", "legacy"), state.get("request", ""), paths, size=state.get("requested_tier", "S"),
                       platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                       changed_text=diff_text, changed_lines=changed_lines)
    if state.get("policy") == "legacy":
        observed_risk = classify_risk(state.get("request", ""), paths, changed_text=diff_text)
        if observed_risk["level"] == "HIGH":
            # Legacy delegates routing, but a high-risk diff cannot reach verified at S/M.
            route = _route_task(state.get("request", ""), paths, size=state["tier"],
                                platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                                changed_text=diff_text, changed_lines=changed_lines)
    late_risk_promotion = ("S", "M", "L", "XL").index(route["tier"]) > ("S", "M", "L", "XL").index(state["tier"])
    late_risk_signal = next((value for value in route["risk"].get("signals", [])
                             if value in {"authentication", "authorization", "migration", "ci_gate", "security_control"}), None)
    if ("S", "M", "L", "XL").index(route["tier"]) < ("S", "M", "L", "XL").index(state["tier"]):
        route = _policy_route(state.get("policy", "legacy"), state.get("request", ""), paths, size=state["tier"],
                           platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                           changed_text=diff_text, changed_lines=changed_lines)
    updates = {}
    if route["tier"] != state["tier"]:
        updates.update({"tier": route["tier"], "route": route})
    requirements = _requirements(paths or state["allowed_paths"], route, state["requirements"])
    mandatory = list(state.get("mandatory_stages", []))
    conditional_stages = [stage for stage in ("plan", "adversarial_review", "independent_review")
                          if route["decisions"].get(stage)]
    requirements = list(dict.fromkeys(requirements + conditional_stages))
    mandatory = list(dict.fromkeys(mandatory + conditional_stages))
    if any(Path(path).suffix.lower() in {".py", ".pyi", ".rs", ".go", ".ts", ".tsx", ".js", ".java", ".sql"}
           for path in paths):
        requirements = list(dict.fromkeys(requirements + ["impact", "contracts", "tests"]))
    updates.update({"requirements": requirements, "mandatory_stages": mandatory})
    state = store.update(updates, expected_generation=state["generation"])
    if late_risk_promotion:
        state = store.append_event(_event_id(), "failure", {"code": "risk_floor_missed",
                                    "step": "finish_risk_reassessment", "signal": late_risk_signal,
                                    "attempt_id": _event_id()})
    scope = check_scope(state["allowed_paths"], paths, ROOT)
    impact = analyze(ROOT, paths, state["tier"])
    if impact["risk"] == "UNKNOWN" and state.get("policy") == "router":
        route = _policy_route(state.get("policy", "legacy"), state.get("request", ""), paths, size=state["tier"],
                           platform=state.get("route", {}).get("model", {}).get("platform", "codex"),
                           resolved_risk="UNKNOWN", changed_text=diff_text, changed_lines=changed_lines)
        requirements = list(dict.fromkeys(state["requirements"] + ["plan", "adversarial_review"]))
        mandatory = sorted(set(state.get("mandatory_stages", [])) | {"plan", "adversarial_review"})
        if route["tier"] != state["tier"] or requirements != state["requirements"]:
            state = store.update({"tier": route["tier"], "route": route,
                                  "requirements": requirements, "mandatory_stages": mandatory},
                                 expected_generation=state["generation"])
            impact = analyze(ROOT, paths, route["tier"])
    contracts = check_contracts(impact, ROOT, state["base_commit"])
    selection = select_tests(ROOT, impact, state["tier"])
    current = snapshot(ROOT, paths)["fingerprint"]
    evidence = {}
    evidence["changes"] = {"status": "PASSED" if paths else "INCOMPLETE",
                            "fingerprint": current, "changed_paths": len(paths),
                            "method": "start-to-finish change comparison"}
    scope_status = "PASSED" if not scope["outside"] else "FAILED"
    evidence["scope"] = {"status": scope_status, "fingerprint": current, "method": "git path comparison",
                          "outside": scope["outside"]}
    if "impact" in state["requirements"]:
        evidence["impact"] = {"status": "INCOMPLETE" if impact["risk"] == "UNKNOWN" else "PASSED",
                          "fingerprint": current, "method": "local profile analysis", "impact": impact}
    if "contracts" in state["requirements"]:
        evidence["contracts"] = {**contracts,
                             "status": "PASSED" if contracts["status"] in {"PASSED", "not_required"} else contracts["status"],
                             "fingerprint": current, "method": "contract candidate inspection"}
    attestations = dict(state.get("stage_attestations", {}))
    completed = list(state.get("completed_stages", []))
    for entry in args.completed_stage:
        if "=" not in entry:
            raise ValueError("--completed-stage requires STAGE=EVIDENCE_REF")
        stage, evidence_ref = entry.split("=", 1)
        if not evidence_ref.strip():
            raise ValueError("stage evidence reference cannot be empty")
        evidence_sha256 = _evidence_digest(evidence_ref)
        expected_fp = state.get("initial_fingerprint") if stage == "plan" else current
        attestations[stage] = {"run_id": state["run_id"], "head": head, "fingerprint": expected_fp,
                               "evidence_ref": evidence_ref, "evidence_sha256": evidence_sha256,
                               "attestation_id": _event_id(),
                               "method": "main-session evidence reference"}
        completed.append(stage)
    if args.run_tests and selection["commands"]:
        from harness.observability import _publish
        _publish(store.path.parent, "reviewing")
        command_evidence = []
        test_env = os.environ.copy()
        test_env["PYTHONDONTWRITEBYTECODE"] = "1"
        for selected in selection["commands"]:
            command = list(selected["command"])
            if command and command[0] == "python3": command[0] = sys.executable
            try:
                result = subprocess.run(command, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, check=False, env=test_env)
                status, ran = _test_status(result.returncode, result.stdout, command)
                command_evidence.append({"status": status, "command": command,
                                         "exit_code": result.returncode, "tests_run": ran,
                                         "skipped": _skipped_count(result.stdout),
                                         "profile": selected.get("profile"),
                                         "reason": selected.get("reason")})
                if status == "FAILED":
                    state = store.append_event(_event_id(), "failure", {"code": "verification_failed",
                                        "step": "tests", "attempt_id": _event_id(),
                                        "exit_code": result.returncode})
            except OSError as exc:
                command_evidence.append({"status": "UNAVAILABLE", "command": command,
                                         "failure_reason": type(exc).__name__,
                                         "profile": selected.get("profile"),
                                         "reason": selected.get("reason")})
        # A targeted Python selection gets one deterministic repository fallback.
        if (command_evidence and any(item["status"] != "PASSED" for item in command_evidence)
                and selection.get("fallback_command")):
            fallback = list(selection["fallback_command"])
            if fallback[0] == "python3": fallback[0] = sys.executable
            result = subprocess.run(fallback, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, check=False, env=test_env)
            status, ran = _test_status(result.returncode, result.stdout, fallback)
            command_evidence.append({"status": status, "command": fallback,
                                     "exit_code": result.returncode, "tests_run": ran,
                                     "skipped": _skipped_count(result.stdout), "fallback": True})
            if status == "FAILED":
                state = store.append_event(_event_id(), "failure", {"code": "verification_failed",
                                    "step": "tests", "attempt_id": _event_id(),
                                    "exit_code": result.returncode})
        fallback_passed = any(item.get("fallback") and item["status"] == "PASSED" for item in command_evidence)
        has_failure = any(item["status"] == "FAILED" for item in command_evidence)
        all_covered = bool(command_evidence) and all(
            item["status"] == "PASSED" or
            (fallback_passed and item.get("profile") == "python" and
             item.get("reason") == "local_related_tests" and item["status"] in {"INCOMPLETE", "UNAVAILABLE"})
            for item in command_evidence if not item.get("fallback"))
        evidence["tests"] = {"status": "PASSED" if all_covered else
                             "FAILED" if has_failure else
                             "INCOMPLETE",
                             "fingerprint": current, "commands": command_evidence,
                             "selected_count": len(selection["commands"]),
                             "executed_count": sum(1 for item in command_evidence if "exit_code" in item),
                             "skipped_count": sum(item["skipped"] for item in command_evidence)}
    elif not selection["commands"] and "tests" in state["requirements"]:
        evidence["tests"] = {"status": "UNAVAILABLE", "fingerprint": current,
                             "method": selection["fallback"]}
    if "wording_comparison" in state["requirements"]:
        evidence["wording_comparison"] = {"status": "PASSED" if args.wording_compared else "NOT_RUN",
                                          "fingerprint": current,
                                          "method": "main-session direct comparison"}
    post_paths = _task_changes(args.task_id, state["base_commit"], state.get("initial_snapshot", {}))
    final_fingerprint = snapshot(ROOT, post_paths)["fingerprint"]
    final_head = _head()
    stale_after_verify = head != final_head or post_paths != paths or final_fingerprint != current
    if stale_after_verify:
        for item in evidence.values():
            item["status"] = "STALE"
        current = final_fingerprint
        state = store.append_event(_event_id(), "failure", {"code": "verification_stale",
                                    "step": "evidence_gate", "attempt_id": _event_id()})
    paths = post_paths
    scope = check_scope(state["allowed_paths"], paths, ROOT)
    # Required stages are attested only by an explicit main-session declaration.
    staged_state = dict(state)
    staged_state["stage_attestations"] = attestations
    valid_stages = _valid_stages(staged_state, current, final_head)
    for stage in state.get("mandatory_stages", []):
        attestation = attestations.get(stage)
        valid = stage in valid_stages and bool(attestation.get("attestation_id"))
        evidence[stage] = {"status": "PASSED" if valid else "NOT_RUN",
                           "fingerprint": current, "method": "run-bound evidence reference",
                           "evidence_ref": attestation.get("evidence_ref") if valid else None,
                           "evidence_sha256": attestation.get("evidence_sha256") if valid else None,
                           "attestation_id": attestation.get("attestation_id") if valid else None}
    for requirement, item in evidence.items():
        if requirement == "tests" or item.get("status") != "FAILED":
            continue
        code = {"scope": "scope_violation", "tests": "verification_failed",
                "contracts": "contract_check_failed"}.get(requirement, "required_stage_failed")
        state = store.append_event(_event_id(), "failure", {"code": code, "step": requirement,
                                    "attempt_id": _event_id()})
    supervision = worker_supervision.check_task(ROOT / "docs" / "task-id" / args.task_id)
    evidence["supervision"] = {"status": "PASSED" if supervision["ok"] else "FAILED",
                               "fingerprint": current, "method": "durable worker receipts",
                               "result": supervision}
    result = evaluate(state["requirements"], evidence, current_fingerprint=current,
                      started=True, scope_ok=not scope["outside"] and supervision["ok"],
                      mandatory_stages=state.get("mandatory_stages", []), completed_stages=completed)
    state = store.update({"last_changes": paths, "change_fingerprint": current,
                          "last_scope": scope, "impact": impact, "contracts": contracts,
                          "test_selection": selection, "evidence": evidence,
                          "completed_stages": valid_stages, "stage_attestations": attestations}, expected_generation=state["generation"])
    final = store.append_event(_event_id(), "finish", {"status": result["status"], "head": head,
                                                        "evidence": evidence,
                                                        "change_fingerprint": current})
    _print({**result, "task_id": args.task_id, "tier": state["tier"], "scope": scope,
            "impact": impact, "contracts": contracts, "test_selection": selection,
            "supervision": supervision,
            "calls": {"harness_models": 0, "harness_agents": 0,
                      "external_models": "unknown", "external_agents": "unknown",
                      "cost_usd": None, "cost_status": "unknown_without_usage_evidence"},
            "generation": final["generation"]})
    return 0 if result["status"] == "verified" else 1

def _next_action(task_id):
    """Project a fresh recommendation without updating the task or launching work."""
    import worker_supervision
    from harness.evidence import _recommend
    store = _store(task_id)
    state = store.load()
    if not state.get("base_commit"):
        raise HarnessError("missing harness baseline")
    head = _head()
    paths = _task_changes(task_id, state["base_commit"], state.get("initial_snapshot", {}))
    current = snapshot(ROOT, paths)["fingerprint"]
    scope = check_scope(state["allowed_paths"], paths, ROOT)
    supervision = worker_supervision.check_task(store.path.parent)
    stages = _valid_stages(state, current, head)
    if store.load()["generation"] != state["generation"] or _head() != head:
        raise HarnessError("task or HEAD changed during inspection, retry next")
    return _recommend(state, head, current, scope, supervision, stages)

def learning_command(args) -> int:
    from learning.engine import (extract as extract_candidates, evaluate_candidate,
                                 approve as approve_candidate, rollback as rollback_rules)
    task_root = ROOT / "docs" / "task-id"
    if args.learning_command == "extract":
        result = extract_candidates(task_root, args.output or task_root / ".learning" / "candidates.json")
    elif args.learning_command == "evaluate":
        result = evaluate_candidate(args.candidate)
    elif args.learning_command == "approve":
        result = approve_candidate(args.candidate, args.candidate_id, task_root,
                                   approved_by=args.approved_by)
    else:
        result = rollback_rules(task_root)
    _print(result)
    return 0 if result.get("status") in {"approved", "rolled_back", "PASSED"} else 1

def attest_stage(args) -> int:
    store = _store(args.task_id)
    state = store.load()
    if args.stage not in state.get("mandatory_stages", []):
        raise ValueError("stage is not mandatory for this run")
    if not args.evidence_ref.strip():
        raise ValueError("evidence reference cannot be empty")
    evidence_sha256 = _evidence_digest(args.evidence_ref)
    head = _head()
    paths = _task_changes(args.task_id, state["base_commit"], state.get("initial_snapshot", {}))
    current = snapshot(ROOT, paths)["fingerprint"]
    fingerprint = state.get("initial_fingerprint") if args.stage == "plan" else current
    attestations = dict(state.get("stage_attestations", {}))
    attestations[args.stage] = {"run_id": state["run_id"], "head": head, "fingerprint": fingerprint,
                                "evidence_ref": args.evidence_ref,
                                "evidence_sha256": evidence_sha256,
                                "attestation_id": _event_id(), "method": "main-session evidence reference"}
    state = store.update({"stage_attestations": attestations,
                          "completed_stages": _valid_stages({**state, "stage_attestations": attestations}, current)},
                         expected_generation=state["generation"])
    state = store.append_event(_event_id(), "stage_attestation", {"stage": args.stage,
                                "evidence_ref": args.evidence_ref, "fingerprint": fingerprint})
    _print({"status": "attested", "stage": args.stage, "fingerprint": fingerprint,
            "generation": state["generation"]})
    return 0

def _start_options(start_p):
    start_p.add_argument("task_id"); start_p.add_argument("request")
    start_p.add_argument("--workers", type=int, default=0, help="minimum number of supervised runs")
    start_p.add_argument("--allow", action="append", default=[])
    start_p.add_argument("--size", choices=("S", "M", "L", "XL"))
    start_p.add_argument("--tier", choices=("S", "M", "L", "XL"))
    start_p.add_argument("--policy", choices=("legacy", "router"), default="router",
                         help="router (default) selects locally, legacy delegates to the main session")
    start_p.add_argument("--platform", default="codex"); start_p.add_argument("--run-id")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["start"]:
        # No verification, batch or learning parser is needed on the start path.
        parser = argparse.ArgumentParser(prog="run_harness.py start")
        _start_options(parser)
        try:
            return start(parser.parse_args(argv[1:]))
        except (HarnessError, RuntimeError, OSError, ValueError) as exc:
            _print({"status": "unverified", "reason": str(exc)})
            return 2
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    _start_options(sub.add_parser("start", help="intake and create a local run"))
    before = sub.add_parser("before-edit", help="recheck scope and risk before an edit")
    before.add_argument("task_id")
    before.add_argument("--proposed", action="append", default=[],
                        help="path the next edit proposes to touch (repeatable)")
    changed = sub.add_parser("changed", help="record change and refresh impact/test selection")
    changed.add_argument("task_id")
    finish_p = sub.add_parser("finish", help="run verification and evaluate evidence")
    finish_p.add_argument("task_id"); finish_p.add_argument("--run-tests", action="store_true")
    finish_p.add_argument("--completed-stage", action="append", default=[])
    finish_p.add_argument("--wording-compared", action="store_true",
                          help="assert the main session directly compared the requested wording")
    attest = sub.add_parser("attest-stage", help="attach a stage evidence reference to the current run")
    attest.add_argument("task_id"); attest.add_argument("stage")
    attest.add_argument("evidence_ref", help="stable local reference, such as a plan document path")
    sub.add_parser("next", help="read current evidence and suggest the next action").add_argument("task_id")
    stats_p = sub.add_parser("stats", help="read-only aggregate harness dashboard statistics")
    learn = sub.add_parser("learning", help="offline deterministic failure-ledger rule tools")
    learn_sub = learn.add_subparsers(dest="learning_command", required=True)
    extract_p = learn_sub.add_parser("extract"); extract_p.add_argument("--output", type=Path)
    eval_p = learn_sub.add_parser("evaluate"); eval_p.add_argument("candidate", type=Path)
    approve_p = learn_sub.add_parser("approve"); approve_p.add_argument("candidate", type=Path)
    approve_p.add_argument("candidate_id"); approve_p.add_argument("--approved-by", required=True)
    learn_sub.add_parser("rollback")
    args = parser.parse_args(argv)
    try:
        if args.command == "start": return start(args)
        if args.command == "before-edit": return inspect(args, "before-edit")
        if args.command == "changed": return inspect(args, "changed")
        if args.command == "attest-stage": return attest_stage(args)
        if args.command == "next":
            _print(_next_action(args.task_id))
            return 0
        if args.command == "stats":
            from harness.observability import dashboard_stats
            _print(dashboard_stats(ROOT / "docs" / "task-id")); return 0
        if args.command == "learning": return learning_command(args)
        return finish(args)
    except (HarnessError, RuntimeError, OSError, ValueError) as exc:
        _print({"status": "unverified", "reason": str(exc)})
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
