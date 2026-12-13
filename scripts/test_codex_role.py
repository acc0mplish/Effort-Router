#!/usr/bin/env python3
"""r64 Phase 1 — codex_role.py 단위·통합 테스트(임시 git 저장소 + 가짜 codex).

가짜 codex(fake_codex.py)는 임시 디렉터리에 생성하고 FAKE_CODEX_MODE로 동작을 고른다.
argv·stdin은 FAKE_CODEX_DUMP에 JSON으로 덤프한다. platforms/codex-agents 원본 TOML은
읽기만 하며, drift 테스트는 임시 복사본만 변조한다. 테스트 이름 키워드(-k):
agent_type · role_partition · cmd_args · exit2_requires_unchanged · write_role_registry ·
b_check · target_outside · binary_resolution · signal_reap.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
CLI = SCRIPTS / 'codex_role.py'
AGENTS = ROOT / 'platforms' / 'codex-agents'
sys.path.insert(0, str(SCRIPTS))

import codex_role  # noqa: E402
from configure_codex_plan import expected_agents  # noqa: E402

ENV_BIN = 'EFFORT_ROUTER_CODEX_BIN'
STRIP_ENV = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', ENV_BIN)

FAKE_CODEX_SRC = r'''
import json, os, subprocess, sys, time
from pathlib import Path

argv = sys.argv[1:]
stdin_text = sys.stdin.buffer.read().decode("utf-8")
dump = os.environ.get("FAKE_CODEX_DUMP")
if dump:
    Path(dump).write_text(json.dumps({"argv": argv, "stdin": stdin_text}, ensure_ascii=False), encoding="utf-8")
last = argv[argv.index("-o") + 1] if "-o" in argv else None
workdir = argv[argv.index("-C") + 1]
mode = os.environ.get("FAKE_CODEX_MODE", "ok")

def write_last(text):
    if last:
        Path(last).write_text(text, encoding="utf-8")

if mode == "ok":
    write_last("LAST OK"); sys.exit(0)
if mode == "empty":
    write_last(""); sys.exit(0)
if mode == "usage":
    print("error: unexpected argument '--x' found\n\nUsage: codex exec [OPTIONS]", file=sys.stderr); sys.exit(2)
if mode == "fail401":
    print("unexpected status 401 Unauthorized: token expired", file=sys.stderr); sys.exit(1)
if mode == "fail400":
    print("400 Bad Request: model 'gpt-6.2-sol' is not supported when using Codex with a ChatGPT account", file=sys.stderr); sys.exit(1)
if mode == "crash":
    print("boom", file=sys.stderr); sys.exit(3)
if mode == "fail401_write":
    (Path(workdir) / "partial.txt").write_text("partial", encoding="utf-8")
    print("401 Unauthorized token expired", file=sys.stderr); sys.exit(1)
if mode == "sleep":
    time.sleep(60)
if mode in ("grandchild", "grandchild_hang"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(os.environ["FAKE_CODEX_PIDFILE"]).write_text(json.dumps({"codex": os.getpid(), "child": child.pid}), encoding="utf-8")
    if mode == "grandchild":
        write_last("LAST GC"); sys.exit(0)
    time.sleep(60)
print("unknown mode", file=sys.stderr); sys.exit(9)
'''


def clean_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV}
    env.update({'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
                'GIT_AUTHOR_NAME': 'codex-role-test', 'GIT_AUTHOR_EMAIL': 'codex-role-test@example.com',
                'GIT_COMMITTER_NAME': 'codex-role-test', 'GIT_COMMITTER_EMAIL': 'codex-role-test@example.com'})
    if extra:
        env.update(extra)
    return env


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-c', 'core.autocrlf=false', *args], cwd=str(cwd),
                          capture_output=True, text=True, encoding='utf-8', env=clean_env())


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat = Path(f'/proc/{pid}/stat')
    if stat.exists():
        try:
            state = stat.read_text().rsplit(')', 1)[1].split()[0]
        except (OSError, IndexError):
            return True
        return state != 'Z'
    return True


class Fixture(unittest.TestCase):
    """main 저장소 + 등록 워크트리(repo-worktrees/r64) + task-dir(gitignored) + 가짜 codex."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / 'repo'
        self.wt = self.root / 'repo-worktrees' / 'r64'
        self.task = self.repo / 'docs' / 'task-id' / 'r64'
        self.fake = self.root / 'fake_codex.py'
        self.fake.write_text(FAKE_CODEX_SRC, encoding='utf-8')
        self.repo.mkdir(parents=True)
        git(self.repo, 'init', '-q')
        (self.repo / '.gitignore').write_text('docs/task-id/\n*.ignored\n', encoding='utf-8')
        (self.repo / 'tracked.txt').write_text('v1\n', encoding='utf-8')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', 'init')
        self.wt.parent.mkdir(parents=True)
        proc = git(self.repo, 'worktree', 'add', '-q', '-b', 'r64-wt', str(self.wt))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.task.mkdir(parents=True)
        self.cwd = self.root / 'cwd'  # 가짜 codex와 분리된 실행 cwd(cwd 아래 바이너리는 거부 대상)
        self.cwd.mkdir()
        self.brief = self.task / 'brief.md'
        self.brief.write_text('검토 요청 BRIEF-MARKER-7731', encoding='utf-8')

    def tearDown(self):
        self._tmp.cleanup()

    def write_registry(self, path: Path, done_utc=None) -> None:
        reg = {'version': 1, 'gate': 'worktree_gate', 'task': 'r64', 'path': str(path),
               'branch': 'r64-wt', 'base_ref': 'HEAD', 'base_sha': 'x', 'created_utc': '2026-12-13T00:00:00Z',
               'done_utc': done_utc, 'salvage_commit': None, 'dropped_branch_tip': None}
        (self.task / 'worktree.json').write_text(json.dumps(reg), encoding='utf-8')

    def run_cli(self, *args: str, env_extra: dict | None = None):
        proc = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True,
                              encoding='utf-8', env=clean_env(env_extra), cwd=str(self.cwd), timeout=120)
        payload = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc.returncode, payload, proc.stderr

    def exec_args(self, role: str, workdir: Path | None = None, timeout: str = '60') -> list[str]:
        return ['exec', '--role', role, '--workdir', str(workdir or self.wt), '--task-dir', str(self.task),
                '--brief', str(self.brief), '--codex-bin', str(self.fake), '--timeout', timeout]

    def fake_env(self, mode: str) -> dict:
        return {'FAKE_CODEX_MODE': mode, 'FAKE_CODEX_DUMP': str(self.root / f'dump-{mode}.json'),
                'FAKE_CODEX_PIDFILE': str(self.root / f'pids-{mode}.json')}

    def dump(self, mode: str) -> dict:
        return json.loads((self.root / f'dump-{mode}.json').read_text(encoding='utf-8'))

    def bprep(self, role: str = 'plan-high', *extra: str):
        return self.run_cli('b-prep', '--role', role, '--repo', str(self.repo),
                            '--task-dir', str(self.task), '--brief', str(self.brief), *extra)

    def bcheck(self, payload: dict):
        return self.run_cli('b-check', '--run-dir', payload['run_dir'],
                            '--expect-digest', payload['snapshot_sha256'])


class RolePartitionTests(Fixture):
    def test_role_partition_union_equals_expected(self):
        read, write = set(codex_role.READ_ONLY_ROLES), set(codex_role.WRITE_ROLES)
        self.assertEqual(len(codex_role.READ_ONLY_ROLES), 6)
        self.assertEqual(len(codex_role.WRITE_ROLES), 4)
        self.assertFalse(read & write)
        self.assertEqual(read | write, set(expected_agents()))

    def test_role_partition_b_prep_refuses_write_role(self):
        code, payload, err = self.bprep('coder-medium')
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'role_not_spawnable')
        self.assertIn('FAIL codex_role: role_not_spawnable', err)

    def test_role_partition_mapping_drift_refused_on_temp_copy(self):
        agents = self.root / 'agents'
        shutil.copytree(AGENTS, agents)
        path = agents / 'plan-high.toml'
        path.write_text(path.read_text(encoding='utf-8').replace('model = "gpt-6.2-sol"',
                                                                  'model = "gpt-6-luna"'), encoding='utf-8')
        code, payload, _ = self.bprep('plan-high', '--agents-dir', str(agents))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'role_mapping_drift')
        original = tomllib.loads((AGENTS / 'plan-high.toml').read_text(encoding='utf-8'))
        self.assertEqual(original['model'], 'gpt-6.2-sol')  # 원본 TOML 무변조


class AgentTypeTests(Fixture):
    def test_agent_type_spawn_payload_for_every_read_role(self):
        for role in codex_role.READ_ONLY_ROLES:
            with self.subTest(role=role):
                code, payload, _ = self.bprep(role)
                self.assertEqual(code, 0, payload)
                spawn = payload['spawn_agent']
                self.assertEqual(spawn['agent_type'], role)
                self.assertEqual(spawn['task_name'], role)
                self.assertEqual(spawn['fork_turns'], 'none')
                self.assertNotIn('model', spawn)
                self.assertNotIn('reasoning_effort', spawn)
                msg = spawn['message']
                self.assertIn('서브에이전트를 스폰하지 마라', msg)
                self.assertIn('effort-router 스킬을 다시 호출하지 마라', msg)
                nonce = re.search(r'<<<BRIEF-([0-9a-f]{16})', msg).group(1)
                self.assertIn(f'BRIEF-{nonce}>>>', msg)
                self.assertIn('BRIEF-MARKER-7731', msg)


class BCheckTests(Fixture):
    def test_b_check_clean_exit0(self):
        code, payload, _ = self.bprep('review-pr-high')
        self.assertEqual(code, 0)
        code, check, _ = self.bcheck(payload)
        self.assertEqual(code, 0, check)
        self.assertEqual(check['changed_count'], 0)

    def test_b_check_dirty_tracked_rewritten_exit1(self):
        dirty = self.repo / 'tracked.txt'
        dirty.write_text('uncommitted edit\n', encoding='utf-8')
        code, payload, _ = self.bprep('review-pr-high')
        self.assertEqual(code, 0)
        dirty.write_text('uncommitted edit\n', encoding='utf-8')  # 같은 내용이어도 mtime으로 감지
        os.utime(dirty, ns=(1_000_000_000, 1_000_000_000))
        code, check, _ = self.bcheck(payload)
        self.assertEqual(code, 1)
        self.assertEqual(check['reason'], 'readonly_violation')
        self.assertIn('tracked.txt', check['changed_paths'])

    def test_b_check_ignored_file_modified_exit1(self):
        ignored = self.repo / 'build.ignored'
        ignored.write_text('a', encoding='utf-8')
        code, payload, _ = self.bprep('review-pr-high')
        self.assertEqual(code, 0)
        ignored.write_text('bb', encoding='utf-8')
        code, check, _ = self.bcheck(payload)
        self.assertEqual(code, 1)
        self.assertIn('build.ignored', check['changed_paths'])

    def test_b_check_output_only_change_exit0(self):
        out = self.task / 'b-runs' / 'manual' / 'review-out.md'  # 출력은 b-runs 루트 아래로 강제된다
        out.parent.mkdir(parents=True)
        code, payload, _ = self.bprep('review-pr-high', '--output', str(out))
        self.assertEqual(code, 0)
        out.write_text('# review\n', encoding='utf-8')
        code, check, _ = self.bcheck(payload)
        self.assertEqual(code, 0, check)

    def test_b_check_snapshot_missing_exit2(self):
        empty = self.task / 'b-runs' / 'nothing'
        empty.mkdir(parents=True)
        code, payload, _ = self.run_cli('b-check', '--run-dir', str(empty), '--expect-digest', '0' * 64)
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'snapshot_missing')

    def test_b_check_digest_mismatch_refused(self):
        code, payload, _ = self.bprep('review-pr-high')
        self.assertEqual(code, 0)
        snap = Path(payload['run_dir']) / 'snapshot.json'
        snap.write_bytes(snap.read_bytes().replace(b'"entries": {', b'"entries": {"forged.txt": [0, 0], ', 1))
        code, check, _ = self.bcheck(payload)  # 원래 다이제스트로 대조 → 변조 탐지
        self.assertEqual(code, 2)
        self.assertEqual(check['reason'], 'snapshot_digest_mismatch')

    def test_b_check_parallel_b_prep_no_false_positive(self):
        code, lens1, _ = self.bprep('review-pr-high')
        self.assertEqual(code, 0)
        code, lens2, _ = self.bprep('plan-high')  # 렌즈 2 스냅샷 생성
        self.assertEqual(code, 0)
        out2 = Path(lens2['run_dir']) / 'lens2.md'  # 렌즈 2 산출 — b-runs 루트 아래
        out2.write_text('# lens2\n', encoding='utf-8')
        code, check, _ = self.bcheck(lens1)
        self.assertEqual(code, 0, check)  # 렌즈 1 대조에 렌즈 2 산출·스냅샷이 잡히면 안 된다
        self.assertEqual(check['changed_count'], 0)

    def test_b_check_target_subdir_change_outside_target_exit1(self):
        sub = self.repo / 'sub'
        sub.mkdir()
        (sub / 'a.txt').write_text('a', encoding='utf-8')
        code, payload, _ = self.bprep('review-pr-high', '--target', str(sub))
        self.assertEqual(code, 0)
        (self.repo / 'tracked.txt').write_text('outside target\n', encoding='utf-8')  # 지문은 저장소 전체
        code, check, _ = self.bcheck(payload)
        self.assertEqual(code, 1)
        self.assertIn('tracked.txt', check['changed_paths'])

    def test_b_check_fingerprint_budget_refused(self):
        with mock.patch.object(codex_role, 'FINGERPRINT_BUDGET', 1):
            with self.assertRaises(codex_role.Refuse) as cm:
                codex_role.fingerprint(self.repo, [])
        self.assertEqual(cm.exception.reason, 'snapshot_budget_exceeded')


class TargetOutsideTests(Fixture):
    def test_target_outside_repo_refused(self):
        outside = self.root / 'elsewhere'
        outside.mkdir()
        code, payload, _ = self.bprep('review-pr-high', '--target', str(outside))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'target_outside_parent_tree')

    def test_target_outside_output_outside_task_dir_refused(self):
        code, payload, _ = self.bprep('review-pr-high', '--output', str(self.repo / 'x.md'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'output_outside_task_dir')

    def test_target_outside_output_not_in_b_runs_refused(self):
        code, payload, _ = self.bprep('review-pr-high', '--output', str(self.task / 'review-out.md'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'output_outside_b_runs')


class ExecTests(Fixture):
    def test_exec_ok_exit0_and_last_message(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload['reason'], 'ok')
        self.assertEqual(Path(payload['last_message']).read_text(encoding='utf-8'), 'LAST OK')
        self.assertTrue(Path(payload['run_dir'], 'result.json').exists())

    def test_exec_empty_last_message_exit1(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('empty'))
        self.assertEqual(code, 1)
        self.assertEqual(payload['reason'], 'empty_last_message')

    def test_exec_crash_is_codex_failed_exit1(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('crash'))
        self.assertEqual(code, 1)
        self.assertEqual(payload['reason'], 'codex_failed')
        self.assertIn('git_status_check_required', payload['flags'])

    def test_exec_timeout_one_second_exit1(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high', timeout='1'),
                                        env_extra=self.fake_env('sleep'))
        self.assertEqual(code, 1)
        self.assertEqual(payload['reason'], 'timed_out')
        self.assertTrue(payload['timed_out'])

    @unittest.skipUnless(os.name == 'posix', 'POSIX 프로세스 그룹 검사')
    def test_exec_grandchild_group_reaped_after_normal_exit(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('grandchild'))
        self.assertEqual(code, 0, payload)
        child = json.loads((self.root / 'pids-grandchild.json').read_text(encoding='utf-8'))['child']
        deadline = time.monotonic() + 8
        while pid_alive(child) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(pid_alive(child), 'grandchild survived group kill')


class Exit2Tests(Fixture):
    def test_exit2_requires_unchanged_usage_is_cli_incompatible(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('usage'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'codex_cli_incompatible')

    def test_exit2_requires_unchanged_auth_401(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('fail401'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'auth_401')

    def test_exit2_requires_unchanged_model_400(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('fail400'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'model_unsupported_400')

    @unittest.skipUnless(os.name == 'posix', 'POSIX 실행 비트 기반 spawn 실패 재현')
    def test_exit2_requires_unchanged_spawn_failed_writes_result(self):
        not_exec = self.root / 'codex-noexec'
        not_exec.write_text('#!/bin/sh\n', encoding='utf-8')  # 실행 비트 없음 → Popen 실패
        args = self.exec_args('review-pr-high')
        args[args.index('--codex-bin') + 1] = str(not_exec)
        code, payload, _ = self.run_cli(*args, env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'codex_spawn_failed')
        runs = list((self.task / 'codex-exec').glob('*/result.json'))  # 사전 거부 stdout에는 run_dir가 없다
        self.assertEqual(len(runs), 1)
        result = json.loads(runs[0].read_text(encoding='utf-8'))
        self.assertEqual(result['exit'], 2)  # run 디렉터리 생성 후 사전 거부도 result.json을 남긴다(MED-5)
        self.assertEqual(result['reason'], 'codex_spawn_failed')

    def test_exit2_requires_unchanged_401_after_write_is_exit1(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high'), env_extra=self.fake_env('fail401_write'))
        self.assertEqual(code, 1, payload)
        self.assertEqual(payload['reason'], 'codex_failed')
        self.assertEqual(payload['changed_count'], 1)
        self.assertIn('hint:auth_401', payload['flags'])


class WriteRegistryTests(Fixture):
    def test_write_role_registry_unregistered_refused(self):
        code, payload, _ = self.run_cli(*self.exec_args('coder-medium'), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'workdir_not_registered')
        self.assertFalse((self.task / 'codex-exec').exists())

    def test_write_role_registry_other_worktree_refused(self):
        other = self.root / 'repo-worktrees' / 'r64-other'
        proc = git(self.repo, 'worktree', 'add', '-q', '-b', 'r64-other', str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.write_registry(self.wt)  # 레지스트리는 r64 워크트리만 등록한다
        code, payload, _ = self.run_cli(*self.exec_args('coder-medium', workdir=other),
                                        env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'workdir_not_registered')

    def test_write_role_registry_main_repo_refused(self):
        self.write_registry(self.repo)  # 레지스트리가 메인 저장소를 가리켜도 쓰기 워크트리로 쓸 수 없다
        code, payload, _ = self.run_cli(*self.exec_args('coder-medium', workdir=self.repo),
                                        env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'workdir_not_linked_worktree')  # 메인 루트는 .git 디렉터리 — 불변식으로 거부
        self.assertFalse((self.task / 'codex-exec').exists())

    def test_role_partition_read_role_main_root_exec_ok(self):
        code, payload, _ = self.run_cli(*self.exec_args('review-pr-high', workdir=self.repo),
                                        env_extra=self.fake_env('ok'))
        self.assertEqual(code, 0, payload)  # 읽기 역할은 메인 루트·workdir 하위 task-dir에서 실행 가능(HIGH-2)
        self.assertEqual(payload['reason'], 'ok')
        argv = self.dump('ok')['argv']
        self.assertEqual(argv[argv.index('--sandbox') + 1], 'read-only')

    def test_write_role_registry_done_refused(self):
        self.write_registry(self.wt, done_utc='2026-12-13T01:00:00Z')
        code, payload, _ = self.run_cli(*self.exec_args('coder-medium'), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'workdir_not_registered')

    def test_write_role_registry_registered_runs_workspace_write(self):
        self.write_registry(self.wt)
        code, payload, _ = self.run_cli(*self.exec_args('coder-medium'), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 0, payload)
        argv = self.dump('ok')['argv']
        self.assertEqual(argv[argv.index('--sandbox') + 1], 'workspace-write')

    def test_write_role_registry_message_forbids_commit(self):
        self.write_registry(self.wt)
        self.run_cli(*self.exec_args('coder-medium'), env_extra=self.fake_env('ok'))
        self.assertIn('커밋하지 마라', self.dump('ok')['stdin'])


class CmdArgsTests(Fixture):
    def test_cmd_args_argv_shape_read_role(self):
        code, payload, _ = self.run_cli(*self.exec_args('plan-high'), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 0, payload)
        argv = self.dump('ok')['argv']
        self.assertTrue(all('"' not in item for item in argv))
        self.assertIn(f"model_reasoning_effort={expected_agents()['plan-high'][1]}", argv)
        self.assertIn('agents.enabled=false', argv)
        self.assertEqual(argv[argv.index('--sandbox') + 1], 'read-only')
        self.assertEqual(argv[argv.index('-C') + 1], str(self.wt))
        self.assertEqual(argv[-1], '-')
        self.assertTrue(Path(argv[argv.index('-o') + 1]).is_absolute())
        self.assertIn('<<<BRIEF-', self.dump('ok')['stdin'])
        self.assertIn('BRIEF-MARKER-7731', self.dump('ok')['stdin'])

    def test_cmd_args_cmd_suffix_unsafe_detected_case_insensitive(self):
        argv = ['C:\\bin\\codex.CMD', 'exec', '-C', 'C:\\a&b']
        with self.assertRaises(codex_role.Refuse) as cm:
            codex_role.check_cmd_argv(Path('C:\\bin\\codex.CMD'), argv)
        self.assertEqual(cm.exception.reason, 'unsafe_arg')
        codex_role.check_cmd_argv(Path('C:\\bin\\codex.CMD'), ['exec', '-C', 'C:\\plain'])
        codex_role.check_cmd_argv(Path('/bin/codex'), ['exec', 'a&b'])

    @unittest.skipUnless(os.name == 'nt', 'Windows 전용 .cmd 실행 경로(Linux에서 미실행 — 보고에 미검증으로 기록)')
    def test_cmd_args_windows_cmd_runs_fake(self):
        shim = self.root / 'codex.cmd'
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{self.fake}" %*\r\n', encoding='utf-8')
        code, payload, _ = self.run_cli('exec', '--role', 'plan-high', '--workdir', str(self.wt),
                                        '--task-dir', str(self.task), '--brief', str(self.brief),
                                        '--codex-bin', str(shim), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 0, payload)

    def test_cmd_args_exec_cmd_unsafe_arg_refused_end_to_end(self):
        # cmd_exec이 check_cmd_argv를 실제로 호출하는지 확인(H4 통합). task-dir 경로의 '&'가 argv(-o)에 들어간다.
        unsafe_task = self.repo / 'docs' / 'task-id' / 'r&64'  # docs/task-id/ 는 gitignore 대상
        unsafe_task.mkdir(parents=True)
        brief = unsafe_task / 'brief.md'
        brief.write_text('x', encoding='utf-8')
        shim = self.root / 'codex.CMD'  # 대문자 확장자도 .cmd로 인식(casefold)
        shim.write_text('', encoding='utf-8')
        code, payload, _ = self.run_cli('exec', '--role', 'plan-high', '--workdir', str(self.wt),
                                        '--task-dir', str(unsafe_task), '--brief', str(brief),
                                        '--codex-bin', str(shim), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2, payload)
        self.assertEqual(payload['reason'], 'unsafe_arg')
        self.assertFalse((unsafe_task / 'codex-exec').exists())  # 사전 거부 — run 디렉터리 미생성

    def test_cmd_args_py_fake_gets_exec_as_first_codex_arg(self):
        code, payload, _ = self.run_cli(*self.exec_args('plan-high'), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 0)
        self.assertEqual(self.dump('ok')['argv'][0], 'exec')  # 가짜 codex는 sys.argv[1:]를 덤프한다


class BinaryResolutionTests(Fixture):
    def test_binary_resolution_sets_env_before_which(self):
        seen = {}

        def fake_which(name):
            seen['name'] = name
            seen['env'] = os.environ.get(codex_role.STRICT_RUN_ENV)
            return None

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ENV_BIN, None)
            with mock.patch.object(codex_role.shutil, 'which', fake_which):
                with self.assertRaises(codex_role.Refuse) as cm:
                    codex_role.resolve_codex_binary(None, self.wt, self.repo)
        self.assertEqual(cm.exception.reason, 'codex_not_found')
        self.assertEqual(seen, {'name': 'codex', 'env': '1'})

    def test_binary_resolution_env_override_skips_which(self):
        with mock.patch.dict(os.environ, {ENV_BIN: str(self.fake)}, clear=False):
            with mock.patch.object(codex_role.shutil, 'which', side_effect=AssertionError('which called')):
                resolved = codex_role.resolve_codex_binary(None, self.wt, self.repo)
        self.assertEqual(resolved, self.fake.resolve())

    def test_binary_resolution_inside_workdir_refused(self):
        planted = self.wt / 'codex.py'
        planted.write_text('', encoding='utf-8')
        with self.assertRaises(codex_role.Refuse) as cm:
            codex_role.resolve_codex_binary(str(planted), self.wt, self.repo)
        self.assertEqual(cm.exception.reason, 'binary_in_workspace')

    def test_binary_resolution_task_dir_inside_workdir_refused(self):
        nested = self.wt / 'task'
        nested.mkdir()
        (nested / 'brief.md').write_text('x', encoding='utf-8')
        # 쓰기 역할만 workdir 하위 task-dir을 거부한다(읽기 역할은 read-only 샌드박스라 허용 — HIGH-2).
        code, payload, _ = self.run_cli('exec', '--role', 'coder-medium', '--workdir', str(self.wt),
                                        '--task-dir', str(nested), '--brief', str(nested / 'brief.md'),
                                        '--codex-bin', str(self.fake), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'task_dir_inside_workdir')

    def test_binary_resolution_is_within_root_not_overbroad(self):
        root = Path(self.root.anchor)
        self.assertTrue(codex_role.is_within(self.fake, root))  # 루트 아래 전부 포함(루트 처리 정상)
        self.assertTrue(codex_role.is_within(root, root))
        self.assertFalse(codex_role.is_within(root, self.wt))  # 루트가 워크트리 안에 있지 않다
        self.assertFalse(codex_role.is_within(self.fake, self.wt))

    def test_binary_resolution_cwd_root_does_not_refuse_all(self):
        with mock.patch.object(Path, 'cwd', return_value=Path(self.root.anchor)):
            resolved = codex_role.resolve_codex_binary(str(self.fake), self.wt, self.repo)  # cwd=/ 에서도 통과
        self.assertEqual(resolved, self.fake.resolve())

    def test_binary_resolution_direct_cwd_child_refused(self):
        with mock.patch.object(Path, 'cwd', return_value=self.fake.parent):  # 현재 디렉터리 직속 바이너리
            with self.assertRaises(codex_role.Refuse) as cm:
                codex_role.resolve_codex_binary(str(self.fake), self.wt, self.repo)
        self.assertEqual(cm.exception.reason, 'binary_in_workspace')

    def test_binary_resolution_task_dir_not_ignored_refused(self):
        plain = self.repo / 'notes'
        plain.mkdir()
        (plain / 'brief.md').write_text('x', encoding='utf-8')
        code, payload, _ = self.run_cli('exec', '--role', 'plan-high', '--workdir', str(self.wt),
                                        '--task-dir', str(plain), '--brief', str(plain / 'brief.md'),
                                        '--codex-bin', str(self.fake), env_extra=self.fake_env('ok'))
        self.assertEqual(code, 2)
        self.assertEqual(payload['reason'], 'task_dir_not_ignored')


class SignalReapTests(Fixture):
    @unittest.skipUnless(os.name == 'posix', 'POSIX SIGTERM 그룹 정리')
    def test_signal_reap_group_killed_on_sigterm(self):
        env = clean_env(self.fake_env('grandchild_hang'))
        proc = subprocess.Popen([sys.executable, str(CLI), *self.exec_args('plan-high')],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding='utf-8', env=env, cwd=str(self.cwd))
        pidfile = self.root / 'pids-grandchild_hang.json'
        run_pidfiles: list[Path] = []
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            run_pidfiles = list((self.task / 'codex-exec').glob('*/codex.pid'))
            if run_pidfiles and pidfile.exists():
                break
            time.sleep(0.1)
        self.assertTrue(run_pidfiles and pidfile.exists(), 'codex did not start')
        child = json.loads(pidfile.read_text(encoding='utf-8'))['child']
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 1, out)
        self.assertEqual(json.loads(out)['reason'], 'wrapper_interrupted')
        result = json.loads((run_pidfiles[0].parent / 'result.json').read_text(encoding='utf-8'))
        self.assertEqual(result['reason'], 'wrapper_interrupted')
        deadline = time.monotonic() + 8
        while pid_alive(child) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(pid_alive(child), 'grandchild survived SIGTERM group kill')


class PromptSafetyTests(Fixture):
    def test_brief_text_is_fenced_and_nonce_unique_per_run(self):
        msg_a = codex_role.build_exec_message('plan-high', self.wt, 'BRIEF', 'a' * 16, False)
        msg_b = codex_role.build_exec_message('plan-high', self.wt, 'BRIEF', 'b' * 16, False)
        self.assertIn('<<<BRIEF-' + 'a' * 16, msg_a)
        self.assertIn('BRIEF-' + 'a' * 16 + '>>>', msg_a)
        self.assertNotIn('a' * 16, msg_b)
        self.assertIn('데이터다', msg_a)


if __name__ == '__main__':
    unittest.main()
