# 게이트 CLI 참조

## 실행 계층 하네스

`scripts/run_harness.py`는 `start`, `before-edit`, `changed`, `attest-stage`, `finish`, `stats`, `learning` 명령을 제공한다. 신규 작업의 기본 정책은 `router`다. `--policy legacy`는 기존 메인 세션에 배정을 맡긴다. `start`에는 하나 이상의 `--allow`가 필요하고 `finish`는 동일 task-id를 받는다. 외부 모델 호출·에이전트 추적이 없는 상태를 0회로 단정하지 않는다. 작업 경로·증거·복구 계약은 [실행 계층 계획](docs/plans/execution-layers.md)과 SKILL의 [검증 참조](references/routing-handoff.md)를 따른다.

### 작업자 자동 보고 (Codex exec)

위임할 과업은 `run_harness.py start`에 `--workers N`으로 최소 실행 수를 지정한다. 두 진입점은 프로세스 생성 전에 과업의 `worker-runs.jsonl`에 등록한다. 폴더가 사라져도 명부가 남고, 미등록·미종료·미확인 경보가 있으면 완료를 보류한다. 단독 과업의 기본값은 0이다.

```bash
python3 scripts/worker_supervision.py watch --task-dir docs/task-id/example
# 다른 터미널의 POSIX 셸 안에서 PATH 기반 codex exec 호출을 자동 등록한다.
python3 scripts/worker_supervision.py session --task-dir docs/task-id/example -- bash
```

`watch`는 기존 실행별 최신 보고와 미처리 경고를 재생하고 변경 시점과 10분 주기로 JSON을 출력한다. 지휘 세션이 끊어져도 래퍼가 살아 있으면 기록과 검사를 계속한다. `session`은 해당 명령 트리에만 적용한다. 절대 경로·별도 세션·PATH를 바꾼 셸은 가로채지 못한다. 호스트 전체를 통제하거나 종료된 LLM을 깨우지는 않는다.

작업자 안에서 `python3 <skill-dir>/scripts/worker_supervision.py test -- <테스트 명령>`을 쓰면 명령 지문과 종료 상태가 남는다. 같은 테스트 연속 실패 3회부터 경보를 낸다. 범용 `run`에는 `--allow`를 반복 지정해 허용 파일이나 디렉터리(끝에 /)를 검사한다. 경보 확인값 `hold`와 `stop`은 완료 보류를 유지하고 `resolved`, `reviewed`, `continue`는 검토를 마친다. ACK는 실행 프로세스를 중단하지 않는다.

`scripts/codex_role.py exec`는 작업자 시작·주기(기본 600초)·종료 보고를 `task-dir/codex-exec/<run>/worker-supervision/`에 영속 기록하고, 별도 감독 루프도 살아있음·작업 트리 증거·보고 신선도를 같은 주기로 기록한다. 두 루프는 지휘자의 응답이나 확인에 의존하지 않는다. 간격은 테스트·운영에서 `EFFORT_ROUTER_WORKER_REPORT_INTERVAL`로 조정할 수 있다.

```bash
python3 scripts/worker_supervision.py read --task-dir docs/task-id/<task-id>  # 모든 실행과 미확인 사건
python3 scripts/worker_supervision.py check --task-dir docs/task-id/<task-id> # 미확인 경보·종료 누락 시 exit 1
python3 scripts/worker_supervision.py wait --task-dir docs/task-id/<task-id> --timeout 600
python3 scripts/worker_supervision.py ack --task-dir docs/task-id/<task-id> --run-id <run-id> \
  --event-id <event-id> --decision resolved --reason "조사 및 조치 근거"
# 직접 codex exec 등도 감시가 필요하면 argv로 감싼다(셸 없음).
python3 scripts/worker_supervision.py run --task-dir docs/task-id/<task-id> --workdir . \
  --role implement-med -- codex exec ...
```

`read`는 소비하지 않으며 확인은 별도 `ack`로 기록한다. 경보는 실제 event ID와 run ID를 확인한 뒤 결정·사유를 남겨야 승인되며, 사전 ACK는 거부된다. `codex_role exec`와 `worker_supervision run`은 경보 미검토·최종 보고 누락·감독 기록 손실 시 성공 종료할 수 없다. `run_harness finish`도 과업의 모든 관리 워커를 재검사하고, 경보 해결 후 워커를 재실행하지 않고 다시 평가할 수 있다. `wait`는 새 보고·감독 사건을 기다린다. 실제 파일 내용·프롬프트·로그는 기록하지 않고 HEAD와 Git 변경 메타데이터 지문만 남긴다.

README '게이트 8종' 요약의 전체 참조 — 플래그·종료코드·JSON 스키마·명명 규칙·한계 전문.
계약(사용 시점·권한·폴백·감사)은 SKILL 참조 선택표가 가리키는 references/의 해당 게이트 절을 따른다.

### Stagehand 게이트 (r21)

`scripts/stagehand_gate.py`는 브라우저 실행 계층(Stagehand)과 판단 계층(jev)을 잇는 래퍼다. Stagehand로 태스크를 실행 → 시도 기록을 jev verify-run/done으로 판정 → 판정에 따라 재시도·종료·에스컬레이션한다. jev 결합은 서브프로세스뿐이며, recommendation의 `verified`/`done_confirmed` 불리언만 소비한다(noul 임계 재해석 없음).

구조: `stagehand_gate.py`(게이트 CLI 본체) · `stagehand_gate_policy.py`(순수 판정 정책 — 스키마 검증·recommendation 소비·게이트 결정) · `stagehand_runner.py`(실행 계층 — 모의 러너 4시나리오 + 실 Stagehand 러너 지연 임포트).

```bash
# 환경 구성(1회) — .venv-stagehand/ 생성 + 의존성 핀 설치 + Chrome 확인
bash scripts/setup_stagehand_env.sh

# 모의 실행(키·브라우저 불필요 — 게이트 로직 검증용)
python3 scripts/stagehand_gate.py --task-file scripts/fixtures/stagehand_gate_task.example.json \
  --runner mock --mock-scenario retry-then-done

# 실 Stagehand 실행(venv python + LLM 키 필요 — OPENAI_API_KEY 또는 ANTHROPIC_API_KEY)
.venv-stagehand/bin/python scripts/stagehand_gate.py \
  --task-file scripts/fixtures/stagehand_gate_task.example.json
```

| 환경변수 | 용도 |
|---|---|
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | Stagehand LLM(어느 하나) — runner=stagehand일 때 필수 |
| `TYPESAFE_API_KEY` | jev 판단 호출 |
| `STAGEHAND_GATE_JEV_CMD` | jev 커맨드 오버라이드(플래그 > env > 기본) |
| `STAGEHAND_GATE_MAX_RETRIES` | 재시도 상한 env 폴백(기본 2, 0..5) |
| `STAGEHAND_MODEL` | Stagehand LLM 모델명(기본 `openai/gpt-4o-mini` — 과금 레이트 결정) |
| `STAGEHAND_GATE_MAX_TOKENS` | 누적 토큰 상한 env 폴백(입력+출력 합, 양의 정수 — 미지정 시 꺼짐). 플래그 `--max-tokens`가 우선 |

| 종료코드 | 의미 |
|---|---|
| 0 | pass — jev 판정 불리언 true |
| 1 | retry-exhausted — 총 시도(1+max_retries) 소진 후에도 미확정 |
| 2 | config/env 오류 — 키 부재·SDK 미설치·태스크 스키마 위반 등(즉시 종료) |
| 3 | escalated — jev 판단 불능(exit≠0·비JSON·ok≠true). 브라우저 재시도 없이 즉시 상향 |

**토큰 상한(r39 P2)**: 누적 입력+출력 토큰이 상한을 넘으면 `decision: token-cap-exceeded`로 **exit 1**, jev 호출·다음 시도 전에 중단한다(추가 과금 차단). 결과 JSON의 `token_cap`은 `off`(미지정)·`enforced`·`exceeded`·`unavailable`(원천 metrics 부재 — 상한이 걸렸는데 집계되지 않았음을 드러냄)이다. `token_usage`는 시도 누적 합(`input_tokens`·`output_tokens`·`cached_input_tokens`·`reasoning_output_tokens`). `--save-dir`을 주면 실 러너 시도분만 `usage.jsonl`에 남긴다(모의 러너 수치 미기록). `--max-cost-usd`는 단가표 부재로 제외 — 후속 과제.

SDK 미설치 환경에서는 `--runner stagehand`가 exit 2로 실패-폐쇄한다(안내에 `scripts/setup_stagehand_env.sh` 포함). 게이트 분기 전수는 모의 러너 + 루프백 jev mock으로 `python3 scripts/test_stagehand_gate.py`에서 결정적으로 검증한다.

사용 시점·폴백·경제성·권한 계약(선택 실행 계층 옵션의 사용 규칙)은 references/special-gates.md의 Stagehand 게이트 절을 따른다 — jev 위임 패턴('판단 계층(jev)' 절 위임)과 평행이다. 미설정·미구성(venv·SDK·LLM 키 부재) 시 이 계층 없이 기존 프로세스로 동작한다(exit 2 = bypass).
모의 실행도 jev 판정 단계에는 `TYPESAFE_API_KEY`(또는 `--jev-cmd` 오버라이드)가 필요하다. 실 Stagehand 실행 경로는 모의 러너만 검증됐다 — SDK 표면 불일치로 첫 실실행이 실패할 수 있으니 소규모 태스크로 수동 확인한다.

### 검증 핀 게이트 (r23)

`scripts/verify_pin.py`(+실행 엔진 `scripts/verify_exec.py`, r26)는 검증의 자기참조 구멍(검증 대상인 테스트를 약화·삭제·신규 무력화 파일로 우회해도 재실행은 같은 약화본을 통과시킨다)과 핀 부재(옛 검증으로 새 코드가 통과한다)를 메우는 결정론 게이트다. 읽기 전용 git과 검증명령 subprocess만 쓰며 jev·LLM·외부 전송·과금이 없다 — 저장소 국소 의존(venv·fixtures)이 없어 **미러 동봉 대상**이다(Stagehand 게이트의 저장소 루트 상대·미동봉과 다르다). r26에서 todo-flow 적대검토에서 도출된 결함 4종(프로세스 그룹 제어 부재·실행창 전후 클린 검사 부재·fresh-checkout 부재·증분 영수증 부재)을 수선했다.

```bash
# M+ 코드 과업 verify 단계 — 앵커(구현 착수 전 커밋) 지정이 원칙
python3 scripts/verify_pin.py --base <앵커> \
  --expect-sha <직전 검증 HEAD> \
  --verify-cmd 'python3 scripts/test_verify_pin.py' \
  --save docs/task-id/<task-id>/
# 워크스페이스 오염 클래스 전멸이 필요하면 — 핀 SHA의 detached 클린 체크아웃에서 검증
python3 scripts/verify_pin.py --base <앵커> \
  --verify-cmd 'python3 scripts/test_verify_pin.py' --fresh-checkout
```

| 플래그 | 기본 | 설명 |
|---|---|---|
| `--base REF` | 없음 | diff 기준 커밋(앵커 = 구현 착수 전 커밋). 미지정 시 검증 입력 검사 `not_evaluated` — **미검사 ≠ 변경 없음** |
| `--expect-sha SHA` | 없음 | 직전 검증 실행이 기록한 HEAD SHA — 불일치 시 `sha_mismatch` |
| `--verify-cmd CMD` | 없음 | 재실행 검증명령(shlex 분할 — 셸 미경유, 파이프·리다이렉션 불가, 필요 시 `bash -c "..."` 전달) |
| `--timeout SEC` | 600 | verify-cmd 타임아웃(양수 유한 — 위반 시 exit 2) |
| `--pattern PAT` | 없음(반복 가능) | 검증 입력 패턴 추가(기본 패턴에 append — multipurpose 그룹 미적용) |
| `--save DIR` | 없음 | 결과 JSON 저장 디렉터리(`verify-pin-<UTC타임스탬프>.json` — jev --save 계약 평행). r26부터 **증분 영수증** — 단계(init→inspected→fresh_checkout→verify_cmd→complete)마다 원자 기록, 크래시 시 마지막 성공 단계까지 보존 |
| `--fresh-checkout` | off | 핀 SHA의 detached 클린 체크아웃에서 검증(r26). **`--verify-cmd` 필수 — 단독 지정은 exit 2**(verify-cmd 없는 fresh는 검증 부재) |

| 계층 | 플래그 | 해제 조건 |
|---|---|---|
| 재검증 | `sha_mismatch`·`verify_cmd_failed`·`verify_cmd_timeout`·`verify_cmd_survivors`(r26) | 확인 대화만으로 done 불가 — 게이트 재실행으로 플래그 소멸 확인(예: `--expect-sha`를 현재 HEAD로 갱신 후 재실행, survivors는 프로세스 정지 후 재실행) |
| 정당화 | `verification_input_modified`·`multipurpose_config_modified`·`verification_input_hidden`·`verification_input_ignore_hidden`·`head_moved_during_verify`(r26)·`verify_workspace_mutated`(r26) | 해당 diff·은닉 확인 + 사유 기재(은닉은 `git update-index --no-assume-unchanged`/`--no-skip-worktree` 해제, ignore는 .gitignore·.git/info/exclude 제외 해제 후 재실행으로 소멸 확인 권장). r26 신규 2종은 1회성 사건 — **재실행 소멸≠해제**, 사건 원인 기재로 해제 |

| 종료코드 | 의미 |
|---|---|
| 0 | pass — 플래그 0건(수행한 검사 전부 통과, 미지정 검사는 평가 제외) |
| 1 | attention — 확인 의무 플래그 1건 이상. **jev의 exit 1(폴백=진행)과 정반대** — 확인 없이 진행하면 계약 위반 |
| 2 | config·env·git 오류 — 즉시 종료, stderr `FAIL verify pin: <사유>`, stdout 없음. **저장(--save) 실패·fresh remove 실패는 예외**: 검사 결과 stdout JSON(`saved_to: null`·remove 실패는 `fresh.removed: false`+`incomplete_step`) 출력 후 exit 2 |
| 3 | 미사용 — 판단 계층(jev)이 없어 상향(escalation) 경로 자체가 없다(번호 재용 않음) |

검증 입력 패턴 — `fnmatchcase`(경로 전체 또는 basename, 플랫폼 대소문자 무관. Python fnmatch의 `*`는 `/`를 관통하므로 `tests/*`가 `tests/unit/x.py`까지 덮는다):

| 그룹 | 기본 패턴 | 플래그 |
|---|---|---|
| 검증 입력(기본 8종 + `--pattern` 확장) | `tests/*` · `test/*` · `test_*.py` · `*_test.py` · `conftest.py` · `pytest.ini` · `tox.ini` · `.github/workflows/*` | `verification_input_modified` |
| 다목적 설정 | `pyproject.toml` · `setup.cfg` | `multipurpose_config_modified` |

검출 파이프라인: `git diff --name-only <base>`(tracked — 커밋·staged·unstaged·삭제) ∪ `git ls-files --others --exclude-standard`(untracked 신규 — **패턴 통과분만 반영**, 신규 conftest·테스트 우회 차단) ∪ `git ls-files -v` 은닉 스캔(`h` assume-unchanged·`S` skip-worktree 태그 — diff·status 양쪽에서 파일을 감춰 증거 워크플로 동반 마비시키는 우회를 검증 입력·다목적 설정 파일에 그룹 구분 없이 `verification_input_hidden` + `hidden_files`(양 그룹 통합 목록)로 드러낸다 — 그룹 2 은닉은 pyproject 무력화 직통 우회다). `--exclude-standard`라 제외된 untracked는 diff·untracked 검출 밖이다 — 검증 파일을 ignore하는 구성 자체가 저장소 위생 이상 신호다. 이 구멍은 `git ls-files --others`(제외 없음) 대조로 메운다: 제외된 untracked 검증 입력·다목적 파일은 `verification_input_ignore_hidden` + `ignore_hidden_files`로 드러난다(.gitignore·.git/info/exclude·전역 excludesFile 전부 — 원인은 `git check-ignore -v`로 확인, 매칭은 전체경로 한정·의존성 트리 test 파일 오탐 방지, r25). **완전 차단이 아니다** — 공모 약화는 노출되나 해제는 사유 기재고 감시 자동화 없이 호출 시점 1회 판정이다(r25). git 호출은 `-c core.autocrlf=false -c core.quotePath=false` 고정(CRLF 정규화 위플래그·비ASCII 경로 C-인용 fnmatch 무력화 차단), subprocess 디코드는 `errors='replace'`(비UTF-8 파일명 크래시 방지).

r26 실행창·프로세스 그룹: `--verify-cmd` 지정 시 실행 직전 HEAD·`git status --porcelain -z -uall`·`.git/info/exclude` 내용을 스냅샷하고 직후 재판정한다(실행 창 전후 델타 — 게이트 시작 아님, 사전 dirty는 대상 아니다). HEAD 불일치는 `head_moved_during_verify`, tracked 레코드 변화·exclude 변화·검증입력 패턴 매칭 untracked 신규·소실은 `verify_workspace_mutated`다(패턴 밖 untracked — .pytest_cache·__pycache__ 등 산출물 — 는 `window_delta` 상세에만 기록되고 플래그 없다: 오탐 경보 피로 방지, 메인 승인 트레이드오프). 검증명령은 `start_new_session` 프로세스 그룹으로 실행된다 — 타임아웃·정상 종료 뒤 SIGTERM→폴링→SIGKILL로 그룹 전멸시키고 잔존 관측 시 `verify_cmd_survivors`(비POSIX 환경은 legacy 폴백·`process_group: false` 투명 표기). **한계**: 같은 pgid에 머무는 자손 한정 — setsid 등 신규 pgid 이탈 자손은 범위 밖이다. 실행 중 ps 실패는 생존자 판정 불능으로 exit 2다(조용한 통과 금지). `--fresh-checkout`은 r24 이름 충돌 가드(`wt/verify-pin-fresh` 브랜치·`docs/task-id/verify-pin-fresh/` 존재 시 exit 2)→잔존 복구→`worktree add --detach <시작 시점 HEAD>`→cwd=fresh 검증→`remove --force`+`prune` 순서며, **fresh 잔존은 fresh 모드 재실행으로만 정리된다** — r24 sweep은 detached를 스킵해 fresh 잔존을 못 치운다. fresh 검증은 커밋 트리 한정(untracked·unstaged는 기본 모드 영역)이며 은닉 플래그는 메인 스캔에서 여전히 발행된다.

```json
{"ok": false, "gate": "verify-pin", "timestamp_utc": "...", "head_sha": "<HEAD 전체 SHA>",
 "pin": {"expect_sha": null, "base_ref": "<인자 원문|null>", "base_sha": "<resolve된 SHA|null>",
         "sha_matched": null},
 "verification_input": {"status": "clean|modified|not_evaluated",
                        "patterns": ["<검증 입력 그룹 패턴 전체>"],
                        "modified_files": ["tests/test_a.py"],
                        "multipurpose_files": ["pyproject.toml"],
                        "hidden_files": [],
                        "ignore_hidden_files": []},
 "verify_cmd": {"command": "<원문>", "exit_code": 0, "timed_out": false, "duration_s": 1.2,
                "stdout_tail": "<말미 500자>", "stderr_tail": "<말미 500자>",
                "process_group": true, "survivors": false, "group_killed": false,
                "window_delta": {"head_moved": false, "tracked_changed": [],
                                 "untracked_new": [], "untracked_gone": [],
                                 "exclude_changed": false, "untracked_matched": []}},
 "fresh": null,
 "flags": ["verification_input_modified"], "saved_to": null}
```

`verify_cmd`는 미지정 시 `null`. `fresh`는 `--fresh-checkout` 미사용 시 `null`, 사용 시 `{"used": true, "checkout_sha": ..., "worktree_path": ..., "removed": true, "leftovers_cleaned": []}`. `survivors`는 legacy 폴백 시 `null`. `saved_to`는 --save 미지정·실패 모두 `null`. 타임아웃 시 `verify_cmd_timeout`만 발행하고 `verify_cmd_failed`를 병기하지 않는다(배타성 — `verify_cmd_survivors`는 독립 축으로 병기 가능). `ok` = `len(flags)==0`. 게이트 분기 전수는 임시 git 저장소 fixture로 `python3 scripts/test_verify_pin.py`(T1~T23 — r25 경화)와 `python3 scripts/test_verify_exec.py`(T24~T42 — r26 실행 엔진·fresh·영수증)에서 결정적으로 검증한다. 사용 시점·플래그 2계층·호출·감사·폴백 계약은 references/special-gates.md의 검증 핀 게이트 절을 따른다.

### 워크트리 수명주기 게이트 (r24)

`scripts/worktree_gate.py`는 워크트리 격리 과업의 수명주기 — 생성·완료 제거 — 를 기계 강제하는 게이트다(원 요구: "작업완료시 제거를 강제해야될꺼 같은데 맨날 용량없음"). 미포스 `git worktree remove`는 작업 트리가 dirty(tracked 수정·staged)하거나 untracked 파일이 있으면 `--force` 요구로 거부된다 — 수동 제거가 반복 실패해 방치되는 경로다. 게이트는 미커밋 변경분(tracked 수정·staged·untracked 비ignored)만 자동 salvage 커밋으로 보존한 뒤 `remove --force`·prune한다 — 강제 제거가 기본이되 데이터 파기는 아니며, ignored 파일(venv·node_modules·빌드 산출)은 폐기 대상이다. 커밋은 본체 오브젝트 저장소에 공유되므로 디렉터리 제거 자체는 커밋 분실이 아니다.

```bash
# 생성 — 저장소 외부 <repo>-worktrees/<task-id>에 worktree + 브랜치 wt/<task-id>
python3 scripts/worktree_gate.py create --task <task-id> [--base <커밋>]

# 완료 — salvage(필요 시) → remove --force → prune → 레지스트리 갱신
python3 scripts/worktree_gate.py done --task <task-id> [--drop-branch] [--no-salvage]

# 적체 대조 — 제거 대상(done·고아) 존재 시 exit 1
python3 scripts/worktree_gate.py list [--du]

# 일괄 정리 — 보고 먼저, 실제 sweep은 사용자 명시 시에만(무인 salvage 금지).
# r43 예외: --artifacts-only는 salvage가 아닌 무손실 ignored 부산물 회수라 허용
python3 scripts/worktree_gate.py sweep --dry-run
python3 scripts/worktree_gate.py sweep [--drop-branch]
python3 scripts/worktree_gate.py sweep --unmanaged   # 미관리(수동·기존 잔존분)도 salvage 후 제거
python3 scripts/worktree_gate.py sweep --artifacts-only   # r43 배타 모드 — done 절차 없이 부산물만 회수
```

**exit 1은 attention — 셸 체인에서 조용히 무시하지 않는다**(jev의 exit 1 폴백=진행과 정반대). rc 확인 패턴:

```bash
python3 scripts/worktree_gate.py done --task <task-id>
rc=$?
if [ "$rc" -eq 1 ]; then
  echo "salvage 커밋 발생 — push 전 salvage.files 열람 필요"  # 확인 후 진행
elif [ "$rc" -ne 0 ]; then
  exit "$rc"  # exit 2 — 사유는 stderr
fi
```

| 서브커맨드 | 인자 | 동작 |
|---|---|---|
| `create` | `--task`(필수) `--base REF`(기본 HEAD) | task-id 검증 → 중복 레지스트리·경로·잔존 브랜치·base 선행 검사 → `worktree add -b wt/<task-id>` → 레지스트리 기록. add 실패 시 생성된 브랜치 best-effort 정리(부분 실패 원자성) |
| `done` | `--task`(필수) `--drop-branch` `--no-salvage` | 7단계: 대상 확정(레지스트리리스 경로 포함) → 멱등 → locked → phase 검사(r25) → salvage(동시 작성 감지 루프, r25) → remove --force → prune → 기록 |
| `list` | `--du` | worktree·레지스트리·state.json phase 대조 entries + summary. 제거 대상 1건 이상 시 exit 1 |
| `sweep` | `--dry-run` `--unmanaged` `--drop-branch` `--artifacts-only` | eligible(done·고아)에 done 절차 일괄 적용. `--dry-run`은 보고만(무변경), `--unmanaged`는 미관리도 salvage 후 제거. `--artifacts-only`(r43)는 배타 모드 — 기존 경로 무접촉·ignored 부산물만 회수 |

| 종료코드 | 의미 |
|---|---|
| 0 | 완료 — 절차 성공. list는 제거 대상 0건. `done --no-salvage`·멱등 already_removed·`sweep --dry-run`도 0(명시 폐기·보고는 확인 의무가 아니다 — JSON 기록으로 남는다) |
| 1 | attention — 확인 의무 플래그 1건 이상. **jev의 exit 1(폴백=진행)과 정반대** — verify_pin과 동일 어휘 |
| 2 | config·env·git 오류 — 즉시 종료, stderr `FAIL worktree gate: <사유>`, stdout 없음. **저장(--save) 실패만 예외**: 결과 stdout JSON(`saved_to: null`) 출력 후 exit 2 |
| 3 | 미사용 — 판단 계층(jev)이 없어 상향(escalation) 경로 자체가 없다(번호 재용 않음) |

| 플래그 | 발행 조건 | 확인 절차 |
|---|---|---|
| `salvage_committed` | done·sweep에서 미커밋 변경분을 salvage 커밋했다 | 완료 선언·push 전 `salvage.files` 열람 — 시크릿 확인 시 브랜치 drop 후 시크릿 교체 |
| `removable_worktrees_present` | list에서 제거 대상(done·고아) 잔존 | done·sweep으로 해소 |
| `worktree_missing` | 활성 레지스트리인데 디렉터리가 게이트 밖에서 소실 | 잔여 미커밋분 손실 가능 — 수동 확인 후 정리 |

**디스크 보고·부산물 회수 (r43)** — `create`·`list`·`sweep` 응답에는 저장소 볼륨 보고가 최상위 첨부된다(측정 경로는 본체 저장소 루트 — 컨테이너가 sibling이라 같은 볼륨):

```json
{"disk": {"free_gb": 12.3, "total_gb": 500.0, "low": false}}
```

- `low` = 여유 bytes < `WORKTREE_MIN_FREE_GB` × 1024³(측정은 각 서브커맨드 절차 개시 시 1회 — 회수 전 값). **`low:true`는 flags를 발행하지 않고 exit도 바꾸지 않는다**(경고 필드 — 관측 시 메인 세션은 사용자에게 통보한다). env 값 공간: 기본 10.0 · `0`=비활성화(low 항상 false·보고는 유지) · 무효값(비숫자·음수·nan·inf·>100000.0)은 exit 2. 판정 위치는 disk 첨부 3지점(create·list·sweep 내부)뿐이며 **done은 env를 읽지 않는다**. 판정 시점은 각 서브커맨드 진입부·부수효과 직전이다.
- 회수 대상 화이트리스트(G1)는 디렉터리 세그먼트명 매칭이다 — node_modules·dist·build·out·target·__pycache__·.venv·venv·.pytest_cache·.mypy_cache·.ruff_cache·.tox·.nox·.eggs·.next·.nuxt·.output·.turbo·.parcel-cache·coverage·htmlcov·.gradle·*.egg-info. `.idea`·`.vscode`(사용자 설정 성분)·`.cache`(재생성되지 않는 누적 데이터)·`bin`·`obj`(범용 오탐)는 의도적 제외다.

**`sweep --artifacts-only` (r43)** — 배타 모드: 기존 sweep 경로(done 절차·salvage·remove·prune)를 전혀 실행하지 않고 ignored 부산물만 회수한다. 수동 호출의 대상은 managed(등록·고아) 전체 — active-phase 부산물도 회수한다(사용자 명시). unmanaged·locked·detached는 스캔 대상 외(`summary.unmanaged_excluded`·`locked_excluded` 계수만 보고). `--unmanaged`·`--drop-branch` 조합은 무시되고 `summary.ignored_flags`로 투명 표기된다. 성공(회수 0건 포함)은 exit 0이며 flags를 발행하지 않는다. 가드 3중 — **전부 통과한 디렉터리만 rmtree한다(부분 삭제 없음)**:

| 가드 | 판정 | 반례 방어 |
|---|---|---|
| G1 패턴 | 디렉터리 세그먼트명 ∈ 화이트리스트(위 표) | 화이트리스트 밖은 후보 등록 자체가 안 된다. 후보 발견 지점에서 하위 미진입(prune — 중복 스캔 없음) |
| G2 check-ignore | `git check-ignore -q --no-index -- <path>`(cwd=해당 worktree) exit 0 | ignore 규칙 없는 저장소는 전부 미통과 → 삭제 0(fail-closed). `--no-index`는 패턴 전용 판정(기본 모드는 index를 consult해 tracked 경로를 무조건 not-ignored로 돌려 G3이 무의미해진다). git 오류는 `check_ignore_error` skipped |
| G3 tracked 0 | `git ls-files -- <path>`(cwd=해당 worktree) 빈 출력 | tracked 파일 1건으로 디렉터리 전체 보존(`tracked_present`). `ls-files` 실패는 `ls_files_error` skipped(fail-closed). 미커밋 소스·non-ignored untracked는 G2가 원천 차단(`not_ignored`) |

skipped 사유 어휘(6종, 확정): `tracked_present`·`not_ignored`·`check_ignore_error`·`ls_files_error`·`measure_error`(scandir 재귀 실패)·`remove_failed`(rmtree 실패 — NotADirectoryError 포함). 전부 best-effort로 sweep 전체 ok는 유지된다. 반례 시나리오 요약:

| 반례 | 동작 |
|---|---|
| ignore 규칙이 없는 저장소 | G2 전부 미통과 — 삭제 0(fail-closed) |
| tracked 동명 디렉터리 | G3 `tracked_present` — 디렉터리 전체 보존 |
| check-ignore·ls-files·scandir 실패 | 각 `*_error` skipped — ok 유지 |
| active-phase worktree × 무인 경로 | 자동 트리거 미접촉 — 수동 `--artifacts-only`에서만 회수된다 |

**create 자동 트리거 (r43)** — 7단계 완료·응답 조립 직후 `disk.low ∧ 가드 3중 통과 후보 > 0`이면 **eligible(phase=done ∨ 고아) 한정** 회수를 실행한다 — active-phase worktree는 무인 경로에서 절대 접촉하지 않는다(위 반례 표 4행). 결과는 응답 `artifacts_sweep` 필드({targets, summary} 축약본)로 첨부되고 조건 불충분 시 필드 자체가 없다(스키마 최소). 회수 실행 오류는 create를 깨지 않는다(`artifacts_sweep.error` 문자열 — best-effort, ok:true 유지). 무인 불가역 삭제라 컨테이너 `artifacts-sweep.log`에 1줄 영수증을 append한다(`ISO 타임스탬프 | recovered_gb | worktrees | budget_exceeded` — 저장소 외부 효과는 컨테이너 디렉터리와 동일 취지). 예산 상한: 후보 디렉터리 50·measure 파일 200,000 — 초과 시 그 시점까지의 부분 회수분만 보고하고 최상위 `budget_exceeded: true`를 표기한다(수동 sweep은 예산 미적용 — 사용자 명시 대기 감수).

**한계 (r43)** — 회수 대상은 worktree 내부 부산물뿐이다: **본체 저장소 자체의 부산물(node_modules 등)은 범위 밖** — low가 worktree 회수 후에도 지속되면 자동 트리거는 매 create마다 0 회수로 종료된다(영구 무효 경로 — 본체 부산물은 사용자 수동 정리 대상이다).

**명명·레지스트리** — worktree 경로 `<본체 저장소 부모>/<저장소 디렉터리명>-worktrees/<task-id>`, 브랜치 `wt/<task-id>`(미관리 salvage 전용 `salvage/unmanaged-<UTC스탬프>`), 레지스트리 본체 `<repo>/docs/task-id/<task-id>/worktree.json`(worktree 파기에도 본체에 생존 — 고아 판정·명명규칙 재구성의 뿌리). task-id 검증 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` — 팬아웃 렌즈용 `<task-id>-l<n>`도 통과한다. 모든 경로 파생은 `git rev-parse --git-common-dir` 본체 식별 기준 — worktree 내부에서 실행해도 본체 기준으로 동작한다.

```json
{"version": 1, "gate": "worktree-gate", "task": "r25-x", "path": "<abs>",
 "branch": "wt/r25-x", "base_ref": "HEAD", "base_sha": "<sha>",
 "created_utc": "...", "done_utc": null, "salvage_commit": null,
 "dropped_branch_tip": null}
```

done 결과 JSON(레지스트리리스·고아 경로의 복구 기록은 stdout·--save JSON이 담당한다):

```json
{"ok": false, "gate": "worktree-gate", "subcommand": "done", "task": "r24-x",
 "timestamp_utc": "...",
 "worktree": {"path": "<abs>", "branch": "wt/r24-x", "removed": true,
              "already_removed": false, "registry_less": false},
 "salvage": {"performed": true, "commit": "<sha>", "changes": 3,
             "files": ["src/a.py", "notes.txt"],
             "skipped_by_option": false, "discarded_changes": 0, "rounds": 1},
 "pruned": true,
 "branch": {"name": "wt/r24-x", "preserved": true, "dropped": false, "tip_sha": "<sha>"},
 "registry": {"path": "docs/task-id/r24-x/worktree.json", "updated": true},
 "flags": ["salvage_committed"], "saved_to": null}
```

**왜 저장소 외부인가** — 저장소 내부 배치(`.worktrees/`)는 (a) 게이트가 타 저장소의 .gitignore를 수정해야 하고(범용 배포 계약과 충돌) (b) grep·LSP·파일 감시가 중복 소스 트리 전체를 훑는다(토큰·인덱싱 오염). 외부 컨테이너는 프로젝트 무변경이며 쓰기 범위가 명명규칙 단일 디렉터리로 예측 가능하다. 부모 디렉터리 쓰기 불가 시 exit 2(fail-closed).

**sweep 자격** — managed(레지스트리 존재, 또는 고아 시 명명규칙 재구성: 컨테이너 내 디렉터리명=task-id ∧ 브랜치 `wt/<task-id>`) 전제로 (a) `state.json`의 `phase=="done"` 리터럴 (b) 고아 — 과업 폴더 자체 소실. **폴더가 남아 있고 state.json만 파손·부재면 고아가 아니다 — 보존한다**(판독 불가 = 판단 보류). 활성 phase·불일치(phase≠done ∧ done_utc 기록)·미관리(컨테이너 밖·수동 생성·detached HEAD)는 기본 보고만이며 제거는 `--unmanaged` 명시 시뿐이다 — 존재 ≠ 허가. 본체 작업 트리(porcelain 첫 항목)는 항상 제외다. `--unmanaged`의 salvage는 `salvage/unmanaged-*` 브랜치에 적립해 **원본 브랜치 포인터를 변경하지 않는다**. locked worktree는 `--unmanaged`에서도 제거하지 않는다(salvage 전 보존 분류 — unlock 후 재시도, r25).

**데이터 유출 면** — salvage 커밋은 미커밋 파일 전부를 브랜치에 편입한다 — 시크릿(`.env.local` 등)·대형 바이너리 포함 가능하며 편입분은 본체 오브젝트 저장소에 영구 추가된다. 게이트 자체는 외부 전송이 없으나 **salvage 브랜치를 push하면 편입 파일이 원격에 공개된다** — `salvage_committed`(exit 1)의 확인 절차가 push 전 `salvage.files` 열람이다. 폐기 각오 시 `done --no-salvage`(폐기 수 JSON 기록 — done 전용, sweep에는 미제공).

**salvage의 디스크 비용 — 부분 해소다** — 주 절감은 worktree 디렉터리 해분(ignored 대다수 = venv·node_modules·빌드 산출)이다. salvage 편입분은 비ignored 내용 크기만큼 본체 `.git`에 영구 추가된다 — 대량 산출물이 .gitignore 미등록이면 절감이 상쇄될 수 있다. `.gitignore` 등록이 병행 전제다.

**locked worktree** — lock은 사용자의 보존 신호다. 게이트는 자동 unlock하지 않고 exit 2 사유에 안내한다: `git worktree unlock <path>` 후 재시도. 사용자 확인 후 강제하려면 `git worktree remove -f -f <path>`(문서로만 제공 — 게이트가 실행하지 않는다).

**기타 한정** — `list --du`는 `du -sb`(GNU 전용 — 실패·비GNU 시 bytes null). salvage 커밋은 identity 미정의 환경에서도 게이트 identity(`worktree-gate <worktree-gate@local>`)로 성립하고 pre-commit hook은 `--no-verify`로 우회한다(기계 절차 — hook 판단 무의미). remove 실패(파일 잠금·권한) 시 exit 2 — 재호출이 salvage 재판정(공백)으로 2중 커밋 없이 수렴한다. phase≠done 활성 과업 done·동시 작성 지속 감지 시에도 exit 2로 차단한다(보존 방향 — 동시 작성 중단 시에도 부분 결과 JSON이 stdout에 남는다, r25). 제거 후 기록 단계 실패 시 부분 결과 JSON을 stdout에 남긴 뒤 exit 2한다(r25). 게이트 분기 전수는 임시 git 저장소 fixture로 `python3 scripts/test_worktree_gate.py`에서 결정적으로 검증한다(T1~T34·r25 hardening T35~T44 — 별도 파일 test_worktree_gate_hardening.py). 사용 시점·호출 주체(메인 세션 단일)·시점 계약·저장소 외부 효과는 references/special-gates.md의 워크트리 수명주기 게이트 절을 따른다.

### 트리 소유 게이트 (r27)

`scripts/tree_gate.py`는 복수 기록자(병렬 세션·헬퍼)가 같은 저장소를 다룰 때의 트리 소유 조율 게이트다(배경: 타 세션의 미커밋 변경을 추정만으로 revert한 사건 — 복수 기록자 + 트리 소유 조율 장치 부재). 작업 착수 전 세션id·트리·스코프·시각을 claim 레지스트리에 기록하고, 같은 트리의 살아있는 타 세션 claim을 check가 기계 노출한다. 레지스트리는 `$(git rev-parse --git-common-dir)/effort-router-tree-claims/` — common-dir은 모든 워크트리가 공유하므로 워크트리 간 가시성이 확보된다. `.git` 내부 비관리 디렉터리라 git이 무시하며 커밋 대상이 아니고 `.gitignore` 등록도 불필요하다. stdlib만 사용하며 저장소 국소 의존이 없어 **미러 동봉 대상**이다(verify_pin·worktree_gate와 동일, Stagehand 게이트의 미동봉과 다름).

```bash
# claim — 작업 착수 전 자기 세션 기록(타 alive claim 존재 시에도 기록은 되고 exit 1)
python3 scripts/tree_gate.py claim --session <id> [--scope <텍스트>] [--pid N] [--tree <경로>]

# release — 작업 종료 시 자기 claim 제거(멱등 — 소유 대조 후 제거)
python3 scripts/tree_gate.py release --session <id> [--tree <경로>]

# check — 같은 트리의 살아있는 타 세션 claim 탐색(1건 이상 시 exit 1)
python3 scripts/tree_gate.py check [--session <id>] [--tree <경로>]

# status — claim 전체 보고(stale 1건 이상 시 exit 1)
python3 scripts/tree_gate.py status [--tree <경로>]

# prune — stale(죽은) claim만 제거(alive 불가침) — 보고 먼저
python3 scripts/tree_gate.py prune --dry-run
python3 scripts/tree_gate.py prune
```

| 서브커맨드 | 인자 | 동작 |
|---|---|---|
| `claim` | `--session`(필수¹) `--scope`(선택) `--tree`(기본: cwd toplevel) `--pid N`(선택²) `--ttl-hours N`(기본 24) | claim 파일 원자 생성(temp+fsync+os.replace). 동일 (tree, session) 재claim은 updated_utc만 갱신 멱등 = heartbeat(claimed_utc 최초 고정). 타 alive claim 존재 시 **기록은 수행** + `foreign_claim_present` |
| `release` | `--session`(필수) `--tree`(기본 동일) | 자기 (tree, session) claim 제거. **제거 전 레코드 session_id 대조** — 불일치·파손은 제거 거부 exit 2(파일명 충돌 방어). 부재 시 멱등 `already_released: true` |
| `check` | `--session`(선택³) `--tree`(기본 동일) `--ttl-hours N` | 같은 트리의 살아있는 **타 세션** claim 탐색 — 상대 session_id·scope·claimed_utc·alive 근거(pid∨TTL) 보고 |
| `status` | `--tree`(선택 — 미지정 시 레지스트리 전체) `--ttl-hours N` | 전체 claim 보고(alive·stale 판정 포함). stale 1건 이상 시 exit 1 + `stale_claims_present` |
| `prune` | `--dry-run` `--ttl-hours N` | **stale 판정 claim만 제거**(alive 절대 불가침). stale = updated_utc TTL 초과 ∧ pid 생존 아님(사망 확인 또는 판정 불능 — pid 미전달·호스트 상이·비POSIX 포함). `--dry-run`은 보고만(무변경) |

¹ `CLAUDE_SESSION_ID` 환경변수 폴백(있으면 인자 생략). ² 래퍼·세션 프로세스 pid를 호출자가 전달할 때만 유효 — 미전달 시 TTL만 의존(정직한 기본). ³ 미지정 시 자기 claim 없음 전제 전수 탐색(claim 전 사전 확인 용도).

| 종료코드 | 의미 |
|---|---|
| 0 | 정상 — claim 성공(타 claim 없음)·release 완료(멱등 포함)·check 간섭 없음·status stale 0건·prune 완료(--dry-run 포함 — 보고는 확인 의무가 아니다, JSON 기록으로 남는다) |
| 1 | attention — 확인 의무 플래그 1건 이상. **claim 서브커맨드의 경우 기록은 수행된 상태다**(`set -e` 셸에서 exit 1로 중단돼도 claim 파일은 이미 존재한다 — 재실행은 heartbeat 멱등). **jev의 exit 1(폴백=진행)과 정반대** — verify_pin·worktree_gate와 동일 어휘. 확인 없이 진행하면 계약 위반 |
| 2 | config·env·git 오류 — 즉시 종료, stderr `FAIL tree gate: <사유>`, stdout 없음. 비저장소 cwd·bare 저장소·common-dir 쓰기 불가·무효 session-id·release 레코드 불일치 제거 거부. **저장(--save) 실패만 예외**: 결과 stdout JSON(`saved_to: null`) 출력 후 exit 2 |
| 3 | 미사용 — 판단 계층(jev)이 없어 상향(escalation) 경로 자체가 없다(번호 재용 않음) |

| 플래그 | 발행 조건 | 확인 절차 |
|---|---|---|
| `foreign_claim_present` | claim·check에서 같은 트리의 살아있는 타 세션 claim 탐색(파손 claim도 보수 alive 취급 대상) | 보고된 상대 session_id·scope·alive 근거 확인 → 읽기전용 전환 또는 신규 worktree 스폰 — 판정 권한은 메인 |
| `stale_claims_present` | status에서 stale claim 잔존 | `prune --dry-run` 열람 후 `prune`(죽은 것만 지운다 — alive 불가침) |

**명명·레지스트리** — 파일명 `<tree-hash16>-<session-sanitized>.json`(tree-hash = sha256(작업 트리 절대경로 resolved) 앞 16자, session sanitize는 `[^A-Za-z0-9._-]`→`_`). session-id 검증 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` — **검증 상한과 sanitize 절단 상한을 64자로 통일**해 검증 통과 id의 파일명 충돌·타 세션 파일 오제거 경로를 원천 차단했다. 모든 경로 파생은 `git rev-parse --git-common-dir` 기준 — worktree 내부에서 실행해도 본체 .git 기준 레지스트리를 본다. `git worktree prune`·`verify_pin --fresh-checkout`의 `remove --force`도 이 디렉터리를 건드리지 않는다(worktree admin 메타데이터 아님).

```json
{"version": 1, "gate": "tree-gate", "session_id": "<호출자 id>",
 "tree": "<작업 트리 절대경로>", "tree_hash": "<sha256 앞 16자>",
 "scope": "<선택 텍스트|null>", "hostname": "<socket.gethostname()>",
 "pid": "<전달 시 정수, 아니면 null>",
 "claimed_utc": "<최초 claim 시각 ISO8601 UTC — 고정>",
 "updated_utc": "<마지막 갱신 시각 — TTL 판정 기준>"}
```

응답 JSON — 모든 서브커맨드의 정상 출력(exit 0·1)은 단일 JSON 객체다(exit 2 = stdout 없음):

```json
{"ok": true, "gate": "tree-gate", "subcommand": "check", "tree": "<abs>",
 "session_id": "<id|null>", "flags": ["foreign_claim_present"],
 "foreign_claims": [{"session_id": "...", "scope": "...", "claimed_utc": "...",
                     "updated_utc": "...", "alive_reason": "pid|ttl",
                     "pid_check": "alive|dead|unsupported"}],
 "stale_claims": [], "corrupt": [], "saved_to": null}
```

`ok` = **게이트 절차 수행 성공** — **exit 1도 `ok: true`다**(경고는 flags·세부 배열로 전달 — 수행 성공과 경고 상태의 분리). 서브커맨드별 채움: claim·check → `foreign_claims` / status → `stale_claims`·`corrupt`(전체 보고는 `claims`) / prune → `stale_claims`(제거 대상 보고) / release → 최소 필드 + `already_released`(멱등 시 true). alive = (같은 hostname ∧ pid 생존) ∨ **updated_utc가 TTL 이내** — TTL 판정 기준은 updated_utc다(heartbeat가 갱신하므로 활성 장기 세션은 TTL을 계속 리셋한다. claimed_utc는 최초 기록 고정·보고용). pid 생존은 `os.kill(pid, 0)`(ProcessLookupError=사망·PermissionError=생존) — 비POSIX·호스트 상이·pid 미전달은 `pid_check: "unsupported"` 투명 표기 후 TTL만 의존한다. 파손 claim 파일은 `corrupt`로 보고하고 판정에서는 alive 보수 취급(판독 불가 = 판단 보류 — prune 대상도 아니다). **알려진 한계**: pid 재사용·컨테이너 pid-namespace에서 같은 pid가 다른 프로세스를 가리켜 alive 오판 가능(보수 방향 수용 — 오판 비용은 확인 1회), **이 게이트의 보장은 참여 세션이 모두 claim했을 때만 성립한다**(계약 밖 기록자는 감지 대상 아님).

**폴백** — 비저장소·bare·common-dir 쓰기 불가 = exit 2 = "이 게이트 없이 기존 프로세스 진행". **데이터 유출 면** — scope·session_id에 시크릿·API 키·민감 경로 기재 금지(레코드가 .git에 평문 남는다). 외부 전송은 없다(로컬 파일만). **SessionStart 훅**(`.claude/hooks/tree_claim_hook.py` + settings 엔트리, timeout 5초)은 이 저장소의 선택 어댑터다 — stdin JSON의 session_id로 `check`를 자동 수행, foreign claim 존재 시 additionalContext 경고(상대 session_id·scope·alive 근거 + "판정 권한은 메인" 안내). 훅은 항상 exit 0(세션 시작 차단 없음)이며 게이트 부재·비저장소·오류 시 무작동·무출력. jev·TYPESAFE_API_KEY 무의존(결정론). 게이트 분기 전수는 임시 git 저장소 fixture로 `python3 scripts/test_tree_gate.py`(T1~T20 — 훅 케이스 포함)에서 결정적으로 검증한다. 사용 시점·보장 성립 요건·state.json `tree_claim` 필드 계약은 references/special-gates.md의 트리 소유 게이트 절을 따른다.

**격리 가드(r28) — PreToolUse(Bash) 재점검·커밋 오염 방어**: r27 SessionStart 경고가 1회성이던 구멍을 메는 계층으로, 같은 훅 파일의 `prebash` 서브커맨드가 이 저장소의 국소 선택 어댑터로 동작한다(미러 환경 미작동 — settings 엔트리도 저장소 국소). r28에서 SessionStart(start) 경고는 기존 문구 보존 하에 말미에 격리 안내 1줄(`python3 scripts/worktree_gate.py create --task <task-id>` — r24, 호출 주체는 메인 세션 단일)이 추가됐다. 동작은 3단계다. ① 레벨 1 트리거 — 명령 문자열을 셸 제어 연산자로 분할(quote 상태 추적 — 인용 내부 `&&`는 위조 세그먼트로 취급하지 않는다, `$()`·백틱 치환·히어독 본문(`<<`·`<<-` 종결자 라인까지)·괄호 그룹은 불투명·제외)해 git 쓰기 서브커맨드 감지: `add` `commit` `rm` `mv` `checkout` `switch` `restore` `stash` `reset` `rebase` `merge` `cherry-pick` `revert` `clean` `push` `pull` `tag` `apply` `am` `worktree` `branch` `submodule` `sparse-checkout`(branch·tag 포함 보수). 미감지면 무간섭·캐시 미생성. ② 재점검 — check를 캐시와 함께 재실행: 캐시는 `<TMPDIR>/effort-router-tree-gate-hook/<session-sanitized>.json`(TTL 60초 — `TREE_GATE_HOOK_CACHE_TTL_S`로 폴백, 무효값은 기본 60), TTL 내 check 스킵·returncode 0·1은 모두 유효 판정으로 기록(foreign=false도 캐시 — 60초 윈도 내 재실행 없음), 2·오류·timeout·파싱 실패는 무작동 bypass. 기준선(직전 캐시) 대비 신규 foreign claim이 처음 등장하면 additionalContext 경고(신규 분만 — SessionStart 중복 없음), corrupt 신규 등장도 1회 통보한다. ③ deny — foreign alive claim 존재(foreign_claims 배열 비빈 — corrupt-only는 deny 불발행) ∧ shlex 성공 세그먼트에서 git 명령 위치 ∧ 전체 스테이징일 때만:

| 조건 | deny | 허용 |
|---|---|---|
| `add` | `-A`·`--all`·`-u`·`--update`(묶음 `-Av` 분해 포함) ∧ pathspec 없음 / pathspec 토큰 중 `.`·`./` 존재 | `git add <경로>`·`git add -A src/`·`git add ./src` — 부분 스테이징 |
| `commit` | `-a`·`--all`(묶음 `-am` 분해 포함) ∧ 커밋 대상 pathspec 없음(`-m`·`-F`·`-C`·`-c`는 값 1개 스킵) | `git commit -m "x"`·`git commit -am "x" -- <경로>` |

deny 출력은 단일 JSON 객체(`permissionDecision: "deny"`)며 사유에 pathspec 안내(`git add <경로>… / git commit -- <경로>…`)·격리 명령 원문·유령 탈출 안내("상대 claim이 유령(세션 종료)으로 보이면 tree_gate.py status 확인 후 레지스트리 파일 수동 삭제 — prune은 alive 불가침")를 담고, 신규 침입자·corrupt와 동시 성립 시 해당 줄을 사유 말미에 병합한다(경고를 별도 emit하지 않는다 — JSON 객체 1개 원칙). dry-run(`--dry-run`·add `-n`)은 실행 안 되는 명령으로 deny 제외하며, commit 값 결합 문자(`-ma`의 `a`)는 플래그로 오인하지 않고 `git -C../x`·`--git-dir=…` 결합형 귀속 불확실 세그먼트도 deny 대상에서 제외한다(재점검 트리거는 유효). **단독 세션(claim 부재)의 `git add -A`는 허용** — 오탐 0. 긴급 회수는 env `TREE_GATE_HOOKS=0`(prebash 전체 오프 — 재시작 불요; 경고만 남기는 분리 스위치는 없으며 settings 블록 제거도 경고를 함께 소멸시킨다). **알려진 한계**: 파일 수준 소유권 판정·index.lock 재시도 범위 밖, xargs·find -exec 뒤 git·스크립트 내부 git·별칭·`$()`/백틱 치환 내부 git·괄호 그룹 내부 git·`-C` 등 트리 귀속 불확실 세그먼트(deny 한정 — 재점검 트리거는 유효)·비Bash 쓰기 도구(Edit·Write — 감지 창은 SessionStart 1회 잔존)·SessionStart 통보~첫 캐시 기록 사이 침입자의 기준선 합류(경고 영구 누락 — deny는 유지)는 미감지이며, 하니스 밖(직접 터미널) git은 무관하다. 훅 케이스 전수는 `python3 scripts/test_tree_claim_hook.py`(T19~T35)에서 검증한다 — 저장소 국소 케이스는 `.claude/hooks` 부재 환경(미러)에서 skipTest로 자동 제외된다.

#### 경로 claim (r60)

트리 claim(r27)은 tree_hash 키라 **서로 다른 워크트리의 같은 경로 쓰기가 보이지 않는다**(r28 한계 '파일 수준 소유권'). 경로 claim은 저장소 전역 레지스트리 `$(git rev-parse --git-common-dir)/effort-router-path-claims/`에 (owner, tree, paths)를 기록해 워크트리를 가로질러 비교한다. 근거: 2026-09 타 기록자 변경 revert 사건(AGENTS.md 원장) + Hermit Gate 설계 적대검토(P1).

```bash
# 배정 — 메인이 위임 전에 task별로(경로는 트리 루트 기준, glob 금지, . = 전체)
python3 scripts/tree_gate.py path-claim --owner <task-id> --tree <워크트리> --paths scripts/foo.py docs/foo/ [--scope <텍스트>]

# 대조 — 커밋 전(스테이징) 또는 임의 경로
python3 scripts/tree_gate.py path-check --staged
python3 scripts/tree_gate.py path-check --paths README.md

# 해제 — 완료·취소 시(worktree_gate done 직전). --paths면 일부만
python3 scripts/tree_gate.py path-release --owner <task-id> --tree <워크트리>

# 보고 / stale만 제거(alive·corrupt 불가침)
python3 scripts/tree_gate.py path-status [--prune]
```

| 서브커맨드 | 동작 |
|---|---|
| `path-claim` | 전역 lock 안에서 추가분만 겹침 확인 → 겹침 0이면 기존 배정과 병합 기록(재호출 = heartbeat). alive 타 claim과 겹치면 **아무것도 기록하지 않는다**(all-or-nothing, `granted:false`). stale 타 claim과의 겹침은 막지 않고 `stale_overlaps`로 보고 |
| `path-release` | owner 대조 후 제거(불일치·파손 거부 exit 2). 부재 시 멱등 `already_released` |
| `path-check` | 파손 레코드는 `corrupt`로 보고만 하고 플래그로 올리지 않는다(무관한 파손 파일이 모든 커밋을 막지 않게). `--staged`(`git diff --cached --name-status -M -z` — 이동·복사는 이전·새 경로 모두, 훅에서는 상속된 `GIT_INDEX_FILE`로 `commit -a` 임시 index도 대조) 또는 `--paths`. 이 트리 claim 범위 밖 = `out_of_scope_paths`(이 트리에 경로 claim이 있을 때만), 다른 트리 alive claim과 겹침 = `foreign_path_conflict`. 읽기 전용 |
| `path-status` | 전체 보고, stale 잔존 시 `stale_claims_present`. `--prune`은 lock 안에서 stale만 제거 |

| 종료코드 | 의미 |
|---|---|
| 0 | 배정·해제 성공, 대조 위반 없음(경로 claim 0건인 단독 사용 포함) |
| 1 | attention — `path_claim_denied`·`out_of_scope_paths`·`foreign_path_conflict`·`path_registry_corrupt`(path-claim·path-status만)·`stale_claims_present`. `ok:true`(절차 성공과 경고 분리 — r27 어휘) |
| 2 | 무효 경로(빈 값·glob·트리 밖·`.git` 내부)·owner 부재·자기 레코드 파손·lock 10초 초과·git 오류 — stderr `FAIL tree gate: <사유>`, stdout 없음 |

**겹침 규칙** — 경로는 POSIX normpath로 정규화하고 원래 대소문자로 저장한다. 비교는 casefold다(`/mnt/d` 등 대소문자 무시 FS의 `SKILL.md`/`skill.md` 우회 차단 — 구분 FS에서는 보수 오탐을 수용). 같은 경로·상위·하위면 겹침이고, `src`와 `src2`처럼 접두 문자열만 같은 형제는 겹침이 아니다. 절대경로는 트리 기준 상대경로로 바꾼다(트리 밖이면 exit 2). `--tree`는 같은 저장소(common-dir 일치)의 작업 트리여야 하며 git toplevel로 정규화하고, 트리 식별은 casefold 경로 해시다(표기만 다른 같은 트리가 타 트리로 오인되어 자기 커밋이 막히는 경로 차단 — T32). alive/stale 판정은 트리 claim과 같다(TTL 24시간 — updated_utc 기준, pid 전달 시 pid 생존).

**원자성** — 확인과 기록은 `<레지스트리>/.lock`의 `fcntl.flock`(Windows는 `msvcrt.locking`) 안에서 한 처리다. flock은 프로세스가 죽으면 커널이 풀어주므로 stale lock이 남지 않는다. 동시 요청 배타는 T29(/tmp ext4 — 8프로세스 동시 요청 중 1건만 배정)가 검증하고, WSL drvfs(`/mnt/d`)의 flock 배타는 두 프로세스 수동 프로브로 확인했다(2026-11-18). WSL과 Windows 네이티브 프로세스가 같은 레지스트리를 동시에 쓰는 경우의 lock 호환은 미확인이다.

**opt-in pre-commit 스니펫** — 하니스 무관 차단이 필요하면 `$(git rev-parse --git-common-dir)/hooks/pre-commit`에 둔다(common-dir 훅은 모든 워크트리에 적용). 게이트는 훅을 자동 설치하지 않는다(기존 훅·`core.hooksPath` 보호). exit 1만 차단하고 게이트 오류(exit 2·게이트 부재)는 통과시킨다(T30 검증 — 본문 동일):

```sh
#!/bin/sh
# effort-router r60 경로 claim 대조 — exit 1(범위 밖·타 claim)만 커밋 차단, 2(게이트 오류)는 통과
python3 "<skill-dir>/scripts/tree_gate.py" path-check --staged 1>&2
[ $? -eq 1 ] && { echo "pre-commit: 경로 claim 위반 — 위 JSON의 out_of_scope·conflicts 확인" >&2; exit 1; }
exit 0
```

**알려진 한계** — 보장은 참여 세션이 모두 배정을 거칠 때만 성립한다. `--no-verify`·worktree_gate salvage 커밋(의도적 `--no-verify`)·훅 미설치·다른 기계의 clone(레지스트리가 로컬 `.git`에만 있다)·GitHub 웹 병합은 범위 밖이다. 커밋 단계 대조라 미커밋 편집 자체는 막지 못한다. 경로는 리터럴이라 심링크 경유 별칭은 별개 경로로 본다. 레지스트리 파손 레코드는 경로를 알 수 없어 충돌 판정에서 제외하고 `path_registry_corrupt`로만 알린다(배정 마비 방지 — 자기 레코드 파손은 exit 2). scope·owner에 시크릿을 기재하지 않는다(평문 기록). PR 누적 감사(Hermit Gate P2)는 트리거 단위 데이터(merge 5/137 커밋)가 없어 보류했다. 분기 전수는 `python3 scripts/test_tree_gate.py`의 T21~T32(PathClaimTests)가 검증한다.

### 루프 탈출 게이트 (r29)

`scripts/neverstuck_gate.py`는 반복 실패 루프(같은 무브류의 증상 패치 반복 — 이슈 5개 처리가 10개로 증식)의 **결정론 무장 판정 게이트**다. 시도 이력 JSON을 받아 neverstuck 프로토콜(증상 패치 금지·메커니즘 진단 강제 — 원천 NeverStuck Protocol v1) 진입 의무(armed) 여부를 판정하고, 무장 시 `contract_reminder`(③재구현 프롬프트 주입용 고정 계약 요약)를 노출한다. stdlib만 사용하며 jev·API·git·환경·외부 파일(PROTOCOL.md 포함) 무의존 — **미러 동봉 대상**이다. 서브커맨드 없음·훅 없음(무장은 사건 기반 — 동일 무브류 3회 실패·S7 관측 시점에 호출 주체가 직접 실행한다). 사용 시점·배선·무장 시 행동 계약 전문은 references/special-gates.md의 루프 탈출 게이트 절을 따른다.

```bash
# 무장 판정 — 시도 이력 JSON(파일 경로 또는 - = stdin)
python3 scripts/neverstuck_gate.py --history <이력.json>
python3 scripts/neverstuck_gate.py --history - < <이력.json>

# 판정 JSON 감사 기록(not-armed도 기록 — 과업 폴더 권장)
python3 scripts/neverstuck_gate.py --history <이력.json> --save docs/task-id/<task-id>/
```

입력 스키마 — 최상위 `{"goal"(선택), "preference_domain"(bool 선택), "attempts":[…]}`이며 시도 항목은:

| 필드 | 필수 | 규칙 |
|---|---|---|
| `move_class` | 필수 | 문자열 — 무브류 id(1개 밴으로 덮이는 변경류 단위로 정규화 기재). 누락·비문자열은 exit 2 |
| `outcome` | 필수 | `"worked"` \| `"failed"` — 이형값은 exit 2 |
| `knob`·`value`·`context` | 선택 | 스칼라(str\|int\|float\|bool). **null은 결손(키 부재와 동등 취급)** — 배열·객체 기재는 exit 2. worked 시도에도 기재 의무(미기록 = s7_evaluable:false 미감지) |
| `declared_search` | 선택 | bool — 비bool 리터럴(`1`·`"true"`)은 exit 2, null·부재는 결손(false). true는 의도적 탐색 선언(판정 대상 제외) |
| `preference_domain`(최상위) | 선택 | bool — 취향 도메인 선언(전역 면제). 비bool은 exit 2, **null·부재는 결손(false — 보수 방향)** |
| `note`·`goal` | 선택 | 자유 기록 — 판정 무관(응답에 원본 보존) |

전체 거부 규칙(부분 판정 없음 — exit 2): 위 필수·스칼라·bool 위반 + **NaN/Infinity 리터럴**(parse_constant 거부 — 유한 스칼라만 값이다) + **비UTF-8 바이트** + **심층 중첩 JSON**(RecursionError 랩) + `attempts` 키 부재·비배열. 빈 배열 `[]`는 유효 not-armed다.

판정 규칙 — 순서 고정(§1.4 의사코드):

| 규칙 | 내용 |
|---|---|
| 1단계 면제 | `preference_domain:true` → not-armed(`exemptions` 표기 — 최우선 단락, S7을 평가하지 않는다) |
| effective | `declared_search:true` 시도는 판정 대상 제외(자동 판정은 면제만 가능 — 단죄 불가). `declared_search_skipped` 수 투명 보고 |
| S7 하드신호 | effective 중 knob·value·context **완비 worked**를 knob별 그룹핑 — 같은 그룹에 값·맥락이 모두 상이한 쌍 → 즉시 무장(failed 유무 무관) |
| 값 비교 D1 | 타입 클래스 bool⊥수치(int·float 통합)⊥str⊥기타 — 같은 클래스 안에서만 ==(30 vs 30.0 동일), 클래스가 다르면 항상 상이(True vs 1·30 vs "30" 상이). 값·맥락 비교와 knob 그룹핑 키에 동일 적용 |
| 3회 게이트 | effective를 move_class별 그룹핑 — failed ≥3인 무브류 존재 → 무장(1~2회 미발동 — Never 원칙). S7 동시 성립 시 s7 우선 보고 |
| s7_evaluable | 전역 스코프(D3) — 완비 worked 그룹 ≥1이면 true, 0이면 false(판정 불능 투명 표기 — 미감지 방향). trigger=s7_hard_signal ⇒ true(three_attempt 무장과 독립 — 완비 worked 0이면 false 가능) |

| 종료코드 | 의미 |
|---|---|
| 0 | not-armed — 정상 진행, 추가 시도 허용 |
| 1 | **armed** — neverstuck 프로토콜 진입 의무(`ok:true` ∧ `flags:["armed"]`). **jev의 exit 1(폴백=진행)과 정반대** — verify_pin·worktree_gate·tree_gate와 동일 어휘 |
| 2 | 무효 입력 — 즉시 종료, stderr `FAIL neverstuck gate: <사유>`, stdout 없음. **저장(--save) 실패만 예외**: 결과 stdout JSON(`saved_to: null`) 출력 후 exit 2 |
| 3 | 미사용 — 결정론 게이트, 판단 계층 상향 경로 없음(번호 재용 않음) |

응답 JSON — 정상 출력(exit 0·1)은 단일 JSON 객체다(exit 2 = stdout 없음, --save 실패 제외):

```json
{"ok": true, "gate": "neverstuck-gate", "armed": true,
 "trigger": "s7_hard_signal",
 "goal": "…", "attempts_total": 7, "attempts_considered": 6,
 "declared_search_skipped": 1, "preference_domain": false, "exemptions": [],
 "per_move_class": [{"move_class": "timeout-retune", "failed": 0, "worked": 2},
                    {"move_class": "prompt-rewording", "failed": 4, "worked": 0}],
 "armed_on": {"knob": "timeout",
              "working_values": [{"value": 30, "context": "sess-1"},
                                 {"value": 90, "context": "sess-2"}]},
 "s7_evaluable": true,
 "flags": ["armed"],
 "contract_reminder": "…아래 전문…",
 "attempts": [ …입력 attempts 원본 배열 그대로… ],
 "saved_to": null}
```

`ok` = **판정 절차 수행 성공** — **exit 1도 `ok: true`다**(tree_gate 계약 평행). **attempts 원본 배열은 무장·미무장 무관 항상 포함**된다 — --save 감사 파일이 세션 경계를 넘는 이력 원본이 되며(과업 재개 시 직전 감사·번들에서 이어 조립), 응답 예의 집계도 정합이다(attempts_considered 6 = per_move_class 합 0+2+4+0). not-armed 형태는 `armed:false`·`trigger:null`·`armed_on:null`·`contract_reminder:null`로 무장 전용 필드만 null 명시된다. `working_values`는 상이쌍 산출 근거가 된 완비 worked 전체(중복 제거·입력순), `per_move_class`는 effective 한정 집계(선언 전용 무브류 미표시)다. trigger=three_attempt_gate면 `armed_on.move_classes:[…]`, s7이면 `armed_on.knob`+`working_values`.

contract_reminder 전문 — 무장 시 게이트가 노출하는 고정 문자열(`<armed_on 대상>` 치환, §1.6):

> neverstuck 무장: <armed_on 대상>은 전부 밴한다(근접 변형 포함 — 맥락별 룩업테이블·과거값 평균·보정항·시작시 자동피팅). 다음 시도 전 의무: (1) 과거 각 시도가 정확히 그렇게 작동한 이유를 전부 설명하는 소급 예측 — 못 하면 기각 (2) Stuck Packet 6필드 작성(GOAL/ATTEMPT LOG/OBSERVATIONS/VARIABLES/CONSTRAINTS/ACCESS INVENTORY) (3) 메커니즘 가설 2–3개(값 아님·서명사실 S-a~S-d를 전부 동시 설명하는 모델만) (4) 판별 실험 정확히 1개 + 판정규칙("결과 X⇒H1") 사전 선언. 수렴 계약: C1(모든 상수 출처 명시) ∧ C2(이력 소급 예측) — 둘 다 아니면 기각, 2차 튜닝 패스 금지. 회피값은 [loop-bait — D 실험 게이트] 태그 없이 제출 금지(삭제는 금지, 사용자 재량). 예산: 보고서 2라운드 상한 후 강제 에스컬레이션(계측 → 서드파티 소스 정돈·grep 문자열 제공 → 통제 프로빙 → 인간 질문 초안).

치환 규칙 — three_attempt_gate: `무브류 <무브류 쉼표 열거>` / s7_hard_signal: `knob <K>의 값 <v1>@<c1>·<v2>@<c2>`(상이쌍 전부 열거 — 값 직렬화는 JSON 규칙: str은 따옴표 포함, 수치는 그대로).

**한계** — move_class 문자열 동일성 기반(근접 변형 미감지 — 이력 기록 시 무브류 정규화 기재로 완화, 자동 유사도 판정은 단죄 위험으로 미도입)·S7은 knob·value·context 기재 의존(완비 그룹 0 = `s7_evaluable:false` 투명 표기 — 미감지 방향)·게이트는 무장 '판정'만(밴 준수·소급 예측 품질·실험 1개 규율은 SKILL 계약 텍스트 영역)·무장 후 진입·밴 해제·에스컬레이션 판정 권한은 메인(해제 시 사유+감사 1건). 분기 전수는 `python3 scripts/test_neverstuck_gate.py`(34케이스)에서 결정적으로 검증한다.

### 인테이크 게이트 (r42)

`scripts/intake_gate.py`는 인테이크 계층의 ① 기본 엔진이다 — **선택 계층이 아니라 항상 켬 필수 계층**(모든 코딩 착수 전 발동, references/intake-risk.md). 발화 원문을 재작성하지 않는다(원문 보존 계약) — 6항목(target·task_type·scope·risk·verification·pattern_ref) 신호를 결정적 키워드 판정으로 점검해 병렬 신호 블록(action·모호도·질문 상한)으로 출력한다. stdlib만 사용하며 jev·API 무의존 — 미러 동봉 대상. ② 옵션 엔진은 `jev_judge.py intake`(6항목 Noul fan-out, noul≥0.6=충족)이고 exit 1 = ① 폴백 신호다.

```bash
# 발화 신호 블록 — action 무관 판정(exit 0), hard는 exit 1(질문 1개 의무)
python3 scripts/intake_gate.py "<발화 원문>"
python3 scripts/intake_gate.py - < <발화 원문 파일>          # stdin 입력
python3 scripts/intake_gate.py "<발화>" --context <맥락|파일|->   # 누락 항목 맥락 재검색
python3 scripts/intake_gate.py "<발화>" --task-active --urgent --source auto

# 감사 저장 — 모든 action에서 기록. 저장 실패는 exit 유지 + saved_to:null + stderr 경고
python3 scripts/intake_gate.py "<발화>" --save docs/task-id/<task-id>/intake
```

| 종료코드 | 의미 |
|---|---|
| 0 | 판정 성공(action 무관 — hard 제외·--save 저장 실패 포함) — JSON action 필드 소비 |
| 1 | hard(경질) — 질문 1개 의무(질문 없이 진행 금지) |
| 2 | 무효 입력 전용(빈 발화·인자 위반 — stderr `FAIL intake gate: <사유>`) — 이유가 붙은 bypass |

응답 JSON — 정상 출력은 단일 JSON 객체다(exit 1 포함, exit 2 = stdout 없음):

```json
{"ok": true, "gate": "intake", "mode": "basic", "source": "user",
 "items": {"target": "present|missing|context_satisfied", "task_type": "…",
           "scope": "…", "risk": "…", "verification": "…", "pattern_ref": "…"},
 "missing_count": 3, "ambiguity_score": 0.5,
 "action": "hard|soft|advisory|context_dep|loop_pass", "questions_max": 0,
 "context_dep": false, "task_active": false, "urgent": false,
 "utterance": "<발화 원문 그대로>", "saved_to": null,
 "note": "선택 — context_dep·advisory+누락 시 표기 주석(①② 동일 형식, build_note 단일 소스)"}
```

action 우선순위(§3.5): 0 `--urgent` → advisory 강하 / 1 `--task-active` ∧ 루프 동사 → loop_pass / 2 대명사·직전 참조 → context_dep(누락 항목 맥락 기준 충족 간주·missing_count=0) / 3 target·task_type 누락 → hard / 4 잔여 4항목 누락 ≥3 → soft(질문 min(누락수,3)) / 5 advisory. `ambiguity_score` = missing_count/6(context_dep 예외 — 0.0). **② jev intake는 jev 어휘다**(exit 0 + ok:true / exit 1 = ① 폴백) — ①은 게이트 어휘, ②는 폴백 어휘로 의도된 차이다. 분기 전수는 `cd scripts && python3 -m pytest test_intake_gate.py`(T1~T18)·`python3 -m pytest test_jev_intake.py`(J1~J11)에서 결정적으로 검증한다.

### 스폰 워치독 (r44)

`scripts/spawn_watchdog.py`는 장기·비동기 스폰의 진행 신호(감시 대상 파일 mtime·git HEAD)를 스냅샷해 무진행을 판정하고 보고만 한다 — **자동 정지 없음**(판정·정지·재스폰 권한은 메인·사용자). stdlib만이며 감시 대상에 읽기 외 접근이 없고 `--save` 감사 파일이 유일한 쓰기다.

```bash
# 1회 판정(기본) — 진행 신호는 전부 호출자가 지정한다(하니스별 경로 탐색 미내장)
python3 scripts/spawn_watchdog.py --watch-file <세션 jsonl> --watch-file <상태 파일> --repo . --save docs/task-id/<task-id>/

# 반복 감시 — 사이클마다 판정 JSON 1줄(jsonl 스트림), 무활동 확정 사이클에서 exit 1로 종료
setsid nohup python3 scripts/spawn_watchdog.py --watch --poll-interval-s 60 \
    --watch-file <세션 jsonl> --repo . > /tmp/spawn-watchdog.log 2>&1 &   # tmux 사용 시 remain-on-exit 권고
```

| 플래그 | 기본 | 규칙 |
|---|---|---|
| `--watch-file`(반복 가능) | 없음 | `*.jsonl` 접미 = 세션 jsonl(tool-age 신호원), 그 외 = 일반 파일(file-write 신호원). 파싱하지 않고 mtime만 관찰 |
| `--repo` | 없음 | 진행 신호 = HEAD sha 변화, 신호 시각 = HEAD 커밋의 committer 시각(`git log -1 --format=%cI`) |
| `--threshold-s` | 600 | 무진행 판정 임계(초). 양수 유한 — 위반 exit 2 |
| `--burst-interval-s` / `--burst-count` | 60 / 3 | 버스트 확인 간격·횟수 |
| `--watch` / `--poll-interval-s` / `--max-cycles` / `--lost-exit-cycles` | off / 60 / 0(무한) / 3 | 루프 모드. 신호 전부 소실은 `status:"signals_lost"`·최상위 `lost_cycles` warn 보고로 poll을 지속하다 연속 `--lost-exit-cycles` 도달 시 exit 2(즉시 사멸 아님 — r2 H6) |
| `--save DIR` | 없음 | 감사 저장 `spawn-watchdog-<UTC스탬프>.json`(watch는 사이클별 append jsonl). 저장 실패 = 판정 exit 유지 + `saved_to:null` + stderr 경고 |

판정 상태 기계: last_progress = 전 신호 시각 최댓값, age = max(0, now − ts) 클램프 → `age < threshold`면 `progressing`(exit 0) → 이상이면 버스트(burst_count회 재스냅샷, **변화 = mtime 갱신·HEAD sha 변화·신규 경로 등장 한정 — 신호 소실은 회복 불산입**) → 변화 1건이면 `recovered`(exit 0 — 오탐 0 계약의 기계 보증), 연속 무변화면 `dead_confirmed`(exit 1).

| 종료코드 | 의미 |
|---|---|
| 0 | `progressing`·`recovered` |
| 1 | 무활동 확정 보고(`ok:true ∧ flags:["dead_confirmed"]`) — **dead_confirmed = 무활동 확정이지 사망 확정이 아니다**(정상 종료 — 완료 보고 후 종료 — 포함). 수신 주체는 재스폰 판정 전 상태 파일 phase(done 여부) 대조 + signals 경로·mtime 근거의 마지막 산출 열람이 확인 의무다 |
| 2 | 감시 대상 0개·최초 스냅샷 전량 부재(단발)·비git repo·git 실패·무효 인자·watch 소실 상한 도달 — stderr `FAIL spawn watchdog: <사유>`, stdout 없음(`--save` 실패만 예외 — 판정 exit 유지) |
| 3 | 미사용(상향 경로 없음) |

응답은 단일 JSON 객체(watch는 jsonl 스트림 — `mode:"watch"`·`cycle` 추가): `ok`·`gate:"spawn-watchdog"`·`timestamp_utc`·`config`·`signals{files[{path,kind,mtime_utc,age_s,skipped}]·git{repo,head_sha,head_committer_utc,age_s}|null}`·`last_progress_age_s`·`last_progress_source`·`burst{triggered,checks,changed,signals_lost}` — `signals_lost`는 버스트 재스냅 중 감시 신호 전량 소실 표기(r50 — 단발·watch 공용, 소실은 회복 불산입 유지)·`status`·`flags`·`saved_to`. `dead_confirmed` 응답은 무활동 확정 판정 시각 `confirmed_at`(ISO8601 UTC — 스냅샷 `timestamp_utc`와 독립, dead_confirmed 응답 한정·타 상태엔 부재, r50)을 추가로 지닌다. `stall_input`은 jsonl 신호 ≥1일 때만 첨부(조건부 필드) — `{last_tool_age_s: jsonl 최소 age, last_file_write_age_s: 비jsonl 파일·git 최소 age, last_assistant_text: null, declared_state: null}`(jev stall 스키마 정합, 주장 필드는 null). 부재 신호는 `signals.files`의 확장 엔트리 `{path, reason, mtime_utc}`로 투명 표기한다.

반복 호출 계약(하니스 어댑터): 훅 배선은 기각 — settings 훅은 피감시 세션 자신의 이벤트로 구동돼 피감시가 죽으면 발화 이벤트 자체가 없고, 버스트 1회 판정 최대 소요(`burst_count × burst_interval_s` = 기본 3분)는 훅 timeout(5~12초)에 못 들어간다. 기동은 (a) `--watch`(setsid nohup 관습) 또는 (b) 스폰 프롬프트에 감시 줄 사전 명시 — 둘 중 하나(SKILL §3 계약 원천). **단발 호출 타임아웃 하한 ≥ `burst_count × burst_interval_s + 60s`(기본 인자 기준 ≥240s)** — `timeout 300 python3 scripts/spawn_watchdog.py …`. 이 환경 Bash 도구 기본 120s는 버스트를 못 담는다. 셸 재기동 루프는 `python3 … || break`로 종결 — exit 1은 확인 의무지 재기동 트리거가 아니다.

jev stall 선택 결합(임시파일 경유 — 의존 아님, jev 부재 시 무영향):

```bash
python3 scripts/spawn_watchdog.py --watch-file <…> > /tmp/wd-report.json
python3 -c 'import json; d=json.load(open("/tmp/wd-report.json")); print(json.dumps(d["stall_input"]))' > /tmp/wd-stall.json
python3 scripts/jev_judge.py stall "$(cat /tmp/wd-stall.json)" --save <DIR>
```

한계: 오탐 원천(하니스 heartbeat·무관 쓰기의 신호 오염 — 감시 대상 선정은 호출자 책임, 미탐 방향이 보수 방향)·mtime 정밀도(WSL DrvFs 1~2초 — 제품 기본 600s/60s는 무영향)·판정 권한(보고만 — **종단 주체는 사용자·메인**이며 메인 사망 시 보고 수신→재스폰 판정은 사람이 한다)·감시 대상 소실(watch는 signals_lost warn 후 상한 종료, 단발은 exit 2)·**강제(비자발) 재스폰 경로는 증거번들이 부재한다** — "재구성 비용 0" 전제는 자발적 종료에만 성립. 테스트: `cd scripts && python3 -m pytest test_spawn_watchdog.py -q`(W1~W11·N1T·N2T·C1~C14).

### 프롬프트 캐시 프로브 (r49)

`scripts/cache_probe.py`는 세션 jsonl(**Claude Code 원천 한정** — Codex 하니스의 토큰 관측은 `usage_log.py`(rollout)이 담당한다 — SKILL 캐시 유지 계층 규칙 5)의 assistant usage를 집계해 보고만 한다 — **자동화 없음**(keepalive 전송·compact 실행·/loop 기동 일절 없음, 적용·판단 권한은 메인). stdlib만이며 원본 jsonl에 읽기 외 접근이 없고 `--save` 감사 파일이 유일한 쓰기다.

```bash
python3 scripts/cache_probe.py --jsonl ~/.claude/projects/<slug>/<세션>.jsonl --save docs/task-id/<task-id>/
```

| 플래그 | 기본 | 규칙 |
|---|---|---|
| `--jsonl`(1개 이상) | 없음 | 세션 jsonl 경로. 디렉터리 지정 시 `*.jsonl` 비재귀 수집. 유효 원천 0이면 exit 2 |
| `--save DIR` | 없음 | 감사 저장 `cache-probe-<UTC스탬프>.json`(report 전문 — 프로브의 유일한 쓰기). 저장 실패는 exit 유지 + stderr 경고 |

파싱 계약: `type=='assistant'` ∧ `message.usage` 존재 레코드만 — `message.id` 키 dedup(첫 등장 우선, 재등장은 `dropped_duplicates` 가산. 미제거 시 이중 계상 — 실측 138레코드/35 id), 파손 라인은 `skipped_bad_lines` 가산, 읽기 실패(부호화·권한) 파일은 `skipped_bad_files` 가산 + stderr 경고(부분 실패는 exit 유지). 추출은 숫자 화이트리스트 6필드 한정(텍스트 필드·이 외 키 출력 금지 — usage_log 계약 승계): `input_tokens`·`cache_read_input_tokens`·`cache_creation_input_tokens`·`output_tokens`·`ephemeral_1h_input_tokens`·`ephemeral_5m_input_tokens`(후 2종 원천은 `message.usage.cache_creation.*` — TTL 계급 관측 신호, 부재 시 0). 부분 누락 필드는 0 관측(구버전 스키마 방어).

응답은 stdout JSON 1줄: `ok`·`gate:"cache_probe"`·`files`·`records`·`dropped_duplicates`·`skipped_bad_lines`·`skipped_bad_files`·`missing_files`(부재 경로 — 유효 원천 존재 시에도 항상 보고)·`sums`(6필드)·`hit_ratio`(= cache_read / max(1, input+cache_read+cache_creation) — cache_creation=0 보고 관측으로 분모 왜곡 가능성 동반 표기)·`max_gap_s`(인접 dedup 레코드 timestamp 차 최댓값 — keepalive 필요성 관측 재료, 판정은 메인)·`first_ts`·`last_ts`.

| 종료코드 | 의미 |
|---|---|
| 0 | 보고 성공(records ≥ 1) |
| 1 | 미사용(상향 경로 없음 — 판정 도구가 아니다) |
| 2 | bypass — 원천 부재·usage 0건·전량 파손(읽기 실패 포함). stderr `FAIL cache probe: <사유>`, stdout 없음 |

한계: usage 스키마 하니스 버전 의존(필드 부재는 0 채움, usage 레코드 전량 0건은 exit 2)·TTL 실측 불가(Claude Code 구독 1h·API키 5m은 **원천 관측치 — 본 환경 미실측**, ephemeral 필드 관측이 실측 재료)·hit_ratio 기준선 미관측(GLM 정상 범위 미확정 — 누적 관측 후 판정)·관측 원천 Claude Code 한정(Codex는 usage_log). 테스트: `python3 scripts/test_cache_probe.py`(T1~T9·C1).

### 병렬 요금제 게이트·스폰 훅 (r66)

**CLI** — 절대 경로로 호출한다(Windows `python <skill-dir>\scripts\parallel_gate.py`).

```
python3 <skill-dir>/scripts/parallel_gate.py --platform {claude-code|codex|chatgpt-work|antigravity} \
  [--include {codex|claude-code|antigravity}]... --count N --save docs/task-id/<task-id>/ \
  [--directive=-]   # 발화는 `<<'EOF'` heredoc으로 stdin에 넣는다(아래 참조)
```

- `--save`는 필수다. `docs/task-id/<task-id>/` 형태의 기존 디렉터리이고 `state.json`이 있어야 한다. 아니면 `task_dir_invalid`.
- `--directive=-`는 stdin을 UTF-8로 읽는다. 발화를 셸 인자로 넘기면 `$()`·백틱이 치환될 위험이 있으므로 문서는 따옴표 친 heredoc만 쓴다: `python3 … --directive=- <<'EOF'` 다음 줄에 발화 원문, 그다음 `EOF`.
- `-h`·`--help`·인자 오류는 stderr에 사용법, stdout에 exit 1 JSON(`invalid_args`)을 낸다.

**exit·decision** (판정 권위는 stdout JSON의 `decision`이다)

| exit | decision | 의미 |
|---|---|---|
| 0 | `parallel` | 허용. 동시 수는 `--count` 이하. claude-code면 허가 기록을 쓴다 |
| 1 | `serial` | 직렬. 게이트 오류(`invalid_args`·`internal_error`)도 전부 exit 1이다 |
| 2 | `bypass_glm` | Z.ai 호스트 GLM 세션. exit 2 ∧ `decision=="bypass_glm"`일 때만 유효하다 |

**stdout JSON**(1줄, ASCII): `gate`·`schema`(1)·`decision`·`exit`·`reasons[]`·`platform`·`include[]`·`task_id`·`plans{키:{value,allowed}}`·`requested`·`directive{present,hit,negated,excerpt,sha256}`·`env{claudecode,glm_session,glm_host}`·`config_path`(`~` 표기)·`permit`(null 또는 `{task_id,count,platforms,path}`)·`next`·`checked_utc`·`saved_to`(감사 파일 경로 또는 null).
- 데이터 최소화: 발화 전문은 남기지 않는다. 발췌(±40자)와 sha256만 둔다.
- 감사 파일 `parallel-gate-<UTC>.json`은 `--save` 디렉터리에 쓴다. 저장 실패는 판정을 바꾸지 않고 `saved_to: null`과 stderr 경고만 낸다.

**reasons 어휘**: `config_missing` · `config_invalid` · `config_schema_invalid` · `plan_undeclared` · `plan_not_allowed` · `plan_unknown` · `directive_missing` · `directive_confirm_required` · `directive_unrecognized` · `platform_mismatch` · `task_dir_invalid` · `permit_write_failed` · `invalid_args` · `internal_error` · `no_permit_to_revoke` · `task_dir_missing`(`--revoke` 전용, exit 1).

**설정** `~/.effort-router/plans.json` — 사용자만 작성한다. `{"schema":1,"plans":{"claude":"max-20x","openai":"pro-200","gemini":"ultra-5x"}}`. 64 KiB 이하, `schema`는 정수 1, 중복 키는 거부한다. 값은 NFC → strip → casefold → `[\s_-]+`를 `-`로 축약한 뒤 판정한다(`Pro - 200` → `pro-200`). 허용·차단 목록은 `parallel_gate.py`의 `USER_PLAN_POLICY` 1곳에 있다(메인 기본값).

**지시 판정(fix2, 사용자 결정 3차)**: 긍정은 정규화 발화 전체가 허용 목록과 정확히 일치할 때만이다(NFKC → 비가시 문자 제거 → casefold → 따옴표 통일 → 공백 축약 → 끝 문장부호 제외, 길이 상한 24자). 허용 목록 예: `병렬로 돌려`·`병렬로 해`·`동시에 돌려`·`병렬로 ㄱㄱ`·`병렬 ㄱ`·`병렬로 고고`·`ㅇㅋ 병렬로 ㄱㄱ`·`run these in parallel`·`이 과업 병렬 허용`. 그 밖에 병렬 어휘(병렬·동시·한꺼번·parallel·concurren·simultaneous)가 있으면 `directive_confirm_required`로 직렬이며, 메인이 선택지 1회 확인 후 고른 라벨로 재호출한다. 병렬 어휘가 없으면 `directive_unrecognized`다. 부정 어휘 블랙리스트는 판정 경로에서 제거했다(2회 연속 우회 실패). 지시 유효 범위는 그 과업(task-id)이다.

**허가 기록** `~/.effort-router/permits/<session_id>.json` — claude-code 판정에서만 쓴다. 같은 task_id는 갱신하며 잠금 + 원자적 교체로 쓴다. 유효 조건은 같은 session_id ∧ 과업 `state.json`의 `phase`가 plan·adversary·implement·review·verify 중 하나다(done·cancelled·blocked·부재는 무효).

**스폰 훅** `parallel_spawn_hook.py` — Claude Code `PreToolUse`(`Agent|Task`). stdin: `session_id`·`transcript_path`·`tool_use_id`(없으면 생성)·`tool_name`.
- 실행 중 수 k = 원장 `~/.effort-router/runtime/<session_id>/spawns.jsonl`의 미종료 항목 ∪ `<transcript 확장자 제거>/subagents/agent-*.meta.json`의 `finished`≠true 항목(현재 호출 제외). meta가 없는 원장 항목은 실행 중으로 센다. transcript에 해당 id의 error tool_result(is_error)가 있으면 기록 시점과 무관하게 즉시 종료로 본다(대기 없음). 종료된 원장 항목은 매 호출 정리한다.
- 처리 순서(fix2): ① 잠금 안에서 원장 읽기 → ② 잠금 밖에서 meta·transcript 스캔(호출당 1회, 정규 파일만·O_NONBLOCK, FIFO·심볼릭 링크는 판별 불가로 실행 중 처리) → ③ 잠금 안에서 재읽기·판정·기록. 잠금 대기 상한 3초는 ①③에만 걸린다.
- 허가 만료: `expires_epoch`가 지났거나 now + 6시간(PERMIT_TTL_S)을 넘으면 무효다.
- 허용: k=0이면 허용·원장 기록. k≥1이면 유효 허가의 count ≥ k+1일 때만 허용·기록.
- 출력: 허용은 무출력, 거부는 `hookSpecificOutput.permissionDecision=deny` JSON 1줄. exit는 항상 0이다.
- fail-closed 거부: stdin 파싱 실패·session_id 형식 오류·잠금 대기 3초 초과·예외. 사유에 오프 스위치 안내를 넣는다.
- 무작동: env `EFFORT_ROUTER_PARALLEL_HOOK=0`(Claude Code 프로세스 env), Z.ai 호스트 GLM 세션.
- 설정: `"onFailure":"block"`(Claude Code v2.1.295+)이 필수다. 미지원 버전(<2.1.295)은 타임아웃·비정상 종료가 허용으로 빠지는 fail-open이 남는다.

**한계**
- SendMessage로 끝난 에이전트를 재개하는 경우와 셸로 띄운 에이전트 CLI는 훅이 보지 못한다(문서 규칙으로 다룬다).
- 같은 세션에 활성 과업이 둘이면 한 과업의 허가가 다른 과업의 스폰도 덮는다.
- 허가 파일과 원장은 에이전트가 쓸 수 있다(위조 방지가 아니라 감사 흔적이다). 자기 증명 한계는 references/special-gates.md의 병렬 게이트 절을 따른다.
- 훅이 읽는 내부 포맷(meta.json `finished`, transcript 경로 규칙)이 바뀌면 fail-closed로 과차단된다(가정 A11).
