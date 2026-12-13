#!/usr/bin/env python3
"""parallel_spawn_hook 계약 테스트(r66) — 실행 중 수 계수·허가 판정·fail-closed·잠금.

가짜 transcript(`<name>.jsonl`)와 `<name>/subagents/agent-*.meta.json` 픽스처(2.1.346 키 모형:
toolUseId·finished)와 임시 HOME만 쓴다. 실제 홈과 실제 세션에는 닿지 않는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent / 'parallel_spawn_hook.py'
ZAI_BASE = 'https://api.z.ai/api/anthropic'
PROXY_BASE = 'https://proxy.example.invalid'


def run_hook(home, payload, env=None, raw=None):
    """훅을 `python -I`로 실행한다. 반환 (exit, deny JSON 또는 None, stdout 원문)."""
    clean = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'USERPROFILE': str(home)}
    if os.environ.get('SYSTEMROOT'):
        clean['SYSTEMROOT'] = os.environ['SYSTEMROOT']
    clean.update(env or {})
    data = raw if raw is not None else json.dumps(payload).encode('utf-8')
    proc = subprocess.run([sys.executable, '-I', str(HOOK)], env=clean, input=data,
                          capture_output=True, timeout=120)
    out = proc.stdout.decode('ascii')
    deny = json.loads(out) if out.strip() else None
    return proc.returncode, deny, out


def run_gate_revoke(home, task_dir):
    """격리 HOME으로 parallel_gate `--revoke`를 실행한다."""
    gate = Path(__file__).resolve().parent / 'parallel_gate.py'
    clean = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'USERPROFILE': str(home)}
    proc = subprocess.run([sys.executable, '-I', str(gate), '--revoke', '--save', str(task_dir)],
                          env=clean, capture_output=True, timeout=120)
    return proc.returncode, proc.stdout.decode('ascii'), proc.stderr.decode('utf-8', 'replace')


def run_gate_cli(home, argv, env_extra):
    """격리 HOME에서 parallel_gate를 실행한다. 반환 (exit, 판정 JSON)."""
    gate = Path(__file__).resolve().parent / 'parallel_gate.py'
    clean = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'USERPROFILE': str(home)}
    clean.update(env_extra)
    proc = subprocess.run([sys.executable, '-I', str(gate)] + argv, env=clean,
                          capture_output=True, timeout=120)
    return proc.returncode, json.loads(proc.stdout.decode('ascii'))


def is_deny(deny):
    return bool(deny) and deny['hookSpecificOutput']['permissionDecision'] == 'deny'


class HookCase(unittest.TestCase):
    SID = 'sess-h'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='pst-test-')
        self.root = Path(self._tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.proj = self.root / 'proj'
        self.proj.mkdir()
        self.transcript = self.proj / 'abc.jsonl'
        self.transcript.write_text('', encoding='utf-8')
        self.subdir = self.proj / 'abc' / 'subagents'
        self.subdir.mkdir(parents=True)
        self.task = self.root / 'repo' / 'docs' / 'task-id' / 'r66-x'
        self.task.mkdir(parents=True)
        self.runtime = self.home / '.effort-router' / 'runtime' / self.SID
        self.permits = self.home / '.effort-router' / 'permits'

    def tearDown(self):
        self._tmp.cleanup()

    def payload(self, tool_use_id='toolu_new', sid=None, transcript=True):
        body = {'session_id': sid or self.SID, 'tool_name': 'Agent', 'tool_use_id': tool_use_id}
        if transcript:
            body['transcript_path'] = str(self.transcript)
        return body

    def meta(self, name, data):
        (self.subdir / name).write_text(json.dumps(data), encoding='utf-8')

    def ledger(self, entries):
        self.runtime.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(e) for e in entries]
        (self.runtime / 'spawns.jsonl').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def ledger_lines(self):
        path = self.runtime / 'spawns.jsonl'
        return path.read_text(encoding='utf-8').splitlines() if path.exists() else []

    def permit(self, count, phase='implement', sid=None, task_dir=None, write_state=True,
               expires_epoch=None):
        if write_state:
            (self.task / 'state.json').write_text(json.dumps({'phase': phase}), encoding='utf-8')
        self.permits.mkdir(parents=True, exist_ok=True)
        body = {'schema': 1, 'session_id': sid or self.SID, 'permits': [{
            'task_id': 'r66-x', 'task_dir': str(task_dir or self.task), 'platforms': ['claude-code'],
            'count': count, 'issued_utc': '2026-12-13T00:00:00Z', 'directive_sha256': 'x',
            'expires_epoch': time.time() + 3600 if expires_epoch is None else expires_epoch,
            'audit': 'parallel-gate-x.json'}]}
        (self.permits / f'{sid or self.SID}.json').write_text(json.dumps(body), encoding='utf-8')

    def running_meta(self, name, tool_use_id):
        self.meta(name, {'toolUseId': tool_use_id, 'finished': False})


class CountingTests(HookCase):
    def test_h1_zero_running_allows_and_records(self):  # H1
        code, deny, out = run_hook(self.home, self.payload('toolu_1'))
        self.assertEqual((code, out), (0, ''))
        self.assertEqual(len(self.ledger_lines()), 1)

    def test_h2_unfinished_without_permit_denies(self):  # H2
        self.running_meta('agent-a.meta.json', 'toolu_a')
        code, deny, _ = run_hook(self.home, self.payload())
        self.assertEqual(code, 0)
        self.assertTrue(is_deny(deny))
        self.assertIn('EFFORT_ROUTER_PARALLEL_HOOK=0', deny['hookSpecificOutput']['permissionDecisionReason'])

    def test_h3_permit_count_covers_running(self):  # H3
        self.running_meta('agent-a.meta.json', 'toolu_a')
        self.permit(3)
        code, deny, _ = run_hook(self.home, self.payload(), env=None)
        self.assertIsNone(deny)
        self.assertEqual(code, 0)

    def test_h4_permit_count_too_small(self):  # H4
        self.running_meta('agent-a.meta.json', 'toolu_a')
        self.running_meta('agent-b.meta.json', 'toolu_b')
        self.permit(2)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_h5_task_phase_invalid_denies(self):  # H5
        self.running_meta('agent-a.meta.json', 'toolu_a')
        for phase in ('done', 'cancelled', 'blocked'):
            with self.subTest(phase=phase):
                self.permit(5, phase=phase)
                _, deny, _ = run_hook(self.home, self.payload())
                self.assertTrue(is_deny(deny))
        self.permit(5, write_state=False)
        (self.task / 'state.json').unlink()
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_h5_valid_phases_allow(self):
        self.running_meta('agent-a.meta.json', 'toolu_a')
        for phase in ('plan', 'adversary', 'implement', 'review', 'verify'):
            with self.subTest(phase=phase):
                self.permit(2, phase=phase)
                _, deny, _ = run_hook(self.home, self.payload())
                self.assertIsNone(deny)
                self.assertTrue(self.ledger_lines())

    def test_h6_permit_of_other_session_denies(self):  # H6
        self.running_meta('agent-a.meta.json', 'toolu_a')
        self.permit(5, sid='sess-other')
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))
        # 파일명은 본 세션이지만 내용의 session_id가 다른 허가 → 세션 불일치로 거부
        (self.permits / f'{self.SID}.json').write_text(
            (self.permits / 'sess-other.json').read_text(encoding='utf-8'), encoding='utf-8')
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_h7_ledger_entry_without_meta_counts(self):  # H7
        self.ledger([{'tool_use_id': 'toolu_old', 'ts': time.time()}])
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_h8_ledger_entry_finished_is_not_counted(self):  # H8
        self.ledger([{'tool_use_id': 'toolu_old', 'ts': time.time()}])
        self.meta('agent-old.meta.json', {'toolUseId': 'toolu_old', 'finished': True})
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertIsNone(deny)

    def test_h9_orphan_with_error_result_not_counted(self):  # H9
        self.ledger([{'tool_use_id': 'toolu_gone', 'ts': time.time() - 600}])
        error_line = {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'toolu_gone', 'is_error': True, 'content': 'denied'}]}}
        self.transcript.write_text(json.dumps(error_line) + '\n', encoding='utf-8')
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertIsNone(deny)

    def test_h9_orphan_without_error_result_still_counts(self):
        self.ledger([{'tool_use_id': 'toolu_gone', 'ts': time.time() - 600}])
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_h9_recent_orphan_with_error_result_ends_immediately(self):
        # r66 fix1(MEDIUM-1): 오류로 끝난 호출은 120초 대기 없이 즉시 종료로 본다
        self.ledger([{'tool_use_id': 'toolu_new2', 'ts': time.time()}])
        error_line = {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'toolu_new2', 'is_error': True}]}}
        self.transcript.write_text(json.dumps(error_line) + '\n', encoding='utf-8')
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertIsNone(deny)

    def test_expired_permit_denies(self):  # fix1 MEDIUM-2: 만료 허가는 무효
        self.running_meta('agent-a.meta.json', 'toolu_a')
        self.permit(3, expires_epoch=time.time() - 5)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_revoked_permit_denies(self):  # fix1 MEDIUM-2: 철회 후 같은 과업 허가는 무효
        self.running_meta('agent-a.meta.json', 'toolu_a')
        self.permit(3)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertIsNone(deny)
        code, out, _ = run_gate_revoke(self.home, self.task)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['revoked'], 1)
        _, deny, _ = run_hook(self.home, self.payload('toolu_next'))
        self.assertTrue(is_deny(deny))

    def test_finished_entries_are_pruned_from_ledger(self):  # fix1 HIGH-2: 종료 항목 정리
        now = time.time()
        self.ledger([{'tool_use_id': 'toolu_done', 'ts': now - 30},
                     {'tool_use_id': 'toolu_live', 'ts': now - 10}])
        self.meta('agent-done.meta.json', {'toolUseId': 'toolu_done', 'finished': True})
        self.running_meta('agent-live.meta.json', 'toolu_live')
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))
        remaining = [json.loads(x)['tool_use_id'] for x in self.ledger_lines()]
        self.assertEqual(remaining, ['toolu_live'])

    def test_symlinked_meta_counts_as_running(self):  # fix1 LOW: 비정규 파일은 실행 중(fail-closed)
        target = self.root / 'outside.json'
        target.write_text(json.dumps({'toolUseId': 'toolu_s', 'finished': True}), encoding='utf-8')
        (self.subdir / 'agent-link.meta.json').symlink_to(target)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_oversize_meta_counts_as_running(self):  # fix1 LOW: 상한 초과는 판별 불가
        big = {'toolUseId': 'toolu_big', 'finished': True, 'pad': 'x' * (1 << 20)}
        self.meta('agent-big.meta.json', big)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_symlinked_ledger_fails_closed(self):  # fix1 LOW: record_spawn은 심볼릭 링크를 따르지 않는다
        target = self.root / 'elsewhere.jsonl'
        target.write_text('', encoding='utf-8')
        self.runtime.mkdir(parents=True, exist_ok=True)
        (self.runtime / 'spawns.jsonl').symlink_to(target)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))
        self.assertEqual(target.read_text(encoding='utf-8'), '')

    def test_deny_reason_points_to_serial_retry(self):  # fix1 MEDIUM-1: 게이트 실행을 유도하지 않는다
        self.running_meta('agent-a.meta.json', 'toolu_a')
        _, deny, _ = run_hook(self.home, self.payload())
        reason = deny['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('직렬로 다시 시도', reason)
        self.assertNotIn('parallel_gate.py', reason)

    def test_h13_unparseable_meta_counts(self):  # H13
        (self.subdir / 'agent-bad.meta.json').write_text('{not json', encoding='utf-8')
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_meta_without_finished_key_counts(self):
        self.meta('agent-x.meta.json', {'toolUseId': 'toolu_x'})
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_h15_current_id_excluded_and_absent_id_works(self):  # H15
        self.ledger([{'tool_use_id': 'toolu_same', 'ts': time.time()}])
        _, deny, _ = run_hook(self.home, self.payload('toolu_same'))
        self.assertIsNone(deny)
        body = self.payload()
        body.pop('tool_use_id')
        _, deny, _ = run_hook(self.home, body)
        self.assertTrue(is_deny(deny))

    def test_no_transcript_uses_ledger_only(self):
        self.ledger([{'tool_use_id': 'toolu_old', 'ts': time.time()}])
        _, deny, _ = run_hook(self.home, self.payload(transcript=False))
        self.assertTrue(is_deny(deny))


class FailClosedAndSwitchTests(HookCase):
    def test_h11_garbage_stdin_denies_with_off_switch_hint(self):  # H11
        code, deny, _ = run_hook(self.home, None, raw=b'{not json')
        self.assertEqual(code, 0)
        self.assertTrue(is_deny(deny))
        reason = deny['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('stdin_invalid', reason)
        self.assertIn('EFFORT_ROUTER_PARALLEL_HOOK=0', reason)

    def test_session_id_invalid_denies(self):
        _, deny, _ = run_hook(self.home, self.payload(sid='../escape'))
        self.assertTrue(is_deny(deny))
        self.assertFalse((self.home / '.effort-router').joinpath('escape').exists())

    def test_h12_off_switch_is_noop(self):  # H12
        code, deny, out = run_hook(self.home, None, raw=b'garbage',
                                   env={'EFFORT_ROUTER_PARALLEL_HOOK': '0'})
        self.assertEqual((code, out), (0, ''))
        self.assertFalse((self.home / '.effort-router').exists())

    def test_h10_zai_host_allows_even_with_running(self):  # H10
        self.running_meta('agent-a.meta.json', 'toolu_a')
        _, deny, out = run_hook(self.home, self.payload(), env={'ANTHROPIC_BASE_URL': ZAI_BASE})
        self.assertEqual(out, '')

    def test_h10_proxy_host_uses_general_decision(self):
        self.running_meta('agent-a.meta.json', 'toolu_a')
        _, deny, _ = run_hook(self.home, self.payload(), env={'ANTHROPIC_BASE_URL': PROXY_BASE})
        self.assertTrue(is_deny(deny))

    def test_h14_concurrent_zero_running_allows_exactly_one(self):  # H14
        procs = []
        for index in range(2):
            body = json.dumps(self.payload(f'toolu_c{index}')).encode('utf-8')
            clean = {'PATH': os.environ.get('PATH', ''), 'HOME': str(self.home),
                     'USERPROFILE': str(self.home)}
            procs.append(subprocess.Popen([sys.executable, '-I', str(HOOK)], env=clean,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE))
        outs = []
        for proc, index in zip(procs, range(2)):
            out, _ = proc.communicate(json.dumps(self.payload(f'toolu_c{index}')).encode('utf-8'),
                                      timeout=120)
            outs.append(out.decode('ascii'))
        self.assertEqual(sum(1 for out in outs if out == ''), 1, outs)
        self.assertEqual(len(self.ledger_lines()), 1)

    def test_h16_deny_schema_and_exit_zero(self):  # H16
        self.running_meta('agent-a.meta.json', 'toolu_a')
        code, deny, out = run_hook(self.home, self.payload())
        self.assertEqual(code, 0)
        body = json.loads(out)
        self.assertEqual(set(body), {'hookSpecificOutput'})
        self.assertEqual(body['hookSpecificOutput']['hookEventName'], 'PreToolUse')
        self.assertEqual(body['hookSpecificOutput']['permissionDecision'], 'deny')
        out.encode('ascii')

    def test_h11_fail_path_exit_zero(self):
        code, _, _ = run_hook(self.home, None, raw=b'\xff\xfe')
        self.assertEqual(code, 0)


if __name__ == '__main__':
    unittest.main()


class E2EDirectiveTests(HookCase):
    """fix2 E2E: 게이트 판정 → 허가 기록 → 훅의 2번째 스폰 허용·거부."""

    def setUp(self):
        super().setUp()
        (self.home / '.effort-router').mkdir(exist_ok=True)
        (self.home / '.effort-router' / 'plans.json').write_text(
            '{"schema": 1, "plans": {"claude": "max-20x"}}', encoding='utf-8')
        (self.task / 'state.json').write_text('{"phase": "implement"}', encoding='utf-8')
        self.running_meta('agent-a.meta.json', 'toolu_a')

    def gate(self, directive):
        return run_gate_cli(self.home, ['--platform', 'claude-code', '--count', '2',
                                        '--save', str(self.task), f'--directive={directive}'],
                            {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': self.SID})

    def test_e2e_negated_directive_second_spawn_denied(self):  # fix2 E2E
        code, res = self.gate('병렬로 돌리지 마세요')
        self.assertEqual((code, res['decision']), (1, 'serial'))
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_e2e_fixed_short_directive_second_spawn_allowed(self):  # fix2 E2E
        code, res = self.gate('병렬로 ㄱㄱ')
        self.assertEqual((code, res['decision']), (0, 'parallel'))
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertIsNone(deny)

    def test_permit_expiry_beyond_ttl_is_invalid(self):  # fix2 LOW: expires_epoch가 now+TTL을 넘으면 무효
        self.permit(3, expires_epoch=time.time() + 7 * 3600)
        _, deny, _ = run_hook(self.home, self.payload())
        self.assertTrue(is_deny(deny))

    def test_transcript_fifo_does_not_hang(self):  # fix2 LOW: 비정규 transcript는 열지 않는다
        if not hasattr(os, 'mkfifo'):
            self.skipTest('mkfifo 없음')
        self.transcript.unlink()
        try:
            os.mkfifo(self.transcript)
        except OSError as error:
            self.skipTest(f'mkfifo 미지원 파일시스템: {error}')
        started = time.time()
        code, deny, _ = run_hook(self.home, self.payload())
        self.assertEqual(code, 0)
        self.assertLess(time.time() - started, 10)
        self.assertTrue(is_deny(deny))   # FIFO는 판별 불가 → 실행 중 1로 세어 거부(fail-closed 방향)
