# 01. 4GB swap 영구 등록

[진입점 README](README.md) · [다음: 02-docker.md →](02-docker.md)

**목표:** 소형 VM(RAM 1.9–3.6 GiB)에 4 GiB swap 파일을 만들고, 재부팅 뒤에도 유지되도록 `/etc/fstab`과 `/etc/sysctl.d/`에 등록한 뒤 `free -h`로 확인한다.

## 언제 필요한가

- Crawl4AI 프로필(`--with-crawl4ai`)은 공식 문서가 컨테이너당 4GB RAM을 권장한다. 두 호스트 모두 실제 MemTotal이 4 GiB 미만이었다.
  - 모두의AI실험실(Rocky Linux 8.10): MemTotal 3.6 GiB, swap 없음 → 4GB swap 추가
  - GCP `one-gateway`(Debian 13, `e2-small`): MemTotal 1.9 GiB, swap 없음 → 4GB swap 추가
- Crawl4AI 없이 기본 스택(약 342 MiB)만 쓴다면 swap 없이도 기동했지만, 여유를 두고 먼저 등록한다.

## 실측 결과

| 항목 | 모두의AI실험실 (Rocky 8.10) | GCP canary (Debian 13) |
| --- | --- | --- |
| swap 파일 | `/swapfile` 4.0G (`fallocate`) | `/swapfile` 4.0G (`fallocate`) |
| 권한 | `chmod 600`, root 소유 | `chmod 600`, root 소유 |
| `vm.swappiness` | 20 (`/etc/sysctl.d/99-swap.conf`) | 10 (`/etc/sysctl.d/99-swap-swappiness.conf`) |
| `/etc/fstab` | `/swapfile none swap sw 0 0` 1줄(중복 없음) | `/swapfile none swap sw 0 0` 1줄 |
| 배포 후 `free -h` | Mem 3.6Gi (used 1.1Gi, available 2.0Gi) / Swap 4.0Gi (used 59Mi) | Mem 1.9Gi (used 1.2Gi, available 752Mi) / Swap 4.0Gi (used 192Mi) |

- 두 호스트 모두 스택 기동 후에도 swap 사용량이 수백 MiB 이하로 여유가 있었다.
- `docker stats` 기준 컨테이너 5개 합계는 Rocky 약 776 MiB, Debian 약 900 MiB였다(03 모듈).
- `swappiness`는 서로 다르게 잡았다: RAM이 더 작은 GCP canary는 10(더 늦게 swap), Rocky는 20. `SWAPPINESS` 환경변수로 바꾼다.

## 절차 (수동)

`sudo`(root)로 실행한다. `SWAPFILE`, `SWAP_SIZE_GB`, `SWAPPINESS`를 환경에 맞게 바꾼다.

```bash
SWAPFILE=/swapfile
SWAP_SIZE_GB=4
SWAPPINESS=20

# 1) 기존 swap 확인
swapon --show
free -h

# 2) swap 파일 생성 (fallocate 실패 시 dd)
if [ ! -f "$SWAPFILE" ]; then
  fallocate -l "${SWAP_SIZE_GB}G" "$SWAPFILE" \
    || dd if=/dev/zero of="$SWAPFILE" bs=1M count=$((SWAP_SIZE_GB*1024)) status=none
  chmod 600 "$SWAPFILE"
  mkswap "$SWAPFILE"
fi
swapon --show=NAME --noheadings | grep -qx "$SWAPFILE" || swapon "$SWAPFILE"

# 3) /etc/fstab 영구 등록 (중복 방지)
grep -qE "^[[:space:]]*${SWAPFILE}[[:space:]]" /etc/fstab \
  || printf '%s none swap sw 0 0\n' "$SWAPFILE" >> /etc/fstab

# 4) swappiness 즉시 적용 + 영구 등록
printf 'vm.swappiness=%s\n' "$SWAPPINESS" > /etc/sysctl.d/99-swap.conf
sysctl -w "vm.swappiness=${SWAPPINESS}"
```

## 검증

```bash
SWAPFILE=/swapfile
free -h
swapon --show
sysctl vm.swappiness
cat /proc/sys/vm/swappiness
grep -n "$SWAPFILE" /etc/fstab
cat /etc/sysctl.d/99-swap.conf
```

기대값: `free -h`의 Swap 행에 `4.0Gi`(사용 전 0B), `swapon --show`에 `/swapfile` 1행, `vm.swappiness`가 지정값(20 또는 10), fstab에 1줄.

## `scaffold.sh`로 실행

```bash
sudo SWAPPINESS=20 bash ai/playbooks/mcp-web-stack/scaffold.sh --modules swap
# GCP canary처럼 더 늦게 swap하려면
sudo SWAPPINESS=10 bash ai/playbooks/mcp-web-stack/scaffold.sh --modules swap
# 실행 전에 계획만 보려면
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules swap --dry-run
```

스크립트는 이미 활성화된 swap이 있으면 생성을 건너뛰고, fstab 줄과 sysctl 파일을 같은 내용으로 다시 쓴다(여러 번 실행해도 중복 줄이 생기지 않는다).

## 바꿔 쓰는 곳

| 값 | 기본 | 설명 |
| --- | --- | --- |
| `SWAPFILE` | `/swapfile` | swap 파일 경로 |
| `SWAP_SIZE_GB` | `4` | 크기(GiB) |
| `SWAPPINESS` | `20` | `vm.swappiness` (GCP canary 실측 10) |

## 주의

- 재부팅 후 유지 설정(`/etc/fstab`, `/etc/sysctl.d/`)을 넣었지만, 운영 중이던 VM을 실제로 재부팅해 검증하지는 않았다. 재부팅 계획이 있는 VM이라면 점검 창에서 `free -h`로 한 번 더 확인한다.
- 4GB swap 파일은 30GB 디스크의 약 13%를 쓴다. GCP canary는 스택 기동 후 `/` 사용률이 73%가 되었다(03 모듈). swap을 키울 때는 디스크 여유를 함께 본다.
- swap은 컴퓨트 메모리 부족을 완화하는 장치이지 RAM 4GB 권장의 대체가 아니다. 컨테이너 `OOMKilled`가 났다면 `docker inspect`로 종료 코드·`OOMKilled`를 확인하고 03 모듈의 메모리 한도를 함께 점검한다.

## 되돌리기

```bash
swapoff /swapfile
sed -i "\#^/swapfile[[:space:]]#d" /etc/fstab
rm -f /swapfile /etc/sysctl.d/99-swap.conf
sysctl -w vm.swappiness=60
```

[← 진입점 README](README.md) · [다음: 02-docker.md →](02-docker.md)
