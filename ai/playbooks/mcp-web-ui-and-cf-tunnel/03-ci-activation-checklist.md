# 03. CI 초안 활성화 체크리스트

[← 이전: 02-cloudflare-free-named-tunnel.md](02-cloudflare-free-named-tunnel.md) · [진입점 README](README.md)

**목표:** 두 레포에 `workflows/` 경로로 올려 둔 GitHub Actions **초안**을 `.github/workflows/`로 옮겨 활성화하고, Secrets·Variables를 등록한 뒤 고정 HTTPS 호스트명으로 라이브 스모크까지 확인한다.

## 왜 `.github/workflows/`가 아니라 `workflows/`인가

GitHub App으로 `.github/workflows/` 파일을 쓰려면 앱에 **Workflows** 레포지토리 권한(write)이 있어야 한다([Choosing permissions for a GitHub App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/choosing-permissions-for-a-github-app), [Permissions required for GitHub Apps](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps)). Pickle GitHub App에는 이 권한이 없어 `.github/workflows/`로 직접 푸시할 수 없었다. 그래서 두 레포 모두 초안을 `workflows/`에 두었고, **활성화는 사람 또는 Workflows 권한이 있는 자격증명으로 한 번 옮겨야 한다.**

| 레포 | 초안 경로 | 활성화 후 경로 |
| --- | --- | --- |
| `ooMia/mcp-web-stack` | `workflows/deploy-web.yml` | `.github/workflows/deploy-web.yml` |
| `ooMia/canvas-core-mcp` | `workflows/deploy-canvas.yml` | `.github/workflows/deploy-canvas.yml` |

### 이동 방법 A — GitHub 웹 UI (권장, 토큰 불필요)

1. 레포의 `main`으로 이동 → **Add file → Create new file**
2. 파일 이름에 `.github/workflows/deploy-web.yml`을 입력하고 `workflows/deploy-web.yml`의 내용을 그대로 붙여넣는다.
3. Commit changes.
4. 원본 `workflows/deploy-web.yml`은 **Delete file**로 지운다(같은 내용이 두 벌 남으면 어느 쪽이 활성인지 헷갈리고 `paths` 트리거도 중복된다).
5. `ooMia/canvas-core-mcp`도 `workflows/deploy-canvas.yml` → `.github/workflows/deploy-canvas.yml`로 반복한다.

### 이동 방법 B — 로컬 git(Workflows 쓰기 권한이 있는 자격증명)

```bash
mkdir -p .github/workflows
git mv workflows/deploy-web.yml .github/workflows/deploy-web.yml
git commit -m "chore(ci): activate deploy-web workflow"
git push
```

- classic PAT은 `workflow` scope가 있어야 하고, GitHub App은 Workflows write 권한이 있어야 한다. 일반 브랜치 보호(Ruleset)가 있으면 PR을 거친다.
- `deploy-web.yml`의 `on.push.paths`에는 `workflows/deploy-web.yml`와 `.github/workflows/deploy-web.yml`가 둘 다 들어 있다. 이동 후 옛 경로를 정리해도 된다.
- `deploy-canvas.yml`의 `deploy` 잡은 대상 경로가 `/home/<user>/canvas-core-mcp`로 적혀 있고, `appleboy/scp-action@v0.1.7`·`appleboy/ssh-action@v1`을 쓴다. 활성화 전에 실제 SSH 사용자 경로와 액션 버전 고정(커밋 SHA 또는 태그)을 확인한다.

## 초안이 하는 일

### `mcp-web-stack` — `deploy-web.yml`

- **트리거**: `main` push(`web/**`, `citation-mcp/**`, `caddy/Caddyfile`, `docker-compose.yml`, `scripts/bootstrap.sh`, 워크플로 파일) 또는 `workflow_dispatch`(입력: `with_crawl4ai` bool)
- **동시성**: `.github/workflows/deploy.yml`과 같은 그룹 `mcp-web-stack-deploy`로 같은 VM에 동시 배포하지 않는다.
- **작업 순서**
  1. `test-citation-mcp`: Node 22, `npm ci` → `npm run check` → `npm test`(64/64)
  2. `build-web`: `npm ci` → `npm run check` → `npm run build` → `web/dist` 아티팩트 업로드(보존 3일)
  3. `validate-config`: 더미 토큰으로 `docker compose --profile browser-tools config -q`, `caddy:2-alpine`에 `--entrypoint caddy`로 `caddy validate --adapter caddyfile`(진입점을 명시하지 않으면 실패하던 문제를 `8d211a2`에서 수정)
  4. `deploy-gcp`: GCP 1-Gateway VM 한 대에 SSH로 `git pull --ff-only origin main` + `HIDE_SECRETS=1 bash scripts/bootstrap.sh`, `web/dist` tar 스트림 업로드 → `docker compose --profile browser-tools up -d --force-recreate caddy` → caddy healthy 대기 → 라이브 스모크(`/` HTML + `/assets/*.js`, `/health` 200, `/cite/health` 200, 무인증 `POST /cite/mcp` 401). **활성화 전에 바꿀 점:** ① 초안에 남은 옛 시크릿 이름(`SSH_*`·`GCP_SSH_*`·`REPO_TOKEN`)과 이중 배포·fallback(`deploy-moduai`, `GCP_FALLBACK_ENABLED`, `target`)을 표준 이름(`GCP_GATEWAY_*`)과 1-Gateway 단일 배포로 교체한다. ② 빌드가 검증한 커밋 SHA를 `web/dist` 아티팩트와 함께 전달하고, VM에서는 `origin/main` 최신 상태 대신 그 SHA의 소스를 준비한다. 소스 SHA와 아티팩트 SHA가 같을 때만 배포하고, 다르거나 확인할 수 없으면 기존 배포를 그대로 둔다.

### `canvas-core-mcp` — `deploy-canvas.yml`

- **트리거**: `main` push 또는 `workflow_dispatch`
- **작업 순서**
  1. `test`: `npm ci` → `npm run check` → `npm test` → `web/` `npm ci` → `npm run build`
  2. `docker-smoke`: `docker build` → 컨테이너 안에서 `node --test --test-concurrency=1 test/render.test.ts`(Playwright 베이스 이미지의 Chromium으로 PNG/PDF/`quality.json` 스모크가 스킵되지 않고 실행) → 컨테이너 기동 후 HTTP 스모크(`/health` 200, 무인증 `POST /mcp` 401, Bearer `initialize` 200 · `tools/list` 도구 5개, `/` 200)
  3. `deploy`: `main`일 때만. 소스 복사(`.env`·`node_modules` 제외) → VM에서 `docker compose up -d --build` → `/health`·`/` 대기
- VM의 `.env`(`CANVAS_MCP_TOKEN`)는 CI가 복사·덮어쓰지 않는다.

## 필요한 Secrets와 Variables (이름만)

값은 GitHub 레포 → **Settings → Secrets and variables → Actions** 또는 로컬 vault에만 둔다.

### `ooMia/mcp-web-stack`

| 이름 | 종류 | 필수 | 용도 |
| --- | --- | --- | --- |
| `GCP_GATEWAY_SSH_HOST` | Secret | 예 | GCP 1-Gateway VM SSH 호스트(외부 IP 또는 DNS 이름) |
| `GCP_GATEWAY_SSH_USER` | Secret | 예 | SSH 사용자 |
| `GCP_GATEWAY_SSH_PORT` | Secret | 아니오(기본 22) | SSH 포트 |
| `GCP_GATEWAY_SSH_PRIVATE_KEY` | Secret | 예 | 배포 전용 SSH 개인키 PEM 원문(여러 줄) |
| `GCP_GATEWAY_REPO_TOKEN` | Secret | 아니오 | 비공개 레포 `git clone/pull`용. 없으면 `GITHUB_TOKEN`(`contents: read`) |
| `GCP_GATEWAY_SSH_KNOWN_HOSTS` | Variable | 아니오 | 호스트 키를 미리 고정하는 `known_hosts` 한 줄. 비면 `ssh-keyscan` |
| `DEPLOY_REPO_SLUG` | Variable | 아니오 | 배포 대상 저장소 슬러그(기본 `ooMia/mcp-web-stack`) |
| `WITH_CRAWL4AI` | Variable | 아니오 | `true`이면 배포에서도 Crawl4AI 프로필 기동 |

### `ooMia/canvas-core-mcp`

| 이름 | 종류 | 필수 | 용도 |
| --- | --- | --- | --- |
| `GCP_GATEWAY_SSH_HOST` | Secret | 예 | GCP 1-Gateway VM SSH 호스트 |
| `GCP_GATEWAY_SSH_USER` | Secret | 예 | SSH 사용자 |
| `GCP_GATEWAY_SSH_PORT` | Secret | 아니오(기본 22) | SSH 포트 |
| `GCP_GATEWAY_SSH_KEY` | Secret | 예 | SSH 개인키. **mcp-web-stack의 `GCP_GATEWAY_SSH_PRIVATE_KEY`와 이름이 다르다** |

### 런타임 비밀값 (GitHub Secrets가 아님)

| 이름 | 위치 | 비고 |
| --- | --- | --- |
| `MCP_BEARER_TOKEN` | VM `~/mcp-web-stack/.env` | Caddy·스튜디오 Bearer. vault의 같은 이름 변수와 동기화 |
| `CRAWL4AI_API_TOKEN`, `SEARXNG_SECRET` | VM `.env` / `searxng/settings.yml` | 내부 전용 |
| `CANVAS_MCP_TOKEN` | VM `~/canvas-core-mcp/.env` | canvas `/mcp`·`/output/*` Bearer. vault의 같은 이름 변수와 동기화 |
| `TUNNEL_TOKEN` | `cloudflared-named` 컨테이너 환경 | Named Tunnel 토큰. vault의 `CF_TUNNEL_TOKEN` |

## 활성화 전후에 반드시 손볼 것 — 고정 호스트명

초안 `deploy-web.yml`의 라이브 스모크는 아직 VM의 `docker logs mcp-web-stack-cloudflared-1`에서 `https://<random>.trycloudflare.com` URL을 파싱한다. Named Tunnel 고정 호스트명으로 옮긴 뒤 Quick Tunnel 컨테이너를 멈추면 이 단계가 실패한다.

1. 스모크의 `TUNNEL_URL` 획득 부분을 Repository Variable(예: `MCP_BASE_URL=https://mcp.example.com`) 또는 workflow 환경변수로 바꾼다.
2. Cloudflare에서 `Bot Fight 모드`가 꺼져 있고 `브라우저 무결성 검사`가 두 호스트명에서 skip(또는 해제)되는지 확인한다. 그렇지 않으면 GitHub Actions 러너의 `curl`이 `403`을 받을 수 있다([02 모듈](02-cloudflare-free-named-tunnel.md)).
3. `deploy-canvas.yml`에는 외부 HTTPS 스모크가 없다. 활성화 후 아래 라이브 스모크와 Bearer `initialize`를 한 번 수동으로 돌려 고정 호스트명 경로를 확인한다.

## 라이브 스모크 검증 (고정 호스트명)

```bash
BASE="https://mcp.example.com"
CBASE="https://canvas.example.com"
export MCP_BEARER_TOKEN="<mcp-web-stack Bearer 토큰>"
export CANVAS_MCP_TOKEN="<canvas-core-mcp Bearer 토큰>"

# --- mcp-web-stack ---
curl -sS -o /dev/null -w 'GET /health        -> %{http_code}\n' "$BASE/health"          # 200
curl -sS -o /dev/null -w 'GET /cite/health   -> %{http_code}\n' "$BASE/cite/health"     # 200
curl -sS -o /dev/null -w 'GET /              -> %{http_code}\n' "$BASE/"                # 200
curl -sS -o /dev/null -w 'POST /mcp no auth  -> %{http_code}\n' -X POST \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' "$BASE/mcp"            # 401

# Bearer initialize (토큰은 환경변수로만 주입)
curl -sS -o /dev/null -w 'POST /mcp Bearer   -> %{http_code}\n' -X POST \
  -H @<(printf 'Authorization: Bearer %s' "$MCP_BEARER_TOKEN") \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' "$BASE/mcp"            # 200

# --- canvas-core-mcp ---
curl -sS -w '\nGET /health       -> %{http_code}\n' "$CBASE/health"                     # 200
curl -sS -o /dev/null -w 'GET /              -> %{http_code}\n' "$CBASE/"               # 200
curl -sS -o /dev/null -w 'POST /mcp no auth  -> %{http_code}\n' -X POST \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{}' "$CBASE/mcp"                                                                    # 401

curl -sS -o /dev/null -w 'POST /mcp Bearer   -> %{http_code}\n' -X POST \
  -H @<(printf 'Authorization: Bearer %s' "$CANVAS_MCP_TOKEN") \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}' \
  "$CBASE/mcp"                                                                            # 200
```

- 토큰이 비어 있으면 `Bearer ` 헤더가 401을 받으니, 먼저 환경변수가 채워졌는지 확인한다(`[ -n "$MCP_BEARER_TOKEN" ] || echo missing`).
- `-H @<(printf 'Authorization: Bearer %s' "$TOKEN")`는 토큰을 curl 인자에 남기지 않는 bash/zsh 프로세스 치환 문법이다(`sh`에서는 동작하지 않는다).
- `tools/list`까지 확인하려면 `id: 2`, `method: "tools/list"` 요청을 추가한다(도구 5개: `canvas_apply`, `canvas_catalog`, `canvas_export`, `canvas_read`, `canvas_validate`). `deploy-canvas.yml`의 `docker-smoke`가 같은 이름 목록을 검사한다.
- 2026-12-22 실측: 고정 호스트에서 무인증 스모크(`/health`·`/` 200, 무인증 `POST /mcp` 401 등)를 확인했다. Bearer 정상 호출(`initialize` 200)은 같은 날 VM의 컨테이너·Quick Tunnel 스모크에서 확인했고, 고정 호스트의 Bearer 경로는 활성화할 때 위 명령으로 다시 확인한다.

## 활성화 체크리스트

| # | 항목 | 상태 |
| --- | --- | --- |
| 1 | 두 레포의 `workflows/*.yml` 내용을 확인하고 `.github/workflows/`로 이동 | 확인 안 함 — 작성 시점에는 초안 상태 그대로 |
| 2 | `mcp-web-stack` Secrets(`GCP_GATEWAY_SSH_HOST`·`GCP_GATEWAY_SSH_USER`·`GCP_GATEWAY_SSH_PRIVATE_KEY`, 선택 `GCP_GATEWAY_SSH_PORT`·`GCP_GATEWAY_REPO_TOKEN`)·Variables(`GCP_GATEWAY_SSH_KNOWN_HOSTS`, `DEPLOY_REPO_SLUG`, `WITH_CRAWL4AI`) 등록 | 확인 안 함 |
| 3 | `canvas-core-mcp` Secrets(`GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PORT`, `GCP_GATEWAY_SSH_KEY`) 등록 | 확인 안 함 |
| 4 | `deploy-web.yml` 스모크의 Quick Tunnel URL 파싱을 고정 호스트명 변수로 교체 | 확인 안 함 |
| 5 | `deploy-canvas.yml`의 대상 경로(`/home/<user>/canvas-core-mcp`)·액션 버전 확인 | 확인 안 함 |
| 6 | Cloudflare Bot Fight 모드 끄기·브라우저 무결성 검사 호스트명 skip 확인 | 전역 해제 상태만 확인(2026-12-22), 호스트명별 skip은 확인 안 함 |
| 7 | 수동 라이브 스모크(`/health` 200, `/` 200, 무인증 `POST /mcp` 401) | 완료(2026-12-22) |
| 8 | GitHub Actions에서 두 워크플로 첫 실행 확인 | 확인 안 함 |
| 9 | 8번 전에 `deploy-web.yml`의 `git pull`을 빌드 커밋 SHA 고정·대조로 교체 | 확인 안 함 |

## 확인 안 함

- 두 워크플로 초안은 GitHub Actions에서 **실제로 실행해 본 적이 없다.** 활성화 전에 YAML 파서·문법 검토와 첫 `workflow_dispatch` 실행 기록을 남긴다.
- `deploy-web.yml`의 `caddy validate` 수정(`8d211a2`)은 로컬·CI 전 `docker run --entrypoint caddy ... validate` 형태로 검증한 것이다.
- `canvas-core-mcp`의 CI `docker-smoke`가 GitHub-hosted 러너의 디스크·시간 한도 안에서 Playwright 이미지 빌드(약 3.45 GB)를 마치는지 실측하지 않았다.

[← 이전: 02-cloudflare-free-named-tunnel.md](02-cloudflare-free-named-tunnel.md) · [진입점 README](README.md)
