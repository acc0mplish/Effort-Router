"""End-to-end checks with disposable real OS processes, no network or model."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import worker_supervision as ws
import worker_registry

class SupervisedSession(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.root = self.base / 'repo'
        self.root.mkdir()
        self.task = self.root / 'docs/task-id/check'
        self.task.mkdir(parents=True)
        (self.root / 'README.md').write_text('before')
        for args in (['init', '-q'], ['add', 'README.md'],
                     ['-c', 'user.name=test', '-c', 'user.email=test@example.org', 'commit', '-qm', 'init']):
            subprocess.run(['git', *args], cwd=self.root, check=True)
        self.cli = [sys.executable, str(SCRIPTS/'worker_supervision.py')]

    def call(self, op, *args, env=None):
        return subprocess.run([*self.cli, op, '--task-dir', str(self.task), *args],
                              cwd=self.root, text=True, capture_output=True,
                              env=env, timeout=20)

    def launch(self, source, *args, env=None):
        return self.call('run', '--workdir', str(self.root), '--role', 'probe',
                         *args, '--', sys.executable, '-c', source, env=env)

    def test_dashboard_worker_usage_and_task_count(self):
        from harness.observability import dashboard_stats
        result = self.launch("print('private output')")
        self.assertEqual(result.returncode, 0, result.stderr)
        stats = dashboard_stats(self.task.parent)
        self.assertEqual(stats['tasks'], 1)
        self.assertIsNone(stats['workers'][0]['tokens'])
        self.assertNotIn('private output', json.dumps(stats))
        (self.task/'state.json').write_text('{"execution_harness":{"run_id":"r"}}')
        run = self.task/'codex-exec'/stats['workers'][0]['id']
        usage = run/'usage.jsonl'
        usage.write_text('{"input_tokens":5,"output_tokens":3,"cached_input_tokens":2,"cost_usd":0.25}\n')
        stats = dashboard_stats(self.task.parent)
        self.assertEqual(stats['tasks'], 1)
        self.assertEqual(stats['workers'][0]['tokens'], 8)
        self.assertEqual(stats['cost_usd'], 0.25)
        usage.write_text('{"input_tokens":0,"output_tokens":0}')
        stats = dashboard_stats(self.task.parent)
        self.assertEqual(stats['workers'][0]['tokens'], 0)
        self.assertIsNone(stats['cost_usd'])
        if os.name == "posix":
            usage.rename(self.base/'outside')
            usage.symlink_to(self.base/'outside')
            self.assertIsNone(dashboard_stats(self.task.parent)['workers'][0]['tokens'])

    def test_registered_before_spawn_loss_and_restart(self):
        (self.task/'state.json').write_text('{"execution_harness":{"expected_workers":1}}')
        self.assertEqual(self.call('check').returncode, 1)
        result = self.launch("import pathlib; assert pathlib.Path('docs/task-id/check/worker-runs.jsonl').exists()")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.call('check').returncode, 0)
        shutil.rmtree(self.task/'codex-exec')
        self.assertEqual(self.call('check').returncode, 1)
        reconnected = self.call('watch', '--timeout', '0')
        self.assertEqual(reconnected.returncode, 1)
        self.assertIn('missing_reports', reconnected.stdout)

    @unittest.skipUnless(os.name == "posix", "POSIX session launcher")
    def test_session_intercepts_codex_exec_and_propagates_status(self):
        fake = self.base/'codex'
        fake.write_text('#!/bin/sh\ntest -n "$EFFORT_ROUTER_WORKER_INBOX" && echo managed\n')
        fake.chmod(0o700)
        proc = self.call('session', '--', 'codex', 'exec', 'example',
                         env=dict(os.environ, PATH=str(self.base)+os.pathsep+os.environ['PATH']))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), 'managed')
        self.assertEqual(ws.check_task(self.task)['registered_count'], 1)

    def test_scope_and_duplicate_failure_receipts(self):
        cmd = [*self.cli, 'test', '--', sys.executable, '-c', 'raise SystemExit(1)']
        proc = self.launch(f"import subprocess; [subprocess.run({cmd!r}) for _ in range(3)]; "
                           "open('outside.txt','w').close()", '--allow', 'README.md')
        self.assertEqual(proc.returncode, 1, proc.stderr)
        snapshot = ws.check_task(self.task)
        alert = snapshot['pending_alerts'][0]
        self.assertEqual(set(alert['flags']), {'scope_violation', 'repeated_test_failure'})
        self.assertEqual(snapshot['workers'][0]['events'][-1]['repeat_failures'], 3)
        for decision, status in [('hold',1), ('resolved',0)]:
            rc = self.call('ack','--run-id', alert['run_id'], '--event-id',alert['event_id'],
                           '--decision', decision, '--reason','simulation reviewed')
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertEqual(self.call('check').returncode, status)

    def test_normal_work_and_supervisor_gaps(self):
        proc = self.launch("open('README.md','w').write('done')", '--allow', 'README.md')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        detail = json.loads(proc.stderr)['supervision']['workers'][0]
        self.assertEqual(detail['reports'][-1]['changed_paths'], ['README.md'])
        inbox = ws.run_inbox(self.task, detail['run_id'])
        events = ws._rows(inbox / 'events.jsonl')
        events[-1]['event_id'] = detail['run_id'] + ':9'
        (inbox/'events.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in events))
        self.assertIn('missing_supervisor_event_sequence', self.call('check').stdout)

if __name__ == '__main__':
    unittest.main()
