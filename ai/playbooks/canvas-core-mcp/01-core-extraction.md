# 01. 핵심 코어 5개 추출 — 입출력 계약과 제거 대상

[진입점 README](README.md) · [다음: 02-remote-mcp-deploy.md →](02-remote-mcp-deploy.md)

**목표:** `ooMia/FDE-ready`의 `apps/agentic-canvas`(커밋 `0f197e0`)에서 구현 난도가 높은 코어 5개만 골라, 브라우저·로컬 PC에 종속되지 않는 계약으로 다시 적는다. 아래 계약은 원본 코드에서 확인한 사실이며, 재설계 패키지(`ooMia/canvas-core-mcp`)가 지켜야 할 최소 입력·출력·오류 규칙이다.

## 추출 범위 한눈에 보기

| 핵심 코어 | 원본 파일(줄 수) | 재설계 위치 | 브라우저 의존 |
| --- | --- | --- | --- |
| 1. 도메인·투영 | `src/model.ts`(134) · `src/composition.ts`(83) · `src/geometry.ts`(31) | `src/core/` (`model`, `composition`, `geometry`) | 없음 |
| 2. 원자적 편집·버전 저장 | `server/edit.mjs`(420) · `server/store.mjs`(122) | `src/core/` (`edit`, `store`) | 없음 |
| 3. 렌더·출력 | `server/output.mjs`(246) · `server/print.mjs`(111) | `src/render/` (`output`, `print`) | Playwright Chromium |
| 4. 인쇄 품질 검사 | `server/quality.mjs`(206) | `src/render/` (`quality`) | Chromium CDP + `pdfjs-dist` |
| 5. 프리셋 | `src/design.ts`(160) | `src/presets/` (`editorial`, `swiss`, `display`) | 없음 |

원본 핵심 파일 합계는 약 1,500줄이다. 나머지 앱 셸·실험 코드·산출물은 가져오지 않는다(아래 [제거 대상](#제거-대상) 참고).

## 1. 도메인·투영 — `src/core/`

### 1.1 `model` — 프로젝트 스키마와 검증

**입력:** 프로젝트 JSON 문자열(`parseProject(text)`) 또는 템플릿 JSON 문자열(`parseTemplate(text)`).

**출력:** 검증을 통과한 `Project` / `Template` 객체. 실패 시 한국어 메시지를 담은 `Error`를 던진다.

| 타입 | 핵심 필드 |
| --- | --- |
| `Project` | `schemaVersion: 1\|2`, `name`, `pages: Page[]`(1개 이상), `assets: ComponentAsset[]`, `templates: Template[]`, 선택 `fonts: FontFaceAsset[]`, `category`, `format`, `active` |
| `Page` | `id`, `name`, `width`, `height`(1..20000 정수), `instances: Instance[]`, 선택 `design`, `background`, `template`, `caption`, `sources: {label, url}[]`(url은 **https만**) |
| `Instance` | `id`, `assetId`, `name`, `x`, `y`, `width`, `height`, `viewport`, `policy: 'fixed'\|'responsive'`, `fit: 'contain'\|'cover'\|'crop'`, `crop: {scale, x, y}`, 선택 `surface`, `scripts`, `interactive`, `slots`, `transform`, `clip`, `templateId`, `role`, `gridArea`, `treatment`, `visible`, `locked` |
| `ComponentAsset` | `id`, `name`, `version`, `entry`, `viewport`, `files: Record<path, base64>`(경로에 `\`, `:`, 제어문자, `.`·`..` 세그먼트 금지), `kind: 'html'\|'composite'\|'native'`, 선택 `native`, `fields`, `instances`, `scripts`, `authoring` |
| `Template` | `id`, `name`, `width`, `height`, `image`(PNG/JPEG/WebP/GIF/SVG `data:` URL만), `apertures: Aperture[]`(id 중복 금지, 각 4점 `0..1`) |
| `Aperture` | `id`, `kind: 'rect'\|'quad'`, `points: Point[4]`, 선택 `surface: Size` |

**검증 규칙(재설계에서도 유지):**

1. 페이지 id 중복 금지, 자산 id 중복 금지, 같은 인스턴스 목록 안의 인스턴스 id 중복 금지.
2. 합성 컴포넌트 그래프 검사: 순환 참조(`합성 컴포넌트에 순환 참조가 있어요`), 최대 중첩 **6단계**, 컴포넌트 확장 레이어 **2000개** 상한.
3. 페이지 레이어 확장 합계 **2000개** 상한.
4. 페이지 수 **100개**, 페이지당 인스턴스 **500개** 상한(`SIZE_LIMIT`).
5. 파일 경로 안전성과 base64 형식 검사, 템플릿 이미지 스킴 제한.
6. `sources[].url`은 `https:`만 허용(`isWebSource`).
7. `clip`은 `top+bottom<100`, `left+right<100`, 각 값 0..99, `radius` 0..2000.
8. `transform` 키는 `perspective`·`rotateX/Y/Z`·`originX/Y`·`scale`·`translateX/Y`·`shadow`만, 절댓값 20000 이하.

**원본 결합 정리:** 원본 `model.ts`는 `src/device/markup`(기기 목업), `src/native`(네이티브 레이어 검증), `shared/fonts.mjs`(프로젝트 글꼴 병합)를 함께 import한다. 재설계에서는 이 셋을 별도 작은 모듈(`fonts`, `native`, 선택 `mockup`)로 나누고, **기기 목업은 1차 추출에서 제외**해 스키마 필드만 선택적으로 둔다.

### 1.2 `composition` — 투영·맞춤 계산

**입력:** `Instance`, `Template[]`, (선택) `ComponentAsset[]`.

**출력·함수 계약:**

| 함수 | 계약 |
| --- | --- |
| `slotAssetId(instance, slotId, index)` | 슬롯 문자열/객체 설정에서 자산 id를 돌려준다. 첫 슬롯(index 0)은 기본 `instance.assetId` |
| `slotConfig(instance, slotId, index, asset)` | 슬롯별 `RenderSettings`(viewport·policy·fit·crop·surface·scripts·interactive)를 우선순위대로 합성 |
| `surfaces(instance, templates, assets=[])` | 템플릿이 없으면 `{t: undefined, imageBox: undefined, slots:[{id:'', width, height, transform}]}`. 템플릿이 있으면 `imageBox`(비율 유지 중앙 배치)와 각 유효 사각형 `aperture`의 픽셀 코너 → `projectQuad` 결과(`slots[]`) |
| `fitContent(config, width, height)` | `policy==='responsive'`이면 viewport를 대상 크기로, 아니면 고정 viewport. `contain`·`cover`·`crop`(contain × scale × crop offset)으로 CSS `translate(...) scale(...)` 생성 |
| `visualStyle(instance)` | 전체 합성에 대한 `perspective`·`translate`·`rotateX/Y/Z`·`scale`·`transformOrigin`·`drop-shadow` CSS |
| `visualClip(instance)` | `inset(top% right% bottom% left% round radius px)` |
| `frameChrome(instance)` | 장식 프레임(`flat`·`browser`·`stack`)의 CSS 조각 |

**불변 조건:** 투영 계산은 DOM·브라우저 API를 쓰지 않는 순수 함수여야 한다. 슬롯을 계산해도 인스턴스의 프레임(x/y/width/height)은 바뀌지 않는다.

### 1.3 `geometry` — 사각형 투영

| 함수 | 입력 | 출력 |
| --- | --- | --- |
| `validQuad(points)` | `Point[4]` | TL, TR, BR, BL 순서의 **엄격 볼록 사각형**인지(교차곱 0 또는 부호 혼합이면 false). 길이 4, 유한 수 좌표 |
| `projectQuad(points, width, height)` | 픽셀 코너 4점, 대상 픽셀 폭·높이 | CSS `matrix3d(...)` 문자열. 유효하지 않거나 퇴화(행렬식 0)면 `'none'` |

`projectQuad`는 `a, b, d, e, g, h` 계수로 원근 변환을 만든다. 단위 테스트는 정면(직사각형)·기울인 사각형·퇴화 사각형 `'none'` 반환을 고정한다.

## 2. 원자적 편집·버전 저장 — `src/core/`

### 2.1 `edit` — 배치 패치와 낙관적 동시성

**입력(`apply(store, input)`):**

```json
{
  "projectId": "선택. 새 프로젝트면 생략",
  "baseRevision": 3,
  "requestId": "선택. 재전송 멱등 키",
  "operations": [
    { "op": "addPage", "page": { "id": "page-1", "width": 1600, "height": 900, "name": "표지" } },
    { "op": "add", "pageId": "page-1", "layer": { "id": "title", "type": "text", "text": "제목", "frame": [64, 64, 800, 120] } },
    { "op": "update", "pageId": "page-1", "id": "title", "patch": { "text": "새 제목" } },
    { "op": "applyDesign", "pageId": "page-1", "design": "editorial", "parts": ["typography", "grid", "imageFrame"] }
  ]
}
```

- 지원 연산: `addPage`·`rename`·`applyDesign`·`removePage`·`compose`·`page`·`add`·`layout`·`duplicate`·`front`·`remove`·`order`·`update`(그리고 `gridArea`·`frame`·`rotation`·`assetId` 패치).
- `locked` 인스턴스는 `patch.locked === false`로 해제하지 않는 한 편집을 거부한다(`LOCKED`).
- 페이지·자산·인스턴스 크기 상한은 `parseProject`가 최종적으로 다시 검사한다.

**출력:** `{ projectId, revision, head, archived, project, origins, changed: string[] }`. `changed`는 이번 적용으로 시그니처가 바뀐 페이지 id 목록이다.

**오류·동시성 계약:**

| 상황 | 오류 코드 | 동작 |
| --- | --- | --- |
| `baseRevision`이 현재 `head`와 다름 | `REVISION_CONFLICT` (`{head}` 포함) | 아무것도 저장하지 않는다. 클라이언트는 최신 판을 다시 읽어 재시도 |
| 같은 `requestId`로 같은 내용 재전송 | — | 저장된 결과를 `replayed: true`로 돌려준다(부수 효과 없음) |
| 같은 `requestId`로 다른 내용 | `REQUEST_CONFLICT` | 거부 |
| 연산 하나라도 실패 | 연산 오류 코드 | `operations[]` 전체 롤백 — 커밋 전 메모리 사본에서만 적용하므로 버전이 생기지 않는다 |
| 프로젝트 48MiB 초과 | `SIZE_LIMIT` | 거부 |
| 페이지 100개·레이어 500개 초과 | `SIZE_LIMIT` | 거부 |

### 2.2 `store` — SQLite + 내용 주소 저장소

**입력:** 데이터 디렉터리(`CANVAS_HOME`, 기본 `data`), 선택 `{ readOnly: true }`.

**저장 구조:**

- `canvas.sqlite` — WAL, `busy_timeout=5000`, `foreign_keys=ON`. 테이블: `projects`(id, name, category, rev, updated, archived), `versions`(id, rev, body, origins, note, created), `requests`(key, digest, id, rev), `kv`, `documents`, `migrations`.
- `objects/` — SHA-256 내용 주소 blob(`0600`). 파일·이미지·템플릿·글꼴 바이트를 버전 간 공유한다.
- `output/` — 렌더·출력 결과(`.partial-*` 임시 디렉터리 → rename).

**함수 계약:**

| 함수 | 계약 |
| --- | --- |
| `commit({projectId, project, origins, baseRevision, note, requestId, hash}, after?)` | `BEGIN IMMEDIATE` 트랜잭션 안에서 `requestId` 재생 확인 → `baseRevision` 확인 → `rev = current.rev + 1` → 내용 주소로 pack → `versions` INSERT → 선택 `requestId` 기록. 48MiB·`parseProject` 검사 |
| `load(id, revision?)` | 지정 판(없으면 최신)의 프로젝트와 `origins`를 blob에서 복원 |
| `replay(key, hash)` | 멱등 재생. 다이제스트 불일치면 `REQUEST_CONFLICT` |
| `list({query, archived, limit, offset})` | 프로젝트 요약 목록(최신순, limit ≤100) |
| `blob(bytes)` / `bytes(key)` | 내용 주소 저장·검증 읽기. 키 형식 불일치 `INVALID_OBJECT`, 무결성 불일치 `CORRUPT_OBJECT` |

**이관·승인 제거:** 원본 `server/migrate.mjs`(v5 이관), `server/approve.mjs`(외부 스크립트 해시 승인), `documents`·`migrations`의 이관 경로는 새 패키지에 넣지 않는다. 상태는 새 스키마로 시작한다.

## 3. 렌더·출력 — `src/render/`

### 3.1 `output` — 미리보기와 파일 출력

**미리보기 `preview(store, snapshot, input)`**

| 입력 필드 | 의미 |
| --- | --- |
| `pageId` / `pageIds` | 대상 페이지(없으면 전체) |
| `instanceId`, `stateId`, `states[]` | 단일 레이어 캡처, 상태 변형 |
| `designs[]` | 한 페이지에 디자인 변형을 적용해 나란히 캡처(`designs.png`) |
| `compareRevision` | 이전 판과 나란히 캡처(`comparison.png`) |
| `checkPrint` | 인쇄 품질 검사까지 수행해 `quality`를 응답에 포함 |
| `inline` | 기본 true. `_image`로 PNG base64를 응답에 넣는다. `false`면 파일 경로만 |
| `submit` | 제출 검사(자리표시자·텍스트 넘침 등 error 승격) |

**출력:** `{ ok, manifest, diagnostics(최대 40), image, runId, quality?, devices?, _image? }`.

**출력 `output(store, snapshot, input, signal?)`**

- `formats`: `html`, `zip`, `json`, `pdf`, `pdf-raster`, `png`, `jpeg`, `webp`, `gif`, `svg`, `composite`, `template`.
- `paper`: `canvas`(페이지의 0.75배), `a4-landscape`(297×210mm), `a4-portrait`(210×297mm), `{widthMm, heightMm}`.
- **원자적 출력:** `output/.partial-<id>`에서 모두 만들고 성공 시 `output/<id>`로 `rename`한다. 실패하면 `.partial-*`를 지우고 오류를 던진다.
- **산출물:** 파일 목록과 SHA-256을 담은 `manifest.json`, 품질 검사가 있으면 `quality.json`, 요청 형식별 파일(`canvas.pdf`, `canvas-raster.pdf`, `page-001.png`, `site/...`, `site.zip`, `project.vcc.json` 등).
- **렌더 예산:** 총 픽셀 128,000,000 초과, 페이지 8192px 초과, 페이지당 인스턴스 500개 초과면 `RENDER_LIMIT`으로 거부한다. 렌더 호출은 120초 타임아웃을 건다.
- **제출 검증:** 진단에 `severity: 'error'`가 있거나 `TEXT_OVERFLOW`·`ASSET_DISPLAY_FAILURE`가 있으면 `VALIDATION_FAILED`/`RENDER_FAILED`로 차단한다.

### 3.2 `print` — 용지 정규화와 벡터/래스터 PDF

| 함수 | 계약 |
| --- | --- |
| `paperLayout(page, paper)` | `{ w, h, pt, x, y }`(PDF 포인트). `pt = min(w/page.width, h/page.height)`, 내용은 여백 안에 중앙 배치 |
| `normalize(pdfPage, page, layout, k)` | Chromium이 만든 페이지 크기·스케일을 용지에 맞게 다시 정하고, 링크 주석의 `Rect`·`QuadPoints`도 같이 이동 |
| `printVector(pdf, page, pageSpec, layout, report)` | CSS 2배(`k=min(2, ceiling)`)부터 시작해 `inspectPDF`로 실제 PDF 이미지 ppi를 측정하고, `sourcePpi ≥ 300`인데 `pdfPpi < 300`이면 최대 2회 인쇄로 해상도를 올린다. 한계에 걸리면 `PRINT_SCALE_LIMIT` |
| `printRaster(pdf, page, pageSpec, layout, report)` | CDP `Page.captureScreenshot`으로 300dpi(용지 한계 내) 래스터 PDF 생성. 한계에 걸리면 `RASTER_SCALE_LIMIT` |
| `freezeDevices(page, layout)` | 인쇄 직전 기기 화면을 물리 크기에 맞는 비트맵으로 고정 |

## 4. 인쇄 품질 검사 — `src/render/quality`

**입력:** 렌더된 페이지(DOM)와 용지 레이아웃, 또는 PDF 바이트.

**출력(`quality.json`):**

```json
{
  "version": 1,
  "targetPpi": 300,
  "paper": "a4-landscape",
  "pages": [
    {
      "pageId": "page-1",
      "paperMm": [297, 210],
      "fonts": [{ "requested": "Noto Sans KR", "weight": 400, "style": "normal", "actual": ["Noto Sans KR"], "fallback": false }],
      "images": [{ "sourcePpi": 328.8, "pdfPpi": 318.1, "kind": "device-screen", "slot": "screen" }],
      "issues": [{ "code": "LOW_SOURCE_PPI", "instanceId": "hero" }]
    }
  ]
}
```

**검사 항목:**

1. **서체 대체:** CDP `CSS.getPlatformFontsForNode`로 실제 사용한 글꼴을 얻어 요청한 첫 글꼴 패밀리와 비교한다. 다르면 `FONT_FALLBACK`, 측정 못 하면 `FONT_UNMEASURED`.
2. **이미지 해상도:** DOM의 원본 픽셀(`naturalWidth/Height`), 표시 박스, `object-fit`·`object-position`, 변환(원근/필터)을 반영해 `sourcePpi`를 계산한다. PDF는 `pdfjs-dist` 연산자 목록의 변환 행렬에서 `pdfPpi`를 계산한다. 300ppi 미만이면 `LOW_SOURCE_PPI`·`LOW_PDF_PPI`.
3. **대응:** DOM 이미지와 PDF 래스터는 겹침이 65% 이상이고 면적이 40% 이상인 것 중 가장 가까운 것을 짝지어 비교한다(`matchRaster`).
4. **진단 승계:** `TEXT_OVERFLOW`, `OUTSIDE_PAGE`, `CLIP_CANDIDATE`, `ASSET_DISPLAY_FAILURE`, `FONT_*` 같은 페이지 진단을 품질 보고서에 합친다.
5. **목표 해상도:** `target = 300` ppi. 품질 경고는 자동 차단이 아니라 `manifest.json`의 요약(`file`, `targetPpi`, `pages`, `issues`, `codes`)과 함께 판단 신호로 남긴다.

## 5. 프리셋 — `src/presets/`

**입력:** `DesignInput` — `preset`(`editorial`·`swiss`·`display`) 또는 부분 패치(`typography`, `roles`, `grid`, `imageFrame`).

**출력:** 검증된 `Design` 객체.

| 프리셋 | 열 수 | 여백 | 열 간격 | 기준선 | 제목 크기/굵기 | 제목 글꼴 스택 · 본문 글꼴 |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `editorial` | 6 | 64 | 24 | 8 | 46px / 750 | `Pretendard` · `Pretendard` |
| `swiss` | 12 | 56 | 16 | 8 | 56px / 800 | `Noto Sans KR` · `Noto Sans KR` |
| `display` | 4 | 72 | 28 | 10 | 68px / 400 | `'DM Serif Display', 'Pretendard'` · `Pretendard` |

- **역할 5종:** `heading`, `subheading`, `body`, `caption`, `label` — 각각 `font`, `fontSize`, `fontWeight`(1..1000), `lineHeight`(0.1..10), `letterSpacing`(-200..200), `fill`, `align`, `italic`을 가진다.
- **그리드 계약:** `applyDesign(project, pageId, input, {ids?, parts?, custom?, role?, area?})`. `parts`는 `typography`·`grid`·`imageFrame`만 허용. 잠긴 인스턴스는 건너뛴다. `columns(grid, width)`는 폭이 0 이하이면 오류.
- **프레임 계약:** `framePatch(frameStyle, instance)`은 `flat`·`browser`·`stack` 프레임과 `transform`·`clip`을 함께 만든다. 레거시 관점(`perspective-*`) 프레임은 열 때 정면(`flat`)으로 되돌린다(`frontFrame`).
- `resolveDesign(input, previous?, custom=[])`, `validDesign(design)`, `gridFrame(area, grid, width)`, `guessRole(native)`도 함께 이식한다.

## 제거 대상

아래 항목은 `ooMia/canvas-core-mcp`로 옮기지 않는다. 근거는 "개인 작업 공간·일회성 실험·이미 검증 산출물·로컬 PC 종속"이다.

| 범주 | 대상 | 제거 이유 |
| --- | --- | --- |
| 실험·데모 앱 | `apps/lab/canvas-v1–v5/`, `apps/agentic-slide/` | 과거 실험판. 통합판이 흡수한 기능만 코어로 남긴다 |
| 검증 산출물 | `apps/agentic-canvas/review/` 299개(PNG·WebP·캐시·목업), `data/` 출력 | 개인 로컬 검증 기록·대용량 산출물. 공개 저장소에는 수치와 계약만 남긴다 |
| 일회성 작업 스크립트 | `scripts/e01–e03`, `scripts/r2–r6`, `scripts/pf04`, `compare*.mjs`, `codex-check.mjs`, `mockup-review.mjs`, `print-review.mjs`, `review.mjs`, `session.mjs`, `local.mjs`, `placeholder.mjs`, `plan-source.mjs` | 특정 실험·검증 세션 전용 |
| 로컬 서버 전용 | `server/migrate.mjs`, `server/approve.mjs`, `server/devices.mjs` | 이관·해시 승인·기기 목록은 새 서비스의 계약이 아니다 |
| 로컬 락·비밀값 | `localhost`/`127.0.0.1` 전용 Host·Origin 락(`server/http.mjs`), 로컬 `data/mcp-token` 하드코딩 | 원격 MCP에서는 `CANVAS_ALLOWED_ORIGINS`·`CANVAS_MCP_TOKEN`으로 바꾼다 |
| 운영 종속성 | `systemd` 사용자 서비스 유닛, 개인 홈 디렉터리 절대경로, 비밀값 | Docker Compose·환경변수·볼륨으로 대체 |
| 편집기 UI·프런트 | `src/App.tsx`, `src/components/`, `src/inspector/`, `src/slide/` UI, Vite 셸, `index.html`, `slides.html`, `public/`, `artwork/`, `examples/` 시각 산출물 | MCP 도구로 대체. 브라우저 UI는 범위 밖 |
| 기기 목업(1차) | Three.js 모니터·휴대폰 목업(`deviceLayer`, `src/device/`) | 1차 추출은 문서·차트·이미지 조립에 집중한다. 필요하면 후속 모듈로 분리 |

**남기는 실측 기준선:** `ea880a95`의 `comparison.json`·`codex-check.json`·`live-check.json` 수치와 `CHECKS.md`의 해석 범위는 [README](README.md)의 벤치마크 표에 옮겨 적는다. 산출물 자체는 복사하지 않는다.
