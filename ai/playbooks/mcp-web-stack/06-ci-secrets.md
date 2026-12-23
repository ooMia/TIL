# 06. GitHub Actions Secrets/Variables (`ooMia/mcp-web-stack`)

[← 이전: 05-gcp-canary.md](05-gcp-canary.md) · [진입점 README](README.md) · [다음: 07-verify.md →](07-verify.md)

**목표:** `.github/workflows/deploy.yml`이 쓰는 Secret/Variable 이름과 역할을 익히고, GCP 게이트웨이 VM에 **표준 이름**으로 배포한다. 값은 `ooMia/mcp-web-stack` 저장소의 Settings → Secrets and variables → Actions 화면에만 등록한다.

> 이름은 [`ai/VAULT_NAMING.md`](../../VAULT_NAMING.md)의 `<SCOPE>_<SERVICE>_<ROLE>` 표준 이름을 쓴다. 옛 이름(`SSH_*`, `GCP_SSH_*`, `REPO_TOKEN`)은 쓰지 않는다.
> 이 문서에는 값이 없다. 이름·역할만 적고, 실제 값은 GitHub Actions Secrets 또는 vault에만 둔다.

## 워크플로 트리거

| 트리거 | 동작 |
| --- | --- |
| `workflow_dispatch` | `deploy-gcp` job 하나가 실행되어 GCP 게이트웨이 VM에 배포한다 |

- 워크플로 파일은 `deploy.yml`, job 이름은 `deploy-gcp`이며 `permissions: contents: read`·`concurrency: mcp-web-stack-deploy`(cancel-in-progress: false)로 배포가 겹치지 않게 한다.
- 단계는 ① checkout(`ooMia/TIL`의 `ai/playbooks/mcp-web-stack/scripts`만 sparse) → ② **Check required secrets**([`check-gcp-gateway-ssh-secrets.sh`](scripts/check-gcp-gateway-ssh-secrets.sh)) → ③ **Deploy over SSH**([`deploy-gcp-gateway.sh`](scripts/deploy-gcp-gateway.sh) + [`remote-bootstrap.sh`](scripts/remote-bootstrap.sh)) → ④ Summary 순서다.
- 이전의 `deploy-moduai`·자동 fallback(`GCP_FALLBACK_ENABLED`)·`target` 입력은 없다. 1차 VM과 GCP VM을 나누던 이중 배포는 1-Gateway GCP VM 하나로 합쳐졌다.

## GitHub Actions Secrets (Settings → Secrets and variables → Actions → **Secrets**)

| Secret (표준 이름) | 필수 | 설명 |
| --- | --- | --- |
| `GCP_GATEWAY_SSH_HOST` | 예 | GCP 게이트웨이 VM SSH 호스트(외부 IP 또는 DNS 이름) |
| `GCP_GATEWAY_SSH_USER` | 예 | GCP 게이트웨이 VM SSH 사용자 |
| `GCP_GATEWAY_SSH_PORT` | 아니오 | SSH 포트. 비면 기본 `22` (guard 단계가 1–65535 범위를 검증해 `ssh_port`로 넘긴다) |
| `GCP_GATEWAY_SSH_PRIVATE_KEY` | 예 | 배포 전용 SSH 개인키 **PEM 원문**(여러 줄). base64 한 줄이 아니다 |
| `GCP_GATEWAY_REPO_TOKEN` | 아니오 | 비공개 저장소 `git clone/pull` 토큰. 비면 워크플로의 `GITHUB_TOKEN`(`contents: read`) |

## GitHub Actions Variables (같은 화면의 **Variables** 탭)

| Variable | 값 | 설명 |
| --- | --- | --- |
| `GCP_GATEWAY_SSH_KNOWN_HOSTS` | `known_hosts` 한 줄 | 선택. 호스트 키를 미리 고정한다. 비면 `ssh-keyscan`으로 받는다 |
| `DEPLOY_REPO_SLUG` | `ooMia/mcp-web-stack` | 선택. 배포 대상 저장소 슬러그(`owner/name`). 기본값은 워크플로에 박혀 있다 |
| `WITH_CRAWL4AI` | `true` | 선택. `true`이면 원격에서 `bootstrap.sh --with-crawl4ai`를 실행한다 |

## 옛 이름 → 표준 이름

| 옛 이름 | 표준 이름 | 비고 |
| --- | --- | --- |
| `GCP_SSH_HOST` | `GCP_GATEWAY_SSH_HOST` | 이름만 변경 |
| `GCP_SSH_USER` | `GCP_GATEWAY_SSH_USER` | 이름만 변경 |
| `GCP_SSH_PORT` | `GCP_GATEWAY_SSH_PORT` | 이름만 변경 |
| `GCP_SSH_PRIVATE_KEY` | `GCP_GATEWAY_SSH_PRIVATE_KEY` | 이름만 변경 |
| `REPO_TOKEN` | `GCP_GATEWAY_REPO_TOKEN` | 이름만 변경 |
| `SSH_HOST`·`SSH_USER`·`SSH_PORT`·`SSH_PRIVATE_KEY` | (없음) | 1차 VM 전용이던 이름. 1-Gateway GCP VM 하나로 통합되어 이 워크플로에서 더 이상 쓰지 않는다 |
| `GCP_FALLBACK_ENABLED` | (없음) | 이중 배포 fallback 폐지로 Variable도 없앴다 |

- 이름을 바꿀 때는 [`ai/VAULT_NAMING.md`](../../VAULT_NAMING.md) §4의 4단계(복사 → `==`·길이 검증 → 실호출 확인 → 기존 키 삭제)를 따른다. 옛 이름을 먼저 지우지 않는다.
- vault·`.env`·CI Secrets 모두 같은 표준 이름을 1:1로 쓴다.

## 동시 운영과 canary

- 게이트웨이 VM 한 대만 배포하므로 1차/대체 호스트 동시 운영은 없다. 새 호스트를 canary로 따로 돌려야 하면 별도 워크플로·환경으로 분리하고 같은 표준 이름 규칙(`<SCOPE>_<SERVICE>_<ROLE>`)을 지킨다.
- Quick Tunnel URL은 호스트마다 따로 발급된다. 검증할 때 `MCP_BASE_URL`도 호스트별로 맞춘다.
- 한 번에 한 배포만 돈다(`concurrency: mcp-web-stack-deploy`). 배포가 끝난 뒤 `~/mcp-web-stack/.runtime/connection-info.txt`(chmod 600)와 `bash scripts/bootstrap.sh --print-guide`로 엔드포인트를 확인한다.

## 워크플로가 비밀값을 다루는 방식

- **guard**([`check-gcp-gateway-ssh-secrets.sh`](scripts/check-gcp-gateway-ssh-secrets.sh)): 필수 Secrets(`GCP_GATEWAY_SSH_HOST`·`GCP_GATEWAY_SSH_USER`·`GCP_GATEWAY_SSH_PRIVATE_KEY`)를 확인하고 `GCP_GATEWAY_SSH_PORT`(기본 22)를 1–65535로 검증해 `GITHUB_OUTPUT`에 `ssh_port`를 쓴다. 값은 출력하지 않는다.
- **SSH 키**: `deploy-gcp-gateway.sh`가 `umask 077` 임시 폴더에 `0600` 파일로 쓰고 trap으로 지운다(`ssh -i <임시 파일>`). 키 원문은 로그·명령줄 인자에 남지 않는다.
- **호스트 키**: `vars.GCP_GATEWAY_SSH_KNOWN_HOSTS`가 있으면 그대로 쓰고, 없으면 `ssh-keyscan -p <port> -T 10`으로 받는다. `StrictHostKeyChecking=yes` + 전용 `UserKnownHostsFile`로 고정한다.
- **저장소 토큰**: `GCP_GATEWAY_REPO_TOKEN`은 SSH 표준입력 첫 줄로만 보낸다(명령줄·로그에 남기지 않음). 원격 `git`은 임시 `GIT_ASKPASS` 스크립트(`0700`, trap으로 삭제)로 인증하고 `GIT_TERMINAL_PROMPT=0`을 건다.
- 원격 스크립트(`remote-bootstrap.sh`)는 `HIDE_SECRETS=1 bash scripts/bootstrap.sh [--with-crawl4ai]`를 호출해 토큰을 Actions 로그에 출력하지 않는다.
- `concurrency: mcp-web-stack-deploy`(cancel-in-progress: false)로 배포가 겹치지 않게 한다.

## 필수 Secrets가 없을 때

guard 단계가 빠진 이름을 나열해 Job Summary와 `::notice::`에 안내를 남기고 그 job을 실패 처리한다. 이 설계 덕분에 "아직 설정하지 않음"과 실제 배포 오류가 구분된다.

```text
누락된 Secrets: `GCP_GATEWAY_SSH_HOST` `GCP_GATEWAY_SSH_USER` `GCP_GATEWAY_SSH_PRIVATE_KEY`
::notice title=GCP SSH Secrets 미설정::...
```

- 실패한 것처럼 보여도 설정 안내가 요지이니 Actions 로그의 Summary를 먼저 읽는다.
- `GCP_GATEWAY_SSH_PORT`가 숫자가 아니거나 범위를 벗어나면 `GCP_GATEWAY_SSH_PORT 형식 오류`로 exit 1이다.

## 등록·확인 절차

1. `ooMia/mcp-web-stack` → Settings → Secrets and variables → Actions.
2. **Secrets** 탭에서 위 표의 `GCP_GATEWAY_SSH_*`와 `GCP_GATEWAY_REPO_TOKEN`(선택)을 등록한다. PEM 원문을 붙여넣는다(base64 한 줄 아님). 공개키는 게이트웨이 VM의 `authorized_keys`(또는 GCP 메타데이터 `ssh-keys`)에 먼저 등록돼 있어야 한다.
3. **Variables** 탭에서 `WITH_CRAWL4AI=true`(선택), `GCP_GATEWAY_SSH_KNOWN_HOSTS`(선택), `DEPLOY_REPO_SLUG`(선택)를 만든다.
4. `gh workflow run deploy.yml -R ooMia/mcp-web-stack` 또는 Actions 탭의 **Run workflow**로 실행한다.
5. Actions 탭에서 `deploy-gcp` 결과를 확인하고, 원격에서는 `~/mcp-web-stack/.runtime/connection-info.txt`(600)와 `bash scripts/bootstrap.sh --print-guide`로 URL을 확인한다. Actions 로그에는 토큰이 없어야 한다.

```bash
gh run list -R ooMia/mcp-web-stack --workflow deploy.yml --limit 5
gh run view <run-id> -R ooMia/mcp-web-stack --log-failed
gh secret list -R ooMia/mcp-web-stack        # 이름·갱신 시각만 (값은 볼 수 없다)
```

## `scaffold.sh` 안내 모듈

```bash
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules ci
```

Secret/Variable 목록과 트리거 표를 출력만 한다.

## 바꿔 쓰는 곳

| 값 | 설명 |
| --- | --- |
| Secret 접두사/이름 | `GCP_GATEWAY_SSH_HOST`·`GCP_GATEWAY_SSH_USER`·`GCP_GATEWAY_SSH_PORT`·`GCP_GATEWAY_SSH_PRIVATE_KEY`·`GCP_GATEWAY_REPO_TOKEN` (표준 이름 고정) |
| `GCP_GATEWAY_SSH_KNOWN_HOSTS` | 호스트 키를 미리 고정하는 Variable. 비면 `ssh-keyscan` |
| `DEPLOY_REPO_SLUG` / `WITH_CRAWL4AI` | Variable(`vars`)로만 참조됨. 기본 저장소 슬러그는 `ooMia/mcp-web-stack` |

## 주의

- GitHub Actions Secrets는 UI에서 값을 다시 볼 수 없다. 토큰 회전·키 교체 후에는 반드시 새 값으로 덮어쓴다.
- `GCP_GATEWAY_SSH_PRIVATE_KEY`에 base64 한 줄을 넣으면 `printf '%s\n'`이 파일에 그대로 써서 SSH 키 로드에 실패한다. 멀티라인 PEM 원문을 넣는다.
- 이 워크플로는 TIL과 별개인 `ooMia/mcp-web-stack` 저장소의 것이다. TIL 저장소 Secrets에 넣지 않는다.
- CI 배포 스크립트의 동작·테스트는 [08-scripts.md](08-scripts.md)에, 게이트웨이 VM 접속·복구는 [one-gateway-recovery RUNBOOK](../one-gateway-recovery/RUNBOOK.md)에 있다.

[← 이전: 05-gcp-canary.md](05-gcp-canary.md) · [진입점 README](README.md) · [다음: 07-verify.md →](07-verify.md)
