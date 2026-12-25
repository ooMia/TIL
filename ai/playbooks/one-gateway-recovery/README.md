# 1-Gateway 복구 중심 플레이북 (Terraform + Docker Compose + Caddy)

작은 서비스 100개 이상을 혼자 저비용으로 운영한다는 전제 아래, **언제든 게이트웨이 VM 이 죽을 수 있다고 보고 5분 안에 복구하는** 1-Gateway 구성을 템플릿·검증기·단위 테스트로 정리한 플레이북이다. 실제 GCP 리소스는 만들지 않으며, 여기의 모든 파일은 `example.com`·`<PROJECT_ID>`·`<VM_PUBLIC_IP>`·`<TIER0_MASTER_TOKEN>` 같은 플레이스홀더만 쓴다.

> 2026-12-23(KST) 작성. `infra/` 템플릿은 복사해서 쓰는 뼈대이고, **실제 도메인·실 IP·계정/프로젝트 ID·비밀값은 절대 이 저장소에 넣지 않는다.** 검증은 `scripts/validate_gateway.py` 와 `scripts/test_validate_gateway.py` 로 재현한다.

## 한눈에 보기

```text
[사용자]
   │  DNS / 기본 DDoS 흡수 / 정적 CDN 캐시 (설정 0, 무료)
   ▼
[Cloudflare 프록시]
   │  HTTPS (고정 외부 IP: <VM_PUBLIC_IP>)
   ▼
[GCP e2-small · Caddy 게이트웨이 1대]  ← Caddyfile 1장에 라우팅·TLS·인증·타임아웃·JSON 로그 집중
   │  docker network: edge
   ├── demo-app:80        /app/*        (예시 업스트림, restart: unless-stopped + healthcheck)
   ├── new-service:8080   /new-service/* (Tier 0 새 서비스 5줄 추가)
   └── ...
```

- **앞단(설정 0)**: Cloudflare 무료 프록시는 DNS, 기본 DDoS 흡수, 정적 CDN 캐시까지만 맡긴다. Workers·복잡한 규칙·라우팅 로직은 두지 않는다.
- **중앙(파일 1개)**: GCP `e2-small` VM 1대의 Caddy 가 라우팅, TLS(ACME 자동), 인증(마스터 Bearer), 구조화 JSON 로깅, 업스트림 타임아웃을 `infra/gateway/Caddyfile` 한 장으로 처리한다.
- **복구 우선**: 설정도 VM 도 언제든 버리고 다시 만들 수 있는 소(cattle)로 취급한다. 사람 손은 `RUNBOOK.md` 의 장애 유형별 5줄로 끝낸다.

## Tier 0 / Tier 1 2계층 정책

| 구분 | 대상 | 인증·비밀값 | 비용 | 적용 방법 |
| --- | --- | --- | --- | --- |
| **Tier 0 (기본)** | 100개 이상의 소형 서비스 전부 | 단일 마스터 토큰(`TIER0_MASTER_TOKEN`)을 `Authorization: Bearer` 로 검사. GCP Secret Manager **미사용** | $0 (Cloudflare 무료 + VM 비용 외 추가 없음) | `Caddyfile` 에 라우트 5줄과 `docker-compose.yml` 에 서비스 5줄 추가 |
| **Tier 1 (예외 승격)** | 소수 핵심 프로젝트만 | 서비스 전용 Service Token / Cloudflare Access + GCP Secret Manager(활성 6버전 무료 한도 내) + 외부 Uptime Check | 무료 한도 안이면 $0, 넘으면 아래 요금표 | `RUNBOOK.md` 5절 절차로 개별 라우트·비밀·모니터링 분리 |

### ADR-001: Tier 0 을 기본으로, Tier 1 은 소수만 승격한다

1. **상태**: 제안(이 플레이북과 함께 도입).
2. **맥락**: 서비스 수가 100개를 넘으면 서비스마다 키·시크릿·모니터링을 두는 운영 부담이 개인 한 명의 유지 가능 범위를 넘는다.
3. **결정**: 기본은 Tier 0(단일 마스터 키, Caddyfile 5줄, Secret Manager 미사용, $0)으로 둔다. 아래 승격 기준을 하나라도 만족하는 소수만 Tier 1 로 올린다.
4. **승격 기준**: (a) 결제·개인정보·계정 복구처럼 유출·중단 피해가 큰 핵심 서비스, (b) 무중단이 계약·수익과 직결되는 서비스, (c) 마스터 키를 여러 외부인과 공유하게 되는 서비스, (d) 장애를 먼저 알아야 하는데 1건 이상 놓친 이력이 있는 서비스.
5. **결과**: 대부분의 서비스는 키 회전·모니터링 없이 5줄로 추가된다. 대신 마스터 키 하나가 Tier 0 전체의 공통 실패점이므로, Tier 0 키는 32자 이상 난수로 만들고 유출 시 전 Tier 0 키를 한 번에 회전한다는 전제를 받아들인다.
6. **비용 근거**: Secret Manager 의 계정 합산 무료 한도는 활성 버전 6개·접근 10,000회·로테이션 알림 3회/월이고, 초과 시 활성 버전당 월 `$0.06` 이다. 100개 서비스에 개별 시크릿을 주면 무료 한도를 바로 넘기므로 Tier 0 은 Secret Manager 를 쓰지 않는다.
7. **재검토 조건**: Tier 0 키 유출 사고, Tier 1 승격 서비스가 6개를 넘어 무료 한도가 소진되는 시점, 또는 Cloudflare 무료 한도 정책이 바뀌는 시점.

### 공식 비용 근거

- **GCP Secret Manager** — [공식 가격 페이지](https://cloud.google.com/secret-manager/pricing) (2026-12-23 확인)
  - 무료 한도(빌링 계정 합산, 매월 초기화): 활성 버전 **6개**, 접근 작업 **10,000회**, 로테이션 알림 **3회**.
  - 초과 요금: 활성 버전당 월 **`$0.06`**, 접근 작업 10,000회당 **`$0.03`**, 로테이션 알림 1회당 **`$0.05`**.
  - 관리 작업(생성·소멸·상태 변경)과 소멸된 버전은 무료. "활성"은 Enabled 또는 Disabled 상태를 뜻하고 위치별로 과금되며 자동 복제 정책은 1개 위치로 계산한다.
- **GCP VPC 고정·임시 외부 IPv4** — [공식 가격 페이지](https://cloud.google.com/vpc/pricing) (2026-12-23 확인)
  - 표준 VM 에 붙어 **사용 중**: 시간당 **`$0.005`** (30일 730시간 기준 약 `$3.65/월`).
  - 예약했지만 **미사용**: 시간당 **`$0.010`** (약 `$7.30/월`). 무료 한도는 계정당 월 1시간이다.
  - VM 이 정지 상태여도 정적 IP 가 VM 에 연결돼 있으면 "사용 중"으로 계산한다. VM 을 지우거나 IP 연결을 끊으면 "미사용"으로 바뀌어 더 비싸진다. 그래서 `terraform apply -replace` 로 VM 을 교체하는 짧은 사이에도 IP 비용은 미사용 요율로 잠깐 올라가고, 교체가 끝나면 다시 사용 중 요율로 돌아간다.
- **e2-small VM 비용**은 Compute Engine 가격 페이지의 리전별 요금을 따르며, 이 플레이북은 수치를 고정하지 않는다(약정·무료 체험·환율에 따라 달라진다). Cloudflare 는 무료 플랜만 쓴다는 전제다.

## Pets vs. Cattle: 장애 유형별 복구 표

| 장애 유형 | 감지 신호 | 복구 동작 | 목표 시간 | 명령 |
| --- | --- | --- | --- | --- |
| 앱 사망 | 컨테이너 종료·`unhealthy` | Docker `restart: unless-stopped` + `healthcheck` 가 자동 재시작 | 수 초 | [RUNBOOK 1절](RUNBOOK.md#1-앱-사망) |
| 설정 꼬임 | 배포 직후 502·설정 오류 | Git `revert` → `docker compose up -d` (Caddyfile 은 `caddy reload`) | 1분 | [RUNBOOK 2절](RUNBOOK.md#2-설정-롤백) |
| VM·디스크 고장 | SSH 불가·부팅 실패 | Terraform `apply -replace=google_compute_instance.gateway` → startup script 로 자동 부활, 고정 IP 유지 | 3–5분 | [RUNBOOK 3절](RUNBOOK.md#3-vm-교체) |
| 신규 서비스 | 새 앱 추가 | `docker-compose.yml` 5줄 + `Caddyfile` 5줄 | 수 분 | [RUNBOOK 4절](RUNBOOK.md#4-신규-서비스-5줄-추가) |
| Tier 1 승격 | 핵심 서비스 분리 | 전용 토큰·Secret Manager·Uptime Check | 별도 작업 | [RUNBOOK 5절](RUNBOOK.md#5-tier-1-승격) |

복구에서 가장 중요한 전제는 **설정·비밀값·인프라 정의가 Git 밖에 흩어지지 않는 것**이다. 단 `infra/.env` 만은 Git 에 넣지 않고 비밀 저장소나 로컬 보관본에 두고, VM 교체 시 `gcloud compute scp` 로 복사한다(3절).

## Terraform vs Docker 역할 구분

| 계층 | 담당 | 하지 않는 일 | 파일 |
| --- | --- | --- | --- |
| Cloudflare 무료 프록시 | DNS 레코드, 기본 DDoS 흡수, 정적 CDN 캐시 | 라우팅 분기, 인증, 서비스별 규칙 | 없음(대시보드 수동, 설정 0) |
| Terraform | VM(`e2-small`), 고정 외부 IP, 방화벽(80/443·SSH 제한), 전용 서비스 계정, 부팅 스크립트 연결 | 컨테이너 상태·설정 내용 관리 | `infra/terraform/*.tf` |
| startup.sh | 부팅 시 Docker 설치, 저장소 clone/pull, `.env` 있으면 `docker compose up -d` | 비밀값 저장·전달(메타데이터에 넣지 않음) | `infra/terraform/startup.sh` |
| Docker Compose | 컨테이너 정의, `restart: unless-stopped`, `healthcheck`, 네트워크·볼륨 | TLS 인증서, 라우팅 규칙 | `infra/gateway/docker-compose.yml` |
| Caddy | 라우팅, TLS/ACME, Tier 0 Bearer 검증, 요청 크기 상한, 업스트림 타임아웃, 구조화 JSON 로그 | 비밀값 보관(환경변수로 주입), 이미지 실행 | `infra/gateway/Caddyfile` |
| Git | 설정의 단일 원본, `revert` 롤백 단위 | 비밀값 | 이 저장소 |

### 설계상 알아둘 점

- **Caddy 레이트리밋**: 배포판 `caddy:2.8-alpine` 이미지에는 `rate_limit` 모듈이 없어 기본 비활성이다. `Caddyfile` 아래쪽에 xcaddy 로 `github.com/mholt/caddy-ratelimit` 를 포함해 빌드했을 때만 켤 수 있는 예시를 주석으로 둔다. 기본 구성은 `request_body { max_size 10MB }` 와 Cloudflare 무료 한도로 보완한다.
- **`/healthz`**: `Caddyfile` 에서 인증 예외로 둔 공개 200 엔드포인트다. Tier 1 Uptime Check 가 부를 수 있지만 응답에 민감한 정보는 넣지 않는다.
- **고정 외부 IP**: VM 을 갈아끼워도 Cloudflare A 레코드를 바꾸지 않기 위해 `google_compute_address` 를 VM 과 분리해 둔다.
- **SSH**: 기본은 IAP TCP 전달 공식 범위(`35.235.240.0/20`)에서만 22 를 허용한다. 운영자 CIDR 로 좁혀도 되지만 `variables.tf` validation 이 `0.0.0.0/0` 을 거부한다.
- **`.env` 복구**: `infra/.env` 는 Git 에 없다. Tier 0 에서는 비밀 저장소나 비밀번호 관리자에 따로 보관하다가 VM 교체 때 3절의 `gcloud compute scp` 로 넣는다. startup.sh 는 `.env` 가 없으면 Docker·저장소까지만 준비하고 안내 문구를 남긴 뒤 종료한다.

## 멀티 VM FinOps 확장: 같은 존 사설 Worker VM + CF Tunnel 입구

VM 을 여러 대로 늘릴 때는 `terraform.tfvars` 에서 **`enable_private_worker = true`** 를 켜면 게이트웨이와 **같은 존(`var.zone`, 기본 `asia-northeast3-a`)**에 **외부 IPv4 없는 사설 Worker VM**(`google_compute_instance.worker`, 기본 이름 `one-gateway-worker`, `e2-small`)이 추가된다. Worker 가 부팅 시 기동할 서비스 compose 폴더는 `worker_compose_dir` 로 지정한다(기본값은 예시용 게이트웨이 compose). 공개 입구는 게이트웨이 1대(Cloudflare 프록시 또는 CF Named Tunnel)만 가지므로 도메인·인증서·방화벽도 1곳에 모인다.

- **외부 IPv4 `$0`**: Worker 의 `network_interface` 에 `access_config` 블록을 두지 않는다. 외부 IPv4 가 붙은 표준 VM 은 사용 중에도 시간당 `$0.005`(약 `$3.65/월`)가 과금되므로(위 "공식 비용 근거" 참고), Worker 를 늘려도 IP 비용은 `$0` 이다.
- **같은 존 사설 IP 트래픽 `$0`**: [GCP VPC 가격](https://cloud.google.com/vpc/pricing)(2026-12-24 확인)상 VM↔VM 내부 IPv4 트래픽은 같은 존 **`$0`**, 다른 존(같은 리전) **`$0.01/GiB`**, 다른 리전(아시아↔아시아) **`$0.08/GiB`** 이다. 그래서 Worker 는 반드시 `var.zone`(게이트웨이와 같은 존)에 둔다. 기본 VPC 의 `default-allow-internal` 이 같은 VPC 사설 IP 통신을 허용하므로, 게이트웨이 Caddy 가 Worker 사설 IP(`10.x.x.x`):포트로 `reverse_proxy` 하도록 `Caddyfile` 한 줄만 늘리면 된다(사용자 지정 VPC·다른 네트워크라면 내부용 방화벽 규칙을 따로 둔다).
- **대역폭 근거**: [Compute Engine 네트워크 대역폭 문서](https://cloud.google.com/compute/docs/network-bandwidth)(2026-12-17 기준)상 `e2-small` 같은 **E2 shared-core 의 최대 egress 는 `2 Gbps`** 다(개인용 MCP·SSE 에는 충분하다). Persistent Disk 쓰기 I/O 와 경합하면 최대 대역폭의 **60% 는 디스크 쓰기, 40% 가 다른 egress** 로 나뉜다.
- **Spot 기본(`worker_spot = true`, FinOps)**: Worker 는 기본으로 Spot(선점형)으로 띄워 비용을 낮춘다. `scheduling` 에서 `provisioning_model = var.worker_spot ? "SPOT" : "STANDARD"`, Spot 이면 `automatic_restart = false`·preemption 시 `STOP`, On-demand(`false`)면 `automatic_restart = true` 로 둔다. Spot 이 회수되면 Docker `restart: unless-stopped` 와 게이트웨이 라우팅이 다시 살려 주고, 급하면 `terraform apply -replace=google_compute_instance.worker[0]` 로 교체한다.
- **IAP SSH 전용**: Worker 의 22 번 포트는 게이트웨이와 같이 `var.ssh_source_ranges`(기본 IAP TCP 전달 공식 범위 `35.235.240.0/20`, `0.0.0.0/0` 은 validation 이 거부)에서만 열고 80/443 같은 외부 포트는 열지 않는다. 외부 IP 가 없어도 `gcloud compute ssh <worker> --zone <zone> --tunnel-through-iap`(output `worker_ssh_command`)로 접속한다.
- **주의 — Cloud NAT 요금**: 사설 Worker 가 외부 인터넷(`docker pull`, GitHub clone, LLM API 호출)에 **직접** 나가야 하면 [Cloud NAT](https://cloud.google.com/nat/pricing)(2026-12-24 확인)가 필요하다. 공인 NAT 는 VM 1대당 **`$0.0014/h`**(32대까지, 32대 초과 시 상한 **`$0.044/h`**) + 처리량 **`$0.045/GiB`** + NAT 가 쓰는 외부 IP **`$0.005/h`** 가 붙어, 외부 IP 하나(`$0.005/h`)보다 훨씬 비싸진다. 외부 호출이 필요 없는 내부 서비스는 **NAT `$0`** 로 두고, 꼭 필요한 이미지 pull·저장소 갱신은 외부 IP 가 있는 게이트웨이 쪽에서 받아 사설 IP 로 넘기는 편이 싸다.
- **CF Tunnel 입구**: 공개 포트(80/443)를 닫고 싶으면 게이트웨이에서 `cloudflared` Named Tunnel 을 돌리고 `ingress` 를 Worker 사설 IP(`http://10.x.x.x:<port>`)로 향한다. 그러면 공개 입구는 터널 하나로 줄고 Worker 는 외부 IP·NAT 없이 유지된다(Worker 자체에 `cloudflared` 를 띄우려면 그 VM 이 외부로 나가야 해 Cloud NAT 비용이 생긴다).
- **Cloudflare API/CLI 최소 스코프**: DNS 레코드·터널 변경은 브라우저 GUI(최후의 수단)보다 API·CLI 로 IaC 화해 재현 가능하게 둔다. API Token 은 최소 권한 **`Zone:DNS:Edit`**(DNS 레코드)과 **`Tunnel:Edit`**(Account 스코프, Named Tunnel)만 주고 Workers·Access·계정 설정 권한은 넣지 않는다.

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| [`README.md`](README.md) | 진입점: 아키텍처, Tier 0/1, ADR, 비용 근거, Pets vs Cattle, 역할 구분, 검증 한계 |
| [`RUNBOOK.md`](RUNBOOK.md) | 장애 유형별 5줄 복구 명령(앱 사망·설정 롤백·VM 교체·신규 서비스 5줄·Tier 1 승격) |
| [`infra/terraform/main.tf`](infra/terraform/main.tf) | `e2-small` VM, 고정 외부 IP, 전용 서비스 계정, 80/443·SSH 제한 방화벽, startup 연결, local vs 무료 GCS 백엔드 주석, 사설 Worker VM(옵션, 외부 IP 없음) |
| [`infra/terraform/variables.tf`](infra/terraform/variables.tf) | 리전·존·기계 유형 기본 `e2-small`, 저장소 URL, SSH CIDR validation, `enable_private_worker`(기본 `false`)·`worker_spot`(기본 `true`) |
| [`infra/terraform/outputs.tf`](infra/terraform/outputs.tf) | 고정 외부 IP, 인스턴스 이름·존, IAP SSH 명령, Worker 내부 IP·SSH 명령 |
| [`infra/terraform/terraform.tfvars.example`](infra/terraform/terraform.tfvars.example) | 플레이스홀더만 담은 변수 예시 |
| [`infra/terraform/startup.sh`](infra/terraform/startup.sh) | Docker 설치 → 저장소 clone/pull → `.env` 확인 → `docker compose up -d` |
| [`infra/gateway/Caddyfile`](infra/gateway/Caddyfile) | Tier 0 단일 마스터 Bearer 검증, 구조화 JSON 로그, 타임아웃 스니펫, 서비스 라우트 |
| [`infra/gateway/docker-compose.yml`](infra/gateway/docker-compose.yml) | `gateway` + 예시 `demo-app`, 모든 서비스 `restart: unless-stopped`·`healthcheck`, 필수 env `:?` 강제 |
| [`infra/.env.example`](infra/.env.example) | 플레이스홀더만 담은 환경변수 예시 |
| [`scripts/validate_gateway.py`](scripts/validate_gateway.py) | 표준 라이브러리 정적 검증기(누출·compose·Caddyfile·terraform·startup·env·gitignore) |
| [`workflows/deploy-one-gateway.yml`](workflows/deploy-one-gateway.yml) | 중앙 `workflow_dispatch` 배포 초안(대상 private 리포 PAT 체크아웃 → SSH 동기화·compose up·caddy reload·health 스모크). 아래 활성화 절차 참고 |
| [`scripts/test_validate_gateway.py`](scripts/test_validate_gateway.py) | 복사한 플레이북을 망가뜨려 검증기가 잡는지 보는 `unittest` |
| [`.gitignore`](.gitignore) | `.env`, `*.tfstate*`, `.terraform/`, `*.tfvars`(example 제외), `__pycache__/` |

## 처음 세울 때 (참고 순서)

모든 명령은 `ai/playbooks/one-gateway-recovery/` 에서 실행한다.

1. `cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars` 후 `<PROJECT_ID>`, `<GITHUB_OWNER>`, `<REPO>` 를 채운다.
2. `cd infra/terraform && terraform init && terraform plan` 으로 확인한 뒤 적용한다. 이 저장소의 작업에서는 실제 GCP 리소스를 만들지 않는다.
3. `terraform output gateway_public_ip` 값을 Cloudflare DNS A 레코드에 연결한다(프록시 켬/끔은 서비스 성격에 맞게).
4. `cp infra/.env.example infra/.env && chmod 600 infra/.env` 후 도메인·이메일·32자 이상 난수 마스터 토큰을 채운다. `.env` 는 커밋하지 않는다.
5. VM 에서 compose 를 올리거나 VM 부팅 스크립트에 맡긴다. VM 교체 뒤에는 [RUNBOOK 3절](RUNBOOK.md#3-vm-교체)로 `.env` 를 복사한다.

## 중앙 `workflow_dispatch` 활성화 (`deploy-one-gateway.yml`)

[`workflows/deploy-one-gateway.yml`](workflows/deploy-one-gateway.yml)은 `oomia/TIL`에서 1-Gateway VM(`mcp-web-stack` + `canvas-core-mcp`)에 배포하는 중앙 `workflow_dispatch` 초안입니다. Pickle GitHub App에는 `workflows` 권한이 없어 `.github/workflows/`에 직접 푸시할 수 없으므로 초안은 이 폴더에 둡니다.

1. **GitHub 웹 UI에서 `.github/workflows/`로 복사**
   - `oomia/TIL` → `ai/playbooks/one-gateway-recovery/workflows/deploy-one-gateway.yml` 파일 내용을 복사합니다.
   - 복사한 내용에서 `<GITHUB_OWNER>` 플레이스홀더를 실제 GitHub owner로 바꿉니다(공개 저장소에는 owner·비공개 리포 슬러그를 적지 않습니다).
   - GitHub 웹 UI에서 **Add file → Create new file** → 파일 이름 `.github/workflows/deploy-one-gateway.yml` → 복사한 내용을 붙여넣고 커밋합니다.
   - (로컬에서는 `mkdir -p .github/workflows && cp ai/playbooks/one-gateway-recovery/workflows/deploy-one-gateway.yml .github/workflows/deploy-one-gateway.yml` 후 리포 주인이 PR로 반영합니다. 에이전트의 `ai/` 격리 규칙 밖 변경입니다.)
2. **Repository secrets 등록** (`oomia/TIL` → Settings → Secrets and variables → Actions)
   - `GCP_GATEWAY_REPO_TOKEN`: **Fine-grained PAT**. GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.
     - Repository access: **Only select repositories** → `<GITHUB_OWNER>/mcp-web-stack`, `<GITHUB_OWNER>/canvas-core-mcp`
     - Repository permissions: **Contents: Read-only** (Metadata: Read-only는 자동 포함). 다른 권한은 부여하지 않습니다.
   - `GCP_GATEWAY_SSH_HOST`: 게이트웨이 VM의 SSH 호스트
   - `GCP_GATEWAY_SSH_USER`: SSH 사용자
   - `GCP_GATEWAY_SSH_PRIVATE_KEY`: 배포용 SSH 개인키 원문(PEM/OpenSSH)
   - `GCP_GATEWAY_SSH_PORT`(선택): 기본 22
   - Repository variable `GATEWAY_DOMAIN`(선택): Caddy가 서빙하는 공개 호스트명(예: `<GATEWAY_DOMAIN>`). 비워 두면 실행 중인 `caddy` 컨테이너의 `GATEWAY_DOMAIN` 값을 읽습니다.
   - CLI로 등록할 때(아래 플레이스홀더를 채운 뒤 실행하고, 시크릿 값은 터미널·로그에 남기지 않습니다):

     ```bash
     OWNER='<GITHUB_OWNER>'
     REPO='<REPO>'
     REPO_TOKEN='<GCP_GATEWAY_REPO_TOKEN>'
     SSH_HOST='<GCP_GATEWAY_SSH_HOST>'
     SSH_USER='<GCP_GATEWAY_SSH_USER>'
     SSH_PRIVATE_KEY_FILE='<SSH_PRIVATE_KEY_PATH>'
     GATEWAY_DOMAIN='<GATEWAY_DOMAIN>'

     gh secret set GCP_GATEWAY_REPO_TOKEN --repo "$OWNER/$REPO" --body "$REPO_TOKEN"
     gh secret set GCP_GATEWAY_SSH_HOST --repo "$OWNER/$REPO" --body "$SSH_HOST"
     gh secret set GCP_GATEWAY_SSH_USER --repo "$OWNER/$REPO" --body "$SSH_USER"
     gh secret set GCP_GATEWAY_SSH_PRIVATE_KEY --repo "$OWNER/$REPO" < "$SSH_PRIVATE_KEY_FILE"
     gh variable set GATEWAY_DOMAIN --repo "$OWNER/$REPO" --body "$GATEWAY_DOMAIN"
     ```
3. **실행**: Actions → `deploy-one-gateway` → Run workflow → `target`(`all` | `mcp-web-stack` | `canvas-core-mcp`), `ref`(기본 `main`), `dry_run`(기본 `true`).
   - ⚠ 방화벽이 IAP 전용(`35.235.240.0/20`)이면 GitHub-hosted 러너의 직접 SSH(22, `ssh-keyscan`·`ssh`)는 실패합니다. IAP 터널(`gcloud compute start-iap-tunnel`/`ProxyCommand`)을 쓰거나 러너 CIDR을 `ssh_source_ranges`에 추가해야 `dry_run=false` 배포가 됩니다.
   - 먼저 `dry_run=true`로 체크아웃·정적 검증(`docker compose config`, `caddy validate`)만 확인합니다.
   - `dry_run=false`이면 SSH로 tracked 파일을 `$HOME/mcp-web-stack`·`$HOME/canvas-core-mcp`에 동기화하고 `docker compose up -d --build`, `caddy reload` 후 라이브 health(`/healthz`, `/search/health`, `/crawl/health`, `/cite/health`, `/canvas/health`)를 스모크 검증합니다.
   - VM의 `.env`·`.runtime/`·`node_modules`는 동기화에서 건드리지 않으며 `canvas_data` Named Volume도 유지합니다.

## Windows PowerShell에서 SSH `Bad owner or permissions` 오류 해결

증상: Windows PowerShell에서 `ssh -i <KEY> <USER>@<HOST>`을 실행하면 `.ssh\config`의 소유자·권한 문제로 접속이 거부됩니다(`Bad owner or permissions on C:\Users\<USER>\.ssh\config`).

PowerShell에서 아래 세 명령을 순서대로 실행합니다. 실제 사용자명 대신 환경 변수(`$env:USERPROFILE`, `$env:USERNAME`)만 씁니다.

```powershell
takeown /f "$env:USERPROFILE\.ssh\config"
icacls "$env:USERPROFILE\.ssh\config" /inheritance:r
icacls "$env:USERPROFILE\.ssh\config" /grant:r "$($env:USERNAME):(F)"
```

- `takeown /f`: `.ssh\config`의 소유권을 현재 사용자에게 회수합니다.
- `icacls ... /inheritance:r`: 상위 폴더에서 상속된 권한을 제거합니다.
- `icacls ... /grant:r "$($env:USERNAME):(F)"`: 현재 사용자에게만 전체 제어 권한을 부여합니다(기존 명시적 권한은 교체).

## 검증 방법과 한계

```bash
# 플레이북 폴더에서
python3 scripts/validate_gateway.py
python3 -m unittest discover -s scripts -p "test_*.py" -v

# 저장소 루트에서
python3 -m unittest discover -s ai/playbooks/one-gateway-recovery/scripts -p "test_*.py" -v
bash ai/playbooks/one-gateway-recovery/scripts/test-grow-root-disk.sh
```

- 검증기는 Linux와 `bash`가 있어야 돈다. 없으면 일부 검사를 건너뛰지 않고 종료 코드 3으로 멈춘다. Windows PC에서는 WSL에서 실행한다.
- 검증기는 Python 3 표준 라이브러리만 쓴다. 비밀값 패턴·실도메인·공인 IP·실제 이메일 누출, `docker-compose.yml` 의 `restart`/`healthcheck`, `Caddyfile` 구조·플레이스홀더, Terraform 리소스·방화벽 기본값, `startup.sh` 의 `bash -n` 구문, `.env.example`·`.gitignore` 를 정적으로 본다.
- **한계 1 (도구 미설치)**: 이 플레이북을 작성한 환경에는 `terraform`, `docker`, `caddy` CLI 가 없어 `terraform validate`, `docker compose config`, `caddy validate` 를 실행하지 못했다. 검증기가 출력하는 안내 문구에도 미검증 도구를 남긴다. 도구가 있는 환경에서는 추가로 실행한다.
- **한계 2 (정적 검사)**: 검증기는 텍스트·구조 패턴 검사이며 실제 기동, ACME 발급, Cloudflare 연결, 컨테이너가 응답하는지 확인하지 않는다. `bash -n` 도 구문만 본다.
- **한계 3 (누출 스캔)**: 알려진 패턴 기반이라 패턴에 없는 형식의 비밀값은 놓칠 수 있다. 1MB 넘는 파일과 바이너리 확장자는 건너뛴다. 반대로 문서 예시용 공인 IP 를 넣으면 실패하므로 문서에는 RFC 5737 문서용 대역(`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`)만 쓴다.
- **한계 4 (레이트리밋)**: 기본 이미지에 모듈이 없어 검증기가 레이트리밋 구성을 요구하지 않는다. Tier 1 로 올리며 전용 빌드 이미지를 쓰면 별도 검증 항목이 필요하다.
- **한계 5 (실제 환경 미변경)**: 이 PR 은 문서·템플릿·검증기·단위 테스트만 추가하며 GCP·Cloudflare·DNS·실제 비밀값을 건드리지 않는다.
