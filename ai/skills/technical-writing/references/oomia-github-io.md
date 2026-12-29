# 계층 2 — oomia.github.io 렌더링 프로파일

**검증 시점:** 2026-12-29 (Asia/Seoul). **기준 스냅샷:** `ooMia/oomia.github.io` `1c8ba7fb33623d4cd019b6984ca63831ed64e847`, `ooMia/oomia.github.io.docs` `794d137c2970d47e8fb333502a238b496b3683f2`.

이 문서는 지금 `oomia.github.io`가 **실제로** 받아 읽히게 하는 표기만 담는다. 계층 1(일반 글쓰기, [../SKILL.md](../SKILL.md))과 별개의 영역이며, 계층 1의 원칙이 먼저다. 사이트 파이프라인이 바뀌면 §6의 소스 파일을 다시 읽고 §7 방법으로 재검증한 뒤 이 문서를 고친다. **읽지 않고 추측한 기능을 추가하지 않는다.**

## 0. 파이프라인 요약

- **`.md`** → `satteri`(Rust) processor. 기능 플래그: `gfm: true, frontmatter: true, math: true, headingAttributes: true, directive: true, superscript: true, subscript: true, wikilinks: true, smartPunctuation: false`. `mdastPlugins: [readingTime, nativeCodeSources]`, `hastPlugins: [nativeArticlePresentation]`. raw HTML은 기본값(`rawHtml` 미설정 = false)으로 **불투명 raw 노드로 그대로 다시 출력**된다.
- **`.mdx`** → Astro unified processor: `remark-gfm`, `remarkReadingTime`, `linkCardBinding`, smartypants `false`; rehype: `rehypeArticlePresentation`, `rehype-raw`(passThrough MDX node types). raw HTML은 MDX JSX로 파싱된다. **remark-math·directive·superscript/subscript·headingAttributes는 없다.**
- **공통 후처리(`article-native.ts`):** `table` → `.article-table-scroll` 래퍼(`tabindex=0`, `role=region`, `aria-label`), 코드 펜스 → `figure.article-code-frame` + 복사 버튼 툴바 + `catppuccin-latte`/`catppuccin-mocha` Shiki, ` ```mermaid ` → 빌드 시 Chromium으로 light/dark 두 SVG를 렌더해 `<figure class="article-mermaid" data-mermaid>`의 `<img>`로 넣고 원문 `<details>`를 붙인다.
- **컴포넌트 주입:** 글 페이지가 `article.Content components={{ Callout, LinkCard }}`를 넘긴다 → **`Callout`·`LinkCard`는 `.mdx`에서만 컴포넌트로 동작**한다.

## 1. 검증된 기능 매트릭스

| 기능 | `.md` | `.mdx` | 실제 출력·제약 |
| --- | --- | --- | --- |
| GFM 표 | ✅ | ✅ | `<div class="article-table-scroll" tabindex="0" role="region" aria-label=…>`로 감싸짐(가로 스크롤, 표 `min-width: 520px`). |
| GFM 각주 `[^1]` | ✅ | ✅ | 본문 `<sup><a href="#user-content-fn-1" id="user-content-fnref-1" data-footnote-ref>1</a></sup>`, 글 끝에 `<section data-footnotes class="footnotes">`. 제목은 영문 `Footnotes`(`h2.sr-only#footnote-label`), 뒤로가기 `↩`(`aria-label="Back to reference 1"`). |
| 참조형 링크 `[1]` + `[1]: url` | ✅ | ✅ | `<a href="url">1</a>` 일반 인라인 링크. |
| 인라인 raw HTML `<small>` `<sub>` `<sup>` `<kbd>` `<mark>` | ✅ | ✅ | 그대로 출력·렌더. 사이트 전용 CSS 없음(브라우저 기본). |
| `<details><summary>` 접기 | ✅ | ✅ | 그대로 출력·렌더. 사이트 전용 CSS 없음(브라우저 기본). 빈 줄로 구분한 안쪽 마크다운·코드 펜스도 동작. |
| `**굵게**` `*기울임*` `~~취소~~` | ✅ | ✅ | GFM. docs 규칙이 발행 글의 `~~…~~` 잔존을 WARN. |
| 작업 목록 `- [x]` | ✅ | ✅ | `<input type="checkbox" disabled>`(checked). |
| 제목 id `## 제목 {#id}` | ✅ | ❌ | `.md`: `<h2 id="custom-heading">`. `.mdx`: `{#…}`가 JS 식으로 읽혀 acorn 파싱 실패 → 빌드 실패. |
| 위첨자 `x^2^` · 아래첨자 `H~2~O` | ✅ | ❌ | `.md`: `<sup>`/`<sub>`. `.mdx`: `^`는 글자 그대로, **단일 `~`는 GFM 취소선 `<del>`**이 된다 → `<sup>`/`<sub>`를 쓴다. |
| 수식 `$…$` · `$$…$$` | ⚠️ | ❌ | `.md`: 문법은 인식되나 `<code class="language-math math-inline">`/`math-display` 코드로만 나온다(조판 없음 — 사이트에 KaTeX/remark-math 없음). `.mdx`: 글자 그대로. 수식은 코드·Mermaid·문장으로 쓴다. |
| `:::note` 지시문 | ❌ | ❌ | `.md`: **블록 내용이 통째로 사라진다**(출력 없음). `.mdx`: 글자 그대로. 쓰지 않는다. |
| `==형광펜==` | ❌ | ❌ | 글자 그대로. |
| GitHub 경고 `> [!NOTE]` | ❌ | ❌ | `[!NOTE]`가 글자로 남는 보통 인용문. |
| `[[위키링크]]` | ❌ | ❌ | `.md`: 깨진 상대 링크(`href="%EC…"`)가 된다. `.mdx`: 글자 그대로. docs 규칙도 WARN. `[제목](/articles/…)`를 쓴다. |
| ` ```mermaid ` | ✅ | ✅ | 빌드 시 렌더. 실패하면 빌드 오류 `Mermaid rendering failed in <file>`. SVG는 script·foreignObject·image·iframe·a·이벤트 속성·외부 URL 금지 검사를 통과해야 한다. |
| 코드 펜스 | ✅ | ✅ | Shiki(`catppuccin-latte`/`catppuccin-mocha`), 복사 버튼 툴바, 원문 보존. |
| `<Callout tone="info" \| "warning">` | ❌ | ✅ | `.mdx`: `<aside class="callout" data-tone="info">`(사이트 스코프 스타일). `.md`: `<Callout>` 태그가 컴포넌트로 치환되지 않고 알 수 없는 요소로 그대로 나온다. 그 밖의 `tone`은 `Unsupported Callout tone` 오류. |
| Rich LinkCard | ❌ | ✅(조건부) | `.mdx`의 독립 외부 링크 문단/블록이면서 그 URL이 docs가 만든 `derived/external-links.json`에 있을 때만 카드로 바뀐다. 아니면 보통 링크. `.md`는 자동 변환 없음. |
| 외부 `<iframe>` | ✅ | ✅ | CSP가 허용(사이트 `csp.e2e.ts`가 외부 embed 동작을 확인). |
| 인라인 `<script>`·`onclick` 등 | ❌ | ❌ | CSP `script-src-attr 'none'`·해시 없는 인라인 스크립트 차단. 글에 스크립트·이벤트 속성을 넣지 않는다. |
| `<style>` 블록 | ❌ | ❌ | style-src 해시 기반 → 차단. 인라인 `style=""` 속성은 허용(`style-src-attr 'unsafe-inline'`). |

## 2. 확장자 선택

- 기본은 `.md`. 산문 글은 `.md`로 쓴다.
- `.mdx`는 `Callout`·`LinkCard`가 꼭 필요할 때만 고른다.
- 같은 기능도 표기가 다르다: 위첨자·아래첨자는 `.md`에서 `^…^`/`~…~`지만 `.mdx`에서는 `<sup>`/`<sub>`; 제목 id는 `.md`만 `{#id}`; `{`·`}`가 든 문장은 `.mdx`에서 JS 식으로 읽힌다(코드 스팬·`&#123;`·`.md`로).

## 3. 복사용 문법

### 3.1 짧은 인용 — 참조형 링크 `[1]`

````markdown
측정 전후는 [1]에 정리했다.

[1]: https://github.com/ooMia/oomia.github.io/pull/104
````

### 3.2 근거·조건을 문장 밖으로 — 각주 `[^1]`

````markdown
빌드가 매니페스트와 HTML 해시를 대조한다.[^1]

[^1]: [해석기 코드](https://github.com/…/resolve-reports.mjs) · 2026-12-29 실행 로그 기준.
````

### 3.3 한 줄 조건 — 작은 보조 표기

````markdown
<small>측정 환경: Linux 컨테이너, Node 24.24.0, 글마다 24회 교대 측정.</small>
````

### 3.4 재현 명령 접기 — `<details>`

````markdown
<details>
<summary>재현 명령</summary>

```bash
node .github/scripts/check-article-rules.mjs content/articles/...
```

</details>
````

### 3.5 콜아웃 — `.mdx`만

````markdown
<Callout tone="info">

독자가 먼저 알아야 할 조건.

</Callout>
````

`tone`은 `info`(기본)와 `warning`만 받는다.

### 3.6 도식 — Mermaid (`.md`·`.mdx` 공통)

````markdown
```mermaid
flowchart TD
  A["요청"] --> B{"조건?"}
  B -->|"예"| C["배포"]
  B -->|"아니요"| D["건너뛰기"]
```
````

- 코드에 없는 상자·화살표를 넣지 않는다.
- 라벨에 괄호·특수문자·`~`가 있으면 큰따옴표로 감싼다.
- 한글 라벨은 렌더 결과 SVG에 포함된다(사이트 fixture가 검증).

### 3.7 frontmatter (docs `content/articles/…`)

```yaml
---
title: "독자가 이해할 제목"
description: "문제와 달라진 점을 담은 한두 문장"
author: oomia
category: Dev Log & Workflow
tags:
  - ASTRO
  - AUTOMATION
date: 2026-12-29
updatedDate: 2026-12-29
draft: false
---
```

- 필수: `title`, `description`, `author`(`oomia`만 허용), `category`(닫힌 목록: `Systems & Infra`, `Java & Engineering`, `Dev Log & Workflow`), `tags`(닫힌 목록에서 1~3개, 중복 불가, 대문자 정규화: `JAVA`, `JUNIT`, `TDD`, `REGEX`, `TROUBLESHOOT`, `INTELLIJ`, `ASTRO`, `CONTAINER`, `WSL`, `PRECOURSE`, `AUTOMATION`, `AGENT`).
- 선택: `aliases`, `date`, `updatedDate`, `draft`(boolean).
- 기존 글 본문을 고치면 `updatedDate`를 오늘(Asia/Seoul)로 갱신한다(docs 규칙 WARN, `--fix`로 보정 가능).
- 오디오·비디오 파일을 이미지 문법(`![]()`)·`<img>`로 임베드하면 docs 규칙 ERROR다. 링크 `[파일명](경로)` 또는 `<audio controls src="…">`를 쓴다.

## 4. 지원하지 않거나 막히는 것 (요약)

| 쓰지 않을 것 | 무슨 일이 생기나 |
| --- | --- |
| `.mdx`의 `{…}` (예: 제목 `{#id}`) | acorn 파싱 실패로 빌드 중단. |
| `.mdx`의 단일 `~` (`H~2~O`) | GFM 취소선 `<del>`로 바뀐다. `<sub>`를 쓴다. |
| `.md`·`.mdx`의 `:::note` | `.md`는 내용이 사라지고 `.mdx`는 글자로 보인다. |
| `==형광펜==`, `> [!NOTE]`, `[[위키링크]]` | 변환되지 않거나 깨진 링크가 된다. |
| `$…$` 수식 | `.md`는 코드 취급(조판 없음), `.mdx`는 글자. |
| 인라인 `<script>`, `on*` 속성, `<style>` | CSP가 차단한다. |
| `.md`의 `<Callout>`·`<LinkCard>` | 컴포넌트로 치환되지 않는다(MDX 전용). |
| 오디오·비디오를 `![]()`·`<img>`로 | docs 규칙 ERROR. |
| `<!-- TODO -->`, `~~취소선~~` | docs 규칙 WARN. 발행 전 정리한다. |

각주 h2 제목(`Footnotes`)과 뒤로가기 문구(`Back to reference 1`)는 영문이다. 화면에는 `sr-only`로 숨겨진다.

## 5. 발행 전 확인

- docs 규칙: `node .github/scripts/check-article-rules.mjs content/articles/<path>.md` → ERROR 0.
- 포맷: `npx prettier@3.9.6 --check content/articles/<path>.md` (main push의 `Publish Docs`가 `--write`로 정규화).
- 계약 테스트: `node --test .github/scripts/*.test.mjs`.
- Site CI가 실제 렌더·빌드·산출물을 판정한다(`pnpm --filter web test:docs-snapshot`, `test:native-rendering`, `vp run build`, `test:built-site`).
- 외부 링크는 비로그인 HTTP 200을 확인한다.

## 6. 재검증용 소스 파일 (사이트 변경 시 먼저 읽기)

기준 스냅샷: `ooMia/oomia.github.io` `1c8ba7fb33623d4cd019b6984ca63831ed64e847`(2026-12-29), `ooMia/oomia.github.io.docs` `794d137c2970d47e8fb333502a238b496b3683f2`(2026-12-28). 공개 저장소이므로 `https://github.com/ooMia/oomia.github.io/blob/<SHA>/<path>`로 읽는다.

| 파일 | 무엇을 결정하나 |
| --- | --- |
| `packages/md/src/index.ts` | `satteri`·`mdx`·`remark-gfm`·external-link 등 export. |
| `apps/web/src/lib/content/article-processors.ts` | `.md` `markdownFeatures`(gfm·math·headingAttributes·directive·superscript·subscript·wikilinks·smartPunctuation false)와 `.mdx` 플러그인 목록, Shiki 테마. |
| `apps/web/src/lib/content/article-native.ts` | 표 스크롤 래퍼, 코드 툴바, Mermaid light/dark `<img>` + 원문 `<details>`, 각주 코드 소스 보존. |
| `apps/web/src/lib/content/mermaid.ts` | Chromium 렌더, SVG 금지 요소(script·foreignObject·image·iframe·a)·외부 URL 차단. |
| `apps/web/src/lib/content/link-card.ts` · `link-card-binding.ts` | LinkCard 메타데이터 해석(`derived/external-links.json`)과 MDX 링크 변환. |
| `packages/md/src/plugins/mdast/external-link/normalize.ts` | LinkCard 후보가 되는 '독립 외부 링크' 조건(문단/블록, 단일 링크). |
| `apps/web/src/components/Callout.astro` | `tone: "info" \| "warning"`, 그 외 값은 오류. |
| `apps/web/src/pages/articles/[...id].astro` | `article.Content components={{ Callout, LinkCard }}`. |
| `apps/web/src/content.config.ts` | 글 frontmatter 스키마(`title`, `description`, `author`, `category`, `tags`, `aliases`, `date`, `updatedDate`, `draft`). |
| `apps/web/astro.config.mts` | CSP(`object-src 'none'`, `base-uri 'self'`, `script-src-attr 'none'`, `style-src-attr 'unsafe-inline'`), MDX 통합. |
| `apps/web/src/components/presentation/article.css` | 본문 CSS. 각주·`<small>`·`<details>` 전용 규칙은 없다(브라우저 기본). `.article-table-scroll`, `.article-code-frame`, `.article-mermaid`, `.article-body blockquote` 등. |
| `apps/web/src/layouts/HeadLayout.astro` · `apps/web/src/lib/security/theme-csp.ts` | 인라인 스크립트 해시 등록과 최종 CSP. |
| `apps/web/tests/csp.e2e.ts` | CSP가 외부 iframe을 허용하고 인라인 스크립트를 막는 것을 확인. |
| `apps/web/tests/link-card/astro/src/content/native-markdown.md` · `native-mdx.mdx`, `native.mjs` | 사이트 자체가 `test:native-rendering`으로 검증하는 `.md`/`.mdx` 공통 렌더 fixture. |
| `apps/web/src/lib/content/taxonomy-values.ts` | 닫힌 category·tag 목록(정본). |
| docs `.github/scripts/article-rules.mjs` · `check-article-rules.mjs` · `article-taxonomy.mjs` | docs 글 규칙과 taxonomy 미러. |
| docs `.github/workflows/check.yml` · `format.yml` · `.githooks/pre-commit` | 계약 테스트, Prettier 정규화, 커밋 전 검사. |
| docs `content/templates/article.md` | frontmatter 템플릿. |

## 7. 이 매트릭스를 검증한 방법 (2026-12-29)

- `.md`: `satteri`의 `markdownToHtml(source, { features })`에 `article-processors.ts`의 `markdownFeatures`를 그대로 넘겨 표본을 렌더.
- `.mdx`: `@mdx-js/mdx` `evaluate(source, { remarkPlugins: [remarkGfm] })`로 표본을 평가.
- docs 규칙: `article-rules.mjs`의 `checkArticle`에 각주·`[1]`·`<small>`·`<details>` 표본을 넣어 결과 `[]`(위반 0) 확인.
- 설정·스타일·CSP는 §6 파일을 직접 읽어 확인.
- **한계:** 쓰기 작업 환경의 메모리 제한(2GB 데이터 세그먼트)으로 전체 Astro 빌드는 실행하지 못했다. 전체 렌더·빌드는 Site CI(`test:native-rendering`, `vp run build`, `test:built-site`)가 매 PR에서 판정한다. 기능을 새로 추가할 때는 이 문서의 표본을 파서로 먼저 확인하고, 필요하면 Site fixture에 넣어 CI로 확인한다.
