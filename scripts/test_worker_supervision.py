from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import worker_supervision as ws  # noqa: E402


def git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


class WorkerSupervisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q')
        (self.repo / '.gitignore').write_text('docs/task-id/\n')
        (self.repo / 'tracked.txt').write_text('before\n')
        git(self.repo, 'add', '.gitignore', 'tracked.txt')
        git(self.repo, '-c', 'user.name=test', '-c', 'user.email=test@example.com', 'commit', '-qm', 'init')
        self.task = self.repo / 'docs' / 'task-id' / 'unit'
        self.task.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def wait_for(self, predicate, timeout=3):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate():
                return
            time.sleep(0.01)
        self.fail('timed out waiting for supervision output')

    def test_reporter_emits_multiple_without_ack_and_final(self):
        inbox = self.task / 'codex-exec' / 'run-a' / 'worker-supervision'
        monitor = ws.RunMonitor(inbox, self.repo, 'implement-med', 123, lambda: True, interval=0.04)
        (self.repo / 'tracked.txt').write_text('changed\n')
        self.wait_for(lambda: len(ws._rows(inbox / 'reports.jsonl')) >= 3)
        monitor.finish('completed')
        rows = ws._rows(inbox / 'reports.jsonl')
        self.assertEqual([row['sequence'] for row in rows], list(range(1, len(rows) + 1)))
        self.assertEqual(rows[0]['kind'], 'start')
        self.assertEqual(rows[0]['role'], 'implement-med')
        self.assertEqual(rows[0]['pid'], 123)
        self.assertEqual(rows[-1]['kind'], 'final')
        self.assertEqual(rows[-1]['status'], 'completed')
        self.assertTrue(any(row['progress'] for row in rows[1:]))
        self.assertFalse((inbox / 'acks.jsonl').exists())

    def test_supervisor_flags_missing_reports_and_worktree_stall(self):
        inbox = self.task / 'codex-exec' / 'run-stale' / 'worker-supervision'
        monitor = ws.RunMonitor(inbox, self.repo, 'plan-high', 321, lambda: True,
                                interval=0.04, stale_after=0.01, reporter_enabled=False)
        self.wait_for(lambda: any('missed_or_stale_worker_report' in row.get('flags', [])
                                  for row in ws._rows(inbox / 'events.jsonl')))
        monitor.finish('failed')
        events = ws._rows(inbox / 'events.jsonl')
        flags = {flag for event in events for flag in event['flags']}
        self.assertIn('missed_or_stale_worker_report', flags)
        self.assertIn('worktree_stalled', flags)

    def test_cli_reads_backlog_and_ack_is_separate(self):
        inbox = self.task / 'codex-exec' / 'run-cli' / 'worker-supervision'
        ws._append(inbox / 'reports.jsonl', {'sequence': 1, 'kind': 'start'})
        ws._append(inbox / 'events.jsonl', {'event_id': 'e0', 'run_id': 'run-cli',
                                            'kind': 'supervisor_started', 'flags': []})
        ws._append(inbox / 'events.jsonl', {'event_id': 'e1', 'run_id': 'run-cli', 'flags': ['worktree_stalled']})
        read = subprocess.run([sys.executable, str(SCRIPTS / 'worker_supervision.py'), 'read',
                               '--task-dir', str(self.task)], capture_output=True, text=True, check=True)
        payload = json.loads(read.stdout)
        worker = payload['workers'][0]
        self.assertEqual(worker['run_id'], 'run-cli')
        self.assertEqual(len(worker['events']), 2)
        pre_ack = subprocess.run([sys.executable, str(SCRIPTS / 'worker_supervision.py'), 'ack',
                                  '--task-dir', str(self.task), '--run-id', 'run-cli', '--event-id', 'e0',
                                  '--decision', 'resolved', '--reason', 'must be rejected'],
                                 capture_output=True, text=True)
        self.assertNotEqual(pre_ack.returncode, 0)
        subprocess.run([sys.executable, str(SCRIPTS / 'worker_supervision.py'), 'ack',
                        '--task-dir', str(self.task), '--run-id', 'run-cli', '--event-id', 'e1',
                        '--decision', 'reviewed', '--reason', 'investigated and corrected'],
                       capture_output=True, text=True, check=True)
        payload = ws.collect(self.task)['workers'][0]
        self.assertEqual(len(payload['reports']), 1)
        self.assertEqual(payload['acks'][0]['event_id'], 'e1')

    def test_codex_role_wrapper_emits_periodic_and_terminal_reports(self):
        bindir = self.root / 'bin'
        bindir.mkdir()
        fake = bindir / 'fake_codex.py'
        fake.write_text('''import sys,time\nfrom pathlib import Path\na=sys.argv[1:]\nw=Path(a[a.index("-C")+1])\nfor i in range(4):\n time.sleep(.08)\n (w/"tracked.txt").write_text(f"worker progress {i}\\n")\nPath(a[a.index("-o")+1]).write_text("LAST OK")\n''')
        brief = self.task / 'brief.md'
        brief.write_text('Review this task')
        env = os.environ.copy()
        env.update({'EFFORT_ROUTER_WORKER_REPORT_INTERVAL': '0.04',
                    'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'})
        proc = subprocess.run([sys.executable, str(SCRIPTS / 'codex_role.py'), 'exec',
                               '--role', 'review-pr-high', '--workdir', str(self.repo),
                               '--task-dir', str(self.task), '--brief', str(brief),
                               '--codex-bin', str(fake), '--timeout', '5'],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        result = json.loads(proc.stdout)
        reports = ws._rows(Path(result['run_dir']) / 'worker-supervision' / 'reports.jsonl')
        self.assertGreaterEqual(len(reports), 3)
        self.assertEqual(reports[0]['kind'], 'start')
        self.assertEqual(reports[-1]['kind'], 'final')
        self.assertEqual(reports[-1]['status'], 'completed')
        self.assertIn('codex_role', result['gate'])
        self.assertTrue(result['supervision']['ok'], result['supervision'])

    def test_codex_role_timeout_writes_terminal_report(self):
        bindir = self.root / 'bin'
        bindir.mkdir()
        fake = bindir / 'slow_codex.py'
        fake.write_text('import time\ntime.sleep(5)\n')
        brief = self.task / 'brief.md'
        brief.write_text('Wait for timeout')
        env = os.environ.copy()
        env.update({'EFFORT_ROUTER_WORKER_REPORT_INTERVAL': '0.03',
                    'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'})
        proc = subprocess.run([sys.executable, str(SCRIPTS / 'codex_role.py'), 'exec',
                               '--role', 'review-pr-high', '--workdir', str(self.repo),
                               '--task-dir', str(self.task), '--brief', str(brief),
                               '--codex-bin', str(fake), '--timeout', '0.2'],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        reports = ws._rows(Path(result['run_dir']) / 'worker-supervision' / 'reports.jsonl')
        self.assertEqual(reports[-1]['kind'], 'final')
        self.assertEqual(reports[-1]['status'], 'timed_out')

    def test_codex_role_clean_worker_exit_is_blocked_by_unreviewed_stall(self):
        bindir = self.root / 'bin'
        bindir.mkdir()
        fake = bindir / 'idle_codex.py'
        fake.write_text('''import sys,time\nfrom pathlib import Path\na=sys.argv[1:]\ntime.sleep(.35)\nPath(a[a.index("-o")+1]).write_text("LAST OK")\n''')
        brief = self.task / 'brief.md'
        brief.write_text('Wait for idle review')
        env = os.environ.copy()
        env.update({'EFFORT_ROUTER_WORKER_REPORT_INTERVAL': '0.03',
                    'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'})
        proc = subprocess.run([sys.executable, str(SCRIPTS / 'codex_role.py'), 'exec',
                               '--role', 'review-pr-high', '--workdir', str(self.repo),
                               '--task-dir', str(self.task), '--brief', str(brief),
                               '--codex-bin', str(fake), '--timeout', '5'],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result['reason'], 'supervision_review_required')
        self.assertEqual(result['worker_outcome']['status'], 'completed')
        self.assertEqual(result['supervision']['status'], 'supervision_review_required')

    def test_missing_stalled_worker_cannot_pass_until_flagged_event_is_reviewed(self):
        run_dir = self.task / 'codex-exec' / 'run-review'
        inbox = run_dir / 'worker-supervision'
        monitor = ws.RunMonitor(inbox, self.repo, 'implement-med', 42, lambda: True,
                                interval=0.03, stale_after=0.01, reporter_enabled=False)
        self.wait_for(lambda: any(row.get('flags') for row in ws._rows(inbox / 'events.jsonl')))
        monitor.finish('completed')
        blocked = ws.check_task(self.task)
        self.assertFalse(blocked['ok'])
        alert = blocked['pending_alerts'][0]
        check = subprocess.run([sys.executable, str(SCRIPTS / 'worker_supervision.py'), 'check',
                                '--task-dir', str(self.task)], capture_output=True, text=True)
        self.assertEqual(check.returncode, 1)
        ack = subprocess.run([sys.executable, str(SCRIPTS / 'worker_supervision.py'), 'ack',
                              '--task-dir', str(self.task), '--run-id', alert['run_id'],
                              '--event-id', alert['event_id'], '--decision', 'resolved',
                              '--reason', 'Reviewed the inactivity alert'],
                             capture_output=True, text=True)
        self.assertEqual(ack.returncode, 0, ack.stderr)
        self.assertTrue(ws.check_task(self.task)['ok'])

    def test_generic_argv_runner_supervises_without_shell_and_checks_receipt(self):
        proc = subprocess.run([sys.executable, str(SCRIPTS / 'worker_supervision.py'), 'run',
                               '--task-dir', str(self.task), '--workdir', str(self.repo),
                               '--role', 'implement-med', '--', sys.executable, '-c',
                               'print("child-output")'], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('child-output', proc.stdout)
        self.assertIn('"status": "clean"', proc.stderr)
        self.assertTrue(ws.check_task(self.task)['ok'])

    def test_evidence_ignores_only_generated_supervision_artifacts_and_tracks_head(self):
        probe = self.root / 'probe'
        probe.mkdir()
        git(probe, 'init', '-q')
        (probe / 'README.md').write_text('baseline\n')
        git(probe, 'add', 'README.md')
        git(probe, '-c', 'user.name=test', '-c', 'user.email=test@example.com', 'commit', '-qm', 'init')
        before = ws.evidence(probe)
        arbitrary_report = probe / 'outside' / 'codex-exec' / 'not-managed' / 'worker-supervision' / 'reports.jsonl'
        arbitrary_result = probe / 'outside' / 'codex-exec' / 'not-managed' / 'result.json'
        arbitrary_report.parent.mkdir(parents=True)
        arbitrary_result.parent.mkdir(parents=True, exist_ok=True)
        arbitrary_report.write_text('{"arbitrary":true}\n')
        arbitrary_result.write_text('{"arbitrary":true}\n')
        arbitrary = ws.evidence(probe)
        self.assertEqual(arbitrary['changed_file_count'], 2)

        run = probe / 'docs' / 'task-id' / 'demo' / 'codex-exec' / 'run-123'
        inbox = run / 'worker-supervision'
        inbox.mkdir(parents=True)
        (run / 'codex.pid').write_text(json.dumps({'pid': 1234, 'pgid': 1234}))
        for name in ws._RUN_ARTIFACTS - {'codex.pid'}:
            (run / name).write_text('generated')
        for name in ws._SUPERVISION_ARTIFACTS:
            (inbox / name).write_text('generated\n')
        after = ws.evidence(probe)
        self.assertEqual(arbitrary['sha256'], after['sha256'])
        self.assertEqual(after['changed_file_count'], 2)
        self.assertTrue(ws._is_generated('docs/task-id/demo/codex-exec/run-123/codex.pid', probe))
        self.assertFalse(ws._is_generated('outside/codex-exec/not-managed/result.json', probe))
        visible = subprocess.run(['git', '-C', str(probe), 'status', '--porcelain', '-z',
                                  '--untracked-files=all'], capture_output=True, check=True).stdout
        exclusions = [f':(exclude){path}' for path in ws._managed_artifact_paths(probe)]
        excluded = subprocess.run(['git', '-C', str(probe), 'status', '--porcelain', '-z',
                                   '--untracked-files=all', '--', '.', *exclusions],
                                  capture_output=True, check=True).stdout
        self.assertIn(b'codex.pid', visible)
        self.assertNotIn(b'codex.pid', excluded)
        self.assertIn(b'outside/codex-exec/not-managed/result.json', excluded)
        (probe / 'head-file.txt').write_text('commit advances HEAD\n')
        git(probe, 'add', 'head-file.txt')
        git(probe, '-c', 'user.name=test', '-c', 'user.email=test@example.com', 'commit', '-qm', 'advance')
        self.assertNotEqual(after['head'], ws.evidence(probe)['head'])


if __name__ == '__main__':
    unittest.main()
