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
