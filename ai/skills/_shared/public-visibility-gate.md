# 공개 가시성 게이트

프롬프트·PR·문서·산출물을 쓰기 **전에** 출처와 내용의 가시성을 나눈다. 외부 검색 도구·에이전트는 비공개 저장소·비공개 문서를 열 수 없다. 규칙 정본은 [SECURITY.md](../../rules/SECURITY.md) `S-03`·`S-06`과 [COLLABORATION.md §5](../../COLLABORATION.md#5-근거-표시)다.

## 1. 공개 vs 비공개 경계

| 출처 | 쓰는 것 | 쓰지 않는 것 |
| --- | --- | --- |
| **공개** 저장소·공식 문서 | 정확한 canonical URL + **전체 commit SHA/버전** 고정 permalink(`/blob/<40자 SHA>/<path>`), 조회일 | 움직이는 브랜치 링크(`blob/main/…`), 죽은 링크 |
| **비공개** 저장소·문서·내부 관찰 | **자기완결 인라인 요약**(§2) | 비공개 URL·파일명, "링크 참고" 지시, 원문 대화 ID |

- 공개 범위는 추측하지 않고 `gh repo view --json visibility,isPrivate` 같은 실제 조회로 확인한다.
- `PRIVATE` 저장소는 공개 글·PR·프롬프트 어디에도 URL을 쓰지 않는다. 저장소 이름·경로·전체 SHA·PR/이슈 번호는 내부 근거 기록에 글자로만 적고, 커밋·PR·Actions Run·코드 검색·계정 링크와 스크린샷도 URL이므로 공개본에서 뺀다.
- 비공개 출처는 링크로 대신하지 않고 요약 안에 질문을 판단할 정보를 직접 넣는다. 지우다가 질문의 핵심이 사라지면 이름만 일반화한 **가상 예시**로 바꾼다.

## 2. 비공개 출처 인라인 요약 — 4요소

1. **구동 계약(contract):** 질문을 가르는 정확한 인터페이스 — 헤더 이름, API 시그니처, 에러 메시지, 상태 코드, 스키마 필드, 제약 문장.
2. **관찰 동작 vs 기대 동작:** "무엇을 했을 때 무엇이 관찰됐는가"(정확한 값)와 "무엇이어야 하는가"를 한 쌍으로.
3. **하드 경계:** 고정 제외, 라이선스·비용 한도, 대상 런타임·플랫폼.
4. **위생 제거(`S-03`·`S-06`):** 비밀값·토큰·API 키·쿠키·인증 헤더·이메일·UUID·내부 IP·계정명·개인 경로, 그리고 질문에 필요 없는 비공개 URL·파일명을 **전부 지운 뒤** 넣는다. 지우다가 질문의 핵심이 사라지면 이름만 일반화한 가상 예시로 바꾼다.

**나쁜 예 vs 좋은 예:**

```text
# 나쁜 예 — 외부 에이전트가 열 수 없는 비공개 링크·경로에 의존한다
비공개 저장소 example-org/example-repo의 docs/contract.md와
내부 컨트롤러의 CORS 응답 헤더 설정을 보고, 로컬 브라우저 호출이 깨지는 이유를 알려줘.
```

```text
# 좋은 예 — 링크 없이도 질문을 판단할 수 있게 자기완결로 요약한다
## Inline Context (Private Source Summary — No Link Required)
- 관찰 동작: 브라우저가 다른 포트의 로컬 TTS 엔드포인트를 호출하면
  사용자 정의 응답 헤더 `X-TTS-Engine`이 JS에서 `null`로 읽힌다.
- 기대 동작: 응답 헤더 `X-TTS-Engine`이 기대 엔진 값과 일치해야 하며,
  헤더가 없거나 다르면 응답을 폐기한다.
- 구동 계약: 로컬 TTS 컨트롤러가 응답에 `X-TTS-Engine: <엔진명>` 헤더를 반환한다.
- 고정 제약: 브라우저 런타임, 로컬 실행, 상업 이용 가능 라이선스만.
- 제외: 유료 API·상업 불가 에셋.
```

## 3. 비밀값·식별자 0건 목록 (`S-03`·`S-06`)

공개 저장소의 모든 브랜치와 PR 본문·첨부물·이미지·PDF·영상에 같은 기준을 적용한다. 다음은 **0건**이어야 한다.

- 비밀값 평문·전체 해시·인코딩 값·원문 일부 문자열, 토큰·API 키·쿠키·인증 헤더·`.env` 실값
- 계정명·개인 이메일·전화번호·실명, UUID, 내부 IP·터널·운영 식별자
- 개인 절대경로(Windows 드라이브 경로, 홈 디렉터리 경로), 불필요한 비공개 URL·파일명
- 원문 대화 ID·개인 대화 locator
- 첨부물의 탭·주소창·파일 메타데이터

- 루프백(`127.0.0.1`)이나 공개 문서에 명시된 IP 대역만 근거와 함께 예외로 적는다.
- Markdown 링크화·접기(`<details>`)·`hidden`·orphan 브랜치로 가려도 접근 제한이나 삭제가 아니다(`S-03`). 원문·Git 이력·검색 색인에 그대로 남는다.
- 공개 배포 파일의 무결성 확인용 체크섬은 허용한다. 사람이 읽는 글에는 금고 이름과 일치 여부만 적는다.
- 안전성을 확인할 수 없으면 일반화한 도식으로 대체하거나 사유를 적고 생략한다. 원본을 올리기 전에 제거하고 최종 파일을 다시 확인한다.

## 4. PR·발행 전 위생 검사

- [ ] 저장소 공개 범위(`visibility`)를 실제로 확인했고, 비공개 저장소의 URL·파일명·링크가 0건이다.
- [ ] §3 금지 목록이 본문·첨부물·메타데이터에 0건이다(원본에 있던 값도 옮기지 않았다).
- [ ] 공개 출처는 canonical URL + 전체 SHA/버전 + 조회일로 고정했고, 움직이는 브랜치 링크가 없다.
- [ ] 내부 상대 링크가 실제 파일·앵커로 열리고, 외부 공개 링크는 비로그인으로 열린다.
- [ ] GitHub에 게시했다면 `.body_html`을 읽어 의도치 않은 리터럴 `**`와 `<del>`이 0건이다.
- [ ] 자동 검사만 믿지 않고 최종 산출물을 다시 읽어 개인 경로·비공개 도메인·식별자가 없는지 확인했다.

이 기준을 쓰는 스킬: [search-verification](../search-verification/SKILL.md) · [snapshot-essay-writer](../snapshot-essay-writer/SKILL.md) · [interview](../interview/SKILL.md) · [technical-writing](../technical-writing/SKILL.md) · [theme-concept-synthesis](../theme-concept-synthesis/SKILL.md) · [evidence-led-review-handoff](../evidence-led-review-handoff/SKILL.md) · [review-feedback-calibration](../review-feedback-calibration/SKILL.md) · [ui-ux-architecture](../ui-ux-architecture/SKILL.md)
