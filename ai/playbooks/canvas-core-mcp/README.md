# canvas-core-mcp 추출·원격 MCP 전환 플레이북

`ooMia/FDE-ready`의 `apps/agentic-canvas`에서 구현 난도가 높은 **핵심 코어 5개만 추출해 3계층(`core`·`render`·`transport`)으로 재설계**하고, 원격 Streamable HTTP MCP(`/canvas/mcp`)로 배포하는 결정과 절차를 정리한 플레이북이다. 같은 에이전틱 파이프라인에 합류한 1단계 `citation-mcp` 인용 검증 코어의 환류 기록과 `skills/portfolio-design` 범용화 스킬을 함께 싣는다. 2026-12-22(KST) 기준 설계·실측 자료를 바탕으로 한다.

> 이 문서에는 실제 접속 값(호스트·계정·토큰·키·터널 URL)을 적지 않는다. 값은 **변수명으로만** 안내하고, 실제 값은 GitHub Actions Secrets/Variables · GCP Secret Manager · 로컬 vault · VM의 `.env`(chmod 600, gitignore)에만 둔다.

## 역할 경계 — excalidraw-mcp와 겹치지 않게

그림 도구는 겹치는 기능을 남기지 않고 역할을 나눈다.

| 하려는 일 | 도구 |
| --- | --- |
| 일반 화이트보드·스트리밍 스케치·대화형 전체 화면 편집 | `excalidraw-mcp`([excalidraw/excalidraw-mcp](https://github.com/excalidraw/excalidraw-mcp), 원격 `https://mcp.excalidraw.com` 또는 셀프호스트) |
| 정밀 조판·용지별(A4/PDF) 출력·`canvas_validate` 인쇄 품질 검사(300ppi·서체)·서명 내보내기 | `canvas-core-mcp`(이 플레이북) |
| 자유 캔버스 도식(`board`)을 규격 슬라이드로 투영 | `canvas-core-mcp` Excalidraw 통합([아래 절](#excalidraw-board-to-slides)) |

### Read-Only 운영·Admin 도식

게이트웨이·인프라·오케스트레이션 상태처럼 관리에 쓰는 도식은 **읽기 전용**으로 둔다.

- `.excalidraw` JSON 을 Git 정본으로 두고, 정적 `Excalidraw` 뷰어(`viewModeEnabled: true`)로 서빙한다.
- 웹 서버·DB·백엔드는 0개, 추가 비용 `$0`. 편집은 JSON 을 고쳐 커밋한다.
- `viewModeEnabled` 는 [Excalidraw 공식 Props 문서](https://github.com/excalidraw/excalidraw/blob/master/dev-docs/docs/%40excalidraw/excalidraw/api/props/props.mdx)에서 확인했다(2026-12-26): 호스트가 뷰 모드를 제어하며 사용자가 앱 안에서 토글할 수 없다.

<a id="excalidraw-board-to-slides"></a>
## Excalidraw 통합 경계 — `board` SSOT → `Frame` 슬라이드 단방향 투영 (2026-12-27 확정)

`ooMia/canvas-core-mcp`에 Excalidraw 통합이 머지됐다 — PR #8(정적 브리지·포트폴리오 4사례), PR #9(확장 요소·MCP 왕복·Studio 미리보기). 그 위에서 자유 캔버스와 규격 페이지의 관계를 아래 1안(단방향 투영)으로 확정했다.

- **SSOT는 자유 캔버스 하나뿐이다:** 한 프로젝트 안에 **무한 자유 캔버스(Excalidraw `board`)**를 편집 원본으로 두고, 규격화된 HTML 레이어·페이지(슬라이드/A4)는 그 보드에서 투영해 내는 결과다. 슬라이드 안에서 도식을 고쳐 원본으로 되돌리는 **양방향 동기화는 하지 않는다**(편집 원본 1곳).
- **`Frame` 1개 = 슬라이드 1장:** Excalidraw `Frame`을 규격 페이지 1장으로 매핑하고, 재투영은 결정적 단방향 투영이다(같은 보드 → 같은 슬라이드). 프레임이 0개인 보드는 크래시 대신 전체 장면을 단일 기본 슬라이드로 투영하거나 안내 경고를 반환한다.
- **수동·고아 페이지 보존:** 재투영 시 `live` Frame 슬라이드만 정렬하고, 손으로 만든 페이지와 원본 Frame이 사라진 고아 페이지(`ORPHAN_FRAME_PAGE`)는 위치·레이어를 그대로 유지하며 경고로만 남긴다(데이터 유실 방지).
- **공유 자산 Copy-on-Write:** 수동 레이어·목업이 참조 중인 이미지 스냅샷은 덮어쓰지 않고 자동 포크(Copy-on-Write)해 보존한다.
- **무거운 편집기는 지연 로딩:** 공식 편집기(`@excalidraw/excalidraw` 기반 `BoardEditor` 약 1,082 kB)와 로컬 WOFF2 폰트 234개(약 13.11 MB)는 **보드 탭에 진입할 때만** 로드한다(`React.lazy`). 초기 번들 증가는 +6.65 kB(+2.62 kB gzip).
- **안전성·비용:** 슬라이드 100쪽 상한, 긴 `frameId`는 SHA 해시로 매핑, 미지원 요소·회전 Frame은 거부, 외부 요청 0건, 추가 비용 `$0`.
- **상태(2026-12-28 기준):** PR #8·#9에 이어 PR #10([`0b4ee29`](https://github.com/ooMia/canvas-core-mcp/commit/0b4ee29da3dee13a81a1586ed56bdf4a307e438e), 2026-12-27 05:03 KST)이 `Frame` 투영과 오프라인 Studio 편집기를 머지했다. Git 아카이브 `archive/`는 PR #29·#30으로 들어왔다([아래 절](#curated-archive)).

<a id="curated-archive"></a>
## 큐레이션 아카이브 `archive/` — 검증 자산의 SQLite↔Git 승격 (2026-12-28 머지)

`canvas.sqlite`와 `output/runs/`의 초안·실행 기록은 로컬에 두고, 작업자가 검토해 고른 자산만 `archive/`로 승격해 PR 병합으로 다른 체크아웃과 공유한다. Git LFS·유료 서비스 없이 `$0`이다.

- **PR #29**([`24d1c2c`](https://github.com/ooMia/canvas-core-mcp/commit/24d1c2c382dd0d8e85c5021485f92c4e00d7eea4), 24파일 `+2,589/−3`): 3계층 `archive/{components,compositions,works}/` + 내용 주소 `blobs/<sha256[0:2]>/`, SQLite 없이 동작하는 `archive:promote`·`verify`·`list`·`export` CLI. 초기 3항목(`deck-tokens@1.0.0`·`blueprint-case@1.0.0`·`w11-v3@1.0.0`, 10파일 55,030 B).
- **PR #30**([`e9df388`](https://github.com/ooMia/canvas-core-mcp/commit/e9df388a7680756f50f1bc115321151d9db75bed), 57파일 `+3,292`): Swiss Archival 컴포넌트 12종 + 조합 4종을 `@1.0.0`으로 승격 → [`archive/index.json`](https://github.com/ooMia/canvas-core-mcp/blob/e9df388a7680756f50f1bc115321151d9db75bed/archive/index.json) **19항목**, `npm run archive:verify` 결과 `PASS 19 items, 39 blobs, 132720 bytes`.
- **불변식:** `src/render/document.ts`는 PR #29·#30에서도 변경 0건이다 — blob 해시가 `dd56106058cc2cb44345d7952bfb1db433b9f28b`(`a3922e50ece3bd1dd8d6ebc804b207ff3b056061` → `e9df388a7680756f50f1bc115321151d9db75bed`)으로 동일하다.
- **`archive:promote` 주의:** 기본값은 `--dry-run`이고 `--write`에서만 파일을 쓴다. 같은 `id@version`은 변경 불가, 같은 바이트는 SHA-256으로 한 번만 저장하며 `index.json`은 마지막에 원자적으로 교체한다. 파일당 5 MiB 경고·25 MiB 거부, `archive/` 합계 250 MiB 경고. 무거운 음원·영상은 `blobs/` 대신 `externalRef`(HTTPS URL·SHA-256·라이선스·`aiGenerated`)로만 기록한다.
- **`archive:verify`:** 실제 파일에서 인덱스를 재구성해 스키마·해시·용량·위생(`hygieneChecked`여도 토큰·개인 경로·사설 IP 재검사)·계층 의존성을 검증하고, 고아 파일·끊긴 참조·변조를 실패시킨다. 상세 절차는 [`docs/curated-archive.md`](https://github.com/ooMia/canvas-core-mcp/blob/e9df388a7680756f50f1bc115321151d9db75bed/docs/curated-archive.md)에 있다.

## 한눈에 보기 — 에이전틱 파이프라인

```mermaid
flowchart LR
    subgraph S1["1단계 · mcp-web-stack (Caddy Bearer 경계)"]
        A["/mcp<br/>search · crawl · crawl_site"] --> B["/crawl4ai/md<br/>본문 Markdown"]
        C["/cite/mcp<br/>verify_citations · search_and_cite"]
        B --> C
    end
    subgraph S2["2단계 · fde-experience-sync"]
        D["문서 엮기<br/>경험·Q&A 정리"] --> D2["충돌 검사<br/>낙관적 해시 · 멱등 게시"]
    end
    subgraph S3["3단계 · canvas-core-mcp (/canvas/mcp)"]
        E["canvas_catalog · canvas_read"] --> F["canvas_apply<br/>조립 + PNG 자가검수"]
        F --> G["canvas_validate<br/>quality.json (300ppi · 서체)"]
        G --> H["canvas_export<br/>PDF · HTML · ZIP · 복원 JSON"]
    end
    A --> D
    C --> D
    D2 --> E
```

```text
mcp-web-stack          fde-experience-sync          canvas-core-mcp (/canvas/mcp)
  /mcp 검색        ─┐
  /crawl4ai/md 크롤링 ─┼─► 문서 엮기 ─► 충돌 검사 ─► 조립(canvas_apply)
  /cite/mcp 인용 검증 ─┘                               └─► PNG 자가검수
                                                        └─► quality.json (300ppi · 서체)
                                                        └─► PDF · HTML · ZIP · 복원 JSON
```

- **1단계 `mcp-web-stack`**: SearXNG 검색(`/mcp`) · Crawl4AI 본문 크롤링(`/crawl4ai/md`) · 인용 검증(`/cite/mcp`)을 Caddy Bearer 인증 경계 하나 뒤에 둔다. `citation-mcp` 환류 기록은 [03-citation-mcp-reflux.md](03-citation-mcp-reflux.md), 스택 배포는 [mcp-web-stack 플레이북](../mcp-web-stack/README.md)을 따른다.
- **2단계 `fde-experience-sync`**: 검색·인용·대화 기록을 경험·Q&A 문서로 엮고, 게시 계획의 낙관적 해시 충돌 검사와 멱등 게시로 이어지는 단계다. 같은 역할을 기술하는 [`fde-experience-sync` 플레이북](../fde-experience-sync/README.md)을 따른다.
- **3단계 `canvas-core-mcp`**: 조립 → PNG 미리보기 자가검수 → `quality.json` 인쇄 품질 검사 → PDF/HTML/ZIP 출력까지를 원격 MCP 도구 5개(`canvas_catalog`, `canvas_read`, `canvas_apply`, `canvas_validate`, `canvas_export`)로 노출한다.

## ADR: `ooMia/FDE-ready` `apps/agentic-canvas` → `canvas-core-mcp`

핵심 코어 5개의 처리와 3계층 재설계 위치는 아래와 같다. 원본 줄 수는 `0f197e0` 기준이다.

| # | 원본 요소 | 처리 | 재설계 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 1 | 도메인·투영: `src/model.ts`(134줄) · `src/composition.ts`(83줄) · `src/geometry.ts`(31줄) | **유지·재설계** | `src/core/` — 브라우저 의존 0% | 스키마 검증, 순환 참조·최대 중첩 6단계·레이어 2000개 상한, `Viewport → Fit/Crop → Aperture` 투영은 순수 계산이라 재구현이 쉬운 부분이 아니다 |
| 2 | 원자적 편집·버전 저장: `server/edit.mjs`(420줄) · `server/store.mjs`(122줄) | **유지·재설계** | `src/core/` | `baseRevision` 낙관적 동시성 제어, `operations[]` 배치 패치의 전체 롤백, SQLite + 내용 주소 `objects/` 버전 저장이 동시 수정 사고를 막는 핵심이다 |
| 3 | 렌더·출력: `server/output.mjs`(246줄) · `server/print.mjs`(111줄) | **유지·재설계** | `src/render/` — Playwright Chromium | inline PNG 미리보기와 용지별(`canvas`·`a4-landscape`·`a4-portrait`·`{widthMm,heightMm}`) PDF/PNG/HTML/ZIP/복원 JSON 계약, 원자적 출력(부분 디렉터리 → rename)이 출력 신뢰성의 핵심이다 |
| 4 | 인쇄 품질 검사: `server/quality.mjs`(206줄) | **유지·재설계** | `src/render/` (`quality.json`) | CDP 폰트·이미지 측정과 `pdfjs-dist` 연산자 목록 기반 `sourcePpi` vs `pdfPpi` 비교(300ppi 목표, 서체 대체 여부)는 자동 검사로 대체하기 어렵다 |
| 5 | 프리셋: `src/design.ts`(160줄) | **유지·재설계** | `src/presets/` (`editorial`·`swiss`·`display`) | 역할(`heading`·`subheading`·`body`·`caption`·`label`) 타이포·그리드·이미지 프레임 기본값을 같은 계약으로 재사용한다 |
| — | 스킬 `skills/portfolio-design/` | **환류·일반화** | [`skills/portfolio-design/`](skills/portfolio-design/SKILL.md) | 경험·근거 중심 포트폴리오 구성·평가 절차는 canvas 제작과 짝을 이루므로 개인 경로·`AGENTS.md` 하드코딩만 정리해 동봉한다 |
| — | 실험판·UI·일회성 산출물(아래 제거 목록) | **제거** | — | 개인 작업 공간·특정 PC·일회성 실험에 종속된다 |

자세한 입출력 계약과 제거 목록은 [01-core-extraction.md](01-core-extraction.md), 3계층 구조와 배포 스니펫은 [02-remote-mcp-deploy.md](02-remote-mcp-deploy.md)에 있다.

### 제거 대상 요약

- 실험·데모 앱: `apps/lab/canvas-v1–v5/`, `apps/agentic-slide/`
- 검증 산출물: `apps/agentic-canvas/review/` 299개(PNG·WebP·캐시·목업), `data/` 출력
- 일회성 스크립트: `scripts/e01–e03`·`r2–r6`·`pf04` 및 `compare*.mjs`·`codex-check.mjs`·`mockup-review.mjs`·`print-review.mjs` 등
- 로컬 전용 서버 코드: `server/migrate.mjs`, `server/approve.mjs`, `server/devices.mjs`
- 로컬 락·비밀값·운영 종속성: `localhost`/`127.0.0.1` 전용 Host·Origin 락, 로컬 `data/mcp-token` 하드코딩, `systemd` 사용자 서비스, 개인 홈 디렉터리 절대경로, 비밀값
- 브라우저 편집기 UI(`src/App.tsx`, `src/components/`, `src/inspector/`, Vite 셸, `index.html`·`slides.html`), 기기 목업(Three.js 모니터·휴대폰)

전체 목록과 각 항목을 버린 이유는 [01-core-extraction.md](01-core-extraction.md)에 적는다.

## 실측 벤치마크 (`ooMia/FDE-ready` `ea880a95`, `comparison.json`)

동일한 차트(688×464 HTML)를 구성하고 CSS를 한 번 바꾼 뒤, 각각 수정 전후 PNG 2장과 최종 HTML을 출력하는 작업을 기존 CLI와 MCP로 비교한 마지막 실행 1건의 관측값이다. 두 경로의 같은 단계 PNG SHA-256은 일치했고, 수정 전후 해시는 달랐다.

| 경로 | 명령 또는 도구 호출 | 호출 수 | 입력 바이트 | 응답 바이트 | 경과 시간 |
| --- | --- | ---: | ---: | ---: | ---: |
| 통합판에 이관한 v5 CLI (`vcc`) | `register` → `render` → `inspect` → `render` → `export` (파일 6회 쓰기) | 5단계 | 3,285 | 3,435 | **3,912 ms** |
| **로컬 MCP** | `apply` → `apply` → `export` (PNG 미리보기 포함) | **3단계** | **2,351** | 49,724 | **1,182 ms** |

- 3,912 / 1,182 = **약 3.3배 빠름**. MCP 응답 49,724B에는 PNG 미리보기 2건(`24494B`, `24482B`)이 포함된다. 파일만 필요하면 `inline:false`를 쓴다.
- 단계별 실측(CLI): `register` 314ms · `render` 1,203ms · `inspect` 302ms · `render` 1,271ms · `export` 821ms.
- 단계별 실측(MCP): `apply` 551ms · `apply` 463ms · `export` 168ms.
- `codex app-server` 실호출(`codex-check.json`, `--verify` 포함): `apply` v1 **799ms** → `apply` v2 패치 **565ms** → `export` **694ms**.
- 재시작 후 확인(`live-check.json`): `read` **35ms** · `preview`(38,260B PNG 응답) **989ms**, 2판 출력 파일 6개 해시 일치.

**해석 범위 — 이 수치로 일반화하지 않는다.** 마지막 실행 한 건의 관측값이며, 항상 실행 중인 서버의 초기 구동과 연결 시간, 명령을 만드는 시간, 모델 추론, 네트워크 프레임 비용은 제외했다. 원본 검증 환경은 2026-12-16 로컬 작업 공간(Node 24.22.3, Playwright 1.61.1, Chromium 149.0.7827.55)이다. 이 표로 일반적인 속도 향상이나 모델의 자율 제작 품질을 판단할 수 없다.

## 원격 MCP 전환 전략

로컬 전용으로 막혀 있던 지점을 아래처럼 연다. 상세 스니펫·운영 체크리스트는 [02-remote-mcp-deploy.md](02-remote-mcp-deploy.md)에 있다.

| 원본의 로컬 락 | 원격 전환 방식 |
| --- | --- |
| `server/http.mjs`의 `localhost`/`127.0.0.1` Host·Origin 전용 제한 | **`CANVAS_ALLOWED_ORIGINS` 설정형**: 콤마 구분 허용 목록. 비어 있으면 브라우저가 아닌 서버 간 호출(Origin 헤더 없음)을 허용하고, Origin이 있을 때만 목록과 대조한다. Quick Tunnel처럼 호스트명이 바뀌는 환경을 위해 Host 헤더를 하드코딩하지 않는다 |
| 자체 `data/mcp-token` 파일 | **`CANVAS_MCP_TOKEN` Bearer + `timingSafeEqual`**: Caddy 공개 경계(`MCP_BEARER_TOKEN`)와 앱 내부 검증을 이중으로 둔다. 토큰 미설정 시 안전하게 거부한다(개발용 우회 플래그도 명시적으로만) |
| Playwright Chromium을 단일 사용자 PC에서 1개만 실행 | **`CANVAS_MAX_CONCURRENCY=1` 세마포어**(기본값 1): 미리보기·검증·출력 작업을 직렬화한다. GCP 4GB swap VM에서 OOM 방지 |
| `systemd` 사용자 서비스·로컬 `data/` | **Docker Compose + `mcp_net` 내부 네트워크 + `canvas_data` 볼륨**, Caddy 뒤 `/canvas/*` 경로, `GET /health` 200 |
| `server/migrate.mjs`·`approve.mjs`·`devices.mjs` | **이관·승인·기기 목업은 이번 추출 범위 밖**. 상태는 SQLite 스키마만 새로 시작한다 |

## 변수명 표 (값은 여기에 적지 않는다)

| 변수 | 쓰는 곳 | 의미 |
| --- | --- | --- |
| `CANVAS_MCP_TOKEN` | 컨테이너 `.env`·로컬 vault | `POST /mcp` Bearer 검증용 토큰(`timingSafeEqual` 비교) |
| `MCP_BEARER_TOKEN` | Caddy·mcp-web-stack `.env` | 공개 진입점 Caddy가 `/canvas/*`에 요구하는 외부 Bearer 토큰(스택의 기존 토큰과 같은 값으로 둔다) |
| `CANVAS_ALLOWED_ORIGINS` | 컨테이너 `.env` | 브라우저 Origin 허용 목록(콤마 구분). 비어 있으면 비브라우저 호출만 허용 |
| `CANVAS_MAX_CONCURRENCY` | 컨테이너 `.env` | Chromium 렌더 동시성 상한. **기본 1** |
| `CANVAS_HOME` | 컨테이너·로컬 실행 | 프로젝트·버전·출력 저장 루트. 컨테이너에서는 `/data`(볼륨 `canvas_data`) |
| `PORT` | 컨테이너 | 리스닝 포트(기본 `8095`) |
| `SEARXNG_URL` | citation-mcp 컨테이너 | 내부 SearXNG JSON API 주소(예: `http://searxng:8080`) |
| `MCP_BASE_URL` | 외부 검증 스크립트 | 현재 파이프라인의 공개 HTTPS 기준 주소(Quick Tunnel 임시 호스트명은 재시작마다 바뀐다) |

**비밀값을 두는 곳**: GitHub Actions Secrets/Variables · GCP Secret Manager · 로컬 vault · VM의 `.env`(chmod 600, gitignore)에만 둔다. 저장소와 문서에는 변수명만 적는다.

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점(이 문서): 파이프라인 흐름도, ADR 표, 벤치마크 표, 원격 MCP 전환 전략, 변수명 |
| [01-core-extraction.md](01-core-extraction.md) | 핵심 코어 5개의 입출력 계약과 제거 대상·버린 이유 |
| [02-remote-mcp-deploy.md](02-remote-mcp-deploy.md) | `core`/`render`/`transport` 3계층 구조, Docker/Compose/Caddy 스니펫, 보안·공개 경계, OOM 방지 운영 체크리스트 |
| [03-citation-mcp-reflux.md](03-citation-mcp-reflux.md) | 1단계 `citation-mcp` 환류 기록: 커밋·테스트 64/64·GCP 6/6 healthy·라이브 호출 검증 |
| [`skills/portfolio-design/SKILL.md`](skills/portfolio-design/SKILL.md) | 근거 중심 포트폴리오 구성·평가 스킬(범용화) |
| [`skills/portfolio-design/references/source-map.md`](skills/portfolio-design/references/source-map.md) | 기준 문서·디자인 자산·외부 참조·도구 선택 |
| [`skills/portfolio-design/references/visual-composition.md`](skills/portfolio-design/references/visual-composition.md) | 콘텐츠와 독서 순서, 의미와 시각 표현의 정합성, 타이포·색·공간, 연속 열람 |
| [`skills/portfolio-design/references/design-review.md`](skills/portfolio-design/references/design-review.md) | Guided Design Review, 실험·외부 사례 연구, 제작·출력 검증 |
| [`skills/portfolio-design/references/acceptance-criteria.md`](skills/portfolio-design/references/acceptance-criteria.md) | 내보내기 전 합격 판정 기준과 통과 조건, 엇갈리는 조언의 전제 비교 |
| [`skills/portfolio-design/agents/openai.yaml`](skills/portfolio-design/agents/openai.yaml) | 스킬 표시 메타데이터 |
| [`.gitignore`](.gitignore) | 로컬 실행 산출물(`data/`, `output/`, `node_modules/`, `.env`) 제외 |

## 빠른 확인 순서

```bash
# 1) 이 플레이북 문서의 상대링크·민감정보 확인 (저장소 루트에서)
python3 - <<'PY'
import pathlib, re
root = pathlib.Path("ai/playbooks/canvas-core-mcp")
for md in root.rglob("*.md"):
    text = md.read_text(encoding="utf-8")
    for label, target in re.findall(r'\[([^\]]+)\]\(([^)]+)\)', text):
        if target.startswith(("http://", "https://", "#")):
            continue
        if not (md.parent / target.split("#")[0]).resolve().exists():
            print("BROKEN", md, target)
print("link check done")
PY

# 2) 저장소 공통 검사
bash ai/scripts/check-allowed-paths.sh origin/main
bash ai/tests/run.sh
```

## 실패/복구 체크리스트

| 증상 | 점검 | 복구 |
| --- | --- | --- |
| `/canvas/mcp`가 401 | Caddy의 `MCP_BEARER_TOKEN`과 앱의 `CANVAS_MCP_TOKEN`이 같은지, 요청에 `Authorization: Bearer` 헤더가 있는지 | `.env`의 두 토큰을 맞추고 컨테이너를 재생성한다. 401에 `WWW-Authenticate`는 보내지 않으므로 하네스 OAuth 자동 감지를 끈다 |
| 브라우저 클라이언트에서만 403 | `CANVAS_ALLOWED_ORIGINS`가 비어 있거나 Origin이 목록 밖인지 | 서버 간 호출은 Origin을 보내지 않는다. 브라우저 클라이언트는 Origin을 허용 목록에 추가한다 |
| 렌더가 `OOMKilled` | `docker inspect` · `free -h` · `swapon --show` | `CANVAS_MAX_CONCURRENCY=1` 확인, [mcp-web-stack 01-swap](../mcp-web-stack/01-swap.md)의 4GB swap 확인, 다른 컨테이너 내리기, 동시 호출 줄이기 |
| 첫 요청이 120초 넘게 걸려 타임아웃 | 동시 호출 적체, 이미지·페이지 크기 | 세마포어 대기열 확인, `RENDER_LIMIT`(페이지 ≤8192px·128M 픽셀·인스턴스 ≤500)에 걸리는 입력을 나눈다 |
| 출력 파일이 반쯤 남음 | `CANVAS_HOME/output/.partial-*` 존재 여부 | 출력은 `.partial-<id>`에 쓰고 완료 후 rename한다. 남은 `.partial-*`는 실패한 실행이므로 지워도 된다 |
| `quality.json`에 `LOW_SOURCE_PPI`·`FONT_FALLBACK` | 이미지 원본 픽셀·배치 크기, 요청 서체와 실제 사용 서체 | 원본 해상도를 올리거나 배치를 줄이고, 서체를 프로젝트 `fonts`에 포함한다. 300ppi 미만 경고는 출력 차단이 아니라 품질 신호다 |

## 관련 자료

- 원본 참고 사본: `ooMia/FDE-ready` `apps/agentic-canvas/` (`README.md`, `CONTRACT.md`, `CHECKS.md`, `VERIFICATION.md`)
- 벤치마크 원본: `ooMia/FDE-ready` 커밋 `ea880a95`의 `apps/agentic-canvas/review/comparison.json` · `codex-check.json` · `live-check.json`
- [mcp-web-stack 플레이북](../mcp-web-stack/README.md) — Caddy Bearer 경계·Quick Tunnel·4GB swap·VM 운영
- [OpenRouter 리뷰어 플레이북](../openrouter-reviewer/README.md) — 같은 `ai/playbooks/` 형식의 참고 사례
- [Cloudflare Quick Tunnels 한계](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
- [Playwright Docker 이미지](https://playwright.dev/docs/docker)
- [MCP Streamable HTTP 전송](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)
- [pdf.js (`pdfjs-dist`)](https://mozilla.github.io/pdf.js/)
