# effort-router — ChatGPT 앱 어댑터

ChatGPT 앱에는 두 실행면이 있다. 혼동하지 않는다.

> 2026-07-09 OpenAI가 데스크톱 앱 명칭을 ChatGPT로 통일했다(구 Codex 앱 → ChatGPT, 구 ChatGPT 인터페이스 → ChatGPT Classic). 본 문서의 'ChatGPT 데스크톱 앱'은 통일 앱을, 'Codex 화면'은 그 안의 코딩 인터페이스를 가리킨다.

## 1. 데스크톱 앱의 Codex 화면

로컬 Codex 클라이언트다. 설치된 `effort-router` Skill, `~/.codex/config.toml`, `~/.codex/agents/*.toml`을 Codex CLI와 공유한다. 모델·effort·역할 매핑과 스폰 경로는 [codex.md](codex.md)를 그대로 적용한다. 이 화면은 로컬 Codex 클라이언트라서 codex.md의 'Subagent execution'(읽기 역할 B: `spawn_agent(agent_type=<role>)` + `codex_role.py` b-prep/b-check, 쓰기 역할 C: `codex_role.py exec`, 등록 워크트리 전용)이 적용된다. B의 model·effort 적용은 실측 전(TESTS.md r64 U1)이다.

Skill 목록 노출은 `agents/openai.yaml`의 UI 메타데이터를 사용한다. 변경이 보이지 않으면 앱에서 Skills를 새로고침하거나 앱을 재시작한다. 병렬은 codex.md 'Subagent execution'의 병렬 게이트 조건을 따른다.

## 2. ChatGPT Work

ChatGPT Work에서도 Skill을 사용할 수 있지만, 로컬 Codex custom-agent TOML을 전제로 하지 않는다. 작업 시작 전에 에디터의 model/reasoning control에서 다음을 고른다.

| 작업 | 선택 |
|---|---|
| 작업 성격 | 허용 조합 (사용자 확정 2026-10-12) |
|---|---|
| 일반 실행·변환·반복 작업 — **항상 기본값** | `gpt-6-luna / max` |
| 명세·계획·스펙 검토·문제 분석·해결안 판정·동일 접근 2회 실패·보안/고위험 판정 | `gpt-6.2-sol / high` |
| 간이 판정(텍스트·스타일 등 경량 검토) | `gpt-6.2-sol / low` |

ChatGPT Work 호스팅 subagent를 요청할 때 그 모델 선택기는 `gpt-6-luna / max` 또는 `gpt-6.2-sol / medium`으로 둔다(선택기가 없으면 적용 미확인으로 기록). 동시 2개 이상은 병렬 게이트(`parallel_gate.py --platform chatgpt-work`) exit 0일 때만이며, 게이트를 실행할 수 없는 Work 세션은 하나씩 요청한다(fail-closed — Work 병렬은 사실상 불가할 수 있다). 요금제 `Ultra`·`Pro`는 사용자 선언(plans.json)이며 아래 reasoning 표기 `Ultra`와 별개다.

`max`는 한 문제를 깊게 푸는 모드다. 이 라우팅에서는 `Ultra`를 사용하지 않는다. 스폰은 §1 Codex 화면에서만 codex.md의 B·C 경로로 허용되며(Codex 화면 서브에이전트 역할은 `gpt-6-luna / max`·`gpt-6.2-sol / medium`만 — codex.md 역할 표), B·C 경로는 ChatGPT Work에 적용되지 않는다. 앱 UI 명칭과 허용값은 공식 문서상 Light→Ultra 어휘이므로 `max`의 실제 노출 여부는 앱 설정에서 확인한다.

문서 산출 과제(설계·디자인·계획 문서)도 §1 L 고정 승격 대상이다 — Work의 호스팅 subagent는 실제 독립 병렬 작업이 있을 때만 요청하므로(SKILL.md §6 ChatGPT Work), 팬아웃 렌즈는 호스팅 subagent를 하나씩 요청해 직렬로 돌리고, 호스팅 subagent를 요청할 수 없을 때만 본문 ●●● 폴백(메인 세션 셀프 3렌즈 순차 검토, 팬아웃 라인 `ON: 셀프 3렌즈 순차` 표기)로 이행한다.

ChatGPT Work Output Contract의 에이전트 줄은 다음처럼 쓴다.

```text
[Effort Router]
- 인테이크: advisory — 질문 상한 0개 (엔진: 수동)
- 판정 티어: M
- 작업 단계: 계획
- 적용 에이전트·모델·에포트: 없음(ChatGPT Work 단일 세션) (gpt-6.2-sol / high)
- 팬아웃: OFF
- 실행 지침 요약: 명세 작성은 Sol, 구현 전 검증 가능한 claims 확정
```

## 3. ChatGPT Classic(구 일반 Chat)

파일·실행 증거가 없는 ChatGPT Classic에서는 모델 선택 조언만 적용한다. `state.json`, custom-agent role, 테스트 실행을 했다고 주장하지 않는다.
