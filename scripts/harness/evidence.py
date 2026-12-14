"""Requirement evidence validation with explicit non-success states."""
from __future__ import annotations

STATUSES = {"NOT_RUN", "PASSED", "FAILED", "STALE", "INCOMPLETE", "UNAVAILABLE"}

def evaluate(requirements: list[str], evidence: dict, *, current_fingerprint: str,
             started: bool, scope_ok: bool, mandatory_stages: list[str], completed_stages: list[str]) -> dict:
    results = {}
    for requirement in requirements:
        item = evidence.get(requirement)
        if not started:
            status = "INCOMPLETE"
        elif not item:
            status = "NOT_RUN"
        elif item.get("fingerprint") != current_fingerprint:
            status = "STALE"
        elif item.get("status") in STATUSES:
            status = item["status"]
        else:
            status = "INCOMPLETE"
        results[requirement] = {**(item or {}), "status": status}
    missing_stages = sorted(set(mandatory_stages) - set(completed_stages))
    passed = all(item["status"] == "PASSED" for item in results.values())
    verified = bool(started and scope_ok and not missing_stages and passed and requirements)
    return {"status": "verified" if verified else "unverified", "requirements": results,
            "scope_ok": scope_ok, "missing_mandatory_stages": missing_stages,
            "reason": "all_requirements_passed" if verified else "evidence_or_stage_incomplete"}


def _recommend(state, head, current, scope, supervision, stages):
    """Read-only workflow projection. Only a matching finish can establish done."""
    task = state["task_id"]
    mandatory = state.get("mandatory_stages", [])
    result = evaluate(state["requirements"], state.get("evidence", {}),
                      current_fingerprint=current, started=True,
                      scope_ok=not scope["outside"] and supervision["ok"],
                      mandatory_stages=mandatory, completed_stages=stages)
    checks = {key: item["status"] for key, item in result["requirements"].items()}
    missing = result["missing_mandatory_stages"]
    last = state["events"][-1] if state["events"] else {}
    receipt = last["payload"] if last.get("kind") == "finish" else {}

    if receipt and receipt.get("head") != head:
        checks = {key: ("STALE" if key != "plan" and value == "PASSED" else value)
                  for key, value in checks.items()}
    for stage in mandatory:
        checks[stage] = "PASSED" if stage in stages else "NOT_RUN"

    def reply(action, reason, command=None, **details):
        return dict(task_id=task, tier=state["tier"], generation=state["generation"],
                    recorded_status=state["status"], head=head, action=action, reason=reason,
                    command_hint=command, requirements=checks, missing_stages=missing, **details)

    if scope["outside"]:
        return reply("resolve_scope", "outside_allowed_paths", outside=scope["outside"])
    if not supervision["ok"]:
        return reply("check_workers", "supervision_incomplete",
                     ["worker_supervision.py", "check", "--task-dir", f"docs/task-id/{task}"],
                     alerts=supervision["pending_alerts"], issues=supervision["issues"])
    if "plan" in missing:
        return reply("plan", "missing_or_stale_plan")
    if not scope["actual_paths"]:
        return reply("implement", "no_task_changes", ["run_harness.py", "before-edit", task])
    if current != state.get("change_fingerprint"):
        return reply("inspect_changes", "changes_not_assessed", ["run_harness.py", "changed", task])
    if missing:
        return reply(missing[0], "missing_or_stale_review")
    if (state["status"] == receipt.get("status") == result["status"] == "verified"
            and receipt.get("head") == head and receipt.get("change_fingerprint") == current
            and receipt.get("evidence") == state.get("evidence")):
        return reply("done", "matching_verified_finish")
    if receipt.get("head") == head and receipt.get("change_fingerprint") == current:
        failures = [k for k, v in checks.items() if v in {"FAILED", "INCOMPLETE", "UNAVAILABLE"}]
        if failures:
            return reply("resolve_checks", "verification_incomplete", checks_to_resolve=failures)
    command = ["run_harness.py", "finish", task]
    if "tests" in checks:
        command.append("--run-tests")
    if "wording_comparison" in checks:
        return reply("compare_wording", "direct_comparison_required", after_comparison=command + ["--wording-compared"])
    return reply("verify", "current_finish_required", command)
