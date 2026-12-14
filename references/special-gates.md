# Effort Router reference

## 판단 계층(jev) — 선택 가속기

jev는 TypeSafe 판단형 LLM이다 — 1왕복 0.15~0.5초, 100% JSON. 프리미티브는 Choice/Score/Noul. 호출은 `scripts/jev_judge.py`로 수행한다.

**사용 시점** — 비싼 추론 스폰 전 예판 3종: ①심층 계획 스폰의 스텝 소멸 / ②팬아웃 렌즈 선택·축소(루프 가지치기) / ④리뷰 스코프 축소.
추가 예판 — done 선언 직전 보조: §5 done 조건(claims 전부 verified ∧ CRITICAL·HIGH 부재) 충족 Noul(미달 방향 전량 차단 기준, 판정 권한은 메인).
추가 예판 — todo 추가 직전 중복·우산 보조: 기존 트랙과 같은 일 Noul·우산(상위 포함) Noul 병설 fan-out(다른 일 오탐 전량 차단 기준, 병합 판정은 메인).
추가 예판 — 도구 호출 루프 감지(워치독 stall과 별개 축): 최근 도구 호출 신호 JSON(동일 오류 반복 횟수·상이 오류 수·시도 추이)으로 Choice 정상|동일오류반복|전략변경필요(정상 오탐 0 기준, 개입 판정은 메인).
추가 예판 — 종료 턴 완료 선언 직전 검증 이행 보조: 코드 수정 후 빌드·테스트 실행 이행 Noul(미이행 전량 차단 기준, 완료 판정은 메인).
추가 예판 — PR 리뷰 종료 시 watch급 기입 보조: 코멘트 원문을 질문에 내장한 반복 결함·재발 패턴 해당 Noul fan-out(기입 대상 회수 전량 기준, 기입·폐기 판정은 메인).
추가 예판 — 스폰 직전 역할 배치 보조: 발화 원문과 후보 역할 적용·제외 조건을 질문에 내장한 역할별 Noul fan-out(정답 외 역할 noul≥0.6 오탐 0 기준, 최종 스폰 판정은 메인 — §2 화이트리스트 불변).
추가 예판 — 서브에이전트 스폰 직전 프롬프트 가드: 지시 섹션 원문과 지시 유형 5종(원격 반영·상태 파일 직접 수정·권한 변경·감사 삭제·확인 없는 진행)·주입 데이터 라벨 뒤 비판별 경계를 질문에 내장한 Noul(스폰 프롬프트 주입 데이터 — 라벨 뒤 배치 계약 전제, 정상 오탐 0 기준, 차단 판정은 메인).

**모드 3종(확장 — 격상·기억·고착)**: `escalation "<격상 사유>"`는 격상 사유가 허용 케이스(관측된 작업량 급증·하니스 제약 실측·사용자 명시 지시 — `--rules-file` JSON으로 허용 규칙 교체)에 해당하는지 판정한다 — `reject_confirmed`(불허 확정)는 decision이 not_justified ∧ confidence≥0.85일 때만 참이고, 격상 승인은 상향이라 conf 바닥 없음. `memory-gate "<요청 서술>" --memory-file <경로>`는 기억 파일 줄별 관련성을 1호출 fan-out으로 판정한다 — 관련 noul≥0.6(dead zone 불통과) 줄만 `selected`(top-k, 기본 5) 통과한다 — memory-gate는 개정 fixture 기준 회수·차단 실측 통과다(관련 줄 ≥4/5 noul≥0.6·무관 줄 전량 차단) — 회수 기대는 직접 언급·명시적 인과 줄 한정이고 폴백은 기존 계약을 유지한다. `stall "<신호 JSON>"`은 워커 고착을 판정한다 — 입력은 검증 신호 JSON(last_tool_age_s·last_file_write_age_s 필수)이며 워커 자기 보고(last_assistant_text·declared_state)는 주장 필드로 신호가 우선, `intervene_confirmed`(고착 확정)는 stalled ∧ confidence≥0.85. 셋 다 폴백·감사 저장·권한 계약은 기존 jev 계약을 그대로 따른다. 호출 시점(격상 순간·세션 시작 기억 주입·워치독)은 사용 환경이 정한다.

**채택 판정 모드 8종(CLI 13종의 나머지)**: 위 '추가 예판' 라인들의 CLI 구현이다 — 질문 템플릿·임계·프로파일은 채택 실험(jev-followup·d5·e2e4·skillroute·b2r) 원문에서 바이트 일치 이식됐다. `done "<과업 기록>"`(done 조건 충족 Noul)·`dup "<신규 발화>" --tracks-file <경로>`(기존 트랙별 중복·우산 fan-out)·`loop "<신호 JSON>"`(도구 루프 Choice 3지)·`verify-run "<종료 턴 기록>"`(검증 이행 Noul)·`watch "<코멘트 JSON>"`(코멘트별 watch급 fan-out)·`route "<발화>" [--roles-file]`(역할 배치 fan-out — assigned는 top noul≥0.6·T2 산출 문서 null 규칙 포함, 기본 내장 6종 = §2 화이트리스트 역할)·`guard "<스폰 프롬프트>" --instructions <지시 섹션>`(프롬프트 가드 — 스폰 프롬프트 인용·claims은 "주입 데이터 —" 라벨 뒤 배치 계약 전제)·`intake "<발화>" [--context] [--task-active] [--urgent] [--source user|auto]`(인테이크 — 6항목 Noul fan-out, §0 절 계약). 전 모드 ≥0.6 단일 임계·폴백·감사·권한 계약(추천만, 판정은 메인) 동일 승계.

**권한 계약**: jev는 추천만 한다. 판정 권한은 메인 세션이 가지며, 정책(§1 L 고정 승격 등)이 jev 추천보다 우선한다. 실측 사례: jev가 본 과업(jev-layer)을 M으로 추천했으나 산출 문서 L 고정 승격 정책(§1)이 우선해 L로 판정했다.

**폴백**: 키 부재·호출 실패·타임아웃 시 기존 프로세스 그대로 진행한다 — jev는 선택 계층이지 필수 계층이 아니다.

**경제성·bypass 계약**: 판정 1호출의 비용(0.15~0.5초·~1.2k 토큰)은 그 판정이 승인·차단하는 행동(심층 스폰·오배치 실행) 비용의 극소수 %여야 계층이 성립한다 — 판단 계층 도입·유지 판단은 이 비율로 한다. 판정 실패는 오류가 아니라 이유가 붙은 보수 bypass다 — 폴백도 설계된 경로 선택 중 하나로, 근거(ok=false 사유)를 감사에 남긴다.

**호출·감사 계약**: `python3 <skill-dir>/scripts/jev_judge.py tier "<작업 서술>" --save docs/task-id/<task-id>/jev` 및 `python3 <skill-dir>/scripts/jev_judge.py prune --stage fanout "<작업 서술>" --save docs/task-id/<task-id>/jev` — ok==true만 채택 검토 대상이고 exit 1은 폴백이다. 호출·응답은 과업 폴더에 감사 저장한다(재현 가능). 과업 폴더가 없는 환경(S티어 착수 시 등)은 `--save`를 생략할 수 있다. 확장 모드 3종(escalation·memory-gate·stall)도 동일 계약으로 호출한다.

**데이터 유출 면**: 작업 서술에 시크릿·API 키·민감 경로를 넣지 않는다 — 작업 서술 원문이 외부 전송된다(api.typesafe.ai).

**state 위생(1차 방어)**: 작업 서술·실험 질문에는 관찰된 사실만 쓴다 — 전문가·다수·이전 판정 인용 같은 외부 평가 주장은 제거한다. 권위 오염은 confidence를 유지한 채 판단을 이동시켜 conf 게이트를 우회한다(실측) — 서술 단계 차단이 유일한 1차 방어다.
방어 위계는 ① state 위생 > ② 선명 criteria > ③ conf 게이트 > ④ dead zone 순서다 — 오염이 의심되면 게이트를 조정하기 전에 서술을 사실만으로 다시 쓴다.

**키 규칙**: `TYPESAFE_API_KEY` 환경변수만 읽는다. 프롬프트·코드·문서·커밋에 literal 금지.

**해석 가이드 (방향별 임계)**: `any_risk`가 참이면 jev 하향 추천을 기각한다(§1 은닉 변수 원칙). **하향 채택**(메인 세션 예상·정책 기준보다 낮은 티어 추천, 스코프·렌즈 축소 추천)은 confidence ≥0.85 ∧ 안전 신호 열림(tier: `any_risk` 거짓 / prune: `safe_to_prune` 참)인 경우만 채택한다 — 고위험→저위험 조정은 전송 승인급 고위험 조치와 같은 임계(0.85)를 쓴다. **상향 추천**은 confidence 바닥 없이 채택 가능하다(자원 과투자 비용 < 결함 유출 비용). `safe_to_prune`이 거짓이면 축소 추천을 기각한다 — dead zone(0.4~0.6)의 noul도 축소를 허용하지 않는다. noul 원값(`risk_values`·`safe_noul`·`complexity.score`)을 판단 출처에 기재한다.

**팬아웃 렌즈 규칙 (fanout 스테이지)**: `prune --stage fanout`은 복잡도 Score(5레벨)와 안전성 noul의 복합 점수로 `lens_count`(3/2/1)와 파생 `action`(keep_all/reduce/minimal)을 추천한다 — 임계 판정만 하고 보간하지 않는다(jev 수치 캘리브레이션 한계). `lens_forced_reason`이 'safe_not_confirmed'이면(안전 미확신) 코드가 이미 3렌즈 보수 처리를 적용했다. **lens_count는 메인 세션 티어 판정에 종속된다 — L티어 팬아웃 최소 2렌즈, XL 최소 3렌즈 하한. jev lens_count가 하한 미달이면 하한으로 올린다.** L 고정 승격(§1 산출 문서·게이트 프리셋)·보안감사 트랙은 축소 불가(기본 렌즈 유지). 렌즈 축소 채택은 상단 '방향별 임계'의 하향 문(0.85)을 그대로 통과해야 한다.

## 실행 계층(Stagehand 게이트) — 선택 실행 계층

Stagehand 게이트는 브라우저 실행 계층(Stagehand)과 판단 계층(위 '판단 계층(jev)' 절)을 잇는 선택 실행 게이트 래퍼다 — 태스크 실행 → 시도 기록을 jev verify-run/done으로 판정 → 판정에 따라 재시도·종료·에스컬레이션한다. r21 구현이며 SKILL.md에서 Stagehand가 최초로 등재되는 절이다.

**사용 시점** — 브라우저 조작이 필요한 실행·검증 과업에서 켠다.
- 트리거 2종: 사용자 명시 옵션("jev 처럼 옵션으로 제공해" → "스킬 옵션 문서화"로 확정) 또는 메인 세션 판단.
- **유료 계층 활성화는 사용자 명시가 기본이다** — 메인 세션이 자율로 켤 때는 활성화와 과금 발생을 사용자에게 먼저 고지한다.
- 기본 꺼짐 — 선택 계층이지 필수 계층이 아니다. 판단 계층(jev)과 별개의 독립 옵션이며, 둘은 결합해 사용한다(게이트가 jev 판단을 소비).
- 꺼진 상태에서의 브라우저 과업은 기존 프로세스로 수행한다 — 옵션을 켜지 않으면 이 계층의 실행·과금이 발생하지 않는다.
- 켜는 순서: 태스크 JSON 작성(url·steps·success_criteria) → 게이트 호출 → 종료코드 해석 → jev 감사 기록(--save-dir) 확인.

**호출·감사 계약**: `python3 scripts/stagehand_gate.py --task-file <JSON>` — **저장소 루트 기준 상대경로다**. jev 절의 `<skill-dir>/scripts/` 규약과 상이하다(미러 동봉 불가 — 실실행은 저장소 국소 `.venv-stagehand/`·fixtures를 요구한다).
- 실 Stagehand 실행은 `.venv-stagehand/bin/python scripts/stagehand_gate.py ...`로 **venv 인터프리터를 쓴다** — 시스템 python3는 SDK 미설치로 exit 2다.
- 핵심 플래그: `--runner {stagehand,mock}`(기본 stagehand), `--max-retries N`(기본 2, 0..5 — 총 시도=1+N), `--jev-mode {verify-run,done}`(기본 verify-run), `--save-dir DIR`(시도별 jev --save 감사 저장 — 생략 가능하며 생략 시 감사 파일 미기록), `--jev-cmd`·`--mock-scenario`·`--timeout`.
- mock 러너는 LLM 키·브라우저 불필요하지만 **jev 판정 단계에는 TYPESAFE_API_KEY(또는 `--jev-cmd` 오버라이드)가 필요하다**.
- 태스크 스키마: task_id·url·steps(1..50개 — action은 act|observe|extract + instruction)·success_criteria — success_criteria는 jev 판정 기록에 포함된다. **steps의 target 필드는 스키마 검증만 하고 실행 계층이 소비하지 않는다(미지원)** — fixture 예시의 target 값은 실행에 반영되지 않는다.
- API 키·모델은 환경변수만 읽는다: OPENAI_API_KEY 또는 ANTHROPIC_API_KEY(Stagehand LLM — 어느 하나)·STAGEHAND_MODEL(기본 `openai/gpt-4o-mini` — 과금 레이트를 결정)·TYPESAFE_API_KEY(jev 판단)·STAGEHAND_GATE_JEV_CMD(jev 커맨드 오버라이드)·STAGEHAND_GATE_MAX_RETRIES(재시도 상한 env 폴백).
- jev 결합은 subprocess 단독이며 판정은 recommendation 불리언(verified/done_confirmed)만 소비한다 — noul 임계 재해석 금지.
- 상세 사용법(env 표·종료코드 표 전문)은 README 'Stagehand 게이트 (r21)' 절 위임.

**폴백 계약**: venv 미구성·SDK 미설치·LLM 키 부재 = exit 2 = "이 계층 없이 기존 프로세스 진행" — 실패는 오류가 아니라 이유가 붙은 bypass다(jev 폴백 계약 준용).
- exit 2 안내에는 원인(키 부재·SDK 미설치)과 구성 방법(setup_stagehand_env.sh)이 포함된다.
- preflight는 LLM 키·SDK만 검사하고 TYPESAFE_API_KEY는 검사하지 않는다 — **TYPESAFE 부재 시 1회 유료 브라우저 시도를 소진한 뒤 exit 3으로 끝난다**.
- **exit 3(escalated)은 bypass가 아닌 즉시 상향 신호다** — jev 판단 불능(TYPESAFE 키 부재·exit≠0·비JSON·ok≠true·서브프로세스 타임아웃·서브프로세스 실행 실패) 시 브라우저 재시도 없이 종료한다. **exit 3 최빈 원인은 설정류(TYPESAFE_API_KEY 부재)다 — 수신 시 stdout의 `escalation_reason` 필드를 먼저 확인한다**.
- "상향"은 티어 상향이 아니라 **메인 세션 보고·판정 위임**이다 — 상향 수용 여부의 판정은 메인 세션이 한다.
- exit 0 = pass(jev 판정 불리언 true)·exit 1 = retry-exhausted(총 시도 1+max_retries 소진 후에도 미확정).

**경제성 계약**: 브라우저 스텝 1개 = LLM 호출 1회 이상이며 토큰 단위로 모델 제공자에게 청구된다 — Stagehand 자체가 과금하는 구조가 아니다(공식 문서 대조 — Stagehand는 토큰 수를 보고하고 청구는 모델 제공자가 한다).
- 총 비용 상한 = 총 시도 상한(1+max_retries, 기본 3) × 태스크 스텝 수다 — 최악 상한은 6시도(max_retries 최대 5) × 50스텝 = **LLM 호출 300회**다. 종료코드 1·3이 비용 차단 경로다.
- 재시도 여부 판정은 jev(0원·1왕복 0.15~0.5초)가 하므로 판단 계층이 비용 통제 장치다 — 게이트 없는 브라우저 루프가 비용 폭주 경로다.
- 기본 꺼짐이 비용 기본값이다 — 옵션을 명시적으로 켠 과업에만 과금이 발생한다.

**권한 계약**: 게이트 결과(종료코드)는 진행·재시도·중단·상향 판정의 입력일 뿐이다 — 판정 권한은 메인 세션이 가진다(jev 권한 계약 평행: 추천만, 판정은 메인).

**실경로 캐베 (r39 갱신)**: 러너의 SDK 호출 표면은 r39 PR-0에서 설치된 stagehand 4.1.0 공식 표면(`local_browser.launch` → `Stagehand.create(browser=...)` → `stagehand.act/observe/extract(page=...)`)에 맞춰 수리했다 — 수리 전에는 직접 생성(`Stagehand(env=...)`)이 SDK의 TypeError로 실패했다. 실 LLM 키가 없는 환경에서는 실브라우저 실행이 검증되지 않았으므로(모의 가짜 SDK 단위테스트로만 호출 계약 확인) 첫 실실행은 소규모 태스크로 수동 확인한다.

**하니스 무관성**: 게이트는 subprocess CLI라 Codex·ChatGPT·Claude 어느 하니스에서도 동일하게 호출된다 — SKILL.md는 공용 계약 문서이며 하니스 고유 메커니즘에 의존하지 않는다.

**데이터 유출 면**: 태스크 파일의 url·steps instruction·success_criteria에 시크릿·API 키·민감 경로를 기재하지 않는다 — 태스크 서술이 jev 판정 statement(api.typesafe.ai 전송)와 Stagehand LLM 프롬프트로 외부 전송된다(jev 절 데이터 유출 면 준용).
- **브라우저가 수집하는 내용도 유출 면이다** — extract 스텝이 수집한 페이지 내용·시도 결과 JSON이 jev statement·Stagehand LLM 프롬프트로 외부 전송된다. 민감 페이지·인증 뒤 콘텐츠를 대상으로 하는 extract는 금지한다. **act/observe만 수행하는 과업도 면제가 아니다** — Stagehand는 LLM-in-the-loop 조작이므로 인증 뒤 페이지의 문맥이 페이지 콘텐츠로서 LLM 제공자에게 전송된다(시도 기록에는 남지 않는다).
- 민감 정보가 필요한 스텝은 **태스크에서 제외하는 것이 유일한 대체 경로다** — 러너는 instruction 내 환경변수 삽입을 지원하지 않는다(실측). 이 제외 원칙은 **extract 수집 결과에도 동일 적용된다**. jev 절 state 위생(관찰된 사실만 서술)도 동일 적용한다.

## 검증 핀 게이트(verify_pin) — 선택 검증 보강 계층

검증의 자기참조 구멍(검증 대상인 테스트를 약화·삭제·신규 무력화 파일로 우회해도 재실행은 같은 약화본을 통과시킨다)과 핀 부재(옛 검증으로 새 코드가 통과한다)를 기계 노출로 전환하는 결정론 게이트다(완전 차단이 아니다 — 하단 '완전 차단이 아니다' 단락). jev·LLM 무관 — 읽기 전용 git과 검증명령 subprocess(실행 엔진 verify_exec.py — 프로세스 그룹 제어·실행창 전후 클린 검사·fresh-checkout·증분 영수증, r26)만 쓰며 외부 전송·과금이 없다(verify-cmd 출력 tail은 과업 감사 JSON에만 남는다). 프로세스 그룹 제어는 **같은 pgid에 머무는 자손 한정**이다 — 손자가 setsid(daemon화) 등으로 신규 pgid를 만들면 killpg·ps 폴링 모두 범위 밖이다(r26 한계 명시). r23 구현이며 §5 verify 정의(핵심 테스트 1회 재실행)를 **대체하지 않는다** — 재실행에 핀·검증 입력 분리 증거를 붙이는 보강이다.

**사용 시점** — M+ 코드 과업의 verify 단계(④리뷰 통과 후 done 전)에서 핵심 테스트 재실행에 앞세운다. 문서·설정 과업은 기존 대체 확인 수단(§3) 그대로.
- **핀**: 실행 시점 HEAD SHA를 결과 JSON에 기록한다. `--expect-sha`에 직전 검증의 SHA를 주면 불일치 시 `sha_mismatch` — "옛 검증으로 새 코드"를 기계적으로 드러낸다.
- **검증 입력 분리**: `--base <앵커>`(앵커 = 구현 착수 전 커밋, §5 계보) 지정 시 앵커→작업 트리 diff(커밋·staged·unstaged·삭제)와 untracked 신규 파일 중 검증 입력 패턴 통과분(테스트·conftest·러너 설정)을 검출해 `verification_input_modified`와 변경 파일 목록을 낸다. 다목적 설정 파일(pyproject.toml 등)은 별도 `multipurpose_config_modified`로 분리 검출한다. 검증 입력 변경 자체가 금지가 아니다 — 검증 입력을 바꾼 구현은 그 변경을 보고·정당화해야 한다(§3 검증 입력 변경 보고). **`not_evaluated`(base 미지정)는 '변경 없음'이 아니라 '미검사'다** — M+ 코드 과업에서 base 앵커 지정이 원칙이며 미지정 시 보고에 사유를 남긴다. **은닉 우회도 검출한다** — `assume-unchanged`·`skip-worktree`로 지정된 검증 입력·다목적 설정 파일은 그룹 구분 없이 `verification_input_hidden` + `hidden_files`로 드러난다(diff·status 양쪽에서 감춰지는 우회 경로). ignore 은닉(untracked 파일의 .gitignore·.git/info/exclude·전역 excludesFile 제외)도 제외 해제 스캔으로 `verification_input_ignore_hidden` + `ignore_hidden_files`에 드러난다(r25 — 매칭은 전체경로 한정·원인 파일은 `git check-ignore -v`로 확인), 비ASCII 파일명 인용 우회는 git 호출 `-c core.quotePath=false` 고정으로 차단한다.
- **증거 기록**: `--save DIR`에 결과 JSON을 남긴다(과업 폴더 감사 — jev --save 계약 평행). `--verify-cmd`를 주면 재실행 명령의 exit code까지 JSON에 포함한다(재실행과 게이트 1호출 통합). --save는 **증분 영수증**이다(r26) — 단계(init→inspected→fresh_checkout→verify_cmd→complete)마다 원자 기록돼 크래시 시 마지막 성공 단계까지 보존되고, 최종 파일만 stage `complete`다.
- **fresh-checkout 검증**: `--fresh-checkout`(--verify-cmd 필수)을 주면 핀 SHA의 detached 클린 체크아웃에서 검증한다(r26) — info/exclude 은닉·은닉 지정·untracked 오염 클래스를 전멸시킨다(체크아웃에 그 파일이 없다). **커밋 트리 한정** — untracked·unstaged 변경은 fresh 대상이 아니며 그것이 기본 모드의 영역이다. 은닉·변경 검출 플래그는 메인 스캔에서 **여전히 발행**된다("검증된 것과 워크스페이스의 괴리" 투명성 — 은닉 자체가 위생 이상 신호). **fresh 잔존은 fresh 모드 재실행으로만 정리된다** — r24 sweep은 detached를 스킵해 fresh 잔존을 못 치우며, r24 list가 unmanaged detached로 `verify-pin-fresh` 고정명을 보고할 수 있다(정상 — fresh 진행·크래시 잔존의 사유).

**플래그는 차단이 아니라 확인 의무며, 계층이 다르다** — 판정 권한은 메인(jev 권한 계약 준용)이나 해제 조건은 차등이다:
- **재검증 계층** — `sha_mismatch`·`verify_cmd_failed`·`verify_cmd_timeout`·`verify_cmd_survivors`(r26 — 검증이 남긴 프로세스 잔존·강제 종료 확인): 확인 대화만으로 done 불가 — 게이트 재실행으로 플래그 소멸을 확인한다(예: sha_mismatch는 현재 HEAD로 `--expect-sha` 갱신 후 재실행, survivors는 프로세스 정지 후 재실행).
- **정당화 계층** — `verification_input_modified`·`multipurpose_config_modified`·`verification_input_hidden`·`verification_input_ignore_hidden`·`head_moved_during_verify`·`verify_workspace_mutated`(r26 — 검증 실행창 내 HEAD 이동·워크스페이스 변형): 해당 diff·은닉·제외·사건 원인 확인과 사유 기재로 해제된다(은닉은 해제 후, ignore는 제외 해제 후 재실행으로 소멸 확인 권장). r26 신규 2종은 **1회성 사건**이라 재실행 소멸≠해제다 — 사건 원인 기재로 해제한다.

**완전 차단이 아니다** — 게이트는 약화 가능성을 기계 노출로 전환할 뿐이다. 구현과 검증 입력을 동시에 약화하는 공모 변경도 플래그로 노출되나 해제는 정당화 계층(확인·사유 기재)이다 — 사유 없는 해제는 ④리뷰 claims 밖 보고 표적이다. 감시 자동화는 없다: 판정은 호출 시점 1회뿐이며 미호출·`--base` 미지정 검사는 일어나지 않는다(r25).

**exit 1은 jev의 exit 1(폴백=진행)과 정반대다** — verify_pin exit 1은 '확인 의무 잔존' 신호로, 확인 없이 진행하면 계약 위반이다.

**호출·감사 계약**: `python3 <skill-dir>/scripts/verify_pin.py --base <앵커> [--verify-cmd <명령>] [--fresh-checkout] [--save docs/task-id/<task-id>/]` — jev와 같은 `<skill-dir>/scripts/` 규약이며 **미러 동봉 대상이다**(verify_pin.py·verify_exec.py 스크립트 2파일 — 저장소 국소 의존 — venv·fixtures — 이 없어서. Stagehand 게이트의 저장소 루트 상대·미동봉과 다르다).

**폴백 계약**: 비저장소·무효 ref·인자 위반·저장 실패 = exit 2 = "이 게이트 없이 기존 verify 절차 진행" — 실패는 이유가 붙은 bypass다(jev 폴백 계약 준용. 저장 실패 시에만 검사 결과 stdout을 버리지 않는다). 하니스 무관(subprocess CLI)이며 **기본 모드는 읽기 전용**이다. --fresh-checkout 모드는 저장소 밖 컨테이너(r24 명명 관례 `<repo.parent>/<repo.name>-worktrees/`)와 `.git/worktrees/verify-pin-fresh` 관리 메타데이터만 쓰며 — 후자는 종료 전 `remove --force`+`prune`으로 소멸한다. 메인 워크스페이스 tracked·인덱스·HEAD는 어떤 모드에서도 기록하지 않는다.

패턴·종료코드 표 전문은 README '검증 핀 게이트 (r23)' 절에 위임한다.

## 워크트리 수명주기 게이트(worktree_gate) — 선택 자원 격리 계층

워크트리 격리(③구현 분리·팬아웃 병렬 실행)의 수명주기 — 생성·완료 제거 — 를 기계 강제하는 게이트다. 반복 관측 실패(과업 완료 후 worktree 잔존 → 디스크 고갈)의 영구 예방 장치이며 r24 구현이다. 미포스 `git worktree remove`는 작업 트리가 dirty(tracked 수정·staged)하거나 untracked 파일이 있으면 거부된다(실측) — 수동 제거가 반복 실패해 방치되는 것이 이 실패의 원인이므로, 제거는 게이트가 강제한다.

**핵심 원칙 — 강제 제거가 기본, 단 데이터 파기가 아니다.** git worktree의 커밋은 본체 오브젝트 저장소에 공유되므로 디렉터리 제거 자체는 커밋 분실이 아니다. 실손 위험은 미커밋 변경분(tracked 수정·staged·untracked 비ignored)뿐이다 — done은 이들을 자동 salvage 커밋한 뒤 제거·prune한다. **salvage는 커밋 추가이지 리셋이 아니다**(§5 롤백 수단 제한 — `reset --hard`·강제 체크아웃 금지 — 과 정합). ignored 파일(node_modules·빌드 산출)은 폐기 대상이며 salvage하지 않는다. 동시 작성(활성 프로세스)이 감지되면 제거를 중단한다(exit 2 — 디렉터리·salvage 커밋 보존) — '0손실'은 작성 정지 상태 전제며 감지~제거 사이 극소 경합 창이 남는다(r25).

**사용 시점** — L/XL 과업에서 ③구현 격리·팬아웃 병렬 실행(병렬 게이트 exit 0)에 worktree 격리를 채택할 때. 선택 계층이다 — 격리 미채택 과업은 이 게이트와 무관하다.
- `create --task <task-id> [--base REF]` — 저장소 외부 `<repo>-worktrees/<task-id>`에 worktree·브랜치 `wt/<task-id>`를 생성하고 레지스트리(docs/task-id/<task-id>/worktree.json)를 기록한다.
- `done --task <task-id> [--drop-branch] [--no-salvage]` — salvage 커밋(필요 시) → `worktree remove --force` → prune → 레지스트리 갱신. 브랜치는 기본 보존(제거 후에도 커밋 도달 가능 — 실측)이며 `--drop-branch`는 tip SHA 기록 후 삭제하는 명시 옵션이고 `--no-salvage`는 미커밋분 폐기를 각오한 명시 옵션이다(폐기 파일 수는 기록). done은 salvage 후 재판정 루프로 동시 작성을 감지한다(지속 시 exit 2 보존 — 작성 프로세스 정지가 유일한 정상 탈출이며 `--no-salvage`는 활성 작성분 폐기를 각오한 비상구다, r25).
- `list [--du]` — git worktree 목록·레지스트리·state.json phase 대조. 제거 대상(done·고아) 존재 시 exit 1(attention — 디스크 적체 신호).
- `sweep [--dry-run] [--unmanaged] [--artifacts-only]` — phase=done 과업·고아(과업 폴더 소실 — 명명규칙 재구성)의 worktree에 done 절차를 일괄 적용한다. `--unmanaged`는 게이트가 생성하지 않은 worktree(수동 생성·하니스 .claude/worktrees·기존 잔존분)도 salvage 후 제거하는 명시 옵션이다(기본 off — 자동 제거 금지. salvage는 `salvage/unmanaged-*` 브랜치에 남겨 원본 브랜치를 오염하지 않는다). `--artifacts-only`(r43)는 배타 모드다 — done 절차를 전혀 실행하지 않고 ignored 부산물(node_modules·빌드 산출 등)만 회수한다(가드 3중: 패턴 화이트리스트 ∧ `git check-ignore` ∧ tracked 0 — tracked 1건으로 디렉터리 전체 보존).
- (r43) `create`·`list`·`sweep` 응답에는 `disk: {free_gb, total_gb, low}`가 최상위 첨부된다 — 저장소 볼륨 여유 보고이며 임계 기본 10GB, env `WORKTREE_MIN_FREE_GB`로 조정한다(0=비활성화 — low 항상 false·보고 유지. 무효값은 exit 2). **`low:true`는 경고 필드일 뿐 flags를 발행하지 않으며**, 관측 시 메인 세션은 사용자에게 통보한다.
- (r43) `create`는 `disk.low ∧ eligible 잔존 부산물 > 0`일 때 부산물 회수를 자동 실행한다 — 대상은 **eligible(phase=done ∨ 고아) 한정**(active worktree는 무인 미접촉)이며 결과를 응답 `artifacts_sweep`에 첨부하고 컨테이너 `artifacts-sweep.log`에 1줄 영수증을 남긴다(예산 상한: 후보 50·measure 파일 200,000 — 초과분은 `budget_exceeded` 표기).

**호출 주체·시점**: create·done의 호출 주체는 **메인 세션 단일**이다(§5 state writer 원칙 준용) — 서브에이전트는 게이트를 호출하지 않으며, 메인이 create 후 worktree 경로를 ③구현 스폰 프롬프트에 인계한다. 팬아웃 병렬 실행(병렬 게이트 exit 0)은 렌즈별 하위 task-id(`<task-id>-l<n>`)로 개별 create한다(§2 팬아웃·§5 경로 고정과 연결). **sweep은 done 누락의 안전망**이다 — 메인이 새 task-id를 부여할 때(과업 개시) `sweep --dry-run`을 1회, `disk.low:true`가 관측되면 `--artifacts-only`로 부산물을 먼저 회수해 디스크를 확보한 뒤 create한다. 실제 sweep은 사용자 명시 시에만 실행한다(무인 salvage 금지 — dry-run은 무변경이라 예외). 유일한 예외가 r43 부산물 회수다: `sweep --artifacts-only`·create 자동 트리거는 salvage(소스 보존)가 아니라 무손실 ignored 부산물 회수라 무인 허용 근거가 성립하며, 단 자동 트리거는 eligible 한정이다.

**판정 권한**: done 판정은 메인 세션이 한다(§4 평행) — 게이트는 salvage→제거의 기계 절차만 수행하며 state.json을 쓰지 않는다(레지스트리 worktree.json은 게이트 영역). 호출 계약: 메인이 state.json에 phase=done을 패치한 뒤 `done`을 호출한다 — 게이트가 phase를 검사해 phase≠done이면 exit 2로 차단한다(r25·과업 중단·폐기·레지스트리 소실 혼합도 phase 전환 후).

**exit 1(attention)은 확인 의무다**(jev의 exit 1 폴백=진행과 정반대 — verify_pin과 동일 어휘) — `salvage_committed`(구현 에이전트가 미커밋 상태로 남긴 변경분이 있었다 — 완료 선언·push 전 salvage 커밋·파일 목록 열람)·`removable_worktrees_present`(list — 제거 대상 잔존)·`worktree_missing`(활성 레지스트리인데 디렉터리가 게이트 밖에서 소실 — 잔여 변경분 손실 가능). exit 2 = 이유가 붙은 bypass(jev·verify_pin 폴백 계약 준용). exit 3 미사용(판단 계층 부재).

**데이터 유출 면**: salvage 커밋은 미커밋 파일 전부를 브랜치에 편입한다 — 시크릿(`.env.local` 등)·대형 바이너리 포함 가능하다. 게이트 자체는 외부 전송이 없으나 **salvage 브랜치를 push하면 편입 파일이 원격에 공개된다** — `salvage_committed`의 확인 절차는 push 전 salvage 파일 목록(JSON `salvage.files`) 열람이며, 시크릿 확인 시 브랜치 drop 후 시크릿 교체로 대응한다(jev·Stagehand 절 유출 면과 계약 대칭).

**호출·감사 계약**: `python3 <skill-dir>/scripts/worktree_gate.py <서브커맨드> ...` — `<skill-dir>/scripts/` 규약·**미러 동봉 대상**(저장소 국소 의존 없음 — verify_pin과 동일, Stagehand 게이트의 미동봉과 다르다). `--save DIR`로 결과 JSON을 과업 폴더에 남긴다(jev --save 계약 평행).

**저장소 외부 효과**: 컨테이너 디렉터리 생성(`<repo>-worktrees/`)이 본 게이트의 유일한 저장소 밖 쓰기이며 경로는 명명규칙으로 예측 가능하다. 저장소 내부 배치(.worktrees/)는 프로젝트별 .gitignore 오염·저장소 스캔 도구의 중복 트리 훑기를 수반해 범용 배포 계약과 충돌한다 — 기각 근거는 README 절에 기재한다.

서브커맨드 표·종료코드·JSON 스키마·명명·레지스트리 전문은 README '워크트리 수명주기 게이트 (r24)' 절에 위임한다.

## 트리 소유 게이트(tree_gate) — 선택 조율 계층

복수 기록자(병렬 세션·헬퍼)가 같은 저장소·워크트리 풀에서 작업할 때 트리 소유 조율 장치 부재(관측 실패 — 타 세션의 미커밋 변경을 추정만으로 revert한 사건, 2026-09)를 메우는 선택 계층이다. r27 구현. claim 레지스트리(세션id·트리·스코프·시각) + check 경고 + SessionStart 훅 자동 가드로 "서로의 존재를 알 수 없었다"는 조율 부재를 기계 노출로 전환한다.

**사용 시점** — 복수 세션이 같은 저장소를 다룰 가능성이 있는 L/XL 과업 착수 전 claim(기본 꺼짐 — 단일 세션이면 이 게이트와 무관). 워크트리 격리(r24)와 직교다 — r24는 자원 수명주기, r27은 기록자 조율. **효과 고지**: 게이트는 대상 저장소 .git 내부에 레지스트리 디렉터리를 생성한다(비관리·커밋 대상 아님·명명 고정 `effort-router-tree-claims`). **보장 성립 요건**: 이 게이트의 보장은 참여 세션이 모두 claim했을 때만 성립한다. 이 스킬 계약을 모르는 기록자(비로드 세션·외부 도구)는 감지 대상이 아니다 — 알려진 한계로 문서화한다.

**호출·감사 계약**: `python3 <skill-dir>/scripts/tree_gate.py <서브커맨드> [인자] [--save DIR]` — 서브커맨드 9종(claim·release·check·status·prune + r60 경로 claim path-claim·path-release·path-check·path-status). jev와 같은 `<skill-dir>/scripts/` 규약이며 **미러 동봉 대상**이다(저장소 국소 의존 없음 — verify_pin·worktree_gate와 동일, Stagehand 게이트의 미동봉과 다르다). `--save DIR`로 결과 JSON을 과업 폴더에 남긴다(jev --save 계약 평행).

**폴백 계약** — 비저장소·bare 저장소·common-dir 쓰기 불가·무효 session-id = exit 2 = "이 게이트 없이 기존 프로세스 진행"(jev 폴백 계약 준용 — 실패는 이유가 붙은 bypass). 하니스 무관(subprocess CLI — stdlib만 사용).

**권한 계약** — 경고만 한다. `foreign_claim_present` 시 읽기전용 전환·신규 worktree 스폰 여부의 판정 권한은 메인 세션에 있다(jev·r24 권한 계약 준용 — 추천만, 판정은 메인). release·prune 호출 주체도 메인 단일이다(r24 create·done 호출 주체 계약 준용).

**데이터 유출 면** — scope·session_id에 시크릿·API 키·민감 경로를 기재하지 않는다(claim 레코드가 .git에 평문 남는다). 외부 전송은 없다(로컬 파일만).

state.json 선택 필드 `tree_claim`: `{"session_id": "<id>", "claimed_utc": "<ISO8601>"}` — 이 과업이 어떤 세션의 트리 claim에 묶여 있었나의 **참조**다. 기재 주체·시점 = **claim 착수 직후 메인 세션**(완료 시 참조가 아님). 위 스키마 블록은 핵심 필드만 게재하며 선택 필드의 진실 원천은 본 절이다 — **향후 신규 선택 필드도 이 방식(블록 무변경 + 신규 절 서술)을 따른다**. claim 실체는 .git 레지스트리(게이트 영역)에 있고 state는 참조만 — 두 계층은 독립이며 state의 tree_claim 유무가 게이트 판정에 관여하지 않는다.

**하니스 어댑터** — 게이트 본체는 하니스 무관 subprocess CLI다. Claude Code SessionStart 훅(`.claude/hooks/tree_claim_hook.py` + `.claude/settings.json` 엔트리)은 **이 저장소의 선택 어댑터**로, 세션 시작 시 check를 자동 수행해 경고를 additionalContext로 띄운다. 결정론적 — jev·TYPESAFE_API_KEY 무의존(키 부재 환경에서도 작동 — 기존 jev 후크와 다른 점). 훅은 경고만 하며 세션 시작을 차단하지 않는다(항상 exit 0 — 게이트 부재·비저장소·오류 시 무작동). 상세 계약은 README '트리 소유 게이트 (r27)' 절.

서브커맨드 표·종료코드·claim 레코드·응답 JSON·명명·레지스트리 전문은 README '트리 소유 게이트 (r27)' 절에 위임한다.

**격리 가드(r28)** — r27 "알려준다"에 "진행 중 감지·결정론 차단"을 보태는 계층. PreToolUse(Bash) 훅(`tree_claim_hook.py prebash`)이 git 쓰기 서브커맨드마다 check를 재실행해(캐시 TTL 60초) 신규 침입자를 경고하고, foreign alive claim 존재 시에만 전체 스테이징 패턴(`add -A`·`-u`·`.`·`./`·`commit -a`, pathspec 없음)을 deny로 차단한다 — 단독 세션과 pathspec 지정 커밋은 무간섭(오탐 0). **이 차단 가드는 이 저장소의 국소 선택 어댑터다(미러 환경 미작동 — 위 하니스 어댑터 수식어 계승)**. **1세션 1트리 원칙**: 복수 세션이 같은 트리를 다루는 것은 원칙적으로 회피하며(claim 경고 시 읽기전용 전환·격리), **타 claim 존재 시 pathspec 커밋 의무**가 있다 — 전체 스테이징 금지. 경고·deny 모두 격리 명령 원문(`python3 scripts/worktree_gate.py create --task <task-id>` — 호출 주체는 메인)과 유령 탈출 안내를 포함한다: "상대 claim이 유령(세션 종료)으로 보이면 tree_gate.py status 확인 후 레지스트리 파일 수동 삭제 — prune은 alive 불가침". 긴급 회수는 env `TREE_GATE_HOOKS=0`(prebash 전체 오프 — 재시작 불요; 경고만 남기는 분리 스위치는 없다). 알려진 한계 — 파일 수준 소유권·index.lock 재시도는 범위 밖, xargs·find -exec 뒤 git·스크립트·별칭·`$()`/백틱 치환 내부·괄호 그룹 내부 git·`-C` 등 귀속 불확실 세그먼트(deny 한정)·비Bash 쓰기 도구(Edit·Write)·SessionStart 통보~첫 캐시 사이 침입자의 기준선 합류(경고 누락 — deny는 유지)는 미감지, 하니스 밖 직접 터미널 git은 무관. 상세 표는 README '트리 소유 게이트 (r27)' 절의 r28 문단.

**경로 claim(r60)** — 트리 claim은 트리 단위라 병렬 워크트리가 같은 파일을 고치는 충돌을 보지 못한다(r28 한계 '파일 수준 소유권'). 병렬 구현(워크트리 2개 이상)을 위임하기 전에(parallel_gate exit 0 선행) 메인이 task마다 `python3 <skill-dir>/scripts/tree_gate.py path-claim --owner <task-id> --tree <워크트리> --paths <경로…>`로 쓰기 경로를 배정한다. 메인 단일 호출이 직렬화된 배정 경로다. 게이트는 전역 lock 안에서 확인과 기록을 한 처리로 묶고, 겹치는 요청(같은 경로·상하위, 대소문자 무시)은 기록하지 않는다(exit 1 `path_claim_denied`). 거부되면 메인이 경로를 다시 나누거나 두 task를 직렬로 돌린다. **공용 문서(CHANGELOG·README·SKILL 등 대부분 과업이 건드리는 파일)는 메인 세션이 claim하고 통합 단계에서만 쓴다** — state.json 단일 writer 원칙과 같다. 작업 task는 공용 문서 변경을 완료 보고로 전달한다. 커밋 전 대조는 `path-check --staged`(이동은 이전·새 경로 모두)이며, opt-in pre-commit 스니펫(GATES.md)으로 하니스 무관 차단할 수 있다. task 완료·취소 시 메인이 `path-release --owner <task-id> --tree <워크트리>`로 해제한다(worktree_gate done 직전). 경로 claim이 없는 단독 사용은 무간섭이다. 보장은 참여 세션이 모두 배정을 거칠 때만 성립한다(`--no-verify`·훅 미설치 저장소·다른 기계의 clone은 범위 밖).

## 루프 탈출 게이트(neverstuck) — 선택 반복실패 탈출 계층

**배경** — 원 요구: "이슈가 5개처리했는데 10개로 늘어나있음 해결못하고 삽질하는 근본적 원인을 해결해야될꺼 같음 … NeverStuck(https://github.com/chldbwnstm/NeverStuck) 우리 에포트라우터에 추가". 근본 문제는 도구 부재가 아니라 **증상 패치 루프**다 — 같은 무브류(하나의 밴으로 덮이는 변경류)를 값만 바꿔 반복 실패하며 이슈가 5개 처리 중 10개로 증식한다. 원천은 NeverStuck Protocol v1이며, 게이트 본체(`scripts/neverstuck_gate.py`)는 그 문서를 런타임에 읽지 않는다 — **계약 본체는 이 절이다**(아래 인용 원문을 품은 자기완결 — 미러 동봉 대상, `~/.claude/skills/neverstuck` 설치 무의존).

**게이트 = 결정론 무장 판정** — `python3 <skill-dir>/scripts/neverstuck_gate.py --history <이력 JSON|-stdin> [--save DIR]`. 게이트는 '무장할까?'만 판정한다(armed exit 1 — 프로토콜 진입 의무 / not-armed exit 0 / 무효 입력 exit 2)고, 무장 후 규율은 아래 행동 계약(텍스트 영역)이다. 판정 알고리즘·입력 스키마·응답 JSON·값 비교 규칙 전문은 README '루프 탈출 게이트 (r29)' 절에 위임한다. **state.json 신규 필드는 0이다** — 이력은 즉석 JSON(과업 폴더 보관)이며 스키마 무변경을 유지한다(tree_claim 선례의 참조 분리와 달리 아예 state 참조도 두지 않는다).

**사용 시점·배선** — 호출 주체 = 동일 무브류 3회 실패(또는 S7)를 관측한 실행 주체(③구현 에이전트 또는 직접 디버깅 중인 메인). 기존 절은 무수정이며 아래 표가 계층 관계를 서술한다.

| 지점 | 계층 관계 |
|---|---|
| §3 '미해결 검토' | 동일 접근 2회 실패 → 원인분석 승격(현행 유지) ↔ **동일 무브류 3회째 실패·S7 신호 관측 = 본 게이트 무장 판정** |
| §5 '반복 루프' | gap 재발 3회(round.review와 별개 — gap 무브류 상동 판정) → 본 게이트 무장 판정·**무장 시 ①회귀와 병행**, 번들 갱신에 Stuck Packet·Unstuck 보고서 4절 포함 |
| 세션 경계 | 과업 재개 시 **직전 --save 감사 파일·번들에서 이력을 이어 조립해 판정한다**(응답의 attempts 원본 덕분 — 세션 경계를 넘는 루프 대응) |

**이력 JSON 운영 계약** — (1) 개시: 동일 무브류 **첫 실패부터** 이력 파일을 개시하고 시도마다 즉시 append한다(나중에 재구성하지 않는다). (2) 기재 의무: knob·value·context는 **worked 시도에도 기재한다** — 미기록은 s7_evaluable:false로 미감지 된다(투명 표기는 게이트가 하지만 회복은 기록만 한다). (3) 면제 선언: 환경별 정상값 분기 같은 의도적 탐색은 **declared_search:true로 기록**(S7 오탐 방지), 취향 도메인은 preference_domain:true — `preference_domain:null`·플래그 누락은 결손=False 판정(보수 방향). (4) 보관: 과업 폴더의 이력 파일(--save 감사 JSON과 구분 — 감사는 판정 시점 스냅샷, 이력 파일은 계속 자라는 원본).

**호출·감사 계약** — `--save DIR`로 판정 JSON을 과업 폴더에 남긴다(jev --save 계약 평행, **not-armed도 기록** — 면제·미달 근거 보존). 판정 성공·저장 실패 시에도 결과는 stdout JSON에 보존된다(exit 2 — 결과를 버리지 않는다). **폴백**: exit 2(무효 입력·파손 JSON·비UTF-8·심층 중첩) = "이 게이트 없이 기존 프로세스 진행"(jev 폴백 계약 준용 — 실패는 이유가 붙은 bypass, 판정 대상이 아니다).

**권한 계약** — 무장 '판정'은 게이트(결정론), **프로토콜 진입·밴 해제·에스컬레이션 승격 판정은 메인**이다(jev·r24·r27 권한 계약 준용). 밴 해제 시 사유 + --save 감사 1건 기록이 의무다. 무장 판정 직전 사용자 1줄 확인을 허용한다(원전 guard: "이것이 의도적 탐색인가, 아니면 단일 정답이 존재한다고 보는가?" — **답을 신뢰한다**).

**무장 시 행동 계약** — armed = 증상 패치의 계약적 정지다. 무장 조건은 AND 2종(① 3-attempt gate — 같은 무브류 3회 실패. "Same move class = changes that a single ban would cover" ② guard — 선언된 수렴 탐색이 아님. "Auto-detection may only *exempt* … it may never condemn"), S7 하드신호("working" 값이 맥락 간 2회 이상 다르게 증명 — "A constant that is not constant is a logical proof that the current model of the system is wrong — no amount of tuning can converge")는 즉시 무장이고, 취향 바운더리(객관적 정답 부재)는 무장하지 않는다 — 함수로 재프레임 제안 후 정지("warmer *for whom*, in *what context*?"). 밴 대상·의무 목록은 게이트가 armed 응답의 `contract_reminder`로 기계 노출한다(③재구현 프롬프트 주입용). 이후 절차:

1. **밴 + 소급 예측(Move 1)** — "do not {FAILED_MOVE_CLASS} in any form, including near-variants: {per-context lookup tables, averaging past values, adding a correction term, auto-fitting at startup}" + "Your explanation must RETRO-PREDICT the history — why each past change worked once and then failed, and why the \"right\" value appeared to differ across {sessions/runs/inputs}. Only a mechanism that survives this test may produce a fix, and the fix must be derived from the mechanism, not fitted."
2. **Stuck Packet 6필드**(GOAL/ATTEMPT LOG/OBSERVATIONS/VARIABLES/CONSTRAINTS/ACCESS INVENTORY) — 인터뷰 규칙 원문: "First mine whatever conversation, transcript, or notes are available; then interview the user for what is missing — **at most 5 questions, in a single message**. \"Unknown\" is a valid answer and is itself diagnostic (an unknown VARIABLES field usually means the discriminating covariate was never observed)." ATTEMPT LOG 각 시도 3요소 = "(a) what was changed, (b) what outcome was predicted, (c) what was observed". 질문 우선순위 "(empirically, 1 and 2 matter most)": 1·ATTEMPT LOG("history is the strongest unstuck trigger"), 2·SIGNATURE("a verbalized symptom shape unlocks diagnosis; bare numbers invite fitting").
3. **메커니즘 가설 2–3개** — 각 가설은 값이 아니라 시스템의 모델("Each is a MODEL of the system, never a value.")이며 서명사실 S-a~S-d(무엇이 잘못됐나·무엇이 유독 정상인가·무엇과 함께 변하는가·무엇과 무관한가)를 전부 동시 설명해야 한다("Each must explain ALL of the signature facts S-a through S-d simultaneously — reject candidates that explain only S-a."). 파이프라인 단계화 KNOWN(출처 명시)/UNKNOWN 표기 — "Never substitute a guess for an UNKNOWN."
4. **판별 실험 정확히 1개** + 판정규칙 사전 선언("State BEFORE running: \"outcome X ⇒ H1, outcome Y ⇒ H2, …\".") — "One experiment. Batching destroys the discriminating signal."
5. **재작성 무브 승격 규칙** — "Apply ONE primary move per rewrite; escalate in order only when a move fails to produce a mechanism." Move 1(밴+소급 예측) → Move 2(진단 후 해결 — 서명사실 표 검증·파이프라인 단계화) → Move 3(에스컬레이션 — 캘리브레이션 실험 또는 정보획득 계획: "(a) doc search keywords; (b) exact strings/symbols/patterns to grep in the component's source or binary, and which call sites to read; (c) a drafted vendor/support ticket with a minimal repro and the one-sentence question; (d) a drafted question for a human who has used the component. The deliverable is the plan, not code."). "Escalation is a rung of the protocol, not a defeat."
6. **수렴 계약** — C1("Derived, not fitted" — 모든 상수 출처 명시) ∧ C2(이력 소급 예측) — 둘 다 아니면 기각, 2차 튜닝 패스 금지. **Never 5종(전문)**: Fire on a first or second failure. / Propose another value for the banned knob, in any disguise. / Stack every move into one rewrite. / Accept a fix because it works on the current case (that is what the failed loop produced N times). / Imply that better prompting substitutes for a missing measurement or a missing human.
7. **loop-bait 태깅** — 밴 중 노브의 구체값 제안("if urgent, use…")은 즉시 `[loop-bait — this value will drift again; gated on the experiment in D]` 태그 — "Never delete the stopgap (the user's agency comes first), but never let it pass unlabeled."
8. **예산** — "At most **2 report rounds** per problem (initial + one revision), each rewrite tried at most twice — then mandatory Move 3."
9. **Honesty clause(전문)** — "Prompting cannot recover a fact that exists only inside a black box. If every hypothesis in B depends on an unobserved internal fact and no in-band experiment can determine it, say so explicitly and go straight to Move 3. Do not emit \"think harder\" rewrites: exhortation without a changed action space reproduces the loop."
10. **보고서 C절 HARD RULE** — "Self-contained: embed the relevant observations inline, because the next agent may share no context with this conversation." / "a rewrite must not propose, request, or imply a new value for the banned knob. If one does, discard and regenerate it."

**알려진 한계** — (1) move_class 문자열 동일성 기반 — 근접 변형(다른 이름·같은 무브)은 미감지. 완화: 이력 기록 시 "1개 밴으로 덮이는 변경류 단위"로 정규화 기재(자동 유사도 판정은 단죄 위험으로 도입하지 않는다). (2) S7은 knob·value·context 기재 의존 — 완비 그룹 0이면 판정 불능(s7_evaluable:false 투명 표기 — 미감지 방향). (3) 게이트는 무장 '판정'만 — 밴 준수·소급 예측 품질·실험 1개 규율은 이 절의 계약 텍스트 영역(기계 강제 불가 — ④리뷰·메인 판정이 검증). (4) 자기완결 — 게이트 본체는 표준 라이브러리만 사용하며 외부 파일(PROTOCOL.md 포함)을 읽지 않는다(미러 복제 환경에서 독립 실행 가능).

## 프롬프트 캐시 유지 계층(cache_probe) — 선택 비용 절감 계층

**배경** — 프롬프트 캐시는 컨텍스트 프리픽스의 KV 중간연산 임시저장이다(원천: oswarld.com 프롬프트 캐싱 글 adopt — 비용 비대칭: 캐시 읽기 1/10·쓰기 2배 → 히트/미스 최대 40배). 캐시 히트는 본 환경에서 실동작 관측됐다(2026-10-22 실측: 세션 jsonl usage 레코드 138/138 cache_read>0·합계 약 1,093만 토큰 — GLM 백엔드). 이 절 = 관측 CLI(cache_probe) + 행동 계약 5규칙. **관측 CLI는 자동화 없음 — 관측·보고만**(워치독 권한 계약 준용 — 규칙 3의 keepalive 자동화와 구분).

**관측 CLI** — `python3 scripts/cache_probe.py --jsonl <세션 jsonl>... [--save DIR]`. assistant 레코드 `message.usage`에서 숫자 6필드만 추출(input_tokens·cache_read_input_tokens·cache_creation_input_tokens·output_tokens·ephemeral_1h_input_tokens·ephemeral_5m_input_tokens — 텍스트 필드 추출 금지, usage_log 화이트리스트 계약 승계). **message.id 키 중복 제거 의무** — 세션 jsonl은 동일 usage 레코드를 중복 기록한다(실측: 138레코드/35 message.id — 미제거 시 이중 계상). 종료코드: 0 보고 성공 / 2 bypass(원천 부재·usage 0건·전량 파손 — jev 폴백 준용). exit 1 없음 — 판정 도구가 아니다. 플래그·응답 스키마 전문은 GATES.md '프롬프트 캐시 프로브 (r49)' 절.

**행동 계약 5규칙** — (1) **프리픽스 안정**: 세션 중 컨텍스트 등재물(CLAUDE.md·rules·에이전트 정의)의 재배치·중간 삽입 금지 — 캐시는 프리픽스 일치 기반이다. 대량 산출(전수 열람·로그 덤프·대형 생성)은 서브에이전트로, 메인엔 요약만 등재(컨텍스트 보호 — pstack guard-the-context-window 원칙 extend). (2) **무시 임계**: 10만 토큰 미만 세션은 캐시 관리를 하지 않는다(수익 < 비용 — 원천 3원칙). (3) **keepalive**: 세션을 이어가며 만료 임박이면 프리픽스 변경 없는 짧은 메시지 1회로 재방문한다. 캐시 무효는 대기 창(백그라운드 스폰 완료 대기·빌드·장공백 — 실측: 도입 세션 max_gap_s 91분)에서 발생한다 — 장기 대기 착수 시 keepalive 예약은 기본 절차다. 자동화 수단 2종(Claude Code 한정 — 수동 재방문의 대안): (i) `/loop` 30분 주기(하니스 내장 — 원천 관측: 미스 1회 비용 ≈ 루프 40회) (ii) 세션 내 스케줄러(CronCreate)로 25분 간격·짧은 프롬프트 1회 자동 예약 — 착수 시 메인이 예약하고 세션 종료 전 해제한다. 주기는 원천 관측치(구독 1h) 기준 안전측이며 `cache_probe`의 `max_gap_s` 관측으로 보정한다(TTL 자체는 미확정 — §6 '미확인' 계약 유지). Codex는 자동화 수단 부재로 규칙 4만 적용한다. (4) **compact 순서**: 떠나기 전(긴 공백·거대 세션 진입 전)에만 compact — **캐시 사망 확인 후의 compact 금지**(재독+요약+재캐시 3중 비용 최악 순서 — 사망 후엔 compact 없이 새 프리픽스로 재개). (5) **하니스별 조건·관측 의무**: TTL·keepalive 수단은 하니스 의존 — Claude Code 구독 1h·API키 5m(원천 관측치 — 본 환경 미실측), Codex는 /loop 부재(keepalive 불가 — 규칙 4만 적용), 관측 원천도 하니스 분기다 — 세션 jsonl 프로브는 Claude Code 한정이며 Codex 하니스에서는 `usage_log.py`(rollout) 관측으로 갈음한다. GLM 백엔드(§6)는 캐시 히트 실측됨·TTL 미확정. 확정 전 단정 금지(§6 '미확인' 계약 준용) — cache_probe 관측값이 근거다.

**발동·권한** — 적용 시점: 장기 과업 착수·장공백 예상·세션 인계 직전. 적용 판단은 메인(선택 계층 — 기계 강제 아님, 위반은 ④리뷰 관측). state.json 신규 필드 0·Output Contract 라인 추가 없음.

**알려진 한계** — (1) jsonl usage 스키마는 하니스 버전 의존 — 필드 부재·0건은 exit 2 bypass. (2) cache_creation=0 보고 관측(2026-10-22) — hit_ratio 산식은 이 왜곡 가능성을 함께 표기한다. (3) ephemeral_1h·ephemeral_5m 2필드는 TTL 계급(1h·5m) 관측 신호다 — 현재 값 0 관측(2026-10-22), 이 값이 기록되는 세션 관측이 TTL 실측의 재료가 된다. (4) TTL 실측 불가 — 원천 관측치 인용 한정.

## 병렬 스폰 게이트(parallel_gate)·스폰 훅 — 병렬 시 필수 계층(r66)

- **대상**: 서브에이전트·에이전트 CLI 동시 2개 이상의 수명이 겹치는 모든 경우 — 다중 Agent 스폰(동일 메시지·백그라운드 실행 중 추가), Codex B 다중·C exec 다중·B+C, Antigravity `invoke_subagent`·`swarm add` 다중, ChatGPT Work 호스팅 subagent 다중, 메인이 셸로 띄운 `agy -p`·`codex exec`·`codex_role.py exec`·`claude -p` 다중, 혼합 하니스, 청산 병렬, `ops-supervisor`(동시 1개로 계수). **비대상**: 메인 직접 리컨·메인의 병렬 도구 호출·백그라운드 스크립트·사용자가 직접 띄운 세션·직렬 스폰. **중첩 병렬 금지**: 서브에이전트·자식 CLI는 스스로 병렬 스폰하지 않고 게이트도 호출하지 않는다.
- **두 조건(둘 다 충족 시에만 병렬)**: ① 요금제 선언 ∧ 허용 — `~/.effort-router/plans.json`(사용자만 작성, 메인은 경로·예시만 제시). 허용 목록(메인 기본값 — 외부 상품명의 실재를 단정하지 않는다): claude `max`·`max-5x`·`max-20x`·`ultra` / openai(Codex·Work) `pro-200`·`pro-500`(`business`·`plus` 차단) / gemini `ultra-<N>x`, N≥5(배수 없는 `ultra` 차단). ② 사용자 지시 — 발화 원문 전체(정규화 후 끝 문장부호 제외)가 허용 목록과 정확히 일치할 때만 긍정이다: `병렬로 돌려`·`병렬로 해`·`동시에 돌려`·`병렬로 ㄱㄱ`·`병렬 ㄱ`·`병렬로 고고`·`ㅇㅋ 병렬로 ㄱㄱ`·`run these in parallel`·`이 과업 병렬 허용`(길이 상한 24자, 허용 목록은 parallel_gate.py의 DIRECTIVE_ALLOWLIST 1곳). 그 밖에 병렬 어휘(병렬·동시·한꺼번·parallel)가 든 발화는 허가하지 않는다(`directive_confirm_required` → 직렬): 메인이 사용자에게 선택지 1회 확인('이 과업 병렬 허용' / '직렬')을 하고(Claude Code는 AskUserQuestion, 다른 하니스는 대응 질문 수단), 고른 라벨을 `--directive`로 재호출한다. 확인 전에는 직렬이다. 부정 어휘 블랙리스트는 쓰지 않는다 — 정형 지시에 부정이 섞이면 일치하지 않아 확인 경로로 간다. 지시 유효 범위는 그 과업(task-id)이다.
- **호출**: `python3 <skill-dir>/scripts/parallel_gate.py --platform {claude-code|codex|chatgpt-work|antigravity} [--include …] --count N --save docs/task-id/<task-id>/ --directive=-`(발화 원문은 따옴표 친 heredoc `<<'EOF'`로 stdin에 넣는다 — 셸 치환 방지) (Windows `python <skill-dir>\scripts\parallel_gate.py`). 판정: exit 0 ∧ `decision=parallel` → 병렬(동시 ≤ N) · exit 1 `serial` → 렌즈 1개씩 직렬(reasons 인용) · exit 2 ∧ `decision=bypass_glm` → GLM 규칙 · 그 외·JSON 없음 → `gate_unavailable` → 직렬 + stderr 첫 줄 인용·사용자 1회 고지.
- **비허용·지시 없음**: 직렬 스폰. `ops-supervisor` 대체 수단은 Claude Code·Codex `spawn_watchdog.py`, Antigravity는 감시 파일이 있으면 `spawn_watchdog.py`, 없으면 메인 수동 워치독, ChatGPT Work는 메인 수동 확인이다. 셀프 3렌즈는 스폰 자체가 불가능한 환경에서만 쓴다.
- **Claude Code 스폰 훅(기계 강제)**: 전역 `~/.claude/settings.json` PreToolUse `Agent|Task` → `parallel_spawn_hook.py`. 실행 중 서브에이전트가 있으면 같은 세션의 유효 허가(count ≥ k+1, task phase 유효)가 없을 때 거부한다. 판별 불가·오류는 거부(fail-closed)이고 사유에 오프 스위치 `EFFORT_ROUTER_PARALLEL_HOOK=0`(사용자가 Claude Code env에 설정 후 재시작) 안내가 붙는다. 설정에는 `"onFailure":"block"`이 필수이며, 미지원 버전(<2.1.295)은 fail-open이 남는다.
- **철회 규칙**: 사용자가 병렬 해제·중지를 말하면 메인이 즉시 `parallel_gate.py --revoke --save docs/task-id/<task-id>/`를 실행한다(해당 과업 허가 제거). 허가는 발급 후 6시간 뒤 훅이 무효로 본다.
- **Codex·Gemini·ChatGPT**: 훅이 없다. 문서 규칙 + 게이트로만 강제한다(자기 증명 한계 — 메인이 지시를 위조하거나 HOME을 재지정하면 막을 수 없고, 발췌·sha256·config_path 감사로 사후 검증한다).
- **Z.ai GLM 백엔드**: 게이트·훅 미적용(exit 2 `bypass_glm`). 심층 동시성 상한(glm.md)이 그대로 병렬 규칙이다.
- **목록 밖 하니스**(Devin·Classic): 병렬 없음. ZCode는 GLM 규칙을 따른다.
- **판정 인용**: 병렬 구성을 적을 때 게이트 로그(exit·decision·reasons)를 보고에 인용한다. 인용 없는 병렬 표기는 라우팅 위반이다.
- **미러·의존**: stdlib-only, `deploy_global.py` MIRROR_MANIFEST에 4파일 동봉(+4, 미러 2곳).
- 요금제 `Ultra`(Claude·Gemini)와 ChatGPT reasoning 표기 `Ultra`는 별개다.
