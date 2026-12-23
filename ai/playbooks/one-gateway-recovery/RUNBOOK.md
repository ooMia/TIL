# 1-Gateway 복구 런북 (장애 유형별 5줄)

VM 안에서는 항상 `/opt/one-gateway/repo/ai/playbooks/one-gateway-recovery` 로 이동한다. 그 밖의 경로는 저장소 안에서 실행하는 것이다. `compose` 명령은 `--env-file infra/.env` 로 비밀값을 주입하며, `.env` 값이 비어 있으면 compose 가 일부러 실패한다.

## 0. 공통 접속

```bash
cd ai/playbooks/one-gateway-recovery
gcloud compute ssh <INSTANCE_NAME> --zone <ZONE> --tunnel-through-iap
cd /opt/one-gateway/repo/ai/playbooks/one-gateway-recovery
C="docker compose --env-file infra/.env -f infra/gateway/docker-compose.yml"
$C ps
```

- `<INSTANCE_NAME>`·`<ZONE>` 기본값은 `terraform output gateway_instance_name`, `terraform output gateway_zone` 으로 확인한다.
- 상태 확인은 어디서든 `curl -fsS https://<GATEWAY_DOMAIN>/healthz` 로 할 수 있다.

### Windows OpenSSH `~/.ssh/config` (IAP `ProxyCommand` + `HostKeyAlias`)

`gcloud compute ssh` 대신 Windows 내장 OpenSSH(`ssh`·`scp`·VS Code Remote-SSH)로 같은 VM에 붙을 때 쓰는 블록이다. 설정 파일 위치는 Windows에서 `%USERPROFILE%\.ssh\config`, Linux·macOS에서 `~/.ssh/config`다.

```sshconfig
Host <INSTANCE_NAME>
    HostName <INSTANCE_NAME>
    HostKeyAlias <INSTANCE_NAME>.<ZONE>
    User <USER>
    IdentityFile <KEY_PATH>
    IdentitiesOnly yes
    ProxyCommand gcloud.cmd compute start-iap-tunnel %h %p --listen-on-stdin --project=<PROJECT_ID> --zone=<ZONE> --verbosity=warning
```

- `<INSTANCE_NAME>`·`<ZONE>`는 `terraform output gateway_instance_name`, `terraform output gateway_zone`, `<PROJECT_ID>`는 `gcloud config get-value project` 로 확인한다. `<USER>`는 VM SSH 사용자, `<KEY_PATH>`는 개인키 파일 경로다(Windows 예: `%USERPROFILE%\.ssh\` 아래의 개인키 파일).
- `HostName`을 IP가 아니라 인스턴스 이름으로 두면 IP가 바뀌거나 공인 IP를 떼어도 설정을 고칠 필요가 없다. `HostKeyAlias`는 `known_hosts`에 호스트 키를 저장·검증할 때 쓰는 이름을 고정한다.
- `ProxyCommand`의 `gcloud.cmd`는 Windows용 gcloud CLI다. PATH에 없으면 `gcloud.cmd` 전체 경로를 적는다.
- VM은 IAP TCP 전달 범위(`35.235.240.0/20`)에서만 22번을 허용한다([README의 IAP SSH 전용](README.md#terraform-vs-docker-역할-구분)). 접속은 `ssh <INSTANCE_NAME>` 로 한다.
- 키 파일 권한이 넓어 `Bad owner or permissions` 가 나면 [README의 Windows PowerShell 해결 절](README.md#windows-powershell에서-ssh-bad-owner-or-permissions-오류-해결)을 따른다.
- 공식 문서: [Connect to Linux VMs using IAP — OpenSSH clients](https://docs.cloud.google.com/compute/docs/connect/ssh-using-iap) · [Use IAP for TCP forwarding](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding) · [`gcloud compute start-iap-tunnel`](https://docs.cloud.google.com/sdk/gcloud/reference/compute/start-iap-tunnel) · [`ssh_config` HostKeyAlias](https://man.openbsd.org/ssh_config#HostKeyAlias)

## 1. 앱 사망

컨테이너 하나가 죽거나 `unhealthy` 가 된 경우다. `restart: unless-stopped` 와 `healthcheck` 덕분에 대부분은 수 초 안에 Docker 가 자동 재시작한다. 그래도 안 올라오면 VM 안에서 아래를 순서대로 실행한다.

```bash
cd /opt/one-gateway/repo/ai/playbooks/one-gateway-recovery
C="docker compose --env-file infra/.env -f infra/gateway/docker-compose.yml"
SERVICE='<SERVICE>'
GATEWAY_DOMAIN='<GATEWAY_DOMAIN>'
$C ps
$C up -d
$C logs --tail=50 "$SERVICE"
$C up -d --force-recreate "$SERVICE"
curl -fsS "https://${GATEWAY_DOMAIN}/healthz"
```

- `<SERVICE>` 는 `$C ps` 에 나온 서비스 이름이다(예: `gateway`, `demo-app`).
- `$C logs` 에 `OOMKilled`·설정 오류가 보이고 반복되면 2절의 설정 롤백으로 넘어간다.

## 2. 설정 롤백

`Caddyfile` 이나 `docker-compose.yml` 변경 직후 502·401·설정 오류가 났을 때다. Git 의 마지막 정상 커밋으로 되돌린다(목표 1분).

```bash
# (1) 로컬 저장소에서: 되돌릴 커밋을 revert하고 push
cd <LOCAL_REPO_ROOT>
BAD_COMMIT_SHA='<BAD_COMMIT_SHA>'
git revert --no-edit "$BAD_COMMIT_SHA" && git push
```

```bash
# (2) VM 안에서: 변경을 당기고 compose·Caddy에 반영
cd /opt/one-gateway/repo/ai/playbooks/one-gateway-recovery
C="docker compose --env-file infra/.env -f infra/gateway/docker-compose.yml"
git -C /opt/one-gateway/repo pull --ff-only
$C up -d
$C exec gateway caddy reload --config /etc/caddy/Caddyfile
```

- 첫 번째 블록은 로컬 저장소에서, 두 번째 블록은 VM 안에서 실행한다.
- 되돌릴 커밋은 `git log --oneline -5` 와 `git show <BAD_COMMIT_SHA>` 로 확인한다. 급하면 `git revert --no-edit HEAD` 로 직전 커밋을 되돌린다.
- `up -d` 는 compose 변경을, `caddy reload` 는 바인드 마운트된 `Caddyfile` 변경을 반영한다.

## 3. VM 교체

SSH 불가·부팅 실패·디스크 고장 등으로 VM 자체를 버려야 할 때다(목표 3–5분). **고정 외부 IP 는 VM 과 분리돼 있어서 Cloudflare DNS 는 바꾸지 않는다.** Terraform 이 새 VM 을 만들면 startup script 가 Docker 설치와 저장소 clone 을 자동으로 한다.

```bash
cd ai/playbooks/one-gateway-recovery
INSTANCE_NAME='<INSTANCE_NAME>'
ZONE='<ZONE>'
GATEWAY_DOMAIN='<GATEWAY_DOMAIN>'
terraform -chdir=infra/terraform apply -replace=google_compute_instance.gateway -auto-approve
terraform -chdir=infra/terraform output gateway_public_ip
gcloud compute scp infra/.env "$INSTANCE_NAME:/opt/one-gateway/repo/ai/playbooks/one-gateway-recovery/infra/.env" --zone "$ZONE" --tunnel-through-iap
gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --tunnel-through-iap --command 'cd /opt/one-gateway/repo/ai/playbooks/one-gateway-recovery && docker compose --env-file infra/.env -f infra/gateway/docker-compose.yml up -d'
curl -fsS "https://${GATEWAY_DOMAIN}/healthz"
```

- `infra/.env` 는 Git 에 없으므로 비밀 저장소나 로컬 보관본에서 가져온다. 절대 저장소·메타데이터에 넣지 않는다.
- `gcloud compute scp` 는 인스턴스가 `RUNNING` 이고 startup script 가 clone 을 끝낸 뒤에 실행한다. `gcloud compute instances describe <INSTANCE_NAME> --zone <ZONE> --format='value(status)'` 로 상태를 확인하고, 실패하면 시리얼 콘솔 로그에서 `[one-gateway-startup]` 문구를 본다.
- 고정 IP 가 미사용 상태로 남는 동안에는 시간당 `$0.010` 이 과금되므로 교체를 오래 끌지 않는다.

## 4. 신규 서비스 5줄 추가

Tier 0 기본 절차다. 서비스는 `docker-compose.yml` 에 5줄, 라우트는 `Caddyfile` 에 5줄을 더한다.

`infra/gateway/docker-compose.yml` 의 `services:` 아래:

```yaml
  new-service:
    image: example/new-service:latest
    restart: unless-stopped
    healthcheck: { test: ["CMD-SHELL", "wget -q --spider http://127.0.0.1:8080/healthz || exit 1"], interval: 15s, timeout: 3s, retries: 5, start_period: 5s }
    networks: [edge]
```

`infra/gateway/Caddyfile` 의 사이트 블록 안(`handle /healthz` 아래):

```caddyfile
	handle_path /new-service/* {
		reverse_proxy new-service:8080 {
			import svc_proxy
		}
	}
```

반영과 확인:

```bash
cd /opt/one-gateway/repo/ai/playbooks/one-gateway-recovery
C="docker compose --env-file infra/.env -f infra/gateway/docker-compose.yml"
GATEWAY_DOMAIN='<GATEWAY_DOMAIN>'
TIER0_MASTER_TOKEN='<TIER0_MASTER_TOKEN>'
$C up -d
$C exec gateway caddy reload --config /etc/caddy/Caddyfile
python3 scripts/validate_gateway.py
curl -fsS -H "Authorization: Bearer $TIER0_MASTER_TOKEN" "https://${GATEWAY_DOMAIN}/new-service/"
```

- `healthcheck` 의 포트·경로(`8080`/`/healthz`)는 실제 이미지에 맞게 바꾼다.
- Tier 0 라우트는 모두 같은 마스터 토큰을 쓴다. 외부인에게 공개하면 안 되는 서비스가 생기면 5절로 승격한다.

## 5. Tier 1 승격

기본은 Tier 0 이고, [README 의 ADR-001 승격 기준](README.md#adr-001-tier-0-을-기본으로-tier-1-은-소수만-승격한다)을 하나라도 만족하는 소수 핵심 서비스만 올린다. GCP Secret Manager 무료 한도(계정 합산 활성 버전 6개) 안에서만 관리한다.

1. Secret Manager 에 전용 시크릿 버전을 만든다: `gcloud secrets versions add <SERVICE>_TOKEN --data-file=- <<< "<SERVICE_TOKEN>"`. 활성 버전이 6개를 넘지 않는지 `gcloud secrets list --format='table(name)'` 와 버전 상태로 확인한다.
2. `Caddyfile` 의 해당 `handle_path` 안에 Tier 0 마스터 검사 대신 서비스 전용 Bearer 검증(`Bearer {$<SERVICE>_TOKEN}`)을 둔다. 토큰 값은 `infra/.env` 가 아니라 Secret Manager 에서 런타임에 주입한다.
3. Cloudflare Access 정책 또는 전용 Service Token 을 붙여 외부 접근 범위를 좁힌다.
4. 외부 Uptime Check 를 `https://<GATEWAY_DOMAIN>/healthz` 또는 서비스 전용 health 경로에 등록하고 알림 대상을 정한다.
5. 변경을 Git 에 커밋한 뒤 `python3 scripts/validate_gateway.py` 와 `python3 -m unittest discover -s scripts -p "test_*.py" -v` 를 통과시키고, 승격 사유·소유자를 README ADR 표에 기록한다.

## 6. 디스크 온라인 확장 (재부팅 없음)

디스크 여유가 부족할 때다. **디스크는 줄일 수 없고 월 비용이 늘어나므로** 리포 주인 승인을 먼저 받는다. 먼저 백업이 있는지 확인한다.

블록마다 필요한 변수를 다시 선언하므로 하나씩 따로 복사해 실행한다.

1) 로컬: 지금 크기를 확인하고 클라우드 디스크를 늘린다. `gcloud` 가 한 번 더 확인을 묻는다.

```bash
VM="<INSTANCE_NAME>"
NEW_GB=50
ZONE="$(gcloud compute instances list --filter="name=$VM" --format='value(zone.basename())')"
DISK="$(gcloud compute instances describe "$VM" --zone="$ZONE" --format='value(disks[0].source.basename())')"
gcloud compute disks describe "$DISK" --zone="$ZONE" --format='value(name,sizeGb,type.basename())'
gcloud compute disks resize "$DISK" --zone="$ZONE" --size="${NEW_GB}GB"
```

2) VM 안: 상태와 계획만 확인한다. 아무것도 바꾸지 않는다.

```bash
SCRIPT=/opt/one-gateway/repo/ai/playbooks/one-gateway-recovery/scripts/grow-root-disk.sh
bash "$SCRIPT"
```

3) VM 안: 파티션과 파일시스템을 넓힌다.

```bash
SCRIPT=/opt/one-gateway/repo/ai/playbooks/one-gateway-recovery/scripts/grow-root-disk.sh
sudo bash "$SCRIPT" --apply
```

- 1번만으로는 `df -h` 가 바뀌지 않을 수 있다. Debian 13 VM 에서는 파티션이 자동으로 커지지 않았고 `growpart` 도 없었다.
- 스크립트는 파티션 표를 백업하고, 시작 위치가 그대로이고 크기가 커졌을 때만 `resize2fs` 를 실행한다. 백업 파일은 VM 밖에도 복사한다.
- `parted` 를 직접 쓸 때 주의: 사용 중인 파티션은 `Yes` 와 `100%` 를 **차례로** 묻는다. 인자로 `Yes 100%` 를 붙이거나 표준 입력을 비워 두면 넓히지 못하고 멈춘다.
- 운영 디스크에서 처음 해 보지 않는다. 명령 형식은 연습용 디스크 파일에서 먼저 확인한다.
- 실측: 30GB → 50GB, 여유 3.4GB → 23GB, 컨테이너 9개 재시작 없음. 확장 뒤 재부팅은 시험하지 않았다.
- 공식 문서: [Increase the size of a persistent disk](https://cloud.google.com/compute/docs/disks/resize-persistent-disk)

## 7. SSH 를 IAP 로 좁히기 (잠기지 않는 순서)

이미 22번이 인터넷에 열린 VM 을 IAP 전용으로 바꿀 때다. **새 길을 확인하기 전에 옛 길을 닫지 않는다.** 방화벽 변경이므로 승인을 먼저 받는다.

블록은 모두 로컬에서 실행하며, 하나씩 따로 복사해도 된다.

1) IAP 길을 추가한다.

```bash
VM="<INSTANCE_NAME>"
ZONE="$(gcloud compute instances list --filter="name=$VM" --format='value(zone.basename())')"
NETWORK="$(gcloud compute instances describe "$VM" --zone="$ZONE" --format='value(networkInterfaces[0].network.basename())')"
gcloud compute instances add-tags "$VM" --zone="$ZONE" --tags=iap-access
gcloud compute firewall-rules create allow-ssh-ingress-from-iap --network="$NETWORK" --direction=INGRESS \
  --action=ALLOW --rules=tcp:22 --source-ranges=35.235.240.0/20 --target-tags=iap-access
```

2) 새 연결로 IAP 접속을 확인하고, 켜져 있는 옛 규칙의 이름을 찾는다. `IAP_OK` 가 나오지 않으면 여기서 멈춘다.

```bash
VM="<INSTANCE_NAME>"
ssh -G "$VM" | grep -i '^proxycommand .*start-iap-tunnel' && ssh "$VM" 'echo IAP_OK'
gcloud compute firewall-rules list --filter='direction=INGRESS AND disabled=false' \
  --format='table(name,network.basename(),sourceRanges.list(),allowed[].map().firewall_rule().list())'
```

3) 옛 규칙은 삭제하지 말고 끈다. IAP 접속이 안 되면 끄지 않고, 끈 뒤 새 연결로 다시 확인한다.

```bash
VM="<INSTANCE_NAME>"
OLD_RULE="<OLD_SSH_RULE>"
if ssh -G "$VM" | grep -qi '^proxycommand .*start-iap-tunnel' && ssh "$VM" true; then
  gcloud compute firewall-rules update "$OLD_RULE" --disabled
  ssh "$VM" 'echo IAP_OK' || gcloud compute firewall-rules update "$OLD_RULE" --no-disabled
else
  echo "중단: IAP 접속을 확인하지 못해 규칙을 끄지 않았다"
fi
```

- `ssh` 는 0절의 `ProxyCommand` 설정을 쓴다. 기존 키를 그대로 쓰므로 새 키가 생기지 않는다. `gcloud compute ssh` 는 전용 키가 없으면 새로 만들어 등록한다.
- `ssh -G` 검사는 옛 길로 접속해 놓고 성공으로 착각하는 일을 막는다.
- 규칙은 네트워크 전체에 걸릴 수 있다. 끄기 전에 같은 네트워크의 다른 VM 이 그 규칙을 쓰는지 확인한다.
- 80/443 은 터널로 옮긴 뒤 외부에서 200 을 확인하고 나서 같은 방법으로 끈다.
- 롤백:

```bash
OLD_RULE="<OLD_SSH_RULE>"
gcloud compute firewall-rules update "$OLD_RULE" --no-disabled
```
