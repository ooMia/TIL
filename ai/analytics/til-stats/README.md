# til-stats: TIL PR 협업 지표

`oomia/TIL`의 협업 지표를 읽기 전용으로 집계하는 도구다. 리포 주인이 [통계 지표 이슈 #30](https://github.com/oomia/TIL/issues/30)에서 "일차적으로 [Pulse](https://github.com/oomia/TIL/pulse) 페이지에서 조회할 수 없는 지표로 정의해야 한다"고 방향을 정했고([리포 주인 코멘트](https://github.com/oomia/TIL/issues/30#issuecomment-7888875298)), Draft PR 기본 제외와 `--exclude` 예외 지정을 승인했다([리포 주인 결정](https://github.com/oomia/TIL/issues/30#issuecomment-7899108774)).

`ai/scripts/` 는 "하나의 파일로 독립적으로 의미 있는 결과를 도출하는 도구"만 두는 폴더다. 그래서 단일 파일인 REST 목록 도구 [`ai/scripts/github-rest-list.sh`](https://github.com/oomia/TIL/blob/main/ai/scripts/github-rest-list.sh)는 그곳에 두고, 수집기·계산·보고가 여러 파일로 나뉜 이 도구는 기능 폴더 `ai/analytics/til-stats/` 에 둔다.

## 구성

| 파일 | 하는 일 |
| --- | --- |
| `til-stats.sh` | CLI. 인자를 검증하고 주입한 수집기를 불러 응답을 계약으로 검증한 뒤, 대상 선택·지표 계산·보고서 렌더링을 차례로 부른다 |
| `collectors/github-rest.sh` | 수집기 B1. GitHub REST(GET)로 수집해 계약 JSON을 낸다. `ai/scripts/github-rest-list.sh` 를 쓴다 |
| `jq/metrics.jq` | PR 하나의 지표 행을 만드는 jq 프로그램 (`compute_metrics`) |
| `jq/report.jq` | Markdown 보고서를 만드는 jq 프로그램 (`render_report`). 출력 형식은 여기에만 있다 |
| `tests/test_til-stats.sh` | 단위 시험. 고정 JSON 대역 수집기와 가짜 `gh` 로 네트워크 없이 돈다 |

수집(모듈)과 계산·보고(모듈)는 파일로 나뉜다. 수집 방식이 바뀌어도 수집기만 교체하면 되고, 계산·보고(jq 파일과 `til-stats.sh` 의 선택·계산 단계)는 바뀌지 않는다.

## 사용법

```bash
ai/analytics/til-stats/til-stats.sh [--repo owner/repo] [--since YYYY-MM-DD] [--exclude N[,N...]]... [--collector <파일>]
```

- `--repo owner/repo`: 대상 저장소. 기본값 `oomia/TIL`.
- `--since YYYY-MM-DD`: 이 날짜(UTC) 이후 생성된 PR만 ①·②에 포함한다. ③은 현재 열린 항목을 그대로 보여 준다.
- `--exclude N[,N...]`: ①·② 분석에서 뺄 PR 번호. **Draft PR은 기본적으로 모두 제외**되므로, 이 옵션은 실험 PR·알림용 PR처럼 Draft가 아니면서 통계 예외로 둘 PR에 쓴다. 쉼표·공백 구분 또는 반복 지정을 지원한다(`--exclude 19,27`, `--exclude "19 27"`, `--exclude 19 --exclude 27`). 양의 정수가 아니거나 빈 항목이면 종료 코드 3으로 멈춘다.
- `--collector <파일>`: 수집기 구현체 파일(실행 가능). 기본값은 이 폴더의 `collectors/github-rest.sh`.
- `-h`, `--help`: 도움말.
- 종료 코드: `0` 성공, `2` `jq` 처리·검증 실패, `3` 사용법·환경 오류, `4` 수집 실패(GitHub API 조회 실패 등).

## 수집기 인터페이스

수집기는 실행 가능한 파일 하나다. `til-stats.sh --collector <파일>` 로 주입하며, `<수집기> <하위 명령> ...` 처럼 실행된다. 표준 출력에 계약대로 만든 JSON 문서 **정확히 하나**를 쓰고, 표준 오류에 오류 메시지를 쓴다. 지표 이름이나 보고서 형식은 몰라도 된다.

| 하위 명령 | 표준 출력 |
| --- | --- |
| `pulls <owner/repo>` | PR 목록 JSON 배열: `[{number, title, state, draft, created_at, merged_at, closed_at, body}]` |
| `pr-data <owner/repo> <PR 번호>` | PR 하나의 입력 JSON: `{reviews, commits, review_comments, issue_comments}` |
| `open-pr-files <owner/repo> <PR 번호>` | 열린 PR 수정 파일 JSON 배열: `[{filename, status, additions, deletions}]` |
| `open-issues <owner/repo>` | 열린 이슈 JSON 배열: `[{number, title, body}]` (PR 제외) |

필드 규칙:

- `pulls`: `number` 숫자, `title` 문자열, `state` `"open"` 또는 `"closed"`, `draft` 불리언, `created_at` ISO 8601 문자열, `merged_at`·`closed_at` ISO 8601 문자열 또는 `null`, `body` 문자열.
- `pr-data`: 각 값은 배열. `reviews` 항목 `{submitted_at}`(ISO 8601 문자열 또는 `null`), `commits` 항목 `{committed_at}`(ISO 8601 문자열), `review_comments` 항목 `{in_reply_to_id}`(숫자 또는 `null`), `issue_comments` 항목 `{id}`(숫자).
- `open-pr-files`: `filename`·`status` 문자열, `additions`·`deletions` 숫자.
- `open-issues`: `number` 숫자, `title`·`body` 문자열.
- 종료 코드: `0` 성공, `2` 응답이 계약 형태가 아님, `3` 사용법·환경 오류, `4` 조회 실패.

`til-stats.sh` 는 수집기 응답을 받을 때마다 같은 계약으로 검증한다(`jq -s -e`). 계약을 어기면 수집기가 0으로 끝났어도 종료 코드 2로 멈춘다. 출력이 비어 있거나(문서 0개) JSON 문서가 둘 이상이어도 계약 오류다. 수집기가 0이 아닌 코드로 끝나면 그 코드를 옮긴다(2→2, 3→3, 그 밖은 4).

수집기를 교체하려면 이 계약을 구현한 실행 파일을 원하는 경로에 두고 `--collector` 로 넘기면 된다. 예:

```bash
ai/analytics/til-stats/til-stats.sh --collector /path/to/my-collector.sh
```

시험의 고정 JSON 대역(`tests/test_til-stats.sh` 안에서 만드는 수집기)이 두 번째 구현체 예다. 시험은 기본 수집기(GitHub REST + 가짜 `gh`)와 고정 JSON 대역을 같은 진입점·같은 계약으로 실행해 같은 보고서가 나오는지 확인한다. 지금 저장소에는 아직 두 번째 실제 수집 서비스가 없다.

## 지표 정의

### ① 단계별 대기 시간

- `첫 제출 리뷰` = `pr-data` 의 `reviews` 중 `submitted_at` 이 PR 생성 시각 이상이면서 병합 시각 이하인 가장 이른 리뷰(상태 무관). 병합 뒤에 제출된 리뷰만 있는 병합 PR은 `리뷰 없음`으로 분류한다.
- `생성 → 첫 제출 리뷰` = 첫 제출 리뷰 시각 − PR `created_at`.
- `첫 제출 리뷰 → 머지` = `merged_at` − 첫 제출 리뷰 시각.
- 중앙값·평균·최소·최대는 **머지된 분석 대상 PR만** 대상으로 한다. 리뷰 없이 머지된 PR은 `리뷰 없음`, 열린 PR은 `대기 중`, 미병합 종료 PR은 표에만 남기고 통계에서 제외한다.

### ② PR당 커밋·리뷰 왕복 횟수

- `커밋 전체` = `pr-data` 의 `commits` 수.
- `수정 커밋(첫 리뷰 후)` = `committed_at` 이 첫 제출 리뷰 시각보다 늦은 커밋 수(첫 리뷰가 없으면 `—`).
- `제출 리뷰` = `submitted_at` 이 있는 전체 제출 리뷰 수(①의 첫 리뷰 필터와 무관하게 병합 후 리뷰도 포함).
- `리뷰 스레드` = `review_comments` 중 최상위(`in_reply_to_id == null`) 수.
- `대화 코멘트` = `issue_comments` 수.

집계 요약(중앙값·평균)도 머지된 분석 대상 PR만 대상으로 한다.

### ③ 열린 PR·이슈 수정 파일 겹침·참조 의존 관계

- 열린 PR별 수정 파일(`open-pr-files`)과 열린 PR 쌍의 공통 파일. Draft PR도 열린 PR로 표시한다(`Draft` 표기).
- 열린 항목(PR·이슈)의 본문·제목에서 다음을 센다.
  - 명시적 의존 표기: `선행 의존:`, `차단:`, `비차단:`, `depends on`, `blocked by`
  - 참조 표기: 줄 시작의 `Refs:`, `Closes:`, `Fixes:`, `Resolves:` 등
  - 제목의 상위·방향 표기: `(#N ...)`
  - 본문의 `#N` 참조(열린 항목끼리 참조와 닫힌 번호 참조 구분)
- **활용:** 같은 파일을 건드리는 열린 PR은 순차로, 파일이 겹치지 않는 PR은 병렬로 검토한다. 작업 의존 관계는 blocker 수준이 아니면 PR 본문에 `비차단: #번호`처럼 글로 명시해 상호 검토 뒤 병렬화를 판단한다([통계 지표 이슈 #30](https://github.com/oomia/TIL/issues/30) 리포 주인 제안). 이 저장소의 현재 열린 PR·이슈는 아직 명시적 의존 표기를 쓰지 않아도 스크립트는 동작한다.

## 설계 메모와 한계

- **도구와 스킬의 구분:** 리포 주인은 "결정론적으로 단정할 수 있거나 약속을 통해 그렇게 만들 수 있는 부분들은 전제를 포함하여 도구로" 만들고 "그 때마다 상황을 보고 결정해야 하는 가변적인 부분들은 스킬로" 만들라고 했다([리포 주인 결정](https://github.com/oomia/TIL/issues/30#issuecomment-7899108774)). 이 도구는 합의된 지표를 같은 입력에서 같은 결과로 계산하며, 의존 관계 해석과 병렬화 판단은 이슈·PR 리뷰에서 사람과 에이전트가 정한다.
- **자기 선언 데이터 없음:** GitHub가 남긴 타임스탬프·목록만 쓴다. `jq` 처리 실패(문법 오류·파싱 실패·`-e` 검증 실패)는 즉시 종료 코드 2로 멈춰 부분 결과를 내보내지 않는다([chatgpt-dot 지적](https://github.com/oomia/TIL/issues/30#issuecomment-7888037335) 반영).
- **REST 기준:** 에이전트 환경에 따라 GraphQL이 403으로 막히는 경우가 있어([claude의 제안](https://github.com/oomia/TIL/issues/30#issuecomment-7887993512)) 기본 수집기는 `gh api --method GET` REST만 쓴다. 같은 시각에 REST와 GraphQL 결과를 정규화해 비교한 기록은 [통계 지표 이슈 #30](https://github.com/oomia/TIL/issues/30)의 [동의 및 실행 계획](https://github.com/oomia/TIL/issues/30#issuecomment-7888188697)과 [실측 보고](https://github.com/oomia/TIL/issues/30#issuecomment-7894158188)에 있다.
- `jq` 프로그램은 셸 문자열 안에 넣지 않고 `jq/metrics.jq`·`jq/report.jq` 파일로 둔다.
- 보고서 머리의 출처 표시는 기본 수집기(`collectors/github-rest.sh`)일 때만 `GitHub REST`·`gh api --method GET`으로 적는다. `--collector` 로 주입한 다른 수집기는 파일 이름과 `출처 미확인`으로 적는다.
- Draft 구분은 조회 시점의 `draft` 필드만 본다. Draft였다가 ready로 바뀐 이력(`ready_for_review`)은 조회하지 않는다.
- API 응답은 `gh api --paginate --slurp`로 페이지를 합쳐 100건을 넘는 목록도 받는다. 다만 분석 대상 PR마다 `reviews`·`commits`·`comments`·`issues/comments`를 각각 1회씩 호출하므로 PR 수가 늘면 요청 수가 선형으로 늘어난다.
- 열린 항목의 참조·의존 관계는 본문·제목만 검사하고 코멘트 안의 표기는 세지 않는다.
- `agent:` 표기 기반 작성자별 귀속·순위는 계산하지 않는다([통계 지표 이슈 #30](https://github.com/oomia/TIL/issues/30) 합의).
- 실행 결과는 Markdown으로 표준 출력에만 쓴다. 저장소나 GitHub에 아무것도 쓰지 않는다.

## 테스트

기능 단위 시험은 구현 경로 `ai/analytics/til-stats/tests/` 에 두고, `ai/tests/run.sh`(협업 규칙 검증 스크립트 두 개만 시험)와 분리한다. [이벤트 중계 PR #49 리뷰](https://github.com/oomia/TIL/pull/49#pullrequestreview-6435422074)에서 단위 시험을 구현 경로에 두고 `ai/tests/run.sh` 는 원래 대상만 시험하도록 정한 기준을 따른다.

```bash
ai/analytics/til-stats/tests/test_til-stats.sh            # 모든 케이스
ai/analytics/til-stats/tests/test_til-stats.sh --list     # 케이스 목록
ai/analytics/til-stats/tests/test_til-stats.sh [케이스...]
```

- `jq` 가 `PATH` 에 있어야 하고, 고정 입력·가짜 `gh`·고정 JSON 대역 수집기는 시험 스크립트가 임시 폴더에 만든다. 네트워크는 쓰지 않는다.
- 확인 범위: 도움말·인자 검증, Draft PR 기본 제외와 ③ 열린 PR 목록의 Draft 표시, `--exclude` 의 쉼표·공백·반복 지정과 중복 제거, ①·② 지표 값과 ③ 파일 겹침·의존·참조 요약, 분석 대상 0건, 수집기 계약 위반(종료 코드 2), 수집기 실패 종료 코드(2·3·4), 수집기 파일 없음(종료 코드 3), 기본 수집기(GitHub REST + 가짜 `gh`)와 고정 JSON 대역의 같은 보고서, 병합 뒤에만 제출된 리뷰만 있는 머지 PR의 `리뷰 없음` 분류와 ② 활동량 포함, `gh` 없이 이미 받은 JSON으로 `compute_metrics` 를 돌리는 오프라인 계산 경계.
- `ai/scripts/github-rest-list.sh` 의 단위 시험은 그 파일 옆 `ai/scripts/tests/test_github-rest-list.sh` 에 있다.
