# my-project

Claude가 더 똑똑한 답변과 자료를 주도록 만든 작업 환경 (데스크톱에서 사용). 무엇을 만드는지·왜·어떻게 보여야 하는지는 **[`bible.md`](bible.md)** 에 있다.

## 구조
| 경로 | 내용 |
|---|---|
| `bible.md` | 목표·핵심·스타일·결정·용어집 (단일 기준 문서) |
| `AGENTS.md` | 에이전트 작업 규칙 (How we work) |
| `.claude/skills/` | 재사용 스킬 6종 |
| `.claude/agents/` | Haiku 서브에이전트 (search, grep, audit) |
| `references/` | 참고 이미지·링크 |
| `prototypes/` | 버려도 되는 실험 빌드 |
| `docs/` | 답변으로 만든 자료(보고서·비교·정리) |
| `scripts/check.sh` | 저장소 기본 점검 테스트 |

## 기여하기
1. `bible.md`를 읽는다.
2. 변경 후 `bash scripts/check.sh`가 통과하는지 확인한다.
3. 결정을 내렸다면 `bible.md`의 decisions 표에 한 줄 추가한다.
