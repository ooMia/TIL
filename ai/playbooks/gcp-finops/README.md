# GCP FinOps 점검 플레이북

단일 GCP 프로젝트의 예산·알림을 정리하고, Compute Engine VM의 숨은 과금(자동 스냅샷·라벨 누락·디스크 포화·중복 터널)을 점검하는 **모듈별 재실행 플레이북**이다. 2026-12-22(KST)에 실제 프로젝트 콘솔과 VM SSH에서 수행·실측한 결과를 기준으로 한다.

> 이 문서에는 실제 프로젝트 ID·결제 계정 ID·VM 외부 IP·계정 이름·토큰을 적지 않는다. 값은 `<PROJECT_ID>`, `<BILLING_ACCOUNT_ID>`, `<VM_NAME>`, `<ZONE>` 같은 플레이스홀더로만 안내하고, 실제 값은 GCP 콘솔·로컬 vault·VM의 `.env`(chmod 600)·GitHub Actions Secrets에만 둔다.

## 한눈에 보기

```text
[결제]  알림 전용 예산(크레딧 차감 전)  ──►  소액 지출 한도(Spend cap) 예산 분리 점검
   │
[Compute] 디스크 자동 스냅샷 해제  ──►  VM·디스크 FinOps 라벨(시스템 라벨 보존)
   │
[VM SSH]  audit-vm-finops.sh  ──►  디스크 포화·Docker 캐시·cloudflared 중복 확인
   │
[네트워크] Premium/Standard 등급 검토  ──►  legacy Quick Tunnel 정리 후보 기록
```

## GCP Compute Advisor 위임 경계

**GCP 내부 튜닝·최적화는 무료 GCP Compute Advisor 에 맡기고, 에이전트는 추상 설계와 결과 검토만 한다.** 판단 기준은 [`../../OWNER_PROFILE.md`](../../OWNER_PROFILE.md#35-도메인별-위임-gcp-내부는-compute-advisor-설계는-에이전트) 3.5절에 있다.

| 맡기는 쪽 | 하는 일 |
| --- | --- |
| 에이전트(피클) | 역할 기반 추상 인프라 설계, GCP 기능의 표면적 이해, Compute Advisor 결과의 검토·채택 판단, Terraform·비용 근거 기록 |
| GCP Compute Advisor | 머신 타입·프로비저닝 모델 비교, 배포 비용 추정, 권장 구성 평가. 프로젝트의 할당량·예약·CUD·기본 리전/존·위치 제약을 자동으로 살핀다 |

- **공식 문서 확인(2026-12-26):**
  - [Design compute infrastructure with Compute Advisor](https://docs.cloud.google.com/compute/docs/design-with-gemini): Gemini 기반 Preview 기능. Google Cloud 콘솔 Overview 의 "Design your infrastructure with Compute Advisor" 에서 프롬프트로 쓰고 `roles/compute.viewer`(Compute Viewer)가 필요하다. 콘솔 프롬프트로는 **리소스를 직접 생성·수정·삭제할 수 없다.** 응답에 gcloud·REST·Terraform 코드 조각이 온다.
  - [Gemini Cloud Assist 가격](https://cloud.google.com/products/gemini/cloud-assist): Gemini Cloud Assist 는 Preview 기간 무료로 제공되고, 정식 출시(GA) 때 일부 기능이 유료가 된다.
  - [Apply machine type recommendations](https://docs.cloud.google.com/compute/docs/instances/apply-machine-type-recommendations-for-instances): VM 사용률(이전 8일 데이터) 기반 머신 타입 권장은 무료다.
- **주의:** 생성형 AI 응답은 틀릴 수 있다. 생성·수정·삭제에 반영하기 전에 우리 Terraform 과 `validate_gateway.py`·`audit-vm-finops.sh`, 공식 가격 문서로 다시 확인한다.
- **경계:** 이 위임은 GCP 도메인 안쪽에만 해당한다. Cloudflare 와의 역할 경계, GCP 상시 vs 로컬 PC 배치, 추상 설계는 [`../../OWNER_PROFILE.md`](../../OWNER_PROFILE.md#41-역할-경계--cloudflare-vs-gcp-vs-로컬-pc-동률일-때-선택-기준) 4.1절을 따른다.

## 빠른 점검 체크리스트

| # | 확인할 것 | 어디서 | 통과 기준 | 상세 |
| --- | --- | --- | --- | --- |
| 1 | 알림 전용 월간 예산과 임계값 | 결제 → 예산 및 알림 | 알림 전용 예산이 있고, `50% / 90% / 100%` 임계값과 결제 관리자 이메일이 설정됨 | [01](01-budget-and-alerts.md) |
| 2 | 크레딧 차감 전 원가 추적 | 같은 예산의 `절감(Savings)` 설정 | 모든 Savings(할인·`기타 절감` 포함)를 해제해 프로모션 크레딧 전 원가를 본다 | [01](01-budget-and-alerts.md) |
| 3 | 지출 한도 적용(Spend cap) 예산 | 결제 → 예산 및 알림 | 의도하지 않은 소액 한도(예: API별 월 ₩1.00)로 서비스가 일시중지되지 않음 | [01](01-budget-and-alerts.md) |
| 4 | 디스크 자동 스냅샷 | Compute Engine → 디스크 → `<DISK_NAME>` | 자동 생성된 `default-schedule-1`이 연결돼 있지 않음(`—` 또는 백업 없음) | [02](02-compute-disk-and-network.md) |
| 5 | VM·디스크 FinOps 라벨 | VM/디스크 세부정보의 라벨 | `env`, `project` 라벨이 있고 `goog-ops-agent-policy` 같은 시스템 라벨은 보존됨 | [02](02-compute-disk-and-network.md) |
| 6 | VM 디스크·Docker 상태 | SSH에서 `audit-vm-finops.sh --json` | 디스크 사용률 < 80%(또는 사유 기록), 빌드 캐시 회수 가능량 확인, `cloudflared` 중복 없음 | [02](02-compute-disk-and-network.md) |
| 7 | 네트워크 등급·레거시 터널 | VM 세부정보, `docker ps` | 현재 등급(Premium/Standard)과 중복 `cloudflared` 후보를 기록하고 전환·정리 여부를 결정 | [02](02-compute-disk-and-network.md) |

## 단위 모듈

| # | 문서 | 하는 일 |
| --- | --- | --- |
| 1 | [01-budget-and-alerts.md](01-budget-and-alerts.md) | 알림 전용 예산과 지출 한도 예산의 차이, 크레딧 차감 전 원가 추적, 월 예산·임계값 설정 절차 |
| 2 | [02-compute-disk-and-network.md](02-compute-disk-and-network.md) | `default-schedule-1` 자동 스냅샷 함정, VM·디스크 라벨, 디스크 포화 해소, 네트워크 등급·중복 `cloudflared`, `TERMINATED` 과금, Secret Manager 무료 한도, 점검 스크립트 사용 |
| — | [scripts/audit-vm-finops.sh](scripts/audit-vm-finops.sh) | 읽기 전용 VM 점검 스크립트(텍스트/JSON, `--strict`, `--help`) |
| — | [scripts/test-audit-vm-finops.sh](scripts/test-audit-vm-finops.sh) | 가짜 `df`·`free`·`docker`·`ps` fixture로 스크립트를 검증하는 테스트(10개) |

## 실측 기준선 (2026-12-22 KST)

| 항목 | 실측 값 |
| --- | --- |
| 결제 계정·프로젝트 | 기존 예산 1개(월 소액 **지출 한도 적용**, Gemini API 한정)가 있었고, 가입 환영 프로모션 크레딧 잔액이 있음 |
| 만든 예산 | 알림 전용 월간 예산 1개(월 `₩30,000`, `50% / 90% / 100%`, 모든 Savings 해제, 결제 관리자 이메일) |
| VM | `e2-small`, 30GB 균형 영구 디스크(PD), 임시 외부 IP, 네트워크 등급 `프리미엄`, FinOps 라벨 없음 |
| 디스크 사용률 | 정리 전 **95%**(30G 중 여유 1.6G) → `docker builder prune -af` 후 **81%**(23G 사용, 여유 5.6G) |
| Docker | 이미지 8개(약 16.6GB), 컨테이너 8개 정상 기동, 빌드 캐시 정리 후 0B |
| 메모리·swap | RAM 약 1.9Gi 중 972Mi 사용, swap 4.0Gi 중 716Mi 사용 |
| `cloudflared` | `cloudflared-named`(약 22MiB)와 레거시 Quick Tunnel 컨테이너(약 23MiB)가 병행 실행 중 |
| 자동 스냅샷 | 디스크에 `default-schedule-1` 자동 연결. 실측 당시 스냅샷 0개 |
| 라벨 조치 | VM·디스크에 `env=canary`, `project=mcp-web-stack` 추가. VM의 `goog-ops-agent-policy` 라벨 보존 |

### 이번 실측에서 한 것과 하지 않은 것

| 항목 | 결과 |
| --- | --- |
| 알림 전용 월간 예산 생성 | 완료(`알림 전용`, Savings 해제, 50/90/100%) |
| 디스크 `default-schedule-1` 해제·라벨 추가 | 완료 |
| VM 라벨 추가(시스템 라벨 보존) | 완료 |
| 호스트 디스크 빌드 캐시 정리 | 완료(`95% → 81%`, 컨테이너 8/8 정상) |
| 기존 소액 지출 한도 예산 수정·해제 | 하지 않음(상태만 기록) |
| 네트워크 등급 Standard 전환 | 하지 않음(후보 기록) |
| 레거시 Quick Tunnel 컨테이너 제거 | 하지 않음(후보 기록) |
| Secret Manager 생성·변경 | 하지 않음(무료 한도 기준만 확인) |

## 변수명 표 (값은 여기에 적지 않는다)

| 변수 | 쓰는 곳 | 의미 |
| --- | --- | --- |
| `<PROJECT_ID>` | 콘솔 URL, 선택적 `gcloud` 명령 | 대상 GCP 프로젝트 ID |
| `<BILLING_ACCOUNT_ID>` | 결제 콘솔 | 예산이 속한 Cloud Billing 계정 ID |
| `<PROJECT_NAME>` | 예산 이름 규약 | 예산 이름 예: `<PROJECT_NAME>-Monthly-Alert` |
| `<VM_NAME>`, `<ZONE>`, `<DISK_NAME>` | Compute Engine 콘솔·명령 | 점검할 VM, 존, 부팅 디스크 이름 |
| `<REGION>` | 스냅샷 일정·리소스 정책 | 디스크가 속한 리전(예: `us-central1`) |
| `<SSH_HOST>`, `<SSH_USER>`, `<SSH_PORT>` | SSH 점검 | VM의 현재 외부 IP, SSH 사용자, 포트(기본 22). 임시 IP는 VM을 정지하면 바뀐다 |
| `<OLD_BUDGET_NAME>` | [01](01-budget-and-alerts.md) | 기존에 남아 있던 소액 지출 한도 예산의 자리표시자 |

**비밀값을 두는 곳**

| 위치 | 두는 것 | 저장소에 넣나 |
| --- | --- | --- |
| 로컬 vault · GitHub Actions Secrets | SSH 개인키·토큰 | 아니오 |
| GCP Secret Manager (선택) | 여러 서비스/CI가 공유해야 하는 비밀값. Always Free 한도 안에서만 | 아니오 |
| VM의 `.env` (chmod 600, `.gitignore`) | VM 로컬 비밀값 | 아니오 |

## 자주 막히는 곳

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| 비용이 쌓이는데 예산 알림이 오지 않음 | 예산의 Savings(프로모션 크레딧 포함)가 켜져 차감 후 지출이 0으로 보임 | 예산 편집에서 모든 Savings 해제 ([01](01-budget-and-alerts.md)) |
| Gemini API가 갑자기 멈춤 | 소액 지출 한도(Spend cap) 예산이 실제로 사용을 일시중지 | 결제 콘솔 배너·예산에서 `한도 해제(Lift)` 또는 한도 수정. 반영까지 최대 1시간 |
| 쓰지 않은 스냅샷 요금이 발생 | 새 부팅 디스크에 `default-schedule-1`이 자동 연결 | 디스크 편집에서 스냅샷 일정 해제 후 스냅샷 목록 확인 ([02](02-compute-disk-and-network.md)) |
| 디스크가 다시 90% 이상 | Docker 빌드 캐시·이미지 증가 | `docker system df` 확인 후 `docker builder prune -af`. `docker system prune -a`는 쓰지 않는 큰 이미지까지 지우므로 주의 |
| 정지 후 SSH가 안 됨 | `TERMINATED` 상태에서 임시 외부 IP가 해제됨 | VM 재시작 후 새 IP로 `<SSH_HOST>` 갱신 |
| `cloudflared`가 두 개 보임 | Named Tunnel 전환 뒤 Quick Tunnel 컨테이너가 남음 | Named Tunnel 경로와 의존성을 확인한 뒤 레거시만 정지·제거 ([02](02-compute-disk-and-network.md)) |

## 재사용·부분 수정 방법

- **다른 프로젝트에 그대로 적용:** [01](01-budget-and-alerts.md)의 예산 설정을 새 프로젝트 범위로 한 번 만들고, [02](02-compute-disk-and-network.md)의 디스크·라벨 점검을 반복한다.
- **VM만 점검:** SSH에서 `bash -s -- --json < ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh`로 스크립트만 실행한다. read-only라 운영 중에도 안전하다.
- **스크립트를 고칠 때:** `bash -n`과 `scripts/test-audit-vm-finops.sh`를 다시 돌린다. 이 플레이북도 `ai/` 안이므로 TIL 협업 규칙(허용 경로 `ai/`)을 따른다.
- **기준값 바꾸기:** 디스크 경고/심각 기준은 `--disk-warn-pct`/`--disk-crit-pct`, swap 기준은 `--swap-warn-pct`로 실행 시 바꿀 수 있다.

## 관련 공식 문서

- [Cloud Billing 예산·알림 만들기/편집](https://cloud.google.com/billing/docs/how-to/budgets)
- [지출 한도(Spend cap) 예산 관리](https://cloud.google.com/billing/docs/how-to/budgets-spend-caps)
- [콘솔 기본 백업 설정(`default-schedule-1` 등)](https://cloud.google.com/compute/docs/disks/default-backup)
- [디스크 스냅샷 일정 만들기](https://cloud.google.com/compute/docs/disks/scheduled-snapshots)
- [스냅샷 일정 개요(보존·원본 디스크 삭제 규칙)](https://cloud.google.com/compute/docs/disks/about-snapshot-schedules)
- [VM 인스턴스 수명 주기(`TERMINATED` 과금)](https://cloud.google.com/compute/docs/instances/instance-lifecycle)
- [VM 중지·재시작·재설정 개요](https://cloud.google.com/compute/docs/instances/suspend-stop-reset-instances-overview)
- [Network Service Tiers 개요·무료 한도](https://cloud.google.com/network-tiers/docs/overview)
- [Network Service Tiers 가격](https://cloud.google.com/network-tiers/pricing)
- [네트워크 등급 설정·변경](https://cloud.google.com/network-tiers/docs/set-network-tier)
- [Ops Agent OS 정책 라벨(`goog-ops-agent-policy`)](https://cloud.google.com/monitoring/agent/ops-agent/install-agent-vm-creation)
- [Secret Manager 가격(Always Free 한도)](https://cloud.google.com/secret-manager/pricing)
