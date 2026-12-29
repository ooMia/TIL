# 공식 출처 검증 기록 — ui-ux-architecture

**확인 일시:** 2026-12-30 (Asia/Seoul). 아래는 세 공식 문서(Apple은 HIG `.md`와 WWDC25 세션 포함)를 직접 열어 확인한 발췌다. 표시 구분:

- **공식 사실** — 원문에 직접 적힌 내용(짧은 인용 포함)
- **합성** — 여러 공식 원칙을 조합해 이 스킬이 만든 절차·임계값·표. 공식 문서에 없는 내용이다.

원문은 개정될 수 있다. 결정에 쓰기 전에 아래 URL을 다시 열어 최신 내용을 확인한다. 인용은 원문의 짧은 구절만 옮겼고, 의역한 요지는 "요지"로 표시했다.

- **실시간 fetch 엔드포인트 실측표(2026-12-30)와 Apple 종속 KEEP/FILTER OUT 치환 규칙:** [hig-fetch-protocol.md](hig-fetch-protocol.md)

---

## 1. NN/g — 10 Usability Heuristics for User Interface Design

- **URL:** https://www.nngroup.com/articles/ten-usability-heuristics/
- **저자:** Jakob Nielsen · **게시:** 1994-04-24 · **최종 검토:** 2024-01-30
- **문서 성격(공식):** "broad rules of thumb and not specific usability guidelines"
- **변경 이력(공식):** 원문 각주에 따르면 정의 문구는 다듬어졌지만 10개 휴리스틱 자체는 1994년 이후 바뀌지 않았다.

**10개 공식 이름(공식):**

1. Visibility of System Status
2. Match Between the System and the Real World
3. User Control and Freedom
4. Consistency and Standards
5. Error Prevention
6. Recognition Rather than Recall
7. Flexibility and Efficiency of Use
8. Aesthetic and Minimalist Design
9. Help Users Recognize, Diagnose, and Recover from Errors
10. Help and Documentation

**이 스킬이 직접 쓰는 6개 발췌(공식):**

| # | 원문 발췌 | 요지 |
| :---: | --- | --- |
| #1 | "The design should always keep users informed about what is going on, through appropriate feedback within a reasonable amount of time." / "no action with consequences to users should be taken without informing them." / "Present feedback to the user as quickly as possible (ideally, immediately)." | 상태를 합리적 시간 안에 알리고, 결과가 있는 행동은 먼저 알린다; 피드백은 가능한 즉시 |
| #2 | "The design should speak the users' language. Use words, phrases, and concepts familiar to the user, rather than internal jargon." | 내부 전문어 대신 사용자 언어·개념을 쓴다 |
| #4 | "Users should not have to wonder whether different words, situations, or actions mean the same thing. Follow platform and industry conventions." | 내부 일관성 + 외부(플랫폼·업계) 관례 |
| #5 | "Good error messages are important, but the best designs carefully prevent problems from occurring in the first place." / "Slips are unconscious errors caused by inattention. Mistakes are conscious errors based on a mismatch between the user's mental model and the design." / "Avoid slips by providing helpful constraints and good defaults." | 실수(slip)와 착오(mistake) 구분; 제약·좋은 기본값·확인으로 예방, 비용 큰 오류부터 |
| #6 | "Minimize the user's memory load by making elements, actions, and options visible. The user should not have to remember information from one part of the interface to another." | 기억 대신 인식; 필요한 정보를 보이게 |
| #9 | "Error messages should be expressed in plain language (no error codes), precisely indicate the problem, and constructively suggest a solution." | 평문·코드 없는 오류, 문제를 정확히, 해결책 제시 |

**나머지 4개(공식 이름만):** #3 User Control and Freedom("clearly marked 'emergency exit'", Undo/Cancel), #7 Flexibility and Efficiency of Use(단축키·개인화·맞춤), #8 Aesthetic and Minimalist Design(핵심만 남기고 불필요한 요소 제거), #10 Help and Documentation(검색 가능하고 맥락에 맞는 도움말). 스킬 본문은 필요할 때 이 이름들만 인용한다.

**주의점:** 원문은 휴리스틱이 구체적 사용성 지침이 아니라고 못 박는다. NN/g 번호를 특정 디자인의 "정답"이나 합격 기준처럼 쓰지 말고 평가 렌즈로만 쓴다.

---

## 2. Apple HIG — Layout

- **URL(열람 원문):** https://developer.apple.com/design/human-interface-guidelines/layout.md
- **HTML 페이지:** https://developer.apple.com/design/human-interface-guidelines/layout (수집 도구 시점 HTTP 500, curl 실측 시 JS 셸 HTML 200 18,161 B — 본문은 공식 `.md` 원문으로 확인)
- **날짜:** 페이지에 별도 게시·개정 날짜 표기 없음(문서 하단 `Copyright © 2026 Apple Inc.`). 확인 시점 기준 최신 문서다.

**Visual hierarchy — 5개 원칙(공식 발췌/요지):**

1. **상대 중요도 순 배치:** "Order content by relative importance." 사람은 위→아래, 앞(leading)→뒤 순으로 보므로 가장 중요한 항목을 창·디스플레이의 위·앞쪽에 둔다. RTL은 시스템 컴포넌트로 읽기 순서를 맞춘다.
2. **정렬·들여쓰기:** "Align elements to make them easier to scan, and use indentation to convey hierarchy." 정렬된 항목은 관련 있다고, 들여쓴 항목은 종속이라 인식한다.
3. **그룹화:** "Group related items to clearly express related information or functions." 여백(negative space), 컨테이너 모양, 구분선으로 관련·무관을 나눈다.
4. **점진적 공개:** "Use progressive disclosure to make layouts cleaner and easier to interact with." 내용·선택지가 너무 많으면 빨리 찾기 어려우므로 공개 삼각형, 메뉴, 중첩 뷰로 처음 보이는 분량을 줄인다.
5. **컨트롤과 콘텐츠 구분:** "Differentiate controls from content." 컨트롤과 콘텐츠가 구분되어 보이게 한다(Liquid Glass [FILTERED: Liquid Glass → 반투명·배경 대비 레이어]/스크롤 엣지 효과 등).

**Adaptability 발췌(공식):**

- "Determine layout based on size classes, not device type or orientation."
- "Keep functionality the same as size classes change, and keep layout changes recognizable and familiar to the platform."
- "you can change the amount of functionality that's visible onscreen as the amount of space changes. Consider taking advantage of larger spaces to switch from a tab bar to a sidebar or expose functionality that might otherwise be grouped into an overflow menu."

---

## 3. Apple HIG — Disclosure controls

- **URL:** https://developer.apple.com/design/human-interface-guidelines/disclosure-controls.md
- **HTML 페이지:** https://developer.apple.com/design/human-interface-guidelines/disclosure-controls

**발췌(공식):**

- 정의: "Disclosure controls reveal and hide information and functionality related to specific controls or views."
- "Use a disclosure control to hide details until they're relevant. Place controls that people are most likely to use at the top of the disclosure hierarchy so they're always visible, with more advanced functionality hidden by default."
- 공개 삼각형: "Provide a descriptive label when using a disclosure triangle. Make sure your labels indicate what is disclosed or hidden, like 'Advanced Options.'"
- 공개 버튼: "Place a disclosure button near the content that it shows and hides." / "**Use no more than one disclosure button in a single view.** Multiple disclosure buttons add complexity and can be confusing."
- 플랫폼: 공개 버튼은 AppKit 기준(`pushDisclosure`), iOS·iPadOS·visionOS는 SwiftUI `DisclosureGroup`, "Not supported in tvOS or watchOS." (웹 적용 시 `<details>/<summary>` · `aria-expanded`로 치환)

**주의점:** "한 뷰에 공개 버튼 최대 1개"는 Disclosure buttons 절의 공식 규칙이다. 공개 삼각형(트리·목록용)과 공개 버튼(특정 컨트롤용)은 역할이 다르다. 스킬 §4·§6의 "한 뷰 공개 버튼 최대 1개"는 이 규칙을 따른 것이다.

---

## 4. Apple WWDC25 세션 359 — Design foundations from idea to interface

- **URL:** https://developer.apple.com/videos/play/wwdc2025/359/
- **게시:** 2025-06-09 · **형식:** WWDC25 세션(대본 확인) · **챕터:** Structure(1:11) · Navigation(4:55) · Content(8:19) · Visual Design(13:28)

**발췌(공식):**

- 정보 구조: "The first thing I do is write down everything the app does — features, workflows, even nice-to-haves." 그다음 다른 사람의 사용 시점·방식을 상상해 적고, "removing features that aren't essential, renaming things that aren't clear, and grouping those that naturally belong together."
- 내비게이션: "tabs are for navigation, not for taking action." 탭이 늘수록 결정이 늘고 앱이 실제보다 복잡해 보인다.
- 점진적 공개: "showing only what's necessary upfront — just enough to help people get started then revealing more as they interact."
- **그룹핑 3축:**
  - **시간:** "Grouping content by time is one of the most frequent ways: think about how helpful is to find your Recent files, or continue watching..." 계절·현재 이벤트도 포함.
  - **진행:** "Grouping by progress helps people pick up where they left off like draft emails, or an ongoing class."
  - **패턴:** "grouping by patterns is about surfacing relationships things that belong together, like related products."
  - 세 축의 목적: "help reduce choice overload and make the app feel one step ahead".

**주의점:** 세션 대본은 "그룹핑 아이디어"를 제시한 것이며, 3개만 유일한 분류라고 주장하지 않는다. 스킬의 "3축"은 이 세션의 예시를 그대로 옮긴 것이다.

---

## 5. Material Design 3 — Navigation rail

- **URL:** https://m3.material.io/components/navigation-rail/overview
- **개정 표기:** 페이지 내 "M3 Expressive update — May 2025". 기본 페이지의 별도 최종 수정일은 화면에 표시되지 않는다.

**발췌(공식):**

- 요약: "Navigation rails let people switch between UI views on mid-sized devices"
- "Use navigation rails in medium, expanded, large, or extra-large window sizes"
- "Can contain 3-7 destinations plus an optional FAB"
- "Always put the rail in the same place, even on different screens of an app"
- 전환: "Collapsed and expanded navigation rails can transition between each other on any device, including: 1. Large or medium window size classes like tablets 2. Compact window size classes like phones in portrait orientation"
- **May 2025 M3 Expressive:**
  - "A collapsed and expanded navigation rail have been introduced to replace the baseline nav rail."
  - "The expanded nav rail is meant to replace the navigation drawer"
  - "The baseline navigation rail is no longer recommended"
  - "Collapsed: replaces baseline nav rail" / "Expanded: replaces navigation drawer"
  - "The collapsed and expanded navigation rails match visually and can transition into each other"
  - 펼친 레일: modality non-modal/modal, 동작 transition to collapsed / hide when collapsed. 활성 라벨 색 변경(on surface variant → secondary).
- M2와의 차이: "M3: The navigation rail uses a pill-shaped active indicator to communicate which destination is active" (M2는 아이콘 색·굵기·채움).
- 가용성(공식 표): Flutter Available, Jetpack Compose Available, Jetpack Compose: Expressive Available, Android Views(MDC-Android) Available, MDC-Android Expressive Available, **Web Unavailable, Web: Expressive Unavailable**.

**주의점:** Web 공식 구현이 없다. 웹에서는 설계 원칙·토큰만 차용해 직접 구현해야 한다. "mobile은 하단 내비" 같은 구체 드롭다운은 M3 페이지가 직접 말한 것이 아니라 `합성`이다(스킬 §3.3).

---

## 6. 합성 목록 — 공식 문서에 없는 것

아래는 이 스킬이 만들거나 조합한 것이다. 공식 출처를 인용할 때 이 항목을 "공식"이라고 적지 않는다.

| 항목 | 위치 | 만들어진 근거 |
| --- | --- | --- |
| 4단계 워크플로(재구성 → 사용 사례 진단 → 대안 비교 → 출처 고정·검증) | `SKILL.md` §2 | 작성 절차(합성). WWDC25 IA 절차(기록 → 상상 → 정리)를 일부 차용 |
| "사실 vs 가정" 분리와 모순 표시 | §2-1 | 작성 절차(합성) |
| 설정 분류 3축(빈도·파급력·위험도)과 배치표 | §4.1 | 합성. NN/g #5·#6, Apple HIG Disclosure, M3 레일 원칙을 설정 영역에 결합 |
| 안전장치 5종(프리셋·기본값 diff·초기화·재시작 필요 배지·비가역 확인) | §4.2 | 합성. NN/g #1·#5·#9와 HIG 점진적 공개에서 도출 |
| 내비게이션 후보 비교표(수평 탭·스텝퍼·레일·드로어·커맨드 팔레트) | §5 | 합성. 각 칸의 관련 원칙만 출처로 표기 |
| 3기둥 합성표 | §3.4 | 합성 매핑 |
| "데스크톱 펼친 레일 · 좁은 창 접힘/하단 내비로 같은 이름·순서 유지" | §3.3, §5 | 합성. M3의 collapsed↔expanded 전환 규칙과 HIG Adaptability를 웹 반응형에 적용 |
| 검증 크기 1440px · 390px, 체크리스트 항목(상태 배지 단일 출처, 비활성 vs 숨김, 주 CTA 중복 0, prefers-reduced-motion) | §6 | 합성 검증 항목. 일부는 NN/g·HIG 원칙을 번역한 것 |
| 재사용 프롬프트 골격 | §8 | 합성 |
| `#7(합성)` 표기 | §5 | 커맨드 팔레트는 NN/g #7 Flexibility and Efficiency of Use를 연상시키지만, NN/g이 커맨드 팔레트를 직접 언급한 것은 아님 |

## 7. 재검증 방법

```text
URL: https://www.nngroup.com/articles/ten-usability-heuristics/
URL: https://developer.apple.com/design/human-interface-guidelines/layout.md
URL: https://developer.apple.com/design/human-interface-guidelines/disclosure-controls.md
URL: https://developer.apple.com/videos/play/wwdc2025/359/
URL: https://m3.material.io/components/navigation-rail/overview
```

1. NN/g: "Last reviewed" 날짜와 10개 이름·정의가 같은지 본다.
2. Apple HIG: `layout.md`의 `Visual hierarchy` 5문단과 `Adaptability` 문장, `disclosure-controls.md`의 공개 버튼 최대 1개 문장을 대조한다.
3. WWDC25 359: 대본의 그룹핑 3축(시간/진행/패턴)과 "tabs are for navigation, not for taking action" 문장을 대조한다.
4. M3: `3-7 destinations`, `same place`, `May 2025` Expressive 개정, Web 가용성 표를 대조한다.
5. 바뀐 부분이 있으면 이 파일을 먼저 고치고 `SKILL.md`의 매핑을 따라 고친다.
