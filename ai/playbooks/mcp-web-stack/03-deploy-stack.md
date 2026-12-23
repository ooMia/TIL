# 03. mcp-web-stack 동기화와 기동

[← 이전: 02-docker.md](02-docker.md) · [진입점 README](README.md) · [다음: 04-tunnel-auth.md →](04-tunnel-auth.md)

**목표:** `ooMia/mcp-web-stack`을 VM의 `~/mcp-web-stack`에 두고, `HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai`로 스택 5개 컨테이너를 기동한다. 동기화 방식이 CI의 `git pull --ff-only`를 깨지 않게 `.git`을 유지한다.

## 1. 동기화 — `.git`을 유지한다

CI 워크플로(`.github/workflows/deploy.yml`)는 원격에서 이렇게 돈다.

```bash
REPO_SLUG="ooMia/mcp-web-stack"
REPO_DIR="${HOME}/mcp-web-stack"
if [ ! -d "$REPO_DIR/.git" ]; then
  git clone --branch main "https://github.com/${REPO_SLUG}.git" "$REPO_DIR"
fi
cd "$REPO_DIR"
git fetch origin main && git checkout main && git pull --ff-only origin main
HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai   # (또는 without)
```

- **`.git`이 없고 디렉터리가 비어 있지 않으면 `git clone`이 실패한다.** SFTP·tar로 파일만 올린 경우라도, 비밀이 없는 깨끗한 `.git` 메타데이터를 함께 넣거나(로컬 클론의 `HEAD`가 `origin/main`과 같고 작업 트리가 clean인 상태) 처음부터 `git clone`으로 만든다.
- SFTP/tar 동기화 시 제외: `.git`(메타데이터를 따로 넣을 때만), `.env`, `searxng/settings.yml`, `.runtime`, `node_modules`.
- `.env`·`searxng/settings.yml`·`.runtime/connection-info.txt`는 600, `.runtime`은 700 권한으로 남고 gitignore 대상이다.

권장(VM에서 직접):

```bash
cd "$HOME"
git clone --branch main https://github.com/ooMia/mcp-web-stack.git mcp-web-stack
# 이후 갱신
cd "$HOME/mcp-web-stack" && git fetch origin main && git pull --ff-only origin main
```

## 2. 기동 — `bootstrap.sh`

```bash
cd "$HOME/mcp-web-stack"
HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai
```

`bootstrap.sh`가 하는 일(소스 기준):

1. Docker/Compose/데몬, RAM(`--with-crawl4ai`일 때 MemTotal < 4,000,000 kB(약 3.8 GiB)이면 경고만), 아웃바운드 443을 점검한다.
2. `.env`가 없으면 `umask 077`로 `MCP_BEARER_TOKEN`, `CRAWL4AI_API_TOKEN`, `SEARXNG_SECRET`를 `openssl rand -hex 32`(없으면 python3/urandom)로 만들고 `chmod 600 .env`로 저장한다.
3. `searxng/settings.yml`이 없으면 템플릿에서 `SEARXNG_SECRET`을 치환해 만들고 `chmod 600`.
4. `docker compose [--profile browser-tools] up -d --build`로 5개 컨테이너를 기동한다(`searxng`, `searxncrawl`, `caddy`, `cloudflared`, 프로필 시 `crawl4ai`).
5. `cloudflared` 로그에서 `https://<random>.trycloudflare.com` URL을 최대 60초(2초 간격 30회) 폴링한다.
6. `.runtime/connection-info.txt`(600)에 `MCP_ENDPOINT`, `MCP_BEARER_TOKEN`, (Crawl4AI 시) `CRAWL4AI_BASE_URL`을 저장한다.
7. `CI=true` 또는 `HIDE_SECRETS=1`이면 토큰을 stdout에 출력하지 않고 "SSH 접속 후 `bash scripts/bootstrap.sh --print-guide`" 안내만 출력한다. 대화형이면 연결 가이드를 출력한다.

기타 플래그: `--no-up`(설정 파일만 생성), `--print-guide`(기존 `.env`와 현재 Tunnel URL로 가이드 다시 출력), `--help`.

## 3. 실측 결과 (2026-12-22)

### 컨테이너 5개

| 컨테이너 | 상태 | 모두의AI실험실 (Rocky 8.10) | GCP canary (Debian 13) |
| --- | --- | --- | --- |
| `mcp-web-stack-crawl4ai-1` (`unclecode/crawl4ai:latest`, Crawl4AI 0.9.6) | Up (healthy) | 413.7 MiB | 536.4 MiB |
| `mcp-web-stack-searxncrawl-1` (`mcp-web-stack/searxncrawl:local`) | Up (healthy) | 162.3 MiB | 170.4 MiB |
| `mcp-web-stack-searxng-1` (`searxng/searxng:latest`) | Up (healthy) | 136.2 MiB | 99.03 MiB |
| `mcp-web-stack-caddy-1` (`caddy:2-alpine`) | Up (healthy) | 24.4 MiB | 54.07 MiB |
| `mcp-web-stack-cloudflared-1` (`cloudflare/cloudflared:latest`) | Up | 38.9 MiB | 40.06 MiB |
| **합계** | | **약 776 MiB** | **약 900 MiB** |

- `HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai` → 두 호스트 모두 exit 0. RAM 1.9–3.6 GiB < 4GB 경고만 출력되고 정상 기동했다.
- crawl4ai: `RestartCount=0`, `OOMKilled=false`. 호스트 swap 사용 59 MiB(Rocky)·192 MiB(Debian).
- Crawl4AI 없이 기본 스택만 먼저 올렸을 때(Rocky) 4개 합계는 약 342 MiB였다(cloudflared 20 / caddy 12 / searxncrawl 167 / searxng 143 MiB).
- SearXNG 로그의 `openstreetmap`·`torch` 엔진 등록 실패 ERROR는 비차단이며 검색은 10건 정상 반환됐다.

### `mem_limit: 4G` 주의점

- compose의 `crawl4ai`는 `deploy.resources.limits.memory: 4G`로 정의돼 있고, Compose v2가 이를 컨테이너에 적용한다. 실측: `HostConfig.Memory=4294967296`(4 GiB), `MemorySwap=8589934592`(기본 2배 = 8 GiB), cgroup v1 `memory.limit_in_bytes=4294967296`.
- **함정 1:** 기본 `MemorySwap`(memsw) 8 GiB는 호스트 실물리량(Rocky RAM 3.6 GiB + swap 4 GiB ≈ 7.6 GiB)보다 크다. crawl4ai가 한도 근처까지 커지면 cgroup 한도보다 호스트 커널 OOM이 먼저 작동할 수 있다. 실제 사용량은 0.4 GiB로 여유가 충분했다. 필요하면 `memswap_limit`을 호스트 RAM+swap 안쪽으로 조정한다.
- **함정 2:** `docker stats`의 `LIMIT` 열은 Rocky에서 `3.578GiB`(호스트 RAM)로 표시됐다. 4G 한도가 적용되지 않았다는 뜻이 아니다 — `docker inspect`의 `HostConfig.Memory`와 cgroup 값으로 확인한다.
- 3.6 GiB·1.9 GiB VM 모두 01 모듈의 4GB swap 덕분에 `--with-crawl4ai`가 기동했다.

### 디스크

| 호스트 | `/` 크기 | 사용 | 여유 | 비고 |
| --- | --- | --- | --- | --- |
| 모두의AI실험실 | 49G | 19G (38%) | 31G | swap 포함, 업무 VM이라 여유 큼 |
| GCP canary | 30G | 21G (73%) | 7.8G | `crawl4ai:latest` 이미지 8.32GB, `searxncrawl:local` 빌드 포함 |

- **첫 빌드(Playwright Chromium 포함)는 GCP `e2-small`에서 약 27분** 걸렸다. 백그라운드로 띄우고 로그를 폴링한다(예: `<명령> > /tmp/bootstrap.log 2>&1; echo $? > /tmp/bootstrap.exit`). `HIDE_SECRETS=1`이므로 로그에 토큰이 남지 않는다.
- 30GB 디스크에서 이미지·빌드 캐시로 73%를 쓰게 되므로, 디스크 여유가 10GB 미만이면 `docker system prune` 또는 디스크 증설을 먼저 검토한다.

## 검증

```bash
cd "$HOME/mcp-web-stack"
docker compose --profile browser-tools ps          # crawl4ai 포함 5개
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep mcp-web-stack
free -h
df -h /
docker compose logs --no-color --tail 30 cloudflared | grep -Eo 'https://[a-zA-Z0-9.-]+\.trycloudflare\.com' | tail -n 1
ls -l .env .runtime/connection-info.txt searxng/settings.yml    # 600 확인 (값은 출력하지 않는다)
```

- Tunnel URL은 `bootstrap.sh --print-guide`에서도 볼 수 있지만, 토큰을 화면에 출력하므로 공유 화면·로그에는 URL만 옮긴다. 값은 `.runtime/connection-info.txt`에서 확인한다.

## `scaffold.sh`로 실행

```bash
# 동기화 + 기동 (VM에서)
WITH_CRAWL4AI=1 bash ai/playbooks/mcp-web-stack/scaffold.sh --modules stack --with-crawl4ai
# 계획만
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules stack --dry-run
```

## 바꿔 쓰는 곳

| 값 | 기본 | 설명 |
| --- | --- | --- |
| `STACK_DIR` | `$HOME/mcp-web-stack` | 배포 경로. CI 워크플로의 `${HOME}/mcp-web-stack`과 일치시킨다 |
| `MCP_WEB_STACK_REPO` | `https://github.com/ooMia/mcp-web-stack.git` | 저장소 URL |
| `WITH_CRAWL4AI` / `--with-crawl4ai` | 꺼짐 | Crawl4AI 프로필 포함 여부 |
| 토큰 회전 | — | `.env`의 `MCP_BEARER_TOKEN`을 새 값으로 바꾸고 `docker compose up -d caddy`, 그 다음 각 하네스·vault 갱신 |

## 주의

- `.env`·`searxng/settings.yml`을 지우고 `bootstrap.sh`를 다시 돌리면 **토큰이 새로 생성된다.** 기존 하네스·vault의 토큰과 어긋나므로, 재생성이 아니라 토큰 회전이 목적이면 위 절차를 쓴다.
- `bootstrap.sh`의 `--print-guide`는 대화형에서 토큰을 출력한다. 화면 공유·CI 로그에서는 `HIDE_SECRETS=1`을 붙이거나 `.runtime/connection-info.txt`(600)만 읽는다.
- `searxncrawl` 이미지는 `Dockerfile.searxncrawl`(Python 3.14-slim, PyPI `searxncrawl==0.33.2`, Playwright Chromium 포함)으로 빌드된다. 첫 빌드가 오래 걸리는 것은 정상이다.

[← 이전: 02-docker.md](02-docker.md) · [진입점 README](README.md) · [다음: 04-tunnel-auth.md →](04-tunnel-auth.md)
