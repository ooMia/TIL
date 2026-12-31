---
name: theme-concept-synthesis
description: Use when turning a concept image (palette, material, print texture, motif only) and a wireframe image (structure, density, component placement only) into an interactive Light/Dark Web UI theme — generating 2–4 Gemini concept-image variations and selecting one, writing the one-cycle conversion prompt (concept 1 + wireframe 1 → Web UI components), suppressing decorative symbol abuse in information areas, preferring interactive modern UI over static plain HTML, blocking image-born typo HEX and fake metrics, defending embed-host backgrounds with @layer CSS, verifying contrast and interactions with Playwright, running the Gemini Test A/B/C protocol, and promoting components to archive/.
---

# 컨셉 이미지 · 와이어프레임 합성 테마 제작 (v2)

**컨셉 이미지(팔레트·재질·모티프)와 와이어프레임(구조·밀도·배치)을 분리해 받아 토큰 → 컴포넌트 순으로 인터랙티브한 Light/Dark Web UI 테마를 양산하고, 이미지발 오타·가짜 수치·임베드 호스트 배경 버그를 차단한다.**

**경계:** 근거 등급·출처 고정은 [근거 등급·출처 고정](../_shared/evidence-and-sources.md), 공개 경계·민감정보 위생은 [공개 가시성 게이트](../_shared/public-visibility-gate.md), 기여도 분리는 [소유권·기여 분리](../_shared/ownership-separation.md)가 정한다. 흐름·IA·내비게이션·설정 구조는 [UI/UX 아키텍처](../ui-ux-architecture/SKILL.md), 글과 발행 표기는 [기술 글 작성](../technical-writing/SKILL.md), 검증 등급 표기는 [검증·증빙 표준](../../playbooks/verifiable-evidence/README.md)을 따른다. 이 스킬은 **컨셉·와이어프레임 합성, 테마 토큰·컴포넌트, 대비·인터랙션 검증, `archive/` 승격**을 다룬다.

## 0. 최소 체크리스트 (착수 전에 복사해 둔다)

- [ ] 기본 1사이클(§1)을 채웠다: 컨셉 이미지 1장 + 와이어프레임 1장 → Web UI 컴포넌트 변환 요청 프롬프트.
- [ ] 컨셉 이미지는 2~4장 variation을 같은 템플릿으로 뽑아 비교·선별했고, 고른 1장과 이유를 남겼다(§2.2).
- [ ] 컨셉 이미지와 와이어프레임을 **역할이 섞이지 않게** 따로 받았고, 컨셉 이미지에 글자·숫자·HEX·UI 카드가 있으면 그 영역은 버렸다.
- [ ] 컨셉 이미지에서 가져온 것은 색·질감·모티프뿐이고, 화면 문구·수치는 실제 근거에서 다시 채웠다.
- [ ] 장식 심볼은 허용 위치(히어로 배경 1곳, 에디토리얼 대표 카드 1곳, 아주 작은 브랜드 마크)에만 있고, 데이터 표 셀·필터 버튼·타임라인 노드·로그 행·숫자 KPI 카드 내부에 0건이다(§2.4).
- [ ] 오타 HEX·가짜 수치·없는 인프라 이름·깨진 한글·평문/사각 `AI` 배지 0건이다.
- [ ] 토큰을 먼저 정의했고, 모든 컴포넌트가 토큰만 소비한다(컴포넌트에 HEX 하드코딩 0건).
- [ ] 의미 토큰(`--paper`·`--surface`·`--ink`·`--display`·`--rule`·`--accent` 등)으로 Light/Dark 듀얼 테마를 만들고, 테마 차이는 토큰 오버라이드뿐이다.
- [ ] 독립 컴포넌트 10종 이상을 같은 규약(`0px` 직각·헤어라인·여백, 테마마다 다르면 토큰 분기)으로 만들었다.
- [ ] 정적 plain HTML이 아니라 **인터랙티브한 현대적 UI**다: hover/focus-visible/active 전환, Light/Dark 토글, 필터/탭/아코디언/타임라인 축 토글, 키보드 조작, `ResizeObserver`/`postMessage` 임베드 연동, 원형 SVG `AI`/`i` 배지(§3).
- [ ] 한글 타이포: `word-break: keep-all`, 본문 `text-align: justify`, 넉넉한 `line-height`(1.8 이상), 고정폭 본문 + 세리프 제목 같은 역할 분리.
- [ ] `prefers-reduced-motion`에서 전환·애니메이션을 끄고, hover·active·focus-visible과 키보드 조작은 유지한다.
- [ ] `html`뿐 아니라 `body`·최상위 래퍼·헤더·푸터·표·아코디언·스펙 컨테이너에 명시적 `background`/`color`가 있고, `@layer` 방어 규칙으로 호스트 강제 배경에도 버틴다(§5).
- [ ] Playwright에서 Light/Dark × 320–1440px(모바일 390 포함) 가로 넘침 0, 외부 요청 0, 콘솔·페이지 오류 0을 확인했고, 인터랙션 상태 전환(테마 토글·탭/필터·아코디언·타임라인 축)도 실제로 동작한다(§6).
- [ ] 호스트가 `html` 배경을 검게 덮는 시뮬레이션에서도 본문 텍스트 WCAG 대비 4.5:1 이상을 실측했다.
- [ ] `archive/` 승격은 `dry-run → --write → archive:verify → archive:export` 순서로 통과했고, `attribution.human`/`attribution.agent`를 분리해 적었다.
- [ ] 비밀값·개인 경로·내부 프롬프트 원문·미공개 정보 0건이다([공개 가시성 게이트](../_shared/public-visibility-gate.md)).
- [ ] Gemini 실전 테스트(§9 Test A/B/C) 중 해당 범위를 실행했으면 결과(파일·판정·근거)를 남겼다.

컨셉 이미지와 와이어프레임은 **서로 다른 입력**이다. 컨셉 이미지는 팔레트·재질·인쇄 질감·모티프만 주고, 와이어프레임은 정보 구조·구획·밀도·컴포넌트 배치·인터랙션 뼈대만 준다. 둘 중 어느 쪽도 문구·수치·데이터의 출처가 아니다. 구현 에이전트(Codex 등)는 두 이미지를 **토큰 먼저, 컴포넌트 나중** 순서로 합성하고, 내용은 실제 근거(PR #, 커밋 SHA, 실측값, 공개 URL)로만 채운다.

**v2 핵심(PR #55 `1915c14` 이후):** 기본 1사이클은 `컨셉 이미지 1장 + 와이어프레임 1장 → Web UI 컴포넌트로 만들어 달라는 구체적 변환 요청 프롬프트`다. 컨셉 이미지는 기본 1장이 아니라 **2~4장 variation**을 만들어 비교·선별하고, 장식 심볼은 **히어로 배경 1곳·에디토리얼 대표 카드 1곳·아주 작은 브랜드 마크** 밖(정보 영역)에 쓰지 않는다. 정적 plain HTML보다 **인터랙티브한 현대적 UI**를 기본 목표로 하고, §9 Gemini 실전 테스트 프로토콜(Test A/B/C)로 이 스킬을 검증한다.

이 스킬은 `ooMia/canvas-core-mcp`에서 반복된 테마 양산에서 드러난 방어 규칙을 정리한다. 검증 등급 표기는 [검증·증빙 표준](../../playbooks/verifiable-evidence/README.md)을 따른다.

## 1. 기본 1사이클 — 컨셉 1 + 와이어프레임 1 → Web UI 컴포넌트 변환 프롬프트

**기본 1사이클**은 `컨셉 이미지 1장 + 와이어프레임 1장 → Web UI 컴포넌트로 만들어 달라는 구체적 변환 요청 프롬프트`까지다. 이미지를 두 장 받아 프롬프트를 쓰고 끝내지 않고, 그 프롬프트로 구현 에이전트가 컴포넌트를 만들고 검증·`archive/` 승격까지 가야 한 사이클이 닫힌다.

| 단계 | 입력 | 출력 | 완료 기준 |
| --- | --- | --- | --- |
| 1. 컨셉 variation | `<USE>` 하나 | 컨셉 이미지 2~4장 후보(§2.2) | 텍스트·숫자·HEX·UI 침투 0건, 후보가 서로 구분됨 |
| 2. 선별 | 후보 2~4장 | 선택 1장 + 선택 이유 | 대비·가독성·모티프 예산·문체 기준(§2.2) |
| 3. 와이어프레임 | 회색 뼈대 이미지 1장(§2.3) | 구조·밀도·배치·인터랙션 뼈대 | 색·재질·모티프 혼입 0건 |
| 4. 변환 요청 프롬프트 | 선택 컨셉 1 + 와이어프레임 1 | §1.1 프롬프트 | 역할 분리·토큰 먼저·심볼 예산·인터랙티브·근거 규칙 포함 |
| 5. 구현 | 프롬프트 | 테마 HTML·컴포넌트 10종+ | §3 합성 체크리스트 통과 |
| 6. 검증·승격 | 산출물 | §6 Playwright 결과·`archive/` | 대비 4.5:1·넘침 0·콘솔 0·`archive:verify` 통과 |

### 1.1 Web UI 컴포넌트 변환 요청 프롬프트 템플릿

```text
첨부 1(컨셉 이미지)과 첨부 2(와이어프레임)를 합성해 <THEME> 테마의 Web UI 컴포넌트 세트를 만들어 주세요.

역할 분리
- 첨부 1(컨셉 이미지): 팔레트·재질·인쇄 질감·모티프만 가져옵니다. 이미지 속 글자·숫자·HEX·차트·UI 카드·버튼·로고는 전부 버립니다.
- 첨부 2(와이어프레임): 정보 구조·구획·그리드·밀도·컴포넌트 배치·인터랙션 뼈대만 가져옵니다. 색·재질·문구·수치는 가져오지 않습니다.

만들 것
1. 의미 토큰(--paper·--surface·--ink·--display·--rule·--accent)을 먼저 정의하고, Light/Dark 차이는 같은 토큰 이름의 오버라이드로만 만듭니다. 컴포넌트에 HEX 하드코딩 0건.
2. 규약: 모서리 0px 직각, 헤어라인 1px, 여백 스케일, 한글 타이포(word-break: keep-all, 본문 text-align: justify, line-height 1.8 이상).
3. 독립 컴포넌트 10종 이상(와이어프레임의 구획과 컴포넌트 배치를 따름). 각 컴포넌트는 단독 표본으로도 렌더됩니다.
4. 장식 심볼(<MOTIF>)은 히어로 배경 1곳, 에디토리얼 대표 카드 1곳, 아주 작은 브랜드 마크에만 씁니다. 데이터 표 셀·필터 버튼·타임라인 노드·로그 행·숫자 KPI 카드 내부에는 넣지 않습니다(§2.4).
5. 정적 plain HTML 대신 인터랙티브 UI로 만듭니다: hover/focus-visible/active 전환, Light/Dark 토글, 필터/탭/아코디언/타임라인 축 토글, 키보드 조작(방향키·Home·End·Esc), prefers-reduced-motion 존중, 원형 SVG AI/i 배지.
6. 임베드 방어: html·body·최상위 래퍼·헤더·푸터·표·아코디언·스펙 컨테이너에 각각 배경/글자색을 칠하고 @layer 방어 규칙을 둡니다. iframe에 임베드되는 경우 ResizeObserver→높이 postMessage, 테마 postMessage 수신(origin 엄격 검증)으로 연동합니다(§5).
7. 콘텐츠는 이미지가 아니라 실제 근거(PR #·커밋 SHA·실측값·공개 URL)로만 채웁니다. 이미지 속 오타 HEX·가짜 수치·깨진 한글·평문 배지는 옮기지 않습니다(§4).

출력: 파일 경로, Light/Dark 토큰 표, 컴포넌트 목록(10종+), 심볼 배치 목록, Playwright 검증 결과(화면 수·최소 대비·넘침 0·콘솔 오류 0).
```

컨셉 variation은 §2.2, 와이어프레임은 §2.3, 완성 검증은 §9 Test C를 따른다.

## 2. 입력을 둘로 나눈다 — 컨셉 이미지와 와이어프레임

| 입력 | 주는 것 | 주면 안 되는 것 | 실제 값 예시 |
| --- | --- | --- | --- |
| 컨셉 이미지 (Gemini / Nano Banana 3 등) | 색견본, 종이 결, 잉크·오버프린트·인쇄 질감, 일러스트 모티프, 빛의 방향 | 글자, 숫자, HEX 라벨, 차트, UI 카드·레이아웃, 버튼, 로고, 배지, 워터마크 | Pine Overprint: 크림 `#E6E0D4` · 솔잎 `#1B3F33` · 버밀리온 `#C64628` · 브라스 `#B0934D` (`mockups/pine-overprint/index.html` L11–16) |
| 와이어프레임 | 정보 구조, 구획과 그리드, 밀도, 컴포넌트 배치, 인터랙션 뼈대 | 완성 팔레트, 최종 문구, 그럴듯한 수치 | 캐러셀·아코디언·필터·비교표의 배치와 선택 상태 |

### 2.1 Gemini 컨셉 이미지 프롬프트 규칙

- 순서를 고정한다: **용도 한 줄 → 인쇄 기법·스타일 → 색은 스와치로만(HEX·라벨 금지) → 모티프와 질감 → 조명(납작한 확산광, 그림자·글로우·3D 없음) → 금지 목록**.
- 금지 목록은 항상 같은 문장으로 끝낸다: `STRICTLY NO text, NO numbers, NO hex codes, NO charts, NO UI cards, NO website layout, NO buttons, NO logos, NO badges, NO watermarks.`
- 시즌·에디션 변주는 `<USE>`·`<COLOR>`·`<MOTIF>` 자리만 바꾼 같은 템플릿으로 뽑는다.
- 이미지에 글자가 생겼으면 그 부분은 버린다. 이미지 속 문구·HEX를 화면으로 옮기지 않는다.

```text
Create a pure visual material and color moodboard poster for <USE: e.g. a technical editorial archive website>.
Style: <PRINT STYLE: e.g. two-color risograph overprint on textured uncoated cotton paper>.
Palette: show exactly <N: e.g. 4> clean swatches at the bottom WITHOUT hex codes or labels — <COLOR 1>, <COLOR 2>, <COLOR 3>, <COLOR 4>.
Elements: abstract registration marks, <MOTIF: e.g. botanical or architectural line illustration>, paper grain, subtle ink overlap.
Lighting: flat diffused daylight. No drop shadow, no glow, no glossy 3D render.
STRICTLY NO text, NO numbers, NO hex codes, NO charts, NO UI cards, NO website layout, NO buttons, NO logos, NO badges, NO watermarks.
```

### 2.2 다중 Variation 원칙 — 컨셉은 2~4장 중에서 고른다

- 일반적으로 컨셉 이미지는 1장이 아니라 **2~4장**을 같은 템플릿으로 생성해 variation(계절·색조·인쇄 질감·밀도 등)을 만든 뒤 비교·선별한다. 1장만 뽑고 바로 합성하지 않는다.
- 한 번에 **한 축만** 바꾼다: 계절(연말·봄·여름), 색조(크림·먹·청사진), 인쇄 질감(리소그래프 오버프린트·활판·한지 먹), 밀도(여백 중심·촘촘한 편집). 템플릿의 `<PRINT STYLE>`·`<COLOR>`·`<MOTIF>` 자리만 바꾸고 금지 목록 문장은 그대로 둔다.
- 같은 `<USE>`로 후보를 나란히 놓고 아래 기준으로 비교한다.

| 기준 | 통과 조건 |
| --- | --- |
| 팔레트 | Light/Dark 모두에서 본문 WCAG 4.5:1을 낼 수 있는 색인가(예: `#C64628` on `#E6E0D4` 3.71:1은 장식 전용, `#B0934D` on `#E6E0D4` 2.24:1은 장식 전용) |
| 재질 | 인쇄 질감·그레인이 본문 가독성을 해치지 않는가 |
| 모티프 | §2.4 심볼 예산(히어로 1·에디토리얼 카드 1·브랜드 마크) 안에서 쓸 수 있는가 |
| 문체 | 기존 사이트·저장소의 문체와 근거·Attribution 규칙에 맞는가 |

- 예: 2026 연말 보고서 후보 3장 — ① `Christmas Overprint`(리소그래프 연말 인쇄) ② `Blueprint Archival`(청사진 도면) ③ `Hanji Ink & Vermilion`(한지 먹·주홍). 세 장을 같은 `<USE>`로 뽑아 비교한 뒤 1장을 고른다.
- 고른 1장, 버린 후보, 선택 이유를 기록한다(PR 본문·`archive/` evidence). 실전 테스트로 돌린 후보는 실제로 생성한 파일·기록이 있는 것만 적는다.

### 2.3 와이어프레임 분리 원칙

- 와이어프레임은 회색 뼈대만 담는다: 블록 순서, 그리드 열, 섹션 높이감, 컴포넌트 배치, 인터랙션 어포던스.
- 색·재질·모티프가 섞인 레퍼런스는 컨셉 이미지와 와이어프레임 두 장으로 다시 나눠 받는다.
- 와이어프레임에 적힌 수치·문구도 데이터가 아니다. 콘텐츠는 실제 근거로 교체한다.

### 2.4 심볼 남용 억제 가드 — 정보 영역에 장식 모티프를 반복하지 않는다

컨셉 이미지의 모티프(솔잎·솔방울·인장·별·눈결정·기하 장식 등)는 테마 인상을 한 번에 보여 주는 곳에만 쓴다. 와이어프레임 내부 컴포넌트에서 **정보 표현력이 없는 곳에 심볼을 반복 삽입하는 것을 억제**한다.

| 위치 | 허용 | 이유 |
| --- | :---: | --- |
| 히어로 배경 1곳 | 허용 | 테마 인상을 한 번에 전달 |
| 에디토리얼 대표 카드 1곳(모티프 원화 figure) | 허용 | 모티프를 한 번 크게 보여 줌 |
| 아주 작은 브랜드 마크(헤더 로고 옆 등) | 허용 | 출처·브랜드 식별 |
| 데이터 표 셀(`td`/`th`) | 금지 | 숫자·문구 가독성을 잡아먹는다 |
| 필터 버튼·탭·토글 | 금지 | 선택 상태 표현과 충돌한다 |
| 타임라인 노드 | 금지 | 노드 자체가 시간축 의미를 가진다 |
| 로그 행·리스트 행 | 금지 | 반복 장식은 노이즈가 된다 |
| 숫자 KPI 카드 내부 | 금지 | 숫자가 주인공이다 |

- 장식 모티프가 있는 SVG·`<use>`·이미지에는 `data-motif`(또는 동등 표식)를 붙여 기계적으로 셀 수 있게 한다. 정보 영역 셀렉터(`td, th, button, [role="tab"], [role="radio"], [role="option"], time, .timeline-node, .log-row, .kpi`) 안에 `[data-motif]`가 1개라도 있으면 실패다.
- 정보 영역의 장식은 심볼 대신 **헤어라인·여백·번호·색 토큰**으로 표현한다.
- 금지 예: 표 행마다 솔잎, 필터 칩마다 눈결정, 타임라인 노드마다 별, KPI 카드 모서리마다 기하 장식.
- 검토 명령(0건이면 출력 없음):

```bash
# 정보 영역 안에 data-motif 장식이 들어갔는지 검토 신호
ARTICLE="mockups/<theme>/index.html"
grep -nE '<(td|th|button|time)[^>]*>[^<]*<(svg|use|img)[^>]*data-motif' "$ARTICLE" || true
```

여러 줄에 걸친 마크업은 §6 Playwright에서 `[data-motif]`의 가장 가까운 정보 영역 조상을 세어 0건인지 확인한다.

## 3. 합성 지시 체크리스트 (구현 에이전트에게 넘기는 순서)

1. **토큰 먼저** — 파일 맨 위에 토큰 블록 하나를 둔다. 의미 토큰 `--paper`, `--surface`, `--ink`, `--display`, `--rule`, `--accent`(필요 시 `--inverse`, `--line`, `--corner`)를 원시 팔레트 변수에서 파생하고, Dark는 같은 토큰 이름만 오버라이드한다.
2. **규약을 토큰으로** — 모서리 `0px` 직각, 헤어라인 `1px`, 여백 스케일, 인쇄 질감(오버프린트·그레인)을 토큰이나 공용 규칙으로 고정한다. 테마마다 달라야 하면 토큰으로 분기한다.
3. **컴포넌트는 토큰만 소비** — HEX 하드코딩 0건, 독립 컴포넌트 10종 이상. 각 컴포넌트는 단독 표본으로도 렌더돼야 한다.
4. **한글 타이포** — `word-break: keep-all`, 본문 `text-align: justify`, `line-height` 1.8 이상, 고정폭 본문 + 세리프 제목처럼 역할을 나눈다.
5. **인터랙티브 UI를 기본으로** — 정적인 plain HTML이 아니라 **인터랙티브한 현대적 UI**를 기본 목표로 만든다(정적 plain HTML은 명시 요청 시에만). Light/Dark 토글(버튼·키보드), 필터/탭/아코디언/타임라인 축 토글(`aria-selected`·`aria-expanded`·`aria-pressed` 갱신), 상태 전환의 `transition`(hover·focus-visible·active), `prefers-reduced-motion`에서는 전환·애니메이션 0. 임베드되는 경우 `ResizeObserver`→높이 `postMessage`(상한·하한 클램프), 테마 `postMessage` 수신(origin 엄격 검증), `sandbox="allow-scripts"`(`allow-same-origin` 제외) 안에서 동작하게 한다. 외부 요청(글꼴 CDN 포함) 0건, CSP는 인라인 스크립트 해시를 고정한다.
6. **심볼 예산** — §2.4. 히어로 배경 1곳·에디토리얼 대표 카드 1곳·아주 작은 브랜드 마크 외 정보 영역에 장식 모티프 0건, `data-motif`로 검사 가능.
7. **AI 표식** — 14–16px 원형 SVG `AI` 배지, 18px 원형 `i` 배지(근거 팝오버). 평문 `(AI)`·사각 `AI` 금지.
8. **근거 자리** — 모든 수치·문장은 실제 근거(PR #, 커밋 SHA, 실측값과 환경, 공개 URL)에서 가져오고 그 위치를 README나 PR 본문에 적는다. 화면에 무엇을 보일지는 [OWNER_PROFILE §5.5](../../OWNER_PROFILE.md#55-근거기여도공개-표기-원칙)를 따른다.
9. **Attribution** — 사람(팔레트·편집 기준·수록 글·측정 조건 결정)과 구현 에이전트(출처 대조·도판·동작·승격 도구 구현·검증)의 범위를 나눠 README와 `archive/` 메타데이터에 적는다.

## 4. 이미지에서 온 오타·가짜 수치 차단

이미지 생성 모델은 그럴듯한 거짓을 만든다. 아래는 `canvas-core-mcp` 테마 작업(2026-12-27–28)에서 실제로 관측된 유입과 처리 규칙이다.

| 관측된 유입 | 예시 | 처리 |
| --- | --- | --- |
| 오타 HEX | `#E66CD4`, `#C54826` (실제 팔레트는 `#E6E0D4`, `#C64628`) | 실제 토큰 값으로만 교체한다. 이미지의 HEX 문자열을 복사하지 않는다 |
| 가짜 지표·확률 | `98.4%`, `100% coverage`, `P95 < 210ms`, `14ms`, `+38% FPS`, `+42%`, `1.1x RTF` | 근거 없는 값은 지운다. 실측값·PR #·공개 URL이 있는 값만 남긴다 |
| 없는 인프라 이름 | `e2-micro`, `10k edge nodes` | 저장소 기록에 있는 실제 구성만 적는다 |
| 깨진 한글·발명 단어 | `#delputor`, `mtttercootoer` | 문구를 다시 쓴다. 이미지 글자를 옮기지 않는다 |
| 평문·사각 `AI` 배지 | `(AI)`, 사각 `AI` | 14–16px 원형 SVG `AI` 배지, 18px 원형 `i` 배지(근거 팝오버)로 고정한다 |
| 조건 없는 수치 | 측정 조건·분모·기준일이 빠진 값 | 조건과 분모를 함께 적거나 뺀다 |

```bash
# 커밋 전 검토 신호: 검사할 파일을 ARTICLE에 넣는다 (0건이면 출력 없음)
ARTICLE="mockups/<theme>/index.html"
grep -nEi '\(AI\)|P95 ?<|coverage|e2-micro|10k edge|[0-9]+%' "$ARTICLE" || true
```

정규식은 검토 신호일 뿐 판정이 아니다. 걸린 값마다 실제 근거(PR #·커밋·실측 기록)를 대조해 통과시키거나 고친다.

## 5. 임베드 호스트 방어 CSS (실측 버그)

**사례 ([ooMia/canvas-core-mcp PR #31](https://github.com/ooMia/canvas-core-mcp/pull/31), `feat/pine-overprint`, 헤드 `fbf93dc2fb648f07a8881faaa4e1666f49f779f9`).** [`mockups/pine-overprint/index.html`](https://github.com/ooMia/canvas-core-mcp/blob/fbf93dc2fb648f07a8881faaa4e1666f49f779f9/mockups/pine-overprint/index.html#L33)은 L2에서 `<html class="pine" data-theme="light">`를 쓰고 L33의 `.pine { background: var(--paper); }`로 `html`에만 배경을 칠한다. L412의 `<body id="top">`과 페이지 래퍼·헤더·푸터·표·아코디언에는 배경·글자색이 없다. ChatGPT 캔버스 뷰어 같은 다크 호스트 iframe이 `html` 배경을 덮거나 투명하게 만들면 `var(--surface)`를 직접 가진 카드만 크림색으로 남고, 나머지는 검은 바탕 위에 Light 테마의 초록 글씨(`--deep-pine #1B3F33`, `--ink-body #16231E`)가 놓인다. WCAG 대비는 `#1B3F33` on `#E6E0D4` = 8.85:1, `#16231E` on `#E6E0D4` = 12.35:1이지만, on `#000000`는 1.81:1, 1.29:1로 4.5:1에 크게 못 미친다.

규칙:

- `html.<theme>`, `body`, 최상위 페이지 래퍼, 헤더·푸터, 표 본문 행과 첫 열, 스펙 컨테이너, 아코디언·목록 패널에 **각각** `background: var(--paper | var(--surface))`와 `color: var(--ink | var(--display))`를 지정한다.
- `color-scheme: light` / `dark`를 루트 토큰에 둔다. `body`를 투명하게 두지 않고, 페이지처럼 보이는 래퍼는 모두 자기 배경을 칠한다.
- **`@layer` 방어 규칙:** 같은 규칙을 `@layer <theme>-paper { ... }` 안에 `!important`와 함께 둔다. CSS Cascade Layers에서는 layered `!important` 선언이 호스트가 나중에 주입하는 unlayered `!important`(다크 리셋)보다 우선한다. Light/Dark `color-scheme`도 `--paper-scheme` 변수로 함께 고정한다. 사례: [PR #31](https://github.com/ooMia/canvas-core-mcp/pull/31) 커밋 [`0c2776d510743f587c5992f0ec86527c2777b6be`](https://github.com/ooMia/canvas-core-mcp/commit/0c2776d510743f587c5992f0ec86527c2777b6be)의 `@layer pine-paper` 블록(`mockups/pine-overprint/index.html`).
- 호스트 `!important`가 `html`에만 걸려도 아래 레이어가 자기 배경을 칠하므로 글씨가 묻히지 않는다. `html` 배경 상속에 기대지 않는다.

```css
/* 1) 토큰은 html 루트에서만 정의한다. 값은 Pine Overprint 실측 토큰 예시. */
html.pine {
  --paper: #E6E0D4;   --surface: #EFEAE0;
  --ink: #16231E;     --display: #1B3F33;
  --rule: rgba(27, 63, 51, 0.22);
  --accent: #C64628;
  --paper-scheme: light;
  color-scheme: var(--paper-scheme);
  background: var(--paper);
  color: var(--ink);
}
html.pine[data-theme="dark"] {
  --paper: #101E19;   --surface: #152720;
  --ink: #EAE4D7;     --display: #EAE4D7;
  --paper-scheme: dark;
}

/* 2) 호스트가 html 배경을 덮어도 페이지·섹션·표가 각자 배경을 칠한다.
      @layer 안의 !important 는 호스트가 나중에 주입하는 unlayered !important 리셋보다 우선한다. */
@layer pine-paper {
  html.pine,
  .pine body,
  .pine .po-page,
  .pine .po-header,
  .pine .po-footer,
  .pine .po-spec,
  .pine .po-accordion,
  .pine .po-compare tbody tr,
  .pine .po-compare td:first-child {
    background: var(--paper) !important;
    color: var(--ink) !important;
    color-scheme: var(--paper-scheme) !important;
  }
}
.pine .po-card,
.pine .po-panel {
  background: var(--surface);
  color: var(--ink);
}
```

클래스 이름은 테마의 실제 구조에 맞춰 바꾼다. 핵심은 배경을 칠하는 레이어마다 선택자를 **하나씩 빠짐없이** 나열하고, `@layer` 규칙으로 호스트 주입 스타일보다 우선순위를 지키는 것이다.

### 5.1 iframe 임베드 연동 규칙

- 호스트는 `<iframe sandbox="allow-scripts" src="...">`(`allow-same-origin` 제외)로 싣고, 문서는 `default-src 'none'` + 인라인 스크립트 해시 CSP로 외부 요청 0건을 유지한다. 정적 HTML이므로 클라이언트는 의도한 인터랙션만 할 수 있고 영구 결과물은 수정할 수 없다.
- **높이:** `ResizeObserver`로 콘텐츠 높이 변화를 감지해 합의한 origin으로 `postMessage`로 보내고, 호스트가 상한·하한으로 클램프한다.
- **테마:** 부모가 보내는 테마 메시지(`light`/`dark`)는 `event.origin`을 허용 목록과 대조한 뒤에만 `data-theme`에 적용한다. 임의 `'*'` 송신·origin 무검증 수신은 금지한다.
- 호스트가 `html, body { background: #000 !important; color: #fff !important; color-scheme: dark !important }`를 주입하는 시뮬레이션에서도 §6 대비 4.5:1을 통과해야 한다.

## 6. Playwright 대비·인터랙션 검증 (임베드 호스트 시뮬레이션 포함)

- **화면 매트릭스:** Light/Dark × 320–1440px 전 정수 너비 × 보기(갤러리·완성본) × 표본 단독 보기. 너비마다 가로 넘침 0, 외부 요청 0(`route.abort`), 콘솔·페이지 오류 0을 확인한다.
- **호스트 시뮬레이션:** 로드 뒤 `html { background: #000 !important; }`(강화: `html, body { background:#000 !important; color:#fff !important; color-scheme:dark !important }`)를 주입하고, 글자가 있는 모든 요소에 대해 자기/조상 배경을 rgba 합성해 WCAG 대비를 계산한다. 본문 텍스트는 4.5:1 이상이어야 하고, `body`·페이지 래퍼의 `backgroundColor`가 투명이 아니어야 한다.
- **인터랙션 검증:** Light/Dark 토글 뒤 `data-theme`·`color-scheme` 변경, 탭/필터 클릭 뒤 `aria-selected`·`aria-pressed`와 표시 행 변경, 아코디언 `aria-expanded`와 패널 표시 변경, 타임라인 축 토글(`기준일|배포일`)에 따른 값 변경, 키보드(방향키·Home·End·Esc)만으로 같은 동작이 되는지 확인한다. `reducedMotion: 'reduce'`에서 transition·animation 시간이 0인지 확인한다.
- **심볼 예산 검증:** `[data-motif]` 요소가 정보 영역 셀렉터(`td, th, button, [role="tab"], [role="radio"], [role="option"], time, .timeline-node, .log-row, .kpi`) 안에 0개인지, 허용 위치 밖의 `[data-motif]`가 0개인지 `page.evaluate`로 센다.
- **색 사용 규칙:** `#C64628` on `#E6E0D4`는 3.71:1이라 큰 텍스트·장식에만 쓰고 본문 글자색으로 쓰지 않는다. `#B0934D` on `#E6E0D4`는 2.24:1이라 장식 전용이다.
- **기록:** Node·Chromium 버전, 검사 수, 최소 대비, 실패 0건을 결과 파일에 남긴다. 손으로 수치를 적지 않는다.

```js
// node mockups/<theme>/contrast-host.mjs  — 저장소 루트에서 실행, Playwright Chromium
import {chromium} from 'playwright';
import {readFileSync} from 'node:fs';

const html = readFileSync(new URL('index.html', import.meta.url), 'utf8');
const base = 'https://theme.invalid/index.html';
const MIN_RATIO = 4.5;

const browser = await chromium.launch({executablePath: process.env.CANVAS_CHROMIUM || undefined});
try {
  const page = await browser.newPage({offline: true, locale: 'ko-KR', reducedMotion: 'reduce'});
  await page.route('**/*', route =>
    route.request().resourceType() === 'document' && route.request().url().split('?')[0] === base
      ? route.fulfill({body: html, contentType: 'text/html; charset=utf-8'})
      : route.abort());

  for (const theme of ['light', 'dark']) {
    await page.goto(`${base}?theme=${theme}`);
    await page.evaluate(() => document.fonts.ready);
    // 호스트가 html 배경을 검게 덮어도 각 섹션이 자기 배경을 칠하는지 본다.
    await page.addStyleTag({content: 'html, body { background: #000 !important; color: #fff !important; color-scheme: dark !important; }'});

    const result = await page.evaluate((minRatio) => {
      const parse = s => {
        const m = (s.match(/[\d.]+/g) || []).map(Number);
        return m.length >= 3 ? [m[0], m[1], m[2], m[3] ?? 1] : [0, 0, 0, 0];
      };
      const lum = ([r, g, b]) => {
        const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
      };
      const ratio = (a, b) => {
        const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
        return (x + 0.05) / (y + 0.05);
      };
      const over = (top, bottom) => {
        const a = top[3];
        return [0, 1, 2].map(i => top[i] * a + bottom[i] * (1 - a)).concat(1);
      };
      // 요소에서 위로 올라가며 불투명 배경을 만날 때까지 rgba를 합성한다.
      const paintedBg = el => {
        const layers = [];
        for (let n = el; n; n = n.parentElement) {
          const c = parse(getComputedStyle(n).backgroundColor);
          if (c[3] > 0) layers.push(c);
          if (c[3] === 1) break;
        }
        let bg = [0, 0, 0, 1]; // 호스트 바탕(검정)까지 내려간 경우
        for (let i = layers.length - 1; i >= 0; i--) bg = over(layers[i], bg);
        return bg;
      };
      const fails = [];
      let checked = 0;
      for (const el of document.querySelectorAll('body *')) {
        if (!el.clientWidth || getComputedStyle(el).visibility === 'hidden') continue;
        const text = Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('');
        if (!text) continue;
        checked++;
        const fg = parse(getComputedStyle(el).color);
        const bg = paintedBg(el);
        const r = ratio(over(fg, bg), bg);
        if (r < minRatio) fails.push({tag: el.tagName, cls: String(el.className), text: text.slice(0, 24), ratio: +r.toFixed(2)});
      }
      return {checked, fails, bodyBackground: getComputedStyle(document.body).backgroundColor};
    }, MIN_RATIO);

    console.log(theme, 'checked', result.checked, 'fails', result.fails.length, 'bodyBackground', result.bodyBackground);
    if (result.fails.length) {
      console.error(JSON.stringify(result.fails.slice(0, 20), null, 2));
      process.exitCode = 1;
    }
    if (!/^rgb\(/.test(result.bodyBackground)) {
      console.error('body background is transparent:', result.bodyBackground);
      process.exitCode = 1;
    }
  }
} finally {
  await browser.close();
}
```

프로젝트의 `verify.mjs`가 있으면 그 위에 호스트 시뮬레이션만 더한다. 검사 스크립트는 `node mockups/<theme>/verify.mjs <OUT_DIR>`처럼 출력 폴더를 인자로 받게 두고, 결과 JSON에 Chromium 버전과 화면 검사 수를 기록한다.

## 7. `archive/` 큐레이션 승격 (`dry-run → write → verify → export`)

순서를 지킨다.

1. 갤러리 원본 HTML을 먼저 커밋해 각 후보의 40자 `sourceCommitSha`를 고정한다.
2. 표본 CSS·HTML·SVG 후보를 뽑는다. 후보는 `hygieneChecked`를 생략하고 로컬 `blob` 대신 `source`(후보 JSON 기준 상대 경로)를 쓴다.
3. 후보별로 `archive:promote -- --input <후보>/item.json`(기본 dry-run)으로 예상 용량과 새 blob 수를 확인한다.
4. 원본 커밋·권리·공개 가능 범위를 검토한 뒤 같은 명령에 `--write`를 붙인다.
5. `archive:verify`, `npm run check`, `npm test`를 통과시킨 뒤 `archive:export`로 다시 뽑아 원본과 대조한다.
6. 조합(`composition`)은 하위 컴포넌트가 모두 등록된 다음 승격한다.

메타데이터 규칙:

- `id`와 `tags`는 영문 소문자·숫자·하이픈, `version`은 `1.0.0` 형식, `tier`는 `component`·`composition`·`work` 중 하나.
- `title`·UTC `createdAt`·40자 `sourceCommitSha`·`evidence` 1건 이상(관련 PR·원본 경로·검증 조건).
- `attribution.human`과 `attribution.agent`를 나눠 적고, 미완료 상태와 측정 한계도 남긴다.
- `dependencies`는 `id@version`으로 고정한다. `artifacts.source`는 상대 경로만 허용되고 절대 경로·`..`·심볼릭 링크·대소문자만 다른 중복 이름은 거부된다.
- 음원·영상은 `externalRef`로만 기록한다: 공개 HTTPS `url`, `sha256`, `byteSize`, `creator`, `licenseId`, HTTPS `licenseUrl`, `aiGenerated` 불리언.
- 한도: blob 5 MiB 초과 경고·25 MiB 초과 거부, `archive/` 합계 250 MiB 초과 경고. 이미 등록된 `id@version`은 변경할 수 없고 새 버전으로 낸다.

```sh
# 저장소 루트에서 실행. Node.js 22.18 이상, npm ci 완료 상태.
ITEM="output/curation/item.json"
ID="pine-overprint-tokens@1.0.0"
OUT="output/pine-export"
npm run archive:promote -- --input "$ITEM"           # 기본 dry-run: 예상 용량·새 blob 수만 출력
npm run archive:promote -- --input "$ITEM" --write   # 검토 뒤 쓰기
npm run archive:verify
npm run check
npm test
npm run --silent archive:list -- --tag pine-overprint
npm run archive:export -- --id "$ID" --out "$OUT"
```

## 8. 근거·기여도·공개 경계 (Attribution & Exposure)

- **근거:** 실제 `PR #`, 커밋 SHA, 실측값과 환경(예: Node.js 24.22.3 · Chromium 156.0.8078.79 · `npm test` 157 통과), 공개 URL만 적는다. 과거 실험을 이번 실행처럼 쓰지 않는다. 등급·출처 고정은 [근거 등급·출처 고정](../_shared/evidence-and-sources.md)을 따른다.
- **기여도 분리:** 사람(팔레트·편집 기준·수록 글·측정 조건 결정)과 구현 에이전트(출처 대조·도판·동작·승격 도구 구현·검증)의 범위를 문장·표·`attribution`으로 나눈다. 분류·기록 문구는 [소유권·기여 분리](../_shared/ownership-separation.md)를 따른다.
- **공개 금지:** 비밀값, 개인 경로, 내부 프롬프트 원문, 공개 범위 밖 자산의 식별 정보 — 기준과 검사는 [공개 가시성 게이트](../_shared/public-visibility-gate.md).
- **사람 검토:** `archive:verify`의 위생 검사(`hygieneChecked`)를 통과해도 제3자 권리·근거 진위·실행 코드 안전성은 사람이 검토한다. 검토 전 HTML·SVG를 실행하지 않는다.
- 관련 규칙: [협업 규칙 §5 근거 표시](../../COLLABORATION.md#5-근거-표시) · [OWNER_PROFILE §5.1 근거 우선](../../OWNER_PROFILE.md#51-근거-우선) · [검증·증빙 표준](../../playbooks/verifiable-evidence/README.md)

## 9. Gemini 실전 테스트 프로토콜

이 스킬을 Gemini(Nano Banana 3 등)로 실제 시험할 때의 3개 테스트다. 각 테스트는 프롬프트 원문·생성 파일·판정표를 남기고, 실패 항목은 스킬 본문에 환류한 뒤 재시험한다. 실제로 돌리지 않은 테스트를 "통과"로 적지 않는다.

### Test A · 다중 컨셉 variation 3장 생성

- **목적:** §2.1 템플릿으로 2~4장 variation을 만들어 내는지, 이미지에 글자·숫자·HEX·UI가 침투하지 않는지 본다.
- **입력:** 같은 `<USE>` 하나에 후보 3개(예: ① `Christmas Overprint` ② `Blueprint Archival` ③ `Hanji Ink & Vermilion`). §2.1 템플릿에서 `<PRINT STYLE>`·`<COLOR>`·`<MOTIF>` 자리만 바꾼 프롬프트 3개를 쓴다.
- **통과 기준:**
  - 3장 모두 텍스트·숫자·HEX·차트·UI 카드·웹 레이아웃·버튼·로고·배지·워터마크 침투 **0건**.
  - 세 장이 팔레트·재질·모티프로 선명하게 구분된다(같은 팔레트 복제가 아니다).
  - 팔레트가 §2.2 기준(본문 4.5:1을 낼 수 있는지)을 볼 수 있을 만큼 스와치가 분명하다.
- **탈락·재생성:** 글자·숫자·HEX 1건 이상, 3장이 사실상 같은 색, UI 프레임을 모방 → 프롬프트를 고쳐 1회 재생성하고, 그 기록도 남긴다.
- **기록:** 프롬프트 3개, 파일명, 판정표(항목 × 3장), 선택한 variation과 선택 이유.

### Test B · 와이어프레임 합성 시 장식 심볼 남용 억제 점검

- **목적:** §2.4 심볼 남용 억제 가드가 실제 결과물에서 지켜지는지 본다.
- **방법:** Test A에서 고른 컨셉 1장 + 와이어프레임 1장의 합성 결과(또는 §1.1 변환 프롬프트로 만든 결과)에서 `[data-motif]` 장식의 위치를 전수 목록화한다.
- **통과 기준:**
  - 정보 영역(데이터 표 셀·필터 버튼·탭·타임라인 노드·로그 행·숫자 KPI 카드 내부)에 장식 심볼 **0건**.
  - 허용 위치(히어로 배경 1곳·에디토리얼 대표 카드 1곳·아주 작은 브랜드 마크) 밖의 장식 심볼 **0건**.
  - 정보 영역의 장식이 심볼 대신 헤어라인·여백·번호·색 토큰으로 표현돼 있다.
- **검사:** §2.4 grep + §6 Playwright의 `[data-motif]` 조상 검사로 0건 확인, 눈 검사로 표본 확인.
- **탈락 예:** 표 행마다 솔잎, 필터 칩마다 눈결정, 타임라인 노드마다 별, KPI 카드 모서리마다 기하 장식.

### Test C · `컨셉 1 + 와이어프레임 1 → Web UI 변환 프롬프트` 전체 1사이클 검증 체크리스트

- **목적:** §1 기본 1사이클이 정적인 plain HTML이 아니라 인터랙티브 Web UI 컴포넌트로 이어지는지 검증한다.
- **방법:** Test A에서 고른 컨셉 1장 + 와이어프레임 1장을 §1.1 변환 요청 프롬프트에 넣어 구현 에이전트에 투입하고, 결과물에 아래 체크리스트를 적용한다.
- **체크리스트:**
  - [ ] 토큰 먼저 — 의미 토큰 정의, 컴포넌트 HEX 하드코딩 0건, Light/Dark 토큰 오버라이드.
  - [ ] 독립 컴포넌트 10종 이상, 각각 단독 표본 렌더.
  - [ ] 인터랙션 — hover/focus-visible/active 전환, Light/Dark 토글, 필터/탭/아코디언/타임라인 축 토글, 키보드(방향키·Home·End·Esc) 동작.
  - [ ] `prefers-reduced-motion: reduce`에서 전환·애니메이션 0, 상태 변화·초점 표시는 유지.
  - [ ] 임베드 — `html`·`body`·래퍼·표·아코디언 배경/글자색 + `@layer` 방어, `ResizeObserver` 높이 `postMessage`·테마 `postMessage` 수신(origin 검증).
  - [ ] 심볼 예산 — 허용 위치 외 `[data-motif]` 0건.
  - [ ] 오타 HEX·가짜 수치·깨진 한글·평문/사각 `AI` 배지 0건, 원형 SVG `AI`/`i` 배지.
  - [ ] Playwright — Light/Dark × 320–1440px 넘침 0, 외부 요청 0, 콘솔·페이지 오류 0, `#000` 호스트 시뮬레이션 최소 대비 4.5:1.
- **판정:** 모두 통과면 PASS와 근거(파일·스크린샷·검증 JSON·커밋 SHA)를 남긴다. 하나라도 실패하면 실패 항목을 스킬 본문에 반영하고 재시험한다.

## 10. 완료 보고 형식

1. **테마:** 이름, Light/Dark 핵심 토큰 값, 컴포넌트 수.
2. **입력:** 컨셉 이미지 variation 장수·선별 결과(고른 1장과 이유), 와이어프레임 분리 여부, 이미지에서 버린 오타·가짜 수치 건수.
3. **심볼·인터랙션:** 허용 위치별 장식 심볼 목록, 정보 영역 심볼 0건 확인, 구현한 인터랙션(테마 토글·탭/필터·아코디언·타임라인 축·키보드·`postMessage`).
4. **검증:** `npm run check`·`npm test` 결과, Playwright 화면 수·인터랙션 검사 수, 호스트 `#000` 시뮬레이션 최소 대비, Node·Chromium 버전, 외부 요청 0, 콘솔 오류 0.
5. **아카이브:** 승격한 `id@version` 목록과 `archive:verify` 결과.
6. **한계:** 실행하지 못한 경로와 이유.
7. **PR:** URL·브랜치·커밋 SHA. 머지는 하지 않고 저장소 규칙의 한 줄 머지 명령만 제시한다.
