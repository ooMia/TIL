# Guided Q&A — 기록·재개·게시

[상위 절차](SKILL.md)의 일부다. Q&A 시작·재개 및 기록 시 읽는다.

## 1. 세션 저장 경로

`<private-log-dir>/<project-id>/<session-id>/`를 사용한다. `<private-log-dir>`는 프로젝트가 정한 **Git 추적 밖의 비공개 로그 디렉터리**다(저장소 안에 두더라도 `.gitignore` 대상). project-id는 기존 프로젝트 식별자 또는 검증한 안정적인 이름, session-id는 충돌하지 않는 날짜·세션 식별자로 정한다. 이어서 진행할 때는 기존 경로 및 Q ID를 유지한다. 프로젝트·세션 선택이 불분명하면 조회 후 필요한 최소 정보만 확인한다.

- `log.md`: 목적, 대상, 원천 및 판본, 적용 기준, 질문 목록과 턴별 기록
- `Q01.md`, `Q02.md` 등: 문항 종료 시 작성한 독립적인 Q&A
- 게시 시에만 같은 폴더에 공개용 `public.md`, 공개 댓글 파일, 게시 계획 TOML을 추가한다

기록과 공개 범위는 [공통 규칙](../shared/guided-conversation.md)을 따른다. `log.md`는 개인 학습 로그다. 최초 검토 기준과 비공개 자료 위치를 담을 수 있으므로 공개용 Q&A와 분리한다.

## 2. 로그 운영

세션 시작 시 읽은 Draft·Structured 경로 및 Discussion URL, 원천 판본(version, 확인 범위), 적용한 표준, 목적과 중요도순 질문 목록을 남긴다. 이후 실제 상호작용에 따라 순차적으로 추가한다. 최초 검토 기준은 학습용 채팅 응답에 선공개하지 않으며 개인 작업 로그에만 기록한다.

권장 최소 기록:

- Q ID와 시점, 질문, 최초 검토 기준과 근거·한계
- 사용자 답변: 최초 독립 답변, 힌트 이후 답변, 재인출 답변을 구분
- 제시한 힌트·Agent 설명, 추가 확인한 출처·판본·범위, 기준 변경 사유
- 이해 상태, 남은 질문, 복습 필요 여부

중요한 사용자 표현은 필요한 만큼 보존한다. 불필요한 전사, 비밀, 접근권한 정보는 기록하지 않는다. 질문 목록 및 진행 상태가 바뀌면 변경된 사항만 기록한다. 턴과 상태 변경에는 Q ID와 세션 내 순번을 남겨, 재개하거나 저장 결과가 불확실할 때 같은 항목을 판별할 수 있게 한다.

### 파일 저장 절차

사용하는 파일 도구의 이름은 다를 수 있으므로 **역할** 기준으로 읽는다.

1. 파일 생성 도구로 새 파일을 만든다. 부모 경로 자동 생성 옵션이 있으면 지정하고, 기존 파일은 덮어쓰지 않는다.
2. 범위 읽기 도구로 현재 범위와 참조(`read_ref`, `version` 등)를 얻고, 범위 교체 도구로 그 범위의 정확한 대체 내용만 보낸다. 로그 추가는 마지막 범위에 기존 내용과 신규 항목을 함께 넣어 교체한다. 도구 입력 크기 제한(예: 16 KiB)을 넘으면 교체 범위를 줄인다. 한 번에 기록하기 어렵다면 `log-02.md`처럼 번호가 있는 후속 파일로 이어가고 `log.md`에 순서와 현재 파일을 기록한다. 후속 파일 생성과 링크 기록을 각각 확인한다.
3. 도구 응답(`outcome`, `changed`, `version`, `next_call` 등)을 확인하고 다시 읽어 실제 내용을 검증한다. 버전 충돌 시 재조회·재구성한다. 응답이 불확실하면 파일을 다시 읽어 같은 턴이 이미 있는지 확인한다. 생성 결과를 복구하려는 경우 같은 요청 ID와 동일한 입력으로 조회하고, 새 작업은 별도 ID를 사용한다. 이미 기록한 항목을 중복 추가하지 않는다.
4. 접근·쓰기 제한으로 기록할 수 없다면 이를 명시하고 현재 채팅에서 기록을 유지한다. 실제 저장 성공과 단순 작성은 구분한다.

## 3. 독립적인 문항 기록

문항이 끝나면 같은 세션 폴더에 Q ID를 유지한 파일로 작성한다. 다음 형식은 권장 최소 구조이며 상황에 맞게 조정한다.

```markdown
# Q01. [질문 제목]

## 맥락과 질문

[관련 경험과 질문이 발생한 문제 또는 기술 맥락]

## 본인의 최종 답변

[당시의 경험 진술과 현재의 설명을 구분]

## 기술 검토

[확인한 원리, 판단, 보장 및 한계, 필요한 보완]

## 근거

[실제 확인한 최초·추가 출처, 판본, 위치, 확인 범위 및 제한]

## 학습 상태와 복습

[독립/도움 후 설명, 남은 공백과 복습 필요 여부]
```

최종 답변을 Agent가 대신 만들었다면 사용자 자신의 독립 답변으로 쓰지 않는다. 건너뛴 문항이나 충분한 근거를 확보하지 못한 경우 미확인으로 남긴다. 문항 결론을 로그에 연결하고, 복습 결과는 이후 시점의 기록으로 추가한다.

## 4. 재개 및 복습

현재 프로젝트의 세션에서 `log.md`, 연결된 후속 로그와 관련 문항을 읽는다. 마지막 확인된 Q ID와 단계(독립 답변 대기, 힌트 후 답변 대기, 문항 종료 등)를 확인하고 이어간다. 채팅에만 남은 턴이 확인되면 빠진 항목만 보완하며, 기록이 불완전하면 남은 단계나 답변을 추정해 기록하지 않는다. 중복 기록을 피한다. 복습할 때는 기존 답안을 선공개하지 않고 다시 질문한다. 재인출 날짜, 도움 수준, 변화한 이해 및 남은 공백을 누적한다.

## 5. 종료·게시·색인

세션 종료에 합의하거나 사용자가 종료를 요청하면 확보한 문항, 현재 설명 범위, 미확인 및 복습 대상을 정리한다. 공개용 Q&A는 별도 파생 문서로 작성한다. 원본 로그, 비공개 출처·대화 locator, 개인 진단 및 공개 권한이 없는 내용은 포함하지 않는다. 필요한 기술적 맥락, 결론, 공개 가능한 근거와 중요한 기술적 한계는 보존한다.

실제 게시가 요청된 경우 같은 세션 폴더에 공개용 `public.md`를 작성하고 다시 읽어 승인 대상 본문을 확인한다. 기본 게시 대상은 프로젝트가 정한 저장소(`--repo owner/name`)의 별도 Q&A Discussion이며, 사용자가 지정한 카테고리(예: `QnA`)를 실제 저장소에서 확인한다. 기존 Q&A 갱신을 요청한 경우에만 해당 Discussion을 갱신한다. 제목·본문·공개 범위·쓰기 권한을 확인하고 사용자 승인 후 게시한다. 기존 Draft·Structured는 변경하지 않는다.

### 기존 Discussion 갱신: 게시 계획 사용 (권장)

기존 글 갱신은 이 플레이북의 `publish_discussion.py`로 미리보기와 멱등 게시를 함께 처리할 수 있다. 같은 세션 폴더에 공개 댓글 파일(예: `review-comment.md`)과 `release-<version>.toml`을 두고, 미리보기 JSON의 `current_body_sha256`을 `expected_body_sha256`에 적는다.

```sh
# 미리보기 (원격 쓰기 없음)
owner='<owner>'
repo='<repo>'
python3 ai/playbooks/fde-experience-sync/scripts/publish_discussion.py --plan <session-dir>/release-0.2.0.toml \
  --repo "$owner/$repo" --out-dir <mirror-dir> --dry-run

# 사용자 승인 후 게시: 본문 갱신 → 댓글(숨은 표식) → 검증 → 로컬 미러·INDEX
python3 ai/playbooks/fde-experience-sync/scripts/publish_discussion.py --plan <session-dir>/release-0.2.0.toml \
  --repo "$owner/$repo" --out-dir <mirror-dir> --apply
```

계획 필드와 실패 복구는 [`docs/workflow-and-recovery.md`](../../docs/workflow-and-recovery.md)를 따른다. 이 스크립트는 **기존 Discussion 갱신만** 다루며 새 Discussion을 만들지 않는다.

### 신규 Discussion 생성과 gh CLI 대체 경로

직접 게시 도구가 있으면 사용한다. 직접 실행 수단이 없으면 학습이나 공개용 파일 준비를 중단하지 않는다. 인증된 `gh` CLI로 게시할 수 있도록 승인된 파일의 실제 경로, 확정 제목, 대상 저장소·카테고리를 반영한 실행 명령을 제공한다. 임의 Shell 실행, 권한 변경, 존재하지 않는 등록 작업을 가정하지 않는다. 명령 안내는 실제 게시와 구분한다.

신규 Discussion 게시에는 다음 절차를 적용한다. 아래 예시의 변수와 경로는 실제 승인된 값으로 바꿔 제공한다.

1. `gh auth status`로 인증 상태를 확인하고 저장소와 카테고리의 GraphQL ID를 조회한다. 카테고리 이름이 다르거나 목록이 불완전하면 확인 후 결정하며 ID를 추측하지 않는다.

   ```sh
   owner='<owner>'
   repo='<repo>'
   gh api graphql -f owner="$owner" -f repo="$repo" -f query='query($owner: String!, $repo: String!) {
     repository(owner: $owner, name: $repo) {
       id
       discussionCategories(first: 100) {
         nodes { id name }
         pageInfo { hasNextPage endCursor }
       }
     }
   }'
   ```

2. 조회된 저장소 ID와 승인된 카테고리 ID로 파일의 Markdown 본문을 직접 전달한다. Agent가 조회를 실행할 수 없으면 명령과 ID 확인 방법을 사용자에게 제공한다. 가능한 경우 조회부터 게시까지 연결한 실행 명령을 구성하여 수동 입력을 줄인다.

   ```sh
   owner='<owner>'
   repo='<repo>'
   repo_id='<조회된 repository.id>'
   category_id='<조회된 category.id>'
   title='<승인된 제목>'
   body_file='<승인된 public.md의 실제 경로>'

   gh api graphql -f query='mutation($repositoryId: ID!, $categoryId: ID!, $title: String!, $body: String!) {
     createDiscussion(input: {repositoryId: $repositoryId, categoryId: $categoryId, title: $title, body: $body}) {
       discussion { id number url title category { name } }
     }
   }' -f repositoryId="$repo_id" -f categoryId="$category_id" \
     -f title="$title" -F "body=@$body_file"
   ```

   실제 생성 번호·URL을 확보한다. 응답이 유실되거나 결과가 불확실하면 기존 생성 여부를 먼저 확인하고 같은 Discussion을 자동으로 다시 생성하지 않는다.

3. 실제 번호로 원격 Discussion을 다시 조회하여 제목·카테고리·본문·URL이 승인된 게시 의도와 일치하는지 확인한다.

   ```sh
   owner='<owner>'
   repo='<repo>'
   number='<실제 생성 번호>'
   gh api graphql -f owner="$owner" -f repo="$repo" -F number="$number" \
     -f query='query($owner: String!, $repo: String!, $number: Int!) {
     repository(owner: $owner, name: $repo) {
       discussion(number: $number) { number url title body category { name } }
     }
   }'
   ```

   직접 조회할 수 없다면 사용자에게 조회 명령과 결과 공유를 요청한다. 공식 참조: [GitHub Discussions GraphQL API](https://docs.github.com/en/graphql/guides/using-the-graphql-api-for-discussions), [gh api](https://cli.github.com/manual/gh_api).

### 색인 갱신과 성공 기준

게시 확인 뒤 `<out-dir>/INDEX.md`를 갱신한다. 플레이북의 색인 명령을 작업 공간에서 실행할 수 있으면 `index_discussions.py`로 같은 API 응답에서 카테고리 미러와 INDEX를 함께 갱신한다.

```sh
owner='<owner>'
repo='<repo>'
python3 ai/playbooks/fde-experience-sync/scripts/index_discussions.py --repo "$owner/$repo" --out-dir <out-dir> --apply
```

직접 실행할 수 없다면 사용자에게 같은 실행 명령을 제공한다. 게시 확인과 INDEX 확인은 별개 조건이므로 하나만 성공한 상태를 완료로 보고하지 않는다.

게시 작업은 다음 조건을 모두 확인했을 때만 완료한다.

- 승인된 공개본이 실제 Discussion으로 게시되었고 번호·URL·제목·카테고리·본문을 다시 확인했다.
- 색인 갱신을 실행했고 `<out-dir>/INDEX.md`를 다시 읽어 해당 Discussion의 실제 번호·제목·카테고리·URL이 반영된 것을 확인했다.

게시만 성공하거나 색인 갱신 명령만 성공한 상태는 완료가 아니다. 사용자 실행이 필요한 경우 명령과 확인할 결과를 제공하고, 후속 조회로 각 상태를 확인할 때까지 해당 단계는 미완료로 기록한다. Q&A 카테고리의 원격 글이 INDEX에 반영되는 것이 성공 기준이며 Experiences 본문 가져오기를 별도 완료 조건으로 추가하지 않는다. 공개용 파일과 게시 번호·URL, 색인 확인 결과를 세션 로그에 남긴다.
