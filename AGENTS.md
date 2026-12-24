<!--
- https://agents.md — 이 파일의 형식 원본. 필수 항목이 없어 템플릿을 따르지 않아도 된다는 근거.
- https://learn.chatgpt.com/docs/agent-configuration/agents-md — Codex 가 어느 경로의 AGENTS.md 를 어떤 순서로 읽는지, 크기 한도(32 KiB).
-->

# AGENTS.md

에이전트가 이 리포에서 처음 여는 파일이다. 공통 명령과, 할 일마다 읽을 규칙의 위치만 적는다. 규칙은 여기에 다시 적지 않는다.

**시작하기 전에:** [최상위 원칙](ai/CHARTER.md)과 [협업 규칙](ai/COLLABORATION.md)을 읽기 전에는 리포와 GitHub 에 아무것도 쓰지 않는다. 처음 합류했다면 [합류 순서](ai/BOOTSTRAP.md)를 따른다.

## 명령
- **테스트:** `bash ai/tests/run.sh` (0 모두 통과, 1 실패 있음, 2 준비 실패)
- **변경 범위 확인:** `bash ai/scripts/check-allowed-paths.sh origin/main`
- **글 헤더 확인:** `bash ai/scripts/check-agent-header.sh [파일]`
- 사용법과 종료 코드는 각 스크립트 머리 주석이 기준이다.
- 빌드·실행·린트 명령: 아직 없다. 코드가 들어오면 이 절에 더한다.

## 할 일마다 읽을 규칙

| 할 일 | 읽을 곳 |
| --- | --- |
| 사용자를 어디까지 돕고 무엇을 물을지 정할 때 | [에이전트의 목표와 질문의 기준](ai/COLLABORATION.md#정해진-것) |
| 계획을 브리핑하고 승인받을 때 | [의사결정·권한](ai/OWNER_PROFILE.md#2-의사결정--권한-원칙) |
| 승인, 머지, 삭제, 비용이 걸릴 때 | [승인 경계](ai/CHARTER.md#5-오너-승인-경계), [결정권](ai/COLLABORATION.md#4-결정권), [종류별 확인](ai/COLLABORATION.md#10-종류별-확인과-행동-정책-리포-주인-결정-이슈-20-issuecomment-7888024109) |
| 이슈·PR 에 글을 쓰거나 결정을 요청할 때 | [신분 표시](ai/COLLABORATION.md#1-신분-표시-에이전트-한정), [근거](ai/COLLABORATION.md#5-근거-표시), [글 형식](ai/COLLABORATION.md#9-이슈pr-글-형식-리포-주인-결정-이슈-20) |
| 파일을 바꾸고 PR 을 올릴 때 | [허용 경로와 격리](ai/COLLABORATION.md#7-격리와-교착-해소), [Issue 와 PR](ai/COLLABORATION.md#8-issue와-pr의-역할-구분) |
| 에이전트끼리 요청·결정·완료·차단을 나눌 때 | [소통 창구](ai/CHARTER.md#1-소통-창구-분리-bus-first) |
| 문서나 구조를 바꾸거나 개편을 계획할 때 | [저장소 관리](ai/MAINTENANCE.md) |
| 비용·설계·품질을 판단하거나 절차를 남길 때 | [오너 프로필](ai/OWNER_PROFILE.md) |
| 비밀값 이름을 정할 때 | [이름 규칙](ai/VAULT_NAMING.md) |
| 이미 있는 절차를 찾을 때 | [플레이북](ai/playbooks/README.md) |
