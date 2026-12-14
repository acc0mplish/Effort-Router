"""Failure-ledger candidate extraction, replay, approval, and rollback."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

from router import route_task

LEARNING_DIR = Path("docs/task-id/.learning")
BASELINE = Path(__file__).resolve().parents[1] / "fixtures" / "policy-baseline.json"


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def extract(task_root: Path, output: Path) -> dict:
    """Extract deterministic candidates from distinct failure events only."""
    unique = {}
    for state_path in sorted(task_root.glob("*/state.json")):
        try:
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            harness = raw.get("execution_harness", {})
        except (OSError, json.JSONDecodeError):
            continue
        for event in harness.get("events", []) if isinstance(harness, dict) and isinstance(harness.get("events", []), list) else []:
            if not isinstance(event, dict):
                continue
            if event.get("kind") != "failure":
                continue
            payload = event.get("payload", {})
            if not isinstance(payload, dict):
                continue
            event_id = event.get("event_id")
            if event_id:
                unique[event_id] = {"event_id": event_id, "code": payload.get("code", "unknown"),
                                    "step": payload.get("step", "unknown"),
                                    "signal": payload.get("signal"),
                                    "tier": harness.get("tier", "unknown")}
    cases = sorted(unique.values(), key=lambda item: item["event_id"])
    counts = {}
    for case in cases:
        key = (case["code"], case["step"], case.get("signal"))
        counts[key] = counts.get(key, 0) + 1
    candidates = []
    approved_path = task_root / ".learning" / "approved-rules.json"
    approved = _read(approved_path, {"rules": []})
    approved_rules = approved.get("rules", []) if isinstance(approved, dict) else []
    explicit_lifecycle: dict[tuple[str, str], list[str]] = {}
    for state_path in sorted(task_root.glob("*/state.json")):
        try:
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            harness = raw.get("execution_harness", {})
        except (OSError, json.JSONDecodeError):
            continue
        for event in harness.get("events", []) if isinstance(harness, dict) and isinstance(harness.get("events", []), list) else []:
            payload = event.get("payload", {}) if isinstance(event, dict) else {}
            if not isinstance(payload, dict):
                continue
            code = payload.get("code")
            rule_id = payload.get("rule_id")
            if code in {"rule_merge_recommended", "rule_deprecation_recommended"} and isinstance(rule_id, str):
                explicit_lifecycle.setdefault((code, rule_id), []).append(event.get("event_id", ""))
    for (code, step, signal), count in sorted(counts.items(), key=lambda item: tuple(str(value) for value in item[0])):
        if count < 2:
            continue
        if code in {"rule_merge_recommended", "rule_deprecation_recommended"}:
            continue
        safe_signals = {"authentication", "authorization", "migration", "ci_gate", "security_control"}
        promotable = code == "risk_floor_missed" and signal in safe_signals
        rule = {"risk_floor": "L", "trigger": signal or ""}
        matching = next((item for item in approved_rules if isinstance(item, dict)
                         and item.get("trigger") == rule["trigger"]
                         and item.get("risk_floor") == rule["risk_floor"]), None)
        kind = "merge" if promotable and matching else "risk_floor" if promotable else "review_required"
        candidate = {"id": f"{code}-{signal or step}".replace("_", "-"),
                           "kind": kind, "code": code, "step": step,
                           "evidence_count": count, "source_event_ids": [case["event_id"] for case in cases
                               if case["code"] == code and case["step"] == step and case.get("signal") == signal],
                           "rule": rule}
        if matching:
            candidate["target_rule_id"] = matching.get("id")
        candidates.append(candidate)
    for (code, rule_id), event_ids in sorted(explicit_lifecycle.items()):
        if len(set(event_ids)) < 2:
            continue
        target = next((item for item in approved_rules if isinstance(item, dict) and item.get("id") == rule_id), None)
        if not target:
            continue
        kind = "merge" if code == "rule_merge_recommended" else "deprecate"
        candidates.append({"id": f"{kind}-{rule_id}", "kind": kind,
                           "target_rule_id": rule_id, "evidence_count": len(set(event_ids)),
                           "source_event_ids": sorted(set(event_ids)),
                           "rule": dict(target) if kind == "merge" else {"risk_floor": target.get("risk_floor"),
                                                                          "trigger": target.get("trigger")}})
    result = {"schema_version": 1, "candidate_id": str(uuid.uuid4()),
              "source_failure_count": len(cases), "candidates": candidates}
    _write(output, result)
    return result


def evaluate_candidate(candidate_file: Path, fixture: Path = BASELINE) -> dict:
    data = _read(candidate_file, None)
    if not isinstance(data, dict) or not isinstance(data.get("candidates"), list):
        return {"status": "INCOMPLETE", "reason": "candidate_file_invalid"}
    cases = _read(fixture, {"cases": []}).get("cases", [])
    results = []
    for candidate in data["candidates"]:
        rule = candidate.get("rule", {})
        trigger = rule.get("trigger", "")
        kind = candidate.get("kind")
        if kind not in {"risk_floor", "merge", "deprecate"} or not isinstance(trigger, str) or not trigger.strip():
            results.append({"candidate": candidate.get("id"), "status": "INCOMPLETE",
                            "reason": "unsupported_or_unbounded_rule"})
            continue
        if ((kind in {"risk_floor", "merge"}
             and rule.get("risk_floor") not in {"L", "XL"})
                or (kind == "deprecate" and rule.get("risk_floor") not in {"L", "XL"})
                or (kind in {"merge", "deprecate"}
                    and not isinstance(candidate.get("target_rule_id"), str))):
            results.append({"candidate": candidate.get("id"), "status": "INCOMPLETE",
                            "reason": "candidate_bounds_invalid"})
            continue
        regressions = []
        false_positives = []
        observed = 0
        candidate_rule = {"id": candidate.get("id"), "trigger": trigger,
                          "risk_floor": rule.get("risk_floor", "L")}
        rules_file = (candidate_file.parent / "approved-rules.json"
                      if candidate_file.parent.name == ".learning"
                      else candidate_file.parent / ".learning" / "approved-rules.json")
        if not rules_file.is_file():
            rules_file = candidate_file.parent / "docs" / "task-id" / ".learning" / "approved-rules.json"
        approved = _read(rules_file, {"rules": []})
        current_rules = approved.get("rules", []) if isinstance(approved, dict) else []
        if kind == "merge":
            target = next((item for item in current_rules if isinstance(item, dict)
                           and item.get("id") == candidate.get("target_rule_id")), None)
            if target is None or target.get("trigger") != trigger or target.get("risk_floor") != candidate_rule["risk_floor"]:
                regressions.append("merge_target_missing_or_conflicting")
            results.append({"candidate": candidate.get("id"),
                            "status": "PASSED" if not regressions else "FAILED",
                            "replayed_cases": len(cases), "matched_cases": 0,
                            "regressions": regressions, "false_positives": [], "calls_delta": 0})
            continue
        for case in cases:
            request = case.get("request", "")
            expected = case.get("expected_tier")
            if kind == "deprecate":
                remaining = [item for item in current_rules if isinstance(item, dict)
                             and item.get("id") != candidate.get("target_rule_id")]
                baseline = route_task(request, size=expected if expected in {"S", "M", "L", "XL"} else None,
                                      learned_rules=current_rules)
                revised = route_task(request, size=expected if expected in {"S", "M", "L", "XL"} else None,
                                     learned_rules=remaining)
            else:
                baseline = route_task(request, size=expected if expected in {"S", "M", "L", "XL"} else None)
                revised = route_task(request, size=expected if expected in {"S", "M", "L", "XL"} else None,
                                     learned_rules=[candidate_rule])
            matched = trigger.lower() in request.lower()
            observed += int(matched)
            if baseline["tier"] in {"L", "XL"} and revised["tier"] not in {"L", "XL"}:
                regressions.append(case.get("id"))
            if kind != "deprecate" and matched and expected in {"S", "M"} and revised["tier"] in {"L", "XL"}:
                false_positives.append(case.get("id"))
        bounded = (kind != "risk_floor" or trigger in {
            "authentication", "authorization", "migration", "ci_gate", "security_control"})
        results.append({"candidate": candidate.get("id"),
                        "status": "PASSED" if bounded and not regressions and not false_positives else "FAILED",
                        "replayed_cases": len(cases), "matched_cases": observed,
                        "regressions": regressions, "false_positives": false_positives,
                        "calls_delta": 0})
    status = ("PASSED" if results and all(item["status"] == "PASSED" for item in results)
              else "FAILED" if any(item["status"] == "FAILED" for item in results)
              else "INCOMPLETE")
    result = {"status": status, "candidate_id": data.get("candidate_id"), "results": results}
    _write(candidate_file.with_suffix(".evaluation.json"), result)
    return result


def approve(candidate_file: Path, candidate_id: str, task_root: Path, *, approved_by: str) -> dict:
    if not approved_by.strip():
        raise ValueError("approved_by is required")
    data = _read(candidate_file, None)
    evaluation = _read(candidate_file.with_suffix(".evaluation.json"), {})
    if evaluation.get("status") != "PASSED" or evaluation.get("candidate_id") != data.get("candidate_id"):
        raise ValueError("candidate must pass replay evaluation before approval")
    item = next((candidate for candidate in data["candidates"] if candidate.get("id") == candidate_id), None)
    if not item:
        raise ValueError("candidate id not found")
    if item.get("kind") not in {"risk_floor", "merge", "deprecate"}:
        raise ValueError("candidate lifecycle action is unsupported")
    rules_path = task_root / ".learning" / "approved-rules.json"
    current = _read(rules_path, {"schema_version": 1, "rules": []})
    backup = rules_path.with_suffix(".previous.json")
    if rules_path.exists():
        shutil.copyfile(rules_path, backup)
    elif not backup.exists():
        _write(backup, {"schema_version": 1, "rules": []})
    rules = [old for old in current.get("rules", []) if isinstance(old, dict)]
    if item["kind"] == "deprecate":
        before = len(rules)
        rules = [old for old in rules if old.get("id") != item.get("target_rule_id")]
        if len(rules) == before:
            raise ValueError("deprecation target rule does not exist")
    else:
        rule = {"id": item.get("target_rule_id") or item["id"],
                "trigger": item["rule"]["trigger"],
                "risk_floor": item["rule"]["risk_floor"], "approved_by": approved_by,
                "candidate_id": data["candidate_id"]}
        if item["kind"] == "merge":
            rule["merged_candidate_ids"] = sorted(set(
                next((old.get("merged_candidate_ids", []) for old in rules
                      if old.get("id") == rule["id"]), []) + [item["id"]]))
        rules = [old for old in rules if old.get("id") != rule["id"]] + [rule]
    current["rules"] = rules
    _write(rules_path, current)
    return {"status": "approved", "action": item["kind"],
            "rule_id": item.get("target_rule_id") or item.get("id"), "path": str(rules_path)}


def rollback(task_root: Path) -> dict:
    rules_path = task_root / ".learning" / "approved-rules.json"
    backup = rules_path.with_suffix(".previous.json")
    if not backup.is_file():
        raise ValueError("no previous approved rule version exists")
    shutil.copyfile(backup, rules_path)
    return {"status": "rolled_back", "path": str(rules_path)}
