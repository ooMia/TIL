---
name: theme-concept-synthesis
description: Use when turning a concept image (palette, material, print texture, motif only) and a wireframe image (structure, density, component placement only) into a Light/Dark design theme — writing the Gemini concept-image prompt, blocking image-born typo HEX and fake metrics, defending embed-host backgrounds, verifying contrast with Playwright, and promoting components to archive/.
---

# 컨셉 이미지 · 와이어프레임 합성 테마 제작

컨셉 이미지와 와이어프레임은 **서로 다른 입력**이다. 컨셉 이미지는 팔레트·재질·인쇄 질감·모티프만 주고, 와이어프레임은 정보 구조·구획·밀도·컴포넌트 배치·인터랙션 뼈대만 준다. 둘 중 어느 쪽도 문구·수치·데이터의 출처가 아니다. 구현 에이전트(Codex 등)는 두 이미지를 **토큰 먼저, 컴포넌트 나중** 순서로 합성하고, 내용은 실제 근거(PR #, 커밋 SHA, 실측값, 공개 URL)로만 채운다.

이 스킬은 `ooMia/canvas-core-mcp`에서 반복된 테마 양산에서 드러난 방어 규칙을 정리한다. 검증 등급 표기는 [검증·증빙 표준](../../playbooks/verifiable-evidence/README.md)을 따른다.

## 0. 최소 체크리스트 (착수 전에 복사해 둔다)

- [ ] 컨셉 이미지와 와이어프레임을 **역할이 섞이지 않게** 따로 받았고, 컨셉 이미지에 글자·숫자·HEX·UI 카드가 있으면 그 영역은 버렸다.
- [ ] 컨셉 이미지에서 가져온 것은 색·질감·모티프뿐이고, 화면 문구·수치는 실제 근거에서 다시 채웠다.
- [ ] 오타 HEX·가짜 수치·없는 인프라 이름·깨진 한글·평문/사각 `AI` 배지 0건이다.
- [ ] 토큰을 먼저 정의했고, 모든 컴포넌트가 토큰만 소비한다(컴포넌트에 HEX 하드코딩 0건).
- [ ] 의미 토큰(`--paper`·`--surface`·`--ink`·`--display`·`--rule`·`--accent` 등)으로 Light/Dark 듀얼 테마를 만들고, 테마 차이는 토큰 오버라이드뿐이다.
- [ ] 독립 컴포넌트 10종 이상을 같은 규약(`0px` 직각·헤어라인·여백, 테마마다 다르면 토큰 분기)으로 만들었다.
- [ ] 한글 타이포: `word-break: keep-all`, 본문 `text-align: justify`, 넉넉한 `line-height`(1.8 이상), 고정폭 본문 + 세리프 제목 같은 역할 분리.
- [ ] `prefers-reduced-motion`에서 전환·애니메이션을 끄고, hover·active·focus-visible과 키보드 조작은 유지한다.
- [ ] `html`뿐 아니라 `body`·최상위 래퍼·헤더·푸터·표·아코디언·스펙 컨테이너에 명시적 `background`/`color`가 있다(임베드 호스트 방어).
- [ ] Playwright에서 Light/Dark × 320–1440px(모바일 390 포함) 가로 넘침 0, 외부 요청 0, 콘솔·페이지 오류 0을 확인했다.
- [ ] 호스트가 `html` 배경을 검게 덮는 시뮬레이션에서도 본문 텍스트 WCAG 대비 4.5:1 이상을 실측했다.
- [ ] `archive/` 승격은 `dry-run → --write → archive:verify → archive:export` 순서로 통과했고, `attribution.human`/`attribution.agent`를 분리해 적었다.
- [ ] 비밀값·개인 경로·내부 프롬프트 원문·미공개 정보 0건이다.

## 1. 입력을 둘로 나눈다 — 컨셉 이미지와 와이어프레임

| 입력 | 주는 것 | 주면 안 되는 것 | 실제 값 예시 |
| --- | --- | --- | --- |
| 컨셉 이미지 (Gemini / Nano Banana 3 등) | 색견본, 종이 결, 잉크·오버프린트·인쇄 질감, 일러스트 모티프, 빛의 방향 | 글자, 숫자, HEX 라벨, 차트, UI 카드·레이아웃, 버튼, 로고, 배지, 워터마크 | Pine Overprint: 크림 `#E6E0D4` · 솔잎 `#1B3F33` · 버밀리온 `#C64628` · 브라스 `#B0934D` (`mockups/pine-overprint/index.html` L11–16) |
| 와이어프레임 | 정보 구조, 구획과 그리드, 밀도, 컴포넌트 배치, 인터랙션 뼈대 | 완성 팔레트, 최종 문구, 그럴듯한 수치 | 캐러셀·아코디언·필터·비교표의 배치와 선택 상태 |

### 1.1 Gemini 컨셉 이미지 프롬프트 규칙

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

### 1.2 와이어프레임 분리 원칙

- 와이어프레임은 회색 뼈대만 담는다: 블록 순서, 그리드 열, 섹션 높이감, 컴포넌트 배치, 인터랙션 어포던스.
- 색·재질·모티프가 섞인 레퍼런스는 컨셉 이미지와 와이어프레임 두 장으로 다시 나눠 받는다.
- 와이어프레임에 적힌 수치·문구도 데이터가 아니다. 콘텐츠는 실제 근거로 교체한다.

## 2. 합성 지시 체크리스트 (구현 에이전트에게 넘기는 순서)

1. **토큰 먼저** — 파일 맨 위에 토큰 블록 하나를 둔다. 의미 토큰 `--paper`, `--surface`, `--ink`, `--display`, `--rule`, `--accent`(필요 시 `--inverse`, `--line`, `--corner`)를 원시 팔레트 변수에서 파생하고, Dark는 같은 토큰 이름만 오버라이드한다.
2. **규약을 토큰으로** — 모서리 `0px` 직각, 헤어라인 `1px`, 여백 스케일, 인쇄 질감(오버프린트·그레인)을 토큰이나 공용 규칙으로 고정한다. 테마마다 달라야 하면 토큰으로 분기한다.
3. **컴포넌트는 토큰만 소비** — HEX 하드코딩 0건, 독립 컴포넌트 10종 이상. 각 컴포넌트는 단독 표본으로도 렌더돼야 한다.
4. **한글 타이포** — `word-break: keep-all`, 본문 `text-align: justify`, `line-height` 1.8 이상, 고정폭 본문 + 세리프 제목처럼 역할을 나눈다.
5. **동작** — hover·active·focus-visible, 키보드(방향키·Home·End·Esc·Esc 후 초점 복귀), `prefers-reduced-motion` 존중. 외부 요청(글꼴 CDN 포함) 0건, CSP는 인라인 스크립트 해시를 고정한다.
6. **근거 자리** — 모든 수치·문장에 출처(PR #, 커밋 SHA, 실측값과 환경, 공개 URL)를 단다.
7. **Attribution** — 사람(팔레트·편집 기준·수록 글·측정 조건 결정)과 구현 에이전트(출처 대조·도판·동작·승격 도구 구현·검증)의 범위를 나눠 README와 `archive/` 메타데이터에 적는다.

## 3. 이미지에서 온 오타·가짜 수치 차단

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

## 4. 임베드 호스트 방어 CSS (실측 버그)

**사례 ([ooMia/canvas-core-mcp PR #31](https://github.com/ooMia/canvas-core-mcp/pull/31), `feat/pine-overprint`, 헤드 `fbf93dc2fb648f07a8881faaa4e1666f49f779f9`).** [`mockups/pine-overprint/index.html`](https://github.com/ooMia/canvas-core-mcp/blob/fbf93dc2fb648f07a8881faaa4e1666f49f779f9/mockups/pine-overprint/index.html#L33)은 L2에서 `<html class="pine" data-theme="light">`를 쓰고 L33의 `.pine { background: var(--paper); }`로 `html`에만 배경을 칠한다. L412의 `<body id="top">`과 페이지 래퍼·헤더·푸터·표·아코디언에는 배경·글자색이 없다. ChatGPT 캔버스 뷰어 같은 다크 호스트 iframe이 `html` 배경을 덮거나 투명하게 만들면 `var(--surface)`를 직접 가진 카드만 크림색으로 남고, 나머지는 검은 바탕 위에 Light 테마의 초록 글씨(`--deep-pine #1B3F33`, `--ink-body #16231E`)가 놓인다. WCAG 대비는 `#1B3F33` on `#E6E0D4` = 8.85:1, `#16231E` on `#E6E0D4` = 12.35:1이지만, on `#000000`는 1.81:1, 1.29:1로 4.5:1에 크게 못 미친다.

규칙:

- `html.<theme>`, `body`, 최상위 페이지 래퍼, 헤더·푸터, 표 본문 행과 첫 열, 스펙 컨테이너, 아코디언·목록 패널에 **각각** `background: var(--paper | var(--surface))`와 `color: var(--ink | var(--display))`를 지정한다.
- `color-scheme: light` / `dark`를 루트 토큰에 둔다. `body`를 투명하게 두지 않고, 페이지처럼 보이는 래퍼는 모두 자기 배경을 칠한다.
- 호스트 `!important`가 `html`에만 걸려도 아래 레이어가 자기 배경을 칠하므로 글씨가 묻히지 않는다. `html` 배경 상속에 기대지 않는다.

```css
/* 1) 토큰은 html 루트에서만 정의한다. 값은 Pine Overprint 실측 토큰 예시. */
html.pine {
  --paper: #E6E0D4;   --surface: #EFEAE0;
  --ink: #16231E;     --display: #1B3F33;
  --rule: rgba(27, 63, 51, 0.22);
  --accent: #C64628;
  color-scheme: light;
  background: var(--paper);
  color: var(--ink);
}
html.pine[data-theme="dark"] {
  --paper: #101E19;   --surface: #152720;
  --ink: #EAE4D7;     --display: #EAE4D7;
  color-scheme: dark;
}

/* 2) 호스트가 html 배경을 덮어도 페이지·섹션·표가 각자 배경을 칠한다 */
html.pine body,
.pine .po-page,
.pine .po-header,
.pine .po-footer,
.pine .po-spec,
.pine .po-accordion,
.pine .po-compare tbody tr,
.pine .po-compare td:first-child {
  background: var(--paper);
  color: var(--ink);
}
.pine .po-card,
.pine .po-panel {
  background: var(--surface);
  color: var(--ink);
}
```

클래스 이름은 테마의 실제 구조에 맞춰 바꾼다. 핵심은 배경을 칠하는 레이어마다 선택자를 **하나씩 빠짐없이** 나열하는 것이다.

## 5. Playwright 대비 검증 (임베드 호스트 시뮬레이션 포함)

- **화면 매트릭스:** Light/Dark × 320–1440px 전 정수 너비 × 보기(갤러리·완성본) × 표본 단독 보기. 너비마다 가로 넘침 0, 외부 요청 0(`route.abort`), 콘솔·페이지 오류 0을 확인한다.
- **호스트 시뮬레이션:** 로드 뒤 `html { background: #000 !important; }`를 주입하고, 글자가 있는 모든 요소에 대해 자기/조상 배경을 rgba 합성해 WCAG 대비를 계산한다. 본문 텍스트는 4.5:1 이상이어야 하고, `body`·페이지 래퍼의 `backgroundColor`가 투명이 아니어야 한다.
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
    await page.addStyleTag({content: 'html { background: #000 !important; }'});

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

## 6. `archive/` 큐레이션 승격 (`dry-run → write → verify → export`)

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

## 7. 근거·기여도·공개 경계 (Attribution & Exposure)

- **근거:** 실제 `PR #`, 커밋 SHA, 실측값과 환경(예: Node.js 24.22.3 · Chromium 156.0.8078.79 · `npm test` 157 통과), 공개 URL만 적는다. 과거 실험을 이번 실행처럼 쓰지 않는다.
- **기여도 분리:** 사람(팔레트·편집 기준·수록 글·측정 조건 결정)과 구현 에이전트(출처 대조·도판·동작·승격 도구 구현·검증)의 범위를 문장·표·`attribution`으로 나눈다.
- **공개 금지:** 비밀값, 개인 경로, 내부 프롬프트 원문, 공개 범위 밖 자산의 식별 정보.
- **사람 검토:** `archive:verify`의 위생 검사(`hygieneChecked`)를 통과해도 제3자 권리·근거 진위·실행 코드 안전성은 사람이 검토한다. 검토 전 HTML·SVG를 실행하지 않는다.
- 관련 규칙: [협업 규칙 §5 근거 표시](../../COLLABORATION.md#5-근거-표시) · [OWNER_PROFILE §5.1 근거 우선](../../OWNER_PROFILE.md#51-근거-우선) · [검증·증빙 표준](../../playbooks/verifiable-evidence/README.md)

## 8. 완료 보고 형식

1. **테마:** 이름, Light/Dark 핵심 토큰 값, 컴포넌트 수.
2. **입력:** 컨셉 이미지·와이어프레임 분리 여부, 이미지에서 버린 오타·가짜 수치 건수.
3. **검증:** `npm run check`·`npm test` 결과, Playwright 화면 수, 호스트 `#000` 시뮬레이션 최소 대비, Node·Chromium 버전, 외부 요청 0, 콘솔 오류 0.
4. **아카이브:** 승격한 `id@version` 목록과 `archive:verify` 결과.
5. **한계:** 실행하지 못한 경로와 이유.
6. **PR:** URL·브랜치·커밋 SHA. 머지는 하지 않고 저장소 규칙의 한 줄 머지 명령만 제시한다.
