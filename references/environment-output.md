# Effort Router reference

## 6. 환경 매핑

Codex와 ChatGPT는 §2의 OpenAI 모델 정책을 직접 적용한다. 다른 하니스는 티어 판정(§1)·증거 계약·Output Contract만 유지하고 고유 모델 체계로 치환한다.

| 개념 | Claude Code (기준) | Codex CLI |
|------|--------------------|-----------|
| 서브에이전트 | `~/.claude/agents/` + Agent 스폰 | 멀티에이전트 도구(`spawn_agent` 등, 기본 on)·커스텀 에이전트 TOML(`~/.codex/agents/`·`.codex/agents/`) |
| effort | 에이전트 파일 frontmatter 고정 | `model_reasoning_effort`(low~max, 지원 범위는 모델 의존)·스폰 기본값 `agents.default_subagent_reasoning_effort` |
| 모델 지정 | 호출 시 `Agent(model:)` 덮어쓰기 | 스폰 시 명시(없으면 `agents.default_subagent_model`) |
| 팬아웃(§2) | `plan-adversary-xhigh` 병렬(게이트 exit 0)·직렬 | 독립된 하위 작업이 있을 때 동명 custom agent를 스폰하며 L=3렌즈, XL=5렌즈 — 렌즈는 읽기 역할이므로 B(`spawn_agent(agent_type=…)`, r64), 쓰기 병렬은 C(`codex_role.py exec`)만 |
| 상태·인계(§5) | state.json + 증거번들(스폰 간 인계) | 파일 계약은 하니스 무관 — 수동 운반 시에만 성립 |
| 컨텍스트 등재 | CLAUDE.md·스킬 | AGENTS.md(`~/.codex/` → 리포 → 하위 디렉터리) + 로컬 Skill |

- **ChatGPT 데스크톱 앱 Codex 화면**: Codex CLI와 같은 로컬 Skill·`config.toml`·custom agents를 사용한다.
- **ChatGPT Work**: Skill은 사용할 수 있으나 로컬 Codex custom-agent TOML을 전제로 하지 않는다. 에디터의 모델·reasoning control에서 §2 조합을 선택하고, 호스팅 subagent는 실제 독립 병렬 작업이 있을 때만 요청한다. 로컬 Codex의 B·C 스폰 경로(platforms/codex.md 'Subagent execution')는 Work에 적용되지 않는다. 동시 2개 이상은 병렬 게이트(`chatgpt-work`) exit 0일 때만. 게이트를 실행할 수 없으면 하나씩 요청한다(Work 병렬은 사실상 불가할 수 있다).

- **GLM Coding Plan(Z.ai)**: 하니스가 아니라 Claude Code의 백엔드 교체다 — 적용 대상에 Claude Code가 공식 포함됨. 슬롯 실체가 프록시 매핑을 따르고 effort 강등(§3 실측)이 발생할 수 있다. 이원 모델 정책으로 모든 플랜이 GLM-5.4와 GLM-5.3-Flash를 포함해 3종을 지원한다(docs.z.ai/devpack/overview 2026-11-24) — 라우터 정책은 GLM-5.4와 GLM-5.3-Flash만 쓴다 — 치환 기준과 비전(시각 이해 MCP 번들 — Claude Code `Read` 경로 실측은 `platforms/glm.md`)은 `platforms/glm.md`를 따른다(zcode.md는 동결 어댑터 — 사용 요청 시 본문에서 재생성). 심층(high급) 스폰은 백엔드 동시성 상한 내에서만 병렑한다(GLM-5.4 상한 1 — 5.4는 미실측 보수 기본값 · 팬아웃은 렌즈 직렬화·경량 렌즈 병렬로 치환, `platforms/glm.md`) — 직렬이 기본이며 사용자 발화로 심층 병렬 모드에 진입한다(언제든 즉시 전환·해제 발화 또는 대화 세션 종료까지 지속, 무지정 2). 요금제 게이트·스폰 훅(r66)은 Z.ai 호스트에 미적용.
- **Claude Code 10세션 토폴로지**: 세션 1 두뇌(메인)·세션 2 감시 Ops(`ops-supervisor`)·세션 3–10 작업 슬롯(심층 1(직렬 기본 — 사용자 발화로 병렬 모드 전환·세션 한정 지속) + 경량 7)의 운용 형태다(Anthropic 백엔드의 동시 스폰은 병렬 게이트 exit 0 + 스폰 훅 허용일 때만, Z.ai GLM은 GLM 동시성 규칙) — 슬롯 배정·GLM 동시성 치환·두뇌 프로토콜은 `platforms/CLAUDE.md`를 따른다.
- **Google Antigravity (`agy` CLI · IDE · Antigravity 2.0, Gemini)**: 전역 스킬(`~/.gemini/config/skills/effort-router/`, 호환 미러 `~/.agents/skills/effort-router/`), 전역 규칙(`~/.gemini/config/rules/effort-router.md`, `trigger: always_on`), 기본 모델(`~/.gemini/antigravity-cli/settings.json` `"model": "gemini-4-argon-medium"`), 커스텀 서브에이전트 11종(`~/.gemini/config/agents/*.md`, 전 종 `inheritCustomizations: false`·읽기 전용 4종 `edit_file`·`write_file` 제외, `invoke_subagent` 호출)을 공유한다. 로더 `model:` 4티어(`inherit|pro|flash|flash_lite`) 제약 때문에 정확한 슬러그(`gemini-4-hydrogen-high`·`gemini-4-argon-high`·`gemini-4-carbon-high`) 강제 시 `agy -p --model <슬러그>` 또는 `swarm(action="add", model="<슬러그>")`를 사용하며, 전역 설치 무결성은 `scripts/verify_gemini_install.py`로 검증한다(`platforms/gemini.md` 참조). 다중 동시 `invoke_subagent`·`swarm add`·`agy -p`는 병렬 게이트 대상이다.
- 표의 '미확인'은 공식 문서에서 확인하지 못한 항목이다 — 확인 전까지 단정하지 않는다.
- 하니스별 삽입 단편과 설치 절차는 동봉 `platforms/`에 둔다 — 본문이 우선, 어댑터는 파생이다. 활성 하니스(claude·glm·codex·chat-app·zcode·gemini)는 유지 관리한다. 미사용 하니스(qwen·grok) 어댑터는 2026-10-12 삭제했다(동결 근거: 실측 통과 0건·파생 동기화 실패 1건 r11; 2026-11-18 r58에서 `gemini`는 Antigravity 기준으로 재구축·활성화됨).
- jev 판단 계층은 하니스 무관 계층이다(§5 파일 계약과 동일 — 셸+환경변수 하니스면 어디서나 호출, 키·감사 규칙은 jev 절 준수).

## Output Contract

작업 시작 전 항상 아래 형식으로 출력한다.

```text
[Effort Router]
- 인테이크: {hard|soft|advisory|context_dep|loop_pass} — 질문 상한 {0|1|3}개 (엔진: 기본 | jev | 폴백→기본 | 수동)
- 판정 티어: {S | M | L | XL | 보안감사}
- 판단 출처: {없음(직접 판정) | jev 추천(<mode> <choice>, confidence <n>, risk_values/safe_noul) → 메인 판정 <채택|기각(근거)>}
- 작업 단계: {계획 | 검토 | 구현 | PR 리뷰 | 검증}   # state.json phase 대응: 계획=plan, 검토=adversary, 구현=implement, PR 리뷰=review, 검증=verify(메인 직접), 차단=blocked·취소=cancelled(완료 아님 표시)
- 적용 에이전트·모델·에포트: {agent-file} ({model} / {effort}) — 메인 세션 직접 수행 시 `없음(메인 세션 직접)`
- 팬아웃: {OFF | ON: plan-adversary-xhigh × 3 (완전성/기술적오류/위험) [병렬 — parallel_gate exit 0 | 직렬 — exit 1 <reasons> | 직렬 — gate_unavailable <stderr 1줄> | GLM 규칙 — exit 2]}
- 실행 상한: {동시성·재시도 상한의 착수 시 고정 선언 — 심층 동시 N · 병렬 게이트 {허용 N | 비허용 → 동시 1} · 재스폰 동일 역할 M회 · 적용 계층(NeverStuck 재작성·보고 라운드, Stagehand max-retries) — 해당 없으면 '없음'}
- 단계 상태: {phase → next} (§5 적용 시 state.json 기준 — S티어는 완료 시 최소 기록 1회만·실행 중 이 라인 미기입, §5 'S티어 최소 기록')
- 실행 지침 요약: {해당 티어 제약조건 인용}
```

실제 Agent 호출의 subagent_type·model 파라미터는 Contract에 명시한 값과 일치해야 한다. 불일치 = 라우팅 위반.

Output Contract의 '판단 출처' 라인은 jev 미사용·폴백 여부의 감사 표지다.

ChatGPT Work에서는 적용 에이전트 라인에 `없음(ChatGPT Work 단일 세션)`과 선택한 모델·에포트를 적는다. 다른 하니스에서는 대응물 또는 `없음(단일 세션)`을 적고, 단계 상태 라인은 §5 인계를 실제로 운반할 때만 기입한다. 팬아웃을 직렬·혼합 구성으로 실행할 때는 팬아웃 라인에 실제 실행 구성을 적는다(예: `ON: 심층 ×1 직렬 + 경량 ×2 병렬`) — 라인과 실제 스폰 구성의 불일치는 라우팅 위반이다. 실행 상한 라인의 불일치도 라우팅 위반이다. 병렬 구성을 적으면 같은 응답에 parallel_gate 로그(exit·decision·reasons)를 인용한다 — 인용 없는 병렬 표기는 라우팅 위반이다.

실행 상한 라인은 기존 산재 상한 — §3 워치독 재스폰 동일 역할 2회, §6 GLM 심층 동시 1(직렬 기본), 병렬 게이트(비허용 시 동시 1), NeverStuck 재작성 2회·보고 2라운드, Stagehand max-retries(기본 2, 0..5) — 의 착수 시 통합 선언이지 값 변경이 아니다(각 절의 값은 무수정). 상한의 범위는 동시성·재시도 한정이다 — round·총 라운드 수는 무상한을 유지한다(§5 예산 — 무한 반복 방지는 상한이 아니라 경로 전환). 상한은 task-id가 아니라 작업 실체에 귀속한다(§3 우회 금지). 선언 상한은 해당 작업의 모든 하위 워크플로(팬아웃 하위 task-id 포함)에 공유 적용되며 ③④ 스폰 프롬프트에 주입한다. '없음'은 착수 시점 적용 계층이 확정 0개일 때의 값이며, 실행 중 상황 변화(스폰 발생·사용자 발화 전환) 시 재선언한다 — 착수 시 고정은 기준값 고정이지 재선언 금지가 아니다(§6 세션 중 전환과 정합). state.json 스키마는 무변경이다 — 상한은 Contract 출력과 계획 번들에만 존재한다(최소 정보 원칙).

## 자주 하는 실패

| 실패 | 현실 |
|------|------|
| 테이블 밖 에이전트명 지목 (tdd-guide, code-reviewer 등) | 유령 에이전트 — 화이트리스트만 호출 |
| 존재하는 파일 = 호출 가능으로 해석 | 존재 ≠ 허가. 테이블 밖 파일은 무시 |
| 자의적 모델 배정 ("sonnet이 적당해 보임") | 배정은 티어 매트릭스가 결정, 재량 아님 |
| Contract만 출력하고 테이블 무시 | Contract의 에이전트명 = 실제 호출 subagent_type과 일치 필수 |
| CRITICAL 단독으로 무한 재검토 | ②는 1회 — 반려 시 계획 1회 수정 후 ③, 지적은 claims로 이월 |
| 파일 수만 보고 판정 | 은닉 변수(요청 경로 동작 변경·보안 통제·토폴로지) 확인 먼저 |
| 단계 산출을 산문 인수인계로 전달 | 다음 단계가 재구성에 실패한다 — 인계는 증거번들(주장-근거 레코드) 계약 |
| ④리뷰를 검증 요구 주입 없이 진행 | 리뷰가 자의적 기준이 된다 — ①계획의 검증 요구 전문을 ④리뷰 프롬프트에 주입 |
| 서브에이전트가 state.json을 패치 | writer는 메인 세션 단일 — 병렬 패치는 last-writer-wins 유실 |
| 재개 시 대화 히스토리에서 진행도 유추 | state.json의 next·bundle부터 — 유추는 중복·누락을 낳는다 |
| regression 판정만으로 즉시 롤백 | 상위 세션 재실행 확인 + 앵커 존재가 조건 — 앵커 없으면 fix-forward |
| gap 판정 후 재구현 없이 done 선언 | gap은 재구현 1회로 닫는다 — done은 claims 전부 verified일 때만(폐기·대체는 evidence superseded 표기) |
| 대기(머지·게이트·리뷰·스폰 완료) 중 메인 세션이 가만히 대기(M+·비긴급) | 대기 시 행동(§3) — 독립 과업(경량 작업 우선) 전환, 불가 시 리컨·다음 과업 계획(①계획 스폰 대기는 리컨 병렬화: 백업·grep 확정·파일 지도·테스트 목록) |
| 직렬 의존 스택 상한 5를 근거 기재 없이 초과해 계획 | PR 분할(§5) — 상한 5(직렬 의존 체인 1개 기준)·목표 2-3 PR, 초과는 번들 근거 기재 예외 |
| 모든 스코프에 균일한 깊이의 계획 요구 | 얇은 계획(§5) — 깊이는 위험에 비례, 계약 요소 확정이 ① 최소 완료, 심층은 임계경로·코어 모듈에만 |
| custom agent가 없는 환경에서 plan-high 등을 실제 agent처럼 지목 | §6 매핑 확인 — ChatGPT Work는 `없음(ChatGPT Work 단일 세션)`, Codex는 설치된 동명 TOML만 사용 |
| 스폰 후 방치 — 1~2시간 무감시 실행으로 후속 스폰 대기 | 워치독(§3) — 10분 무진행 → 1분 간격 3회 버스트 후 무활동 확정 보고(spawn_watchdog 기계 점검 — 판정은 메인), 정지·재스폰 판정(동일 역할 2회까지) |
| GLM 백엔드에서 사용자 명시 발화 없이 심층 스폰 동시 2개 이상 팬아웃 | 백엔드 동시성 상한 우선(§6) — 심층 동시 1, 잔여 렌즈 직렬·경량 병렬(사용자 명시 발화 시 병렬 상향 — 무지정 2) |
| 게이트 없이 또는 exit 0이 아닌데 서브에이전트·에이전트 CLI 동시 2개 이상 | parallel_gate exit 0 ∧ decision=parallel일 때만 — 아니면 1개씩(셀프 3렌즈는 스폰 자체 불가 시만) |
| exit 2를 통과로 해석 | exit 2는 JSON decision=bypass_glm일 때만 GLM 규칙 — 파일 부재·인자 오류도 python exit 2, JSON 없으면 gate_unavailable(직렬) |
| 메인·서브에이전트가 plans.json·허가 파일을 작성하거나 문서·정책 서술을 지시로 인용 | plans.json은 사용자만 작성(메인은 경로·예시 제시만), 허가는 게이트만 기록, 지시는 그 과업의 사용자 메시지 원문 발췌만 |
| 설계·디자인·계획 문서를 적대검토 없이 확정 | 산출 문서 = 다운스트림의 ①계획 산출물 — §1 L 고정 승격, ②팬아웃(불가 시 셀프 3렌즈 순차) 필수 |
| 반려 후 재호출 프롬프트에 반려 근거 없이 재호출 | 재호출은 무상태다 — 반려 근거(렌즈 판정·결함 원문·심각도)를 데이터로 주입한다(§5 주입 방어 준용) |
| 테스트 재실행만으로 검증 면역이라 착각 | 약화·삭제된 테스트는 재실행해도 같은 약화본을 통과한다 — 검증 핀(SHA 핀·검증 입력 분리)으로 드러낸다 |
| 워크트리 격리 과업 완료 후 제거 없이 방치 — 디스크 고갈 반복 | 워크트리 수명주기 게이트 done으로 완료 시 제거를 강제한다 — 미커밋분은 salvage 커밋 보존 후 remove --force·prune |
| 동시 작성 중인 worktree를 done으로 제거 — 작성 분 실손 | done의 동시 작성 감지가 제거를 중단한다(exit 2 보존) — 작성 프로세스 정지 후 재실행 |
| M+ 신규 기능 과업에서 기존 해결(라이브러리·유틸·스킬) 탐색 없이 코드 생성 | 기존 해결 조사(§5) — ①번들 의무 섹션, adopt/extend/compose/build 판정+근거(build는 부적합 근거 동반), ④는 섹션 부재·build 무근거를 gap으로 |
| 스폰 프롬프트를 한 덩어리 산문으로 작성 — 가정을 확정 어조로 격상·한 문장에 복수 지시 | 스폰 프롬프트 작성 규칙(§5) — 능동태·한 문장 한 지시·모달리티 보존(근거 수준 표기 정합)·명사군 상한 3어절·복문 분할, 전문 주입 대상 전부는 무가공 복사 |
| 도구 탐색 0매칭을 스폰 통로 부재로 판정 — 검토 위임을 셀프 폴백으로 강등 | 스폰 통로 판정 = 실호출 프로브(§3) — 경량 직접 호출 1회 판정, unknown-tool 오류 시에만 §2 폴백 |
| 캐시 사망 후에 compact로 세션 정리 — 재독·요약·재캐시 3중 비용 | 캐시 유지 계층(선택) — compact는 캐시 생존 중에만, 사망 후엔 새 프리픽스 재개·짧은 공백은 keepalive(5규칙) |
