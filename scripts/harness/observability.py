"""Read-only aggregate statistics for the local harness and dashboard."""
from __future__ import annotations

import json
import stat
from pathlib import Path


def dashboard_stats(task_root: Path) -> dict:
    tiers: dict[str, int] = {}
    statuses: dict[str, int] = {}
    failures: dict[str, int] = {}
    tasks = set()
    try:
        if not stat.S_ISDIR(task_root.lstat().st_mode):
            return {"workers": [], "worker_issues": [], "tasks": 0, "tiers": {}, "statuses": {}, "failures": {},
                    "cost_usd": None, "cost_status": "unknown_without_usage_evidence"}
    except OSError:
        return {"workers": [], "worker_issues": [], "tasks": 0, "tiers": {}, "statuses": {}, "failures": {},
                "cost_usd": None, "cost_status": "unknown_without_usage_evidence"}
    for path in sorted(task_root.glob("*/state.json")):
        try:
            if not stat.S_ISDIR(path.parent.lstat().st_mode) or not stat.S_ISREG(path.lstat().st_mode):
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            harness = raw.get("execution_harness", {}) if isinstance(raw, dict) else {}
            if not isinstance(harness, dict) or not harness.get("run_id"):
                continue
        except (OSError, json.JSONDecodeError):
            continue
        tasks.add(path.parent.name)
        tier = harness.get("tier", "unknown")
        status = harness.get("status", "unknown")
        tiers[tier] = tiers.get(tier, 0) + 1
        statuses[status] = statuses.get(status, 0) + 1
        for event in harness.get("events", []) if isinstance(harness.get("events", []), list) else []:
            if isinstance(event, dict) and event.get("kind") == "failure":
                payload = event.get("payload", {})
                code = payload.get("code", "unknown") if isinstance(payload, dict) else "unknown"
                failures[code] = failures.get(code, 0) + 1
    workers, issues = worker_stats(task_root)
    costs = [w["cost_usd"] for w in workers]
    total = sum(costs) if costs and None not in costs and not issues else None
    return {"workers": workers, "worker_issues": issues, "tasks": len(tasks.union(w["task"] for w in workers)), "tiers": dict(sorted(tiers.items())),
            "statuses": dict(sorted(statuses.items())),
            "failures": dict(sorted(failures.items())),
            "cost_usd": total, "cost_status": "observed" if total is not None else "unknown_without_usage_evidence"}


def _usage(run: Path):
    """Avoid double-counting cached input and reasoning output already included."""
    import math
    usage = run / "usage.jsonl"
    if usage.is_symlink() or not usage.is_file():
        return None, None
    try:
        records = [json.loads(line) for line in usage.read_text(encoding="utf-8").splitlines() if line]
        if not records or any(not isinstance(row, dict) for row in records):
            return None, None
        tokens = [row.get(k) for row in records for k in ("input_tokens", "output_tokens")]
        costs = [row.get("cost_usd") for row in records]
        return (sum(tokens) if all(type(t) is int and t >= 0 for t in tokens) else None,
                sum(costs) if all(type(n) in (float, int) and n >= 0 and math.isfinite(n)
                                  for n in costs) else None)
    except (ValueError, OSError, OverflowError):
        return None, None


def _trusted_task(task):
    base = task / "codex-exec"
    if any(p.is_symlink() for p in (task, base, task / "state.json", task / "worker-runs.jsonl")):
        return False
    for run in base.glob("*"):
        inbox = run / "worker-supervision"
        if run.is_symlink() or inbox.is_symlink():
            return False
        for name in ("reports.jsonl", "events.jsonl", "acks.jsonl"):
            path = inbox / name
            if path.is_symlink() or (path.exists() and not path.is_file()):
                return False
    return True


def worker_stats(root: Path) -> tuple[list, list]:
    """Only project operational fields. Never return prompts, logs or raw receipts."""
    from datetime import datetime, timezone
    from worker_supervision import check_task
    workers, issues = [], []
    now = datetime.now(timezone.utc)
    for task in sorted(root.iterdir()):
        try:
            if not task.is_dir():
                continue
            if not _trusted_task(task):
                issues.append({"task": task.name, "issue": "unavailable"})
                continue
            result = check_task(task)
            for issue in result["issues"]:
                if issue["issue"] != "worker_not_terminal":
                    issues.append({"task": task.name, "issue": issue["issue"]})
            for item in result["workers"]:
                reports, events = item["reports"], item["events"]
                if not reports:
                    continue
                key = item["run_id"]
                first, last = reports[0], reports[-1]
                started = datetime.fromisoformat(first["timestamp_utc"].replace('Z', '+00:00'))
                seen = datetime.fromisoformat(last["timestamp_utc"].replace('Z', '+00:00'))
                terminal = last.get("kind") == "final"
                end = seen if terminal else now
                checks = events[-1] if events else {}
                ids = set(item["pending_alert_ids"])
                pending = [{"id": e["event_id"], "flags": e["flags"]} for e in events
                           if e.get("event_id") in ids]
                history = [{k: a.get(k) for k in ("timestamp_utc", "decision", "reason", "event_id")}
                           for a in item["acks"]]
                tokens, cost = _usage(task / 'codex-exec' / key)
                workers.append({
                    "task": task.name, "id": key, "role": first["role"],
                    "status": last.get("status") if terminal else "active",
                    "duration_s": max(0, int((end - started).total_seconds())),
                    "last_report": last["timestamp_utc"], "reports": len(reports),
                    "progress": any(r.get("progress") is True for r in reports),
                    "paths": last.get("changed_paths", []),
                    "passed": checks.get("test_passed"), "failed": checks.get("test_failed"),
                    "repeated": checks.get("repeat_failures"), "alerts": pending,
                    "decisions": history, "tokens": tokens, "cost_usd": cost,
                    "issues": [i["issue"] for i in result["issues"]
                               if i["run_id"] == key and i["issue"] != "worker_not_terminal"],
                })
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            issues.append({"task": task.name, "issue": "invalid_record"})
    workers.sort(key=lambda w: w["last_report"], reverse=True)
    workers.sort(key=lambda w: (not bool(w["alerts"] or w["issues"]), w["status"] != "active"))
    return workers, issues
