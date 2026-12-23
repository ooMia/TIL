# 동기화·게시 워크플로와 실패 복구

이 문서는 `scripts/`의 세 스크립트가 공유하는 운영 원칙을 정리한다. 모든 명령은 저장소 루트에서 실행하고 `owner/repo`는 실제 대상 저장소로 바꾼다. 특정 프로젝트·판본 번호·로컬 경로를 전제하지 않는다.

## 1. 준비물과 경계

- Python 3.11+ (`tomllib`), `PyYAML`, `git`, 인증된 `gh` CLI.
- `gh api graphql`을 직접 쓴다. `gh discussion` 확장이나 특정 MCP 서버에 의존하지 않는다.
- 원격 쓰기는 `publish_discussion.py --apply`에서만 발생한다. 동기화·색인 스크립트는 읽기 전용이다.
- 개인 학습 로그·초안·비공개 근거는 Git 추적 밖의 비공개 디렉터리에 둔다. 공개 저장소에는 검토된 공개본과 색인만 둔다.

## 2. 원격 문서를 로컬에서 읽기

```sh
S=ai/playbooks/fde-experience-sync/scripts
python3 $S/import_experiences.py discussions --repo owner/repo --out-dir experience/github --apply
```

| 대상 | 가져오는 본문 | `INDEX.md` |
| --- | --- | --- |
| `experiences` 또는 대상 생략 | Experiences | 전체 카테고리 |
| `qna` | QnA | 전체 카테고리 |
| `discussions` | Experiences + QnA (`--categories`로 조정) | 전체 카테고리 |

- `--number 9`처럼 번호를 지정하면 본문 동기화만 해당 번호로 한정한다. `INDEX.md`는 같은 API 응답의 전체 Discussion 목록을 유지한다.
- `--dry-run`(기본)은 파일·디렉터리를 생성하지 않는다. 미리보기의 로컬 링크도 실제 존재하는 일반 파일만 가리킨다.
- 본문은 `<out-dir>/<번호>.md`, 색인은 `<out-dir>/INDEX.md`에 저장된다.
- 이전 동기화 후 로컬 본문이 바뀌었다면 덮어쓰지 않고 `conflict`로 보고한다(종료 코드 1). 원격에서 사라진 문서도 자동 삭제하지 않는다.
- 오류나 페이지 누락, 중복 번호, 예상과 다른 Discussion URL, 라벨 페이지 누락을 정상적인 빈 목록으로 취급하지 않는다. 전체 응답을 먼저 검증한 뒤에만 파일을 쓴다.

### 원문과 로컬 메타데이터

원문에 frontmatter가 없어도 가져온다. 로컬 사본의 YAML `github` 필드는 동기화 메타데이터이며 원격 글에 요구하는 frontmatter가 아니다. 게시용 본문은 가져온 `<out-dir>/<번호>.md`가 아니라 검토된 공개본을 사용한다.

## 3. 템플릿 사본 동기화

```sh
S=ai/playbooks/fde-experience-sync/scripts
python3 $S/import_experiences.py templates --templates-repo owner/repo \
  --templates-checkout .template-checkout --templates-dir templates --apply
```

- 템플릿 체크아웃이 없으면 `--apply`가 `discussions/`만 sparse-checkout으로 clone한다.
- 체크아웃은 `origin` URL이 `--templates-repo`의 `https://github.com/owner/repo.git`과 같고 `main` 브랜치이며 작업 트리가 clean이어야 한다.
- `git pull --ff-only` 뒤 `HEAD`와 `FETCH_HEAD`가 다르면(로컬 커밋이 있으면) 중단하고 사본을 갱신하지 않는다.
- `templates-dir`의 로컬 수정은 비교 대상(`before`)과 같을 때만 갱신한다. 다르면 `conflict`로 보고하고 보존한다.

## 4. 게시 계획과 미리보기

게시는 기존 Discussion 하나를 대상으로 한다. 계획 파일(TOML)과 같은 폴더에 공개 본문·공개 댓글 파일을 둔다.

```sh
S=ai/playbooks/fde-experience-sync/scripts
python3 $S/publish_discussion.py --plan path/release.toml \
  --repo owner/repo --out-dir experience/github --dry-run
```

계획 필드는 정확히 다음 8개다.

| 필드 | 검증 |
| --- | --- |
| `version` | `0.2.0` 같은 릴리스 판본 형식 |
| `repository` | `owner/name`. `--repo`와 다르면 원격 조회 전에 거부 |
| `number` | 양의 정수. 기존 Discussion 번호 |
| `category` | 원격 카테고리 이름과 정확히 일치해야 함 |
| `title` | 원격 제목과 정확히 일치해야 함. 이름 변경 안 함 |
| `body_file`, `comment_file` | 계획 폴더 기준 상대 경로. 절대 경로·`..` 탈출·심볼릭 링크 거부 |
| `expected_body_sha256` | 게시 전에 원격에서 관찰한 본문 SHA-256(64자 hex) |

- 미리보기는 아무 파일도 쓰지 않는다. 출력 JSON에 `current_body_sha256`, `body`/`comment` 예정 동작이 들어간다.
- `expected_body_sha256`은 실제 원격에서 읽은 이전 본문에 묶는다. 초안과 원격이 같다고 가정해 만들지 않는다. 준비 중 원격 글이 수정됐다면 그 변경을 검토하고 계획을 갱신한다.
- `comment_file`에 숨은 표식 접두사 `<!-- experience-sync:`가 들어 있으면 거부한다.

## 5. 게시 실행 순서 (`--apply`)

1. 계획 파일과 소스 파일을 읽고 경로·심볼릭 링크·해시를 검증한다.
2. 원격 Discussion을 전체 댓글 페이지까지 조회한다. 저장소 동일성, 번호, URL, 제목, 카테고리, 댓글 URL·중복을 검증한다.
3. 현재 본문 해시가 `expected_body_sha256` 또는 이미 원하는 본문 해시인지 확인한다. 그 밖의 변경은 충돌로 중단한다.
4. 같은 릴리스 표식의 댓글이나 게시 영수증이 있는데 원격 본문이 원하는 상태가 아니면, 이미 게시·시도된 릴리스로 보고 원격 편집을 덮어쓰지 않는다.
5. 댓글 전에 소스 파일이 원격 조회 중 바뀌지 않았는지 다시 확인한다.
6. 본문이 다르면 `updateDiscussion`을 호출한다. 응답이 실패·유실돼도 성공으로 가정하지 않고 원격을 다시 읽어 원하는 본문인지 확인한다. 일치하지 않으면 댓글을 게시하지 않고 중단한다.
7. 댓글이 없으면 `.publish-state-<hash>.json`에 `pending`을 먼저 기록한 뒤 숨은 표식과 지문을 넣은 댓글을 추가한다. 응답이 유실돼도 재전송하지 않고 원격을 다시 읽어 같은 표식·내용을 찾는다. 찾지 못하면 `pending` 영수증을 남긴 채 오류로 끝낸다.
8. 댓글을 확인하면 영수증을 `verified`로 기록한다. 본문·제목이 게시 후 바뀌지 않았는지 확인한다.
9. 전체 Discussion 목록을 다시 조회해 대상의 ID·번호·URL·제목·카테고리·본문이 계획과 같은지 확인한 뒤, 로컬 미러와 `INDEX.md`를 갱신한다.

`.publish.lock`은 같은 계획 디렉터리에서 동시 실행을 막는다. `.import.lock`은 같은 `<out-dir>` 동기화를 막는다.

## 6. 실패했을 때 이어 하기

본문·댓글·로컬 동기화는 하나의 원자적 트랜잭션이 아니다. 출력의 완료 단계(`body`, `comment`, `sync`)와 원격 링크를 확인한 뒤 **같은 명령과 계획**으로 이어 간다.

| 증상 | 스크립트 동작 | 할 일 |
| --- | --- | --- |
| 본문 갱신 응답 유실 | 재조회로 원하는 본문이면 성공으로 진행, 아니면 중단 | 같은 명령 재실행. 이미 맞는 본문은 다시 갱신하지 않음 |
| 댓글 응답 유실, 원격에 댓글 있음 | 재조회에서 표식·내용 발견 → `verified` 기록 | 같은 명령 재실행으로 동기화까지 완료 |
| 댓글 응답 유실, 원격에 댓글 없음 | `pending` 영수증 기록, 자동 재전송 없음 | GitHub에서 기존 댓글·표식·실행 결과를 사람이 확인. 이전 시도가 더 만들 수 없음을 확인한 뒤에만 영수증 정리 후 재검토 |
| GitHub가 댓글을 명시적으로 거절(권한 없음 등), 원격에 댓글 없음 | 거절 사유 출력, `pending` 영수증 제거 | 원인을 고친 뒤 같은 명령 재실행 |
| 본문만 완료, 댓글·동기화 실패 | 완료 단계와 원격 링크를 오류 출력에 남김 | 같은 명령 재실행. 확인된 본문·댓글은 재사용 |
| 로컬 미러 충돌 | 원격 게시는 성공, 동기화가 상태 1 반환 | 로컬 수정과 원격 사본을 비교해 보존한 뒤 동기화 재수행 |
| 게시 완료 표식이 있는데 원격 본문이 되돌아감·변경됨 | 덮어쓰지 않고 오류 | 원격 편집을 보존하고 새 계획으로 재검토 |
| 게시 전 원격 본문 변경 | 해시 불일치로 중단 | 변경을 검토하고 새 계획 작성 |
| 댓글 표식이 여러 개이거나 내용이 다름 | 오류로 중단 | 손으로 확인. 표식을 임의 수정·삭제하지 않음 |

- `pending` 상태 파일은 "이번 시도가 원격에 반영됐는지 불확실"하다는 뜻이다. 확인 없이 지우고 재게시하지 않는다.
- 로컬 잠금·게시 상태 파일·영수증은 Git 제외 대상으로 둔다.
- 게시 이후 문제가 생겼다고 기존 본문을 자동으로 되돌리거나 댓글을 삭제하지 않는다.

## 7. 잠금·원자성의 한계

- `expected_body_sha256`은 게시 전의 낙관적 충돌 검사다. GitHub 본문 변경과 원자적으로 결합된 비교·교체(CAS)가 아니다.
- 로컬 잠금도 같은 계획 디렉터리(또는 같은 `<out-dir>`)의 프로세스 실행에만 적용된다. 다른 호스트의 동시 게시까지 직렬화하거나 분산 환경의 정확히 한 번 게시를 보장하지 않는다.
- 파일 쓰기는 임시 파일에 쓴 뒤 직전 내용이 예상과 같은지 확인하고 `os.replace`로 바꾼다. 상태 파일도 같은 방식으로 갱신한다.
- 댓글 멱등성은 숨은 표식과 내용 지문의 결정적 조합에 의존한다. 표식을 고치거나 같은 릴리스를 다른 내용으로 다시 게시하려는 시도는 거부된다.

## 8. 회귀 검증

```sh
python3 -m unittest discover -s ai/playbooks/fde-experience-sync/scripts/tests -v
```

- 동기화 테스트는 임시 디렉터리와 API 응답 fixture를 사용한다.
- 게시 테스트는 `gh` 프로세스 경계만 `FakeGh`로 대체한다. 실제 GitHub 게시 권한이나 원격 mutation 성공까지 입증하지 않는다.
- 본문·댓글 게시 전 조회, 본문 확인 후 댓글 순서, 반복 실행, 응답 유실, 로컬 충돌, 카탈로그 드리프트는 별도 사례로 확인한다.
