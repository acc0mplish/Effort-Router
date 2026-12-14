# effort-router — ZCode (GLM 백엔드) 어댑터

대상: ZCode 클라이언트를 GLM Coding Plan(Z.ai) 백엔드로 연결해 쓰는 환경.
ZCode는 Claude Code가 아닌 별도 하니스다 → 백엔드 교체 매핑(glm.md)의 '하니스 불변' 전제는 여기 적용되지 않는다. 백엔드가 GLM이므로 본문 §2의 OpenAI 모델 정책 대신 아래 GLM 허용 조합(사용자 확정 2026-10-12)을 쓴다. 케이스 4(z.ai 앱) = ZCode.

삽입처: 스킬은 사용자 스코프 `~/.zcode/skills/effort-router/`(ZCode 우선) 또는 `~/.agents/skills/effort-router/`(타 도구 공유)에 설치한다. 전역 발동 규칙은 `~/.zcode/AGENTS.md`에, 프로젝트 규칙은 `<repo>/AGENTS.md`에 병합한다. 커스텀 에이전트는 `~/.zcode/agents/*.md`로 로드된다(2026-10-17 실측 — 10개 역할 세션 등재 확인) — 역할·모델 매핑은 `~/.zcode/AGENTS.md` 전역 규칙이 정한다.

> 본 문서는 effort-router SKILL.md(§1 티어·§3 제약·§6 매핑)의 파생 축약 이식본이다 — 규칙 충돌 시 본문이 우선한다. 본문 갱신 시 본 파일도 파생 갱신한다.

## 티어 판정 (본문 §1 축약)

- **S** 단일 파일·텍스트/스타일 · **M** 2~10파일·~1000줄 이하·위험 지표 음성 · **L** 10파일·1000줄 초과 또는 위험 지표 양성(규모 무관) · **XL** 코어 엔진·전면 리팩터링 · **보안감사** 별도 트랙
- **폴백**: 지표 충돌 시 상위 티어 — 하향 예외는 실질이 국소·기계적 변경임이 확인될 때 근거와 함께만.
- **은닉 변수**(해당 시 1티어 상향): 요청 경로 동작 변경 / 보안 통제 자체 변경 / 코드만으로 판별 불가 변수(확인 질문 1개 선행) / 산출 문서(§1 L 고정 승격 — 본문 ●●● 문서 산출 과제 단락).

## 실행 계약 (본문 §3·Output Contract 축약)

- 작업 착수 전 티어 판정·실행 지침 요약을 먼저 출력한다.
- 적용 에이전트 라인 = `general-purpose (주입 역할: plan-high 상당)` 형태 또는 `없음(메인 세션 직접)`. 팬아웃 라인은 실제 실행 구성을 적는다(예: `ON: 심층 general-purpose ×1 + 경량 Explore ×2 병렬 (완전성/기술적오류/위험)`). 단계 상태 라인은 인계를 실제 운반할 때만 기입.
- **스폰 타입 화이트리스트 = 라우팅 테이블 역할만** — `~/.zcode/agents/*.md`에 설치된 동명 역할(`plan-high`, `implement-med` 등) + 빌트인 `general-purpose`·`Explore`(경량 검증 렌즈)·`judge`(렌더링 산출물 시각 검수). 테이블 밖 에이전트명은 지목하지 않는다 — 존재 ≠ 허가(2026-10-17 실측: `~/.zcode/agents/` 커스텀 에이전트 로드 확인).
- **judge는 시각 검수 전용** — 계획 적대 검증·PR 리뷰에 쓰지 않는다(②검토의 심층 렌즈·④리뷰는 `general-purpose`, ②검토의 경량 렌즈는 `Explore`).
- 증거기반 보고·§5 state.json 계약은 하니스 무관 — 그대로 적용한다.

## ZCode 대응 (본문 §6)

- 서브에이전트: `~/.zcode/agents/*.md` 커스텀 역할(10종) + 빌트인(`general-purpose`·`Explore`·`judge`)이 스폰 가능하다(2026-10-17 실측). 본문 §2 라우팅 테이블의 동명 역할을 subagent_type으로 지목한다.
- effort·모델: 스폰 인자에 없음 — 서브에이전트는 메인 세션이 선택한 모델을 공유한다. 라우팅의 본질은 effort 수치가 아니라 **역할·산출물 분리**인 것은 그대로다.
- **이원 모델 정책**: GLM Coding Plan의 모든 플랜이 GLM-5.4와 GLM-5.3-Flash를 포함해 3종을 지원한다(docs.z.ai/devpack/overview, 2026-11-24). 이 어댑터의 정책은 GLM-5.4와 GLM-5.3-Flash만 쓴다. 메인 세션은 UI 또는 `/model`로 선택(본문 §3) — 치환 기준은 하단 모델 정책 표. 심야(23:00–09:00) Flash 무제한 캠페인은 대량 반복 과제 타이밍으로 쓸 수 있다(조건은 공식 문서 확인).
- **비전**: 시각 이해 MCP가 GLM-5.3-Flash에 번들된다. Claude Code 하니스에서는 glm-5.4·glm-5.3-Flash 모두 `Read` 이미지 블록 수신이 실측됐다(2026-11-26 — `platforms/glm.md` '비전'). ZCode의 `judge`·스크린샷 경로가 이 비전 MCP를 타는지는 미확인 — 확인 전까지 단정하지 않는다.
- 팬아웃(§2): **ON 가능 — GLM 심층 스폰 동시 상한 1(5.3 세대 실측 보수 기본값 — 5.4 미실측)**(본문 §6) — 심층 렌즈는 `general-purpose` 1개만 띄우고, 잔여 렌즈는 직렬 스폰 또는 `Explore` 경량 렌즈 병렬로 치환한다(L=3렌즈, XL=5렌즈). 렌즈별 모델 혼합은 스폰 인자에 모델이 없어 불가능하다. 병합 주체는 메인 세션. 반려 게이트·라운드 상한은 본문 그대로.
- **워치독(§3)**: 백그라운드 스폰(`run_in_background`)은 `TaskOutput(block=false)`로 10분 간격 점검한다 — 진행 신호 = 작업 상태·출력 파일 성장. 연속 2회 무진행 시 `TaskStop` 후 재스폰·역할 재분배 판정(동일 역할 1회 한정). 장기 스폰을 다른 스폰의 대기 사유로 쓰지 않는다.
- 상태·인계(§5): `state.json`·증거번들은 본문 계약대로 저장소 `docs/task-id/<task-id>/`에 둔다(`.gitignore` 등록). writer는 메인 세션 단일 — 서브에이전트는 완료 보고만.
- 컨텍스트 등재: 스킬(`~/.zcode/skills/` 우선 → `~/.agents/skills/`) + `~/.zcode/AGENTS.md`(전역) → `<repo>/AGENTS.md`(프로젝트 — 나중 로드가 전역을 좁혀 덮는다).
- 설치 검증: 동봉 `verify_global_install.py`는 `~/.codex` 전용이라 이 환경에서 무효 — 설치본 SKILL.md 존재·`~/.zcode/AGENTS.md` 병합 단편 존재를 수동 확인한다.

## 모델 정책 치환 (본문 §2 OpenAI 모델 정책 → GLM Coding Plan)

| 작업 성격 | 허용 조합 | 비고 |
|---|---|---|
| 계획·검토·PR 판정·보안·XL 임계경로·난제 | `glm-5.4 / max` | 최고 판정 조합 — Flash 대비 약 2배(한정 이벤트 중 약 4배) |
| 일반 계획·검토·리뷰 | `glm-5.4 / high` | 심층 스폰 — 동시 상한 1 |
| 확정 요구의 반복 구현·리컨·대량 소비 | `glm-5.3-flash / max` | GLM-5.4 대비 약 1/2 크레딧(2026-11-24~12-24 한정 50% 적용 시 약 1/4) — 비용 우선 트랙 |
| 시각 이해 | `glm-5.4 / max`·`glm-5.3-flash / max` | Claude Code `Read` 경로 양쪽 실측(2026-11-26) — ZCode 경로는 미확인 · 시각 이해 MCP 번들(Flash) |

- 선택 주체는 메인 세션 단일 — 스폰에 모델 인자가 없으므로 모델 전환은 과업 단위로 메인이 한다(렌즈별 스폰 치환 불가).
- **Flash 구간 산출물 적대검토**: Flash로 돌린 구간(반복 구현·리컨·대량 소비)의 산출물에는 GLM-5.4(메인 재전환·심층 렌즈)의 교차검증 1건 이상을 추가한다 — 경량 구간의 품질 회귀를 잡는다.

## role↔스폰 매핑표 (원본 `agents/*.md` 역할 증류)

| 본문 §2 역할 | ZCode 스폰 | 비고 |
|--------------|-----------|------|
| ①계획(M) | 메인 세션 (얇은 계획) | 계약 요소 확정이 ① 최소 완료 |
| ①계획(L/XL) | `general-purpose` + `plan-high`/`plan-xhigh` 계약 주입 | Phase 분해·검증 claims 산출 — 문서 과제는 ②초안 팬아웃 심층으로 대체 |
| ②검토(L/XL) | 심층 `general-purpose` ×1 + 경량 `Explore` ×2/×4 (렌즈 1개씩 주입) | 심층 동시 1 — 병합=메인. 문서 산출 과제: 초안(③, `plan-*` 계약 주입) 대상 |
| ③구현 | 메인 / `general-purpose` + `implement-med` 계약 주입 | 보존 제약 verbatim 복사 |
| ③구현(XL 임계경로) | `general-purpose` + `implement-xhigh`/`core-xhigh` 계약 주입 | |
| ④리뷰(XL만) | `general-purpose` + `review-pr-xhigh` 계약·claims 전문 주입 | S·M·L은 ④리뷰 스폰 생략 — merge 권위는 메인 |
| 보안감사 | `general-purpose` + `security-audit` 계약 주입 + 교차 검증 1건 이상 | CRITICAL 즉시 최상단 |

- 역할별 권장 조합은 `glm.md`의 「역할별 권장 조합」 표를 따른다(케이스 4 = ZCode, 같은 GLM 백엔드). ZCode 스폰은 모델 인자가 없으므로 메인 세션이 과업 시작 시 역할 묶음 단위로 모델을 맞춘다.
- 스폰에는 모델·effort 열이 없다 — 서브에이전트는 메인 세션의 모델을 공유한다. 모델 축 운용은 위 모델 정책 표대로 메인 세션이 과업 단위로 담당한다.

## 기계적 발동 훅 (2026-10-17 추가)

ZCode에는 자동 발동 트리거가 없어 전역 규칙(`~/.zcode/AGENTS.md`)이 모델 준수에만
의존했다 — 이어하기·컨텍스트 압축 세션에서 라우터 계약이 조용히 누락되는 실패를
관측했다(2026-10-17). 발동을 기계화하는 사용자 스코프 훅 어댑터:

- 스크립트: `platforms/zcode-hooks/effort_router_hook.py` — 결정론(키·LLM 무의존),
  상시 exit 0(절대 차단 없음), 킬 스위치 `EFFORT_ROUTER_HOOKS=0`.
- **출력은 `hookSpecificOutput.additionalContext` JSON 랩이어야 한다** — ZCode 훅 러너(zcode.cjs)는
  '{'로 시작하지 않는 stdout을 조용히 폐기한다(2026-10-17 실측). 평문 print는 exit 0으로
  성공 기록되지만 아무것도 주입되지 않는다.
- `session`(SessionStart): 발동 규칙 블록을 세션 컨텍스트에 주입.
- `prompt`(UserPromptSubmit): 매 발화 1줄 리마인더 주입 — 컨텍스트 압축에도 살는
  상시 백스트랍.

설치(배포 스크립트는 이 미러를 관리하지 않으므로 수동 2단계):

```bash
cp platforms/zcode-hooks/effort_router_hook.py ~/.zcode/hooks/   # chmod 755
# ~/.zcode/cli/config.json — hooks.enabled: true + 아래 2항목(절대경로)
# SessionStart:     [{"hooks":[{"type":"command","command":"python3 ~/.zcode/hooks/effort_router_hook.py session","timeout":5}]}]
# UserPromptSubmit: [{"hooks":[{"type":"command","command":"python3 ~/.zcode/hooks/effort_router_hook.py prompt","timeout":5}]}]
```

설치 검증: 앱 재시작 후 세션 첫 턴 컨텍스트에 `[effort-router 발동 규칙 — 기계적 주입]`
블록이 보이는지 확인(스크립트 단독 실행 `python3 … session` 출력의 additionalContext 값과 동일문).
