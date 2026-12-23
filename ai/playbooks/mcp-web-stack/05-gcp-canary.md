# 05. GCP 1-Gateway VM (`one-gateway` 예시)

[← 이전: 04-tunnel-auth.md](04-tunnel-auth.md) · [진입점 README](README.md) · [다음: 06-ci-secrets.md →](06-ci-secrets.md)

**목표:** GCP 1-Gateway VM(`one-gateway` 예시)에 같은 `mcp-web-stack`을 올린다. 이 문서는 VM 사양·SSH 키 등록·비용을 줄이는 온디맨드 옵션·비밀값 관리 옵션(Secret Manager)을 함께 다룬다.

## 실측 사양 (2026-12-22)

| 항목 | 값 |
| --- | --- |
| 인스턴스 | `one-gateway`, `e2-small` (2 vCPU 공유, 2 GB RAM / 실측 MemTotal 1.9 GiB) |
| 부팅 디스크 | 30GB 균형 영구 디스크(balanced PD) |
| OS | Debian GNU/Linux 13 (trixie), `DEBIAN_VERSION_FULL=13.8`, kernel `6.12.121+deb13-cloud-amd64` |
| 예시 존 | `asia-northeast3-a` (서울) |
| 예상 비용 | 서울 리전 상시 구동 기준 월 약 **US$15.23** (VM+디스크 추정. 연결 외부 IPv4 요금은 별도로 `$0.005/시간` ≈ `$3.65/월`. 환율·존·할인에 따라 달라짐) |
| 배포 경로 | `/home/<SSH_USER>/mcp-web-stack` (`~/mcp-web-stack`, CI `deploy.yml`의 `${HOME}/mcp-web-stack`과 일치) |
| swap | 4GB (`swappiness=10`) — 01 모듈 |
| Docker | Docker 29.10.2 / Compose v5.8.1 — 02 모듈 |
| 컨테이너 5개 | 약 900 MiB (crawl4ai 536.4 포함) |
| `/` 디스크 | 30G 중 21G 사용(73%, 여유 7.8G), `crawl4ai` 이미지 8.32GB |
| 첫 빌드 | Playwright Chromium 포함 약 27분 |

- 참고 가격 문서: [VM 인스턴스 가격](https://cloud.google.com/compute/vm-instance-pricing) · [디스크 가격](https://cloud.google.com/compute/disks-image-pricing)
- `e2-small`은 Crawl4AI 공식 권장(4GB RAM)보다 작다. 01 모듈의 4GB swap으로 기동했고, 안정적 상시 운영이 필요하면 `e2-medium`(4GB)을 검토한다. GCP 무료 크레딧은 소진·만료될 수 있으니 예산 알림을 건다.

## 1. VM 생성 (gcloud 예시)

값은 환경변수로만 넘기고, 프로젝트 ID·계정 값은 문서에 적지 않는다.

```bash
PROJECT_ID="<gcp-project-id>"
INSTANCE="one-gateway"
ZONE="asia-northeast3-a"
VM_USER="<ssh-user>"

gcloud compute instances create "$INSTANCE" \
  --project "$PROJECT_ID" \
  --zone "$ZONE" \
  --machine-type e2-small \
  --boot-disk-size 30GB \
  --boot-disk-type pd-balanced \
  --image-family debian-13 --image-project debian-cloud \
  --metadata enable-oslogin=FALSE \
  --tags one-gateway
```

- 인바운드 80/443 방화벽 규칙은 필요 없다(Quick Tunnel이 아웃바운드로 연결). SSH 22는 본인 IP로 제한하는 방화벽 규칙을 두는 것을 권장한다.
- 이미지 패밀리 이름은 `gcloud compute images list --filter="name~debian-13"`로 확인한다.
- 이후 01(swap, `SWAPPINESS=10`) → 02(Debian) → 03(`~/mcp-web-stack`, `--with-crawl4ai`) → 07 검증 순서로 진행한다.

## 2. SSH 메타데이터 공개키 등록

GCP VM에는 `~/.ssh/authorized_keys`를 직접 편집하는 대신 인스턴스 메타데이터 `ssh-keys`로 공개키를 등록할 수 있다. 한 줄은 `<user>:<공개키> <주석>` 형식이다.

```bash
PROJECT_ID="<gcp-project-id>"
INSTANCE="one-gateway"
ZONE="asia-northeast3-a"
VM_USER="<ssh-user>"

# 08 문서의 moduai_pubkey.py로 공개키 한 줄만 꺼낸다 (개인키는 출력·저장하지 않는다)
PUBKEY_LINE="$(python3 moduai_pubkey.py | sed -n 's/^PUBKEY_LINE=//p')"
gcloud compute instances add-metadata "$INSTANCE" --project "$PROJECT_ID" --zone "$ZONE" \
  --metadata="ssh-keys=${VM_USER}:${PUBKEY_LINE}"
```

- `moduai_pubkey.py`(RSA 키 전용)는 환경변수 `MODUAI_SSH_KEY_B64`를 메모리에서만 디코딩해 `PUBKEY_LINE=`, `PUBKEY_TYPE=`, `BITS=`, `SHA256_FP=`, `MD5_FP=`를 출력한다. 공개키·지문은 비밀값이 아니지만, TIL에는 적지 않는다.
- GCP 1-Gateway VM 단일 호스트이므로 GitHub Secret은 표준 이름 `GCP_GATEWAY_SSH_PRIVATE_KEY` 하나만 쓴다. 공개키는 이 VM의 `authorized_keys`(또는 메타데이터 `ssh-keys`)에 등록돼 있어야 한다.
- 초기 1회는 비밀번호 인증(또는 콘솔)으로 들어가 공개키를 등록·검증한다. 이 환경에서는 공개키 전용(`auth_publickey`) 인증과 `ssh_exec.py` 키 인증이 모두 성공했다(공개키 등록 후). 비밀번호용 secret은 공개키 등록이 끝나면 쓰지 않는다.
- 개인키 원문·base64 값은 GitHub Secret에 넣을 때만 쓰고, 문서·로그·커밋에는 남기지 않는다.

## 3. 비용 옵션 A — 배포 전용 온디맨드 VM (정지 시 컴퓨트 $0)

이 VM을 배포·검증할 때만 켜고 평소에 꺼 두는 방식이다.

- 인스턴스를 중지하면 상태가 `TERMINATED`가 된다. [공식 문서: 인스턴스 중지·종료 개요](https://docs.cloud.google.com/compute/docs/instances/suspend-stop-reset-instances-overview)에 따라 **vCPU·RAM 요금은 과금되지 않고($0)** 디스크 등 연결된 리소스만 과금된다.
- 30GB 균형 PD는 대략 **월 $3** 수준으로 지속 과금된다(디스크 가격 문서 기준, 존·유형에 따라 다름).
- 정지·재시작 시 **임시 외부 IP는 해제되고, 다시 켤 때 새 IP가 붙는다.** 그만큼 다음 두 값을 갱신해야 한다.
  1. GitHub Actions Secret `GCP_GATEWAY_SSH_HOST` (새 외부 IP 또는 DNS 이름)
  2. Quick Tunnel URL — VM 부팅 후 `docker compose` 컨테이너가 다시 뜨면 `cloudflared`가 새 URL을 만든다. `bash scripts/bootstrap.sh --print-guide`로 확인.
- 배포할 때만: `gcloud compute instances start "$INSTANCE" --zone "$ZONE"` → SSH/배포 → 검증 → `gcloud compute instances stop ...` → 상태 `TERMINATED` 확인.
- 주의: 정지했다고 과금이 사라지는 것은 아니다(디스크·고정 IP 등은 계속). 여전히 비용이 드는 작업이므로, 사용 정책은 리포 주인이 정한다.

## 4. 비밀값 옵션 B — GCP Secret Manager

GCP 안에서 토큰·키를 관리·주입하려면 Secret Manager를 쓸 수 있다. [Secret Manager 가격 문서](https://cloud.google.com/secret-manager/pricing)의 Always Free 한도는 월 기준 **활성 시크릿 버전 6개 · 접근 작업(access operations) 10,000회 · 로테이션 알림 3회**다.

- 이번 작업의 초기 구성은 Secret Manager를 쓰지 않고 **로컬 vault**(단일 `MCP_BEARER_TOKEN`)와 VM `.env`(chmod 600)만 썼다. Secret Manager는 팀/CI 공유나 감사 로그가 필요할 때 켜는 선택지다.
- 쓸 때의 이름 예: `mcp-web-stack-bearer-gcp`, `mcp-web-stack-bearer-moduai`. 저장소에는 이름만 적는다.
- 조회한 값을 stdout으로 출력하지 말고 파이프·환경변수로 바로 넘긴다(08의 `gcp_token_pipe.py`와 같은 원칙). 무료 한도를 넘지 않도록 접근 빈도를 보도록, 가능하면 VM 로컬 `.env`를 우선한다.

```bash
PROJECT_ID="<gcp-project-id>"

# 진입 예 (값을 화면에 출력하지 않는다)
printf '%s' "$(gcloud secrets versions access latest --secret=<secret-name> --project "$PROJECT_ID")"
```

## 5. `deploy.yml`의 GCP SSH 메모

- 워크플로는 표준 이름 Secret `GCP_GATEWAY_SSH_PRIVATE_KEY`를 읽는다. 값이 비어 있으면 guard 단계에서 누락으로 실패한다.
- SSH 키는 **여러 줄 PEM 원문**을 넣는다(base64 한 줄 문자열이 아님). `deploy-gcp-gateway.sh`가 `printf '%s\n' "$GCP_GATEWAY_SSH_PRIVATE_KEY"`로 임시 `0600` 파일을 만들기 때문이다.
- `GCP_GATEWAY_SSH_HOST`·`GCP_GATEWAY_SSH_USER`·`GCP_GATEWAY_SSH_PORT`·`GCP_GATEWAY_SSH_PRIVATE_KEY`·`GCP_GATEWAY_REPO_TOKEN`은 Secret, `GCP_GATEWAY_SSH_KNOWN_HOSTS`·`DEPLOY_REPO_SLUG`·`WITH_CRAWL4AI`는 Variable(`vars`)이다(06 모듈).

## `scaffold.sh` 안내 모듈

```bash
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules gcp
```

설치를 하지 않고 이 문서의 사양·비용·키 등록 요약을 출력한다.

## 바꿔 쓰는 곳

| 값 | 설명 |
| --- | --- |
| 인스턴스 이름·존·머신 타입 | 예: `one-gateway`, `asia-northeast3-a`, `e2-small` |
| `SWAP_SIZE_GB`, `SWAPPINESS` | 4GB, 10 (01) |
| GitHub Secrets | `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PORT`(기본 22), `GCP_GATEWAY_SSH_PRIVATE_KEY`, `GCP_GATEWAY_REPO_TOKEN`(선택) |
| GitHub Variables | `GCP_GATEWAY_SSH_KNOWN_HOSTS`, `DEPLOY_REPO_SLUG`, `WITH_CRAWL4AI` (06) |
| 로컬 vault | `MCP_BEARER_TOKEN` (07 검증) |

[← 이전: 04-tunnel-auth.md](04-tunnel-auth.md) · [진입점 README](README.md) · [다음: 06-ci-secrets.md →](06-ci-secrets.md)
