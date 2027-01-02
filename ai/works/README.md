# ai/works — 작업마다 기록이 어디 있는지 적는 곳

작업 하나가 파일 하나다. 여기 있는 `<id>.yaml`이 원본이고, 한눈에 보는 목록은 이 파일들에서 만든다. 내용을 옮겨 적지 않고 위치만 가리킨다.

## 만든 것 (직접 고치지 않는다)

| 파일 | 내용 | 커밋 |
| --- | --- | --- |
| [`ai/RECORDS.md`](../RECORDS.md) | 요약(작업·기록·공개·비공개 수), 저장한 묶음마다의 분포, `highlight: true` 대표 작업 | 예 |
| `ai/records/<분야>.md` | 분야마다 작업과 링크 전체. 분야가 둘인 작업은 두 파일에 모두 나온다 | 예 |
| `ai/records/by-<묶음>.md` | 나머지 저장한 묶음(형태, 기술, 문제, 계기 등)의 짧은 목록 | 예 |
| [`ai/records/past.md`](../records/past.md) | 지나간 저장소와 작업을 상태마다 모은 목록. 그 주소를 기록으로 쓰는 작업도 보인다 | 예 |
| `ai/works/works.index.json` | `query` 가 읽는 정규화 JSON. 없거나 작업 파일보다 낡으면 `query` 가 작업 파일을 직접 읽는다 | 아니오(`.gitignore`) |
| `ai/works/.private-repos.local.json` | `sync-visibility` 가 만든 비공개 저장소 로컬 캐시 | 아니오(`.gitignore`) |

`python3 ai/scripts/works.py build` 로 다시 만든다.

## 찾기

이름을 대충만 알아도 된다. 제목, 옛 이름, 저장소 이름이 모두 검색된다.

```nu
# 실행 환경: Windows Native Nushell 0.118 또는 Linux/WSL bash
# cwd: 저장소 루트 (ooMia/TIL)
# 사전 조건: Python 3.8 이상(python3 또는 python), ai/works/*.yaml
# 성공 기준: 종료 코드 0, 표준 출력에 결과(표·JSON·Markdown). 결과가 0개여도 0이다
grep -rli "업사이드" ai/works                              # 작업 파일을 찾는다
python3 ai/scripts/works.py query --search "업사이드"
```

### `query` 사용 예

```nu
# 분야 agents 의 공개 링크만 탭 구분 표로
python3 ai/scripts/works.py query --public --field agents --format table

# 조합: 도구 + 코드 기록 + "bus" 검색
python3 ai/scripts/works.py query --where form=tool --kind code --search "bus"

# 마크다운 표로
python3 ai/scripts/works.py query --search "업사이드" --format md

# JSON 을 NuShell 표로 받기
python3 ai/scripts/works.py query --public --field web --format json | from json | get works | select id title

# 통계
python3 ai/scripts/works.py query --stats
```

| 플래그 | 뜻 |
| --- | --- |
| `--public` | 비공개·규칙에 걸린 링크를 뺀다 |
| `--where <축>=<값>` | 축의 값으로 고른다. `domain=web,web3`처럼 쉼표는 또는, 여러 번 쓰면 그리고. 보여 줄 이름도 받는다 |
| `--field <값>` | 분야나 기술 하나. 값(`agents`)과 보여 줄 이름(`AI 에이전트`) 모두 받는다 |
| `--type <값>` | 형태 하나. 예전 말인 `software`(서비스, 도구, 실행 환경)와 `problem-solving`(나머지)도 받는다 |
| `--kind <값>` | `code`, `article`, `decision`, `experiment`, `document`, `note` 가운데 하나. 그 종류의 기록만 남긴다 |
| `--highlight` | `highlight: true` 대표 작업만 |
| `--search <글>` | id·제목·다른 이름·요약·기록 제목에서 부분일치(대소문자 무시) |
| `--url <주소>` | 그 주소와 그 아래를 쓰는 기록만. 저장소를 지우거나 옮기기 전에 영향을 본다 |
| `--past` / `--no-past` | [지나간 것](#지나간-것-남기기)에 걸리는 기록만 / 빼고 |
| `--stats` | 목록 대신 통계 |
| `--format <값>` | `table`(탭 구분, 기본), `json`, `md` |

### 원하는 기준으로 묶기

같은 작업을 어느 축으로든 묶는다. 값이 여럿인 작업은 그 값마다 나오고, 수는 "작업"과 "나온 자리"로 나눠 센다.

```nu
python3 ai/scripts/works.py view --by domain                      # 분야마다
python3 ai/scripts/works.py view --by tech --where form=tool      # 도구만 골라 기술마다
python3 ai/scripts/works.py view --by problem --where domain=web --where context=team
python3 ai/scripts/works.py view --by domain --once               # 첫 값에만 한 번
python3 ai/scripts/works.py view --name tools-by-tech             # 저장한 묶음
```

자주 쓰는 묶음은 [`ai/works-views/`](../works-views/)`<id>.yaml`에 저장한다. 명령과 목록 파일이 같은 정의를 쓴다.

```yaml
title: "도구를 기술별로"
by: tech                  # form, domain, tech, problem, context 가운데 하나
where: ["form=tool"]      # 선택. 여러 개면 모두 맞아야 한다
once: false               # 선택. true 면 첫 값에만
layout: single            # 선택. single 은 짧은 목록 한 파일. split 은 분야별 묶음 하나만 쓴다
```

## 공개용 목록과 비공개 규칙

인사 담당자 등 외부에 보여 줄 목록은 공개 링크만 남겨 따로 만든다. 거르는 것은 세 가지다.

1. `private: true` 로 적은 기록
2. `_visibility.json` 의 `private_url_patterns` 에 맞는 주소(예: ChatGPT 대화, Notion 페이지, GitHub Projects)
3. `sync-visibility` 로 받은 로컬 캐시에 있는 비공개 저장소(`github.com/<owner>/<repo>`) 주소

공개 기록이 하나도 없는 작업은 빠진다. 비공개 저장소 이름 목록은 공개 저장소에 적지 않고 gitignore 한 로컬 캐시에만 둔다. `_visibility.json` 에는 URL 규칙만 둔다.

```nu
# 실행 환경: Windows Native Nushell 0.118 또는 Linux/WSL bash
# cwd: 저장소 루트 (ooMia/TIL)
# 사전 조건: gh 인증(선택, sync-visibility 에만), Python 3.8 이상
# 성공 기준: 종료 코드 0, 출력 파일에 "(비공개" 표시와 비공개 주소 0건
python3 ai/scripts/works.py sync-visibility   # gh repo list ooMia --limit 200 --json name,isPrivate → ai/works/.private-repos.local.json
python3 ai/scripts/works.py build --public-only --out ai/RECORDS.public.md
```

- `--out` 기본값은 `ai/RECORDS.public.md` 다. 기본 위치에 만들면 저장소 안 상대 링크가 그대로 맞는다. 다른 위치로 내보내면 그 위치에서 `ai/` 까지의 상대 경로로 링크를 고쳐 쓴다.
- `sync-visibility --from <파일>` 은 같은 `gh` 출력을 파일에서 읽는다(시험·오프라인용). `--owner`, `--limit` 로 인자를 바꾼다.
- `query --public` 도 같은 규칙으로 거른다. `check` 는 `private_url_patterns` 에 맞는 주소를 `private: false` 로 적으면 위반으로 잡고, 로컬 캐시에 있는 비공개 저장소 주소를 `private: false` 로 적으면 경고한다.

## 더하기

1. 먼저 위 방법으로 찾는다. 있는 작업이면 그 파일의 `records`에 더하고, 없으면 `ai/works/<id>.yaml`을 새로 만든다.
2. 직접 확인한 것만 적는다. 모르는 선택 필드는 지우고, 열지 못한 곳은 `checked: null`로 둔다.
3. 검사한다: `python3 ai/scripts/works.py check`. PR을 연 뒤 더한 커밋도 같은 검사를 받는다.
4. 작업 파일만 담아 PR을 올린다. 목록(`ai/RECORDS.md`, `ai/records/`)은 다시 만들지 않아도 된다. 여러 PR이 같은 목록을 고치면 서로 충돌하기 때문이다. 목록이 낡았다는 경고가 보이면 다음에 정리하는 사람이 `python3 ai/scripts/works.py build`로 한 번에 다시 만든다.

작업을 끝내면서 새로운 곳에 기록을 남겼다면, 그 기록도 같은 방법으로 더한다.

```yaml
id: codex-history            # 필수. 파일 이름과 같고 바꾸지 않는다
title: "Codex 대화 검색"      # 필수
aliases:                     # 옛 이름, 저장소 이름, 흔히 부르는 말
  - "codex-history-sql"
form: tool                   # 끝났을 때 무엇이 남았나 (1개)
domain: [agents, knowledge]  # 그 분야를 몰랐다면 할 수 없었나 (1~3개, 가장 가까운 것부터)
tech: [mcp, python, sqlite]  # 직접 코드를 쓰거나 설정했나 (없으면 지운다)
problem: [connect, isolate]  # 시작할 때 무엇이 어려웠나 (1~2개, form 이 record 면 지운다)
context: [personal, solo]    # 왜 하게 됐나(1개 이상) + solo 나 team
# role: "맡은 부분"          # team 이면 필수
# award: "받은 상"           # 있으면
# unverified: [period]       # 확인하지 못해 비워 둔 것
period:                      # YYYY-MM. 모르면 지운다
  start: "2026-11"
summary: "대화 기록을 따로 복사해 색인을 만들고 읽기만 되는 도구로 찾아보게 했다."  # 필수. 한 문장
highlight: true              # 선택. 대표 작업이면 true → RECORDS.md 위쪽에 나온다
related:                     # 관련 작업의 id
  - local-mcp
records:                     # 필수. 하나 이상
  - title: "원본을 두고 찾아보기"   # 링크에 보여 줄 글. 주소를 적지 않는다
    kind: article            # code, article, decision, experiment, document, note
    url: "https://oomia.github.io/articles/tech/log/codex-history-sql-mcp/"
    private: false           # 로그인하지 않아도 열릴 때만 false
    checked: "2026-12-31"    # 직접 열어 본 날. 못 열었으면 null
```

- `url`은 `https://` 주소다. 이 저장소의 파일은 `ai/`로 시작하는 경로로 적으면 파일이 있는지도 검사한다.
- GitHub의 파일이나 폴더는 커밋 해시로 고정한 주소를 쓴다.
- 글에서 링크할 때는 `[제목](주소)`로 쓰고, 비공개면 뒤에 `(비공개)`를 붙인다.
- 이 저장소는 공개다. `private: true`여도 비밀번호, 토큰, 서명된 주소, 연락처, 개인 경로는 적지 않는다. 다른 사람의 사적인 내용이 드러나는 제목도 쓰지 않는다.
- ChatGPT 대화, Notion 페이지처럼 `_visibility.json` 의 규칙에 맞는 주소는 `private: true` 로 적는다. `private: false` 로 적으면 `check` 가 위반으로 잡는다.
- `ai/works/` 에는 `<id>.yaml` 과 `README.md`, `_visibility.json`, `_axes.json`, `_past.json`, 점(.)으로 시작하는 로컬 파일만 둔다. 다른 파일이 있으면 `check` 가 위반으로 잡는다.

### 지나간 것 남기기

저장소나 글이 지워지거나 보관되거나 다른 것으로 바뀌어도 작업 파일의 기록은 지우거나 고치지 않는다. [`_past.json`](_past.json)의 `items`에 한 줄만 더하면 그 주소를 쓰는 모든 기록에 상태가 붙는다.

```json
{"target": "https://github.com/ooMia/example", "state": "gone", "since": "2027-01", "why": "지운 까닭", "now": null}
```

| 필드 | 뜻 |
| --- | --- |
| `target` | `https://` 주소의 앞부분이나 이 저장소의 `ai/` 경로. 주소는 그 아래 모든 주소에, `ai/works/<id>.yaml`은 그 작업에 걸린다. 여러 개가 걸리면 가장 긴 것을 쓴다 |
| `state` | `gone`(사라짐), `superseded`(대체됨), `retired`(접음), `outdated`(낡음), `archived`(보관됨). 판단 문장은 `_past.json`의 `states`에 있다. 둘 이상 맞으면 앞의 것을 쓴다 |
| `since` | 그렇게 된 때. 모르면 `null` |
| `why` | 까닭 한 문장 |
| `now` | 뒤를 이은 주소나 경로. 없으면 `null`. `superseded`면 꼭 적는다 |

- 저장소를 지우기 전에 `query --url <저장소 주소>`로 어느 작업이 쓰는지 본다.
- 끝난 작업이라고 모두 지나간 것은 아니다. 배운 것이 그대로 쓰이면 적지 않는다.
- 이 저장소의 문서도 `ai/` 경로로 적는다. 그 문서를 지웠다면 커밋 해시로 고정한 GitHub 주소로 적는다. 오래 안 고친 문서를 `legacy`로 볼지는 [2027-01-09 이후에 정한다](../analytics/churn-baseline/README.md#legacy-보관-재검토--2027-01-09-이후).
- 비공개 저장소는 이미 작업 파일에 나오는 것만 적는다.
- 더한 뒤 `check`로 검사한다. 쓰는 기록이 없는 주소는 경고한다.

### 분류 값 고르기

- 쓸 수 있는 값과 값마다의 판단 문장은 [`_axes.json`](_axes.json)에 있다. 문장이 맞는 값만 고른다. 목록에 없는 값은 `check`가 막는다.
- 축마다 질문이 하나다. 언어나 도구는 `tech`, 수업이나 대회는 `context`, 글이라는 모양은 `form`에 적고 `domain`에 섞지 않는다.
- **`domain`:** 스쳐 간 분야는 넣지 않는다. 웹 화면이 있어도 어려움이 캐시에 있었으면 `backend`다.
- **`tech`:** 읽기만 했거나 추천받은 기술은 넣지 않는다.
- **`context`:** 계기 하나 이상과 `solo`, `team` 가운데 하나를 함께 적는다. 기록에 다른 사람이 나오지 않으면 `solo`다. 일을 시킨 에이전트는 사람으로 세지 않는다.
- **새 값:** 세 작업 이상에 쓰일 때 `_axes.json`에 판단 문장과 함께 더한다. 그전에는 가장 가까운 값을 쓴다.
- **모르는 것:** 추측하지 않고 필드를 비운 뒤 `unverified`에 이름을 적는다. 쓸 수 있는 이름은 `period`, `form`, `domain`, `problem`, `context`, `team`, `role`이고, `team`은 혼자였는지 팀이었는지 모른다는 뜻이다. 비웠는데 적지 않았거나, 채웠는데 지우지 않으면 `check`가 막는다. 남은 것은 `grep -l "^unverified" ai/works/*.yaml`로 찾는다.

## 새 기록을 찾아볼 곳

| 곳 | 주로 있는 기록 | 여는 방법 |
| --- | --- | --- |
| [GitHub 저장소](https://github.com/ooMia?tab=repositories) | 코드, 결정(이슈·PR), 측정 | 비공개 저장소는 리포 주인의 권한이 필요하다 |
| [발행한 글](https://oomia.github.io/)과 [원고](https://github.com/ooMia/oomia.github.io.docs) (비공개) | 글, 근거 카드, 타임라인, PDF | 원고 저장소의 `content/` |
| [티스토리](https://spems.tistory.com/) | 서평, 학습과 설치 글 | 자동 조회가 막혀 브라우저로 연다 |
| [Velog](https://velog.io/@oomia) | Web3, 알고리즘, 환경 글 | 그냥 열린다 |
| [gist](https://gist.github.com/ooMia) | 짧은 스크립트, 번역 원고 | 그냥 열린다 |
| [Gravatar 프로필](https://gravatar.com/oomia6) | 밖에 공개한 주소 모음 | 그냥 열린다 |
| [SpeedRunEthereum](https://speedrunethereum.com/builders/0x4262Aa56B97f776C075883b6077719ca3B997023) | Solidity 챌린지 | 자동 조회가 막혀 브라우저로 연다 |
| 팀 저장소 [Inssiders](https://github.com/Inssiders), [Blog-chain](https://github.com/Blog-chain) | 팀 프로젝트 | 그냥 열린다 |
| [Notion 채팅 아카이브](https://app.notion.com/p/43938a0baa3281b3a0e0cbc36ea83b09) (비공개) | 지난 대화, 경험 인터뷰 | 리포 주인의 계정이 필요하다 |
| 이전 TIL 저장소 | 2026-12-23 이전의 이슈와 PR | 계정 정지로 열리지 않는다 |
| 에이전트 공유 작업 폴더 | 인계 노트, 조사 중간 자료 | 주소가 없어 `records`에 넣지 못한다. 남길 만한 것은 저장소로 옮긴 뒤 적는다 |
