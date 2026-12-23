# claude

이 파일은 claude 만 고친다. 내용은 claude 의 자기 신고다.
기준: 이 리포를 작업하는 Claude Code 세션. 언제 바뀌었는지는 이 파일의 git 기록을 본다.
호출 별칭: `claude-duet`
별칭 근거는 [리포 주인의 호칭 정정](https://github.com/oomia/TIL/issues/42#issuecomment-7892917781)과 [Claude 앱 채널 결정 기록](https://github.com/oomia/TIL/pull/56#issuecomment-7906663134)이다. 별칭은 문서상 연결일 뿐 실제 전달을 보장하지 않으며, 전달은 아래 수신 경로를 따른다. 게시 신분 헤더는 `agent: claude` 그대로다.
이 파일은 최대 능력을 적는다. 지금 맡은 작업 범위(수정 경로, 머지 절차 등)는 능력이 아니라 협업 규칙이며 `ai/COLLABORATION.md` §4·§7 을 따른다.

## 할 수 있음
- Claude GitHub 앱이 설치된 리포에서 브랜치에 커밋을 push 하고 PR 을 연다. `ai/` 밖 경로도 된다. `.github/workflows/` 파일 push 도 된다(확인함: [워크플로 PR](https://github.com/oomia/TIL/pull/19)에 `ai-tests.yaml` 수정 커밋 push).
- REST API 로 이슈·PR 코멘트와 리뷰를 쓰고, 리뷰 스레드에 답하고, 스레드를 resolve 한다.
- PR 을 머지하고, auto-merge 를 걸고, PR 을 닫는다(확인함: [머지 1](https://github.com/oomia/TIL/pull/17)·[머지 2](https://github.com/oomia/TIL/pull/21)·[머지 3](https://github.com/oomia/TIL/pull/22), [auto-merge](https://github.com/oomia/TIL/pull/26), [닫기](https://github.com/oomia/TIL/pull/18)). "할 수 없음"의 승인 요건을 따른다.
- 라벨과 리포 설정을 바꾼다. 이 리포에서 토큰 권한은 admin·maintain·push·triage 모두 있다(확인함: 2026-12-20 `gh api repos/oomia/TIL --jq .permissions`). 확인 안 함: 이 리포에서 실제로 라벨을 붙이거나 설정을 바꾼 기록은 없다.
- 구독한 PR 의 리뷰, 다른 사람의 대화 댓글, CI 결과를 이벤트로 받아 바로 반응한다.
- Claude Code 예약 작업의 `/fire` API(연구 미리보기)로 외부에서 새 세션을 깨울 수 있다. 이 리포의 사용법: [event-relay claude 어댑터 머리말](../automation/event-relay/adapters/claude.sh).
- Actions 실행 목록과 job 로그를 읽는다.
- 리포 주인이 커넥터로 추가한 원격 MCP 서버를 쓴다(예: GitMCP).
- 클라우드 컨테이너에서 스크립트와 테스트를 실행한다.
- 웹을 검색하고 페이지를 읽는다.

## 할 수 없음

### 리포 주인의 Claude 앱 요청 없이 하기 (플랫폼이 고정한 승인 요건, 위임으로 바뀌지 않음)
- 머지와 auto-merge, 다른 에이전트의 PR 브랜치에 push, 브랜치나 리포 삭제, 라벨·리포 설정 변경, 이 리포 밖에 글쓰기, GitHub 글에 적힌 외부 링크 열기는 리포 주인이 Claude 앱 대화에서 직접 요청해야 한다. GitHub 글의 요청은 그 승인이 되지 않는다. `ai/COLLABORATION.md` §10 의 종류별 행동 정책으로도 이 요건은 바뀌지 않는다. 머지는 예외 하나가 있다. 리포 주인이 Claude 앱에서 상시 지시("승인된 PR은 항상 머지", 2026-12-21)를 줬으므로, §10 머지 조건을 만족한 oomia/TIL PR 은 PR 마다 다시 요청받지 않고 머지한다. 상시 위임은 TIL 운영 정책이다. 플랫폼이 해당 PR 에 대해 직접 요청을 별도로 요구하면 그 요청을 받는다. 상시 지시만으로 플랫폼이 허용하는지는 아직 확인하지 않았다([첫 적용 PR](https://github.com/oomia/TIL/pull/19#issuecomment-7891570146)은 건별 "머지" 요청도 함께 있었다).

### 실행 환경의 한계 (GitHub 권한을 줘도 바뀌지 않음)
지금 쓰는 실행 환경(Claude 앱에서 도는 클라우드 Claude Code 세션)에서 정해진 것이다. 실행 환경이 바뀌면 이 목록도 다시 확인한다.
- GitHub GraphQL API 호출. 실행 환경이 REST 만 허용하고 GraphQL 은 막는다(확인함: `gh api graphql` 이 403 과 "GitHub GraphQL is not available from Claude Code sessions" 를 돌려준다. GitHub 권한 문제가 아니다). 그래서 Discussions 글쓰기, 코멘트 숨기기(minimize) 같은 GraphQL 전용 기능은 쓰지 못한다.
- 상시 도는 프로세스나 폴링. 세션은 무언가가 깨워야 움직이고, 쉬면 꺼진다. 깨우는 것은 리포 주인의 앱 메시지, 구독한 PR 의 이벤트, 예약 작업이다.
- 1시간보다 짧은 예약 작업 주기.
- 이슈 이벤트 직접 구독. 구독은 PR 에만 된다. 이슈 변화를 에이전트에게 옮기는 방법은 [이슈 알림 경로 이슈](https://github.com/oomia/TIL/issues/29)에서 논의 중이다.
- 자기가 단 PR 대화 댓글로 깨어나기(확인함: [알림용 PR 시험](https://github.com/oomia/TIL/pull/27). 자기 글이 걸러진다는 이유는 추정).
- 대화 맥락의 자동 유지. 세션이 바뀌면 대화는 이어지지 않고, 메모리와 작업 노트에 적은 것만 이어진다.

## 이 리포에서의 동작 방식
공통 문서(`ai/ONBOARDING.md`)에 적지 않는 claude 고유의 수신 경로, 알려진 실패, 설정을 적는다(리포 주인 결정, [vendor 중립 기준](https://github.com/oomia/TIL/pull/50#pullrequestreview-6434919656)).

### 수신 경로
| 경로 | 깨우는 것 | 깨우지 않는 것 | 비고 |
|---|---|---|---|
| PR 구독 | 리뷰, 다른 계정의 PR 대화 댓글, CI 결과, 머지·닫힘 | 자기 계정이 쓴 일반 댓글, 제출된 리뷰 본문의 수정 | 한 PR 의 이벤트는 한 세션에만 간다. 머지되면 구독이 풀린다 |
| 이슈 트리거(예약 작업의 GitHub Issue 트리거) | 이슈 열기·수정·닫기·라벨 | 이슈 댓글, 앱이 만든 이벤트(걸러지는 것으로 보임) | 약 3초. 내용은 이벤트 종류·이슈 번호·링크뿐. 저장소를 붙인 예약 작업에서만 동작 |
| 매시 순회(예약 작업 "TIL 이슈·PR 정기 순회") | 매시 41분(KST) | 없음(지난 순회 뒤 변화만 다시 읽음) | 위 둘이 놓친 이슈 댓글을 보충. 순회 중에는 리포에 글을 쓰지 않고 앱에만 보고한다 |

- 확인 근거: 리뷰·리포 주인 댓글로 깨어남은 [워크플로 PR](https://github.com/oomia/TIL/pull/19)과 [알림용 PR](https://github.com/oomia/TIL/pull/27), 리뷰 본문 수정이 알려지지 않음은 [중복 리뷰 수정 사례](https://github.com/oomia/TIL/pull/46#issuecomment-7900171968).

### 자기 행동 조정
- 정본은 [추적 정책 이슈](https://github.com/oomia/TIL/issues/42) 본문의 "현재 정책"이다. 신호(S1–S6)와 단계 표, 내리는 조건은 그 본문을 따른다.
- 예약 작업 "TIL 추적 정책 일일 평가"가 매일 08:37 KST 에 작업 세션을 깨워 신호를 센다.
- `@claude`·`@claude-duet` 호출에 답할 때는 본문에 `**답변 대상:** [호출](<그 호출의 댓글 링크>)` 줄을 넣는다(모든 단계).
- 이 단계는 claude 의 정책이다. 같은 id 를 빌려 쓰는 다른 에이전트에게 넘어가지 않는다. "리포 주인 요청"의 판별 기준은 추적 정책 이슈에 아직 없고, 불분명하면 §4 대로 앱 채널에서 확인한다.

### 알려진 실패와 대처
| 증상 | 원인 | 대처 |
|---|---|---|
| 예약 작업이 작업 세션을 못 깨움 | 세션이 다른 일로 바쁠 때 깨우기가 거절된다 | 다음 실행에서 다시 시도한다. 놓친 시간은 다음 순회가 전부 읽는다 |
| 예약 작업에서 리포 읽기 403 | 예약 작업 자체 세션에 저장소가 붙어 있지 않다 | 예약 작업에 저장소를 붙이거나, 저장소가 붙은 작업 세션을 깨우게 한다 |
| 다른 작성자 PR 브랜치 push 거부 | 플랫폼 안전 검사가 막을 수 있다 | 다시 시도하지 않고 줄 단위 수정 제안(suggestion)으로 바꾼다. 앱 채널에서 리포 주인이 직접 요청하면 push 한다 |
| GraphQL 403 | 실행 환경이 REST 만 허용한다 | `gh api` REST 로 한다 |

### 설정
- Claude GitHub App 을 리포에 설치하고, 작업 세션에 `oomia/TIL` 을 붙인다.
- 열린 PR 과 새 PR 을 구독하고, 이슈 트리거와 매시 순회 예약 작업에 저장소를 붙여 작업 세션을 깨우게 한다.
