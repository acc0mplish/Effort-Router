#!/usr/bin/env python3
"""병렬 스폰 훅(r66) — Claude Code PreToolUse(`Agent|Task`) 어댑터. 결정 2차 ①의 기계 강제 계층.

실행 중 서브에이전트가 0개면 허용하고 원장에 기록한다. 1개 이상이면 같은 세션의 유효 허가
(parallel_gate가 쓴 `~/.effort-router/permits/<session_id>.json`, 만료 전, task phase 유효, count ≥ k+1)
이 있을 때만 허용한다. 없으면 거부한다.

실행 중 수 k는 두 집합의 합집합이다(현재 호출 제외).
- (a) 훅 원장 `~/.effort-router/runtime/<session_id>/spawns.jsonl`의 항목 중 종료되지 않은 것.
      meta가 있고 finished가 true이면 종료다. transcript에 해당 id의 error tool_result(is_error true)가
      있으면 즉시 종료로 본다(r66 fix1 — 120초 대기 없음). 그 밖에 meta가 없으면 실행 중이다.
- (b) `<transcript_path 확장자 제거>/subagents/agent-*.meta.json` 중 `finished`가 true가 아닌 것
      (훅 설치 이전 스폰 포함). 파싱 실패·비정규 파일·상한 초과도 실행 중으로 센다.

원장은 매 호출 종료 항목을 정리(prune)한다. transcript는 호출당 최대 1회 스캔한다.
판별 불가(stdin 파싱 실패·session_id 형식 오류·원장 비정규 파일·잠금 대기 3초 초과·예외)는 모두 거부한다(fail-closed).
Z.ai GLM 세션은 무작동 허용한다. env `EFFORT_ROUTER_PARALLEL_HOOK=0`이면 무작동이다.
출력 계약: 허용은 무출력, 거부는 exit 0 + `hookSpecificOutput.permissionDecision=deny` JSON 1줄.
훅 exit code는 항상 0이다. 설정의 `onFailure: "block"`과 함께 써야 타임아웃·비정상 종료도 막힌다
(onFailure 미지원 버전 <2.1.295에서는 fail-open이 한계다).
stdlib-only, 미러 동봉 대상. 설치는 `~/.claude/settings.json` PreToolUse 병합으로만 한다.
"""
from __future__ import annotations

import json
import mmap
import os
import stat
import sys
import tempfile
import time
import uuid
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
OFF_ENV = 'EFFORT_ROUTER_PARALLEL_HOOK'
LEDGER_NAME = 'spawns.jsonl'
MAX_META_BYTES = 1 << 20        # meta.json 상한 — 초과는 판별 불가(실행 중)
MAX_STATE_BYTES = 64 << 10      # 과업 state.json 상한
MAX_PERMIT_BYTES = 256 << 10    # 허가 파일 상한
MAX_LEDGER_BYTES = 4 << 20      # 정리된 원장 상한 — 초과는 판별 불가(거부)


class HookFail(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Verdict:
    def __init__(self, allowed, running=0, status=''):
        self.allowed = allowed
        self.running = running
        self.status = status


def _emit_deny(reason):
    body = {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                   'permissionDecision': 'deny',
                                   'permissionDecisionReason': reason}}
    sys.stdout.write(json.dumps(body, ensure_ascii=True) + '\n')
    sys.stdout.flush()


def _off_hint():
    return (f'오프 스위치: Claude Code 프로세스 env에 {OFF_ENV}=0을 설정하고 재시작한다'
            '(에이전트의 Bash로는 바꿀 수 없다).')


def deny_reason_gate(running, status):
    return ('[parallel-gate] 병렬 스폰 거부 — 실행 중 서브에이전트 '
            f'{running}개, 유효 허가 {status}. 사용자 병렬 지시가 없으면 직렬로 다시 시도한다'
            '(한 개씩 띄운다). ' + _off_hint())


def deny_reason_fail(code):
    return (f'[parallel-gate] 훅 판정 불가({code}) — fail-closed로 거부한다. '
            + _off_hint())


def _read_regular_bytes(path, cap):
    """정규 파일만 상한 내에서 읽는다. 심볼릭 링크·디렉터리·FIFO·상한 초과·읽기 실패는 None."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
        return None
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        with os.fdopen(fd, 'rb') as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None
            data = handle.read(cap + 1)
    except OSError:
        return None
    return data if len(data) <= cap else None


def _load_json(path, cap=MAX_META_BYTES):
    raw = _read_regular_bytes(path, cap)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None


def _parse_ledger_line(line):
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict):
        return None
    tid, ts = entry.get('tool_use_id'), entry.get('ts')
    if not isinstance(tid, str) or not tid or type(ts) not in (int, float):
        return None
    return tid, float(ts)


def _collect_error_ids(node, found):
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            if cur.get('type') == 'tool_result' and cur.get('is_error') is True:
                tid = cur.get('tool_use_id')
                if isinstance(tid, str):
                    found.add(tid)
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def _open_transcript(path):
    """transcript를 정규 파일로만 연다. 심볼릭 링크·FIFO·디바이스는 None(= 판별 불가, 실행 중으로 센다)."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
    except OSError:
        os.close(fd)
        return None
    return fd


def _error_tool_ids(transcript, wanted):
    """transcript를 호출당 1회 mmap으로 훑어 wanted 중 error tool_result가 있는 id 집합을 낸다.
    잠금 밖에서 호출한다(잠금 대기 3초 상한과 분리). `is_error` 바이트 위치만 줄 단위로 디코드한다."""
    found = set()
    if not wanted or not transcript:
        return found
    needles = [tid.encode('utf-8') for tid in wanted]
    fd = _open_transcript(transcript)
    if fd is None:
        return found
    with os.fdopen(fd, 'rb') as handle:
        try:
            view = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        except (ValueError, OSError):
            return found
        with view:
            pos = view.find(b'is_error')
            while pos != -1:
                line_start = view.rfind(b'\n', 0, pos) + 1
                line_end = view.find(b'\n', pos)
                if line_end == -1:
                    line_end = len(view)
                line = view[line_start:line_end]
                if any(needle in line for needle in needles):
                    try:
                        node = json.loads(line.decode('utf-8', 'replace'))
                    except ValueError:
                        node = None
                    if node is not None:
                        hit = set()
                        _collect_error_ids(node, hit)
                        found |= hit & wanted
                pos = view.find(b'is_error', line_end)
    return found


def _scan_metas(subdir):
    """(finished_by_id, [(path, meta|None)]). meta가 None이면 판별 불가(실행 중으로 센다)."""
    finished_by_id = {}
    if subdir is None or not subdir.is_dir():
        return finished_by_id, []
    paths = sorted(subdir.glob('agent-*.meta.json'))
    rows = []
    for path in paths:
        meta = _load_json(path)
        rows.append((path, meta))
        if isinstance(meta, dict) and isinstance(meta.get('toolUseId'), str):
            finished_by_id[meta['toolUseId']] = meta.get('finished') is True
    return finished_by_id, rows


def _read_ledger(rdir):
    path = rdir / LEDGER_NAME
    if not os.path.lexists(path):
        return []
    raw = _read_regular_bytes(path, MAX_LEDGER_BYTES)
    if raw is None:
        raise HookFail('ledger_unreadable')
    return raw.decode('utf-8', 'replace').splitlines()


def _store_ledger(rdir, lines):
    """원장을 원자적으로 교체한다. 심볼릭 링크 원장은 쓰지 않는다(fail-closed)."""
    path = rdir / LEDGER_NAME
    if os.path.islink(path):
        raise HookFail('ledger_unreadable')
    rdir.mkdir(parents=True, exist_ok=True)
    body = ''.join(line + '\n' for line in lines)
    fd, tmp = tempfile.mkstemp(prefix=LEDGER_NAME + '.', suffix='.tmp', dir=str(rdir))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def classify(lines, error_ids, current_id, finished_by_id, meta_rows):
    """원장·meta 판정(잠금 안에서 호출). error_ids는 잠금 밖 스캔 결과다. 반환 (실행 중 키 집합, 정리 후 유지할 원장 줄 목록)."""
    running, keep = set(), []
    for number, line in enumerate(lines, 1):
        item = _parse_ledger_line(line)
        if item is None:
            running.add(f'bad:{number}')   # 판별 불가 항목은 실행 중(fail-closed)
            keep.append(line)
            continue
        tid, _ts = item
        if tid == current_id:
            keep.append(line)
            continue
        if tid in finished_by_id:
            if finished_by_id[tid]:
                continue
            running.add(f'tool:{tid}')
            keep.append(line)
            continue
        if tid in error_ids:
            continue                        # 오류로 끝난 호출은 즉시 종료
        running.add(f'tool:{tid}')
        keep.append(line)
    for path, meta in meta_rows:
        if isinstance(meta, dict) and meta.get('finished') is True:
            continue
        tid = meta.get('toolUseId') if isinstance(meta, dict) else None
        if isinstance(tid, str) and tid:
            if tid != current_id:
                running.add(f'tool:{tid}')
        else:
            running.add(f'file:{path.name}')
    return running, keep


def permit_covers(pg, home, session_id, need, now):
    """유효 허가 중 count ≥ need·만료 전·과업 phase 유효인 것이 있는지. 반환 (bool, 상태 문구)."""
    data = _load_json(pg.permit_dir(home) / f'{session_id}.json', cap=MAX_PERMIT_BYTES)
    if not isinstance(data, dict) or not isinstance(data.get('permits'), list):
        return False, '없음'
    if data.get('session_id') != session_id:
        return False, '세션 불일치'
    for entry in data['permits']:
        if not isinstance(entry, dict):
            continue
        count, task_dir = entry.get('count'), entry.get('task_dir')
        expires = entry.get('expires_epoch')
        if type(count) is not int or count < need or not isinstance(task_dir, str):
            continue
        if type(expires) not in (int, float) or expires <= now or expires > now + pg.PERMIT_TTL_S:
            continue   # 만료되었거나 TTL을 넘는 expires_epoch는 무효
        state = _load_json(Path(task_dir) / 'state.json', cap=MAX_STATE_BYTES)
        if isinstance(state, dict) and state.get('phase') in pg.PERMIT_PHASES:
            return True, '유효'
    return False, '없음·만료·count 부족 또는 과업 무효(phase·state 부재)'


def _subagents_dir(transcript):
    return Path(transcript).with_suffix('') / 'subagents' if transcript else None


def _candidate_ids(lines, current_id, finished_by_id):
    """종료 판정에 transcript 확인이 필요한 원장 id 집합(잠금 안에서 원장만 읽고 계산)."""
    ids = set()
    for line in lines:
        item = _parse_ledger_line(line)
        if item is None or item[0] == current_id:
            continue
        if finished_by_id.get(item[0]) is True:
            continue
        ids.add(item[0])
    return ids


def decide(pg, payload, env, home):
    """3단계 판정. ① 잠금: 원장 읽기 ② 잠금 밖: meta·transcript 스캔(호출당 1회) ③ 잠금: 재읽기·판정·기록.
    ③에서 새로 생긴 항목은 오류 집합에 없으므로 실행 중으로 센다(보수적, fail-closed 방향)."""
    if not isinstance(payload, dict):
        raise HookFail('stdin_invalid')
    session_id = payload.get('session_id')
    if not isinstance(session_id, str) or not pg.SESSION_ID_RE.match(session_id):
        raise HookFail('session_id_invalid')
    tool_use_id = payload.get('tool_use_id')
    if not isinstance(tool_use_id, str) or not tool_use_id.strip():
        tool_use_id = uuid.uuid4().hex
    transcript = payload.get('transcript_path')
    if not isinstance(transcript, str) or not transcript.strip():
        transcript = None
    if pg.is_glm_session(env) and pg.is_zai_host(pg.base_url_host(env.get('ANTHROPIC_BASE_URL'))):
        return Verdict(True)
    rdir = pg.runtime_dir(home, session_id)
    try:
        with pg.locked(rdir / '.lock'):
            lines = _read_ledger(rdir)
        finished_by_id, meta_rows = _scan_metas(_subagents_dir(transcript))
        error_ids = _error_tool_ids(transcript, _candidate_ids(lines, tool_use_id, finished_by_id))
        with pg.locked(rdir / '.lock'):
            now = time.time()
            lines = _read_ledger(rdir)
            running, keep = classify(lines, error_ids, tool_use_id, finished_by_id, meta_rows)
            running_count = len(running)
            if running_count == 0:
                allowed, status = True, '실행 중 0'
            else:
                allowed, status = permit_covers(pg, home, session_id, running_count + 1, now)
            new_lines = keep + ([json.dumps({'tool_use_id': tool_use_id, 'ts': round(now, 3)},
                                            ensure_ascii=True)] if allowed else [])
            if new_lines != lines:
                _store_ledger(rdir, new_lines)
    except pg.LockTimeout:
        raise HookFail('lock_timeout')
    return Verdict(allowed, running_count, status)


def _read_payload(stdin_bytes):
    try:
        return json.loads(stdin_bytes.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise HookFail('stdin_invalid')


def main(stdin_bytes=None, env=None, home=None):
    env = dict(os.environ) if env is None else env
    if (env.get(OFF_ENV) or '').strip() == '0':
        return 0
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        import parallel_gate as pg
    except Exception:
        _emit_deny(deny_reason_fail('import_failed'))
        return 0
    try:
        raw = sys.stdin.buffer.read() if stdin_bytes is None else stdin_bytes
        verdict = decide(pg, _read_payload(raw), env, home or pg.home_dir())
    except HookFail as failure:
        _emit_deny(deny_reason_fail(failure.code))
        return 0
    except Exception as error:  # 예외는 전부 거부(fail-closed)
        _emit_deny(deny_reason_fail(f'hook_error:{type(error).__name__}'))
        return 0
    if not verdict.allowed:
        _emit_deny(deny_reason_gate(verdict.running, verdict.status))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as error:  # 최후 방어선 — 비정상 종료 대신 거부 + exit 0
        _emit_deny(deny_reason_fail(f'fatal:{type(error).__name__}'))
        sys.exit(0)
