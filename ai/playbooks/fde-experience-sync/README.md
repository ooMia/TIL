# FDE 경험 동기화·멱등 게시 플레이북

에이전트가 웹·대화 작업물을 경험·Q&A 문서로 엮어 GitHub Discussions와 로컬 사본에 연결하는 부담을 **스크립트와 컴퓨팅 자원으로 넘기는** 모듈형 플레이북입니다. 사람이 검토한 게시 계획을 낙관적 해시 충돌 검사, 숨은 식별 표식 기반 멱등 댓글 게시, 응답 유실 대비 `pending` 상태 파일로 안전하게 실행하고, 로컬 수정을 보존한 채 전체 `INDEX.md`를 만듭니다.

> 원본: `ooMia/FDE-ready`의 문서 동기화·색인·멱등 게시 스크립트와 스킬 4편을 `ooMia/TIL`의 독립 경로로 환류한 것입니다. 개인 학습 로그·초안·리뷰 파일 일체, 로컬 설정(`config.toml`, `pyproject.toml`, `uv.lock`), 개인 경로·MCP 서버 전용 설정은 가져오지 않았습니다.
>
> `templates/`의 양식 2편은 [`ooMia/ooMia`의 `discussions/`](https://github.com/ooMia/ooMia/tree/8b4bf7ec47f0967ad319f8dfdc5be00e56fbf015/discussions)에서 옮겨 왔고, 이제 이 폴더가 원본입니다. 이미 게시한 글이 가리키는 옛 커밋 링크는 그대로 둡니다.

## 한눈에 보기

```mermaid
flowchart TD
    A["GitHub Discussions<br/>gh api graphql 읽기"] --> B["import_experiences.py<br/>experiences / qna / discussions"]
    B --> C["--out-dir<br/>N.md + INDEX.md"]
    T["템플릿 저장소<br/>--templates-repo"] --> D["import_experiences.py templates<br/>--templates-checkout → --templates-dir"]
    R["검토된 게시 계획 TOML<br/>본문 · 댓글 · 이전 원격 해시"] --> E["publish_discussion.py --dry-run<br/>원격 상태와 해시 미리보기"]
    E -->|사람 승인 후 --apply| F["본문 갱신 → 재조회 검증"]
    F --> G["댓글 추가<br/>pending 영수증 선기록 + 숨은 표식"]
    G --> H["재조회로 표식·내용 확인<br/>응답 유실 시 중복 전송 없음"]
    H --> I["전체 목록 재조회로 대상 검증"]
    I --> B
    I --> C
    C --> Q["스킬 4편<br/>guided-draft · guided-qa · structured-experience"]
```

```text
GitHub Discussions ──(읽기 전용)──► import_experiences.py / index_discussions.py
                                       ├─ --dry-run: 파일·디렉터리 생성 없음
                                       └─ --apply: --out-dir/N.md, INDEX.md 원자적 쓰기
검토된 release.toml ──► publish_discussion.py
                          1) 원격 대상(저장소·번호·제목·카테고리·본문) 조회
                          2) expected_body_sha256 / 이미 원하는 본문 대조
                          3) 원본 파일 변조 여부 재확인
                          4) 본문 갱신 → 재조회로 일치 검증
                          5) pending 영수증 기록 → 숨은 표식 댓글 추가 → 재조회
                          6) verified 영수증 기록
                          7) 전체 목록 재조회로 대상 검증 → 로컬 미러·INDEX 동기화
```

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점(이 문서): 흐름도, ADR 표, 사용법, 재현, 보안·공개 경계 |
| [`docs/workflow-and-recovery.md`](docs/workflow-and-recovery.md) | 동기화·낙관적 해시 충돌·응답 유실 복구·원자적 상태 관리 가이드 |
| [`scripts/import_experiences.py`](scripts/import_experiences.py) | Discussion 미러·`INDEX.md`·템플릿 사본 동기화 CLI (`publish` 하위 명령 위임 포함) |
| [`scripts/index_discussions.py`](scripts/index_discussions.py) | 카테고리 미러와 전체 Discussion 색인 전용 CLI |
| [`scripts/publish_discussion.py`](scripts/publish_discussion.py) | 검토된 게시 계획의 미리보기·멱등 게시·게시 후 로컬 동기화 CLI |
| [`scripts/tests/test_import_experiences.py`](scripts/tests/test_import_experiences.py) | 동기화·템플릿·frontmatter·CLI 계약 단위 테스트 |
| [`scripts/tests/test_index_discussions.py`](scripts/tests/test_index_discussions.py) | 색인 렌더링·페이지 누락·충돌·심볼릭 링크 테스트 |
| [`scripts/tests/test_publish_discussion.py`](scripts/tests/test_publish_discussion.py) | `gh` 경계만 가짜로 둔 게시 순서·응답 유실·재실행 멱등 테스트 |
| [`templates/experience-draft-template.md`](templates/experience-draft-template.md) | 경험을 원천 Draft로 남길 때의 대화 원칙·탐색 관점·시작 양식 |
| [`templates/experience-structured-template.md`](templates/experience-structured-template.md) | Draft를 재사용 가능한 Structured 문서로 바꾸는 구조·근거 표기·완료 기준 |
| [`skills/guided-draft/SKILL.md`](skills/guided-draft/SKILL.md) | 자유 서술·기존 근거에서 당시 경험을 발굴해 원천 Draft 작성 |
| [`skills/guided-qa/SKILL.md`](skills/guided-qa/SKILL.md) | 프로젝트 기술 이해 확인·면접 방어·복습용 Guided Q&A |
| [`skills/guided-qa/recording.md`](skills/guided-qa/recording.md) | Q&A 로그·문항 기록·재개·공개본 승인·게시·색인 확인 |
| [`skills/structured-experience/SKILL.md`](skills/structured-experience/SKILL.md) | Draft와 근거에서 재사용 가능한 Structured 경험 문서 작성 |
| [`skills/shared/guided-conversation.md`](skills/shared/guided-conversation.md) | Guided Draft·Q&A 공통 대화·근거·기록·공개 경계 규칙 |
| [`.gitignore`](.gitignore) | 로컬 동기화 상태·잠금·영수증·템플릿 체크아웃 제외 |

## ADR: `ooMia/FDE-ready` → `ooMia/TIL` 환류 결정

| 원본 요소 | 처리 | TIL 환류 결과 | 근거 |
| --- | --- | --- | --- |
| `import_experiences.py`, `index_discussions.py`, `publish_discussion.py` 핵심 로직 | **유지** | 알고리즘·검증 규칙·실패 처리 순서를 그대로 가져옴 | 낙관적 해시, `pending` 영수증, 숨은 표식 멱등성, 로컬 수정 보존은 재구현 없이 검증된 동작을 살린다 |
| 원본 단위·회귀 테스트 | **유지·확장** | 원본 45개 사례를 유지하고 저장소 식별자·필수 `--out-dir`·거절된 댓글 영수증 정리 등 일반화 사례를 추가(총 59개) | 환류 과정의 동작 보존을 테스트로 고정한다 |
| 원본 저장소 상수(`REPO = ...`) | **일반화** | `--repo owner/name` 필수 인자. `fetch`, `select_discussions`, `render`, `sync_catalog`, 게시 계획 검증까지 모두 인자로 받음 | 특정 저장소 하드코딩 0건. 게시 계획의 `repository`와 `--repo`가 다르면 원격 조회 전에 거부 |
| `ROOT / "experience" / "github"`, `templates/` 상대 경로 | **일반화** | `--out-dir`(세 스크립트 모두 필수), `--templates-dir`(기본 `templates`), `--templates-checkout`(기본 `.template-checkout`) | 작업 공간 구조가 다른 프로젝트에서도 같은 스크립트를 쓴다 |
| 템플릿 체크아웃 이름(`.templates-*`)·템플릿 원격 하드코딩 | **일반화·제거** | `--templates-checkout`, `--templates-repo owner/name`(기본 `--repo`). 체크아웃 이름 변경 | 로컬 전용 이름·저장소 하드코딩 제거. 체크아웃은 `origin` URL·`main` 브랜치·clean 상태를 검사 |
| 카테고리 상수 `("experiences", "qna")` | **유지·일반화** | 기본값은 유지하되 `--categories` 옵션(두 스크립트 공통)으로 슬러그 목록 변경 가능 | 기본 경험·Q&A 카탈로그 동작은 보존하고 다른 슬러그를 쓰는 저장소도 수용 |
| `config.toml` 고정 작업·MCP `list_project_tasks`·별도 학습 인덱스 | **제거** | 일반 CLI(`--dry-run`/`--apply`, `--plan`)만 둠 | 특정 MCP 서버·개인 프로젝트·로컬 설정에 종속되지 않는다 |
| `uv run --locked`, `pyproject.toml`, `uv.lock` | **제거** | `python3 scripts/...` 직접 실행. 표준 라이브러리 중심, frontmatter 입출력의 YAML만 PyYAML 사용(`tomllib`은 Python 3.11+ 표준) | 로컬 전용 의존성 잠금 파일 제거. 의존성을 문서에 명시 |
| 개인 내부 학습 로그·초안·리뷰 파일 | **제거(복사 안 함)** | 개인 로그 디렉터리는 프로젝트가 정한 Git 제외 경로로 일반화. 공개본과 내부 로그 분리 원칙만 문서에 유지 | 개인 기록·비공개 근거·로컬 locator를 공개 저장소에 옮기지 않는다 |
| `docs/discussion-workflow.md`의 특정 프로젝트 QnA 판본·번호 전용 절차 | **일반화** | [`docs/workflow-and-recovery.md`](docs/workflow-and-recovery.md)로 운영 원칙·복구 절차만 재구성 | 특정 프로젝트·번호·판본을 예시로 고정하지 않고 재사용 가능한 규칙으로 남긴다 |
| 스킬 4편(`guided-qa`, `guided-draft`, `structured-experience`, `shared`) | **유지·일반화** | 대화 설계·근거 규율·공개 경계는 유지. 깨진 로컬 상대링크(템플릿 체크아웃·`AGENTS.md`·`README.md`·표준 문서)를 역할 설명·매개변수로 바꿈 | 깨진 로컬 상대경로 0건. 템플릿·표준·규칙 문서는 프로젝트가 제공하는 경로·역할로 참조 |
| 특정 MCP 서버 전용 도구 호출·16 KiB 저장 절차 | **일반화** | 파일 생성·범위 읽기·범위 교체 도구의 **역할**과 크기 제한·버전 충돌·멱등 재시도 원칙으로 기술 | 특정 MCP 서버 이름·툴 이름에 종속되지 않는다 |
| `gh` CLI 게시 예시의 저장소 이름 하드코딩 | **일반화** | `owner`·`repo` 셸 변수와 GraphQL 변수(`$owner`, `$name`) 사용. 게시 자동화는 `publish_discussion.py`로 안내 | 저장소 이름을 문서에 박지 않는다 |
| 댓글 숨은 표식 `<!-- fde-sync:release=...` | **일반화** | `<!-- experience-sync:release=...` 로 변경 | 도구 이름에 종속되지 않는 식별자로 정리 |
| 로컬 잠금(`fcntl.flock`) | **일반화** | POSIX `fcntl` 외 Windows `msvcrt` 대체 잠금을 같은 헬퍼로 처리 | GitHub Actions `windows-latest`를 쓰는 저장소에서도 같은 스크립트를 쓸 수 있게 한다 |

## 사용법

### 사전 준비

- Python **3.11 이상** (`tomllib` 표준 라이브러리 사용)
- `PyYAML` — Discussion 원문의 YAML frontmatter 파싱·생성에만 사용
- `git`, `gh` CLI — `gh auth status`로 대상 저장소 읽기/쓰기 권한 확인. 스크립트는 토큰을 읽거나 저장하지 않고 `gh` 인증에 맡깁니다

아래 명령의 `owner/repo`는 실제 대상 저장소로 바꿔 실행합니다.

### 1) Discussion 미러와 색인 동기화

```bash
# 미리보기(기본): 파일·디렉터리를 만들지 않음
python3 ai/playbooks/fde-experience-sync/scripts/import_experiences.py discussions \
  --repo owner/repo --out-dir experience/github --dry-run

# 실제 반영: experiences + qna 미러, 전체 카테고리 INDEX.md
python3 ai/playbooks/fde-experience-sync/scripts/import_experiences.py discussions \
  --repo owner/repo --out-dir experience/github --apply

# 한 카테고리만 미러 (INDEX는 전체 카테고리 유지)
python3 ai/playbooks/fde-experience-sync/scripts/import_experiences.py qna \
  --repo owner/repo --out-dir experience/github --apply

# 특정 번호만 미러 (INDEX는 같은 API 응답 전체 유지)
python3 ai/playbooks/fde-experience-sync/scripts/import_experiences.py discussions \
  --repo owner/repo --out-dir experience/github --number 9 --apply

# 색인 전용 CLI
python3 ai/playbooks/fde-experience-sync/scripts/index_discussions.py \
  --repo owner/repo --out-dir experience/github --dry-run

# 저장된 gh GraphQL 응답으로 오프라인 재현
python3 ai/playbooks/fde-experience-sync/scripts/index_discussions.py \
  --repo owner/repo --out-dir experience/github --from-json fixture.json --apply
```

| 대상 | 미러하는 본문 | `INDEX.md` |
| --- | --- | --- |
| `experiences`(기본) | Experiences | 전체 카테고리 |
| `qna` | QnA | 전체 카테고리 |
| `discussions` | Experiences + QnA (`--categories`로 변경) | 전체 카테고리 |

`INDEX.md`는 `<out-dir>/INDEX.md`, 각 본문은 `<out-dir>/<번호>.md`입니다. 이전 동기화 후 로컬 본문이 바뀌었다면 덮어쓰지 않고 `conflict`로 보고합니다(종료 코드 1). 원격에서 사라진 문서도 자동 삭제하지 않습니다. API 오류·페이지 누락은 빈 목록이 아니라 오류(종료 코드 2)로 처리합니다.

### 2) 템플릿 사본 동기화

이 저장소의 양식을 쓸 때는 [`templates/`](templates/)를 바로 읽으면 되고 동기화하지 않아도 됩니다. 아래 명령은 `discussions/` 폴더에 `*-template.md`를 둔 **다른 저장소**에서 사본을 가져올 때 씁니다. `ooMia/TIL`에는 그 폴더가 없으므로 `--templates-repo`로 지정할 수 없습니다.

```bash
# 미리보기
python3 ai/playbooks/fde-experience-sync/scripts/import_experiences.py templates \
  --templates-repo owner/repo \
  --templates-checkout .template-checkout --templates-dir templates --dry-run

# 실제 반영 (sparse checkout → discussions/*-template.md 사본 갱신)
python3 ai/playbooks/fde-experience-sync/scripts/import_experiences.py templates \
  --templates-repo owner/repo \
  --templates-checkout .template-checkout --templates-dir templates --apply
```

- 템플릿 체크아웃이 없으면 `--apply`가 `discussions/`만 sparse-checkout으로 clone합니다.
- 체크아웃의 `origin` URL은 `--templates-repo`에서 만든 `https://github.com/owner/repo.git`이어야 하고 `main` 브랜치이며 작업 트리가 clean이어야 합니다.
- `--templates-repo`를 생략하면 `--repo`를 씁니다.
- 로컬에서 고친 템플릿은 충돌로 보고하고 보존합니다.

### 3) 검토된 게시 계획의 미리보기·게시

게시 계획 파일(`release.toml`)과 같은 폴더에 공개 본문·공개 댓글 파일을 둡니다. 계획 폴더는 저장소 밖이나 Git 제외 경로에 두는 것을 권장합니다.

```toml
version = "0.2.0"
repository = "owner/repo"
number = 9
category = "QnA"
title = "검토된 Discussion 제목"
body_file = "public.md"
comment_file = "review-comment.md"
expected_body_sha256 = "<현재 원격 본문에서 관찰한 SHA-256>"
```

| 필드 | 뜻 |
| --- | --- |
| `version` | 릴리스 판본(`0.2.0` 형식). 댓글 표식·영수증 키에 쓰임 |
| `repository` | 대상 `owner/repo`. `--repo`를 함께 주면 일치해야 함 |
| `number` | 기존 Discussion 번호. 새 Discussion 생성은 지원하지 않음 |
| `category` | 원격 카테고리 **이름**(예: `QnA`). 다르면 중단 |
| `title` | 원격 제목과 정확히 같아야 함(이름 변경은 하지 않음) |
| `body_file`, `comment_file` | 계획 파일 폴더 기준 상대 경로. 심볼릭 링크·`..` 탈출 거부 |
| `expected_body_sha256` | 게시 전에 실제로 원격에서 읽은 본문의 SHA-256. 이전 판본으로 가정해 만들지 않음 |

```bash
# 미리보기: 원격 상태·현재 본문 해시·변경 계획만 출력 (원격 쓰기 없음)
python3 ai/playbooks/fde-experience-sync/scripts/publish_discussion.py \
  --plan path/to/release.toml --repo owner/repo --out-dir experience/github --dry-run

# 승인 후 실제 게시: 본문 갱신 → 댓글(숨은 표식) → 검증 → 로컬 미러·INDEX 동기화
python3 ai/playbooks/fde-experience-sync/scripts/publish_discussion.py \
  --plan path/to/release.toml --repo owner/repo --out-dir experience/github --apply
```

- 미리보기 JSON의 `current_body_sha256`이 계획의 `expected_body_sha256`을 정하는 관찰값입니다.
- 응답이 유실돼도 본문은 재조회로 일치 여부를 확인해 한 번만 갱신하고, 댓글은 숨은 표식(`<!-- experience-sync:release=...`)을 찾아 중복 게시하지 않습니다.
- 댓글 직전에 `.publish-state-<hash>.json`에 `pending`을 먼저 기록합니다. 그 뒤 원격에서 표식이 보이지 않으면 자동 재전송하지 않고 오류로 남깁니다. 자세한 복구 절차는 [`docs/workflow-and-recovery.md`](docs/workflow-and-recovery.md)를 따릅니다.

### CLI 옵션 요약

| 옵션 | 스크립트 | 뜻 |
| --- | --- | --- |
| `--repo owner/name` | `import_experiences.py`, `index_discussions.py` 필수 / `publish_discussion.py` 선택 | 대상 GitHub 저장소. 게시 스크립트에서는 계획의 `repository`와 대조 |
| `--out-dir PATH` | 세 스크립트 | 미러·`INDEX.md` 출력 폴더(필수) |
| `--templates-dir PATH` | `import_experiences.py templates` | 템플릿 사본 폴더(기본 `templates`) |
| `--templates-checkout PATH` | `import_experiences.py templates` | sparse 체크아웃 폴더(기본 `.template-checkout`) |
| `--templates-repo owner/name` | `import_experiences.py templates` | 템플릿 원본 저장소(기본 `--repo`) |
| `--categories a,b` | `import_experiences.py discussions`, `index_discussions.py` | 미러할 카테고리 슬러그 목록(기본 `experiences,qna`) |
| `--number N` | `import_experiences.py`, `index_discussions.py` | 본문 미러만 해당 번호로 한정(INDEX는 전체) |
| `--from-json FILE` | `import_experiences.py`, `index_discussions.py` | 저장한 `gh api graphql --slurp` 응답으로 오프라인 실행 |
| `--dry-run` | 세 스크립트 | 미리보기(기본값). 파일·원격 변경 없음 |
| `--apply` | 세 스크립트 | 실제 쓰기·원격 게시 수행 |
| `--plan FILE` | `publish_discussion.py` 필수 | 검토된 TOML 게시 계획 |

## 로컬 재현과 테스트

```bash
python3 -m unittest discover -s ai/playbooks/fde-experience-sync/scripts/tests -v
```

- 테스트는 임시 디렉터리와 API 응답 fixture를 쓰고, 게시 테스트는 `gh` 프로세스 경계만 `FakeGh`로 대체합니다. 실제 GitHub 쓰기 권한이나 원격 mutation 성공까지 입증하는 테스트는 아닙니다.
- 검증 범위: frontmatter 결정성·중복 키 거부, 페이지 누락·중복 번호·URL 위조 거부, 로컬 수정 보존, 템플릿 fast-forward·충돌 보존, 게시 순서(본문→재조회→댓글→재조회→동기화), 응답 유실 시 재조회·중복 방지, `pending` 영수증의 무조건 재전송 차단, 카탈로그 드리프트 시 로컬 무기록.
- 실제 `gh` 호출은 `--dry-run`으로 먼저 확인합니다. `--from-json`에 넣을 fixture는 `gh api graphql --paginate --slurp ...`의 출력을 그대로 저장하면 됩니다.

## 보안·공개 경계

- **내부 로그와 공개본 분리:** 개인 학습 로그·초안·리뷰 근거·비공개 출처·대화 locator는 공개 저장소에 넣지 않습니다. 공개 게시 파일은 별도 `public.md`·댓글 파일로 작성하고 다시 읽어 검토합니다.
- **비밀값 0건:** 토큰·키·IP·터널 URL을 스크립트·문서·계획 파일에 적지 않습니다. 인증은 `gh` CLI가 맡습니다. `gh api graphql --input -`로 JSON을 표준 입력에 넘겨 셸 보간을 피합니다.
- **경로 안전:** 출력·템플릿·게시 파일에 심볼릭 링크를 거부하고, 계획 파일 폴더 밖의 `body_file`·`comment_file`을 거부합니다. API 응답의 Discussion URL·번호·제목·카테고리를 매번 검증합니다.
- **쓰기 전 검토:** `--apply`는 사람이 검토·승인한 계획에만 사용합니다. 게시 후 원격을 자동으로 되돌리거나 댓글을 삭제하지 않습니다.
- **Git 제외:** `.import-state.json`, `.import.lock`, `.publish.lock`, `.publish-state-*.json`, `.template-checkout/`는 커밋하지 않습니다. 이 플레이북 밖의 작업 폴더에서 쓸 때도 같은 패턴을 저장소 `.gitignore`에 둡니다.

## 스킬 4편

| 스킬 | 언제 쓰나 |
| --- | --- |
| [guided-draft](skills/guided-draft/SKILL.md) | 자유 서술과 기존 근거에서 당시의 경험을 발굴·보존 |
| [guided-qa](skills/guided-qa/SKILL.md) | 프로젝트 기술 이해 확인, 면접 방어, 기존 Q&A 재개·복습 |
| [guided-qa/recording.md](skills/guided-qa/recording.md) | Q&A 세션 로그·문항 기록, 공개본 작성·승인·게시·색인 확인 |
| [structured-experience](skills/structured-experience/SKILL.md) | Draft와 근거에서 재사용 가능한 Structured 경험 문서 작성 |
| [shared/guided-conversation.md](skills/shared/guided-conversation.md) | Guided Draft·Q&A 공통 대화·근거·기록·공개 경계 |

스킬은 특정 MCP 서버·툴 이름·저장소 이름을 전제하지 않습니다. 템플릿·표준·규칙 문서는 프로젝트가 제공하는 경로와 역할로 안내하며, 사용한 판본(커밋 SHA·판본 번호)을 기록합니다.

## 알려진 한계

- 게시는 GitHub Discussions의 **기존 글 갱신**만 다룹니다. 새 Discussion 생성·삭제·카테고리 변경은 하지 않습니다(새 글 생성 절차는 [recording.md](skills/guided-qa/recording.md)의 `createDiscussion` 안내 참고).
- `expected_body_sha256`은 낙관적 충돌 검사이며 GitHub 본문 변경과 원자적으로 결합된 비교·교체가 아닙니다. 로컬 잠금도 같은 계획 디렉터리 실행에만 적용됩니다. 다른 호스트의 동시 게시를 직렬화하거나 분산 환경의 정확히 한 번 게시를 보장하지 않습니다.
- `INDEX.md`는 API가 돌려준 Discussion 목록을 기준으로 하며, 로컬 사본 링크는 실제로 존재하는 일반 파일만 가리킵니다.
