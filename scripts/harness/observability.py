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
        for name in ("reports.jsonl", "events.jsonl", "acks.jsonl", "tests.jsonl"):
            path = inbox / name
            if path.is_symlink() or (path.exists() and not path.is_file()):
                return False
    return True


def worker_stats(root: Path) -> tuple[list, list]:
    return _worker_stats(root)


def _worker_stats(root: Path, selected: str | None = None) -> tuple[list, list]:
    """Only project operational fields. Never return prompts, logs or raw receipts."""
    from datetime import datetime, timezone
    from worker_supervision import check_task
    workers, issues = [], []
    now = datetime.now(timezone.utc)
    for task in sorted(root.iterdir()):
        if selected and task.name != selected:
            continue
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
                # Test receipts arrive between the 10-minute supervisor checks.
                receipts = task / "codex-exec" / key / "worker-supervision/tests.jsonl"
                if not terminal and receipts.is_file():
                    streak, passed, failed = {}, 0, 0
                    for line in receipts.read_text(encoding="utf-8").splitlines():
                        receipt = json.loads(line)
                        command = receipt["command_id"]
                        if receipt["exit"] == 0:
                            passed += 1
                            streak[command] = 0
                        else:
                            failed += 1
                            streak[command] = streak.get(command, 0) + 1
                    checks = dict(checks, test_passed=passed, test_failed=failed,
                                  repeat_failures=max(streak.values(), default=0))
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


# The footer reads one bounded summary. Only task event writers touch the index.
def _session():
    import os
    return (os.getenv("BO_SESSION") or os.getenv("CODEX_THREAD_ID")
            or os.getenv("CLAUDE_CODE_SESSION_ID") or "")


def _batch_dir(root, session):
    import hashlib
    import os
    scope = [str(root.resolve()), session, os.getenv("BO_BATCH", "")]
    key = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
    return Path.home() / ".cache/effort-router/status" / key


def _current_batch(root, session):
    import os
    import time
    path = _batch_dir(root, session) / "summary.json"
    if not path.exists() and not os.getenv("BO_BATCH"):
        return dict(active_workers=0, total=0, failed=0, working=0, reviewing=0, waiting=0, completed=0)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
        raise ValueError("unavailable session")
    result = json.loads(path.read_text(encoding="utf-8"))
    if result.get("valid_until") and time.time() > result["valid_until"]:
        result["freshness"] = "stale"
    return result


def _atomic_json(path, data):
    import os
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out, separators=(",", ":"))
    try:
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def _publish(task, phase, *, start=False, deadline=None, active_workers=None):
    """One entry per logical task, even for multiple workers or retries."""
    import os
    import time
    from .state import _locked
    try:
        if task.parent.name != "task-id" or task.parent.parent.name != "docs":
            return
        root = task.parents[2]
        folder = _batch_dir(root, _session())
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = folder / "tasks.json"
        with _locked(folder / "writer.lock", timeout=0.15):
            old = json.loads(target.read_text()) if target.exists() else {}
            items = old.get("items", {})
            if not os.getenv("BO_BATCH") and items and task.name not in items:
                if not start:
                    return
                items = {}
            if phase in ("working", "reviewing") and not deadline and task.name in items:
                deadline = items[task.name][1]
            workers = {key: value for key, value in old.get("workers", {}).items() if key in items}
            if active_workers is not None:
                workers[task.name] = active_workers
            elif start or phase == "completed":
                workers[task.name] = 0
            items[task.name] = [phase, deadline]
            revision = old.get("revision", 0) + 1
            counts = dict.fromkeys(("failed", "working", "reviewing", "waiting", "completed", "cancelled"), 0)
            for item, _ in items.values():
                counts[item] += 1
            expires = min((end for _, end in items.values() if end), default=None)
            _atomic_json(target, dict(items=items, workers=workers, revision=revision))
            _atomic_json(folder / "summary.json", dict(counts, total=len(items), revision=revision,
                                                      active_workers=sum(workers.values()) if len(workers) == len(items) else None,
                                                      as_of=time.time(), valid_until=expires))
    except (OSError, TypeError, ValueError, KeyError, RuntimeError, AttributeError):
        # UI failures must never change task execution or verification.
        return
