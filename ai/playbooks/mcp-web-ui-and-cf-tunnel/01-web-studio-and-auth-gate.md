# 01. 웹 스튜디오 구조와 액세스 키 게이트

[진입점 README](README.md) · [다음: 02-cloudflare-free-named-tunnel.md →](02-cloudflare-free-named-tunnel.md)

**목표:** 원격 MCP 서버 두 개(`mcp-web-stack`, `canvas-core-mcp`)에 붙인 실사용자용 정적 SPA 웹 스튜디오의 구성과 공통 **액세스 키 게이트** 설계를 이해하고, 다른 MCP 서버에 같은 패턴을 재사용한다.

## 공통 패턴

두 스택 모두 같은 원칙을 따른다.

1. **정적 SPA를 기존 공개 진입점에 얹는다.** `mcp-web-stack`은 기존 `caddy`가 `web/dist`를 읽기 전용 마운트(`/srv/web:ro`)로 서빙해 컨테이너·프로세스를 늘리지 않는다(**추가 RAM 0MB**). `canvas-core-mcp`는 이미 있는 Node HTTP 서버가 `CANVAS_WEB_DIR`(`/app/web`)을 정적으로 서빙한다.
2. **인증 경계는 API에 그대로 둔다.** 정적 HTML·JS·CSS는 토큰 없이 받을 수 있지만, 실제 `/mcp`·`/cite/*`·`/crawl4ai/*`·`/output/*` 호출은 기존 Bearer 검증을 통과해야 한다.
3. **액세스 키는 브라우저 탭에만 둔다.** 사용자가 화면에서 입력한 키는 그 탭의 `sessionStorage`에만 저장하고 `Authorization: Bearer <키>` 헤더로 보낸다. 소스·빌드 산출물·저장소에 토큰을 하드코딩하지 않는다.
4. **빌드 산출물은 gitignore 대상이다.** `web/dist`는 CI나 로컬 빌드에서 만들고 저장소에는 커밋하지 않는다.

```text
브라우저 (같은 출처)
  ├─ GET / , /assets/*            → 정적 SPA (토큰 없음)
  └─ fetch('/mcp' | '/cite/mcp' | '/crawl4ai/md')
        Authorization: Bearer <sessionStorage의 키>
        └─ 401이면 키 재입력 화면
```

## 1) `oomia/mcp-web-stack` — 3탭 웹 스튜디오

`web/`는 Vite + React 19 + TypeScript SPA(한국어 UI)다. 2026-12-22 기준 `main`은 `8d211a2`까지이며, 관련 커밋은 `a166ba7`(SPA·Caddy 정적 서빙·배포 워크플로 초안)과 `8d211a2`(`caddy validate` entrypoint 수정)다.

| 탭 | 화면 | 호출 경로 |
| --- | --- | --- |
| 1. 검색 + 인용 검증 | 검색어·최대 결과 수(1–10) → 결과 카드(제목·URL·`verified` 배지·스니펫) + 복사 가능한 `## 출처` 마크다운 | `POST /cite/mcp` → `search_and_cite` |
| 2. 인용 검증기 | AI 답변/마크다운 + 선택적 리다이렉트 JSON → `verified`/`unsafe`/`unresolved`/`not_checked` 통계·항목별 배지·`## 출처` 원클릭 복사 | `POST /cite/mcp` → `verify_citations` |
| 3. 웹 페이지 추출 | URL → Markdown 미리보기·복사·`.md` 파일 다운로드 | `POST /crawl4ai/md` |

- **헤더 상태 배지**: `/health`(검색 게이트)와 `/cite/health`(인용 검증)를 주기적으로 ping해 온라인/오프라인을 표시한다.
- **파일 구조**: `web/src/App.tsx`(탭 전환·키 상태), `components/KeyGate.tsx`·`KeyForm.tsx`(액세스 키 게이트), `components/SearchTab.tsx`·`VerifyTab.tsx`·`CrawlTab.tsx`(탭 3개), `lib/api.ts`(키 저장·Bearer 헤더·401 `AuthError`), `hooks/useHealth.ts`.
- **로컬 빌드**:
  ```bash
  cd web
  npm ci
  npm run check   # tsc --noEmit
  npm run build   # → web/dist (index.html, assets/*, favicon.svg, robots.txt)
  ```
  `web/dist/`는 `.gitignore` 대상이다. `scripts/bootstrap.sh`는 `web/dist`가 없으면 빈 디렉터리만 만들므로 UI까지 보려면 빌드 산출물을 VM의 `~/mcp-web-stack/web/dist`에 넣는다.

### Caddy 정적 서빙

`docker-compose.yml`의 `caddy` 서비스에 마운트 하나를 추가했다.

```yaml
caddy:
  volumes:
    - ./caddy/Caddyfile:/etc/caddy/Caddyfile:ro
    - ./web/dist:/srv/web:ro
```

`caddy/Caddyfile`의 라우팅 순서는 **API 경로 우선, 정적 자산, SPA fallback**이다.

```caddy
handle_path /crawl4ai/* { ... }   # 기존 API 경로가 먼저 매칭된다

handle /assets/* {
    root * /srv/web
    header Cache-Control "public, max-age=31536000, immutable"
    file_server
}

handle {
    root * /srv/web
    header Cache-Control "no-cache"
    try_files {path} /index.html
    file_server
}
```

- `/assets/*`는 해시가 들어간 Vite 자산이라 `immutable` 장기 캐시, 없는 파일은 `index.html`이 아니라 `404`다.
- 그 외 경로는 `try_files {path} /index.html` SPA fallback이며 `index.html`은 `no-cache`다.
- 모든 응답에 `X-Content-Type-Options "nosniff"`, `Referrer-Policy "no-referrer"`, `X-Frame-Options "DENY"`를 붙인다.
- 기존 401 응답에는 `WWW-Authenticate` 헤더를 의도적으로 보내지 않는다(정적 Bearer만 받고 OAuth 2.1 디스커버리를 구현하지 않기 때문).

### CI 초안과 검증

- `workflows/deploy-web.yml` 초안: `test-citation-mcp`(64/64) → `build-web`(`tsc --noEmit` + `vite build`, `web/dist` 아티팩트) → `validate-config`(`docker compose --profile browser-tools config -q` + `caddy validate`) → `deploy-moduai`/`deploy-gcp`(SSH로 `git pull` + `bootstrap.sh`, `web/dist` tar 업로드, `caddy` 재생성, 라이브 스모크). 활성화 절차는 [03 모듈](03-ci-activation-checklist.md).
- 실측(2026-12-22): `citation-mcp` 회귀 64/64, Playwright UI 테스트 20/20, GCP 라이브 스모크 37/37 PASS, 브라우저 콘솔 오류 0건.

## 2) `oomia/canvas-core-mcp` — 3패널 Canvas Studio

`web/`는 Vite + React 19 + TypeScript SPA(한국어 UI)다. 2026-12-22 기준 `main`은 `584fc57`까지이며, 그 커밋에 Canvas Studio 웹 UI·`/output/*` 인증 다운로드·CI 초안과 GCP 컨테이너 Chromium/UI 검증 기록이 포함된다.

### 3패널 편집기와 검수·내보내기

| 영역 | 화면 | 호출 |
| --- | --- | --- |
| 왼쪽 레이어 트리 | 페이지·레이어 트리, 텍스트/도형/HTML/이미지 추가·삭제·잠금·순서 변경 | `canvas_apply` |
| 가운데 미리보기 | `canvas_apply` 인라인 PNG 미리보기, 페이지 전환 시 `canvas_export` PNG | `canvas_apply`, `canvas_export` |
| 오른쪽 Inspector | 선택 레이어의 `text`, `frame`, `fontSize`, `fields`, `clip`, 잠금 편집 → `baseRevision` 원자적 패치. `REVISION_CONFLICT`면 최신 상태를 다시 불러오도록 안내 | `canvas_apply` |
| 인쇄 품질 검수 패널 | 용지 선택(`canvas` / `a4-landscape` / `a4-portrait` / 사용자 지정 mm) → `canvas_validate`(render)로 실제 서체 대체 여부와 원본 이미지 ppi를 측정해 **300ppi 미달 경고·서체 대체 배지** 표시 | `canvas_validate` |
| 내보내기 패널 | PDF · PNG · 단독 HTML · `site.zip` · 복원 JSON(`project.canvas.json`) 5종 생성, `quality.json`·`manifest.json` 포함 | `canvas_export`, `GET /output/<exportId>/<file...>` |

- 문서 생성은 `editorial`/`swiss`/`display` 프리셋 원클릭 생성(`canvas_catalog` + `canvas_apply`)과 `.canvas.json` 업로드 복원을 지원한다.
- 컴포넌트 구성: `Landing.tsx`, `AccessGate.tsx`(액세스 키 게이트), `LayerTree.tsx`, `PreviewPane.tsx`, `Inspector.tsx`, `PrintCheckPanel.tsx`, `PaperPicker.tsx`, `ExportPanel.tsx`, `Toasts.tsx`.

### 서버 엔드포인트와 보안 경계

| 경로 | 인증 | 동작 |
| --- | --- | --- |
| `GET /health` | 없음 | `{"status":"ok","service":"canvas-core-mcp","maxConcurrency":N}` |
| `POST /mcp` | `Authorization: Bearer <CANVAS_MCP_TOKEN>` | Stateless Streamable HTTP MCP(JSON 응답). `GET /mcp`는 `405` |
| `GET /output/<exportId>/<file...>` | `Authorization: Bearer <CANVAS_MCP_TOKEN>` | `canvas_export` 결과 파일 다운로드. UUID 출력 폴더 밖 경로 이탈 차단 |
| `GET /` · `GET /assets/*` | 없음 | `CANVAS_WEB_DIR`가 있을 때 Canvas Studio SPA 정적 서빙(확장자 없는 경로는 `index.html` 폴백) |

- Bearer 비교는 고정 길이 SHA-256 다이제스트에 `timingSafeEqual`을 적용한다. `CANVAS_MCP_TOKEN`이 없으면 `/mcp`는 `503`으로 거부한다.
- `Origin` 헤더가 있으면 `CANVAS_ALLOWED_ORIGINS`에 있거나, `CANVAS_ALLOW_SAME_ORIGIN=true`(기본)로 동일 출처(`Origin` 호스트 == `Host` 헤더)일 때 통과한다. Canvas Studio가 같은 출처의 `/mcp`를 호출하므로 고정 호스트·임시 터널 어느 쪽에서도 UI가 동작한다. Origin 없는 서버 간 호출은 허용목록이 비어 있어도 통과한다.
- 렌더 페이지의 Chromium은 외부 네트워크가 차단되고, HTML 자산은 `sandbox=""` iframe + CSP `script-src 'none'`으로 실행된다.
- `POST /mcp` 무인증·잘못된 Bearer는 `401`, `/output/*` 무인증도 `401`이다. 스모크 스크립트는 `GET /mcp`(`405`)가 아니라 `POST /mcp`로 확인해야 한다.

### Docker 이미지와 네트워크

- `Dockerfile`은 멀티스테이지다. Playwright 이미지에서 `web/`를 Vite 빌드해 `/app/web`으로 복사하고, `mcr.microsoft.com/playwright:v1.61.1-noble` 런타임에 비루트 `pwuser`, `/data` 볼륨, `CANVAS_WEB_DIR=/app/web`을 설정한다.
- `docker-compose.yml`은 `mem_limit: 2g`, `shm_size: 1gb`, `init: true`, `CANVAS_MAX_CONCURRENCY=1`(Chromium 렌더 직렬화)로 두고, 호스트 포트 없이 외부 네트워크 `mcp-web-stack_mcp_net`(mcp-web-stack compose가 만든 브리지)에 참여한다. `CANVAS_DOCKER_NETWORK` 환경변수로 네트워크 이름을 덮어쓸 수 있다.
- `caddy/Caddyfile.snippet`은 기존 Caddy 사이트 블록에 `/canvas` prefix로 합치는 선택지다. 이 플레이북의 02 모듈처럼 `canvas.example.com → http://canvas-core-mcp:8090`으로 **별도 서브도메인 직접 매핑**하면 Caddyfile을 고치지 않아도 된다.
- 실측(2026-12-22): 컨테이너 내부 Chromium 포함 `npm test` **20/20 통과(스킵 0)**. 로컬 Chromium 없는 환경에서는 19 통과·1 스킵(`test/render.test.ts`). 실제 Playwright Chromium UI 스모크(프리셋 생성 → 편집 → 인쇄 300ppi 검수 → 5종 내보내기 → `.canvas.json` 다운로드) 콘솔 오류 0건. 컨테이너 유휴 메모리 약 500.1 MiB / 1.925 GiB.

### CI 초안

`workflows/deploy-canvas.yml` 초안은 `test`(`npm ci`·`tsc`·`node --test`·`web` 빌드) → `docker-smoke`(이미지 빌드, 컨테이너 내부 Chromium 렌더 스모크 + HTTP 스모크 `/health` 200·무인증 `POST /mcp` 401·Bearer `initialize` 200·도구 5개·`/` 200) → `deploy`(GCP VM에 소스 복사, `docker compose up -d --build`, `/health` 대기) 순서다. VM의 `.env`(`CANVAS_MCP_TOKEN`)는 CI가 덮어쓰지 않는다. 활성화 절차와 Secrets 이름은 [03 모듈](03-ci-activation-checklist.md)에 있다.

## 공통 액세스 키 게이트 설계

| 항목 | `mcp-web-stack web/` | `canvas-core-mcp web/` |
| --- | --- | --- |
| 키 저장 | `sessionStorage` (`mcp-web-stack.access-key`) | `sessionStorage` |
| 저장 범위 | 그 브라우저 탭만. 탭을 닫으면 삭제. `localStorage`·쿠키·URL·서버 저장소에 남기지 않는다 | 같음 |
| 전송 | 모든 API 요청에 `Authorization: Bearer <키>` | 모든 `/mcp` 호출과 `/output/*` 다운로드에 같은 헤더 |
| 401 처리 | `AuthError` → 키 재입력 모달 | `UnauthorizedError` → 재입력 안내 화면 |
| 하드코딩 | 소스·빌드 산출물·저장소에 토큰 0건 | 같음 |
| `sessionStorage` 차단 환경 | `sessionStorage`를 못 쓰면 페이지 메모리에만 유지 | 해당 없음 |

- 키 입력 화면은 통과 방법(탭을 닫으면 키가 지워지고 `Authorization: Bearer` 헤더로 전송되며 정적 파일에는 토큰이 없다)을 사용자에게 그대로 안내한다.
- 다운로드(`/output/*`)도 `fetch`로 받아 `Authorization` 헤더를 붙인 뒤 파일로 저장한다. 링크 URL에 토큰을 넣지 않는다.

## 다른 MCP 서버에 재사용하기

1. API 계약을 먼저 확인한다. 인증이 필요한 경로와 무인증 상태 경로를 나눈다.
2. 정적 빌드를 기존 진입점(`caddy`의 `/srv/web:ro` 또는 Node 서버의 `CANVAS_WEB_DIR` 같은 설정)에 연결한다. 자산은 해시 파일 `immutable`, `index.html`은 `no-cache`, 나머지는 SPA fallback으로 둔다.
3. 키 게이트를 복제한다. 키는 `sessionStorage`에만 저장하고 모든 요청에 `Authorization: Bearer`를 붙이며 `401`이면 재입력을 요구한다.
4. 다운로드 같은 부가 경로도 같은 Bearer로 보호하고 경로 이탈을 막는다.
5. 빌드 산출물을 gitignore에 넣고, CI에 타입 체크·빌드·실제 브라우저 스모크를 둔다.
6. 배포 후 `GET /` 200, `/assets/*` 200, 무인증 API 401을 실제 HTTPS로 확인한다([02](02-cloudflare-free-named-tunnel.md), [03](03-ci-activation-checklist.md)).

## 문제 해결

| 증상 | 점검 | 조치 |
| --- | --- | --- |
| 첫 화면에서 키를 묻지 않고 API만 401 | 게이트 컴포넌트가 렌더됐는지, `sessionStorage` 접근이 예외로 막혔는지 | 브라우저 콘솔 확인. 하드닝 모드면 페이지 메모리 유지로 동작하는지 확인 |
| `/assets/*` 404 | `web/dist`를 VM에 올렸는지, 자산 경로가 `/assets/*`인지 | `web/dist` 재빌드·업로드, `caddy` 재생성 |
| `/`는 200인데 빈 화면 | `index.html`은 있지만 자산이 없거나 JS 오류 | `ls web/dist/assets`, 브라우저 콘솔, `web` 빌드 로그 확인 |
| 업로드 `.canvas.json` 복원 실패 | `canvas_apply` 응답의 `REVISION_CONFLICT`·검증 오류인지 | 최신 리비전을 다시 읽고 오류 메시지에 표시된 항목 수정 |
| 내보내기 후 다운로드 401 | 키가 비었거나 `/output/*`에 토큰을 안 붙였다 | 재입력 후 다시 내보내기. 링크가 아니라 `Authorization` 헤더로 요청하는지 확인 |
| canvas `/mcp`가 405 | `GET /mcp`로 호출했다 | `POST /mcp`로 호출. 무인증 `POST`는 401이 정상 |
| 같은 출처가 아닌 곳에서 canvas API 403 | `Origin` 헤더가 허용목록에 없다 | `CANVAS_ALLOWED_ORIGINS`에 출처를 추가하거나 같은 출처에서 호출 |

## 확인 안 함

- 두 웹 스튜디오의 모든 화면을 여러 브라우저·모바일에서 수동 점검한 것은 아니다. 실측은 Playwright Chromium 스모크와 라이브 HTTPS 스모크 기준이다.
- `caddy/Caddyfile.snippet`(canvas의 `/canvas` prefix 합치기)은 `caddy validate` 통과만 확인했고 VM의 Caddyfile에는 적용하지 않았다. 이 플레이북의 기준 구성은 `canvas.example.com` 직접 라우팅이다.

## 관련 문서

- [진입점 README](README.md)
- [02-cloudflare-free-named-tunnel.md](02-cloudflare-free-named-tunnel.md)
- [03-ci-activation-checklist.md](03-ci-activation-checklist.md)
- [`../mcp-web-stack/04-tunnel-auth.md`](../mcp-web-stack/04-tunnel-auth.md) — Quick Tunnel·Caddy Bearer 기본 구조
- [`../mcp-web-stack/07-verify.md`](../mcp-web-stack/07-verify.md) — 외부 HTTPS 검증 절차
