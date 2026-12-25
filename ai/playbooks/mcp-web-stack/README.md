# mcp-web-stack 배포 플레이북

`ooMia/mcp-web-stack`(검색 `SearXNG` + MCP 서버 `searxNcrawl` + 선택 `Crawl4AI`, `cloudflared` Quick Tunnel, `Caddy` Bearer 인증 프록시)을 소형 Linux VM 한 대에 띄우고 외부 HTTPS 엔드포인트까지 검증하는 과정을 **모듈별로 다시 실행·부분 수정할 수 있게** 정리한 플레이북이다. 2026-12-22(KST)에 모두의AI실험실(Rocky Linux 8.10)과 GCP 1-Gateway VM(`one-gateway` 예시, Debian 13 trixie)에서 실제로 수행하고 실측한 결과를 기준으로 한다.

> 이 문서에는 실제 접속 값(호스트·계정·키·토큰·Quick Tunnel URL)을 적지 않는다. 값은 변수명으로만 안내하고, 실제 값은 GitHub Actions Secrets/Variables · GCP Secret Manager · 로컬 vault · VM의 `.env`(chmod 600, gitignore)에만 둔다.

## 정체성과 책임 경계

`ooMia/mcp-web-stack` 은 **`one-gateway` 에서 상시 도는 경량 코어 MCP 서버 코드와 Caddy 엣지 설정의 정본**이다. 배치·오케스트레이션과 지식은 다른 두 저장소가 맡는다.

| 계층 | 저장소 | 맡는 것 |
| --- | --- | --- |
| 코어 스택(제품) | `ooMia/mcp-web-stack` | 코어 MCP 서버 코드(`/mcp` 검색·크롤링, `/cite/mcp`, `/crawl4ai/*`)와 Caddy 설정 |
| 배치·오케스트레이션 | `ooMia/ops-infra` | 어떤 서비스를 어디에 올릴지 선언(`service.yaml`·라우트), 헬스·시크릿·백업 |
| 지식·플레이북 | `ooMia/TIL` | 절차·기준·플레이북(구현 코드 없음) |

### 배치 2분류

| 서비스 성격 | 배치 | 예 |
| --- | --- | --- |
| 경량·상시 운영 | GCP `one-gateway` | `mcp-web-stack` 코어, `agent-bus` |
| 실험적이거나 작은 인스턴스에 무거움 | 로컬 PC Docker + `cloudflared` Tunnel | GPU 가 필요한 TTS, 무거운 렌더·크롤링 MCP |

- 판단 기준은 [`../../OWNER_PROFILE.md`](../../OWNER_PROFILE.md#36-배치-2분류-gcp-상시-vs-로컬-pc--터널) 3.6절에 있다.
- **배치 순서 (2026-12-26 리포 주인 정정):** ① 클라우드 작업물 선백업 → 로컬 반입 → ② 변경이 없는 MCP 는 Docker 이미지화·개인 Registry → ③ 필요할 때만 로컬 기동 + `cloudflared` 터널. 아직 로컬 MCP 를 상시 기동하지 않으므로 선백업·이미지화가 먼저다.

## 한눈에 보기

```mermaid
flowchart TD
    A["01 swap<br/>4GB swap + swappiness"] --> B["02 docker<br/>Docker CE + Compose v2"]
    B --> C["03 deploy-stack<br/>mcp-web-stack 동기화 + bootstrap.sh"]
    C --> D["04 tunnel-auth<br/>cloudflared Quick Tunnel + Caddy Bearer"]
    D --> E1["05 gcp-canary (선택)<br/>e2-small + Debian 13 + SSH 메타데이터"]
    D --> E2["06 ci-secrets<br/>GitHub Actions Secrets/Variables"]
    E1 --> F["07 verify<br/>외부 HTTPS 검증"]
    E2 --> F
    F --> G["08 scripts<br/>보조 스크립트 카탈로그"]
```

```
01 swap  ──►  02 docker  ──►  03 deploy-stack  ──►  04 tunnel-auth  ──►  07 verify
                                   ▲                    │
                                   │                    └─► 05 (GCP 1-Gateway VM도 같은 스택)
                             08 scripts (SSH·토큰 파이프·검증 보조)
                        06 ci-secrets (GitHub Actions 배포)
```

## 사전 조건

- Linux VM 1대(소형: RAM 1.9–3.6 GiB), `sudo` 또는 `docker` 그룹 권한
- 아웃바운드 **TCP 443**(또는 UDP 7844/QUIC) — `cloudflared`가 Cloudflare 엣지로 나가는 연결. 인바운드 포트 개방은 필요 없다
- 도구: `git`, `bash`, `curl`, `openssl`(없으면 `python3` 또는 `/dev/urandom` 대체)
- 저장소 접근: `ooMia/mcp-web-stack`(비공개). CI 배포에는 `GCP_GATEWAY_REPO_TOKEN`(또는 `GITHUB_TOKEN`)이 필요하다
- 배포 위치 규약: `~/mcp-web-stack` (root로 배포하면 `/root/mcp-web-stack`). `.github/workflows/deploy.yml`의 원격 경로 `${HOME}/mcp-web-stack`과 맞춘다
- Crawl4AI까지 올리려면 4GB swap을 먼저 둔다(01 모듈). Crawl4AI 공식 문서는 컨테이너당 4GB RAM을 권장한다

## 변수명 표 (값은 여기에 적지 않는다)

| 변수 | 쓰는 곳 | 의미 |
| --- | --- | --- |
| `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PORT` | GitHub Actions **Secrets** (`ooMia/mcp-web-stack`) | GCP 1-Gateway VM SSH 접속 값(외부 IP 또는 DNS 이름), 포트 기본 22 |
| `GCP_GATEWAY_SSH_PRIVATE_KEY` | GitHub Actions **Secrets** | 배포 전용 SSH 개인키 **PEM 원문**(여러 줄). base64 한 줄이 아님 |
| `GCP_GATEWAY_REPO_TOKEN` | GitHub Actions **Secrets** (선택) | 비공개 저장소 `git clone/pull`용 토큰. 없으면 `GITHUB_TOKEN`(`contents: read`) |
| `GCP_GATEWAY_SSH_KNOWN_HOSTS` | GitHub Actions **Variables** | (선택) 호스트 키를 미리 고정하는 `known_hosts` 한 줄. 비면 `ssh-keyscan` |
| `DEPLOY_REPO_SLUG` | GitHub Actions **Variables** | (선택) 배포 대상 저장소 슬러그(기본 `ooMia/mcp-web-stack`) |
| `WITH_CRAWL4AI` | GitHub Actions **Variables** | `true`이면 배포에서 `--with-crawl4ai` 사용 |
| `MCP_BEARER_TOKEN` | 로컬 vault · 검증 스크립트 환경변수 | 외부 Bearer 토큰(VM `.env`에 생성됨, chmod 600). 1-Gateway VM 하나로 통합되어 단일 이름을 쓴다 |
| `CRAWL4AI_API_TOKEN`, `SEARXNG_SECRET` | VM `.env` / `searxng/settings.yml` 안에만 | 내부 전용 비밀값. 외부에 노출하지 않는다 |
| `MODUAI_SSH_KEY_B64` | 로컬 vault · 보조 스크립트 환경변수 | SSH 개인키의 base64 한 줄 인코딩 값(스크립트가 메모리에서만 디코딩) |
| `MODUAI_SSH_PASSWORD` | 로컬 vault(초기 1회성) | 공개키 등록 전 비밀번호 접속용. 공개키 인증이 되면 쓰지 않는다 |
| `MCP_BASE_URL` | 검증 스크립트 환경변수 | `https://<random>.trycloudflare.com` (Quick Tunnel URL) |
| `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PORT`, `GCP_REMOTE_ENV` | 보조 스크립트 환경변수 | GCP SSH 접속 값과 원격 `.env` 경로 (`/home/<user>/mcp-web-stack/.env`) |
| `MCP_WEB_STACK_REPO`, `STACK_DIR` | `scaffold.sh` 환경변수 | 저장소 URL(기본 `https://github.com/ooMia/mcp-web-stack.git`)과 배포 경로(기본 `$HOME/mcp-web-stack`) |
| `SWAPFILE`, `SWAP_SIZE_GB`, `SWAPPINESS` | `scaffold.sh` 환경변수 | swap 파일 경로(기본 `/swapfile`), 크기(기본 `4`), `vm.swappiness`(기본 `20`) |
| `WITH_CRAWL4AI` | `scaffold.sh` 환경변수 / 플래그 | `1` 또는 `--with-crawl4ai`이면 Crawl4AI 프로필 포함 |

**비밀값을 두는 곳 정리**

| 위치 | 두는 것 | 저장소에 넣나 |
| --- | --- | --- |
| GitHub Actions Secrets/Variables (`ooMia/mcp-web-stack`) | CI 배포용 SSH 접속 값·키, 호스트 키·배포 저장소 슬러그 | 아니오 (GitHub 설정 화면에만) |
| GCP Secret Manager (선택) | GCP 관련 토큰·키를 팀/CI에서 참조할 때. Always Free 한도는 [가격 문서](https://cloud.google.com/secret-manager/pricing) 기준 월 활성 버전 6개·접근 10,000회·로테이션 알림 3회 | 아니오 |
| 로컬 vault | `MCP_BEARER_TOKEN`, `MODUAI_SSH_KEY_B64`, (초기) `MODUAI_SSH_PASSWORD` | 아니오 |
| VM의 `.env`, `searxng/settings.yml`, `.runtime/connection-info.txt` | 자동 생성 비밀값·현재 Quick Tunnel URL | 아니오 (`.gitignore` 대상, chmod 600) |

## 단위 모듈

각 모듈은 독립적으로 다시 실행할 수 있고, 머리·꼬리에 이전/다음 모듈 링크가 있다. `scaffold.sh` 모듈 이름을 함께 적었다.

| # | 문서 | 하는 일 | `scaffold.sh` 모듈 |
| --- | --- | --- | --- |
| 1 | [01-swap.md](01-swap.md) | 소형 VM(1.9–3.6 GiB RAM)에 4GB swap + `swappiness`(10/20) 영구 등록, `free -h` 검증 | `swap` |
| 2 | [02-docker.md](02-docker.md) | Rocky Linux 8.10 vs Debian 13(trixie) Docker CE + Compose 설치 차이, `docker` 그룹 | `docker` |
| 3 | [03-deploy-stack.md](03-deploy-stack.md) | `mcp-web-stack` 동기화(`.git` 유지), `HIDE_SECRETS=1 bash scripts/bootstrap.sh --with-crawl4ai`, `mem_limit: 4G`·디스크 실측 주의점 | `stack` |
| 4 | [04-tunnel-auth.md](04-tunnel-auth.md) | `cloudflared` Quick Tunnel 한계(SSE 미지원·재시작 시 URL 변경) + `Caddy` Bearer 프록시 구조 | `tunnel` (안내 출력) |
| 5 | [05-gcp-canary.md](05-gcp-canary.md) | GCP `e2-small`·30GB 균형 PD·Debian 13 VM, SSH 메타데이터 키, 온디맨드(정지) 옵션, Secret Manager 옵션 | `gcp` (안내 출력) |
| 6 | [06-ci-secrets.md](06-ci-secrets.md) | `ooMia/mcp-web-stack` GitHub Actions Secrets/Variables 표준 이름과 1-Gateway 단일 배포 | `ci` (안내 출력) |
| 7 | [07-verify.md](07-verify.md) | `/health` 200 · 무인증 401 · Bearer `initialize`/`tools/list`/`search` 200 · `/crawl4ai/md` 200 외부 HTTPS 검증 | `verify` |
| 8 | [08-scripts.md](08-scripts.md) | SSH·토큰 파이프·검증·공개키 추출 보조 스크립트 6개의 목적·입력 환경변수·비밀값 제거 코드·기대 출력 | (문서) |

## 스캐폴딩 스크립트 (`scaffold.sh`)

스크립트는 `ai/playbooks/mcp-web-stack/scaffold.sh`에 있다. 비밀값은 환경변수로만 받고, `--dry-run`은 아무것도 바꾸지 않고 실행 순서만 출력한다.

```bash
# 1) 무엇을 할지 먼저 확인 (호스트를 바꾸지 않음)
bash ai/playbooks/mcp-web-stack/scaffold.sh --all --dry-run

# 2) 단계별 실행: swap → docker → stack → verify
sudo -E bash ai/playbooks/mcp-web-stack/scaffold.sh \
  --modules swap,docker,stack,verify --with-crawl4ai

# 3) 07 verify만 다시 실행 (VM 밖, 검증 환경에서)
MCP_BASE_URL="https://<random>.trycloudflare.com" \
MCP_BEARER_TOKEN="<vault에서 주입된 값>" \
  bash ai/playbooks/mcp-web-stack/scaffold.sh --modules verify

# 4) 안내 모듈만 출력 (tunnel / ci / gcp)
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules tunnel,ci,gcp
```

- `--all`은 `swap,docker,stack,tunnel,ci,gcp,verify` 순서로 돈다.
- `--modules`는 쉼표 구분 목록이며 여러 번 줄 수 있다. 모르는 이름이거나 값이 없으면 종료 코드 2로 멈춘다.
- Linux에서만 돈다. 다른 OS에서는 `verify`와 안내 모듈, `--dry-run`도 시작 전에 종료 코드 3으로 멈춘다. Windows PC에서는 WSL에서 실행한다.
- `--dry-run`은 환경변수·root 권한 없이도 돈다. 실제 실행에서 `swap`·`docker`는 root가 필요하고, `verify`는 `MCP_BASE_URL`과 토큰이 필요하다.
- 토큰은 절대 명령줄 인자나 화면에 출력하지 않는다. `verify`는 `Authorization: Bearer` 헤더로만 보낸다.

### `scaffold.sh`가 03 단계에서 하는 일

1. `$STACK_DIR`(기본 `$HOME/mcp-web-stack`)에 `.git`이 있으면 `git fetch origin main` → `git checkout main` → `git pull --ff-only origin main`.
2. 디렉터리가 없으면 `git clone --branch main <MCP_WEB_STACK_REPO> "$STACK_DIR"`.
3. `.git` 없이 비어 있지 않은 디렉터리면 **멈춘다**(CI의 `git pull --ff-only` 호환을 깨뜨리지 않기 위해). 내용을 옮기거나 지우는 것은 사람이 결정한다.
4. `HIDE_SECRETS=1 bash scripts/bootstrap.sh`( + `--with-crawl4ai`)를 실행한다. 토큰은 stdout에 나오지 않고 `.env`·`.runtime/connection-info.txt`(chmod 600)에만 쓰인다.

## 재사용·부분 수정 방법

- **다른 VM에 그대로 복제:** `01 → 02 → 03 → 04 → 07`. 사전 조건(아웃바운드 443/7844, `~/mcp-web-stack` 경로)만 맞추면 된다.
- **GCP 1-Gateway VM도 함께:** 05를 03 앞뒤에 끼우고 07 검증을 GCP Quick Tunnel URL·토큰(`MCP_BEARER_TOKEN`)으로 한 번 더 돌린다.
- **모듈 하나만 바꿔 다시 실행:** 각 문서 표의 "바꿔 쓰는 곳"과 `scaffold.sh`의 해당 모듈을 같은 값으로 고친다.
  - swap 크기·`swappiness`: `SWAPFILE`, `SWAP_SIZE_GB`, `SWAPPINESS` (01)
  - Crawl4AI 끄기: `--with-crawl4ai` 생략, `WITH_CRAWL4AI=false` (03, 06)
  - 포트·경로·호스트 상수: 코드에 박지 않고 환경변수로 (08)
- **새 호스트를 CI에 추가:** 06의 표준 이름 규칙(`<SCOPE>_<SERVICE>_<ROLE>`, 예: `GCP_GATEWAY_SSH_*`)을 따른다. 새 토큰 이름은 vault에서 겹치지 않게 정한다.
- **플레이북 자체를 고칠 때:** 이 폴더는 `ai/` 안이라 TIL 협업 규칙(§7 허용 경로)을 따른다. 실행 스크립트를 고치면 `bash -n scaffold.sh`와 `--dry-run`을 다시 돌린다.

## 실측 기준선 (2026-12-22)

| 항목 | 모두의AI실험실 (1차) | GCP `one-gateway` (1-Gateway VM) |
| --- | --- | --- |
| OS | Rocky Linux 8.10 (kernel 4.18) | Debian GNU/Linux 13 trixie (kernel 6.12) |
| CPU/RAM | 2 vCPU / MemTotal 3.6 GiB | `e2-small` 2 vCPU(공유) / MemTotal 1.9 GiB |
| swap | 4.0 GiB, `swappiness=20` | 4.0 GiB, `swappiness=10` |
| Docker / Compose | Docker CE 26.1.3 / plugin 2.27.0 | Docker 29.10.2 / Compose v5.8.1 |
| 컨테이너 5개 합 | 약 776 MiB (Crawl4AI 포함) | 약 900 MiB (Crawl4AI 포함) |
| `/` 디스크 | 49G 중 19G 사용(38%) | 30G 중 21G 사용(73%, 여유 7.8G) |
| 첫 빌드 | 기본 스택 먼저 검증 | Playwright Chromium 포함 약 27분, `crawl4ai` 이미지 8.32GB |
| Crawl4AI 없을 때 | 컨테이너 4개 합 약 342 MiB | — |

검증 결과(두 호스트 동일): `GET /health` 200, 무인증 `/mcp`·`/crawl4ai/md` 401, Bearer `initialize` 200(`Web Crawler & Search` 4.2.10, protocol `2025-06-18`), `tools/list` 200(`crawl`, `crawl_site`, `search`), `search` 200(결과 10건), Bearer `/crawl4ai/md` 200(`success: true`).

## 실패/복구 체크리스트

| 증상 | 점검 | 복구 |
| --- | --- | --- |
| SSH가 `Permission denied (publickey)` | 공개키가 VM의 `authorized_keys`(또는 GCP 메타데이터 `ssh-keys`)에 있는지 | `08`의 공개키 추출 스크립트로 공개키·지문을 확인해 등록한다. 개인키는 출력·커밋하지 않는다 |
| `docker: permission denied` | `id -nG "$USER"`에 `docker`가 있는지 | `usermod -aG docker "$USER"` 후 재로그인(`newgrp docker`) 또는 `sudo` |
| `bootstrap.sh`: `'docker compose'(Compose v2, 2.24+) is required` | `docker compose version` | 02 모듈의 공식 저장소에서 `docker-compose-plugin` 설치 |
| `bootstrap.sh`: RAM < 4GB 경고 | `free -h` | 01 모듈 swap 추가. 경고는 비차단이며, 이 환경에서는 4GB swap으로 기동했다 |
| 60초 안에 `trycloudflare.com` URL이 안 나옴 | 아웃바운드 443/7844, `docker compose logs --tail 40 cloudflared` | 방화벽·NAT 확인 후 `bash scripts/bootstrap.sh --print-guide` |
| 어제 되던 엔드포인트가 404/갱신 실패 | `cloudflared` 재시작 여부 | Quick Tunnel URL은 재시작마다 바뀐다. `--print-guide`로 새 URL 확인 후 하네스 설정 갱신 |
| 모든 API가 401 | 토큰이 바뀌었거나 다른 호스트 토큰인지 | `--print-guide`로 확인한 토큰을 vault·하네스에 반영. 401에 `WWW-Authenticate`는 의도적으로 없다 |
| 컨테이너가 `OOMKilled` | `docker inspect`·`free -h`·`swapon --show` | 01 swap 확인, 다른 컨테이너 내리기, `crawl4ai` limits 확인(03) |
| 디스크 사용률 80% 초과 | `df -h /`, `docker system df` | `crawl4ai` 이미지가 8.32GB다. 안 쓰는 이미지·빌드 캐시 정리 또는 디스크 증설 |
| CI 배포가 `GCP SSH Secrets 미설정` notice로 실패 | 06의 Secrets 표 | `ooMia/mcp-web-stack` → Settings → Secrets and variables → Actions에 등록 |
| CI `git pull --ff-only` 실패 | VM의 `~/mcp-web-stack/.git` 상태 | `.git`을 유지한 채 동기화하거나 다시 clone한다(03) |
| GCP VM 재시작 후 SSH·터널 불가 | 인스턴스 상태·새 외부 IP·새 터널 URL | `GCP_GATEWAY_SSH_HOST` Secret 갱신, `--print-guide`로 새 URL 확인(05) |

## 로드맵

- **n8n Community Edition 로컬 재현 가이드** — 별도 후속 PR 예정(이 플레이북에는 포함하지 않음). 라이선스 경계(n8n SUL)는 `mcp-web-stack` README의 안내를 따른다.

## 관련 자료

- 소스 저장소(비공개): `ooMia/mcp-web-stack` — `README.md`, `docs/CLIENT_SETUP.md`, `scripts/bootstrap.sh`, `.github/workflows/deploy.yml`, `caddy/Caddyfile`, `docker-compose.yml`
- [Cloudflare Quick Tunnels 한계](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
- [Crawl4AI Self-Hosting](https://docs.crawl4ai.com/core/self-hosting/)
- [FastMCP settings](https://gofastmcp.com/docs/more/settings)
- [Docker Engine 설치: Debian](https://docs.docker.com/engine/install/debian/) · [RHEL 계열](https://docs.docker.com/engine/install/rhel/) · [CentOS](https://docs.docker.com/engine/install/centos/)
- [GCP Secret Manager 가격(Always Free)](https://cloud.google.com/secret-manager/pricing)
- [GCP 인스턴스 중지·종료(`TERMINATED`) 개요](https://docs.cloud.google.com/compute/docs/instances/suspend-stop-reset-instances-overview)
