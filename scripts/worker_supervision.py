#!/usr/bin/env python3
"""Durable, independent worker reporting and supervision for command wrappers."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
import worker_registry


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _append(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(value, ensure_ascii=False, sort_keys=True) + '\n'
    with path.open('a', encoding='utf-8') as stream:
        stream.write(line)
        stream.flush()
        os.fsync(stream.fileno())

    if path.name in ("events.jsonl", "acks.jsonl") and path.parent.name == "worker-supervision":
        _publish_workers(path.parents[3], value)


def _publish_workers(task, event):
    """Publish one task state regardless of the number of worker attempts."""
    if task.parent.name != "task-id" or task.parent.parent.name != "docs":
        return
    try:
        from harness.observability import _publish
        result = check_task(task)
        runs = [run for run in result["workers"] if run["reports"]
                and run["reports"][-1].get("kind") != "final"]
        if runs:
            records, _ = worker_registry.roster(task, _read_rows)
            deadlines = []
            for run in runs:
                last = run["reports"][-1]
                stamp = datetime.fromisoformat(last["timestamp_utc"].replace("Z", "+00:00"))
                interval = records.get(run["run_id"], {}).get("interval", 600)
                deadlines.append(stamp.timestamp() + interval + 5)
            _publish(task, "failed" if result["pending_alerts"] else "working",
                     active_workers=len(runs), deadline=min(deadlines),
                     start=event.get("kind") == "supervisor_started" and not (task / "state.json").exists())
        else:
            _publish(task, "failed" if result["pending_alerts"] else "waiting", active_workers=0)
    except (OSError, ImportError, KeyError, ValueError, TypeError, AttributeError, RuntimeError, OverflowError):
        pass


def _rows(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return []
    rows = []
    for line in lines:
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
        except json.JSONDecodeError:
            continue
    return rows


def _read_rows(path: Path) -> tuple[list[dict], str | None]:
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeError) as exc:
        return [], type(exc).__name__
    rows = []
    for index, line in enumerate(lines, 1):
        try:
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError
            rows.append(value)
        except (json.JSONDecodeError, ValueError):
            return rows, f'malformed_line_{index}'
    return rows, None


_RUN_ARTIFACTS = {'usage.jsonl', 'codex.pid', 'prompt.md', 'last_message.md', 'stdout.log', 'stderr.log', 'result.json'}
_SUPERVISION_ARTIFACTS = {'reports.jsonl', 'events.jsonl', 'acks.jsonl', 'tests.jsonl'}


def _managed_run_dir(root: Path, task_id: str, run_id: str) -> Path | None:
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', task_id):
        return None
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', run_id):
        return None
    task_dir = root / 'docs' / 'task-id' / task_id
    run_dir = task_dir / 'codex-exec' / run_id
    if task_dir.is_symlink() or (task_dir / 'codex-exec').is_symlink() or run_dir.is_symlink() or not run_dir.is_dir():
        return None
    try:
        run_dir.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    inbox = run_dir / 'worker-supervision'
    pid_path = run_dir / 'codex.pid'
    if inbox.is_symlink() or not inbox.is_dir() or pid_path.is_symlink() or not pid_path.is_file():
        return None
    try:
        marker = json.loads(pid_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(marker, dict) or not isinstance(marker.get('pid'), int) or marker['pid'] <= 0:
        return None
    return run_dir


def _managed_artifact_paths(root: Path) -> list[str]:
    result = []
    task_root = root / 'docs' / 'task-id'
    if not task_root.is_dir():
        return result
    for task_dir in task_root.iterdir():
        runs_root = task_dir / 'codex-exec'
        if not task_dir.is_dir() or not runs_root.is_dir():
            continue
        for run_dir in runs_root.iterdir():
            if not _managed_run_dir(root, task_dir.name, run_dir.name):
                continue
            rel = run_dir.relative_to(root).as_posix()
            result.extend(f'{rel}/{name}' for name in sorted(_RUN_ARTIFACTS))
            result.extend(f'{rel}/worker-supervision/{name}' for name in sorted(_SUPERVISION_ARTIFACTS))
    return result


def _is_generated(path: str, root: Path) -> bool:
    parts = Path(path.replace('\\', '/')).parts
    if len(parts) == 4 and parts[:2] == ('docs', 'task-id') and parts[3] == worker_registry.ROSTER:
        return True
    if len(parts) == 6 and parts[:2] == ('docs', 'task-id') and parts[3] == 'codex-exec':
        if parts[5] in _RUN_ARTIFACTS:
            return _managed_run_dir(root, parts[2], parts[4]) is not None
    if (len(parts) == 7 and parts[:2] == ('docs', 'task-id') and parts[3] == 'codex-exec'
            and parts[5] == 'worker-supervision' and parts[6] in _SUPERVISION_ARTIFACTS):
        return _managed_run_dir(root, parts[2], parts[4]) is not None
    return False


def evidence(workdir: Path, timeout: float = 0.5) -> dict:
    """Bounded change evidence, including HEAD; excludes generated supervision logs."""
    try:
        rev_proc = subprocess.run(['git', '-C', str(workdir), 'rev-parse', '--show-toplevel', 'HEAD'],
                                   capture_output=True, timeout=timeout, check=False)
        if rev_proc.returncode or len(rev_proc.stdout.splitlines()) < 2:
            return {'sha256': None, 'changed_file_count': None, 'available': False}
        exclusions = _managed_artifact_paths(Path(os.fsdecode(rev_proc.stdout.splitlines()[0])))
        proc = subprocess.run(['git', '-C', str(workdir), 'status', '--porcelain', '--no-renames', '-z',
                               '--untracked-files=all', '--', '.',
                               *(f':(exclude){path}' for path in exclusions)],
                              capture_output=True, timeout=timeout, check=False)
        if rev_proc.returncode or proc.returncode:
            return {'sha256': None, 'changed_file_count': None, 'available': False}
        root_raw, head_raw = rev_proc.stdout.splitlines()[:2]
        root = Path(os.fsdecode(root_raw))
        paths = []
        for part in proc.stdout.split(b'\0'):
            if part:
                path = os.fsdecode(part[3:] if len(part) > 3 else part)
                if not _is_generated(path, root):
                    paths.append(path)
        paths.sort()
        metadata = []
        for path in paths[:200]:
            try:
                stat = (root / path).lstat()
                metadata.append((path, stat.st_size, stat.st_mtime_ns, stat.st_mode))
            except OSError:
                metadata.append((path, None, None, None))
        digest = hashlib.sha256(head_raw + repr(metadata).encode('utf-8', 'backslashreplace')).hexdigest()
        return {'sha256': digest, 'head': os.fsdecode(head_raw).strip(),
                'changed_file_count': len(paths), 'available': True, 'paths': paths,
                'metadata': dict((item[0], item[1:]) for item in metadata)}
    except (OSError, subprocess.TimeoutExpired):
        return {'sha256': None, 'changed_file_count': None, 'available': False}


class RunMonitor:
    """Two independent daemon loops: worker heartbeat and commander-side checks."""

    def __init__(self, inbox: Path, workdir: Path, role: str, pid: int,
                 alive, interval: float = 600.0, stale_after: float | None = None,
                 reporter_enabled: bool = True, allowed=(), baseline=None):
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError('interval must be finite and positive')
        self.inbox = inbox
        self.workdir = workdir
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.role = role
        self.pid = pid
        self.alive = alive
        self.interval = min(interval, 600.0)
        self.stale_after = stale_after if stale_after is not None else self.interval + min(5.0, max(0.1, self.interval * 0.02))
        self.run_id = inbox.parent.name
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._seq = 0
        self._event_seq = 0
        self._health_flags: set[str] = set()
        self._latched_flags: set[str] = set()
        self._last_report = time.monotonic()
        self.allowed = tuple(allowed)
        self._last_evidence = baseline if baseline is not None else evidence(workdir)
        if not self._last_evidence.get('available'):
            self._health_flags.add('evidence_unavailable')
        self._last_progress = time.monotonic()
        self._start_evidence = self._last_evidence
        self._last_report_evidence = self._last_evidence.get('sha256')
        self._terminal = False
        self._threads: list[threading.Thread] = []
        if isinstance(pid, int) and pid > 0 and not (self.inbox.parent / 'codex.pid').exists():
            _append(self.inbox.parent / 'codex.pid', {'pid': pid, 'pgid': pid if os.name != 'nt' else None})
        try:
            self._report('start', 'active', self._last_evidence)
        except OSError:
            self._health_flags.add('worker_report_write_failed')
        try:
            self._event('supervisor_started', self._last_evidence, [], bool(self.alive()), False)
        except OSError:
            self._health_flags.add('supervisor_write_failed')
        targets = [('worker-supervisor', self._supervise_loop)]
        if reporter_enabled:
            targets.insert(0, ('worker-reporter', self._report_loop))
        for name, target in targets:
            thread = threading.Thread(name=name, target=target, daemon=True)
            thread.start()
            self._threads.append(thread)

    def _changes(self, snapshot):
        initial = self._start_evidence
        if not snapshot.get('available') or not initial.get('available'):
            return []
        old, new = initial.get('metadata', {}), snapshot.get('metadata', {})
        return sorted({p for p in set(old) | set(new) if old.get(p) != new.get(p)}
                      | (set(initial.get('paths', [])) ^ set(snapshot.get('paths', []))))

    def _report(self, kind: str, status: str, snapshot: dict) -> None:
        with self._lock:
            self._seq += 1
            now = time.monotonic()
            _append(self.inbox / 'reports.jsonl', {
                'run_id': self.run_id, 'sequence': self._seq, 'timestamp_utc': _utc(),
                'kind': kind, 'status': status, 'role': self.role, 'pid': self.pid,
                'changed_paths': self._changes(snapshot)[:200],
                'activity': status == 'active' and bool(self.alive()),
                'progress': bool(snapshot.get('available') and snapshot.get('sha256') != self._last_report_evidence),
                'changed_file_count': snapshot.get('changed_file_count'),
                'evidence_sha256': snapshot.get('sha256'),
            })
            self._last_report = now
            self._last_report_evidence = snapshot.get('sha256')

    def _report_loop(self) -> None:
        deadline = time.monotonic() + self.interval
        while not self._stop.wait(max(0, deadline - time.monotonic())):
            snapshot = evidence(self.workdir)
            if self._stop.is_set():
                return
            try:
                self._report('heartbeat', 'active', snapshot)
            except OSError:
                self._health_flags.add('worker_report_write_failed')
            deadline += self.interval

    def _supervise_loop(self) -> None:
        # First check waits only the report interval plus brief write grace.
        deadline = self._started_at + self.stale_after
        while not self._stop.wait(max(0, deadline - time.monotonic())):
            now = time.monotonic()
            snapshot = evidence(self.workdir)
            if self._stop.is_set():
                return
            flags = set(self._health_flags)
            is_alive = bool(self.alive())
            if not snapshot.get('available'):
                flags.add('evidence_unavailable')
            if is_alive and now - self._last_report >= self.stale_after:
                flags.add('missed_or_stale_worker_report')
            recovered_evidence = snapshot.get('available') and not self._last_evidence.get('available')
            progress = (snapshot.get('available') and self._last_evidence.get('available') and
                        snapshot.get('sha256') != self._last_evidence.get('sha256'))
            if progress:
                self._last_progress = now
                self._last_evidence = snapshot
                self._latched_flags.clear()
            elif recovered_evidence:
                # Reset the evidence baseline without counting recovery as work progress.
                self._last_evidence = snapshot
                self._last_progress = now
            elif is_alive and now - self._last_progress >= self.stale_after:
                flags.add('worktree_stalled')
            flags -= self._latched_flags
            self._latched_flags.update(flags)
            try:
                self._event('supervisor_tick', snapshot, sorted(flags), is_alive, bool(progress))
                self._health_flags.clear()
            except OSError:
                self._health_flags.add('supervisor_write_failed')
            deadline += self.interval

    def _event(self, kind: str, snapshot: dict, flags: list[str], alive: bool, progress: bool) -> None:
        tests, error = _read_rows(self.inbox / 'tests.jsonl')
        if error and error != 'FileNotFoundError':
            flags = sorted(set(flags) | {'test_receipt_invalid'})
        streak = {}
        for item in tests:
            identity = item.get('command_id')
            streak[identity] = streak.get(identity, 0) + 1 if item.get('exit') else 0
        if max(streak.values(), default=0) >= 3:
            flags = sorted(set(flags) | {'repeated_test_failure'})
        changed = self._changes(snapshot)
        if self.allowed and any(not any(p == a or (a.endswith('/') and p.startswith(a))
                                        for a in self.allowed) for p in changed):
            flags = sorted(set(flags) | {'scope_violation'})
        self._event_seq += 1
        _append(self.inbox / 'events.jsonl', {
            'test_passed': sum(t.get('exit') == 0 for t in tests),
            'test_failed': sum(t.get('exit') != 0 for t in tests),
            'repeat_failures': max(streak.values(), default=0),
            'event_id': f'{self.run_id}:{self._event_seq}', 'kind': kind,
            'run_id': self.run_id, 'timestamp_utc': _utc(), 'pid': self.pid,
            'worker_alive': alive, 'changed_file_count': snapshot.get('changed_file_count'),
            'head': snapshot.get('head'), 'evidence_sha256': snapshot.get('sha256'),
            'evidence_available': snapshot.get('available', False), 'progress': progress,
            'flags': flags,
        })

    def finish(self, status: str, terminal: bool = True) -> None:
        if self._terminal:
            return
        self._terminal = terminal
        if not any(thread.name == 'worker-supervisor' and thread.is_alive() for thread in self._threads):
            self._health_flags.add('supervisor_lost')
        self._stop.set()
        # Threads only perform bounded probes; don't hold up wrapper cleanup.
        for thread in self._threads:
            thread.join(timeout=0.05)
        try:
            self._report('final', status, evidence(self.workdir, timeout=0.2))
        except OSError:
            self._health_flags.add('worker_report_write_failed')
        try:
            snapshot = evidence(self.workdir, timeout=0.2)
            terminal_flags = set(self._health_flags)
            if status != 'completed':
                terminal_flags.add(f'worker_outcome_{status}')
            self._event('supervisor_stopped', snapshot, sorted(terminal_flags),
                        bool(self.alive()), False)
        except OSError:
            self._health_flags.add('supervisor_write_failed')


def run_inbox(task_dir: Path, run_id: str) -> Path:
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,128}', run_id):
        raise ValueError('invalid run-id')
    return task_dir / 'codex-exec' / run_id / 'worker-supervision'


def check_run(run_dir: Path) -> dict:
    run_dir = run_dir.resolve()
    inbox = run_dir / 'worker-supervision'
    return _check_inboxes(run_dir.parent.parent, [(run_dir.name, inbox)])


def _check_inboxes(task_dir: Path, candidates: list[tuple[str, Path]]) -> dict:
    workers = []
    pending = []
    issues = []
    for run_id, inbox in candidates:
        reports, report_error = _read_rows(inbox / 'reports.jsonl')
        events, event_error = _read_rows(inbox / 'events.jsonl')
        acks, ack_error = _read_rows(inbox / 'acks.jsonl')
        local_issues = []
        for name, error in (('reports', report_error), ('events', event_error), ('acks', ack_error)):
            if error and error != 'FileNotFoundError':
                local_issues.append(f'{name}:{error}')
        if not (inbox / 'reports.jsonl').is_file(): local_issues.append('missing_reports')
        if not (inbox / 'events.jsonl').is_file(): local_issues.append('missing_supervisor_events')
        starts = [row for row in reports if row.get('kind') == 'start' and row.get('run_id') == run_id
                  and row.get('role') and isinstance(row.get('pid'), int)]
        finals = [row for row in reports if row.get('kind') == 'final' and row.get('run_id') == run_id]
        supervisor_starts = [row for row in events if row.get('kind') == 'supervisor_started'
                             and row.get('run_id') == run_id]
        supervisor_stops = [row for row in events if row.get('kind') == 'supervisor_stopped'
                            and row.get('run_id') == run_id]
        if not starts: local_issues.append('missing_or_invalid_start_report')
        if not supervisor_starts: local_issues.append('missing_supervisor_start')
        if not finals: local_issues.append('worker_not_terminal')
        if finals and not supervisor_stops: local_issues.append('missing_supervisor_stop')
        if reports:
            expected_role = starts[0].get('role') if starts else None
            expected_pid = starts[0].get('pid') if starts else None
            if any(row.get('run_id') != run_id or not isinstance(row.get('sequence'), int)
                   or not row.get('timestamp_utc') or row.get('role') != expected_role
                   or row.get('pid') != expected_pid for row in reports):
                local_issues.append('invalid_worker_report')
            sequences = [row.get('sequence') for row in reports]
            if sequences != list(range(1, len(sequences) + 1)):
                local_issues.append('missing_worker_report_sequence')
        if events and (any(row.get('run_id') != run_id or not row.get('event_id')
                           or not row.get('timestamp_utc') for row in events)
                       or len({row.get('event_id') for row in events}) != len(events)):
            local_issues.append('invalid_supervisor_event')
        valid_acks = {row.get('event_id') for row in acks if row.get('run_id') == run_id
                      and row.get('decision') in ('resolved', 'reviewed', 'continue') and row.get('reason')}
        if any(row.get('event_id') != f'{run_id}:{i}' for i,row in enumerate(events, 1)):
            local_issues.append('missing_supervisor_event_sequence')
        alerts = [row for row in events if row.get('run_id') == run_id and row.get('event_id')
                  and isinstance(row.get('flags'), list) and row['flags']]
        local_pending = [row for row in alerts if row.get('event_id') not in valid_acks]
        for row in local_pending:
            pending.append({'run_id': run_id, 'event_id': row['event_id'], 'flags': row['flags']})
        issues.extend({'run_id': run_id, 'issue': issue} for issue in local_issues)
        workers.append({'run_id': run_id, 'reports': reports, 'events': events, 'acks': acks,
                        'issues': local_issues,
                        'pending_alert_ids': [row['event_id'] for row in local_pending]})
    status = 'clean' if not issues and not pending else 'supervision_review_required'
    return {'ok': status == 'clean', 'gate': 'worker_supervision', 'status': status,
            'task_dir': str(task_dir), 'managed_count': len(candidates), 'workers': workers,
            'issues': issues, 'pending_alerts': pending}


def check_task(task_dir: Path) -> dict:
    if not task_dir.is_dir():
        return {'ok': False, 'gate': 'worker_supervision',
                'status': 'supervision_review_required', 'task_dir': str(task_dir),
                'managed_count': 0, 'workers': [], 'pending_alerts': [],
                'issues': [{'run_id': None, 'issue': 'task_dir_missing'}]}
    base = task_dir / 'codex-exec'
    records, issues = worker_registry.roster(task_dir, _read_rows)
    candidates = {key: base / key / 'worker-supervision' for key in records}
    if base.is_dir():
        for run_dir in sorted(path for path in base.iterdir() if path.is_dir()):
            inbox = run_dir / 'worker-supervision'
            if inbox.exists() or (run_dir / 'codex.pid').is_file():
                candidates[run_dir.name] = inbox
    result = _check_inboxes(task_dir, sorted(candidates.items()))
    return worker_registry.assess(task_dir, result, records, issues)


def collect(task_dir: Path) -> dict:
    return check_task(task_dir)


def worker_env(run_dir):
    return dict(os.environ, EFFORT_ROUTER_WORKER_INBOX=str(run_dir / 'worker-supervision'))


def run_test(argv):
    # Record only command fingerprint and exit status, never arguments or output.
    inbox = os.environ.get('EFFORT_ROUTER_WORKER_INBOX')
    if argv[:1] == ['--']:
        argv = argv[1:]
    if not inbox or not argv:
        raise SystemExit('worker_supervision test needs a managed worker and test command')
    rc = subprocess.run(argv, check=False).returncode
    digest = hashlib.sha256(json.dumps(argv).encode()).hexdigest()
    _append(Path(inbox) / 'tests.jsonl', {'command_id': digest, 'exit': rc, 'timestamp_utc': _utc()})
    return rc


def _generic_run(args) -> int:
    task_dir, workdir = args.task_dir.resolve(), args.workdir.resolve()
    if not task_dir.is_dir() or not workdir.is_dir():
        raise ValueError('task-dir and workdir must exist')
    command = args.command_argv[1:] if args.command_argv[:1] == ['--'] else args.command_argv
    if not command:
        raise ValueError('argv required after --')
    run_id = f'run-{int(time.time())}-{uuid.uuid4().hex[:10]}'
    run_dir = task_dir / 'codex-exec' / run_id
    try:
        interval = float(os.environ.get('EFFORT_ROUTER_WORKER_REPORT_INTERVAL', '600'))
    except ValueError as exc:
        raise ValueError('EFFORT_ROUTER_WORKER_REPORT_INTERVAL must be finite and positive') from exc
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError('EFFORT_ROUTER_WORKER_REPORT_INTERVAL must be finite and positive')
    run_dir.mkdir(parents=True)
    worker_registry.register(run_dir, args.role, min(interval, 600.0), _append)
    baseline = evidence(workdir)
    proc = None
    monitor = None
    timed_out = False
    try:
        proc = subprocess.Popen(command, cwd=workdir, start_new_session=(os.name != 'nt'),
                                env=worker_env(run_dir))
        _append(run_dir / 'codex.pid', {'pid': proc.pid, 'pgid': proc.pid if os.name != 'nt' else None})
        monitor = RunMonitor(run_dir / 'worker-supervision', workdir, args.role, proc.pid,
                             alive=lambda: proc.poll() is None, interval=min(interval, 600.0),
                             allowed=args.allow, baseline=baseline)
        try:
            proc.wait(timeout=args.timeout if args.timeout > 0 else None)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == 'nt':
                proc.terminate()
            else:
                try: os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError: pass
            try: proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if os.name == 'nt': proc.kill()
                else:
                    try: os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                proc.wait()
        monitor.finish('timed_out' if timed_out else ('completed' if proc.returncode == 0 else 'failed'))
    except OSError as exc:
        if proc is not None and proc.poll() is None:
            if os.name == 'nt':
                proc.terminate()
            else:
                try: os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError: pass
            try: proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if monitor is None:
            monitor = RunMonitor(run_dir / 'worker-supervision', workdir, args.role, None,
                                 alive=lambda: False, interval=min(interval, 600.0), reporter_enabled=False)
        monitor.finish('spawn_failed')
        print(json.dumps({'ok': False, 'reason': 'spawn_failed', 'detail': str(exc)}), file=sys.stderr)
        return 2
    supervision = check_run(run_dir)
    outcome = {'worker_returncode': proc.returncode if proc else None, 'timed_out': timed_out,
               'supervision': supervision}
    print(json.dumps(outcome, ensure_ascii=False, sort_keys=True), file=sys.stderr)
    if timed_out:
        return 124
    if proc.returncode:
        return proc.returncode if proc.returncode > 0 else min(255, 128 - proc.returncode)
    return 0 if supervision['ok'] else 1


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('read', 'wait'):
        item = sub.add_parser(command)
        item.add_argument('--task-dir', required=True, type=Path)
        if command == 'wait':
            item.add_argument('--since')
            item.add_argument('--timeout', type=float, default=600)
    check = sub.add_parser('check')
    check.add_argument('--task-dir', required=True, type=Path)
    session = sub.add_parser('session', help='supervise PATH-based codex exec in one POSIX session')
    session.add_argument('--task-dir', required=True, type=Path)
    session.add_argument('command_argv', nargs=argparse.REMAINDER)
    run = sub.add_parser('run', help='run any argv directly with worker reporting; no shell')
    run.add_argument('--task-dir', required=True, type=Path)
    run.add_argument('--workdir', required=True, type=Path)
    run.add_argument('--role', required=True)
    run.add_argument('--allow', action='append', default=[])
    watch = sub.add_parser('watch', help='replay outstanding reports then stream supervisor updates')
    watch.add_argument('--task-dir', required=True, type=Path)
    watch.add_argument('--timeout', type=float)
    test = sub.add_parser('test', help='record a worker test process outcome')
    test.add_argument('command_argv', nargs=argparse.REMAINDER)
    run.add_argument('--timeout', type=float, default=0)
    run.add_argument('command_argv', nargs=argparse.REMAINDER)
    ack = sub.add_parser('ack')
    ack.add_argument('--task-dir', required=True, type=Path)
    ack.add_argument('--run-id', required=True)
    ack.add_argument('--event-id', required=True)
    ack.add_argument('--decision', required=True)
    ack.add_argument('--reason', required=True)
    args = parser.parse_args(argv)
    if args.command == 'session':
        argv = args.command_argv[1:] if args.command_argv[:1] == ['--'] else args.command_argv
        rc = worker_registry.managed_session(args.task_dir, argv, Path(__file__).resolve())
        return rc or int(not check_task(args.task_dir)['ok'])
    if args.command == 'watch':
        return worker_registry.watch(args.task_dir, check_task, timeout=args.timeout)
    if args.command == 'test':
        return run_test(args.command_argv)
    if args.command == 'run':
        return _generic_run(args)
    if args.command == 'ack':
        try:
            inbox = run_inbox(args.task_dir.resolve(), args.run_id)
        except ValueError as exc:
            parser.error(str(exc))
        task_root = (args.task_dir.resolve() / 'codex-exec').resolve()
        try: inbox.parent.resolve().relative_to(task_root)
        except ValueError: parser.error('run-id escapes task inbox')
        events, error = _read_rows(inbox / 'events.jsonl')
        if error or not any(row.get('event_id') == args.event_id and row.get('run_id') == args.run_id
                            and isinstance(row.get('flags'), list) and row['flags'] for row in events):
            parser.error('event must exist and contain a supervision flag before acknowledgement')
        acks = _rows(inbox / 'acks.jsonl')
        if any(row.get('event_id') == args.event_id and row.get('decision') in ('resolved', 'reviewed', 'continue') for row in acks):
            parser.error('event already acknowledged')
        decision, reason = args.decision.strip(), args.reason.strip()
        if decision not in ('resolved', 'reviewed', 'continue', 'hold', 'stop') or not reason:
            parser.error('decision requires resolved/reviewed/continue/hold/stop and a reason')
        _append(inbox / 'acks.jsonl', {'run_id': args.run_id, 'event_id': args.event_id,
                                       'decision': decision, 'reason': reason, 'timestamp_utc': _utc()})
        result = {'ok': True, 'gate': 'worker_supervision', 'acknowledged': args.event_id,
                  'decision': decision, 'reason': reason}
    elif args.command == 'check':
        result = check_task(args.task_dir)
    elif args.command == 'read':
        result = check_task(args.task_dir)
    else:
        since = args.since or _utc()
        deadline = time.monotonic() + max(0, args.timeout)
        result = collect(args.task_dir)
        def has_new(data: dict) -> bool:
            return any(row.get('timestamp_utc', '') > since
                       for worker in data['workers'] for row in worker['reports'] + worker['events'])
        while not has_new(result) and time.monotonic() < deadline:
            time.sleep(min(0.2, max(0, deadline - time.monotonic())))
            result = collect(args.task_dir)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 1 if args.command == 'check' and not result.get('ok') else 0


if __name__ == '__main__':
    sys.exit(_cli())
