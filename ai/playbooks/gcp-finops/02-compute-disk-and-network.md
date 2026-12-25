# 02. Compute Engine — 디스크, 스냅샷, 라벨, 네트워크

[← 이전: 01-budget-and-alerts.md](01-budget-and-alerts.md) · [진입점 README](README.md)

**목표:** Compute Engine VM에서 눈에 잘 띄지 않는 과금·낭비를 점검한다. 자동 연결된 스냅샷 일정, 라벨 누락, 호스트 디스크 포화, 중복 터널, 네트워크 등급을 순서대로 확인하고, SSH에서 읽기 전용 스크립트로 같은 상태를 다시 확인한다.

## 1. `default-schedule-1` 자동 스냅샷 함정

### 실측 (2026-12-22)

- 30GB 균형 PD 부팅 디스크에 **`default-schedule-1`** 스냅샷 일정이 자동 연결돼 있었다.
- 콘솔에 표시된 조건: **매일 `04:00–05:00 UTC`**, **14일 보관**, 스냅샷 저장 위치 **`us` 멀티리전**, 원본 디스크를 삭제해도 자동 스냅샷 유지.
- 점검 당시 스냅샷 개수는 0개였다. 즉 이미 과금이 쌓인 상태는 아니었지만, 그대로 두면 매일 스냅샷이 생성되고 14일 보관 뒤에도 디스크를 지운 뒤 남은 스냅샷이 계속 과금된다.

### 왜 생기나

공식 문서 [Configure the default backup setting for the console](https://cloud.google.com/compute/docs/disks/default-backup) 기준:

- 프로젝트의 기본 백업 설정을 바꾸지 않으면(`Predefined`) Backup and DR이 이미 켜진 프로젝트가 아닌 한 **스냅샷 일정** 방식이 기본으로 선택된다.
- 콘솔에서 인스턴스를 만들 때 호환되는 스냅샷 일정이 있으면 사전순 첫 일정을, 없으면 Compute Engine이 해당 리전의 기본 스냅샷 일정을 자동 생성해 붙인다. 이름이 **`default-schedule-1`** 이다.
- 기본 일정은 일일 실행·14일 최대 보관·인스턴스가 속한 멀티리전 저장이다. 공식 문서에는 실행 시각이 `6:00 PM UTC`로 적혀 있지만, 이 프로젝트 콘솔에서 실측한 값은 `04:00–05:00 UTC`였다. **이름과 보관 기간만 보고 과금 규모를 단정하지 말고 실제 콘솔의 일정 주기·보관 기간·위치를 확인한다.**
- [스냅샷 일정 개요](https://cloud.google.com/compute/docs/disks/about-snapshot-schedules): 원본 디스크 삭제 규칙의 기본값은 **자동 생성 스냅샷을 영구 보관**이다. 보관 기간(예: 14일)을 정해 두어도 원본 디스크를 지우면 그 보관 정책이 적용되지 않고 남는다.

### 해제·점검 절차 (콘솔)

1. **Compute Engine → 스토리지 → 디스크** 에서 `<DISK_NAME>`을 연다.
2. **수정(Edit)** 을 누른다.
3. **스냅샷 일정 / 백업** 영역에서 `default-schedule-1`을 **`—`(또는 `백업 없음`)** 으로 바꾼다.
4. 저장하고 디스크 세부정보에서 스냅샷 일정이 비어 있는지 확인한다.
5. **스냅샷** 페이지에서 이 디스크에서 만든 스냅샷이 없는지 확인한다. 이미 있다면 크기·생성일을 보고 남길 것만 남긴 뒤 삭제 여부를 결정한다(삭제는 되돌릴 수 없으므로 건별 확인).
6. 프로젝트의 **기본 백업 설정** 도 확인한다. 다음에 콘솔에서 새 VM을 만들 때 같은 일정이 다시 붙지 않게 하려면 프로젝트 설정을 `백업 없음` 또는 조직의 백업 계획으로 명시한다(콘솔 인스턴스 만들기 화면에서 백업 방법을 따로 고를 수도 있다).

### 어떤 VM에서 백업을 끄고 켜나

- **카나리·재현 가능 VM:** 이번 대상처럼 Git 저장소·스크립트·컨테이너 정의로 다시 만들 수 있는 VM은 **백업 없음**으로 두고 복원은 GitHub·스크립트·이미지 빌드로 한다. 스냅샷은 상태를 복원하는 용도가 아니라 재현 불가능한 데이터 보호용으로만 남긴다.
- **상태가 필요한 VM:** 자동 기본 일정에 맡기지 말고 [디스크 스냅샷 일정 만들기](https://cloud.google.com/compute/docs/disks/scheduled-snapshots)로 보관 기간·저장 위치·원본 디스크 삭제 규칙을 직접 정한다. 스냅샷에도 비용이 든다.

### 읽기 전용 확인 명령

```bash
gcloud compute disks describe "<DISK_NAME>" --zone "<ZONE>" \
  --format="yaml(name,resourcePolicies,labels)"
gcloud compute snapshots list --project "<PROJECT_ID>" \
  --format="table(name,sourceDisk,creationTimestamp,diskSizeGb,storageBytes)"
```

## 2. FinOps 라벨 표준 — 시스템 라벨은 보존

### 실측

- VM과 디스크 모두 FinOps 라벨이 없었다.
- VM에는 시스템이 붙인 **`goog-ops-agent-policy`** 라벨이 있었다(예: `goog-ops-agent-policy: <template-version>`).
- 디스크와 VM에 각각 **`env=canary`**, **`project=mcp-web-stack`** 을 추가했다.
- 기존 `goog-ops-agent-policy` 라벨은 **그대로 보존**했다.

### 표준안

| 라벨 키 | 값 예시 | 대상 | 비고 |
| --- | --- | --- | --- |
| `env` | `canary`, `prod`, `dev` | VM, 디스크 | 환경 구분 |
| `project` | `mcp-web-stack` | VM, 디스크 | 워크로드·저장소 이름 |
| `goog-ops-agent-policy` | 시스템이 정한 값 | VM | **삭제하지 않는다.** Ops Agent OS 정책이 이 라벨로 VM을 찾는다 |

- Ops Agent OS 정책은 `goog-ops-agent-policy` 라벨이 붙은 VM을 대상으로 에이전트 설치·관리를 한다. 라벨을 지우면 그 VM은 정책 적용 대상에서 빠지고, 정책이 더 이상 에이전트를 자동 설치·관리하지 않는다([Ops Agent 설치·OS 정책 문서](https://cloud.google.com/monitoring/agent/ops-agent/install-agent-vm-creation)).
- `owner`, `managed-by`, `cost-center` 같은 라벨은 조직의 청구·소유권 표준이 있을 때 추가한다. 이번 실측에서는 위 두 개만 추가했고, 라벨 이름을 늘릴 때는 비용 보고서 필터와 함께 정한다.

### 추가·확인 절차

1. **Compute Engine → 디스크 → `<DISK_NAME>` → 수정 → 라벨** 에서 키·값을 추가하고 저장한다.
2. **Compute Engine → VM 인스턴스 → `<VM_NAME>` → 수정 → 라벨** 에서 같은 키·값을 추가한다. 기존 시스템 라벨은 지우지 않는다.
3. 저장 후 두 리소스의 라벨을 다시 확인한다.

```bash
gcloud compute instances describe "<VM_NAME>" --zone "<ZONE>" --format="yaml(name,labels)"
gcloud compute disks describe "<DISK_NAME>" --zone "<ZONE>" --format="yaml(name,labels)"
```

> 라벨은 삭제·재생성 없이 추가할 수 있고, 라벨 변경만으로 VM이 재시작되지는 않는다. [Cloud Billing 보고서](https://docs.cloud.google.com/billing/docs/how-to/reports#group-by)는 라벨이 붙은 이후의 비용만 그 라벨에 귀속하며 과거 비용을 소급하지 않는다. 변경 전후 비용은 라벨 필터 없이 같은 프로젝트·SKU와 같은 길이의 청구 기간을 잡고, 할인·크레딧 적용 기준도 같게 두어 비교한다. 라벨은 부착 이후 비용을 나눠 보는 데만 사용한다. 일별 사용 기간은 태평양 시간으로 나뉘며, 최근 비용은 24시간 넘게 늦게 표시될 수 있으므로 미반영을 0으로 해석하지 않는다.

## 3. 호스트 디스크 포화 — `docker builder prune -af`

### 실측

| 시점 | 디스크 사용률 | 사용/여유 | Docker 상태 |
| --- | --- | --- | --- |
| 정리 전 | **95%** | 30G 중 약 27G 사용(역산), 여유 1.6G | 컨테이너 8개 기동, 빌드 캐시가 공간 차지 |
| `docker builder prune -af` 후 | **81%** | 30G 중 23G 사용, 여유 5.6G | 컨테이너 8/8 정상 기동 유지, `Build Cache 0B` |

### 절차

1. 먼저 읽기만 해서 원인을 본다.

   ```bash
   df -h /
   docker system df
   docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'
   ```

2. 빌드 캐시가 큰 경우에만 **빌드 캐시만** 지운다.

   ```bash
   docker builder prune -af
   ```

   - 이미지·컨테이너·볼륨은 지우지 않는다. 다음 빌드는 빌드 캐시가 없어서 느려질 수 있다.
   - `docker system prune -a`는 실행 중이 아닌 이미지까지 지운다. 큰 이미지(예: Crawl4AI·Playwright 이미지)를 다시 받아야 하므로 빌드 캐시만으로 부족할 때 원인을 확인하고 쓴다.
3. 정리 후 `df -h /`, `docker system df`, `docker ps`로 공간 회수와 컨테이너 정상 기동을 확인한다.

> 점검 스크립트의 기본 경고 기준은 디스크 **80%**, 심각 기준은 **90%** 다. 이번 정리 후 81%는 기본 기준에서는 아직 경고 대상이므로, 80% 미만으로 내리려면 이미지·볼륨까지 볼지 결정한다.

## 4. 네트워크 등급 — Premium vs Standard

### 실측

- VM의 네트워크 등급은 **프리미엄(Premium)** 이었다(프로젝트 기본값도 Premium).
- 이번 작업에서는 **등급을 바꾸지 않고 후보로만 기록**했다. 실제 데이터 전송량과 전환 후 절감액은 확인 안 함.

### 공식 문서 기준 검토 포인트

- [Network Service Tiers 개요](https://cloud.google.com/network-tiers/docs/overview): Premium은 Google 백본으로 트래픽을 나르고, Standard는 일반 ISP·전송망을 이용해 비용을 낮춘다. 단일 리전 안에서 지연에 민감하지 않은 워크로드에 Standard가 낮은 비용 선택지다.
- [가격 문서](https://cloud.google.com/network-tiers/pricing): Standard Tier는 인터넷 이그레스가 낮은 단가이고, **월 200GB(GiB) 무료 한도**가 있다. 문서에 "리전별 SKU" 기준 표현과 "계정 합산" 표현이 함께 보이므로 정확한 합산 범위는 실제 청구 SKU로 확인한다. Standard Tier에는 Always Free 한도가 적용되지 않는다(별도 무료 티어 제공). 인그레스는 무료다.
- [네트워크 등급 설정·변경](https://cloud.google.com/network-tiers/docs/set-network-tier): VM의 등급을 바꾸면 **임시 외부 IP가 바뀔 수 있다.** 기존 access config에 리전 외부 IPv4가 이미 할당돼 있으면 등급을 바꾸기 전에 그 외부 IP를 제거해야 한다.
- 관련 영향: `<SSH_HOST>`를 쓰는 GitHub Actions Secret·문서·로컬 메모를 새 IP로 갱신해야 한다. Named Tunnel·도메인 경로는 VM IP에 직접 의존하지 않지만, SSH 배포는 새 IP를 본다.
- 정지·시작만으로도 임시 IP는 바뀐다(아래 6절).

### 콘솔 변경 경로 (실행은 보류)

1. **Compute Engine → VM 인스턴스 → `<VM_NAME>` → 수정** 에서 **네트워크 인터페이스 → 편집 → 네트워크 서비스 등급** 을 `Standard`로 바꾼다.
2. 저장 후 새 외부 IP를 확인하고 `<SSH_HOST>`·방화벽 허용 IP·SSH 검증을 갱신한다.
3. 전환 뒤 Billing Reports에서 해당 리전의 Standard 이그레스 SKU와 무료 한도 적용을 확인한다.

> 외부 사용자가 HTTPS로 붙는 서비스라면 응답 품질이 달라질 수 있다. Named Tunnel을 쓰면 VM의 인바운드 공개 IP가 꼭 필요한지도 함께 검토한다.

## 5. 병행 실행 중인 `cloudflared` 정리 후보

### 실측

- **`cloudflared-named`**(약 22MiB): Cloudflare Named Tunnel용 커넥터
- **`mcp-web-stack-cloudflared-1`**(약 23MiB): 이전 Quick Tunnel용 컨테이너. Named Tunnel로 옮긴 뒤에도 실행 중

두 컨테이너가 동시에 떠 있고 메모리만 보면 약 45MiB로 작다. 하지만 Quick Tunnel은 재시작 때마다 URL이 바뀌고 관리할 경로가 둘로 늘어난다. Named Tunnel로 일원화했다면 레거시 Quick Tunnel 컨테이너는 정리 후보가 된다.

### 점검·정리 절차

1. `docker ps --format '{{.Names}}\t{{.Image}}'`에서 `cloudflared`가 2개 이상인지 본다. 점검 스크립트는 컨테이너 이름과 호스트 프로세스를 합쳐 2개 이상이면 `cloudflared.duplicate=true` 경고를 낸다.
2. 각 컨테이너가 어떤 터널·설정을 쓰는지 확인한다. `docker inspect`로 compose 프로젝트 라벨과 실행 명령을 읽고, 어떤 호스트 경로(예: `mcp.example.com`, `canvas.example.com`)가 Named Tunnel로 서비스되는지 확인한다.
3. 이전 Quick Tunnel URL(`https://<random>.trycloudflare.com`)을 CI·문서·클라이언트 설정·감시 스크립트가 아직 참조하는지 검색한다.
4. 레거시 쪽을 쓰는 곳이 없을 때만 해당 compose 서비스나 컨테이너를 **중지·제거**한다. 제거는 되돌리기 어려운 변경이므로 리포 주인 확인 뒤 한다. 이번 점검에서는 **후보 기록만 하고 제거하지 않았다.**
5. 정리 후 Named Tunnel 도메인의 `/health`와 주요 경로가 200인지 확인한다.

## 6. `TERMINATED` 상태 과금과 임시 IP

[Compute Engine 인스턴스 수명 주기](https://cloud.google.com/compute/docs/instances/instance-lifecycle)와 [중지·일시정지 개요](https://cloud.google.com/compute/docs/instances/suspend-stop-reset-instances-overview) 기준:

- VM을 중지하면 상태가 `TERMINATED`가 된다. **vCPU·RAM 요금은 과금되지 않는다.**
- 연결된 디스크 같은 리소스는 상태와 무관하게 있는 동안 계속 과금된다. 30GB 균형 PD는 대략 **월 US$3 수준**이다(존·유형·환율에 따라 달라짐).
- **임시 외부 IP는 중지 시 해제**되고 다시 시작할 때 새로 할당된다. 다시 켠 뒤 `<SSH_HOST>`가 바뀌었는지 확인한다.
- **고정(정적) 외부 IP**는 `TERMINATED` 인스턴스에 연결된 상태로도 유지되지만, 미사용·중지 상태에서는 더 높은 요율로 과금될 수 있다. 정지 후에도 빼지 않은 고정 IP가 있는지 점검한다.
- 정지했다고 요금이 0이 되는 것은 아니다. 디스크·스냅샷·IP는 계속 본다.

## 7. Secret Manager Always Free 한도

[Secret Manager 가격 문서](https://cloud.google.com/secret-manager/pricing) 기준(매월, 결제 계정 전체 프로젝트 합산):

| 항목 | 무료 한도 | 초과 시 과금 |
| --- | --- | --- |
| 활성 시크릿 버전 | **6버전** | 버전·위치당 월 $0.06 |
| 접근 작업(access operations) | **10,000회** | 10,000회당 $0.03 |
| 로테이션 알림 | **3회** | 1회당 $0.05 |

주의할 점:

- 유료 판단에서 **활성 버전은 `Enabled`와 `Disabled` 상태를 모두 포함**한다. 비활성화(`disable`)만 해서는 무료 버전 수가 줄지 않고, 버전을 파괴(`destroy`)해야 줄어든다.
- 생성·삭제·상태 변경 같은 관리 작업은 무료다. 자동 복제 정책은 1개 위치로 계산된다.
- 평소에는 로컬 vault와 VM `.env`(chmod 600)을 먼저 쓰고, 여러 서비스·CI가 같은 비밀값을 조회해야 할 때만 Secret Manager를 쓴다. 특히 **모니터링·헬스체크가 1분마다 `versions access`를 호출하는 식**으로 두면 접근 작업 한도를 쉽게 넘는다. 조회한 값은 메모리에서만 쓰고 stdout·로그·문서에 남기지 않는다.

## 8. 읽기 전용 점검 스크립트: `audit-vm-finops.sh`

[scripts/audit-vm-finops.sh](scripts/audit-vm-finops.sh)는 디스크 사용률, 메모리·swap, `docker system df`, 실행 중 컨테이너의 메모리 사용량, `cloudflared` 중복 후보를 수집한다. 파일·컨테이너·설정을 바꾸지 않는다.

### 실행

```bash
# 텍스트 출력(기본)
bash ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh

# JSON + 경고가 있으면 종료 코드 1
bash ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh --json --strict

# 기준값 바꾸기
bash ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh --disk-warn-pct 75 --disk-crit-pct 85 --swap-warn-pct 70

# 도움말·종료 코드 확인
bash ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh --help
```

원격 VM에서는 스크립트를 stdin으로 넘겨 실행한다. 비밀값·GCP API 호출이 필요 없다.

```bash
SSH_HOST="<SSH_HOST>"
SSH_USER="<SSH_USER>"
SSH_PORT="<SSH_PORT>"

ssh -p "$SSH_PORT" "${SSH_USER}@${SSH_HOST}" 'bash -s -- --json' \
  < ai/playbooks/gcp-finops/scripts/audit-vm-finops.sh
```

### 출력·종료 코드

- JSON 스키마: `gcp-finops-vm-audit/v1`. 주요 키: `disk`, `memory`, `swap`, `docker.system_df`, `docker.containers`, `cloudflared`, `warnings`, `warning_count`.
- 텍스트 출력은 `[disk]`, `[memory]`, `[swap]`, `[docker]`, `[cloudflared]`, `[warnings]` 섹션으로 같은 내용을 보여 준다.
- `--strict`가 없으면 경고가 있어도 종료 코드 0(점검 성공)이다. `--strict`에서 경고가 하나라도 있으면 1, 사용법 오류·읽을 수 없는 디스크 경로는 2, Linux가 아닌 OS는 수집 전에 멈추고 3이다.
- Docker가 없거나 데몬에 연결하지 못하면 디스크·메모리·swap만 점검하고 `docker.available=false`로 기록한다.
- `docker stats` 수집이 실패하면 정상 빈 값과 구분해 `docker.error`에 남기고 경고를 기록하므로 `--strict`는 종료 코드 1로 끝난다.
- `cloudflared` 후보는 컨테이너 이름뿐 아니라 이미지에서도 찾고, `docker ps`로 컨테이너를 실제로 셌을 때만 호스트 `ps`의 컨테이너 안 프로세스를 cgroup으로 걸러 이중 집계하지 않는다.

### 로컬 mock 검증

실제 VM 없이 가짜 `df`·`free`·`docker`·`ps`를 PATH 앞에 두고 검증한다.

```bash
bash ai/playbooks/gcp-finops/scripts/test-audit-vm-finops.sh
```

검증 항목은 `--help`, 알 수 없는 옵션 종료 코드 2, JSON 필드·값, `--strict` 종료 코드 1, 텍스트 출력, Docker 없는 환경 처리, 디스크 경로 오류 종료 코드 2, `docker stats` 실패 처리, `cloudflared` 단일 컨테이너·프로세스 중복 집계 방지, `docker ps` 실패 시 호스트 프로세스 유지의 10개다. 2026-12-22 로컬 실행 결과 **10/10 통과**했다.

## 바꿔 쓰는 곳

| 값 | 설명 |
| --- | --- |
| `<VM_NAME>`, `<DISK_NAME>`, `<ZONE>`, `<REGION>` | 점검 대상 리소스. 콘솔·`gcloud` 명령에서 확인 |
| `env=canary`, `project=mcp-web-stack` | 환경·워크로드 라벨. 다른 VM은 해당 값으로 바꾼다 |
| 디스크 경고/심각 기준 | 스크립트 기본 80/90%. `--disk-warn-pct` 등으로 조정 |
| 네트워크 등급 | `Premium` 유지 vs `Standard` 전환. 전환 시 임시 IP 변경·성능 영향 확인 |
| `cloudflared` 정리 | 레거시 Quick Tunnel 중지·제거 여부. 의존 경로 확인 뒤 결정 |

[← 이전: 01-budget-and-alerts.md](01-budget-and-alerts.md) · [진입점 README](README.md)
