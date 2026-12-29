# GitHub Projects v2를 Nushell로 관리하기

프로젝트 번호와 소유자를 받아 [ghp 모듈](scripts/ghp.nu)이 필드와 항목 ID를 조회한다. 같은 Issue나 Draft에 다시 실행하면 기존 항목의 지정한 필드만 갱신한다. Rust 빌드나 플러그인 설치는 필요 없다.

## 준비

Nushell 0.118과 `gh project`를 지원하는 GitHub CLI가 필요하다. `gh auth status`로 대상 호스트와 계정을 확인한다. 조회에는 프로젝트 읽기 권한, 변경에는 쓰기 권한이 필요하다. OAuth 범위는 각각 `read:project`, `project`다. 비공개 항목은 원본 저장소에도 접근할 수 있어야 한다.

저장소 루트에서 아래 자리표시자를 바꾼다. 처음에는 목록만 조회해서 소유자와 번호를 확인한다.

```nu
use ai/playbooks/github-projects/scripts/ghp.nu *
let num = ('<PROJECT_NUMBER>' | into int)
let owner = '<OWNER>'
ghp list $num $owner --limit 100
```

## 네 가지 함정

| 증상 | 처리 |
| --- | --- |
| `Repo`가 예약어와 충돌한다 | 기본 `Repository`를 그대로 읽는다. 두 이름 모두 사용자 필드 쓰기를 차단한다. |
| 번호와 필드명으로 `item-edit`가 실패한다 | `view`에서 프로젝트 ID, `field-list`에서 필드와 옵션 ID, 항목 응답에서 프로젝트 항목 ID를 가져온다. `PVT*` ID 대신 Issue 번호나 `content.id`를 넘기지 않는다. |
| `item-create` 재실행 시 Draft가 늘어난다 | Draft만 골라 제목 전체를 대소문자까지 비교한다. Issue는 URL에서 쿼리·앵커·마지막 슬래시를 빼고 비교한다. 일치 항목이 여럿이면 중단한다. |
| 기본 `--limit 30` 때문에 기존 항목이 안 보인다 | 모든 목록 호출에 제한을 명시한다. 표시 기본값은 100이다. 변경 전에는 100개부터 읽고 `totalCount`가 더 크면 전체 크기로 다시 읽는다. 건수가 맞지 않으면 쓰지 않는다. |

## 필드 계약과 사용 순서

| 이름 | 형식 | 기본 동작 |
| --- | --- | --- |
| WorkID | TEXT | 작업 식별자를 문자열로 저장한다. 중복 판정 키로 쓰지 않는다. |
| Track | SINGLE_SELECT | 생성 시 기본 선택지는 `General`이다. |
| Agent | SINGLE_SELECT | 생성 시 기본 선택지는 `Unassigned`다. |
| Repository | 기본 필드 | 연결된 Issue의 저장소를 표시한다. Draft에서는 비어 있을 수 있다. |

```nu
ghp ensure-fields $num $owner --tracks [General Core] --agents [Unassigned Review]
ghp add-issue $num $owner '<ISSUE_URL>' --fields {WorkID: 'W-01', Track: Core}
ghp upsert-draft $num $owner '<TITLE>' --fields {Agent: Review}
ghp list $num $owner
```

`ensure-fields`는 없는 필드만 만들고 생성한 이름을 반환한다. 기존 선택지는 변경하지 않는다. 옵션은 쉼표 없는 이름으로 정한다. 필드와 옵션 이름은 대소문자까지 맞춘다. 필드·옵션·ID가 없으면 해당 이름을 표시하고 항목을 만들기 전에 멈춘다. `gh`가 일반 필드를 모두 `ProjectV2Field`로 표시하므로 기존 WorkID의 실제 TEXT 형식은 화면에서 확인한다.

추가·갱신 명령은 항목 ID를 반환한다. 제목을 바꾸면 새 Draft로 취급한다. 여러 작업자가 동시에 같은 키로 생성하지 않도록 순차 실행한다. 필드별 쓰기는 별도 요청이므로 중간에 실패하면 목록을 확인하고 같은 키로 재실행한다. 접근 제한으로 항목 내용이 비어 있으면 권한을 확인한 뒤 다시 시도한다.

## 삭제 전 확인

```nu
ghp remove $num $owner '<TITLE>'
ghp remove $num $owner '<ITEM_ID>' --dry-run
```

기본값은 미리보기다. 제목이나 ID가 정확히 하나와 일치해야 한다. 결과의 ID·제목·유형을 확인하고 삭제 승인을 받은 뒤에만 `ghp remove $num $owner '<ITEM_ID>' --apply`를 실행한다. 연결된 Issue는 프로젝트에서만 빠진다. Draft는 원본이 프로젝트 안에 있으므로 필요한 내용을 먼저 보존한다.

## 오프라인 검사

저장소 루트에서 실행한다. `--ide-check` 출력 중 `hint`는 타입 힌트이며 `diagnostic`이 없어야 한다. [테스트](tests/test_ghp.nu)는 임시 디렉터리만 PATH에 두고 가짜 gh의 호출 인자와 쓰기 횟수를 검사한다. 실제 인증이나 프로젝트가 필요 없다.

```nu
nu -n --ide-check 100 ai/playbooks/github-projects/scripts/ghp.nu
nu -n --ide-check 100 ai/playbooks/github-projects/tests/test_ghp.nu
nu -n ai/playbooks/github-projects/tests/test_ghp.nu
```
