# Apple HIG 실시간 fetch 프로토콜과 Apple 종속 필터 규칙

**확인 일시:** 2026-12-30 (Asia/Seoul). 아래 표는 그 시점에 `curl -sS -L`로 직접 받아 실측한 HTTP 응답이다(서버 `Date` 헤더 2026-12-29 15:48 GMT). Apple은 예고 없이 경로·구조를 바꿀 수 있으므로, 작업 전에 §5의 명령으로 다시 확인한다.

**저작권:** HIG·Developer Documentation 원문은 `Copyright © 2026 Apple Inc. All rights reserved.`(문서 JSON `legalNotices.copyright`). **원문을 저장소에 복사·미러링하지 않는다.** 필요한 구절만 짧게 인용하고 URL·확인 날짜를 남긴다.

---

## 1. 실측한 fetch 엔드포인트

| 용도 | URL | 결과(2026-12-30) | 비고 |
| --- | --- | --- | --- |
| **HIG 루트 인덱스 JSON** | `https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json` | **200** `application/json`, 25,726 B | `topicSections[0].identifiers` 6개 + `references`의 `topic` 19개(제목 + `url` 슬러그). `kind: collection` |
| HIG 카테고리 JSON | `https://developer.apple.com/tutorials/data/design/human-interface-guidelines/foundations.json` | **200** `application/json`, 29,595 B | 카테고리 안 topic 목록·하위 문서 |
| **HIG 문서 JSON(AST)** | `https://developer.apple.com/tutorials/data/design/human-interface-guidelines/<slug>.json` | **200** (`layout.json` 84,939 B · `color.json` 182,037 B) | `references`, `primaryContentSections`, `metadata.customMetadata` |
| **HIG 문서 Markdown** | `https://developer.apple.com/design/human-interface-guidelines/<slug>.md` | **200** `text/markdown; charset=utf-8` (`layout.md` 27,431 B · `color.md` · `icons.md` · `typography.md` · `motion.md` · `accessibility.md`) | 첫 `<!-- … -->` 주석에 JSON front matter. `/tutorials/data/…/<slug>.md`로 부르면 **301** → 이 `/design/…` 경로로 리다이렉트됨 |
| HIG 루트 Markdown | `https://developer.apple.com/design/human-interface-guidelines.md` | **200**, 5,078 B | 페이지 목록이 사이트 상대 경로(`/design/Human-Interface-Guidelines/…`) |
| **API 문서 Markdown** | `https://developer.apple.com/documentation/<framework>/<path>.md` | **200** (`swiftui/view.md` 16,862 B, `SwiftUI/Text.md` 200) | front matter에 `availability`·`symbol.kind`·`identifier` |
| **API 문서 JSON** | `https://developer.apple.com/tutorials/data/documentation/<framework>/<path>.json` | **200** (`swiftui/view.json` 145,697 B, `text.json` 200) | `metadata.platforms` 있음. `references` 203개(`doc://…` identifier + 사이트 상대 `url`) |
| (실패) `tutorials/data/index/…` 계열 | `…/tutorials/data/index/design--human-interface-guidelines.json` | **404** `text/html` (15,639 B) | 같은 계열 `index/design.json`·`index/human-interface-guidelines.json`·`index/design-human-interface-guidelines.json`도 모두 404. **"index"는 §1의 루트 인덱스 JSON을 쓴다** |

- 공통 응답 헤더: `Cache-Control: max-age=300, public`, `ETag`, `Last-Modified`. 예: `layout.md` Last-Modified `Mon, 21 Dec 2026 05:14:20 GMT`, 루트 인덱스 JSON `Tue, 27 Oct 2026 05:11:02 GMT`, `color.json` `Thu, 06 Aug 2026 02:58:13 GMT`.
- 없는 슬러그(`…/does-not-exist.json`)는 **404 + `text/html`** 이다(JSON 본문이 아님). 응답 `Content-Type`으로 성공 여부를 판별한다.
- 사람이 보는 HTML 페이지(`/design/human-interface-guidelines/<slug>`, `/documentation/swiftui/view`)는 200이지만 **JS 셸**(약 18KB, `layout`에서 18,161 B)이라 본문이 없다. 본문은 `.md`/`.json`에서 얻는다.
- **이미지:** HIG `.md`의 상대 경로 `images/com.apple.HIG/<file>.png`는 시도한 경로(`/design/human-interface-guidelines/images/…`, `/design/Human-Interface-Guidelines/images/…`, `/images/…`, `/tutorials/data/images/…`)에서 모두 **404**였다. JSON `references[type=image].variants[].url`은 절대 URL(`https://devimages-cdn.apple.com/…`, 샘플 **200** `image/jpeg`)과 루트 상대 `/images/…`(404)가 섞여 있다. 이미지가 필요하면 원문 페이지에서 보고, 200이 확인된 절대 URL만 쓴다. 이미지·본문을 저장소에 재배포하지 않는다.

---

## 2. 3단계 fetch 워크플로

### 단계 1 — 인덱스 JSON으로 슬러그 찾기

1. `https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json` 을 받는다.
2. `references` 에서 `type == "topic"` 인 항목의 `title` → `url` 로 슬러그를 찾는다(예: `Color` → `/design/human-interface-guidelines/color`, `Layout` → `/design/human-interface-guidelines/layout`, `Typography` → `/design/human-interface-guidelines/typography`).
3. `topicSections[0].identifiers` 는 `doc://com.apple.HIG/design/Human-Interface-Guidelines/<slug>` 형식 6개(카테고리: `getting-started`, `foundations`, `patterns`, `components`, `inputs`, `technologies`)다. 카테고리 문서 JSON(`…/foundations.json` 200)의 topic references에서 하위 문서 슬러그를 찾는다.
4. 슬러그는 소문자다. 없는 슬러그는 404(`text/html`)이므로 인덱스에서 다시 찾는다.

### 단계 2 — 목적에 따라 `.md` 또는 `.json` 선택

| 목적 | 고를 것 | 이유(실측) |
| --- | --- | --- |
| 원문 지침을 읽고 인용할 때 | **`.md`** | 본문이 그대로 Markdown. 첫 주석이 JSON front matter(`documentType`·`framework`·`identifier`·`title`; API 문서는 `availability`·`symbol`) |
| 구조·참조·플랫폼 정보를 처리할 때 | **`.json`** | `references`(topic/link/image), `primaryContentSections` block, 헤딩 `anchor`, 플랫폼 메타데이터 |

- **`.json`의 `references`:** 항목마다 `type` 이 `topic`(사이트 상대 `url`), `link`(절대 외부 URL), `image`(`variants[].url`).
- **`.json`의 본문 AST:** `primaryContentSections[0].content[]` 의 block은 `type` 이 `heading`( `level`·`text`·`anchor`, 예 `anchor: "Platform-considerations"`), `paragraph` 등이고, 문단의 inline `reference` 노드는 `identifier` 가 `doc://…` 다.
- **플랫폼 정보(중요):**
  - **API 심볼 JSON에만 `metadata.platforms` 가 있다.** `swiftui/view.json` → iOS 13.0 · iPadOS 13.0 · Mac Catalyst 13.0 · macOS 10.15 · tvOS 13.0 · visionOS 1.0 · watchOS 6.0.
  - **HIG 문서 JSON에는 `metadata.platforms` 가 없다(실측).** 대신 `metadata.customMetadata["supported-platforms"]` 가 `"ios,ipados,macos,tvos,visionos,watchos"` 문자열이고, `alert-date`/`alert-text`(예: `color` 2025-12-16 "Updated guidance for Liquid Glass.", `layout` 2026-09-09 "Updated guidance to reflect current best practices.")가 붙는다.

### 단계 3 — 링크 재작성 규칙

`.md` 본문에는 `doc://…` 각괄호 링크(`<doc://…>`)와 사이트 상대 링크가 섞여 있고, JSON에는 `doc://…` identifier와 사이트 상대 `url` 이 들어 있다. 밖으로 내보내기 전에 아래처럼 절대 URL로 바꾼다.

| 원문 형태 | 재작성 결과 | 확인 |
| --- | --- | --- |
| `doc://com.apple.HIG/design/Human-Interface-Guidelines/<slug>` (대소문자 혼용) | **사람용 인용 URL:** `https://developer.apple.com/design/human-interface-guidelines/<lowercase slug>` (확장자 없음). **에이전트 재귀 fetch용:** 같은 경로에 `.md`를 붙이거나(`…/<slug>.md`) `https://developer.apple.com/tutorials/data/design/human-interface-guidelines/<slug>.json`을 쓴다 — 확장자 없는 URL은 200이지만 약 18KB JS 셸 HTML이라 본문이 없다 | `.md`·`.json` 모두 200 (예 `layout.md` 27,431 B) |
| `doc://com.apple.documentation/documentation/<Path>` | `https://developer.apple.com/documentation/<Path>` (경로 대소문자 유지) | 예: `…/documentation/SwiftUI/Text.md` 200 |
| `doc://com.apple.documentation/videos/play/wwdc2017/823` | `https://developer.apple.com/videos/play/wwdc2017/823/` | 형태 규칙(영상은 이 작업에서 상태 미확인) |
| 사이트 상대 `/design/Human-Interface-Guidelines/<slug>` | `https://developer.apple.com` + 경로 | 대소문자 두 형태 모두 `.md` 200 |
| 사이트 상대 `/documentation/<Framework>/<Path>` | `https://developer.apple.com/documentation/<Framework>/<Path>` | `SwiftUI/Text.md` 200 |
| JSON `references[*].url` (사이트 상대) | `https://developer.apple.com` + `url` | `type:"topic"` 예 `/design/human-interface-guidelines/buttons#visionOS` |
| JSON `references[type="link"].url` | 이미 절대 URL(그대로 사용) | 예 `https://developer.apple.com/design/resources/` |
| 조각 `#…` | JSON `heading.anchor` 값을 그대로 `#` 뒤에 | 예 `…/layout#Visual-hierarchy` (KEEP 절 앵커; `Platform-considerations`처럼 건너뛰는 절은 앵커 예시로 쓰지 않는다) |
| 이미지 `images/…` | **재작성 규칙 미확정**(§1 이미지 항목: 상대 경로 404) | 원문 페이지 또는 200 확인된 절대 URL만 |

---

## 3. Apple 종속 필터 규칙 (핵심)

HIG에서 읽은 내용을 **웹·크로스플랫폼 프로젝트**에 적용할 때의 기본 규칙이다. **보편 원칙만 남기고 Apple 전용 API·시각 시스템·OS·기기 이름은 명시적으로 제외하거나 대응물로 치환한다.** 결과 목록에는 원칙마다 `[KEEP]` 또는 `[FILTERED: <원어> → <치환|제외>]` 를 단다.

### 3.1 KEEP — 보편 원칙 (웹/크로스플랫폼 그대로 적용)

| 원칙 | HIG 근거(무엇을 보존하는가) |
| --- | --- |
| 시각 위계 | Layout `Visual hierarchy` 5원칙 — 상대 중요도 순 배치, 정렬·들여쓰기, 그룹화, 점진적 공개, 컨트롤과 콘텐츠 분리 |
| 정렬·그룹화 | 같은 절 — 정렬로 훑기 쉽게, 들여쓰기로 종속 관계, 여백·컨테이너·구분선으로 관련/무관 나누기 |
| 점진적 공개 | Layout · Disclosure controls — 지금 관련 있는 것만 먼저, 라벨 있는 공개 컨트롤(한 뷰 최대 1개) 뒤에 고급 기능 |
| 색 의미 일관성 · 색 단독 의존 금지 | Color — 색의 의미를 일관되게 사용. Accessibility — "Convey information with more than color alone"(모양·아이콘 병용) |
| 다크/라이트 대비 비율 | Accessibility가 인용한 **WCAG Level AA** 표: 17pt 이하 4.5:1, 18pt 또는 Bold 3:1, 라이트·다크 모두 확인. **7:1은 HIG 표에 없는 WCAG AAA 기준**(웹 기준으로 출처를 따로 표기). (웹 CSS px 기준: 18pt = 24px, Bold 14pt ≈ 18.67px) |
| 아이콘 크기·선 두께·무게 일관성 | Layout · Icons — 한 세트 안에서 크기·무게·모양을 일관되게 |
| 타이포 가독성 · Thin/Light 지양 | Typography — 읽기 쉬운 크기, "In general, avoid light font weights"(Ultralight·Thin·Light 지양) |
| 모션 절제 · 취소 가능성 | Motion — "Make motion optional"(모션만으로 중요 정보를 전달하지 않기), "Let people cancel motion" |
| 접근성 | Accessibility — 대비, 색 단독 의존 금지, 키보드·스크린리더 등 |

### 3.2 FILTER OUT — Apple 종속 (제외·치환 대상)

| 범주 | 확인된 예(원문 등장 확인 + 일반 Apple 용어) | 처리 |
| --- | --- | --- |
| 프레임워크·API 이름 | `SwiftUI`, `UIKit`, `AppKit`, `DisclosureGroup`, `NSColor`, `UIColor`, `doc://…` | 제외하고 개념·패턴 이름으로 바꾼다 |
| Apple 전용 시각 시스템·재질 | `Liquid Glass`, `vibrancy`(color.md에 소문자로 등장), `SF Symbols` 전용 API·라이선스 | 제외하거나 웹 대응물로 치환 |
| Apple OS 전용 기기·화면 제약 | `visionOS`, `tvOS`, `watchOS`, `Dynamic Island`, `iPhone Duo`(이상 원문 등장 확인), `macOS` 메뉴 바·Mac 전용 UI | 제외. 데스크톱/모바일 웹에서 검증 가능한 제약만 남긴다 |
| `Platform considerations` 절 | `layout.md`·`color.md`·`icons.md` 등에 모두 존재(하위 절: iOS/iPadOS·macOS·tvOS·visionOS·watchOS) | 비-Apple 프로젝트에서는 **기본 건너뛴다**. 명시 요청이 있을 때만 읽는다 |

### 3.3 치환 예시 (합성: 이 스킬이 만든 매핑)

| HIG 원문(Apple) | 웹·크로스플랫폼 치환 |
| --- | --- |
| `SF Symbols` | 일관된 단일 아이콘 세트(한 라이브러리, 같은 선 두께·크기 스케일) |
| `NSColor.labelColor` / `UIColor.label` | 시맨틱 CSS 변수 `var(--color-text)` |
| `UIColor.systemBackground` | `var(--color-bg)` (라이트·다크 쌍으로 정의) |
| `DisclosureGroup` / disclosure button | `<details>/<summary>` 또는 동등한 접힘 컴포넌트 + `aria-expanded` 갱신 |
| `SwiftUI` `.sheet` / UIKit 프레젠테이션 | `<dialog>` / 모달 레이어 |
| `Dynamic Island` · safe area | `env(safe-area-inset-*)` 등 웹 대응물, 또는 제외 |
| `Liquid Glass` / `Vibrancy` | 제외(프로젝트 자체의 반투명 레이어로 바꿀 수는 있으나 HIG 근거라고 표기하지 않는다) |

### 3.4 적용 절차

1. 후보 원칙마다 원문 URL · 헤딩 anchor · 확인 날짜를 적는다.
2. 3.2의 Apple 종속 용어·절이 들어 있는지 검사한다.
3. 있으면 3.3처럼 치환하거나 제외하고 `[FILTERED: <원어> → <치환|제외>]` 로 기록한다. 치환한 문장을 HIG 인용이라고 쓰지 않고 `합성:` 을 붙인다.
4. 남은 보편 원칙만 결정 근거로 `SKILL.md`·결과물에 적는다. 대비 수치는 4.5:1·3:1을 "HIG가 인용한 WCAG AA", 7:1을 "WCAG AAA"로 출처를 구분한다.

---

## 4. 실패·변경 감지

- **404 + `text/html`** → 슬러그 오타이거나 경로 규칙이 바뀐 것이다. 인덱스 JSON에서 슬러그를 다시 찾는다.
- **HTML 200 + 짧은 본문** → JS 셸이다. `.md`/`.json`으로 우회한다.
- 개정 여부는 `ETag`·`Last-Modified`·`customMetadata.alert-date`/`alert-text`로 본다. 바뀌면 이 문서와 `official-sources.md`의 발췌를 다시 대조한다.

## 5. 재검증 명령

```sh
# 기대한 HTTP 200 + Content-Type(JSON/Markdown)이 아니면(HTML 셸 폴백·404·오류) 즉시 비정상 종료한다(fail-closed).
check() { # check <URL> <기대 Content-Type 접두어>
  res="$(curl -fsSL -o /dev/null -w '%{http_code} %{content_type}' "$1")" || { printf 'FAIL curl %s\n' "$1" >&2; exit 1; }
  code="${res%% *}"; ctype="${res#* }"
  case "$code $ctype" in
    "200 $2"*) printf 'OK   %s %s\n' "$code" "$ctype" ;;
    *) printf 'FAIL %s %s (기대 200 %s*) %s\n' "$code" "$ctype" "$2" "$1" >&2; exit 1 ;;
  esac
}
# 인덱스 JSON / HIG 문서 JSON / HIG 문서 Markdown / API 문서 Markdown / API 문서 JSON
check https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json application/json
check https://developer.apple.com/tutorials/data/design/human-interface-guidelines/layout.json application/json
check https://developer.apple.com/design/human-interface-guidelines/layout.md text/markdown
check https://developer.apple.com/documentation/swiftui/view.md text/markdown
check https://developer.apple.com/tutorials/data/documentation/swiftui/view.json application/json
```

JSON 구조를 확인할 때:

```sh
curl -sS https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json | python3 -c 'import json,sys; d=json.load(sys.stdin); print([v["url"] for v in d["references"].values() if v.get("type")=="topic"])'
curl -sS https://developer.apple.com/tutorials/data/design/human-interface-guidelines/layout.json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["metadata"].get("customMetadata"), d["metadata"].get("platforms"))'
```
