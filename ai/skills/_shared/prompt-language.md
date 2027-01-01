# 프롬프트 언어 — 영어로 쓰고, 사용자 응답만 한국어

외부 검색 엔진·다른 에이전트에 넘기는 프롬프트는 **영어로 쓴다.** 출력 제약 한 줄로 사용자에게 돌아오는 최종 응답만 한국어로 받는다. 검색·추론은 영어로 하고, 사용자가 읽는 결과는 한국어다.

## 1. 규칙

- [search-verification](../search-verification/SKILL.md) Template C, 위임 프롬프트, 리뷰 프롬프트 등 **모든 프롬프트 본문**을 영어로 쓴다.
- 모든 프롬프트에 출력 제약을 **한 줄 그대로** 넣는다: `Respond to the user in Korean.`
  - 추론·검색·중간 표는 영어로 두고, 최종 사용자 응답만 한국어로 돌려받는다.
- 한국어로 초안을 잡았더라도 넘기기 전에 영어로 옮긴다. 한국어 문장을 그대로 붙여 넣지 않는다.

## 2. 한국어를 그대로 두는 것 — 인용 데이터

영어 프롬프트 안에서도 아래는 **번역하지 않고 원문 그대로** 인용한다.

- 원문 출처 인용 — 사용자 발언, 한국어 문서·이슈 문장
- UI 라벨·화면 문구 — 예: `새 탭 추가`
- 한국어 산출물 자체가 결과물인 경우 — `essay-500.md`, 한국어 블로그 산문 등

인용은 따옴표나 코드로 감싸 "번역 대상이 아닌 데이터"임을 분명히 한다.

## 3. 최소 골격 (3줄)

```text
[Task] <what to do — in English>
[Constraints] <hard boundaries; verbatim Korean quotes, UI labels, Korean deliverables stay as-is>
Output: Respond to the user in Korean.
```

- 긴 위임 프롬프트는 이 3요소를 축으로 삼아 [search-verification](../search-verification/SKILL.md) Template C의 절을 붙인다.

## 4. 위생과 보존

- 프롬프트에 비공개 URL·파일명·비밀값·개인 경로를 넣지 않는다([공개 가시성 게이트](public-visibility-gate.md)).
- 영어로 옮기며 고유명사·명령·경로·수치를 바꾸지 않는다. 번역 때문에 의미가 달라지면 원문을 괄호 안에 병기한다.

이 기준을 쓰는 스킬: [search-verification](../search-verification/SKILL.md) · 위임·리뷰 프롬프트 전반
