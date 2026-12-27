---
name: snapshot-essay-writer
description: Use when writing a hash-pinned engineering snapshot essay from one or more repositories — pin real commits, read code and git history directly, reproduce tests, separate human and agent attribution by record, and pass the pre-PR hygiene gate.
---

# 해시 고정 엔지니어링 스냅샷 에세이 쓰기

저장소 한 시점을 **전체 커밋 SHA로 고정**하고, 코드·git 이력·PR·실행 결과로만 서사를 짓는 에세이를 쓴다. 기억·요약·검색 발췌만으로 쓰지 않는다. 독자는 링크·명령·수치를 따라 같은 커밋에서 같은 사실을 다시 확인할 수 있어야 한다.

이 스킬은 글의 형식(발행 저장소의 frontmatter·분류·린트)이 아니라 **근거·재현·귀속·위생**을 맡는다. 발행 저장소의 글 규칙이 이 스킬보다 우선한다. 검증 등급과 영수증 표기는 [검증·증빙 표준](../../playbooks/verifiable-evidence/README.md)을 따른다.

## 0. 최소 체크리스트 (착수 전에 복사해 둔다)

- [ ] 저장소를 클론하고 대상 커밋을 40자 전체 SHA로 고정했다 (`git rev-parse HEAD` = 기록한 SHA).
- [ ] 공개 범위를 `gh repo view --json visibility,isPrivate`로 확인했다. PRIVATE이면 글과 링크 어디에도 URL이 없다.
- [ ] 기준 커밋 시각·관찰 시각·규모(커밋·파일·줄, 분모 포함)·저장소 상태를 같은 체크아웃에서 기록했다.
- [ ] 루트 커밋과 공유 커밋을 확인했고, 공유 이력이 없는데 "코드 포크 계보"라고 쓰지 않았다.
- [ ] README(최신·과거 커밋)·코드·git log·PR·이슈·기존 공개 문서를 직접 읽었다. 기억·요약만으로 쓰지 않았다.
- [ ] 툴체인이 있으면 테스트를 실제로 실행해 명령·환경·통과/실패/스킵 수·소요 시간을 기록했다.
- [ ] 실행 결과를 `ci-run` / `unverified-local` / "저장소 기록" / "미검증"으로 구분했다.
- [ ] 문제 → 가설/판정 → 조치 → 실측 근거 → 한계/미검증 구조로 썼고, 모순·삭제된 실험·잡힌 버그를 포함했다.
- [ ] "작업자와 에이전트의 공" 표를 기록으로 확인되는 것과 확인할 수 없는 것으로 나눠 적었다.
- [ ] 가짜 수치·비밀값·토큰·개인 경로·내부 IP가 0건이다.
- [ ] 발행 저장소의 린트·글 규칙·포매터·계약 테스트를 통과했다.
- [ ] 모든 공개 외부 링크가 비로그인 HTTP 200이다.
- [ ] Ready PR을 열고 CI 매트릭스(예: ubuntu + windows)가 통과하기 전에는 머지하지 않았다(자동 머지 금지).

## 1. 착수 전: 스냅샷 고정 (Pre-flight & Snapshot Pinning)

- **클론**: 기본은 전체 클론이나 blob 없는 클론(`--filter=blob:none`). 얕은 클론(`--depth 1`)은 트리만 볼 때만 쓰고 커밋 수·조상 관계·루트 판정에는 쓰지 않는다(`git rev-parse --is-shallow-repository`).
- **대상 커밋 고정**: `git checkout --detach "$SHA"` 뒤 `git rev-parse HEAD`가 `$SHA`와 같은지 대조한다. 파일·줄 수치는 모두 이 체크아웃에서 센다.
- **메타데이터 블록**: 글 머리에 아래 값을 고정한다. 스냅샷 커밋 시각과 오늘의 관찰 시각을 **따로** 적는다.

| 필드 | 적을 값 | 확인 방법 |
| --- | --- | --- |
| 저장소 | `owner/repo` + 공개 범위(`PUBLIC`/`PRIVATE`) | `gh repo view` |
| 기준 커밋 | 40자 전체 SHA, 제목, 커미터 시각(오프셋 포함) | `git log -1` |
| 스냅샷 날짜 / 관찰 시각 | 커밋 시각과 조회 시각을 분리 | `git log -1` / `date -Iseconds` |
| 규모 | 커밋 N · 추적 파일 N · 텍스트 N줄 (센 명령의 분모 명시) | 아래 명령 |
| 저장소 상태 | 기본 브랜치·태그·PR/이슈 수·마지막 push | `gh api repos/<owner>/<repo>` |
| 검증 등급 | `ci-run` 또는 `unverified-local` | [verifiable-evidence](../../playbooks/verifiable-evidence/README.md) |

- **공개 범위 경계**: `PRIVATE`이면 공개 글 어디에도 그 저장소의 URL을 쓰지 않는다. 저장소 이름·경로·전체 SHA·PR/이슈 번호만 적는다. 커밋·PR·Actions Run·코드 검색·계정 링크도 모두 URL이므로 제외하고, 스크린샷도 쓰지 않는다. `PUBLIC`이면 링크를 걸되 가능한 한 전체 SHA로 고정한 permalink(`/blob/<full-sha>/<path>#Lx-Ly`)를 쓴다. `main`처럼 움직이는 브랜치 링크는 근거로 쓰지 않는다([협업 규칙 §5](../../COLLABORATION.md#5-근거-표시)).
- **공유 이력·루트 확인**: 여러 저장소를 "계보"로 묶기 전에 git 루트와 공유 커밋을 확인한다. 루트가 다르고 공유 커밋이 0이면 **"코드 포크 계보"라고 주장하지 않는다**. 문서에 남은 참조(다른 저장소 문서를 가리키는 파일 등)만 "저장소가 기록한 연결"로 적는다.
- **죽은 링크**: 이전 조직·삭제·정지된 저장소나 오래된 PR 번호는 실제로 열리는지 확인한다. 열리지 않으면 링크 없이 이름·번호만 텍스트로 적는다.

```bash
# 스냅샷 고정: 전체 SHA·시각·공개 범위·규모를 한 번에 기록한다
REPO="owner/repo"
SRC="snapshot-src"
git clone --filter=blob:none "https://github.com/${REPO}.git" "$SRC"
cd "$SRC"
SHA="$(git rev-parse HEAD)"
git checkout --detach "$SHA"
git rev-parse HEAD
git log -1 --format='%H%n%cI%n%s'
git rev-parse --is-shallow-repository
git rev-list --count HEAD
git ls-files | wc -l
git ls-files -z | xargs -0 wc -l | tail -n 1
gh repo view "$REPO" --json nameWithOwner,visibility,isPrivate,createdAt,pushedAt,defaultBranchRef
```

```bash
# 루트·공유 이력 확인: 두 저장소를 클론해 둔 경로를 넣는다
A="path/to/repo-a"
B="path/to/repo-b"
git -C "$A" rev-list --max-parents=0 HEAD
git -C "$B" rev-list --max-parents=0 HEAD
comm -12 <(git -C "$A" rev-list --all | sort) <(git -C "$B" rev-list --all | sort) | wc -l
```

## 2. 근거 우선 읽기와 재현 (Evidence-First Reading & Reproduction)

읽는 순서:

1. **README**는 최신과 과거 커밋을 함께 읽는다. 주장이 커밋마다 바뀌거나 삭제될 수 있다(`git log --oneline -- README.md`, `git show <sha>:README.md`).
2. **트리와 파일 크기**: 근거로 삼을 파일의 실제 코드와 행 번호를 읽는다.
3. **git 이력**: 전체 로그·삭제 파일·대량 삭제·브랜치·태그를 포함해 본다.
4. **PR·이슈 기록**: 작성·머지·리뷰·미머지 head와 시각을 확인한다.
5. **대조 자료**: 기존 공개 플레이북과 공식 문서를 원문으로 확인한다.

지켜야 할 것:

- 기억·다른 에이전트의 요약·검색 발췌만으로 쓰지 않는다.
- 모든 수치·사실에 `파일:행`, 커밋 SHA, PR/이슈 번호, 또는 직접 실행 결과 중 하나를 붙인다.
- **모순을 찾는다**: 이름과 내용의 간극, README와 트리의 불일치, 선언만 있고 소비되지 않는 코드, 미구현 경로, 삭제된 계획 문서. 의도를 단정할 수 없으면 "의도는 기록에 없음"처럼 사실만 적는다.
- **뒤집힘을 찾는다**: 삭제·리셋된 실험, 실패한 실행에서 잡힌 버그(실패 Run → 수정 커밋), 재검토로 바뀐 판정.
- **재현**: 툴체인이 있을 때만 실제로 실행한다. 명령·작업 디렉터리·OS/컨테이너·런타임 버전·의존성 고정·종료 코드·통과/실패/스킵 수·소요 시간을 기록한다. 스킵된 테스트와 플랫폼 조건(`skipIf` 등)도 적는다.
- **등급 분리**: 공개 GitHub Actions Run URL이 있으면 `ci-run`, 로컬 재실행은 `unverified-local`, 저장소에 적힌 주장은 "저장소 기록"(재현 아님), 실행하지 못한 경로는 "미검증"이다.
- 수치를 만들지 않는다. 저장소에 성능·정확도 수치가 없으면 "없다"고 쓴다.

```bash
# 이력·삭제·트레일러·README 변천을 한 번에 훑는다 (기준 커밋 체크아웃 상태에서 실행)
SRC="snapshot-src"
git -C "$SRC" log --all --date=iso --format='%h %ad %an | %s' | head -n 50
git -C "$SRC" log --diff-filter=D --summary | head -n 60
git -C "$SRC" log --format='%an <%ae>' | sort | uniq -c | sort -rn
git -C "$SRC" log --format='%B' | grep -Ei '^(Co-authored-by|Signed-off-by|Agent|Claude-Session|Generated-by):' | sort | uniq -c
git -C "$SRC" log --oneline -- README.md
OLDER="<older-commit-sha>"
NEWER="<newer-commit-sha>"
git -C "$SRC" merge-base --is-ancestor "$OLDER" "$NEWER"; echo "exit=$?"
```

```bash
# 재현 실행 예: 실제 프로젝트의 테스트 명령으로 바꾼다. 결과 등급은 unverified-local.
SRC="snapshot-src"
cd "$SRC"
python3 --version
uname -a
python3 -m unittest discover -s tests -v
echo "exit=$?"
```

## 3. 문제 해결 서사 템플릿 (Problem-Solving Narrative Template)

의미 있는 변경마다 아래 다섯 칸을 순서대로 채운다.

1. **문제(증상·실패)**: 관찰된 증상, 실패한 실행, 문서와 코드의 모순. Run ID·커밋·행으로 가리킨다.
2. **가설/판정**: 무엇을 의심했고 무엇으로 판정했는지. 뒤집힌 가설은 뒤집힌 사실을 함께 적는다.
3. **조치(커밋·파일·행)**: 커밋 SHA, 바뀐 파일 수/줄, 핵심 함수·행.
4. **실측 근거**: 실행한 명령, 테스트 결과, 수치, 검증 등급.
5. **한계/미검증**: 실행하지 못한 경로, 당시 기록 없음, 남은 모순.

원칙:

- 성공한 기능만 나열하지 않는다. 삭제·리셋된 실험, 잡힌 버그, README와 코드의 불일치, 미사용 스펙·미배선 인터페이스, 커밋 순서와 병합 순서의 어긋남을 포함한다.
- 도식은 글 전체에 필요한 만큼만 둔다(보통 1개). 코드에 있는 박스·화살표만 그리며, 상상한 구성요소를 넣지 않는다.
- 타임라인은 `git log` 기준으로 적고, squash 커밋과 원래 PR 브랜치 커밋 수를 구분한다.
- "당시 저장소가 주장한 것"과 "작성자가 지금 재현한 것"을 한 문장에 섞지 않는다.

## 4. 작업자와 에이전트의 공 (Skeptic-Proof Attribution)

저장소 기록으로 확인되는 것과 확인할 수 없는 것을 나눈다. 누가 무엇을 했다는 주장을 어느 한쪽으로도 단정하지 않는다.

```bash
# 커밋·PR·이슈 메타데이터를 모은다
REPO="owner/repo"
SRC="snapshot-src"
git -C "$SRC" log --format='%an|%cn' | sort | uniq -c | sort -rn
git -C "$SRC" log --format='%B' | grep -Ei '^(Co-authored-by|Signed-off-by|Agent|Claude-Session|Generated-by):' | sort | uniq -c
git -C "$SRC" log --format='%an <%ae> | %s' | head -n 100
gh pr list -R "$REPO" --state all --limit 200 --json number,title,author,mergedBy,mergedAt,reviews
gh issue list -R "$REPO" --state all --limit 200 --json number,title,author,state
```

표 골격:

| 구분 | 기록으로 확인되는 사실 | 기록으로 확인되지 않는 것 |
| --- | --- | --- |
| 소유·계정 | 소유 계정(API 조회), author 이메일과 계정의 연결 범위 | 계정 연결을 확인할 수 없는 이메일 |
| 커밋 메타데이터 | author/committer 분포, 트레일러·봇·세션 서명 개수, 커밋 제목의 자기 서술 | 어떤 줄을 사람이 썼고 어떤 줄을 AI가 썼는지 |
| PR·이슈 | 작성·머지 계정, 리뷰·댓글 수, 미머지 PR 여부 | 리뷰가 없을 때 설계 결정의 검토 주체 |
| 설계 의도·검증 주장 | README·PR이 주장한 내용과 그 증적의 유무 | 주장을 작성한 주체, 실행 로그 |
| 구현·테스트 | 작성자가 재실행한 결과와 저장소가 주장한 과거 수치를 분리 | 과거 실행 환경·결과 |
| 이 글 | 작성일, 작성 절차, 검증 명령 | — |

지켜야 할 것:

- 트레일러가 0건이거나 author가 모두 같으면 **"git author 필드만으로 사람과 에이전트의 줄 단위 기여는 구분할 수 없다"**고 적는다. 추측으로 메우지 않는다.
- 코드·제목의 제품 이름("AI", "Codex", "ChatGPT", "Claude" 등)은 작성 주체의 증거가 아니다.
- 트레일러가 있으면 유형별 개수와 해당 커밋 범위만 적고, diff의 어느 줄을 누가 썼는지까지 주장하지 않는다.
- 개인 이메일·실명·계정 ID는 공개 글에 꼭 필요한 최소한만 적는다. 이메일은 종류·개수로 요약하고, 원문 인용이 필요하면 작성자가 공개한 noreply만 쓴다.
- "확인 가능 / 저장소 주장 / 확인 불가 / 작성자가 재현"을 섞지 않는다.

## 5. 배포 전 검증 게이트 (Hygiene & Pre-PR Verification Gate)

순서대로 모두 통과시킨다.

1. **사실·수치**: 모든 수치에 출처가 있고, 분모(추적 파일/전체 ref/텍스트만)를 명시했다. 지어낸 지표·추정 0건.
2. **민감정보 스캔**: 토큰·API 키·쿠키·인증 헤더·`.env` 실값·내부 IP·개인 절대경로(Windows 드라이브 경로·`/home/<user>/…`)·전화번호·개인 이메일 0건. 원본 저장소에 있더라도 글에 옮기지 않는다. 루프백(`127.0.0.1`)이나 공개 문서에 명시된 IP 대역만 근거와 함께 예외로 적는다.
3. **발행 저장소 계약 검사**: 그 저장소의 린트·글 규칙·포매터·계약 테스트·pre-commit hook을 실제로 실행한다. 이 TIL 저장소라면 `bash ai/tests/run.sh`, `bash ai/scripts/check-agent-header.sh <파일>`, `bash ai/scripts/check-allowed-paths.sh origin/main`.
4. **링크 검사**: 공개 외부 링크 전부 비로그인 `curl -L` 200 확인(리다이렉트 추적). 같은 저장소 내부의 상대 링크는 파일·앵커 존재를 확인한다. 비공개 저장소 URL 0건, 움직이는 브랜치 링크 대신 전체 SHA 링크.
5. **렌더링 검사**: 아래 §6 함정을 확인한다. GitHub에 게시했다면 API로 `.body_html`을 읽어 리터럴 `**`와 의도치 않은 `<del>`이 0건인지 본다.
6. **PR·CI**: 자기 브랜치에 커밋·push → Ready PR 생성(자동 머지 금지) → CI 매트릭스(예: ubuntu + windows)가 모두 통과했는지 확인한다. 실패하면 `gh run view <id> --log-failed`로 원인을 본다. 머지·승인은 저장소 주인 몫이며, 보고에는 PR URL·브랜치·커밋 SHA·변경 파일·검증 수치·CI 결과·한계를 적는다.

```bash
# 민감정보 간단 스캔: 검사할 문서 경로를 ARTICLE에 넣는다 (0건이면 출력 없음)
ARTICLE="content/articles/example.md"
grep -nEi 'ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|Bearer [A-Za-z0-9._-]{20,}|[A-Za-z]:\\+[A-Za-z0-9._-]+\\+|/home/[A-Za-z0-9._-]+/|Authorization:' "$ARTICLE" || true
grep -nE '([0-9]{1,3}\.){3}[0-9]{1,3}' "$ARTICLE" || true
```

```bash
# 외부 링크 HTTP 200 검사: 글에서 뽑은 링크를 urls.txt(한 줄에 하나)에 둔다
URLS="urls.txt"
while IFS= read -r url; do
  [ -z "$url" ] && continue
  code="$(curl -sL -o /dev/null -w '%{http_code}' --max-time 20 "$url")"
  printf '%s %s\n' "$code" "$url"
done < "$URLS"
```

```bash
# PR CI 결과 확인 (저장소·PR 번호는 바꿔서 실행)
REPO="owner/repo"
PR="<pr-number>"
gh pr checks "$PR" -R "$REPO" --watch
```

## 6. 알려진 포맷 함정

- **`~` 범위**: `1~3` 같은 단일 물결표는 GFM에서 취소선(`<del>`)으로 렌더링되거나 Prettier가 바꿀 수 있다. 범위는 en dash `–`(U+2013)로 쓰거나(`1–3`) 코드 스팬·문장으로 풀어 쓴다.
- **굵게와 한글 조사**: `**"…"**는`처럼 닫는 `**`가 따옴표·조사와 붙으면 CommonMark 파서가 인식하지 못해 리터럴 `**`가 노출된다. 굵게 뒤에는 공백을 두거나 문장을 재배치하고, 게시 후 `.body_html`에서 리터럴 `**` 0건을 확인한다.
- **움직이는 링크**: `blob/main/...` 링크는 근거 내용이 바뀐다. 전체 SHA permalink를 쓴다.
- **비공개 저장소 경계**: `visibility`를 확인하지 않으면 URL이 새어 나간다. PRIVATE는 저장소·PR·커밋·Actions Run·이미지 링크 모두 0건. 공개 저장소 링크도 비로그인 200을 확인한다.
- **죽은 레거시 저장소**: 이전 조직·정지된 계정의 저장소·PR·이슈 링크는 404가 된다. 확인되지 않으면 링크하지 않는다.
- **셈의 분모**: `git ls-files | wc -l`은 추적 파일만, `git rev-list --all` 커밋 수는 모든 ref, `wc -l`은 바이너리·빈 줄도 포함한다. 어떤 명령으로 셌는지 적고, 바이너리·lockfile은 제외했다면 그렇게 적는다.
- **얕은 클론**: `--depth 1`은 커밋 수·조상 관계·루트를 잘못 보여 준다. `git rev-parse --is-shallow-repository`가 `true`면 이력 수치는 쓰지 않는다.
- **시간대**: `git log --format=%cI`는 오프셋을 포함한다. UTC와 KST를 섞지 말고 변환 값에 시간대를 표기한다.
- **Mermaid**: 라벨에 `~`·괄호·특수문자가 있으면 큰따옴표로 감싼다. 코드에 없는 박스·화살표를 넣지 않는다.
- **표 안의 파이프**: 코드 스팬 안의 `|`는 `\|`로 이스케이프한다.
- **Windows 경로**: 문서에는 저장소 기준 `/` 경로를 쓰고, 원문의 Windows 경로는 민감정보 여부를 확인한 뒤에만 옮긴다.
- **날짜**: 발행 저장소의 frontmatter 규칙(예: `updatedDate`)을 따르고, 미래 날짜·임의 날짜를 넣지 않는다.

## 7. 부록 A — 출력 골격

```markdown
---
title: "<제목 — 무엇을 커밋 시점으로 고정했는지 드러나게>"
description: "<한두 문장 요약. 기준 커밋·범위·미검증 포함>"
# 이하 필드는 발행 저장소의 frontmatter 규칙을 따른다 (author, category, tags, date, updatedDate, draft 등)
---

> **스냅샷 메타데이터.**
>
> - 저장소: `owner/repo` (**비공개** — 링크 없음 | 공개 — permalink)
> - 기준 커밋: `<40자 SHA>` (`<short>`, `<ISO 시각 오프셋 포함>`, "<커밋 제목>")
> - 스냅샷 날짜 / 관찰 시각: `YYYY-MM-DD` / `YYYY-MM-DDTHH:MM:SS+09:00`
> - 규모: 커밋 N · 추적 파일 N · 텍스트 N줄 (`<센 명령>` 기준)
> - 검증 등급: `unverified-local` | `ci-run` (`<Run URL>`) — [verifiable-evidence 원칙]

> **근거 표기 원칙.** 모든 수치·사실에 파일 경로(행 번호)·커밋 해시·PR/이슈 번호·직접 실행 결과를 붙였다. 비공개 저장소는 링크를 걸지 않았다. 공개 링크는 `<확인일>` 비로그인 HTTP 200을 확인했다.

## 한 줄 요약

## 스냅샷의 구조 (Mermaid 1개 + 핵심 파일 표)

## 이력 개요 — 커밋 N개의 궤적

## 문제 → 가설/판정 → 조치 → 실측 근거

### 1) <문제> — `<커밋 SHA>`
- 문제(증상·실패):
- 가설/판정:
- 조치(커밋·파일·행):
- 실측 근거:
- 한계/미검증:

## 실측: 재현 검증 (`YYYY-MM-DD`, 환경)

| 명령 | 결과 | 근거 |
| --- | --- | --- |
| `<명령>` | `<통과·실패·스킵 수, 종료 코드>` | `<파일:행·Run>` |

실행하지 못한 경로: <나열>

## 공개 플레이북·문서와의 접점

## 작업자와 에이전트의 공

| 구분 | 기록으로 확인되는 사실 | 기록으로 확인되지 않는 것 |
| --- | --- | --- |

**요약.** <어느 쪽으로도 단정하지 않는 한 문장>

## 한계·미검증

## 남은 것

## 참고: 공개 문서와 링크

- <HTTP 200 확인일과 함께>
```

여러 저장소를 한 편에 묶으면 골격을 이렇게 바꾼다: **스냅샷 기준 표(저장소·공개 범위·전체 SHA·시각·규모) → 저장소를 잇는 것(공유 이력 여부) → 저장소별 절 → 비교표 → 작업자와 에이전트의 공 → 한계·미검증 → 남은 것 → 참고 링크**.

## 8. 부록 B — 완료 보고 형식

작업을 마치면 아래 여섯 줄만 압축해 보고한다.

1. **스냅샷**: 저장소·공개 범위·기준 커밋 전체 SHA·관찰 시각.
2. **변경 파일**: 경로와 줄 수(신규/수정 구분).
3. **검증 수치**: 실행한 명령과 통과/실패/스킵 수, 링크 200 건수, 민감정보 0건.
4. **CI**: Run URL과 매트릭스 결과(예: ubuntu·windows), 미완료면 "대기 중".
5. **한계·미검증**: 실행하지 못한 경로와 이유.
6. **PR**: URL·브랜치·커밋 SHA. 머지는 저장소 규칙에 맞는 한 줄 명령만 제시하고 하지 않는다.
