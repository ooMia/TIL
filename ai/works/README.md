# ai/works — 작업마다 기록이 어디 있는지 적는 곳

작업 하나가 파일 하나다. 여기 있는 `<id>.yaml`이 원본이고, 한눈에 보는 목록 [`RECORDS.md`](../RECORDS.md)는 이 파일들에서 만든다. 내용을 옮겨 적지 않고 위치만 가리킨다.

## 찾기

이름을 대충만 알아도 된다. 제목, 옛 이름, 저장소 이름이 모두 검색된다.

```bash
grep -rli "업사이드" ai/works     # 작업 파일을 찾는다
grep -i "업사이드" ai/RECORDS.md  # 한 줄에서 모든 위치를 본다
```

## 더하기

1. 먼저 위 방법으로 찾는다. 있는 작업이면 그 파일의 `records`에 더하고, 없으면 `ai/works/<id>.yaml`을 새로 만든다.
2. 직접 확인한 것만 적는다. 모르는 선택 필드는 지우고, 열지 못한 곳은 `checked: null`로 둔다.
3. 검사한다: `python3 ai/scripts/works.py check`
4. 작업 파일만 담아 PR을 올린다. 목록은 다시 만들지 않아도 된다. 여러 PR이 같은 목록을 고치면 서로 충돌하기 때문이다. 목록이 낡았다는 경고가 보이면 다음에 정리하는 사람이 `python3 ai/scripts/works.py build`로 한 번에 다시 만든다.

작업을 끝내면서 새로운 곳에 기록을 남겼다면, 그 기록도 같은 방법으로 더한다.

```yaml
id: codex-history            # 필수. 파일 이름과 같고 바꾸지 않는다
title: "Codex 대화 검색"      # 필수
aliases:                     # 옛 이름, 저장소 이름, 흔히 부르는 말
  - "codex-history-sql"
type: software               # 필수. software 또는 problem-solving
fields:                      # 필수. 아래의 이미 쓰는 값을 먼저 고른다. 첫 값이 목록의 묶음이 된다
  - agents
period:                      # YYYY-MM. 모르면 지운다
  start: "2026-11"
summary: "대화 기록을 따로 복사해 색인을 만들고 읽기만 되는 도구로 찾아보게 했다."  # 필수. 한 문장
related:                     # 관련 작업의 id
  - local-mcp
records:                     # 필수. 하나 이상
  - title: "원본을 두고 찾아보기"   # 링크에 보여 줄 글. 주소를 적지 않는다
    kind: article            # code, article, decision, experiment, document, note
    url: "https://oomia.github.io/articles/tech/log/codex-history-sql-mcp/"
    private: false           # 로그인하지 않아도 열릴 때만 false
    checked: "2026-12-31"    # 직접 열어 본 날. 못 열었으면 null
```

- `fields`에 이미 쓰는 값: `agents`, `infra`, `security`, `publishing`, `voice`, `web3`, `java`, `web`, `mobile`, `learning`, `unsorted`.
- `url`은 `https://` 주소다. 이 저장소의 파일은 `ai/`로 시작하는 경로로 적으면 파일이 있는지도 검사한다.
- GitHub의 파일이나 폴더는 커밋 해시로 고정한 주소를 쓴다.
- 글에서 링크할 때는 `[제목](주소)`로 쓰고, 비공개면 뒤에 `(비공개)`를 붙인다.
- 이 저장소는 공개다. `private: true`여도 비밀번호, 토큰, 서명된 주소, 연락처, 개인 경로는 적지 않는다. 다른 사람의 사적인 내용이 드러나는 제목도 쓰지 않는다.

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
