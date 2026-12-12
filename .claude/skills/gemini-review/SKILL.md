---
name: gemini-review
description: Claude가 쓴 글·코드·계획을 Antigravity CLI(agy)로 Gemini에게 보내 2차 검토를 받는다. "제미나이 의견도 물어봐줘", "제미나이한테 검사받아줘", "Gemini 리뷰" 같은 요청에 사용.
---

# Gemini 2차 검토 (Antigravity CLI)

Claude가 만든 결과물을 Gemini가 한 번 더 보고, 빈틈·오류·어색한 표현을 찾게 한다.

## 0. 준비 확인

```bash
command -v agy || ls ~/.local/bin/agy
agy login --status   # 0이면 로그인됨
```

- `agy`가 없으면: `curl -fsSL https://antigravity.google/cli/install.sh | bash` 안내 후 중단.
- 로그인 안 됐으면: 사용자에게 터미널에서 `agy login`(브라우저 없는 환경은 `agy login --no-browser`)을 직접 하라고 안내하고 중단. 인증 코드를 채팅으로 받지 않는다.

## 1. 검토 대상 파일로 저장

검토할 내용(직전에 쓴 글, diff, 계획 등)을 스크래치 파일에 저장한다. 코드 변경이면 `git diff > <file>`.

## 2. Gemini에 요청 (읽기 전용)

```bash
agy --sandbox --print-timeout 300s -p "$(cat <<EOF
너는 꼼꼼한 검토자다. 아래 결과물을 Claude가 작성했다. 파일을 만들거나 고치지 말고, 계획도 세우지 말고, 검토 결과만 바로 출력해라.
- 사실 오류·논리 빈틈
- 빠진 내용, 모순
- 어색하거나 AI 같은 표현 (글인 경우)
- 버그·엣지 케이스 (코드인 경우)
각 지적은 "위치 / 문제 / 제안" 형식, 심각한 것부터. 문제가 없으면 "없음"이라고만 답해라.

--- 검토 대상 ---
$(cat "<file>")
EOF
)"
```

- `--mode plan`은 쓰지 않는다: 답 대신 계획서를 쓰고 승인을 기다린다. 대신 `--sandbox` + 프롬프트의 "수정 금지"로 막는다.
- 내용이 아주 길면 프롬프트에 넣지 말고 "`<file>` 파일을 읽고 검토해라"로 바꾸고 `--add-dir <디렉터리>`를 붙인다.

## 3. 결과 정리

1. Gemini 지적을 그대로 옮기지 말고, 각 항목을 Claude가 직접 확인해 **동의 / 반대(이유)**로 나눈다.
2. 사용자에게 짧게 보고: 반영할 것, 무시할 것과 이유.
3. 동의한 항목만 반영한다. 사용자가 "다 반영해"라고 하지 않는 한 반대 항목은 손대지 않는다.
