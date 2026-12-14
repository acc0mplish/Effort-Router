"""Persistent command-side roster, independent of worker reports and ACKs."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import time

ROSTER = "worker-runs.jsonl"


def register(run_dir, role, interval, append):
    """Persist intent before Popen, so even a lost run directory is observable."""
    append(run_dir.parent.parent / ROSTER,
           {"run_id": run_dir.name, "role": role, "interval": interval,
            "wrapper_pid": os.getpid(), "launched": time.time()})


def roster(task_dir, read):
    records, error = read(task_dir / ROSTER)
    if error == 'FileNotFoundError':
        return {}, []
    issues = []
    if error:
        issues.append({"run_id": None, "issue": "roster_" + error})
    result = {}
    for row in records:
        key = row.get("run_id")
        if (not isinstance(key, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}', key)
                or not isinstance(row.get("role"), str) or key in result):
            issues.append({"run_id": None, "issue": "invalid_registration"})
        else:
            result[key] = row
    return result, issues


def expected_workers(task_dir: Path) -> int:
    try:
        data = json.loads((task_dir / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0
    except (ValueError, OSError):
        return -1
    state = data.get("execution_harness", {}) if isinstance(data, dict) else None
    count = state.get("expected_workers", 0) if isinstance(state, dict) else -1
    return count if type(count) is int else -1


def assess(task_dir, result, records, issues):
    expected = expected_workers(task_dir)
    if expected < 0:
        issues.append({"run_id": None, "issue": "invalid_worker_contract"})
    elif len(records) < expected:
        issues.append({"run_id": None, "issue": "missing_registrations", "missing": expected - len(records)})
    for worker in result["workers"]:
        key = worker["run_id"]
        entry = records.get(key)
        if entry is None:
            continue  # Pre-roster receipts remain readable.
        reports = worker["reports"]
        if reports and reports[0].get("role") != entry["role"]:
            issues.append({"run_id": key, "issue": "registration_role_mismatch"})
        if not any(r.get("kind") == "final" for r in reports):
            try:
                last = datetime.fromisoformat(reports[-1]["timestamp_utc"].replace("Z", "+00:00"))
                if time.time() - last.timestamp() > float(entry["interval"]) + 5:
                    issues.append({"run_id": key, "issue": "heartbeat_overdue"})
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
                issues.append({"run_id": key, "issue": "heartbeat_missing"})
            # The supervisor itself can disappear. Re-evaluate on every reconnect.
            try:
                if os.name == "posix":
                    pid = int(entry["wrapper_pid"])
                    if pid <= 0:
                        raise ValueError("invalid wrapper PID")
                    os.kill(pid, 0)
            except (ProcessLookupError, KeyError, ValueError, TypeError, OverflowError):
                issues.append({"run_id": key, "issue": "wrapper_lost"})
            except PermissionError:
                pass
    result.update(expected_workers=expected, registered_count=len(records))
    result["issues"].extend(issues)
    if issues:
        result.update(ok=False, status="supervision_review_required")
    return result


def watch(task_dir, check, *, timeout=None, poll=1.0, emit=print):
    """Replay a snapshot on reconnect, then emit changed states and periodic checks."""
    started = time.monotonic()
    next_check = started
    last = None
    while True:
        state = check(task_dir)
        now = time.monotonic()
        workers = [{"run_id": w["run_id"], "last": w["reports"][-1:] or [],
                    "checks": len(w["events"]), "pending": w["pending_alert_ids"]}
                   for w in state["workers"]]
        summary = {"workers": workers, "issues": state["issues"], "status": state["status"],
                   "pending_alerts": state["pending_alerts"]}
        if last != summary or now >= next_check:
            emit(json.dumps(summary, ensure_ascii=False), flush=True)
            last = summary
            if now >= next_check:
                next_check = now + 600
        if timeout is not None and now - started >= timeout:
            return 0 if state["ok"] else 1
        time.sleep(min(poll, max(0, timeout - (now - started))) if timeout is not None else poll)


def managed_session(task_dir, argv, supervisor):
    """Route PATH-based codex exec launches within one POSIX command tree only."""
    import shutil
    import subprocess
    import sys
    import tempfile

    binary = shutil.which("codex")
    if os.name != 'posix' or not binary or not task_dir.is_dir() or not argv:
        raise SystemExit('session needs POSIX, codex on PATH, a task directory and a command')
    with tempfile.TemporaryDirectory(prefix="router-session-") as tmp:
        launcher = Path(tmp) / "codex"
        launcher.write_text(f"#!{sys.executable}\n" + """
import os, sys
args = sys.argv[1:]
exe = os.environ['ROUTER_REAL_CODEX']
if args[:1] in (['exec'], ['e']):
    cwd = os.getcwd()
    for i, arg in enumerate(args[:-1]):
        if arg in ('-C', '--cd'):
            cwd = os.path.abspath(args[i+1]); args[i+1] = cwd
        if arg.startswith('--cd='):
            cwd = os.path.abspath(arg[5:]); args[i] = "--cd=" + cwd
    os.execv(sys.executable, [sys.executable, os.environ['ROUTER_SUPERVISOR'],
             'run', '--task-dir', os.environ['ROUTER_TASK'], '--role', 'codex-exec',
             '--workdir', cwd, '--', exe, *args])
os.execv(exe, [exe, *args])
""", encoding="utf-8")
        launcher.chmod(0o700)
        env = dict(os.environ, ROUTER_REAL_CODEX=str(Path(binary).absolute()),
                   ROUTER_SUPERVISOR=str(supervisor), ROUTER_TASK=str(task_dir.resolve()),
                   PATH=tmp + os.pathsep + os.environ["PATH"])
        return subprocess.run(argv, env=env, check=False).returncode
