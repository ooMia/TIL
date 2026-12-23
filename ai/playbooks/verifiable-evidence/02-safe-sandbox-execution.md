# 02 · 안전한 격리 샌드박스 실행 체크리스트 (CI 밖 단발 검증)

**목표**: GitHub Actions로 돌리기 어려운 단발·동적 검증을 CI 밖에서 해야 할 때, 임의 코드를 **강제 격리된 일회성 샌드박스**에서만 실행하고, 그 결과를 정직하게 `unverified-local` 영수증으로 남긴다.

> 이 모듈의 예시는 Linux 컨테이너 기준이다. 이 작업 환경에는 Docker·Podman이 없어 **명령을 실제 실행해 확인하지 못했고**, Docker/Podman 공식 문서의 플래그 정의를 기준으로 정리했다.

---

## 1. 적용 전에 먼저 되묻는다

1. **정말 CI 밖이어야 하는가?** 같은 일을 GitHub Actions 일회성 러너에서 할 수 있으면 [01 모듈](01-github-actions-evidence.md)로 간다. CI 밖 실행은 공개 Run URL이 없어 항상 `unverified-local`이다.
2. **어디서 도는가?** 아래 중 하나만 허용한다.
   - **일회성 전용 VM**(서비스·시크릿·터널이 없는 새 VM, 작업 후 삭제), 또는
   - **격리된 작업 워크스테이션의 네트워크 없는 컨테이너/Wasm 샌드박스**(아래 체크리스트 전부 충족).
3. **공용 MCP VM(예: `one-gateway`처럼 `mcp.example.com`/`canvas.example.com`이 도는 서비스 호스트)이면 실행하지 않는다.**
   - 그 VM에는 서비스 토큰·`cloudflared` 터널·Caddy·Docker 데몬이 함께 있어 시크릿 유출·호스트 침해·OOM·내부망 SSRF 위험이 서비스로 바로 번진다. 컨테이너로 격리해도 커널·메모리·디스크는 같은 호스트의 것이다.

---

## 2. 강제 격리 체크리스트 (전부 만족해야 실행)

| # | 항목 | Docker / Podman 플래그 | 확인 방법 |
| --- | --- | --- | --- |
| 1 | **네트워크 완전 차단** | `--network none` | 컨테이너 안에서 `curl`·소켓 연결 실패. `docker inspect`의 `.HostConfig.NetworkMode == "none"` |
| 2 | **루트 파일시스템 읽기 전용** | `--read-only` | `touch /x` 실패. `.HostConfig.ReadonlyRootfs == true` |
| 3 | **쓰기 임시 영역만 허용** | `--tmpfs /tmp:rw,noexec,nosuid,size=64m` | `/tmp` 외 쓰기 실패, `/tmp`에서 실행 파일 실행 불가(`noexec`) |
| 4 | **비루트 사용자** | `--user 65534:65534`(nobody) 또는 이미지의 비루트 uid | `id -u` ≠ 0 |
| 5 | **권한( capability ) 제거** | `--cap-drop ALL` | `.HostConfig.CapDrop == ["ALL"]` |
| 6 | **권한 상승 차단** | `--security-opt no-new-privileges` | `.HostConfig.SecurityOpt`에 `no-new-privileges` 포함 |
| 7 | **기본 seccomp 유지** | (기본값 유지, `seccomp=unconfined`·`--privileged` 금지) | `.HostConfig.Privileged == false` |
| 8 | **메모리 제한(+스왑 금지)** | `--memory 256m --memory-swap 256m` | `.HostConfig.Memory == 268435456` |
| 9 | **CPU 제한** | `--cpus 1.0` | `.HostConfig.NanoCpus == 1000000000` |
| 10 | **프로세스 수 제한** | `--pids-limit 64` | `.HostConfig.PidsLimit == 64` |
| 11 | **파일 핸들 제한** | `--ulimit nofile=64:64` | 컨테이너 안 `ulimit -n` |
| 12 | **타임아웃** | 바깥에서 `timeout -k 5 30s docker run ...`(또는 `evidence.py record --timeout 30`) | 시간 초과 시 종료 코드 124 |
| 13 | **시크릿 환경변수 0개** | `docker run`에 `-e`/`--env-file`을 쓰지 않는다. 직접 실행은 `env -i`로 시작 | 컨테이너 안 `env`에 토큰·키·세션 변수 0개 |
| 14 | **호스트 마운트 최소화** | 소스는 `--mount type=bind,src=<작업트리>,dst=/work,readonly` (읽기 전용). 결과가 필요하면 별도 빈 쓰기 볼륨 하나만 | `.HostConfig.Binds`/`Mounts`에 민감 경로·`docker.sock` 없음 |
| 15 | **이미지 고정** | `image@sha256:<digest>`(태그 대신 digest) | 이미지가 공개·재현 가능, `--pull`은 한 번만 |
| 16 | **일회성** | `--rm` | 실행 뒤 컨테이너·익명 볼륨이 남지 않음 |
| 17 | **호스트 네임스페이스·장치 미공유** | `--pid`/`--ipc`/`--uts`/`--userns host` 금지, `--device` 금지, `--network host` 금지 | `.HostConfig.PidMode` 등이 비어 있음 |

### 실행 명령 템플릿 (Docker)

```bash
# 예시일 뿐, 실제 digest·경로는 검증 대상에 맞게 채운다.
IMAGE="python:3.12-slim@sha256:<64자-image-digest>"
timeout -k 5 30s docker run --rm \
  --network none \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --user 65534:65534 \
  --cap-drop ALL \
  --security-opt no-new-privileges \
  --memory 256m --memory-swap 256m \
  --cpus 1.0 \
  --pids-limit 64 \
  --ulimit nofile=64:64 \
  --mount type=bind,src="$PWD",dst=/work,readonly \
  --workdir /work \
  "$IMAGE" \
  python3 -I -m unittest discover -s ai/playbooks/verifiable-evidence/scripts -p "test_*.py"
```

- `-I`(isolated mode)는 Python이 사용자 site·`PYTHONPATH`·현재 디렉터리 자동 추가를 하지 않게 한다. `PYTHONPATH`가 필요 없으면 붙인다.
- `docker run`은 `-e`/`--env-file`을 주지 않는 한 호스트 환경변수를 넘기지 않는다. 그래도 이미지·러너가 넣는 기본 변수(`PATH`, `HOME`, `HOSTNAME` 등)만 있는지 `env`로 한 번 확인한다.
- **Podman(rootless)**도 같은 플래그를 지원한다([`podman-run(1)`](https://docs.podman.io/en/latest/markdown/podman-run.1.html)). rootless Podman은 사용자 네임스페이스로 동작해 호스트 root 권한이 없다([Docker Docs · Rootless](https://docs.docker.com/engine/security/rootless/)는 Docker rootless 모드 설명).
- 더 강한 커널 격리가 필요하면 **gVisor(`runsc`)** 런타임을 쓴다([gVisor Docs · Docker quick start](https://gvisor.dev/docs/user_guide/quick_start/docker/)). VM 경계가 필요하면 Firecracker/Kata 같은 경량 VM 샌드박스를 검토한다.
- **Wasm/Pyodide**는 호스트 파일시스템·네트워크 없이 브라우저/샌드박스 안에서 계산만 하는 검증(순수 함수·해시·포맷 검사)에 적합하다([Pyodide Docs](https://pyodide.org/en/stable/usage/quickstart.html)). 단, 네이티브 바이너리·OS 기능 테스트에는 부적합하다.

### 실행 후 격리 설정이 실제로 적용됐는지 확인

```bash
# 실행 중 컨테이너 이름을 <cid>로 잡았다면
docker inspect --format '{{json .HostConfig}}' <cid> | python3 -m json.tool | \
  grep -E 'NetworkMode|ReadonlyRootfs|Memory|NanoCpus|PidsLimit|CapDrop|SecurityOpt|Privileged'
docker inspect --format '{{json .Config.User}}' <cid>
```

기대값 예: `NetworkMode: "none"`, `ReadonlyRootfs: true`, `Memory: 268435456`, `NanoCpus: 1000000000`, `PidsLimit: 64`, `CapDrop: ["ALL"]`, `SecurityOpt: ["no-new-privileges"]`, `Privileged: false`.

---

## 3. 공용 MCP VM과의 물리·논리 분리

| 구분 | 내용 | 허용 여부 |
| --- | --- | --- |
| **물리 분리** | 서비스 VM(예: `one-gateway`/모두의AI실험실)과 다른 VM·호스트. 시크릿·터널·서비스가 없고, 작업 후 파기 | ✅ 권장 (특히 신뢰할 수 없는 코드) |
| **논리 분리** | 같은 호스트 안에서 별도 네트워크(`--network none`)·읽기 전용 FS·비루트·자원 제한 컨테이너. 커널·메모리·디스크는 공유 | ⚠️ 우리 저장소 코드처럼 **덜 적대적인** 코드의 단발 검증만 |
| **같은 Docker 데몬·호스트 네트워크 공유** | `--network host`, `/var/run/docker.sock` 마운트, 서비스 컨테이너와 같은 네트워크 | ❌ 금지 |
| **공용 MCP VM 위에서 직접 실행** | 기존 MCP 서비스가 도는 VM의 셸·컨테이너에서 검증 코드 실행 | ❌ 금지 |

주의할 점:

- 같은 VM의 논리 분리는 **OOM·디스크 고갈을 막지 못한다**. VM 메모리 한도(예: e2-small 2 GB)를 넘으면 같은 VM의 MCP 서비스가 함께 죽는다. 메모리·CPU·pids·디스크 제한을 반드시 건다.
- Docker 데몬은 root 권한으로 동작한다. 샌드박스 컨테이너에 `docker.sock`을 넣으면 호스트를 장악할 수 있으므로 넣지 않는다.
- `--privileged`, `--cap-add`, `seccomp=unconfined`, `apparmor=unconfined`는 쓰지 않는다.
- 샌드박스에 쓰는 이미지·스크립트에는 서비스 토큰·터널 자격을 넣지 않는다. 작업 트리는 **읽기 전용**으로만 넣는다.

---

## 4. 시크릿 env 0개 확인

```bash
# 컨테이너 안 환경변수 점검(허용: PATH, HOME, HOSTNAME, LANG/LC_*, PYTHON_VERSION 등 런타임 기본값)
docker run --rm --network none --read-only --user 65534:65534 \
  --cap-drop ALL --security-opt no-new-privileges \
  --memory 128m --cpus 0.5 --pids-limit 32 \
  python:3.12-slim@sha256:<64자-image-digest> env
```

- 출력에 `TOKEN`, `KEY`, `SECRET`, `PASSWORD`, `GITHUB_TOKEN`, `AWS_*`, `GOOGLE_*` 같은 이름이 하나라도 있으면 중단한다.
- 호스트에서 직접 실행할 때는 `env -i PATH=/usr/bin:/bin HOME=/nonexistent LC_ALL=C.UTF-8`로 시작한다(상속 env 0개).
- 명령줄 인자·마운트 경로에도 비밀값을 넘기지 않는다(프로세스 목록에 보인다).
- 스크립트가 필요로 하는 값은 `evidence.py`가 요구하는 것처럼 비밀이 아닌 메타데이터(SHA, 타임스탬프)뿐이어야 한다.

---

## 5. 실행 기록 → `unverified-local` 영수증

오프라인 샌드박스 실행은 공개 Run URL이 없으므로 **항상 `unverified-local`**이다. 실행 결과는 `evidence.py record`로 남긴다.

```bash
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py record \
  --timeout 30 \
  --commit-sha "$(git rev-parse HEAD)" \
  --out evidence.json -- \
  timeout -k 5 30s docker run --rm --network none --read-only \
    --tmpfs /tmp:rw,noexec,nosuid,size=64m \
    --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges \
    --memory 256m --memory-swap 256m --cpus 1.0 --pids-limit 64 \
    --ulimit nofile=64:64 \
    --mount type=bind,src="$PWD",dst=/work,readonly --workdir /work \
    python:3.12-slim@sha256:<64자-image-digest> \
    python3 -I -m unittest discover -s ai/playbooks/verifiable-evidence/scripts -p "test_*.py"
```

- 타임아웃은 격리 경계 바깥(`evidence.py --timeout` 또는 `timeout` 명령)에 둔다. 컨테이너 안에만 두면 컨테이너가 멈췄을 때 바깥에서 끊을 수 없다.
- 이 결과를 이슈·PR에 쓸 때는 "검증됨"이 아니라 **"미검증 로컬(격리 샌드박스) 실행 — exit_code N, 공개 Run URL 없음"**으로 적는다. `validate --require-verified`는 이 영수증을 거부한다.

---

## 6. 실패 시 대응

| 증상 | 원인 예 | 조치 |
| --- | --- | --- |
| `docker: command not found` 또는 권한 오류 | 호스트에 런타임 없음/루트 권한 | 강제로 설치하지 말고 [01 모듈](01-github-actions-evidence.md) CI 러너로 옮긴다 |
| 테스트가 네트워크 오류로 실패 | 의존성 다운로드 필요 | 이미지에 의존성을 미리 넣거나(고정 digest) CI에서 실행. `--network none`을 풀지 않는다 |
| `Read-only file system` | 테스트가 작업 트리·루트에 쓰기 | 쓰기 대상만 `/tmp`(tmpfs)나 별도 빈 볼륨으로 옮긴다 |
| OOM(종료 코드 137) | `--memory` 초과 | 한도를 함부로 올리지 말고(VM 전체 메모리 고려) 테스트를 나누거나 CI 러너로 옮긴다 |
| 타임아웃(124) | 무한 루프·대기 | 무한 대기 원인을 고치고, 타임아웃을 유지한다 |
| 컨테이너에 시크릿이 보임 | `-e`, 호스트 env 상속, 이미지에 포함 | 즉시 폐기하고 토큰 회전을 검토한다. 실행 기록은 남기지 않는다 |

---

## 7. 공식 문서

- [Docker Docs · `docker container run`](https://docs.docker.com/reference/cli/docker/container/run/) — `--network`, `--read-only`, `--tmpfs`, `--user`, `--cap-drop`, `--security-opt`, `--memory`, `--memory-swap`, `--cpus`, `--pids-limit`, `--ulimit`
- [Docker Docs · Engine security](https://docs.docker.com/engine/security/) — seccomp 기본 프로필, 이미지 신뢰
- [Docker Docs · Rootless mode](https://docs.docker.com/engine/security/rootless/)
- [Podman Docs · `podman-run(1)`](https://docs.podman.io/en/latest/markdown/podman-run.1.html)
- [gVisor Docs · Docker quick start](https://gvisor.dev/docs/user_guide/quick_start/docker/)
- [Pyodide Docs · Quickstart](https://pyodide.org/en/stable/usage/quickstart.html)
