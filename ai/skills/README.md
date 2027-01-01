# TIL 스킬

`ai/skills/`의 스킬과 공통 단위 문서다. 각 스킬은 같은 골격을 따르고, 반복되는 규칙은 `_shared/` 문서로 링크한다.

## 스킬 표준 골격 (5부)

모든 `SKILL.md`는 이 순서를 따른다. frontmatter는 `ai/scripts/check-frontmatter.py`를 통과해야 한다.

1. **frontmatter** — `name` + `description`
2. **1줄 굵은 요약** — 이 스킬이 무엇을 맡는지 한 문장
3. **`경계:` 줄** — `../_shared/` 공통 단위와 이웃 스킬로 역할 경계를 밝힌다
4. **`## 0. 최소 체크리스트`** — 착수 전에 복사해 두는 체크리스트
5. **본문** — 워크플로·템플릿·안티패턴·완료 보고 형식

## `_shared/` 공통 단위 모듈

스킬 사이에 반복되는 일반 규칙은 여기 한 곳에 두고 링크로 잇는다. 스킬 본문은 스킬 고유의 절차·템플릿·예시에 집중한다.

| 모듈 | 내용 | 주로 쓰는 스킬 |
| --- | --- | --- |
| [evidence-and-sources.md](_shared/evidence-and-sources.md) | 근거 3등급(1차 공식 스펙·코드 실측 / 커뮤니티·추론 / 확인 안 함), 출처 고정(canonical URL + 전체 SHA/버전/조회일), 사실·가정·추론·미확인 구분(`A-08`·`A-14`) | search-verification · snapshot-essay-writer · technical-writing · ui-ux-architecture · evidence-led-review-handoff · review-feedback-calibration · interview · theme-concept-synthesis · controlled-divergence |
| [public-visibility-gate.md](_shared/public-visibility-gate.md) | 공개/비공개 경계, 비공개 출처 인라인 요약 4요소, 비밀값·토큰·이메일·UUID·내부 IP·비공개 URL·파일명 0건(`S-03`·`S-06`), PR·발행 전 위생 검사 | search-verification · snapshot-essay-writer · interview · technical-writing · theme-concept-synthesis · evidence-led-review-handoff · review-feedback-calibration · ui-ux-architecture |
| [ownership-separation.md](_shared/ownership-separation.md) | ① 사용자 정의·결정 / ② 에이전트 수행·제안(수용) / ③ 미확인·기억 안 남 구분, append-only 리비전·충돌 보존, 에이전트 작업을 사용자의 공으로 쓰지 않기(`OWNER_PROFILE §5.5`) | interview · technical-writing · snapshot-essay-writer · theme-concept-synthesis · evidence-led-review-handoff |
| [guided-conversation.md](_shared/guided-conversation.md) | 대화 공통 규칙 — **1턴 1질문 심층형**(학습 확인·기술 Q&A·초안 가이드) vs **4–5건 배치 회상형**(독립 맥락 다건·기억/역할/소유권 경계) 결정표, 대화 진행·근거와 공백·기록과 공개 경계 | interview · guided-draft · guided-qa |
| [prompt-language.md](_shared/prompt-language.md) | 외부 검색·에이전트 위임 프롬프트는 영어로 쓰고, 출력 제약 한 줄 `Respond to the user in Korean.`로 최종 응답만 한국어. 한국어 원문 인용·UI 라벨·한국어 산출물은 인용 데이터로 보존, 최소 3줄 골격(`[Task]`/`[Constraints]`/`Output:`) | search-verification · 위임·리뷰 프롬프트 전반 |

## 빠른 탐색 규칙

키워드 사전을 기억에 쌓아 두지 않는다. 필요할 때 저장소를 최신 상태로 맞추고 `ai/skills/README.md`를 기준으로 검색한다.

```bash
git clone https://github.com/ooMia/TIL.git   # 최초 1회
git -C TIL pull --ff-only                     # 이후 갱신
rg -n '<찾을 말>' TIL/ai/skills/README.md TIL/ai/skills/
```

- 스킬을 고를 때는 아래 목록의 한 줄 설명과 각 `SKILL.md`의 `경계:` 줄을 먼저 보고 해당 파일만 연다.
- 공통 규칙은 `_shared/` 문서를 한 번만 읽고 링크로 잇는다.

## 스킬 목록

- [근거로 이어받는 리뷰](evidence-led-review-handoff/SKILL.md): 수신·검토·권한을 구분하고 정확한 원문과 리비전에서 이어받는다. 사례: v1 Issue #42 답변 대상 오류(댓글 7892637741), v1 PR #43 댓글 수정(댓글 7891730761), v1 PR #44 댓글 수정(댓글 7892104052).
- [리뷰 판단의 재현 시험](review-feedback-calibration/SKILL.md): 지지·반박·접근 불가를 대조해 근거에 반응하는지 본다. v1 Issue #45 파일럿(댓글 7893884312)에서는 링크와 세션이 동시에 바뀌었으므로 어느 쪽이 결과를 바꿨는지 판단하지 않는다.
- [해시 고정 스냅샷 에세이 쓰기](snapshot-essay-writer/SKILL.md): 저장소 한 시점을 전체 커밋 SHA로 고정해 코드·git 이력·PR·실행 결과로만 쓴다. 검토자용 근거 기록과 독자용 글을 나누고, 민감정보 위생·배포 전 검증 게이트를 통과한다.
- [기술 글 작성](technical-writing/SKILL.md) · 계층 1은 독자용 산문과 [논증](technical-writing/references/argumentative-writing.md), 계층 2는 [사이트 렌더링](technical-writing/references/oomia-github-io.md), 계층 3은 [에이전트 작업 계약](technical-writing/references/agent-brief-and-checks.md)(글 카드·근거 4등급·PR 전 검사)을 다룬다.
- [글쓴이의 판단을 살리는 글쓰기](writing-judgment/SKILL.md) · 글은 정리됐지만 선택한 이유가 보이지 않을 때 쓴다. [목적별 선호 원문](writing-judgment/references/preferences.md)을 고르고 판단을 복원한 뒤 ai-doc-fatigue로 다듬는다. [데이터 기반 실험](writing-judgment/references/experiments.md)과 [편집 실습](writing-judgment/references/practice.md)에서 압축 전후를 비교한다.
- [AI 문서 피로 줄이기](ai-doc-fatigue/SKILL.md): 사람이 읽을 AI 문서에서 독자에게 넘어간 일(선별·복원·해독·검증)을 내용·형식·구조 순서로 되가져온다. [작업 예시](ai-doc-fatigue/references/worked-example.md)와 [근거 기록](ai-doc-fatigue/references/sources.md)이 있다. 채택 전에는 묻힌 변경이 있는 긴 PR 본문 하나를 주고, 그 변경을 첫 화면으로 올리면서 조건과 `확인 안 함`을 남기는지 본다.
- [컨셉 이미지·와이어프레임 합성 테마 제작](theme-concept-synthesis/SKILL.md): 컨셉 이미지(팔레트·재질·모티프)와 와이어프레임(구조·밀도·배치)을 분리해 받아 토큰→컴포넌트 순으로 Light/Dark 테마를 양산하고, 이미지발 오타 HEX·가짜 수치·깨진 한글을 차단하며 임베드 호스트 배경 방어와 Playwright 대비 4.5:1·`archive/` 승격·Attribution을 통과한다. 사례: canvas-core-mcp PR #31 Pine Overprint Light Theme 임베드 배경 버그.
- [UI/UX 아키텍처](ui-ux-architecture/SKILL.md): 코드 작성 전에 흐름·IA·내비게이션·설정 구조를 4단계로 진단·설계한다 — NN/g 10 Usability Heuristics(평가), Apple HIG Layout·Disclosure controls(시각 위계·점진적 공개·그룹핑 3축), Material Design 3 Navigation rail(3–7개 목적지·위치 고정·collapsed↔expanded)의 3기둥과 빈도·파급력·위험도 설정 매트릭스, 1440/390 검증 체크리스트. 검증 발췌는 [공식 출처 기록](ui-ux-architecture/references/official-sources.md).
- [조사·검증 (가설 검증형 · 선택지 비교형)](search-verification/SKILL.md): 결정 전 조사를 `C-09` 소스 컨텍스트 고정 → 공개는 URL+고정 SHA·비공개는 링크 없이 인라인 요약(구동 계약·관찰 vs 기대·하드 경계, 위생 0건) → 근거 등급(1차/커뮤니티·추론/확인 안 함) → 반증·실패 모드 최소 3개 → 전역 선결정 vs 하위 자체 결정 → Template A(가설 판정+최소 PoC)/B(A vs B 매트릭스+조건 분기)/C(외부 위임 프롬프트)로 판정한다. 채워진 골격은 [작업 예시](search-verification/references/worked-examples.md).
- [통제된 발산·수렴](controlled-divergence/SKILL.md): 여러 속성이 얽힌 대안을 무작위 나열이나 한 축씩 조정(OFAT) 대신 가장 단순한 방법부터 골라 구조적으로 다른 3–4개 후보로 발산하고 반증 가능한 기준으로 수렴한다. 발산을 건너뛰는 관문, 6단 방법 사다리, 3문항 상호작용 점검(역전 테스트·대각선 프로브·유전성 필터), 6단계 실행 프로토콜, 도메인 조정 훅 4개, 라운드당 후보 수의 근거와 한계는 [방법 비교와 출처](controlled-divergence/references/methods-and-sources.md).
- [배치 인터뷰 (기억·판단·소유권 경계)](interview/SKILL.md): 카드·버튼은 주관적 의견이 필요 없는 닫힌 선택에만 쓰고, 기억·판단·이유는 번호 태그(`[R1-1]`) 평문 배치로 묻는다 — 독립 맥락 4–5건을 한 라운드에 병렬로, 저장소 라벨+1–2줄 회상 요약+아는 것/빈 곳+질문 1개, `기억 안 남`/`에이전트 주도` 허용, 1차 자료 대조와 `확인 필요`, 구조 정리는 전제+근거 기본 결정, ① 사용자 결정/② 에이전트 수행(수용)/③ 미확인 분리. 채워진 골격은 [작업 예시](interview/references/worked-examples.md). 대화 공통 규칙은 [_shared/guided-conversation.md](_shared/guided-conversation.md).
- [지원 서류 만들기](job-application/SKILL.md): 저장된 생각과 인터뷰를 먼저 열고, 인터뷰 먼저와 초안 먼저 중 시작 방식을 고르게 한 뒤, 기여 주장 한 문장과 그 근거로 이력서·포트폴리오·지원 답변을 만든다. 새로 들은 답은 다음 지원을 위해 저장한다.

이 문서는 검토 후보이지 운영 정책이나 스킬 설치 결과가 아니다. 저장소에서 직접 읽으며 각 앱의 자동 발견은 가정하지 않는다. 채택 전 인수 스킬은 처음 보는 댓글 수정 또는 새 HEAD 한 건을 읽기 전용으로 넘겨 같은 리비전의 중복과 새 판단을 구별하는지 본다. 재현 시험 스킬은 같은 문체로 지지·반박 두 사례와 자료 미확인 한 사례를 주고 근거에 따라 처분이 달라지는지 본다. 스냅샷 에세이 스킬은 공개 저장소 한 곳의 지정 커밋을 주고 근거 기록과 글을 따로 만들며, 글에 평문 커밋 해시와 비공개 저장소 URL이 0건인지 본다. 테마 합성 스킬은 컨셉 이미지와 와이어프레임을 따로 주고 토큰→컴포넌트 순서·이미지발 가짜 수치 차단·임베드 호스트 배경 방어·대비 4.5:1 검증 절이 생기는지 본다. 글 작성 스킬은 짧은 PR 기록을 주고 독자용 글과 근거 기록을 나누며, 리드 결론·지시와 권고 구분·본문 평문 해시 0건·발행 확장자에서 지원하지 않는 표기 0건·논증 기준 점검을 하는지 본다. 조사 검증 스킬은 가설 1건과 A/B 선택지 1건을 주고 공개 출처는 고정 SHA 참조로, 비공개 출처는 링크·파일명 없이 인라인 요약으로 바꾸며, 반증·실패 모드 3개 이상과 `확인 안 함`·뒤집힘 조건·FinOps 한도를 남기는지, 위임 프롬프트의 공개 참조와 비공개 인라인 요약 절이 분리되고 비밀값·이메일·UUID·내부 IP·비공개 URL이 0건인지 본다. 인터뷰 스킬은 역할 모호 항목 4건을 주고 열린 질문에 버튼 없이 저장소 라벨·회상 맥락·질문 1개를 붙인 한 라운드와 미응답 이월·`확인 필요` 대조·전제+근거 기본 결정·소유권 3분류를 남기는지, 공개 기록에 비공개 정보가 0건인지 본다. 통제된 발산 스킬은 축 3–6개가 얽힌 범주형 결정 하나를 주고, 발산 관문·결합 지도·구조적으로 다른 후보 3–4개·후보별 탈락 기준·종료 조건을 평가 전에 정하는지, 허수아비로 수를 채우거나 확인 없는 스크리닝을 결론으로 쓰지 않는지 본다. 원본 자료·개별 평가·메일 원문은 이 디렉터리에 넣지 않는다.
