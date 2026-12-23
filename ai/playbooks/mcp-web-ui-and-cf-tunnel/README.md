# MCP 실사용자 웹 스튜디오·Cloudflare 무료 Named Tunnel 플레이북

`oomia/mcp-web-stack`과 `oomia/canvas-core-mcp`의 원격 MCP 서버를 **실사용자가 브라우저에서 쓰는 정적 SPA 웹 스튜디오**로 감싸고, **Cloudflare Free Named Tunnel($0/월)**로 고정 HTTPS 호스트명에 연결하는 과정을 재사용 가능한 절차로 정리한 플레이북이다. 2026-12-22(KST)에 실제로 구성·검증한 결과를 기준으로 한다.

> 이 문서와 모듈에는 실제 접속 값(호스트·IP·계정 이메일·토큰·터널 ID·터널 토큰·실제 서브도메인)을 적지 않는다. 값은 변수명과 일반 예시(`mcp.example.com`, `canvas.example.com`)로만 안내하고, 실제 값은 GitHub Actions Secrets/Variables · 로컬 vault · VM의 `.env`(chmod 600, gitignore)에만 둔다.

## 대상 2개 스택

| 스택 | 웹 스튜디오 | 정적 서빙 | 인증 경계 | 2026-12-22 기준 주 커밋 |
| --- | --- | --- | --- | --- |
| `oomia/mcp-web-stack` | 3탭 한국어 SPA(검색+인용 검증 / 인용 검증기 / Crawl4AI Markdown 추출) | 기존 `caddy`가 `./web/dist`를 `/srv/web:ro`으로 서빙(추가 RAM 0MB) | `caddy:8080`의 `Authorization: Bearer $MCP_BEARER_TOKEN` | `a166ba7`, `8d211a2` |
| `oomia/canvas-core-mcp` | 3패널 Canvas Studio(레이어 트리 / 미리보기 / Inspector + 인쇄 300ppi 검수 + 5종 내보내기) | 같은 컨테이너가 `CANVAS_WEB_DIR`(`/app/web`)로 서빙 | 컨테이너의 `POST /mcp`·`GET /output/*` Bearer(`CANVAS_MCP_TOKEN`) | `584fc57` |

두 스택 모두 소스·빌드 산출물(`web/dist`)에는 토큰이 없다. 브라우저 화면에서 입력한 액세스 키는 그 탭의 `sessionStorage`에만 저장되고 `Authorization: Bearer <키>` 헤더로 전송된다([01 모듈](01-web-studio-and-auth-gate.md)).

## 한눈에 보기

```mermaid
flowchart TD
    U["브라우저 (실사용자) · MCP 클라이언트"] -->|"https://mcp.example.com"| CF["Cloudflare 엣지<br/>Free Named Tunnel"]
    U -->|"https://canvas.example.com"| CF
    CF --> T["cloudflared-named 컨테이너<br/>network: mcp-web-stack_mcp_net<br/>memory 128m"]
    T -->|"http://caddy:8080"| C["caddy :8080<br/>Bearer 검증 + 정적 SPA"]
    T -->|"http://canvas-core-mcp:8090"| N["canvas-core-mcp :8090<br/>Bearer 검증 + SPA + /output/*"]
    C --> S["searxncrawl :9555 (/mcp)"]
    C --> M["citation-mcp :8090 (/cite/mcp)"]
    C --> W["crawl4ai :11235 (/crawl4ai/*)"]
    C --> D["/srv/web <- ./web/dist:ro"]
```

```text
인터넷
  ├─ https://mcp.example.com ─────┐
  └─ https://canvas.example.com ──┤  Cloudflare Free Named Tunnel (고정 호스트명)
                                   ▼
                       cloudflared-named (outbound 443/TCP 또는 7844/UDP)
                         ├─ mcp.example.com    → http://caddy:8080
                         └─ canvas.example.com → http://canvas-core-mcp:8090
                                   │ (docker network mcp-web-stack_mcp_net)
              caddy:8080 ──────────┼─────────── canvas-core-mcp:8090
                ├─ /health 200     │             ├─ /health 200
                ├─ /mcp* 401/200   │             ├─ POST /mcp 401/200
                ├─ /cite/* 401/200 │             ├─ GET /output/* 401/200
                ├─ /crawl4ai/*     │             ├─ / , /assets/* (Canvas Studio)
                └─ / , /assets/*   │             └─ (같은 네트워크의 다른 컨테이너)
```

## 단위 모듈

| # | 문서 | 하는 일 |
| --- | --- | --- |
| — | [`README.md`](README.md) | 진입점(이 문서): 대상 스택, 아키텍처, 변수명 표, 재사용 절차, 실측 기준선, 실패/복구 체크리스트 |
| 1 | [`01-web-studio-and-auth-gate.md`](01-web-studio-and-auth-gate.md) | 두 레포의 실사용자용 SPA 구조, Caddy 정적 서빙(추가 RAM 0MB), Canvas Studio 3패널·인쇄 검수·내보내기, 공통 `sessionStorage` Bearer 액세스 키 게이트 |
| 2 | [`02-cloudflare-free-named-tunnel.md`](02-cloudflare-free-named-tunnel.md) | Quick Tunnel 한계 → Cloudflare Free Named Tunnel 전환, 최소 `TLS 1.2`·터널과 별개인 SSL 모드, `Bot Fight 모드`는 끄고 `브라우저 무결성 검사`는 두 호스트명만 skip, `cloudflared-named` 컨테이너와 서브도메인별 직접 라우팅, Playwright 이미지 디스크 관리 |
| 3 | [`03-ci-activation-checklist.md`](03-ci-activation-checklist.md) | `workflows/*.yml` 초안 → `.github/workflows/*.yml` 이동 절차(GitHub App `workflows` 권한 제약), Secrets 이름 목록, 라이브 스모크 curl 검증 |

## 왜 Quick Tunnel에서 Named Tunnel로 옮기는가

[Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) 문서와 실측을 합치면 Quick Tunnel은 테스트·개발용이다.

| 한계(Quick Tunnel) | 내용 | Named Tunnel 전환 후 |
| --- | --- | --- |
| 호스트명 변경 | 터널을 새로 만들거나 `cloudflared`가 재시작하면 `https://<random>.trycloudflare.com`이 바뀐다 | `https://mcp.example.com` 고정 호스트명 |
| 가동률(SLA) | 테스트·개발용이며 SLA·가동률 보장이 없다 | Cloudflare Tunnel(원격 관리형)로 운영 |
| 동시 요청 | 최대 200건 in-flight, 초과 시 `429` | Quick Tunnel 문서의 제한 목록은 Quick Tunnel에 한정된다(부하 시험은 하지 않음) |
| SSE 미지원 | Server-Sent Events를 지원하지 않아 FastMCP를 `FASTMCP_JSON_RESPONSE=true`(JSON 응답)로 두고 Crawl4AI도 REST만 썼다 | SSE를 지원하는 정식 Cloudflare Tunnel 경로를 쓸 수 있다(앱 설정 변경·SSE 라이브 검증은 하지 않음) |
| 이메일 인증 | `--allowed-mail`은 대화형 브라우저가 필요해 비대화형 MCP 클라이언트가 못 쓴다 | 인증은 지금처럼 앱 계층의 정적 Bearer가 담당한다 |

- Cloudflare 계정과 도메인(Free 플랜)이 있으면 Named Tunnel은 추가 비용 없이 쓸 수 있다. 다만 터널은 **전송로이지 인증이 아니다.** 인증 경계는 `caddy`의 `MCP_BEARER_TOKEN`과 `canvas-core-mcp`의 `CANVAS_MCP_TOKEN` 그대로다.
- Cloudflare 플랜·가격·한도는 바뀔 수 있으므로 실제 사용 전에 공식 문서와 대시보드로 확인한다. 확인 안 함: 요금 정책의 장기 고정 여부.

## 변수명 표 (값은 여기에 적지 않는다)

| 변수 | 쓰는 곳 | 의미 |
| --- | --- | --- |
| `CF_TUNNEL_TOKEN` | 로컬 vault · VM 컨테이너 환경변수(`TUNNEL_TOKEN`) | Named Tunnel 커넥터 실행 토큰. 대시보드의 설치 명령에 포함된 값에서 토큰만 분리해 보관한다 |
| `TUNNEL_NAME` | Cloudflare 대시보드 표시용 | 터널 식별 이름(예시: `mcp-web-tunnel`). 비밀값이 아니다 |
| `MCP_BASE_URL` | 검증 스크립트 환경변수 | `https://mcp.example.com` (고정 호스트명) |
| `CANVAS_BASE_URL` | 검증 스크립트 환경변수 | `https://canvas.example.com` (고정 호스트명) |
| `MCP_BEARER_TOKEN` | VM `.env` · 로컬 vault | mcp-web-stack 외부 Bearer 토큰 |
| `CANVAS_MCP_TOKEN` | VM `.env` · 로컬 vault | canvas-core-mcp Bearer 토큰. CI는 이 값을 덮어쓰지 않는다 |
| `CRAWL4AI_API_TOKEN`, `SEARXNG_SECRET` | VM `.env` / `searxng/settings.yml` 안에만 | 내부 전용 비밀값 |
| `SSH_HOST`, `SSH_USER`, `SSH_PORT`, `SSH_PRIVATE_KEY`, `REPO_TOKEN` | GitHub Actions Secrets (`oomia/mcp-web-stack`) | mcp-web-stack 배포용 SSH·저장소 접근 값 |
| `GCP_SSH_HOST`, `GCP_SSH_USER`, `GCP_SSH_PORT`, `GCP_SSH_PRIVATE_KEY` | GitHub Actions Secrets (`oomia/mcp-web-stack`) | GCP VM 배포 값 |
| `GCP_SSH_HOST`, `GCP_SSH_USER`, `GCP_SSH_PORT`, `GCP_SSH_KEY` | GitHub Actions Secrets (`oomia/canvas-core-mcp`) | canvas-core-mcp 배포 값(키 이름이 `GCP_SSH_KEY`로 다르다) |
| `GCP_FALLBACK_ENABLED`, `WITH_CRAWL4AI` | GitHub Actions Variables (`oomia/mcp-web-stack`) | fallback·Crawl4AI 프로필 스위치 |

**비밀값을 두는 곳 정리**

| 위치 | 두는 것 | 저장소에 넣나 |
| --- | --- | --- |
| 로컬 vault | `CF_TUNNEL_TOKEN`, `MCP_BEARER_TOKEN`, `CANVAS_MCP_TOKEN`, SSH 키 인코딩 값 | 아니오 |
| GitHub Actions Secrets/Variables | 배포용 SSH 접속 값·키, fallback 스위치 | 아니오 (GitHub 설정 화면에만) |
| VM의 `.env`, `searxng/settings.yml`, `.runtime/` | 런타임 토큰, Named Tunnel 토큰 환경변수 | 아니오 (gitignore, chmod 600) |
| `cloudflared-named` 컨테이너 환경 | `TUNNEL_TOKEN` | 아니오 (컨테이너 실행 시에만) |

## 재사용 절차

1. **웹 스튜디오를 먼저 올린다.** `mcp-web-stack`은 `web/dist`를 빌드해 VM의 `~/mcp-web-stack/web/dist`에 두고 `caddy`를 재생성한다. `canvas-core-mcp`는 멀티스테이지 이미지가 `web/dist`를 `/app/web`으로 복사한다([01](01-web-studio-and-auth-gate.md)).
2. **Cloudflare Free 플랜 설정을 맞춘다.** 최소 TLS `TLS 1.2`, `Bot Fight 모드` 끄기, `브라우저 무결성 검사`는 두 호스트명만 skip([02](02-cloudflare-free-named-tunnel.md)).
3. **Named Tunnel을 만든다.** 토큰을 vault에 보관하고 VM에 `cloudflared-named` 컨테이너를 `mcp-web-stack_mcp_net`에 붙여 띄운 뒤 대시보드에서 `Healthy`를 확인한다([02](02-cloudflare-free-named-tunnel.md)).
4. **서브도메인 라우트를 연결한다.** `mcp.example.com → http://caddy:8080`, `canvas.example.com → http://canvas-core-mcp:8090`. 내부 포트 `8080`을 `80`으로 쓰면 `502`가 난다([02](02-cloudflare-free-named-tunnel.md)).
5. **라이브 스모크로 확인한 뒤 CI 초안을 활성화한다.** `workflows/deploy-web.yml`·`workflows/deploy-canvas.yml`을 `.github/workflows/`로 옮기고 Secrets를 등록한다([03](03-ci-activation-checklist.md)).

## 실측 기준선 (2026-12-22, GCP canary VM)

| 항목 | 결과 |
| --- | --- |
| `mcp-web-stack` 웹 스튜디오 | `citation-mcp` 회귀 64/64, Playwright UI 테스트 20/20, GCP 라이브 스모크 37/37 PASS, 콘솔 오류 0건 |
| `canvas-core-mcp` Canvas Studio | 컨테이너 Chromium 포함 `npm test` 20/20 통과(스킵 0), 실제 브라우저 UI 스모크(생성→편집→인쇄 300ppi 검수→5종 내보내기→`.canvas.json` 다운로드) 콘솔 오류 0건 |
| 컨테이너 유휴 메모리 | `canvas-core-mcp` 약 500.1 MiB / 1.925 GiB |
| 디스크 정리 전후 | Playwright 이미지(3.45 GB)·빌드 캐시(약 5.8 GB)로 `/` 95%(여유 1.6 GB) → `docker builder prune -af` 후 81%(여유 5.6 GB) |
| 공개 HTTPS 검증 | `mcp.example.com`: `/health` 200, `/cite/health` 200, `/` 200, 무인증 `/mcp`·`/cite/mcp`·`/crawl4ai/md` 401. `canvas.example.com`: `/health` 200(`maxConcurrency: 1`), `/` 200, 무인증 `POST /mcp` 401 |
| 컨테이너 기동 | `canvas-core-mcp`, `cloudflared-named`, `mcp-web-stack-*` 6개(총 8개) 정상 기동 |

## 실패/복구 체크리스트

| 증상 | 원인/점검 | 복구 |
| --- | --- | --- |
| `curl`·MCP 클라이언트가 `403 Just a moment...` | Free 플랜의 `Bot Fight 모드`·`브라우저 무결성 검사`가 비브라우저 요청을 챌린지한다. Bot Fight 모드는 Free 플랜에서 WAF 규칙으로 skip할 수 없다 | `Bot Fight 모드`는 끄고, `브라우저 무결성 검사`는 custom rule로 두 호스트명만 skip한다([02](02-cloudflare-free-named-tunnel.md)) |
| `403`이 사라지고 `502` | 터널 서비스 URL 포트가 틀렸다. `caddy`는 `:8080`, `canvas-core-mcp`는 `:8090` | 서비스 URL을 `http://caddy:8080`·`http://canvas-core-mcp:8090`으로 고친다 |
| 대시보드 터널이 `Inactive`/`Down` | `cloudflared-named` 컨테이너가 안 떴거나 토큰이 다르다 | `docker ps -a`, `docker logs cloudflared-named`, 토큰 회전 시 대시보드에서 재발급해 컨테이너를 다시 만든다 |
| `canvas.example.com/mcp` `GET`이 `405` | canvas-core-mcp는 `/mcp`에 `POST`만 받는다 | 스모크는 `POST /mcp`로 보낸다. 무인증 `POST`는 `401` |
| 웹 스튜디오가 빈 화면/버튼 무반응 | `web/dist` 누락, 빌드 실패, `sessionStorage` 차단 | `ls web/dist`, 브라우저 콘솔, 액세스 키 재입력([01](01-web-studio-and-auth-gate.md)) |
| 디스크 사용률 90% 초과 | Playwright 이미지·빌드 캐시 누적 | `df -h /`, `docker system df` → `docker builder prune -af`([02](02-cloudflare-free-named-tunnel.md)) |
| CI 스모크가 `trycloudflare.com` URL을 못 찾음 | 초안 `deploy-web.yml`의 스모크가 Quick Tunnel 로그를 파싱한다 | Named Tunnel 고정 호스트를 쓰도록 스모크 단계를 수정한다([03](03-ci-activation-checklist.md)) |
| GitHub App이 `.github/workflows/`에 쓸 수 없음 | Pickle GitHub App에 `workflows` 권한이 없다 | 초안을 `workflows/`에 두고 사람이 GitHub 웹 UI에서 이동한다([03](03-ci-activation-checklist.md)) |

## 확인 안 함

- Named Tunnel에서 SSE를 켠 라이브 검증, 200건 초과 동시 요청 부하 시험은 하지 않았다.
- Cloudflare Free 플랜의 요금·한도 정책이 장기간 그대로인지는 확인하지 않았다(사용 전 대시보드·공식 문서 확인).
- 두 CI 초안(`workflows/deploy-web.yml`, `workflows/deploy-canvas.yml`)은 GitHub Actions에서 실제 실행한 적이 없다([03 모듈](03-ci-activation-checklist.md)).
- 고정 호스트명 경로에서 Bearer `initialize` 호출은 이 작업의 라이브 스모크에 포함하지 않았다(무인증 401·200 경로와 앱 계층 Bearer는 별도 확인).

## 관련 플레이북

- [`../mcp-web-stack/README.md`](../mcp-web-stack/README.md) — `mcp-web-stack` 모듈형 배포 플레이북(4GB swap, Docker CE, SearXNG·searxNcrawl·Crawl4AI, Quick Tunnel·Caddy Bearer, CI Secrets, 검증). 이 플레이북의 02·03은 그 위에 얹는 웹 UI·Named Tunnel 확장이다.
- `ai/playbooks/canvas-core-mcp/` — `canvas-core-mcp` 추출·원격 MCP 전환 플레이북. 같은 날 [PR #68](https://github.com/oomia/TIL/pull/68)로 올려 리뷰 중이며, 머지되면 `ai/playbooks/canvas-core-mcp/README.md`가 이 저장소에 들어온다. 이 문서는 그 PR이 머지되기 전까지 상대 링크를 걸지 않는다.

## 공식 문서

- [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
- [Create a tunnel (dashboard)](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/)
- [Tunnel tokens](https://developers.cloudflare.com/tunnel/reference/tunnel-tokens/)
- [SSL/TLS encryption modes: Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/)
- [Minimum TLS version](https://developers.cloudflare.com/ssl/edge-certificates/additional-options/minimum-tls/)
- [Bot Fight Mode](https://developers.cloudflare.com/bots/get-started/bot-fight-mode/)
- [Browser Integrity Check](https://developers.cloudflare.com/waf/tools/browser-integrity-check/)
- [Docker builder prune](https://docs.docker.com/reference/cli/docker/builder/prune/)
- [Choosing permissions for a GitHub App: Workflows](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app)
