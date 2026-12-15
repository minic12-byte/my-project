#!/usr/bin/env bash
# 저장소 기본 점검: bible 섹션, 스킬 파일, 규칙 문서가 있는지 확인한다.
set -u
cd "$(dirname "$0")/.."
fail=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

for s in goal core references style platform taste decisions glossary; do
  check "bible.md: $s 섹션" "grep -q '^## $s' bible.md"
done
check "bible.md: test task" "grep -q '^## test task' bible.md"
check "AGENTS.md: 작업 방식" "grep -q '작업 방식 (How we work)' AGENTS.md"
for k in rewrite prototypes match-reference video-notes tweak-panel lessons; do
  f=".claude/skills/$k/SKILL.md"
  check "skill $k" "[ -f $f ] && grep -q '^name: $k$' $f"
done
exit $fail
