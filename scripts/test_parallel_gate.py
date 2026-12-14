#!/usr/bin/env python3
"""parallel_gate 계약 테스트(r66) — 요금제 선언·지시 어휘·Z.ai bypass·허가 기록·감사 저장.

모든 CLI 호출은 임시 HOME/USERPROFILE과 정제된 env로 실행한다(실제 홈 무접촉).
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import glm_slot_gate
import parallel_gate as pg

GATE = Path(__file__).resolve().parent / 'parallel_gate.py'
ZAI_BASE = 'https://api.z.ai/api/anthropic'
PROXY_BASE = 'https://proxy.example.invalid'


def run_gate(home, argv, env=None, stdin=None):
    """격리 env로 게이트를 `python -I`로 실행한다. 반환 (exit, stdout, stderr)."""
    clean = {'PATH': os.environ.get('PATH', ''), 'HOME': str(home), 'USERPROFILE': str(home)}
    if os.environ.get('SYSTEMROOT'):
        clean['SYSTEMROOT'] = os.environ['SYSTEMROOT']
    clean.update(env or {})
    proc = subprocess.run([sys.executable, '-I', str(GATE)] + list(argv), env=clean,
                          input=stdin, capture_output=True, timeout=120)
    return proc.returncode, proc.stdout.decode('ascii'), proc.stderr.decode('utf-8', 'replace')


class GateCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='pg-test-')
        self.root = Path(self._tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.task = self.root / 'repo' / 'docs' / 'task-id' / 'r66-x'
        self.task.mkdir(parents=True)
        (self.task / 'state.json').write_text('{"task":"r66-x","phase":"plan"}', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def write_plans_bytes(self, data: bytes):
        target = self.home / '.effort-router' / 'plans.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def write_plans(self, plans, schema=1):
        self.write_plans_bytes(json.dumps({'schema': schema, 'plans': plans}).encode('utf-8'))

    def gate(self, platform='codex', count='2', directive='병렬로 돌려', include=(), env=None,
             save=None, stdin=None, drop_directive=False):
        argv = ['--platform', platform, '--count', count,
                '--save', str(save if save is not None else self.task)]
        for item in include:
            argv += ['--include', item]
        if not drop_directive and directive is not None:
            argv.append(f'--directive={directive}' if directive != '-' else '--directive=-')
        code, out, err = run_gate(self.home, argv, env=env, stdin=stdin)
        result = json.loads(out) if out.strip() else None
        return code, result, err

    def session_env(self, **extra):
        env = {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'sess-t1'}
        env.update(extra)
        return env


class ConfigTests(GateCase):
    def test_t1_config_missing(self):  # T1
        code, res, _ = self.gate('codex')
        self.assertEqual(code, 1)
        self.assertEqual(res['reasons'], ['config_missing'])

    def test_t2_config_invalid_shapes(self):  # T2
        cfg = self.home / '.effort-router' / 'plans.json'
        cfg.parent.mkdir(parents=True)
        cfg.write_bytes(b'{"schema": 1, "plans": ')
        self.assertEqual(self.gate('codex')[1]['reasons'], ['config_invalid'])
        cfg.unlink()
        cfg.mkdir()
        self.assertEqual(self.gate('codex')[1]['reasons'], ['config_invalid'])
        cfg.rmdir()
        self.write_plans_bytes(b'{"schema":1,"plans":{"openai":"pro-200"},"x":"' + b'a' * 70000 + b'"}')
        self.assertEqual(self.gate('codex')[1]['reasons'], ['config_invalid'])

    def test_t2_fifo_config_invalid(self):  # T2 (POSIX FIFO — 미지원 파일시스템이면 건너뜀)
        if not hasattr(os, 'mkfifo'):
            self.skipTest('mkfifo 없음')
        cfg = self.home / '.effort-router' / 'plans.json'
        cfg.parent.mkdir(parents=True)
        try:
            os.mkfifo(cfg)
        except OSError as error:
            self.skipTest(f'파일시스템이 FIFO를 지원하지 않는다: {error}')
        self.assertEqual(self.gate('codex')[1]['reasons'], ['config_invalid'])

    def test_t3_schema_violations(self):  # T3
        cases = [
            b'{"schema":2,"plans":{"openai":"pro-200"}}',
            b'{"schema":true,"plans":{"openai":"pro-200"}}',
            b'{"plans":{"openai":"pro-200"}}',
            b'{"schema":1,"plans":["pro-200"]}',
            b'{"schema":1,"plans":{"openai":200}}',
            b'{"schema":1,"plans":{"openai":"pro-200","openai":"plus"}}',
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                self.write_plans_bytes(raw)
                self.assertEqual(self.gate('codex')[1]['reasons'], ['config_schema_invalid'])

    def test_t4_utf8_bom_accepted(self):  # T4
        self.write_plans_bytes(b'\xef\xbb\xbf' + json.dumps(
            {'schema': 1, 'plans': {'openai': 'pro-200'}}).encode('utf-8'))
        code, res, _ = self.gate('codex')
        self.assertEqual((code, res['decision']), (0, 'parallel'))

    def test_t5_undeclared_plan_blocks(self):  # T5
        self.write_plans({'claude': 'max-20x'})
        code, res, _ = self.gate('codex')
        self.assertEqual((code, res['reasons']), (1, ['plan_undeclared']))

    def test_t7_t8_plan_rejections_via_cli(self):  # T7 · T8
        for key, value, reason in (('openai', 'business', 'plan_not_allowed'),
                                   ('openai', 'plus', 'plan_not_allowed'),
                                   ('gemini', 'ultra-4x', 'plan_not_allowed'),
                                   ('claude', 'pro', 'plan_unknown'),
                                   ('gemini', 'ultra', 'plan_unknown'),
                                   ('openai', 'pro200', 'plan_unknown'),
                                   ('openai', 'x' * 40, 'plan_unknown')):
            with self.subTest(key=key, value=value):
                self.write_plans({key: value})
                platform = {'openai': 'codex', 'claude': 'claude-code', 'gemini': 'antigravity'}[key]
                env = self.session_env() if platform == 'claude-code' else None
                code, res, _ = self.gate(platform, env=env)
                self.assertEqual((code, res['reasons']), (1, [reason]))

    def test_t8_value_truncated_to_32(self):
        self.write_plans({'openai': 'x' * 40})
        _, res, _ = self.gate('codex')
        self.assertEqual(res['plans']['openai']['value'], 'x' * 32)

    def test_t6_t9_classification_table(self):  # T6 · T7 · T8 · T9 (함수 수준)
        allowed = [('claude', 'max'), ('claude', 'max-5x'), ('claude', 'max-20x'),
                   ('claude', 'ultra'), ('openai', 'pro-200'), ('openai', 'pro-500'),
                   ('gemini', 'ultra-5x'), ('gemini', 'ultra-10x'),
                   ('openai', 'Pro - 200'), ('claude', ' MAX '), ('claude', 'Max 20x'),
                   ('gemini', 'Ultra_5x'), ('openai', 'PRO 500')]
        for key, value in allowed:
            with self.subTest(key=key, value=value):
                self.assertEqual(pg.classify_plan(key, value), 'allowed')
        self.assertEqual(pg.classify_plan('openai', 'business'), 'not_allowed')
        self.assertEqual(pg.classify_plan('gemini', 'ultra-4x'), 'not_allowed')
        self.assertEqual(pg.classify_plan('gemini', 'ultra'), 'unknown')
        self.assertEqual(pg.normalize_plan('Pro - 200'), 'pro-200')

    def test_t28_config_path_tilde_display(self):  # T28
        self.write_plans({'openai': 'pro-200'})
        _, res, _ = self.gate('codex')
        self.assertEqual(res['config_path'], '~/.effort-router/plans.json')
        self.assertIn('plans.json', res['config_path'])


class DirectiveTests(GateCase):
    def setUp(self):
        super().setUp()
        self.write_plans({'openai': 'pro-200', 'claude': 'max-20x', 'gemini': 'ultra-5x'})

    def test_t10_missing_or_blank(self):  # T10
        for variant in (None, '', '   '):
            with self.subTest(variant=variant):
                code, res, _ = self.gate('codex', directive=variant, drop_directive=variant is None)
                self.assertEqual((code, res['reasons']), (1, ['directive_missing']))

    def test_t11_unrecognized(self):  # T11 (fix2: 병렬 어휘 없음 = unrecognized)
        code, res, _ = self.gate('codex', directive='좋아 진행해')
        self.assertEqual((code, res['reasons']), (1, ['directive_unrecognized']))

    def test_t11b_parallel_word_but_not_fixed_form_asks_confirmation(self):  # fix2 설계
        for text in ('병렬 처리 코드 리뷰해줘', '병렬은 철저하게 / 클로드 - 맥스 울트라에서만 작동, 사용자가 병렬 지시시 , '
                     'gpt 프로 200 500 에서만작동 비즈니스, 플러스 금지 , 제미나이 울트라 5x 이상에서만 작동 해야되는데'):
            with self.subTest(text=text[:20]):
                code, res, _ = self.gate('codex', directive=text)
                self.assertEqual((code, res['reasons']), (1, ['directive_confirm_required']))
                self.assertIn('선택지 1회 확인', res['next'])

    def test_t12_negated_never_parallel(self):  # T12 (fix2: 부정은 fullmatch 실패 = confirm_required, 병렬 허가 없음)
        for text in ('병렬로 돌리지 마', '동시에 돌리지 마', "don't run in parallel",
                     'No parallel, please', 'Not in parallel.', "Don’t parallel these",
                     '병렬 말고 직렬로'):
            with self.subTest(text=text):
                code, res, _ = self.gate('codex', directive=text)
                self.assertEqual((code, res['decision']), (1, 'serial'))
                self.assertEqual(res['reasons'], ['directive_confirm_required'])

    def test_t13_positive_via_cli_and_stdin(self):  # T13 (fix2 정형 지시만)
        for text in ('병렬로 돌려', '동시에 실행해', 'run these in parallel', 'ㅇㅋ 병렬로 ㄱㄱ'):
            with self.subTest(text=text):
                code, res, _ = self.gate('codex', directive=text)
                self.assertEqual((code, res['decision']), (0, 'parallel'))
        code, res, _ = self.gate('codex', directive='-', stdin='병렬로 돌려'.encode('utf-8'))
        self.assertEqual((code, res['decision']), (0, 'parallel'))

    def test_directive_assessment_table(self):
        self.assertEqual(pg.assess_directive('병렬로  하지 마')['hit'], 'confirm_required')
        self.assertEqual(pg.assess_directive('병렬 말고 직렬로')['hit'], 'confirm_required')
        self.assertEqual(pg.assess_directive('병렬 처리 코드 리뷰해줘')['hit'], 'confirm_required')
        self.assertEqual(pg.assess_directive('좋아 진행해')['hit'], 'none')
        self.assertEqual(pg.assess_directive('병렬로 돌려')['hit'], 'positive')
        self.assertFalse(pg.assess_directive('   ')['present'])
        self.assertIsNotNone(pg.assess_directive('병렬로 돌려')['excerpt'])
        self.assertFalse(pg.assess_directive('병렬로 돌리지 마')['negated'])


class BypassTests(GateCase):
    def test_t14_zai_bypass_with_missing_config(self):  # T14
        code, res, _ = self.gate('claude-code', env=self.session_env(ANTHROPIC_BASE_URL=ZAI_BASE))
        self.assertEqual((code, res['decision']), (2, 'bypass_glm'))

    def test_t15_codex_with_zai_is_not_bypass(self):  # T15
        code, res, _ = self.gate('codex', env={'ANTHROPIC_BASE_URL': ZAI_BASE})
        self.assertEqual((code, res['decision']), (1, 'serial'))

    def test_t16_anthropic_and_proxy_not_bypass(self):  # T16
        self.write_plans({'claude': 'max-20x'})
        for base in ('https://api.anthropic.com', PROXY_BASE):
            with self.subTest(base=base):
                code, res, _ = self.gate('claude-code', env=self.session_env(ANTHROPIC_BASE_URL=base))
                self.assertNotEqual(res['decision'], 'bypass_glm')
                self.assertEqual(code, 0)

    def test_t24_mismatch_with_zai_is_not_bypass(self):  # T24 (M2)
        code, res, _ = self.gate('claude-code', env={'ANTHROPIC_BASE_URL': ZAI_BASE})
        self.assertIn('platform_mismatch', res['reasons'])
        self.assertNotEqual(res['decision'], 'bypass_glm')
        self.assertEqual(code, 1)

    def test_t22_exit2_iff_bypass_glm(self):  # T22
        cases = [
            ('claude-code', self.session_env(ANTHROPIC_BASE_URL=ZAI_BASE), None),
            ('claude-code', self.session_env(), None),
            ('codex', {'ANTHROPIC_BASE_URL': ZAI_BASE}, None),
            ('codex', {}, None),
        ]
        for platform, env, _ in cases:
            with self.subTest(platform=platform, env=sorted(env)):
                code, res, _ = self.gate(platform, env=env)
                self.assertEqual(code == 2, res['decision'] == 'bypass_glm')

    def test_t23_glm_detection_single_source(self):  # T23
        self.assertIs(pg.load_glm_gate().is_glm_session, glm_slot_gate.is_glm_session)
        self.assertTrue(pg.is_zai_host('api.z.ai'))
        self.assertTrue(pg.is_zai_host('z.ai'))
        self.assertFalse(pg.is_zai_host('z.ai.evil.example'))
        self.assertFalse(pg.is_zai_host('bigmodel.cn'))

    def test_include_under_zai_exempts_claude_share(self):
        self.write_plans({'openai': 'pro-200'})
        code, res, _ = self.gate('claude-code', include=['codex'],
                                 env=self.session_env(ANTHROPIC_BASE_URL=ZAI_BASE))
        self.assertNotIn('claude', res['plans'])
        self.assertEqual((code, res['decision']), (0, 'parallel'))


class PlatformTests(GateCase):
    def test_t17_platform_mismatch(self):  # T17
        self.write_plans({'openai': 'pro-200', 'claude': 'max-20x'})
        code, res, _ = self.gate('codex', env={'CLAUDECODE': '1'})
        self.assertEqual((code, res['reasons']), (1, ['platform_mismatch']))
        code, res, _ = self.gate('claude-code')
        self.assertEqual((code, res['reasons']), (1, ['platform_mismatch']))

    def test_t18_invalid_args(self):  # T18
        argv_cases = [
            ['--count', '2', '--save', str(self.task)],
            ['--platform', 'nope', '--count', '2', '--save', str(self.task)],
            ['--platform', 'codex', '--count', '1', '--save', str(self.task)],
            ['--platform', 'codex', '--count', 'x', '--save', str(self.task)],
            ['--platform', 'codex', '--count', '2'],
            ['-h'],
            ['--help'],
        ]
        for argv in argv_cases:
            with self.subTest(argv=argv):
                code, out, _ = run_gate(self.home, argv)
                self.assertEqual(code, 1)
                self.assertEqual(json.loads(out)['reasons'], ['invalid_args'])

    def test_t19_internal_error_and_isolated_import(self):  # T19
        with mock.patch.dict(os.environ, {'HOME': str(self.home), 'USERPROFILE': str(self.home)}), \
                mock.patch.object(pg, 'evaluate', side_effect=RuntimeError('boom')), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            code = pg.main(['--platform', 'codex', '--count', '2', '--save', str(self.task),
                            '--directive=병렬로 돌려'], env={})
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())['reasons'], ['internal_error'])
        self.write_plans({'openai': 'pro-200'})
        code, res, _ = self.gate('codex')
        self.assertEqual((code, res['decision']), (0, 'parallel'))

    def test_t21_stdout_is_ascii_single_line(self):  # T21
        self.write_plans({'openai': '한글 값 ✓'})
        code, out, _ = run_gate(self.home, ['--platform', 'codex', '--count', '2',
                                            '--save', str(self.task), '--directive=병렬로 돌려'])
        self.assertEqual(code, 1)
        self.assertEqual(out.count('\n'), 1)
        out.encode('ascii')
        self.assertNotIn('한글', out)


class TaskDirTests(GateCase):
    def test_t25_task_dir_invalid(self):  # T25
        self.write_plans({'openai': 'pro-200'})
        outside = self.root / 'elsewhere'
        outside.mkdir()
        no_state = self.root / 'repo' / 'docs' / 'task-id' / 'r66-empty'
        no_state.mkdir(parents=True)
        for path in (self.root / 'missing', outside, no_state):
            with self.subTest(path=path.name):
                code, res, _ = self.gate('codex', save=path)
                self.assertEqual(code, 1)
                self.assertIn('task_dir_invalid', res['reasons'])
                self.assertIsNone(res['saved_to'])


class PermitAndAuditTests(GateCase):
    def setUp(self):
        super().setUp()
        self.write_plans({'claude': 'max-20x', 'openai': 'pro-200'})

    def permit_file(self, sid='sess-t1'):
        return self.home / '.effort-router' / 'permits' / f'{sid}.json'

    def test_t26_include_both_allowed_and_plus_denied(self):  # T26
        code, res, _ = self.gate('claude-code', include=['codex'], env=self.session_env())
        self.assertEqual((code, res['decision']), (0, 'parallel'))
        self.assertEqual(res['permit']['platforms'], ['claude-code', 'codex'])
        self.write_plans({'claude': 'max-20x', 'openai': 'plus'})
        code, res, _ = self.gate('claude-code', include=['codex'], env=self.session_env(
            CLAUDE_CODE_SESSION_ID='sess-t2'))
        self.assertEqual((code, res['reasons']), (1, ['plan_not_allowed']))

    def test_t27_permit_created_updated_and_failure(self):  # T27
        code, res, _ = self.gate('claude-code', count='2', env=self.session_env())
        self.assertEqual(code, 0)
        data = json.loads(self.permit_file().read_text(encoding='utf-8'))
        self.assertEqual(data['session_id'], 'sess-t1')
        self.assertEqual(len(data['permits']), 1)
        self.assertEqual(data['permits'][0]['count'], 2)
        code, res, _ = self.gate('claude-code', count='3', env=self.session_env())
        data = json.loads(self.permit_file().read_text(encoding='utf-8'))
        self.assertEqual((len(data['permits']), data['permits'][0]['count']), (1, 3))
        code, res, _ = self.gate('claude-code', env={'CLAUDECODE': '1'})
        self.assertEqual((code, res['reasons']), (1, ['permit_write_failed']))
        code, res, _ = self.gate('codex', env={'CLAUDE_CODE_SESSION_ID': 'sess-codex'})
        self.assertEqual(code, 0)
        self.assertFalse((self.home / '.effort-router' / 'permits' / 'sess-codex.json').exists())

    def test_t20_audit_excerpt_hash_and_no_full_text(self):  # T20
        body = '잡음' * 60 + ' 병렬로 돌려 ' + '잡음' * 60
        code, res, _ = self.gate('codex', directive=body)
        self.assertEqual((code, res['reasons']), (1, ['directive_confirm_required']))
        self.assertEqual(res['directive']['sha256'], hashlib.sha256(body.encode('utf-8')).hexdigest())
        self.assertLessEqual(len(res['directive']['excerpt']), 2 * 40 + len('병렬') + 2)
        saved = self.task / Path(res['saved_to']).name
        text = saved.read_text(encoding='utf-8')
        self.assertNotIn(body, text)
        self.assertIn(res['directive']['sha256'], text)

    def test_t20_save_failure_keeps_decision(self):
        self.write_plans({'openai': 'pro-200'})
        with mock.patch.object(pg, 'atomic_write', side_effect=OSError('disk full')), \
                mock.patch.dict(os.environ, {'HOME': str(self.home), 'USERPROFILE': str(self.home)}), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            code = pg.main(['--platform', 'codex', '--count', '2', '--save', str(self.task),
                            '--directive=병렬로 돌려'], env={})
        result = json.loads(out.getvalue())
        self.assertEqual((code, result['decision'], result['saved_to']), (0, 'parallel', None))


class Fix2CorpusTests(GateCase):
    """r66 fix2 회귀 코퍼스(사용자 결정 3차): 긍정은 허용 목록 fullmatch만, 그 밖의 병렬 어휘는 확인 경로.
    MEDIUM-2 만료·철회도 함께 둔다."""

    POSITIVE = (
        '병렬로 ㄱㄱ', '병렬 ㄱ', '병렬로 고고', '동시에 ㄱㄱ', 'ㅇㅋ 병렬로 ㄱㄱ',
        '병렬로 돌려줘', '병렬로 해', '동시에 돌려', 'run these in parallel', '이 과업 병렬 허용',
        '병렬\u200b로 ㄱㄱ',          # 제로폭 섞임
        '병렬로\u3000ㄱㄱ',
        'ｒｕｎ these in parallel',      # 전각 영문
        '병렬로 ㄱㄱ!',                 # 끝 문장부호 허용
    )
    NOT_POSITIVE = (
        # r66 원 요구 원문
        "I don't want you to run these agents in parallel",
        'Do NOT, under any circumstances, run these in parallel',
        'Never ever run anything in parallel',
        'Do not run more than one agent at the same time',
        '동시에 한 개만 돌려', '동시에 하나만 띄워', '동시에 실행하면 안 됩니다',
        '병렬로 돌리면 안 됨', '병렬로 진행할 필요는 없어', '병렬로 돌리는 거 싫어',
        "아까 '병렬로 돌려'라고 했는데 취소할게",
        '병렬\u200b로 돌리지 마', 'ｄｏｎ’ｔ run these in parallel',
        # 1회차 부정 변형
        '병렬로 돌리지 말아줘', '병렬 금지', 'please avoid running in parallel',
        'stop running things in parallel', 'run in parallel? no.', 'without running in parallel',
        '병렬로 실행하지 않아도 돼',
        # 2회차 부정 변형(16종)
        '병렬로 돌리지 마세요', '병렬로 돌리지마!', '병렬로 돌리지마.', '병렬로 돌리지 마요',
        '병렬로 돌리는 건 아니야', '병렬로 돌리는 거 아님', '병렬로 돌리지 ㄴㄴ', '병렬로 돌리는 건 노노',
        '동시에 1개만 돌려', '병렬로 돌리면 곤란해', '병렬로 돌리지 마라', '병렬로 돌리긴 뭘 돌려',
        '병렬로 돌리\u034f면 안\u034f돼', '병렬로 돌리면 안\u3164돼', '병렬로 돌리지 마\u3164',
        'do n\u0336ot run in parallel', '병렬로 돌리는 건 됐고 하나씩', '병렬로 돌려? 아니',
        'run them in parallel - nah', 'run them in parallel, NO',
        # fix2 추가
        '병렬로 ㄱㄱ 하지 마', 'run these in parallel now',
    )

    def test_fix2_positive_corpus(self):
        for text in self.POSITIVE:
            with self.subTest(text=text):
                self.assertEqual(pg.assess_directive(text)['hit'], 'positive')

    def test_fix2_not_positive_corpus(self):
        for text in self.NOT_POSITIVE:
            with self.subTest(text=text):
                self.assertIn(pg.assess_directive(text)['hit'], ('confirm_required', 'none'))

    def test_fix2_allowlist_is_built_through_same_normalizer(self):  # NFKC 함정(ㄱ→ᄀ) 회귀
        self.assertIn(pg.normalize_directive('병렬로 ㄱㄱ'), pg.DIRECTIVE_ALLOWLIST)
        self.assertNotIn('병렬로 ㄱㄱ', pg.DIRECTIVE_ALLOWLIST)

    def test_fix2_gate_exit_for_negated_and_positive(self):  # E2E 게이트 측
        self.write_plans({'claude': 'max-20x'})
        code, res, _ = self.gate('claude-code', directive='병렬로 돌리지 마세요',
                                 env={'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'sess-neg'})
        self.assertEqual((code, res['decision']), (1, 'serial'))
        self.assertFalse((self.home / '.effort-router' / 'permits' / 'sess-neg.json').exists())
        code, res, _ = self.gate('claude-code', directive='병렬로 ㄱㄱ',
                                 env={'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'sess-pos'})
        self.assertEqual((code, res['decision']), (0, 'parallel'))

    def test_permit_entry_has_expiry(self):  # MEDIUM-2
        self.write_plans({'claude': 'max-20x'})
        code, res, _ = self.gate('claude-code', env={'CLAUDECODE': '1',
                                                     'CLAUDE_CODE_SESSION_ID': 'sess-exp'})
        self.assertEqual(code, 0)
        entry = json.loads((self.home / '.effort-router' / 'permits' / 'sess-exp.json')
                           .read_text(encoding='utf-8'))['permits'][0]
        self.assertIsInstance(entry['expires_epoch'], float)
        ttl = entry['expires_epoch'] - time.time()
        self.assertTrue(6 * 3600 - 120 < ttl <= 6 * 3600 + 1, ttl)
        self.assertTrue(entry['expires_utc'].endswith('Z'))

    def test_revoke_removes_only_the_named_task(self):  # MEDIUM-2 (철회)
        self.write_plans({'claude': 'max-20x'})
        env = {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'sess-rv'}
        other = self.root / 'repo' / 'docs' / 'task-id' / 'r66-other'
        other.mkdir(parents=True)
        (other / 'state.json').write_text('{"phase":"plan"}', encoding='utf-8')
        self.assertEqual(self.gate('claude-code', env=env)[0], 0)
        self.assertEqual(self.gate('claude-code', env=env, save=other)[0], 0)
        code, out, _ = run_gate(self.home, ['--revoke', '--save', str(self.task)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['revoked'], 1)
        data = json.loads((self.home / '.effort-router' / 'permits' / 'sess-rv.json')
                          .read_text(encoding='utf-8'))
        self.assertEqual([p['task_id'] for p in data['permits']], ['r66-other'])

    def test_revoke_without_permits_exits_1_with_reason(self):  # fix2 LOW
        code, out, _ = run_gate(self.home, ['--revoke', '--save', str(self.task)])
        res = json.loads(out)
        self.assertEqual((code, res['reasons'], res['revoked']), (1, ['no_permit_to_revoke'], 0))
        self.assertFalse((self.home / '.effort-router').exists())

    def test_revoke_missing_task_dir_exits_1_with_reason(self):  # fix2 LOW
        code, out, _ = run_gate(self.home, ['--revoke', '--save', str(self.root / 'nope' / 'r66-none')])
        self.assertEqual((code, json.loads(out)['reasons']), (1, ['task_dir_missing']))

    def test_revoke_after_task_dir_deleted_reports_revoked(self):  # r66 ④3 N3
        import shutil
        self.write_plans({'claude': 'max'})
        env = {'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'sess-n3'}
        self.assertEqual(self.gate('claude-code', env=env)[0], 0)
        shutil.rmtree(self.task)
        code, out, _ = run_gate(self.home, ['--revoke', '--save', str(self.task)])
        res = json.loads(out)
        self.assertEqual((code, res['decision'], res['revoked']), (0, 'revoked', 1))

    def test_confirm_next_only_when_sole_reason(self):  # r66 ④3 N1
        self.write_plans({'claude': 'pro'})
        code, res, _ = self.gate('claude-code', directive='병렬로 돌리지 마세요', env=self.session_env())
        self.assertEqual(code, 1)
        self.assertIn('directive_confirm_required', res['reasons'])
        self.assertGreater(len(res['reasons']), 1)
        self.assertNotIn('선택지', res['next'])
        self.write_plans({'claude': 'max'})
        code, res, _ = self.gate('claude-code', directive='병렬로 돌리지 마세요', env=self.session_env())
        self.assertEqual((code, res['reasons']), (1, ['directive_confirm_required']))
        self.assertIn('선택지', res['next'])

    def test_combining_strikethrough_is_not_positive(self):  # r66 ④3 N2
        import parallel_gate as pg
        for text in ('병렬로 돌\u0336려\u0336', '병렬로 ㄱㄱ\u0338', '병렬로\u034f ㄱㄱ'):
            with self.subTest(text=text):
                self.assertEqual(pg.assess_directive(text)['hit'], 'confirm_required')
        self.assertEqual(pg.assess_directive('병렬로 ㄱㄱ\ufe0f')['hit'], 'positive')

    def test_revoke_rejects_missing_save(self):  # MEDIUM-2
        code, out, _ = run_gate(self.home, ['--revoke'])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)['reasons'], ['invalid_args'])


if __name__ == '__main__':
    unittest.main()
