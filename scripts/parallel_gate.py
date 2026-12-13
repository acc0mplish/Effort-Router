#!/usr/bin/env python3
"""병렬 요금제 게이트(r66) — 서브에이전트·에이전트 CLI 동시 2개 이상을 허용할지 판정한다.

판정 권위는 stdout JSON 1줄의 `decision`이다. exit 코드:
- 0 = parallel: 요금제 허용 ∧ 명시 병렬 지시 ∧ 허가 기록 완료(claude-code). 동시 수는 --count 이하.
- 1 = serial: 직렬 스폰. 게이트 오류(invalid_args·internal_error 등)도 모두 exit 1이다.
- 2 = bypass_glm: Z.ai 호스트 GLM 세션. exit 2 ∧ decision=="bypass_glm"일 때만 유효하다
  (파일 부재·argparse 오류는 python 자체가 exit 2를 내므로 JSON 없이 exit 2만으로는 판정하지 않는다).

요금제 선언은 사용자만 쓰는 `~/.effort-router/plans.json`에서 읽는다(미선언·미허용 → 차단).
지시 판정은 정규화한 발화 전체가 짧은 정형 지시 허용 목록과 정확히 일치할 때만 허가한다(r66 fix2).
비일치 + 병렬 어휘 = directive_confirm_required(메인이 선택지 1회 확인), 결합 문자(Mn)가 섞인 원문은 허가하지 않는다.
claude-code 판정에 한해 허가 기록 `~/.effort-router/permits/<session_id>.json`을 쓰며,
Claude Code 스폰 훅(parallel_spawn_hook.py)이 이 기록으로 동시 2번째 스폰을 허용·거부한다.
stdlib-only, 미러 동봉 대상. Windows: `python <skill-dir>\\scripts\\parallel_gate.py`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

try:  # 원장·허가 잠금 — POSIX flock 우선, Windows msvcrt 폴백(tree_gate 패턴)
    import fcntl
except ImportError:  # pragma: no cover - 비POSIX
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

GATE = 'parallel_gate'
SCHEMA = 1
EXIT_PARALLEL = 0
EXIT_SERIAL = 1
EXIT_BYPASS = 2
PLATFORMS = ('claude-code', 'codex', 'chatgpt-work', 'antigravity')
INCLUDES = ('codex', 'claude-code', 'antigravity')
PLATFORM_KEY = {'claude-code': 'claude', 'codex': 'openai',
                'chatgpt-work': 'openai', 'antigravity': 'gemini'}
INCLUDE_KEY = {'codex': 'openai', 'claude-code': 'claude', 'antigravity': 'gemini'}
PLAN_KEYS = ('claude', 'openai', 'gemini')
CONFIG_MAX_BYTES = 64 * 1024
PLAN_VALUE_CAP = 32
DIRECTIVE_CONTEXT = 40
LOCK_TIMEOUT_S = 3.0
# r66 fix1(MEDIUM-2): 허가 만료 6시간 — 계획 phase가 review 등에 멈춘 옛 과업 허가가 다른 과업 스폰을 덮는 기간을 제한한다.
PERMIT_TTL_S = 6 * 3600
PERMIT_PHASES = frozenset({'plan', 'adversary', 'implement', 'review', 'verify'})
SESSION_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
ZAI_SUFFIX = '.z.ai'
_GLM = None

# 사용자 지정 허용 목록(메인 기본값). 외부 상품명의 실재 여부는 단정하지 않는다.
# 이 상수 1곳만 고친다. gemini는 `ultra-<N>x`(N≥5)를 _classify_gemini에서 판정한다.
USER_PLAN_POLICY = {
    'claude': {'allowed': frozenset({'max', 'max-5x', 'max-20x', 'ultra'}),
               'denied': frozenset()},
    'openai': {'allowed': frozenset({'pro-200', 'pro-500'}),
               'denied': frozenset({'business', 'plus'})},
}
GEMINI_ULTRA_RE = re.compile(r'^ultra-([0-9]+)x$')
GEMINI_MIN_MULTIPLIER = 5

# r66 fix2(사용자 결정 3차): 긍정은 허용 목록 전체 일치(fullmatch)만 인정한다.
# 부정 어휘 블랙리스트는 판정 경로에서 제거했다(2회 연속 우회 실패). 정형 지시에 부정이 섞이면 일치하지 않아
# confirm_required가 된다. 허용 목록 문자열은 normalize_directive와 같은 함수로 만들어 NFKC 함정(ㄱ→ᄀ)을 피한다.
# 길이 상한 근거: 허용 목록 최장 문구 "run these in parallel"(21자) + 여유 3자. 목록 밖 문구는 길이와 무관하게 불일치다.
DIRECTIVE_MAX_CHARS = 24
PARALLEL_WORD_RE = re.compile(r'병렬|동시|한꺼번|parallel|concurren|simultaneous')
TRAILING_PUNCT_RE = re.compile(r'[.!~ ]+$')
DIRECTIVE_CONFIRM_LABEL = '이 과업 병렬 허용'
_INVISIBLE_EXTRA = frozenset({'\u115f', '\u1160', '\u3164', '\uffa0'})


class GateArgError(Exception):
    """인자 오류 — 게이트 오류는 전부 exit 1 JSON(invalid_args)으로 보고한다."""


class ConfigError(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class PermitError(Exception):
    pass


class LockTimeout(RuntimeError):
    pass


class _DupKey(Exception):
    pass


# ---------------------------------------------------------------- 공통 유틸

def load_glm_gate():
    """glm_slot_gate 모듈을 지연 로드한다(-I 실행에서도 import가 성립하도록 경로를 넣는다)."""
    global _GLM
    if _GLM is None:
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import glm_slot_gate
        _GLM = glm_slot_gate
    return _GLM


def is_glm_session(env):
    return load_glm_gate().is_glm_session(env)


def base_url_host(base):
    """ANTHROPIC_BASE_URL의 호스트만 소문자로 추출한다(경로·쿼리 미보관). 없으면 None."""
    text = (base or '').strip()
    if not text:
        return None
    if '://' not in text:
        text = '//' + text
    try:
        return urlsplit(text).hostname
    except ValueError:
        return None


def is_zai_host(host):
    return bool(host) and (host == 'z.ai' or host.endswith(ZAI_SUFFIX))


def home_dir():
    return os.path.expanduser('~')


def display_path(path):
    """홈 경로를 `~`로 표기한다(출력·감사 데이터 최소화)."""
    text = str(path)
    home = home_dir()
    if home and home != '~' and (text == home or text.startswith(home + os.sep)):
        return '~' + text[len(home):]
    return text


def config_path(home):
    return Path(home, '.effort-router', 'plans.json')


def permit_dir(home):
    return Path(home, '.effort-router', 'permits')


def runtime_dir(home, session_id):
    return Path(home, '.effort-router', 'runtime', session_id)


def atomic_write(path, text):
    """temp+fsync+os.replace 원자 기록(tree_gate write_claim_atomic 패턴)."""
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _try_lock(fd):
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True
    if msvcrt is not None:  # pragma: no cover - Windows
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    raise RuntimeError('이 플랫폼에는 파일 lock 수단이 없다(fcntl·msvcrt 부재)')


def _unlock(fd):
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
        elif msvcrt is not None:  # pragma: no cover - Windows
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass  # close가 lock을 해제한다


@contextmanager
def locked(lock_path, timeout_s=LOCK_TIMEOUT_S):
    """디렉터리 잠금. 대기 상한 초과는 LockTimeout(호출자가 fail-closed로 처리한다)."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        deadline = time.monotonic() + timeout_s
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise LockTimeout(f'잠금 {timeout_s:.0f}초 대기 초과')
            time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def read_permit_file(path):
    """허가 파일을 dict로 읽는다. 부재·파싱 실패·형식 오류는 None."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('permits'), list):
        return None
    return data


def write_permit(home, session_id, entry):
    """허가 기록 갱신(같은 task_id는 교체). 잠금 + 원자적 교체."""
    if not session_id or not SESSION_ID_RE.match(session_id):
        raise PermitError('CLAUDE_CODE_SESSION_ID 부재 또는 형식 오류')
    directory = permit_dir(home)
    target = directory / f'{session_id}.json'
    try:
        with locked(directory / '.lock'):
            current = read_permit_file(target)
            kept = []
            if current:
                kept = [p for p in current['permits']
                        if isinstance(p, dict) and p.get('task_id') != entry['task_id']]
            kept.append(entry)
            body = {'schema': SCHEMA, 'session_id': session_id, 'permits': kept}
            atomic_write(target, json.dumps(body, ensure_ascii=False, indent=2) + '\n')
    except (OSError, LockTimeout) as error:
        raise PermitError(f'허가 기록 쓰기 실패 — {error}') from error
    return target


# ---------------------------------------------------------------- 판정 단계

def task_dir_of(save):
    """`--save`는 docs/task-id/<task-id>/ 형태의 기존 디렉터리 + state.json이어야 한다."""
    try:
        path = Path(save).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if not path.is_dir():
        return None
    if path.parent.name != 'task-id' or path.parent.parent.name != 'docs':
        return None
    if not (path / 'state.json').is_file():
        return None
    return path


def platform_reasons(platform, env):
    claudecode = bool((env.get('CLAUDECODE') or '').strip())
    if claudecode and platform != 'claude-code':
        return ['platform_mismatch']
    if platform == 'claude-code' and not claudecode:
        return ['platform_mismatch']
    return []


def load_plans(path):
    """plans 객체를 읽는다. 실패는 ConfigError(config_missing·config_invalid·config_schema_invalid)."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise ConfigError('config_missing')
    except OSError:
        raise ConfigError('config_invalid')
    if not stat.S_ISREG(st.st_mode) or st.st_size > CONFIG_MAX_BYTES:
        raise ConfigError('config_invalid')
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0))
    except OSError:
        raise ConfigError('config_invalid')
    try:
        with os.fdopen(fd, 'rb') as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ConfigError('config_invalid')
            raw = handle.read(CONFIG_MAX_BYTES + 1)
    except OSError:
        raise ConfigError('config_invalid')
    if len(raw) > CONFIG_MAX_BYTES:
        raise ConfigError('config_invalid')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ConfigError('config_invalid')
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except _DupKey:
        raise ConfigError('config_schema_invalid')
    except (ValueError, RecursionError):
        raise ConfigError('config_invalid')
    if not isinstance(data, dict):
        raise ConfigError('config_schema_invalid')
    schema = data.get('schema')
    if type(schema) is not int or schema != SCHEMA:
        raise ConfigError('config_schema_invalid')
    plans = data.get('plans')
    if not isinstance(plans, dict):
        raise ConfigError('config_schema_invalid')
    for key in PLAN_KEYS:
        if key in plans and not isinstance(plans[key], str):
            raise ConfigError('config_schema_invalid')
    return plans



def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise _DupKey(key)
        out[key] = value
    return out


def normalize_plan(raw):
    """NFC → strip → casefold → `[\\s_-]+`를 `-`로 축약한다(예: 'Pro - 200' → 'pro-200')."""
    text = unicodedata.normalize('NFC', raw).strip().casefold()
    return re.sub(r'[\s_-]+', '-', text)


def classify_plan(key, raw):
    """'allowed' | 'not_allowed' | 'unknown'."""
    norm = normalize_plan(raw)
    if key == 'gemini':
        match = GEMINI_ULTRA_RE.match(norm)
        if not match:
            return 'unknown'
        return 'allowed' if int(match.group(1)) >= GEMINI_MIN_MULTIPLIER else 'not_allowed'
    policy = USER_PLAN_POLICY[key]
    if norm in policy['allowed']:
        return 'allowed'
    if norm in policy['denied']:
        return 'not_allowed'
    return 'unknown'


PLAN_REASON = {'not_allowed': 'plan_not_allowed', 'unknown': 'plan_unknown'}


def check_plans(plans, targets):
    """targets = [(key)...]. 반환 (plans 출력, reasons)."""
    out, reasons = {}, []
    for key in targets:
        raw = plans.get(key)
        if raw is None:
            out[key] = {'value': None, 'allowed': False}
            reasons.append('plan_undeclared')
            continue
        verdict = classify_plan(key, raw)
        out[key] = {'value': raw[:PLAN_VALUE_CAP], 'allowed': verdict == 'allowed'}
        if verdict != 'allowed':
            reasons.append(PLAN_REASON[verdict])
    return out, reasons


_QUOTE_MAP = str.maketrans({'\u2019': "'", '\u2018': "'", '\u201c': '"', '\u201d': '"'})


def normalize_directive(text):
    """r66 fix2 정규화: NFKC → 비가시 문자 제거(Cf·Mn 범주 + U+115F·U+1160·U+3164·U+FFA0) → casefold
    → 따옴표 통일 → 공백 축약 → 양끝 공백 제거."""
    norm = unicodedata.normalize('NFKC', text)
    norm = ''.join(ch for ch in norm
                   if unicodedata.category(ch) not in ('Cf', 'Mn') and ch not in _INVISIBLE_EXTRA)
    norm = norm.casefold().translate(_QUOTE_MAP)
    return re.sub(r'\s+', ' ', norm).strip()


def _build_directive_allowlist():
    """허용 목록 전체 문자열(정규화 완료)을 만든다. 앞머리 동의어 + 병렬 어휘 + 실행어의 정형 조합만 포함한다."""
    prefixes = ('ㅇㅋ', 'ok', '오케이', '웅', '응', '네', '좋아')
    modes = ('병렬로', '병렬', '동시에', '한꺼번에', '한꺼번에로')
    actions = ('ㄱㄱ', 'ㄱ', '고고', 'go', '돌려', '돌려줘', '돌리자', '실행', '실행해',
               '진행', '진행해', '해', '해줘', '스폰', '띄워')
    phrases = {DIRECTIVE_CONFIRM_LABEL, 'run these in parallel', 'run them in parallel',
               'run it in parallel', 'run in parallel', 'parallel go', 'parallel run', 'go parallel'}
    for mode in modes:
        for sep in ('', ' '):
            for action in actions:
                core = f'{mode}{sep}{action}'
                phrases.add(core)
                for prefix in prefixes:
                    for psep in ('', ' '):
                        phrases.add(f'{prefix}{psep}{core}')
    return frozenset(normalize_directive(phrase) for phrase in phrases)


DIRECTIVE_ALLOWLIST = _build_directive_allowlist()

NEXT_BY_DECISION = {
    'parallel': '동시 {count} 이하 병렬 스폰 가능 — 이 로그(exit·decision·reasons)를 보고에 인용',
    'bypass_glm': 'Z.ai GLM 세션 — glm.md 동시성 규칙 적용(glm_slot_gate.py exit 0 확인 후 진행)',
    'serial': '1개씩 직렬로 띄운다 — 사유: {reasons}',
    'confirm': ('병렬 어휘가 있으나 정형 지시가 아니다 — 메인이 사용자에게 선택지 1회 확인'
                "('이 과업 병렬 허용' / '직렬')한 뒤 고른 라벨을 --directive로 재호출한다(확인 전 직렬)"),
}


def _has_combining_mark(raw):
    """원문(NFKC)에 결합 문자(Mn)가 있으면 True. 변형 선택자(U+FE00–FE0F·U+E0100–E01EF)는 제외한다."""
    for ch in unicodedata.normalize('NFKC', raw):
        code = ord(ch)
        if 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF:
            continue
        if unicodedata.category(ch) == 'Mn':
            return True
    return False


def assess_directive(raw):
    """지시 판정(r66 fix2). hit ∈ positive | confirm_required | none.
    positive: 정규화 발화(끝 문장부호 제외)가 허용 목록과 정확히 일치하고 길이 상한 이내.
    confirm_required: 일치하지 않으면서 병렬 어휘가 있다 → 메인이 선택지 1회 확인.
    none: 병렬 어휘가 없다. negated 키는 호환용으로 항상 False다."""
    if raw is None or not raw.strip():
        return {'present': False, 'hit': 'none', 'negated': False, 'excerpt': None, 'sha256': None}
    sha = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    norm = normalize_directive(raw)
    core = TRAILING_PUNCT_RE.sub('', norm)
    if (core in DIRECTIVE_ALLOWLIST and len(core) <= DIRECTIVE_MAX_CHARS
            and not _has_combining_mark(raw)):  # r66 ④3 N2: 결합 취소선(U+0336 등)은 화면상 '취소'로 읽힌다
        return {'present': True, 'hit': 'positive', 'negated': False, 'excerpt': core, 'sha256': sha}
    match = PARALLEL_WORD_RE.search(norm)
    if match is None:
        return {'present': True, 'hit': 'none', 'negated': False, 'excerpt': None, 'sha256': sha}
    excerpt = norm[max(0, match.start() - DIRECTIVE_CONTEXT):match.end() + DIRECTIVE_CONTEXT]
    return {'present': True, 'hit': 'confirm_required', 'negated': False,
            'excerpt': excerpt, 'sha256': sha}


DIRECTIVE_REASON = {'none': 'directive_unrecognized', 'confirm_required': 'directive_confirm_required'}


def resolve_directive(value, stdin=None):
    """--directive 값을 원문 문자열로 푼다. `-`는 stdin UTF-8. 읽기 실패는 None(= 부재)."""
    if value != '-':
        return value
    stream = stdin if stdin is not None else sys.stdin.buffer
    try:
        return stream.read().decode('utf-8')
    except (OSError, UnicodeDecodeError, ValueError, AttributeError):
        return None


def next_audit_path(task_dir, now):
    """감사 파일 경로를 먼저 정한다(허가 기록이 감사 파일명을 참조하므로)."""
    stamp = now.strftime('%Y%m%dT%H%M%SZ')
    path = task_dir / f'parallel-gate-{stamp}.json'
    n = 1
    while path.exists():
        n += 1
        path = task_dir / f'parallel-gate-{stamp}-{n}.json'
    return path


def _result(**kw):
    base = {'gate': GATE, 'schema': SCHEMA, 'decision': 'serial', 'exit': EXIT_SERIAL,
            'reasons': [], 'platform': None, 'include': [], 'task_id': None,
            'plans': {}, 'requested': None,
            'directive': {'present': False, 'hit': 'none', 'negated': False,
                          'excerpt': None, 'sha256': None},
            'env': {'claudecode': False, 'glm_session': False, 'glm_host': None},
            'config_path': None, 'permit': None, 'next': '', 'checked_utc': None,
            'saved_to': None}
    base.update(kw)
    return base


def _next_line(decision, count, reasons):
    if decision == 'parallel':
        return NEXT_BY_DECISION['parallel'].format(count=count)
    if decision == 'bypass_glm':
        return NEXT_BY_DECISION['bypass_glm']
    if reasons == ['directive_confirm_required']:  # r66 ④3 N1: 다른 차단 사유가 있으면 확인 질문은 무의미
        return NEXT_BY_DECISION['confirm']
    return NEXT_BY_DECISION['serial'].format(reasons=', '.join(reasons) or '없음')


def evaluate(args, env, home, directive_raw, now):
    """§4 판정 순서 1~7. 반환 (result dict, exit code). 감사 파일은 --save 가능 시 기록한다."""
    reasons = []
    task_dir = task_dir_of(args.save)
    if task_dir is None:
        reasons.append('task_dir_invalid')
    reasons += platform_reasons(args.platform, env)

    host = base_url_host(env.get('ANTHROPIC_BASE_URL'))
    glm = is_glm_session(env)
    zai = glm and is_zai_host(host)
    include = list(dict.fromkeys(args.include))
    env_info = {'claudecode': bool((env.get('CLAUDECODE') or '').strip()),
                'glm_session': glm, 'glm_host': host}
    checked = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    task_id = task_dir.name if task_dir else None

    if not reasons and args.platform == 'claude-code' and not include and zai:
        decision, code = 'bypass_glm', EXIT_BYPASS
        plans_out, directive = {}, assess_directive(directive_raw)
    else:
        # 요금제 대상: 호출 플랫폼 + include. Z.ai GLM 세션의 claude 몫은 GLM 규칙으로 갈음한다.
        targets = []
        if not (args.platform == 'claude-code' and zai and include):
            targets.append(PLATFORM_KEY[args.platform])
        targets += [INCLUDE_KEY[item] for item in include]
        targets = list(dict.fromkeys(targets))
        plans_out = {}
        try:
            plans = load_plans(config_path(home))
        except ConfigError as error:
            reasons.append(error.reason)
        else:
            plans_out, plan_reasons = check_plans(plans, targets)
            reasons += plan_reasons
        directive = assess_directive(directive_raw)
        if not directive['present']:
            reasons.append('directive_missing')
        elif directive['hit'] != 'positive':
            reasons.append(DIRECTIVE_REASON[directive['hit']])
        decision, code = ('parallel', EXIT_PARALLEL) if not reasons else ('serial', EXIT_SERIAL)

    audit = next_audit_path(task_dir, now) if task_dir else None
    permit = None
    if decision == 'parallel' and args.platform == 'claude-code':
        platforms = list(dict.fromkeys([args.platform] + include))
        entry = {'task_id': task_id, 'task_dir': str(task_dir), 'platforms': platforms,
                 'count': args.count, 'issued_utc': checked,
                 'expires_utc': datetime.fromtimestamp(now.timestamp() + PERMIT_TTL_S, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                 'expires_epoch': now.timestamp() + PERMIT_TTL_S,
                 'directive_sha256': directive['sha256'], 'audit': audit.name}
        try:
            target = write_permit(home, env.get('CLAUDE_CODE_SESSION_ID', '').strip(), entry)
        except PermitError:
            reasons.append('permit_write_failed')
            decision, code = 'serial', EXIT_SERIAL
        else:
            permit = {'task_id': task_id, 'count': args.count, 'platforms': platforms,
                      'path': display_path(target)}

    result = _result(
        decision=decision, exit=code, reasons=list(dict.fromkeys(reasons)),
        platform=args.platform, include=include, task_id=task_id, plans=plans_out,
        requested=args.count, directive=_public_directive(directive), env=env_info,
        config_path=display_path(config_path(home)), permit=permit,
        next=_next_line(decision, args.count, reasons), checked_utc=checked)
    if audit is not None:
        result['saved_to'] = display_path(audit)
        try:
            atomic_write(audit, json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        except OSError as error:
            result['saved_to'] = None
            sys.stderr.write(f'parallel-gate: 감사 저장 실패(판정은 유지) — {error}\n')
    return result, code


def _public_directive(directive):
    return {key: directive[key] for key in ('present', 'hit', 'negated', 'excerpt', 'sha256')}


# ---------------------------------------------------------------- CLI

class _GateArgParser(argparse.ArgumentParser):
    def error(self, message):  # argparse 기본 exit 2를 막는다(exit 2는 bypass_glm 전용)
        sys.stderr.write(self.format_usage())
        raise GateArgError(message)


def _count_arg(text):
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError('--count는 정수여야 한다')
    if value < 2:
        raise argparse.ArgumentTypeError('--count는 2 이상이어야 한다')
    return value


def build_parser():
    parser = _GateArgParser(prog=GATE, add_help=False)
    parser.add_argument('--platform', required=True, choices=PLATFORMS)
    parser.add_argument('--include', action='append', default=[], choices=INCLUDES)
    parser.add_argument('--count', required=True, type=_count_arg)
    parser.add_argument('--save', required=True)
    parser.add_argument('--directive', default=None)
    return parser


def build_revoke_parser():
    parser = _GateArgParser(prog=GATE + ' --revoke', add_help=False)
    parser.add_argument('--revoke', action='store_true')
    parser.add_argument('--save', required=True)
    return parser


def revoke_permits(home, task_dir_str):
    """과업 디렉터리의 허가 항목을 모든 세션 파일에서 제거한다(잠금 + 원자적 교체). 제거 개수를 낸다."""
    directory = permit_dir(home)
    if not directory.is_dir():
        return 0
    removed = 0
    with locked(directory / '.lock'):
        for path in sorted(directory.glob('*.json')):
            data = read_permit_file(path)
            if data is None:
                continue
            kept = [p for p in data['permits']
                    if not (isinstance(p, dict) and p.get('task_dir') == task_dir_str)]
            dropped = len(data['permits']) - len(kept)
            if dropped:
                removed += dropped
                body = {'schema': SCHEMA, 'session_id': data.get('session_id'), 'permits': kept}
                atomic_write(path, json.dumps(body, ensure_ascii=False, indent=2) + '\n')
    return removed


def _run_revoke(argv, now=None):
    """`--revoke --save <task-dir>`: 해당 과업의 허가를 철회한다(사용자가 병렬 해제·중지를 말할 때 메인이 즉시 실행)."""
    try:
        args = build_revoke_parser().parse_args(argv)
    except GateArgError as error:
        sys.stderr.write(f'parallel-gate: invalid_args — {str(error)[:120]}\n')
        _emit(_result(decision='serial', exit=EXIT_SERIAL, reasons=['invalid_args'],
                      next='인자 오류 — --revoke --save <task-dir> 형식으로 재실행'))
        return EXIT_SERIAL
    try:
        now = now or datetime.now(timezone.utc)
        target = Path(args.save).expanduser().resolve()
        removed = revoke_permits(home_dir(), str(target))
    except Exception as error:
        sys.stderr.write(f'parallel-gate: internal_error — {type(error).__name__}\n')
        _emit(_result(decision='serial', exit=EXIT_SERIAL, reasons=['internal_error'],
                      next='철회 실패 — 허가 파일을 직접 확인하고 보고에 적는다'))
        return EXIT_SERIAL
    checked = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    if removed == 0 and not target.is_dir():  # r66 ④3 N3: 허가를 지웠으면 디렉터리 부재와 무관하게 revoked
        result = _result(decision='not_revoked', exit=EXIT_SERIAL, reasons=['task_dir_missing'],
                         next='철회 대상 과업 디렉터리가 없다 — --save 경로를 확인해 재실행', checked_utc=checked)
    elif removed == 0:
        result = _result(decision='not_revoked', exit=EXIT_SERIAL, reasons=['no_permit_to_revoke'],
                         next='이 과업의 유효 허가가 없다 — 철회할 것이 없으므로 변경 없음', checked_utc=checked)
    else:
        result = _result(decision='revoked', exit=EXIT_PARALLEL, reasons=[],
                         next='허가 철회 완료 — 이후 동시 스폰은 훅이 거부한다(재허용은 사용자 지시 + 게이트 exit 0)',
                         checked_utc=checked)
    result['revoked'] = removed
    result['task_dir'] = display_path(target)
    _emit(result)
    return result['exit']


def _emit(result):
    print(json.dumps(result, ensure_ascii=True))


def main(argv=None, env=None, stdin=None, now=None):
    try:
        sys.stderr.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass
    if '--revoke' in (sys.argv[1:] if argv is None else list(argv)):
        return _run_revoke(argv if argv is not None else sys.argv[1:], now)
    try:
        args = build_parser().parse_args(argv)
    except GateArgError as error:
        message = str(error)[:120]
        sys.stderr.write(f'parallel-gate: invalid_args — {message}\n')
        _emit(_result(reasons=['invalid_args'], next='인자 오류 — 명령을 고쳐 재실행하거나 직렬로 진행'))
        return EXIT_SERIAL
    try:
        env = dict(os.environ) if env is None else env
        now = now or datetime.now(timezone.utc)
        home = home_dir()
        directive_raw = resolve_directive(args.directive, stdin)
        result, code = evaluate(args, env, home, directive_raw, now)
    except Exception as error:  # 예외는 전부 internal_error(exit 1)
        sys.stderr.write(f'parallel-gate: internal_error — {type(error).__name__}\n')
        _emit(_result(reasons=['internal_error'], platform=getattr(args, 'platform', None),
                      next='내부 오류 — 직렬로 진행하고 보고에 게이트 오류를 적는다'))
        return EXIT_SERIAL
    _emit(result)
    return code


if __name__ == '__main__':
    sys.exit(main())
