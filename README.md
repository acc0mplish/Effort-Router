<!-- gitreels:start -->
<p align="center">
  <a href="https://gitreels.com/acc0mplish/Effort-Router"><img src="https://gitreels.com/acc0mplish/Effort-Router.webp" alt="acc0mplish/Effort-Router in 15 seconds" width="100%"></a>
  <br>
  <a href="https://gitreels.com"><img src="https://gitreels.com/badge.svg" alt="Made with GitReels" height="24"></a>
</p>
<!-- gitreels:end -->

# effort-router

작업의 규모·위험도를 티어(S/M/L/XL)로 판정하고 단계별 모델·에포트를 배정하는 Codex · ChatGPT · Claude Code · Gemini(Google Antigravity) Skill. Codex는 일반 작업에 GPT-6-Luna max·계획 및 고난도 추론에 GPT-6.2-Sol high(서브에이전트 역할은 Sol medium)를 사용하고, Gemini / Antigravity는 메인 Argon Medium · 루틴 구현 Hydrogen High · 임계경로 코어 및 간이 리뷰 Argon High · 계획 및 심층 검토 Carbon High 4조합을 사용한다.

```text
Decision(티어 판정) → Requirement → Acceptance → Task → Evidence → Learning
```

## 실행 계층 하네스

`scripts/run_harness.py`는 모델 호출 없는 로컬 CLI다. 신규 작업은 `--policy router`로 로컬 판정하고 기존 세션에 위임하려면 `--policy legacy`를 지정한다.

문서 S 작업 30회 측정에서 시작 및 시작·종료 합계 p95는 마운트된 저장소에서 195ms와 507ms, 리눅스 로컬에서 146ms와 388ms였다. 실제 프로젝트 테스트 시간은 별도다. 측정 원본은 저장소의 `docs/reports/supervised-{source,native}.json`에 있다.

```bash
python3 scripts/run_harness.py start <task-id> "<요청>" --allow <경로> --policy router
python3 scripts/run_harness.py finish <task-id> [--run-tests]
python3 scripts/run_harness.py stats
```

시작은 티어·위험·허용 경로를 기록하고, 종료는 변경 지문과 요구별 증거를 대조한다. 호출 관측이 없는 외부 모델·에이전트 수와 비용은 `unknown`이다. 새 설치·업그레이드는 배포 매니페스트에 포함된 `references/`와 `scripts/{harness,router,learning}/` 패키지를 함께 복사한 뒤 설치 검증기를 실행한다. CLI 계약은 [실행 계층 계획](docs/plans/execution-layers.md), 동작 상세는 [SKILL 참조 색인](SKILL.md)을 본다.

## 터미널 감독 상태줄

전역 배포 후 설치본에서 먼저 변경 대상을 확인한다. `--apply`는 기존 파일을 `~/.effort-router-backups/statusline-*/`에 백업한다. 한 클라이언트만 설치하려면 `--host pi`처럼 지정한다. 설정 변경은 새 세션에서 적용한다.

```bash
s="$HOME/.codex/skills/effort-router/scripts"
python3 "$s/install_statusline.py"
python3 "$s/install_statusline.py" --apply
python3 "$s/statusline.py" codex --width 44 --used 8
```

Pi·OMP는 확장에서 1초마다, Claude Code는 기존 명령 뒤에서 `refreshInterval`에 따라 갱신한다(기본 1초). Codex CLI는 MCP 상태줄 제공자를 사용하며, 선택한 상태줄 항목을 Worker 집계 아래에 설정 순서대로 표시한다. Agy는 기본 상태줄과 함께 표시한다. 유휴 중에도 갱신하려면 POSIX에서 `er-agy`로 시작한다(`agy`, `tmux` 필요). 별도 터미널에서는 `python3 "$s/statusline.py" agy --watch`로 확인할 수 있다.

```text
Worker 2  |  과업 12  실패 1  작업 3  검수 2  대기 1  완료 5
Worker 2 과업12 실1 작3 검2 대1 완5
```

한글 폭과 기존 표시 칸을 빼고 남은 폭에 맞춘다. 터미널 폭을 알 수 없으면 80칸을 가정하며 `BO_WIDTH`로 지정할 수 있다. `Worker`는 현재 실행 중인 감독 대상 작업자 수다. 과업 총계는 취소를 포함하고 취소는 1건 이상일 때만 표시한다. 미완료는 실패·작업·검수·대기의 합이다. 집계 원본이 손상되면 `Worker --`, 기한이 지나면 `Worker -- 지연`으로 표시한다.

- 같은 세션에서 함께 집계할 작업은 시작 전 `BO_BATCH`를 동일하게 설정한다. 여러 클라이언트가 같은 집계를 봐야 할 때는 시작 전 `BO_SESSION`도 동일하게 지정한다. 지정하지 않으면 로컬 실행기는 세션별로 마지막에 시작한 한 과업을 표시한다. 실행 시도와 감시자는 총계에 넣지 않는다.
- 외부 집계가 있으면 `BO_STATUS_FILE`, 프로젝트의 `.brain-off/sessions/<세션 ID>.json` 또는 `.brain-off/status.json`을 읽는다. 세션 디렉터리가 있으면 해당 세션 파일만 사용한다. 예시는 `{"active_workers":2,"total":12,"failed":1,"working":3,"reviewing":2,"waiting":1,"completed":5,"cancelled":0}`이다. 작성자는 64 KiB 이하의 JSON을 원자적으로 교체한다. `active_workers`가 없으면 `Worker --`로 표시한다. 선택 필드 `as_of`, `valid_until`은 Unix 초다.
- PC 부하는 작업 수나 병렬 상한이 없어도 표시한다. 유효한 §13 호스트 표본을 우선 사용한다. 외부 집계의 `metrics`에는 `scope="host"`, Unix 초 단위의 `sampled_at`과 `expires_at`, `cpu_percent`, `mem_percent`를 넣는다. `running_agents`와 `effective_limit`이 모두 있을 때만 병렬 수를 덧붙인다.

### PC 전체 CPU·메모리

상태줄을 사용하는 동안 `host_metrics.py`가 약 2초 간격으로 새 표본을 발행한다. 같은 사용자와 실행 환경의 터미널은 `~/.cache/effort-router/load/`의 표본 하나를 공유한다. 마지막 요청에서 15초가 지나면 수집기가 종료되고 다음 요청에 다시 시작한다. 첫 측정 전이나 유효 기간 7초를 넘긴 경우 `CPU --  MEM --`으로 표시한다. `BO_HOST_METRICS=0`은 자동 수집만 끈다. 이 표시는 병렬 실행을 승인하지 않는다.

| 환경 | CPU와 메모리 측정 방법 |
|---|---|
| Windows | `GetSystemTimes`의 전체·유휴 시간 차이와 `GlobalMemoryStatusEx`의 전체·가용 물리 메모리를 사용한다. 프로세서 그룹이 여러 개면 CPU는 PDH의 `Processor Information(_Total)`에서 구한다. |
| WSL | Windows 연동으로 PowerShell 프로세스 하나를 재사용해 같은 Windows API를 호출한다. 연동이 꺼졌거나 Windows 표본이 없으면 호스트 수치는 미확인으로 남긴다. |
| macOS | Mach의 CPU tick 차이를 사용하고 물리 메모리에서 free·inactive 페이지를 뺀 비율을 표시한다. 메모리 압력 지표나 활동 모니터의 사용 메모리와 다를 수 있다. |
| Linux | `/proc/stat`과 `/proc/meminfo`의 `MemAvailable`을 사용한다. |

```text
Worker 2  |  과업 12  실패 1  작업 3  검수 2  대기 1  완료 5  |  CPU 76%  MEM 68%
```

## 대시보드

터미널 없이 브라우저에서 과업 상태를 본다.

```bash
python3 scripts/dashboard_server.py   # → http://localhost:5777
```

![대시보드](docs/assets/dashboard.png)

3뷰(과업 목록 · 실행 현황 · 과업 상세) — [상세 계약](#html-대시보드-r37)

워크스페이스 전 프로젝트 전환(r41)은 표준 기동 커맨드를 쓴다:

```bash
setsid nohup python3 scripts/dashboard_server.py --workspace /mnt/d/DEV/acc0mplish > ~/.cache/effort-router-dashboard.log 2>&1 &   # → http://localhost:5777
```

인자 없이 기동하면 home 단일 프로젝트만 표시한다. API는 `GET /api/projects` ·
`GET /api/tasks?project=<id>` · `GET /api/bundle/<project>/<folder>`(기존
`/api/tasks` · `/api/bundle/<folder>`도 유지). 보안 가드: Host가
`127.0.0.1:<포트>`·`localhost:<포트>`가 아니면 404이고, `/api/*`는 교차 사이트
fetch(Sec-Fetch-Site)를 차단한다. 성능 한계: ops-admin(103과업) 스캔은 drvfs에서
약 2.7초 — 실측 중앙값(기준선 3.1초 대비 개선).

세션 시작 시 자동 기동(r47)은 멱등 래퍼를 쓴다 — [상세 계약](#html-대시보드-r37):

```bash
python3 scripts/dashboard_autostart.py --workspace /mnt/d/DEV/acc0mplish   # 이미 떠 있으면 skip
```

## 왜 필요한가

- 단일 모델·단일 에포트로 모든 과업을 처리하면 단순 수정에 과투자, 대형 변경에 과소검증이 된다
- 자기 산출물 검토는 검토가 아니다 — 검토는 역할과 산출물이 분리된 별도 에이전트가 해야 한다
- 서브에이전트 호출은 무상태다 — 단계 사이를 잇는 상태 계약(state.json·증거번들)이 없으면 인계가 산문 재구성에 의존해 무너진다

## 변경 이력

최근 주요 변경은 아래와 같다. 전체 기록은 [CHANGELOG.md](CHANGELOG.md)에서 확인할 수 있다.

- **r68** (2026-12-14) — Pi·OMP·Claude Code·Codex CLI·Agy에 작업 묶음별 [감독 상태줄](#터미널-감독-상태줄)을 추가했다.
- **r67** (2026-12-14) — 로컬 라우팅과 증거 검증을 기본으로 적용하고 일반 과업의 별도 최종 리뷰를 XL로 한정했다. 관리 런처로 실행한 작업자는 10분마다 자동 보고하며 대시보드에서 진행 상황과 미처리 경보를 확인할 수 있다.
- **r66** (2026-12-13) — 병렬 요금제 게이트: `scripts/parallel_gate.py`(요금제 선언 `~/.effort-router/plans.json` ∧ 명시 병렬 지시 ∧ 허가 기록 → 병렬, 그 외 직렬) + Claude Code 스폰 훅 `parallel_spawn_hook.py`(PreToolUse `Agent|Task` — 허가 없는 동시 2번째 스폰 거부, fail-closed)
- **r60** (2026-11-18) — 경로 claim: `tree_gate.py path-claim|path-release|path-check|path-status` — 병렬 워크트리의 같은 경로 동시 쓰기를 배정 단계(전역 lock·상하위 겹침 거부)와 커밋 단계(`--staged`·opt-in pre-commit)에서 차단, 공용 문서는 메인 단일 writer
- **r59** (2026-11-18) — Codex · ChatGPT 계획·검토·간이리뷰 모델 `gpt-6.2-sol`(`GPT-6.2-Sol` / `Sol 6.2`) 업그레이드: `gpt-6.1-sol / high` → `gpt-6.2-sol / high`(`plan-*`·`review-pr-xhigh`·`security-audit`), `gpt-6.1-sol / low` → `gpt-6.2-sol / low`(`review-pr-high`) 일괄 전환
- **r58** (2026-11-18) — Gemini / Antigravity 정식 어댑터·전역 검증 편입: 5케이스 13조합 확장(`gemini-4-argon-medium` [`inherit`] · `gemini-4-hydrogen-high` [`pro`] · `gemini-4-argon-high` [`pro`] · `gemini-4-carbon-high` [`pro`]) · 커스텀 서브에이전트 `platforms/gemini-agents/*.md` 11종(`inheritCustomizations: false`·읽기 전용 4종 쓰기 도구 제외) · 상시 규칙 `platforms/gemini-rules/effort-router.md`(`trigger: always_on`) · 어댑터 `platforms/gemini.md` · 전역 설치 검증 `scripts/verify_gemini_install.py`·`scripts/test_gemini_routing.py` · 배포 매니페스트 72→87(`mirror_synced` 174)

## 구조

| 경로 | 내용 |
|------|------|
| `SKILL.md` | 3~5천자 진입점 — 핵심 제약, 참조 선택표, 완료 계약 |
| `references/` | 티어·인테이크, 특수 게이트, 모델/인계, 환경별 출력 상세. SKILL은 필요한 참조만 연다. |
| `AGENTS.md` | 저장소 작업의 모델·에포트 정책과 역할 템플릿 오류 예방 규칙 |
| `agents/` | Claude Code 역할 정의 11종(역할 10 + 온디맨드 `ops-supervisor`) |
| `platforms/` | Codex·ChatGPT·Gemini(Antigravity) 실행 어댑터와 기타 하니스 파생 문서 |
| `scripts/` | 전역 Codex·Gemini(Antigravity) 역할 라우팅·설치 검증 스크립트(verify_global_install.py·verify_gemini_install.py·test_gemini_routing.py 등) + jev 판단 계층 CLI(jev_judge.py·jev_modes.py — CLI 13종: tier·prune·escalation·memory-gate·stall·done·dup·loop·verify-run·watch·route·guard·intake) + 인테이크 게이트 CLI(intake_gate.py — 항상 켬 필수 계층) + Stagehand 게이트 CLI(stagehand_gate.py 3종) + 검증 핀 게이트 CLI(verify_pin.py + 실행 엔진 verify_exec.py) + 워크트리 수명주기 게이트 CLI(worktree_gate.py 4종: create·done·list·sweep — 디스크 보고·부산물 회수 포함) + 트리 소유 게이트 CLI(tree_gate.py 9종: claim·release·check·status·prune + r60 경로 claim path-claim·path-release·path-check·path-status) + 루프 탈출 게이트 CLI(neverstuck_gate.py — 결정론 무장 판정: 무브류 3회 게이트·S7 하드 시그널·선언탐색·취향 면제) + 스폰 워치독 CLI(spawn_watchdog.py — 무진행 10분→버스트 3회→사망 확정 보고) + 프롬프트 캐시 프로브 CLI(cache_probe.py — 세션 jsonl 캐시 히트 관측: usage 숫자 화이트리스트 6필드·message.id 중복 제거·exit 0/2) |
| `scripts/run_harness.py` | 로컬 실행·증거 CLI. `--policy router` 기본, `--policy legacy` 호환 모드. 하위 `harness/`, `router/`, `learning/` 패키지 포함 |
| `TESTS.md` | 검증 프로토콜·측정 결과·라운드별 개정 이력·재현 절차(방법론 원장 — r29 하드캡 분할 이후 게이트 과업 절은 TESTS-GATES.md로, r33 분할 이후 과거 라운드 r4~r17 기록은 TESTS-ARCHIVE.md로 이동) |
| `TESTS-ARCHIVE.md` | 과거 라운드(r4~r17) 기록 아카이브(r33 내용 불변 순수 이동) |
| `TESTS-GATES.md` | 게이트 과업별 검증 원장(r22~r28·r29) — 원 요구·계약 요지·RED/GREEN·회귀 증거 표 |
| `CHANGELOG.md` | 라운드별 변경 이력(r1~r58·jev) 전량 |
| `GATES.md` | 게이트 8종·프로브 1종 CLI 전체 참조 — 플래그·종료코드·JSON 스키마·한계 |

## 설치 (Codex + ChatGPT 데스크톱 앱)

### 1. Skill·custom agents 설치 — `deploy_global.py` 공식 경로

전역 설치·재설치는 통합 배포 스크립트 1회 실행이 공식 경로다. 사전 검사(신선도·중복 역할·미러 드리프트) → 스냅샷 → 역할 TOML 배포 → `config.toml`·`AGENTS.md` 결합형 치환 → 미러 2곳 동기 → 게이트 G1–G4 → JSON 리포트가 한 파이프라인으로 진행된다.

```bash
python3 scripts/deploy_global.py --dry-run   # 사전 시뮬레이션 — 라이브·백업 루트 무변경
python3 scripts/deploy_global.py             # 실배포 — 게이트 전부 PASS면 exit 0
```

- 백업 스냅샷은 `~/.effort-router-backups/<ts>-deploy/`에 생성된다(환경변수 `EFFORT_ROUTER_BACKUP_ROOT`로 최상위 루트 변경 가능 — 역할 스캔 루트 내부 경로는 거부된다). 배포 후 Codex를 재시작한다.
- 재실행은 멱등 — `changes_total: 0`이면 repo↔미러↔라이브 3점 드리프트 부재의 대용 지표다.
- 폴백(스크립트 사용 불가 환경 한정): 수동 cp는 다음과 같이 하되, 백업 루트를 `~/.codex/agents` 안에 만들지 않는다 — 역할 스캔 루트 안의 백업 사본은 중복 역할로 오인된다.

```bash
mkdir -p ~/.codex/skills/effort-router
cp -R SKILL.md TESTS.md README.md GATES.md references agents platforms scripts ~/.codex/skills/effort-router/
mkdir -p ~/.codex/skills/effort-router/docs/plans
cp docs/plans/execution-layers.md ~/.codex/skills/effort-router/docs/plans/

mkdir -p ~/.codex/agents
cp platforms/codex-agents/*.toml ~/.codex/agents/
python3 scripts/configure_codex_plan.py --apply
```

### 2. `~/.codex/config.toml` 전역 설정

기존 파일을 통째로 교체하지 말고 다음 값을 병합한다. `model`과 `model_reasoning_effort`는 첫 TOML table보다 위의 root 영역에 둔다.

```toml
model = "gpt-6-luna"
model_reasoning_effort = "max"

[agents]
enabled = true
```

이미 `[agents]`가 있으면 table을 다시 만들지 말고 `enabled = true`만 추가·수정한다. 기존 설치가 `[features]`의 `multi_agent = true`를 쓰며 정상 작동한다면 그대로 유지해도 된다.

`agents.enabled`는 custom role 설정을 활성화할 뿐이다. 스폰 허용 범위는 다음과 같다. 읽기 역할 6종은 `codex_role.py b-prep`·`b-check --expect-digest <snapshot_sha256>`를 거쳐 `spawn_agent(agent_type=<role>)`로 스폰한다(부모 트리 대상만, model·effort 적용은 실측 전 — TESTS.md r64 U1). 쓰기 역할 4종은 등록된 워크트리에서 `codex_role.py exec`로만 실행한다. 상세는 `platforms/codex.md`의 'Subagent execution'을 따른다.

### 3. `~/.codex/AGENTS.md` 전역 발동 규칙

기존 내용을 보존하고 다음 단편을 추가한다.

```markdown
코딩 작업 착수 전 설치된 `effort-router`를 사용한다. 일반 작업은 GPT-6-Luna max, 계획·고난도 추론은 GPT-6.2-Sol high를 사용한다. Terra는 사용하지 않는다. 읽기 역할은 `codex_role.py b-prep`·`b-check`를 거친 `spawn_agent(agent_type=<role>)`로만, 쓰기 역할은 등록된 워크트리의 `codex_role.py exec`로만 실행한다(B의 model·effort 적용은 실측 전 — TESTS.md r64 U1).
`configure_codex_plan.py --apply`는 고정 전역 role 매핑만 적용하고, 변경 후 Codex를 재시작한다. 동일 접근 2회 실패 시 GPT-6.2-Sol high로 검토하고 확정된 구현은 GPT-6-Luna max로 진행한다. 동시 서브에이전트·CLI 2개 이상은 `parallel_gate.py`가 `decision: parallel`(exit 0)을 낼 때만 띄우고, 아니면 하나씩 띄운다.

## 실패 기반 영구 예방 규칙

- 주요 agent guide file은 Codex의 `AGENTS.md`, Claude Code의 `CLAUDE.md`, Cursor의 `.cursorrules`다.
- 관측되거나 재현된 과거 실패 1건을 영구 예방 규칙 1줄로 변환한다.
- 규칙은 실패 트리거와 필수/금지 행동을 포함하고, 다음 작업에서 준수 여부를 판정할 수 있어야 한다.
- 같은 실패의 기존 규칙이 있으면 새 줄을 만들지 말고 기존 규칙을 더 정확하게 고친다.
- 모든 저장소에 적용되는 규칙만 전역 파일에 두고, 프로젝트 고유 규칙은 가장 가까운 프로젝트 guide file에 둔다.
```

### 4. 재로드·검증

ChatGPT 데스크톱 앱의 Codex 화면은 같은 로컬 Skill과 `~/.codex` 설정을 공유한다. ChatGPT Work는 Skill을 사용할 수 있지만 로컬 custom-agent TOML을 전제로 하지 않으므로 앱의 model/reasoning control에서 같은 매핑을 직접 선택한다. 자세한 구분은 `platforms/chat-app.md`.

설치 후 Codex CLI·IDE·ChatGPT 앱을 재시작하고 검사한다.

```bash
python3 ~/.codex/skills/effort-router/scripts/verify_global_install.py
```

`PASS global effort-router installation`이 나와야 로컬 Skill, 전역 모델·effort, subagent 활성화, 전역 발동 규칙, 10개 custom agent가 모두 설치된 상태다. 상세 병합법은 `platforms/codex.md` 참조.

### 5. 병렬 요금제 선언(plans.json)·Claude Code 스폰 훅 (r66)

병렬 스폰은 두 조건이 모두 맞을 때만 허용된다: ① 요금제 선언이 허용 목록에 있음, ② 사용자 지시가 정형 지시(예: `병렬로 ㄱㄱ`)와 정확히 일치하거나, 그 밖의 병렬 발화에 대한 선택지 확인에서 '이 과업 병렬 허용'을 고른 것(부정·그 밖의 병렬 발화는 직렬). 미선언 플랫폼은 차단(직렬)된다. **plans.json은 사용자만 작성한다**(에이전트·메인 세션은 쓰지 않는다).

- 경로: WSL `~/.effort-router/plans.json`, Windows `%USERPROFILE%\.effort-router\plans.json`(WSL에서는 `/mnt/c/Users/<사용자>/.effort-router/plans.json`). 인코딩 UTF-8(BOM 허용).
- 예시:

```json
{ "schema": 1, "plans": { "claude": "max-20x", "openai": "pro-200", "gemini": "ultra-5x" } }
```

- 허용 목록(메인 기본값 — 외부 상품명의 실재 여부는 단정하지 않는다): claude `max`·`max-5x`·`max-20x`·`ultra` / openai `pro-200`·`pro-500`(`business`·`plus` 차단) / gemini `ultra-<N>x`(N≥5, 배수 없는 `ultra` 차단).
- Claude Code 스폰 훅: `~/.claude/settings.json`의 `hooks.PreToolUse` 배열에 기존 항목을 보존하고 병합한다(병합 전 백업, JSON 검증, 세션 재시작).

```json
{"hooks":{"PreToolUse":[{"matcher":"Agent|Task","hooks":[{"type":"command",
  "command":"python3 \"$HOME/.claude/skills/effort-router/scripts/parallel_spawn_hook.py\"","timeout":5,"onFailure":"block"}]}]}}
```

- `"onFailure":"block"`은 필수다(Claude Code v2.1.295+). 없으면 훅의 타임아웃·비정상 종료가 허용으로 빠진다(fail-open). `onFailure`를 지원하지 않는 버전(<2.1.295)에서는 fail-open이 남는 한계가 있다. `timeout` 5초는 원장·transcript 1회 스캔(156MB 실측 약 0.7초)과 잠금 대기 3초 상한을 합친 여유다.
- 오프 스위치: Claude Code 프로세스 env에 `EFFORT_ROUTER_PARALLEL_HOOK=0`을 설정하고 재시작한다(에이전트의 Bash로는 바꿀 수 없다).
- 허가 철회: 사용자가 병렬 해제·중지를 말하면 메인이 즉시 `python3 <skill-dir>/scripts/parallel_gate.py --revoke --save docs/task-id/<task-id>/`를 실행한다. 허가는 발급 후 6시간이 지나면 훅이 무효로 본다.
- Codex·Gemini·ChatGPT는 훅이 없으므로 게이트(`parallel_gate.py`)의 exit 0 판정과 문서 규칙으로만 강제된다.
- Z.ai GLM 백엔드(호스트가 z.ai 또는 *.z.ai)는 훅을 무작동 허용하고 게이트는 exit 2 `bypass_glm`으로 빠진다(우회가 아니라 GLM 심층 상한 규칙 적용).

## 설치 (Gemini / Google Antigravity)

Google Antigravity(`agy` CLI · Antigravity IDE · Antigravity 2.0)는 머신 전역 경로 `~/.gemini/config/`에서 스킬, 상시 규칙(`trigger: always_on`), 커스텀 서브에이전트 11종(`agents/*.md`)을 로드한다.

### 1. 전역 스킬 · 커스텀 서브에이전트(11종) · 상시 발동 규칙 설치

```bash
mkdir -p ~/.gemini/config/skills/effort-router ~/.gemini/config/agents ~/.gemini/config/rules ~/.agents/skills/effort-router
cp -R SKILL.md README.md TESTS*.md CHANGELOG.md GATES.md AGENTS.md agents platforms scripts docs ~/.gemini/config/skills/effort-router/
cp -R SKILL.md README.md TESTS*.md CHANGELOG.md GATES.md AGENTS.md agents platforms scripts docs ~/.agents/skills/effort-router/
cp platforms/gemini-agents/*.md ~/.gemini/config/agents/
cp platforms/gemini-rules/effort-router.md ~/.gemini/config/rules/
```

- 전 11종 서브에이전트는 `inheritCustomizations: false`로 설정되어 서브에이전트의 `effort-router` 재귀 호출을 엔진 레벨에서 차단한다.
- 검토·리뷰·보안감사 4종(`plan-adversary-xhigh`, `review-pr-high`, `review-pr-xhigh`, `security-audit`)은 `edit_file`·`write_file`을 제거한 읽기 전용으로 격리된다.

### 2. `~/.gemini/antigravity-cli/settings.json` 전역 기본 모델 설정

기존 설정(인증·테마·신뢰 워크스페이스 등)을 보존한 채 최상위 `"model"` 키를 **`"gemini-4-argon-medium"`**으로 병합한다:

```json
{
  "model": "gemini-4-argon-medium"
}
```

### 3. Gemini 4조합 역할 배분 및 슬러그 핀 고정

- **메인 기본 세션 · 감시(`ops-supervisor`)**: `gemini-4-argon-medium` (`Gemini 4 Argon (Medium)`, `model: inherit`)
- **루틴·일반 구현(`coder-medium`, `implement-med`)**: `gemini-4-hydrogen-high` (`Gemini 4 Hydrogen (High)`, `model: pro`)
- **XL 임계경로·코어 구현(`implement-xhigh`, `core-xhigh`) · 호환용 간이 리뷰(`review-pr-high`)**: `gemini-4-argon-high` (`Gemini 4 Argon (High)`, `model: pro`)
- **계획·적대검토·심층 리뷰·보안감사(`plan-*`, `review-pr-xhigh`, `security-audit`)**: `gemini-4-carbon-high` (`Gemini 4 Carbon (High)`, `model: pro`)
- Antigravity `agents/*.md` 로더는 `model:` 필드에 `inherit | pro | flash | flash_lite` 4종 티어만 허용하므로, 고위험 판정·2회 실패 진단 등에서 역할별 목표 슬러그(`gemini-4-hydrogen-high` / `gemini-4-argon-high` / `gemini-4-carbon-high`) 물리적 핀 고정이 필요할 때는 `agy -p --model <슬러그>` 또는 `swarm(action="add", model="<슬러그>")`를 사용한다.

### 4. 재로드 · 검증

설치 후 Antigravity / `agy` 세션을 재시작하고 전역 설치 검증 스크립트를 실행한다:

```bash
python3 ~/.gemini/config/skills/effort-router/scripts/verify_gemini_install.py --require-agy
```

`PASS global Gemini effort-router installation` 및 `custom subagents: 11/11 validated`(`agy plugin validate` 스키마 오류 0건)가 출력되어야 정상 설치된 상태다. 상세 계약은 [Gemini adapter](platforms/gemini.md) 참조.

### (선택) jev 판단 계층

`scripts/jev_judge.py`는 비싼 추론 스폰 전 예판을 돕는 선택 계층이다. `TYPESAFE_API_KEY` 환경변수만 읽으며, 셸 프로파일(예: `~/.bashrc`)에 아래 한 줄을 둔다.

```bash
export TYPESAFE_API_KEY='<본인 키>'
```

미설정 시 스킬은 기존 프로세스로 동작한다 — jev는 선택 계층이며, 키 부재 시 jev_judge.py는 exit 1 폴백 신호를 낸다. 사용 규칙(데이터 유출 면·감사 저장·권한 계약)은 references/special-gates.md의 jev 절을 따른다.

`unset TYPESAFE_API_KEY`가 즉시 비활성 스위치다(호출 전 폴백). 키 로테이션 시 셸 프로파일의 모든 export 지점을 함께 갱신한다. 판단 모드는 **CLI 13종** — tier·prune·escalation·memory-gate·stall 기본 5종 + 채택 판정 8종(done·dup·loop·verify-run·watch·route·guard·intake).

**판단 역할 (실험 1200호출로 캘리브레이션됨)** — 판정 1호출 비용(~0.3초·~1.2k 토큰)은 승인·차단하는 행동(심층 스폰·오배치) 비용의 극소수 %:

| 가능 (채택) | 근거 |
|------------|------|
| CLI 기본 5종 — tier·prune·escalation·stall·memory-gate | 각 실험 통과 (references/special-gates.md의 jev 절) |
| CLI 채택 7종 — done(done 조건 충족)·dup(todo 중복/우산)·loop(도구 루프)·verify-run(검증 이행)·watch(PR 코멘트 watch급)·route(스폰 역할 배치)·guard(프롬프트 가드) | 실험 채택 → 모드화 이식(템플릿 바이트 일치·스모크 7/7 판정 일치) |

| 불가 (확정) | 이유 |
|-------------|------|
| 4지+ 다중 선택 | 단일 답 수렴 — 예/아니오 연쇄로 쪼개야 함 (연쇄로 역할 배치는 성공) |
| 간접 관련성 회수 | 직접 연결만 판별 — 넓히면 무관까지 회수 |
| 인용문 내 지시 구분 | 마킹 무력 — "주입 데이터 —" 라벨 뒤 구획 분리로만 해결 |
| 권위 오염 필터 | conf 유지한 채 판단 이동 — 서술 위생(state 위생)이 1차 방어 |
| noul 수치 보간 | 방향 신호 — 임계 통과/실패만, 0.4~0.6은 판단 보류 |

설계 원칙: 질문 쪼개기 · 판별 소재 질문 내장 · 사실 필드(이력·신호)로 주기 · 예외 조건 미리 적기. 상세 원리·한계 표는 [special-gates 참조](references/special-gates.md)의 jev 절.

### 게이트 8종 (선택 계층 + 인테이크)

반복 실패를 막는 결정론 스크립트들. 아래 5종은 전부 선택 계층 — 안 쓰면 기존 프로세스 그대로 동작한다. 유일 예외는 **인테이크(r42)** — 모든 코딩 착수 전 항상 발동하는 필수 계층이다(references/intake-risk.md).

| 게이트 | 뭐 하는 거 | 기본 명령 |
|---|---|---|
| 인테이크 (r42) | 발화 6항목 신호 점검 → 질문 상한 분류(항상 켬 — 원문 보존) | `scripts/intake_gate.py "<발화>"` |
| Stagehand (r21) | 브라우저 자동화 실행 → jev가 통과/재시도 판정 | `scripts/stagehand_gate.py --task-file <json>` |
| 검증 핀 (r23) | 검증에 HEAD를 핀 + 테스트 파일 약화·은닉 탐지 — "옛 검증으로 새 코드 통과" 차단 | `scripts/verify_pin.py --base <앵커> --verify-cmd <테스트명령>` |
| 워크트리 수명주기 (r24+r43) | worktree 완료 시 강제 제거 — 미커밋분은 자동 커밋 보존·디스크 보고·ignored 부산물 무인 회수(디스크 잔여 방지) | `scripts/worktree_gate.py create\|done\|list\|sweep --task <id>` |
| 트리 소유 (r27+r28+r60) | 여러 세션이 같은 저장소에서 작업 중임을 서로 탐지 — 상대 claim 있으면 경고 + `git add -A`류 전체 스테이징 차단. r60: 병렬 워크트리 쓰기 경로 배정·커밋 범위 대조 | `scripts/tree_gate.py claim\|release\|check --session <id>` · `path-claim\|path-check --owner <task-id>` |
| 루프 탈출 (r29) | 같은 수정 3회 실패 → 증상 패치 금지·원인 진단 강제(neverstuck) | `scripts/neverstuck_gate.py --history <이력.json>` |
| 스폰 워치독 (r44) | 장기 스폰 무진행 감시 — 10분 무변화 → 1분 간격 3회 버스트 → 무활동 확정 보고(자동 정지 없음 — 판정·재스폰은 메인) | `scripts/spawn_watchdog.py --watch-file <경로> --repo .` |
| 병렬 요금제 게이트·스폰 훅 (r66) | 동시 서브에이전트 2개 이상은 요금제 선언(plans.json) ∧ 명시 병렬 지시 ∧ 허가 기록일 때만 — Claude Code는 PreToolUse 훅이 허가 없는 2번째 스폰을 거부 | `scripts/parallel_gate.py --platform <하니스> --count N --save docs/task-id/<task-id>/ --directive=- <<'EOF'`(다음 줄 발화 원문 + `EOF`) |

- 종료코드 공통: **0 통과 · 1 확인 의무(무시 금지) · 2 오류**. 예외: `parallel_gate`는 exit 2를 JSON `decision=bypass_glm`일 때만 쓰고, 그 밖의 오류는 전부 exit 1(serial)이다.
- CLI 플래그·JSON 스키마·한계 전문: [GATES.md](GATES.md) · 계약(사용 시점·권한·폴백): SKILL 참조 선택표가 가리키는 references/의 해당 게이트 절

### HTML 대시보드 (r37)

터미널 없이 브라우저에서 과업 상태를 보는 읽기 전용 로컬 대시보드다.
r36의 단일 테이블 UI를 todo-flow(JakeB-5/todo-flow, MIT) 대시보드 원본 충실도로
재구성했다(스타일 국소 재구현 — 코드 이식 없음): 웜 화이트 팔레트 ·
사이드바+탑바+배너 공통 셸 · 해시 라우팅 3뷰.

```bash
python3 scripts/dashboard_server.py            # 기동 → http://127.0.0.1:5777
python3 scripts/dashboard_server.py --port 0   # OS 할당 포트 — stdout READY 라인에서 확인
```

| 라우트 | 응답 |
|---|---|
| `/` | 대시보드 HTML |
| `/api/projects` | 프로젝트 이름 목록 JSON(`{"home", "count", "projects"}`) — r41. `--workspace` 지정 시 워크스페이스 전 프로젝트 |
| `/api/tasks` | 과업 상태 JSON — 쿼리 없음 = home, `?project=<id>` = 해당 프로젝트만(r41) + `excerpt`(원 요구 발췌)·`mtime` 확장 |
| `/api/bundle/<folder>` | 과업 번들 원문 JSON(`{"folder", "markdown"}`) — home 레거시. `/api/bundle/<project>/<folder>`는 2세그먼트 확장(`{"project", "folder", "markdown"}`, r41) |
| `/app.js` · `/style.css` · `/tokens.css` · `/markdown.js` · `/views/*.js` | 정적 자원 (고정 매핑 — 이 외 경로는 전부 404) |

뷰는 해시 라우팅으로 전환한다 — `#/`(과업 목록, 기본)·`#/activity`(실행 현황)·
`#/task/<folder>`(과업 상세 — 목록·현황 행 클릭으로 진입, bundle.md 마크다운
렌더링). 폴링(기본 5초, 사이드바 푸터에서 주기 변경)은 라우트 무관 지속되며
상세 뷰의 문서 DOM은 재구성하지 않는다.

- 읽기 전용: 서버는 state.json·번들을 포함해 어떤 파일도 쓰지 않는다(GET 전용 — state.json writer는 메인 세션 단일). 상호작용(체크박스·아코디언·정렬·필터·검색·클립보드 복사)은 전부 브라우저 로컬 상태다
- 보안: 기본 `127.0.0.1` 바인딩(로컬 전용). 정적 자원은 고정 매핑 테이블뿐이고 `/api/bundle`은 `unquote` 후 `/`·`\`·`..`·NUL 차단 + state.json 보유 폴더 한정이라 트래버설은 구조적으로 불가. 마크다운 렌더러는 textContent 주입 일원화 + http:/https: 스킴 외 링크 강등
- 파손 방어: malformed state.json은 `parse_error`로 격리 표시 — 서버·타 과업 표시 무영향
- 표시 범위: `state.json`을 남기는 전 과업 — S티어(완료 시 최소 기록만 생성, r38 계약)도 포함. S 레코드는 발췌 없음(번들 부재 → 폴백 문구)·claims 칩 `–`·완료 카운트 합산
- 종료: Ctrl+C(SIGINT/SIGTERM → exit 0). 포트 점유 등 config 오류는 stderr 사유 + exit 2
- `--port 0`은 테스트 용도 — `scripts/test_dashboard_server.py`(T1~T25)가 READY 라인 파싱 계약으로 사용한다. `--root`로 탐색 루트 교체 가능(테스트 격리)

#### 자동 기동 (r47)

`scripts/dashboard_autostart.py` — SessionStart 훅용 멱등 래퍼. HTTP 프로브
(`GET /`, 1초)로 이미 기동 중인지 확인하고, 미기동일 때만 서버를 분리 세션
(`start_new_session` — setsid nohup 상당)으로 띄운다.

- 종료 코드 항상 0 — 훅이 세션 시작을 방해하지 않는다(사유는 stderr·stdout 수취 라인)
- `--bind` 미제공 — 서버 기본 `127.0.0.1`(로컬 전용) 강제 유지, 외부 노출 경로 없음
- 프로브는 `ConnectionRefused`만 미기동으로 본다 — 타임아웃·비-HTTP 리스너(가비지 응답)·기타 오류는 보수적으로 기동 중 판정, 이중 기동 방지가 우선
- 동시 훅 경합 시 늦은 쪽이 bind 오류로 즉시 exit 2 — 무해(수취 라인은 pid 생존 확인으로 구분)
- 인자: `--workspace`(전달) · `--root`(전달) · `--port`(기본 5777) · `--log`(기본 `~/.cache/effort-router-dashboard.log`) · `--timeout`(기동 응답 대기, 기본 10초)
- 검증: `scripts/test_dashboard_autostart.py`(T1~T7 — 에페메럴 포트 실기동 관측)
- WSL2 미러 네트워킹 한계: 리스너 없는 포트가 타임아웃으로 보수 판정('already' 무음 스킵)될 수 있다(실측). 일반 Linux 배포 대상은 거부 즉시 미기동 판정 — 정상 작동

타 서버 SessionStart 훅 장착(`~/.claude/settings.json` — 기존 훅과 병합, 저장소
클론 필요 — 스킬 전역 배포본에는 대시보드 파일이 없다):

```json
{"hooks": {"SessionStart": [{"hooks": [{"type": "command",
  "command": "python3 /절대경로/Effort-Router/scripts/dashboard_autostart.py --workspace /워크스페이스/루트"}]}]}}
```

## 모델 매핑

5케이스(① Claude Code · ② Claude Code + GLM · ③ ChatGPT 앱 & Codex · ④ ZCode · ⑤ Gemini / Antigravity)에서 허용하는 조합은 14개뿐이다. 역할 파일과 어댑터는 이 밖의 조합을 쓰지 않는다(`scripts/test_model_combos.py`가 강제).

| 케이스 | 허용 조합 | 역할 배분 |
|---|---|---|
| ③ ChatGPT·Codex | `gpt-6-luna / max` | **일반 구현 — 항상 기본값** (`coder-medium`·`implement-med`·`implement-xhigh`·`core-xhigh`) |
| ③ ChatGPT·Codex | `gpt-6.2-sol / medium` | 서브에이전트 계획·검토·리뷰·보안 (`plan-*`·`review-pr-*`·`security-audit`) |
| ③ ChatGPT·Codex | `gpt-6.2-sol / high` | 메인 세션 전용 — 계획·고난도·§3 미해결 검토 |
| ③ ChatGPT·Codex | `gpt-6.2-sol / low` | 메인 세션 전용 — ChatGPT Work 간이 판정 |
| ① Claude Code | `haiku-5.5 / high` | 코드 구현 전용 (`coder-medium`·`implement-med`) |
| ① Claude Code | `sonnet / high` | 임계경로 구현·코어 (`implement-xhigh`·`core-xhigh`·`ops-supervisor`) |
| ① Claude Code | `opus-5.5 / high` | 계획·검토·보안 (`plan-*`·`review-pr-xhigh`·`security-audit`) |
| ② Claude Code + GLM · ④ ZCode | `glm-5.3-flash / max` | 반복 구현 (`coder-medium`·`implement-med`) |
| ② Claude Code + GLM · ④ ZCode | `glm-5.4 / max` | 임계경로·코어 구현, 최고 판정·보안 |
| ② Claude Code + GLM · ④ ZCode | `glm-5.4 / high` | 일반 계획·호환용 리뷰 |
| ⑤ Gemini·Antigravity | `gemini-4-argon-medium (inherit)` | 메인 기본 세션 · 감시 (`ops-supervisor`) |
| ⑤ Gemini·Antigravity | `gemini-4-hydrogen-high (pro)` | 루틴·일반 구현 (`coder-medium`·`implement-med`) |
| ⑤ Gemini·Antigravity | `gemini-4-argon-high (pro)` | XL 임계경로·코어 구현 (`implement-xhigh`·`core-xhigh`) · 호환용 간이 리뷰 (`review-pr-high`) |
| ⑤ Gemini·Antigravity | `gemini-4-carbon-high (pro)` | 계획·적대검토·심층 리뷰·보안감사 (`plan-*`·`review-pr-xhigh`·`security-audit`) |

`python3 scripts/configure_codex_plan.py --apply`는 Codex 역할 매핑을 백업과 함께 적용한다. 상세 설정과 검증은 [Codex adapter](platforms/codex.md)를 따른다. Gemini / Antigravity 전역 설치 검증(`python3 scripts/verify_gemini_install.py --require-agy`)과 상세 설정은 [Gemini adapter](platforms/gemini.md)를 따른다. 역할별 GLM 조합 표는 [GLM adapter](platforms/glm.md).

## 다른 하니스에서 쓰기

Claude Code와 기타 환경에서는 티어 판정·증거 계약·Output Contract를 유지하고 각 하니스의 모델 체계로 치환한다. 활성 어댑터는 5케이스 기준이다.

| 케이스 | 어댑터 | 형태 |
|------|--------|------|
| ① Claude Code | `platforms/CLAUDE.md` | 10세션 토폴로지 + `~/.claude/agents/` 역할 정의 |
| ② Claude Code + GLM 백엔드 | `platforms/glm.md` | 백엔드 교체 매핑(하니스 불변) + 역할별 GLM 조합 표. **필수 슬롯 매핑**(`ANTHROPIC_DEFAULT_*_MODEL`) 미설정 시 역할 서브에이전트가 Claude로 스폰돼 Claude 사용량을 소모한다 — 세션 시작 시 `python3 scripts/glm_slot_gate.py` exit 0 확인 |
| ③ ChatGPT 앱 & Codex | `platforms/codex.md`, `platforms/chat-app.md` | Codex TOML role↔effort 매핑 + ChatGPT Work/Classic 조합 |
| ④ ZCode (GLM 백엔드) | `platforms/zcode.md` | 빌트인 스폰 + 역할 계약 주입, 모델은 메인 세션이 과업 단위로 선택 |
| ⑤ Gemini / Antigravity | `platforms/gemini.md` | `~/.gemini/config/agents/*.md` 11종 + `rules/effort-router.md`(`always_on`) + `settings.json` 기본 모델 고정 |

설치·붙여넣기 절차는 `platforms/README.md`. 어댑터는 본문의 파생 축약 이식본이다 — 규칙 충돌 시 SKILL.md가 우선한다.

## 핵심 원칙

- **존재 ≠ 허가** — 호출 가능한 에이전트는 §2 화이트리스트뿐. 테이블 밖 파일은 무시한다
- **증거기반 보고** — 완료 보고는 서술이 아니라 실행 명령 원문 + exit code. 상위 세션은 핵심 검증 1회 재실행
- **state.json 단일 writer** — 서브에이전트는 쓰지 않고 메인 세션이 패치. 재개는 대화 히스토리 추측 없이 `next`·`bundle`부터
- **무효화 전파** — 원 요구·계약·외부 수정·번들 갱신이 일어나면 그 입력에 의존하는 검증 완료 claims를 재검증 대상으로 되돌린다(상세 계약은 §5 무효화 전파)
- **gap은 재구현 1회로 닫는다** — ②반려 수정·④gap 재구현은 각 1회. gap 해소는 확인 명령 재실행으로 판정하고, 이후에도 미달이면 blocked(사용자 보고)
- **라우팅의 본질은 effort 수치가 아니라 역할·산출물 분리** — effort는 환경 의존(프록시에서 조용히 강등될 수 있음, §3 실측)

## 근거·참조논문

- **역할 3분(Project Planner/Developer/QA)·증거번들·계보** — [1]에서 증류
- **상태계약 원형**(state.json·최소정보·명시적 실행 상태) — [2]
- **기각 이력의 재주입(반려 근거 주입 계약)** — [3]. 기각된 후보를 다음 수정 호출에 되먹여 같은 실패 제안의 변형 반복을 막는 구조가 §2 반려 게이트의 반려 근거 주입 계약 원형이다
- **관측 기반 규칙의 외부 실측** — [3]. 결함 있는 손작업 전문가 그래프가 MultiChallenge 전체 성공률을 87.50 → 58.93로 깎았고(결함 있는 사전의 게이트 없는 1회 갱신은 53.57로 악화), 검증 게이트를 갖춘 반복 진화만 92.86로 회복시켰다 — '관측된 실패 1건 → 규칙 1줄' 실패 원장 원칙의 교차 근거
- **진단 조건부 재시도 > 무진단 재샘플링(난이도 클수록 격차 확대)·검증 통과 ≠ 요구 충실성(거짓 증명서 방지)** — [4]

### 참조논문

1. Haoyang Yan, Min-le Su, Hangfan Zhang, Zhanhao Li, Chen Zhang, Shao Zhang, Yang Chen, Lei Bai, Shuyue Hu. *Harness-of-Harness: Multi-Day Autonomous Software Development with Continual Improvement.* arXiv:2609.01481 [cs.AI], 2026. — https://arxiv.org/abs/2609.01481
2. Sanket Badhe, Priyanka Tiwari, Jonghyun Chung. *SKILL.state: Scalable Long-Horizon Agent Skills.* arXiv:2608.26263 [cs.AI], 2026. — https://arxiv.org/abs/2608.26263
3. Yuxing Lu, Yicheng Chen, Shanchan Wu, Sercan Ö. Arık. *Procedural Graphs: Self-Evolving Execution Structures for LLM Agents.* arXiv:2609.09153 [cs.AI], 2026. — https://arxiv.org/abs/2609.09153
4. Joshua Ong Jun Leang, Haonan Li, Zheng Zhao, Xinyi Shang, Wenda Li, Zhengzhong Liu, Eric Xing, Shay B. Cohen, Eleonora Giunchiglia. *Magenta: Closing the Loop Between Mathematical Reasoning and Lean Verification.* arXiv:2609.11319 [cs.AI], 2026. — https://arxiv.org/abs/2609.11319

측정·검증 기록과 개정 이력(r4 결함 수정 → r6 병렬성 완화 → r12 Procedural Graphs 증류 → harness-compat 타 하니스 지원)은 `TESTS-ARCHIVE.md` 참조.

### 한국어 번역본 (`books/`)

참조논문의 한국어 정독서를 함께 동봉한다(korean-ebook 스킬로 제작. 정독서 시리즈 전체는 [KLIC-BOOK](https://github.com/klic-co-kr/KLIC-BOOK)):

| 파일 | 대응 |
|------|------|
| `books/하니스의_하니스_harness-of-harness-ko.pdf` | [1] HoH |
| `books/에이전트는_대화로_일하지_않는다_skill-state-ko.pdf` | [2] SKILL.state |
| `books/절차_그래프의_이해_procedural-graphs-ko.pdf` | [3] Procedural Graphs — LLM 에이전트를 위한 자기진화 실행 구조 (2026-09) |
| `books/루프를_닫다_magenta-ko.pdf` | [4] Magenta — 수학 추론과 Lean 검증 사이의 루프 (2026-09) |

## Thanks to

- **[NeverStuck](https://github.com/chldbwnstm/NeverStuck)** (chldbwnstm) — r29 루프 탈출 게이트의 프로토콜 원천이다. 핵심 원칙("맥락마다 재조정이 필요한 파라미터는 상수가 아니라, 변동하는 무언가의 미모델링 함수다")·3회 무장 게이트·S7 하드 시그널·노브 밈+소급 예측 강제·loop-bait 태깅·Honesty clause를 증류해 결정론 무장 판정 CLI(`neverstuck_gate.py`)와 SKILL 계약 절로 편입했다. 결정론 재구현 과정에서 발견한 명세 여지 3건(S7 무장 조건·값 동등성 의미론 — [#1](https://github.com/chldbwnstm/NeverStuck/issues/1), 환경별 정상값의 guard 미커버 — [#2](https://github.com/chldbwnstm/NeverStuck/issues/2), PROTOCOL.md 동반 하드 의존 — [#3](https://github.com/chldbwnstm/NeverStuck/issues/3))은 업스트림 이슈로 보고했다.
- **[TODO Flow](https://github.com/JakeB-5/todo-flow)** (JakeB-5, MIT) — r23~r26 게이트 3종의 설계 참조원이다. 정확-후보 SHA 핀닝(`verify_pin`의 핀 원형), 완료 시 체크아웃 자동 정리·salvage 브랜치 보존 원칙(`worktree_gate`의 수명주기 원형)을 가져왔고, 그들의 검증 게이트를 적대검토하며 발견한 결함들(검증 자기참조·환경 격차·은닉 우회)이 이 저장소의 동일 결함을 r25에서 스스로 수선하는 계기가 됐다. r26에서는 todo-flow의 `verification.py` stop_group(프로세스 그룹 원형)·`engine.py` require_clean(실행창 전후 클린 검사 원형)·`land()` 통합 체크아웃(fresh-checkout 원형)·`cleanup.py` write_json(증분 영수증 원형)을 어휘 이식해 검증 핀 게이트의 결함 4종을 수선했다.
