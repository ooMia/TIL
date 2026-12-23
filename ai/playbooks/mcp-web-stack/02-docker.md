# 02. Docker CE + Compose v2 설치

[← 이전: 01-swap.md](01-swap.md) · [진입점 README](README.md) · [다음: 03-deploy-stack.md →](03-deploy-stack.md)

**목표:** VM에 Docker Engine(CE)과 `docker compose` v2 플러그인을 설치하고, 배포 사용자가 sudo 없이 `docker`를 쓸 수 있게 `docker` 그룹에 넣는다.

## 운영체제별 차이 (실측)

| 항목 | 모두의AI실험실 — Rocky Linux 8.10 | GCP canary — Debian GNU/Linux 13 (trixie) |
| --- | --- | --- |
| 패키지 관리자 | `dnf` | `apt-get` |
| Docker 공식 저장소 | `https://download.docker.com/linux/centos/docker-ce.repo` (`$releasever` → `8`) | `https://download.docker.com/linux/debian` (`trixie`) |
| 설치한 패키지 | `docker-ce 26.1.3`, `containerd.io 1.6.32`, `docker-compose-plugin 2.27.0` | `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin`, `docker-compose-plugin` |
| 버전 확인 | `Docker version 26.1.3`, `Docker Compose version v2.27.0` | `Docker version 29.10.2, build 57d3ebd`, `Docker Compose version v5.8.1` |
| 서비스 | `systemctl enable --now docker` | `systemctl enable --now docker` |
| 사용자·그룹 | 배포 사용자를 `docker` 그룹에 추가 | 사용자가 이미 `docker` 그룹(1001)에 포함돼 sudo 없이 실행 가능, sudo 비밀번호 없는 권한 확인 |
| 참고 관측 | SELinux Disabled, firewalld inactive | `docker compose` 버전이 v5 계열 |

- `bootstrap.sh`는 `docker` 명령, `docker compose version`(v2, **2.24+** 요구), `docker info`(데몬 접근)를 확인한다. `docker` 그룹을 바꾼 뒤에는 새 셸에서 확인한다.
- 주의: Docker 공식 저장소는 OS 코드네임·메이저 버전에 따라 패키지가 없을 수 있다. 저장소 추가 전에 `cat /etc/os-release`로 `ID`와 `VERSION_CODENAME`을 확인한다.

## Rocky Linux 8.10 (RHEL 계열)

```bash
sudo dnf install -y dnf-plugins-core ca-certificates curl
sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"   # root로 배포하면 생략 가능
# 새 셸 또는
newgrp docker
```

- Rocky 8의 `$releasever`는 `8`로 확장된다. 배포를 `root`로 할 때는 `/root/mcp-web-stack`가 원격 경로가 된다.
- 참고: `dnf config-manager` 대신 repo 파일을 직접 쓰는 방식은 [Docker 공식 문서(RHEL)](https://docs.docker.com/engine/install/rhel/)·[CentOS](https://docs.docker.com/engine/install/centos/)를 따른다.

## Debian 13 trixie

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git openssl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
# 새 셸 또는
newgrp docker
```

- 공식 절차는 [Docker Engine 설치: Debian](https://docs.docker.com/engine/install/debian/)과 [Compose 플러그인](https://docs.docker.com/compose/install/linux/)을 따른다.
- 이 VM에서는 설치 직후 사용자가 `docker` 그룹에 있어 `sudo` 없이 `docker compose --profile browser-tools ps`가 동작했다.

## 검증

```bash
docker --version
docker compose version      # v2.24 이상
docker info > /dev/null && echo DOCKER_OK
id -nG "$USER" | tr ' ' '\n' | grep -x docker && echo IN_DOCKER_GROUP
systemctl is-active docker
```

기대값: 버전 출력, `DOCKER_OK`, `IN_DOCKER_GROUP`, `active`. 그룹에 막 추가했다면 재로그인(또는 `newgrp docker`) 뒤에 확인한다.

## `scaffold.sh`로 실행

```bash
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules docker --dry-run   # 계획 출력
sudo bash ai/playbooks/mcp-web-stack/scaffold.sh --modules docker        # 실제 설치
```

스크립트는 `/etc/os-release`의 `ID`를 보고 `dnf` 계열(`rocky`, `rhel`, `centos`, `almalinux`)과 `apt` 계열(`debian`, `ubuntu`)을 나눠 공식 저장소를 추가하고, `systemctl enable --now docker`, `DEPLOY_USER`(기본 `SUDO_USER` 또는 `$USER`)의 `docker` 그룹 추가까지 수행한다.

## 바꿔 쓰는 곳

| 값 | 기본 | 설명 |
| --- | --- | --- |
| `DEPLOY_USER` | `$SUDO_USER` 또는 `$USER` | `docker` 그룹에 넣을 사용자 |
| 배포 경로 | `$HOME/mcp-web-stack` | 03 모듈 및 CI 워크플로(`${HOME}/mcp-web-stack`)와 맞춘다 |

## 주의·실패 대응

- `docker info`가 permission denied이면 그룹 변경이 새 셸에 반영되지 않은 것이다. `newgrp docker` 또는 재로그인.
- RHEL 계열에서 `podman`이 기본 설치된 경우 `docker` 명령과 충돌할 수 있다(이 VM들에는 미설치). `command -v docker`로 경로를 확인한다.
- 이 VM들에서는 아웃바운드 443이 열려 있어 `registry-1.docker.io`에 도달했다. 폐쇄망 환경이면 미러를 검토하되, 이미지 신뢰 경계가 달라진다.
- VM 방화벽(firewalld 등)을 새로 켜는 경우에도 이 스택은 호스트 포트를 공개하지 않으므로 인바운드 규칙을 열 필요가 없다(04 모듈).

[← 이전: 01-swap.md](01-swap.md) · [진입점 README](README.md) · [다음: 03-deploy-stack.md →](03-deploy-stack.md)
