# 06. GitHub Actions Secrets/Variables 분리 (`oomia/mcp-web-stack`)

[← 이전: 05-gcp-canary.md](05-gcp-canary.md) · [진입점 README](README.md) · [다음: 07-verify.md →](07-verify.md)

**목표:** `.github/workflows/deploy.yml`이 쓰는 Secret/Variable 이름과 역할을 익히고, 1차 VM(`MODUAI`=모두의AI실험실)과 GCP canary를 동시에 또는 fallback으로 운영한다. 값은 `oomia/mcp-web-stack` 저장소의 Settings → Secrets and variables → Actions 화면에만 등록한다.

## 워크플로 트리거

| 트리거 | 동작 |
| --- | --- |
| `push` (`main`) | `deploy-moduai` 실행 → 실패하고 `vars.GCP_FALLBACK_ENABLED == 'true'`이면 `deploy-gcp`로 이어서 실행 |
| `workflow_dispatch`, `target=moduai` | `deploy-moduai` 실행(실패 시 위와 같은 fallback 조건) |
| `workflow_dispatch`, `target=gcp` | `deploy-moduai`는 건너뛰고 `deploy-gcp`만 실행 |
| input `with_crawl4ai=true` | 원격에서 `bootstrap.sh --with-crawl4ai` 실행(또는 `vars.WITH_CRAWL4AI == 'true'`) |

## GitHub Actions Secrets (Settings → Secrets and variables → Actions → **Secrets**)

| Secret | 대상 | 필수 | 설명 |
| --- | --- | --- | --- |
| `SSH_HOST` | 모두의AI실험실 (`moduai`) | 예 | 1차 VM SSH 호스트 |
| `SSH_USER` | `moduai` | 예 | 1차 VM SSH 사용자 |
| `SSH_PORT` | `moduai` | 아니오 | 기본 22 |
| `SSH_PRIVATE_KEY` | `moduai` | 예 | 배포 전용 SSH 개인키 **PEM 원문**(여러 줄) |
| `GCP_SSH_HOST` | GCP (`gcp`) | GCP 배포 시 | GCP VM 외부 IP/호스트 |
| `GCP_SSH_USER` | `gcp` | GCP 배포 시 | GCP VM SSH 사용자 |
| `GCP_SSH_PORT` | `gcp` | 아니오 | 기본 22 |
| `GCP_SSH_PRIVATE_KEY` | `gcp` | GCP 배포 시 | GCP 배포 전용 SSH 개인키 PEM 원문 (`SSH_PRIVATE_KEY`로 자동 대체되지 않음) |
| `REPO_TOKEN` | 공통 | 아니오 | 비공개 저장소 `git clone/pull` 토큰. 없으면 워크플로의 `GITHUB_TOKEN`(`contents: read`) |

## GitHub Actions Variables (같은 화면의 **Variables** 탭)

| Variable | 값 | 설명 |
| --- | --- | --- |
| `GCP_FALLBACK_ENABLED` | `true` | 1차 VM 배포가 실패할 때 `deploy-gcp` 자동 실행. Secret이 아니라 Variable(`vars`)임 |
| `WITH_CRAWL4AI` | `true` | `push`·수동 배포에서도 Crawl4AI 프로필 기본 활성화 |

## 이름 규칙 — `MODUAI` vs `GCP`

- 워크플로는 **1차 VM = 접두사 없는 `SSH_*`**, **GCP = `GCP_SSH_*`**로 나눈다. 새 대상 호스트를 추가할 때도 `<TARGET>_SSH_HOST/USER/PORT/PRIVATE_KEY` 규칙을 따른다.
- 로컬 vault의 토큰 이름도 호스트별로 나눈다: 1차 VM `MCP_BEARER_TOKEN`, GCP `MCP_BEARER_TOKEN_GCP`.
- Quick Tunnel URL은 호스트마다 따로 발급된다. 검증할 때 `MCP_BASE_URL`도 호스트별로 맞춘다.

## 동시 운영과 canary/fallback

- **동시 운영:** 두 VM은 서로 다른 GitHub Secrets·토큰·Tunnel URL을 쓰므로 같은 시각에 둘 다 떠 있을 수 있다. `workflow_dispatch`에서 `target=gcp`로 GCP만 따로 배포·검증(canary)할 수 있고, `target=moduai`로 1차만 돌릴 수 있다.
- **자동 fallback:** `push` 또는 `target=moduai` 배포가 실패하면(필수 Secrets 누락 포함) `GCP_FALLBACK_ENABLED=true`일 때 `deploy-gcp`가 실행된다. `deploy-gcp`는 `needs: deploy-moduai` + `always()` 조건이다.
- **주의:** 1차 VM의 `cloudflared`가 재시작되면 1차 URL만 바뀌고 GCP URL은 그대로다. 반대도 마찬가지.

## 워크플로가 비밀값을 다루는 방식

- SSH 키를 `install -d -m 700 ~/.ssh` 아래 `0600` 파일로 쓰고, `ssh-keyscan`으로 호스트 키를 받아 `StrictHostKeyChecking=yes` + 전용 `known_hosts` 파일로 고정한다.
- 원격 스크립트는 stdin으로 보낸다. `REPO_TOKEN`은 **stdin 첫 줄**로만 전달하고 명령줄·로그에 남기지 않는다.
- 원격 `git`은 임시 `GIT_ASKPASS` 스크립트(`0700`, trap으로 삭제)로 인증한다. `GIT_TERMINAL_PROMPT=0`.
- `HIDE_SECRETS=1 bash scripts/bootstrap.sh [--with-crawl4ai]`를 호출해 토큰을 Actions 로그에 출력하지 않는다.
- `concurrency: mcp-web-stack-deploy`(cancel-in-progress: false)로 배포가 겹치지 않게 한다.

## 필수 Secrets가 없을 때

guard 단계가 빠진 이름을 나열해 Job Summary와 `::notice::`에 안내를 남기고 그 job을 실패 처리한다. 이 설계 덕분에 "아직 설정하지 않음"과 실제 배포 오류가 구분되고, `GCP_FALLBACK_ENABLED=true`이면 GCP로 넘어간다.

- 실패한 것처럼 보여도 설정 안내가 요지이니 Actions 로그의 Summary를 먼저 읽는다.
- GCP도 Secrets가 없으면 같은 방식으로 건너뛴다.

## 등록·확인 절차

1. `oomia/mcp-web-stack` → Settings → Secrets and variables → Actions.
2. **Secrets** 탭에서 위 표의 `SSH_*`(및 GCP를 쓸 때 `GCP_SSH_*`)를 등록한다. PEM 원문을 붙여넣는다(base64 한 줄 아님). 공개키는 각 VM의 `authorized_keys`(또는 GCP 메타데이터 `ssh-keys`)에 먼저 등록돼 있어야 한다.
3. **Variables** 탭에서 `GCP_FALLBACK_ENABLED=true`, `WITH_CRAWL4AI=true`를 만든다.
4. `main`에 push하거나 `workflow_dispatch`(`target=moduai` 또는 `gcp`, `with_crawl4ai=true`)로 실행한다.
5. Actions 탭에서 `deploy` 워크플로 결과를 확인하고, 원격에서는 `~/mcp-web-stack/.runtime/connection-info.txt`(600)와 `bash scripts/bootstrap.sh --print-guide`로 URL을 확인한다. Actions 로그에는 토큰이 없어야 한다.

```bash
gh run list -R oomia/mcp-web-stack --workflow deploy.yml --limit 5
gh run view <run-id> -R oomia/mcp-web-stack --log-failed
```

## `scaffold.sh` 안내 모듈

```bash
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules ci
```

Secret/Variable 목록과 트리거 표를 출력만 한다.

## 바꿔 쓰는 곳

| 값 | 설명 |
| --- | --- |
| Secret 접두사 | 1차 VM `SSH_*`, GCP `GCP_SSH_*`. 새 호스트는 규칙을 정해 추가한다 |
| `REPO_TOKEN` | 비공개 저장소 접근용. 토큰 권한 최소화 |
| `GCP_FALLBACK_ENABLED` / `WITH_CRAWL4AI` | Variable(`vars`)로만 참조됨 |

## 주의

- GitHub Actions Secrets는 UI에서 값을 다시 볼 수 없다. 토큰 회전·키 교체 후에는 반드시 새 값으로 덮어쓴다.
- `SSH_PRIVATE_KEY`/`GCP_SSH_PRIVATE_KEY`에 base64 한 줄을 넣으면 `printf '%s\n'`이 파일에 그대로 써서 SSH 키 로드에 실패한다. 멀티라인 PEM 원문을 넣는다.
- 이 워크플로는 2026-12-22 기준 TIL과 별개인 `oomia/mcp-web-stack` 저장소의 것이다. TIL 저장소 Secrets에 넣지 않는다.

[← 이전: 05-gcp-canary.md](05-gcp-canary.md) · [진입점 README](README.md) · [다음: 07-verify.md →](07-verify.md)
