# Tailscale Userspace Networking + 무키(Identity) SSH 플레이북 (tailscale-userspace-keyless-ssh)

`root`도 `/dev/net/tun`도 `ssh`도 `tailscale`도 없는 **비특권 에이전트 샌드박스(`uid=1000`)** 에서 공식 정적 Tailscale 바이너리로 **userspace networking + SOCKS5**에 임시로 붙고, **태그 기반 최소 권한 ACL**로 좁힌 대상 VM에 **개인키 없는(Identity) Tailscale SSH**로 명령을 실행하는 모듈형 플레이북이다. 2026-12-30(KST) 실측에서 나온 명령·오류·출력만 담았고, 공개 22번 포트는 `0`개로 둔다.

> **개인정보·실값 없음.** 실제 이메일·SSH 사용자명·tailnet DNS(`*.ts.net`)·Tailscale IP(`100.x.y.z`)·머신/호스트 이름·전용 태그 이름·Auth Key·GCP 프로젝트 ID·도메인은 쓰지 않는다. 이 문서의 값은 모두 플레이스홀더다: `<TAILNET_VM_IP>` · `<VM_HOSTNAME>` · `<AGENT_HOSTNAME>` · `<SSH_USER>` · `<TAG_AGENT>` · `<TAG_TARGET>` · `<SOCKS_PORT>` · `<AUTH_KEY_ENV>` · `<TS_DIR>` · `<STATE_FILE>` · `<SOCK_FILE>` · `<TS_VERSION>` · `<DERP_REGION>`.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 없애는가 | [§1](#purpose) |
| 구조 | 샌드박스 userspace tailscaled → SOCKS5 → VM Tailscale SSH | [§2](#architecture) |
| 플레이스홀더·사전 조건·실행 환경 | 변수표, 도구, 성공 기준 | [§3](#variables) |
| 4-1 정적 바이너리 준비 | `pkgs.tailscale.com/stable/?mode=json` → `tailscale_<VER>_amd64.tgz` | [§4-1](#step-binary) |
| 4-2 userspace 데몬 + 임시 노드 합류 | `tailscaled --tun=userspace-networking` · `tailscale up` · `trap` 종료 | [§4-2](#step-up) |
| 4-3 태그 기반 최소 권한 ACL | **함정 #1** `invalid dst : autogroup:member` · HuJSON 전체 예시 | [§4-3](#step-acl) |
| 4-4 성공 판정 | **함정 #3** `status --json` 4항목 + `tailscale ping` | [§4-4](#step-verify) |
| 4-5 SOCKS5 → SSH 배너 확인 | `socks_rep=0` · `SSH-2.0-Tailscale` | [§4-5](#step-socks5) |
| 4-6 무키 SSH 실행(`paramiko` over SOCKS5) | `auth_none` · `recv(4096)` EOF 루프 | [§4-6](#step-ssh) |
| 함정 3선 요약 | 증상 → 원인 → 해결 → 확인 | [§5](#traps) |
| 보안 비교 | GCP IAP SSH(사람 터미널용) vs Tailscale userspace + ACL + 무키 SSH(에이전트용) | [§6](#comparison) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§7](#public-private-boundary) |
| 검증 결과·범위 | 실측 vs 확인 안 함 | [§8](#evidence) |
| 공식 근거 | 확인한 공식 문서 | [§9](#sources) |
| 한계·범위 밖 | 다루지 않는 것 | [§10](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- `root`·`/dev/net/tun`·`ssh`·`tailscale`이 모두 없는 비특권 샌드박스에서 대상 VM의 명령을 자동 실행한다.
- **개인키 파일 0개, 공개 22번 포트 0개**로 붙는다. Tailscale SSH는 tailnet 신원(WireGuard 노드 키)으로 인증하고, SSH 프로토콜 인증 단계는 `none` 방식으로 처리한다([§9](#sources)).
- 데몬을 상시 방치하지 않는다. `tailscaled`는 **명령 1개 안에서만** 백그라운드로 살고, 같은 명령을 빠져나갈 때 `trap`이 내린다([§4-2](#step-up)).

### 적용 조건 (이럴 때 쓴다)

- 에이전트 샌드박스가 `uid=1000`이고 `/dev/net/tun`이 없어 `tailscaled`를 `--tun=userspace-networking`으로만 띄울 수 있을 때 — [§4-2](#step-up)
- 에이전트 샌드박스에 `ssh`·`tailscale` 바이너리가 없어 정적 바이너리를 직접 받아야 할 때 — [§4-1](#step-binary)
- Tailscale Admin에서 정책 저장이 `invalid dst : autogroup:member`로 거절됐을 때 — **함정 #1** [§4-3](#step-acl)
- `tailscale status --json`에서 `Peer count: 0`이거나 대상이 `Tags: None`으로 보일 때 — **함정 #2** [§4-3](#step-acl)·[§4-4](#step-verify)
- 시스템 `ssh` 없이 Tailscale SSH에 붙어 명령을 1회 실행하고 stdout 전체를 받아야 할 때 — [§4-6](#step-ssh)

### 적용하지 않을 때

- **사람이 Windows 터미널(Nushell)에서** VM에 대화형 셸로 붙을 때 → [`gcp-iap-ssh-windows-nushell`](../gcp-iap-ssh-windows-nushell/README.md)(IAP 터널 + `ssh.exe`).
- `sbx` microVM이 **SSH 서버**가 되는 구조, `sbx policy`, OAuth client 기반 Auth Key 발급·폐기·교체 자동화 → [`local-sandbox-validation`](../local-sandbox-validation/README.md#sandbox-access)(§3.1, §3.4).
- Tailscale Funnel, 서브넷 라우터, exit node, Tailscale SSH `check` 모드·세션 녹화 → 이 플레이북 범위 밖([§10](#limits)).

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| `root` 없이 `--tun=tailscale0`(기본 커널 tun) 시도 | `/dev/net/tun` 생성에는 권한이 필요해 실패한다 | `tailscaled --tun=userspace-networking --socks5-server=127.0.0.1:<SOCKS_PORT>`([§4-2](#step-up)) |
| `tailscaled`를 백그라운드에 두고 방치 | 1회용 작업이 끝나도 데몬·상태·소켓이 남는다 | 한 명령 안에서 기동하고 `trap 'kill "$PID" …' EXIT`로 종료([§4-2](#step-up)) |
| `--authkey` 값을 명령줄·파일에 리터럴로 쓰기 | 셸 히스토리·로그·화면에 평문이 남는다 | 환경변수 이름만 쓰고 bash 간접 참조 `${!AUTH_KEY_ENV}`로 주입([§4-2](#step-up)) |
| ACL `dst`에 `autogroup:member` | SSH `dst`에서 허용되지 않아 정책 저장이 거절된다 | 대상 전용 태그 `<TAG_TARGET>`를 `tagOwners`에 정의하고 `grants`·`ssh`·`tests`를 태그로 좁힌다([§4-3](#step-acl)) |
| 소스·대상에 태그를 섞거나 서로 바꿔 달기 | 대상이 규칙에서 빠지거나, VM이 거꾸로 다른 태그로 SSH 가능해져 최소 권한 위반 | 에이전트는 `<TAG_AGENT>`만, 대상 VM은 `<TAG_TARGET>`만([§4-3](#step-acl) 함정 #2) |
| `ch.recv(65536)`을 한 번만 호출 | 출력이 다 오기 전에 빈 값이 와 stdout이 잘린다 | EOF까지 `recv(4096)` 루프([§4-6](#step-ssh)) |

<a id="architecture"></a>
## 2. 구조

```
┌─ 에이전트 샌드박스 (uid=1000 · root/tun/ssh/tailscale 없음) ─────────────────────┐
│ tailscaled --tun=userspace-networking --socks5-server=127.0.0.1:<SOCKS_PORT>      │
│ tailscale up --authkey="${!AUTH_KEY_ENV}" --hostname="<AGENT_HOSTNAME>"           │
│              --accept-dns=false --ssh=false                                       │
│   → tailnet 노드 <AGENT_HOSTNAME> · 태그 <TAG_AGENT>                              │
│ paramiko: SOCKS5 127.0.0.1:<SOCKS_PORT> → <TAILNET_VM_IP>:22                      │
└───────────────────────────────────┬───────────────────────────────────────────────┘
                                    │ SOCKS5 · WireGuard(end-to-end)
                                    ▼
         Tailscale ACL: src <TAG_AGENT> → dst <TAG_TARGET> · tcp:22
                        ssh accept · src <TAG_AGENT> → dst <TAG_TARGET> · users autogroup:nonroot
                                    ▼
┌─ 대상 VM (<VM_HOSTNAME>) ─────────────────────────────────────────────────────────┐
│ tailscaled + Tailscale SSH(--ssh) · 태그 <TAG_TARGET>만                           │
│ SSH banner: SSH-2.0-Tailscale · 인증: none (신원은 WireGuard 노드 키)             │
└───────────────────────────────────────────────────────────────────────────────────┘
```

- **userspace networking:** `tailscaled`가 커널 tun 없이 **SOCKS5 또는 HTTP 프록시**로 동작한다. `--socks5-server`는 Tailscale v1.8 이상에서 쓸 수 있고, 공식 문서는 ephemeral 노드 + Auth Key와 함께 쓰기를 권장한다.
- **임시 노드:** Auth Key에 태그가 붙으면 그 키로 등록된 장치는 키의 태그 신원을 가진다. 키를 Ephemeral로 만들면 노드가 비활성 상태로 잠시 지나면 tailnet에서 자동 제거된다(FinOps: 플랜별 월 한도 내 무료, 4시간 이상 유지되면 일반 태그 장치로 계산).
- **Tailscale SSH:** WireGuard 노드 키로 인증·암호화하고, SSH 인증 단계는 `none` 인증 타입으로 처리한다. tailnet에서 들어오는 트래픽의 `22`번만 점유하므로 VM의 공개 방화벽이 22를 닫고 있어도 동작한다. 이 플레이북은 IPv4 Tailscale 주소(`<TAILNET_VM_IP>`)로 직접 붙고, `--accept-dns=false`라 MagicDNS 이름은 쓰지 않는다.

<a id="variables"></a>
## 3. 플레이스홀더·사전 조건·실행 환경

### 변수

| 플레이스홀더 | 의미 | 예 |
| --- | --- | --- |
| `<TS_DIR>` | 정적 바이너리·상태·소켓·로그를 둘 로컬 디렉터리 | `./.work/tailscale` |
| `<TS_VERSION>` | `pkgs.tailscale.com/stable/?mode=json`의 `TarballsVersion` | `1.106.6` |
| `<SOCKS_PORT>` | `tailscaled`가 `127.0.0.1`에 여는 SOCKS5 포트 | `1055` |
| `<STATE_FILE>` | `tailscaled` 상태 파일 | `<TS_DIR>/tailscaled.state` |
| `<SOCK_FILE>` | `tailscaled` 제어 소켓 | `<TS_DIR>/tailscaled.sock` |
| `<AUTH_KEY_ENV>` | Auth Key 값이 들어 있는 **환경변수의 이름**(값이 아니다) | `TAILSCALE_AGENT_AUTH_KEY` |
| `<AGENT_HOSTNAME>` | 에이전트 노드 이름 | `agent-01` |
| `<TAG_AGENT>` | 에이전트 노드 태그 | `tag:agent` |
| `<VM_HOSTNAME>` | 대상 VM의 Tailscale 머신 이름 | `target-vm` |
| `<TAG_TARGET>` | 대상 VM 전용 태그 | `tag:target` |
| `<TAILNET_VM_IP>` | 대상 VM의 Tailscale IPv4(`100.x.y.z`) | — |
| `<SSH_USER>` | 대상 VM에 실제로 존재하는 비-root 계정 | `deploy` |
| `<DERP_REGION>` | `tailscale ping`이 출력하는 DERP 릴레이 지역 코드 | — |

### 공통 실행 환경

- **에이전트 샌드박스:** Linux x86_64 컨테이너 · 비-root `uid=1000` · bash · `curl` · `tar` · `python3`(3.12) · `pip` · `git`. `ssh`·`gcloud`·`tailscale`·`/dev/net/tun`은 없다.
- **`cwd`:** 어디든. 경로는 모두 `<TS_DIR>` 기준으로 지정한다.
- **검증한 버전:** Tailscale 정적 바이너리 `1.106.6` · Python `paramiko 5.1.0` · 대상 VM Debian 12(`6.1.0-*-cloud-amd64`).
- **키 주입:** Auth Key는 환경변수 `<AUTH_KEY_ENV>`로만 받는다. 문서·명령·파일에 값을 쓰지 않고, `echo`·로그 출력으로 값을 찍지 않는다.

### 사전 조건 (하나라도 어긋나면 §4-4·§4-5에서 멈춘다)

| 항목 | 확인(에이전트 샌드박스 · bash) | 성공 기준 |
| --- | --- | --- |
| 비특권 샌드박스 | `id -u` · `test -e /dev/net/tun; echo "tun=$?"` | `1000` · `tun=1`(없음 → userspace 필수) |
| 필요한 도구 | `for c in curl tar python3; do command -v "$c"; done` | 세 경로 모두 출력 |
| paramiko | `python3 -c "import paramiko; print(paramiko.__version__)"` | 버전 출력(없으면 `pip install paramiko`) |
| Auth Key 환경변수 | `AUTH_KEY_ENV="<AUTH_KEY_ENV>"; [ -n "${!AUTH_KEY_ENV:-}" ] && echo set` | `set`(값은 출력하지 않는다) |
| Auth Key 태그 | Admin Console → Keys → 해당 키의 Tags | `<TAG_AGENT>`가 붙어 있음(에페메랄 권장) |
| 대상 VM의 Tailscale SSH | VM에서 `tailscale up --ssh` 실행 중 · 대상 기기에 `<TAG_TARGET>` 부여 | §4-4의 `sshHostKeys`·`Online` |
| ACL 정책 | §4-3 정책 저장 · `tests` 통과 | 저장 성공 |
| 공개 22 포트 | VM 방화벽·클라우드 방화벽에 `0.0.0.0/0:22` 허용이 없음 | tailnet 경유로만 접속 |

<a id="step-binary"></a>
## 4-1. 정적 바이너리 준비

- **실행 환경:** 에이전트 샌드박스 Linux x86_64 · bash · `uid=1000` · **`cwd`:** 어디든
- **사전 조건:** `curl`·`tar`·`python3` · `https://pkgs.tailscale.com/stable/` 접근 가능

```bash
# 실행 환경: 에이전트 샌드박스 Linux x86_64 (bash, uid=1000) · cwd: 어디든
# 사전 조건: curl·tar·python3, pkgs.tailscale.com 접근 가능
set -euo pipefail
TS_DIR="<TS_DIR>"
mkdir -p "$TS_DIR"
VER="$(curl -sS 'https://pkgs.tailscale.com/stable/?mode=json' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["TarballsVersion"])')"
echo "tailscale_version=$VER"
curl -fsSL "https://pkgs.tailscale.com/stable/tailscale_${VER}_amd64.tgz" \
  | tar -xz -C "$TS_DIR" --strip-components=1
ls -la "$TS_DIR/tailscale" "$TS_DIR/tailscaled"
```

- **성공 기준:** `tailscale_version=<TS_VERSION>`가 출력되고, 마지막 줄이 `tailscale`과 `tailscaled` 실행 파일 2개를 출력한다(실측 `1.106.6`, `-rwxr-xr-x`).
- 아키텍처가 `x86_64`가 아니면 파일명의 `amd64`를 맞는 이름(`arm64` 등)으로 바꾼다. 공식 문서의 압축 파일 이름은 `tailscale_<version>_<architecture>.tgz`다.
- `--strip-components=1`은 압축 안의 `tailscale_<version>_amd64/` 폴더를 벗겨 `<TS_DIR>` 바로 아래에 바이너리를 둔다.

<a id="step-up"></a>
## 4-2. userspace 데몬 기동 + 임시 노드 합류

- **실행 환경:** 에이전트 샌드박스 Linux x86_64 · bash · `uid=1000` · **`cwd`:** 어디든
- **사전 조건:** §4-1 완료 · 환경변수 `<AUTH_KEY_ENV>`에 Auth Key 주입(값은 절대 출력하지 않음)

```bash
# 실행 환경: 에이전트 샌드박스 Linux x86_64 (bash, uid=1000) · cwd: 어디든
# 사전 조건: §4-1 정적 바이너리, 환경변수 <AUTH_KEY_ENV>에 Auth Key 주입(값 비노출)
set -euo pipefail
TS_DIR="<TS_DIR>"
TS="$TS_DIR/tailscale"
TSD="$TS_DIR/tailscaled"
SOCK="$TS_DIR/tailscaled.sock"
STATE="$TS_DIR/tailscaled.state"
SOCKS_PORT="<SOCKS_PORT>"
AUTH_KEY_ENV="<AUTH_KEY_ENV>"          # 값이 아니라 '키를 담은 환경변수의 이름'

cleanup() {
  if [ -n "${PID:-}" ]; then kill "$PID" 2>/dev/null || true; fi
}
trap cleanup EXIT

"$TSD" --tun=userspace-networking \
  --socks5-server="127.0.0.1:${SOCKS_PORT}" \
  --state="$STATE" --socket="$SOCK" \
  >"$TS_DIR/tsd.log" 2>&1 &
PID=$!
for _ in $(seq 1 20); do [ -S "$SOCK" ] && break; sleep 0.5; done
[ -S "$SOCK" ] || { echo "tailscaled socket not ready"; exit 1; }

"$TS" --socket="$SOCK" up \
  --authkey="${!AUTH_KEY_ENV}" \
  --hostname="<AGENT_HOSTNAME>" \
  --accept-dns=false --ssh=false \
  >"$TS_DIR/up.log" 2>&1

"$TS" --socket="$SOCK" status --json | python3 -c '
import sys, json
d = json.load(sys.stdin)
self_node = d.get("Self", {})
print("Self:", self_node.get("HostName"), self_node.get("TailscaleIPs"), "Tags:", self_node.get("Tags"))
'
```

- **성공 기준:** 마지막 줄이 `Self: <AGENT_HOSTNAME> ['100.x.y.z', 'fd7a:…'] Tags: ['<TAG_AGENT>']` 형태로 나온다. `Tags`가 빈 값(`None`)이면 Auth Key에 태그가 안 붙은 것이다(Admin Console → Keys에서 키 태그 확인).
- **수명:** `tailscaled`는 이 명령이 끝날 때 `trap cleanup EXIT`로 함께 종료된다. 상태는 `<STATE_FILE>`에 남으므로 같은 디렉터리로 다음 명령에서도 재사용된다. 명령이 SIGKILL로 죽으면 `trap`이 안 돌 수 있으니, 그때는 `pkill -f "$TS_DIR/tailscaled"`로 정리한다.
- **키 비노출:** 명령줄에는 환경변수 **이름**만 보이고 값은 `${!AUTH_KEY_ENV}`로 확장된다. `up.log`·`tsd.log`를 화면에 출력하지 않는다.
- **플래그:** 공식 `tailscale up` 레퍼런스 표기는 `--auth-key`이고, 실측 명령은 `--authkey` 별칭으로 성공했다. `--accept-dns=false`는 샌드박스의 시스템 리졸버를 건드리지 않는다(대신 MagicDNS 이름은 해석되지 않는다 → 대상은 `<TAILNET_VM_IP>`로 접속, [§4-5](#step-socks5)).
- **`--ssh=false`:** 에이전트 노드는 SSH 서버가 아니다. Tailscale SSH 서버는 대상 VM 쪽에만 켠다(`tailscale up --ssh`).
- 이 블록이 끝나면 데몬이 내려가므로, 이어지는 §4-4~§4-6의 조회·접속은 **같은 명령(같은 `$TS`·`$SOCK` 변수와 살아 있는 `tailscaled`) 안에서** 이어 실행한다. 블록을 합칠 때는 `trap cleanup EXIT`을 맨 앞에, `kill "$PID"`를 맨 끝에 둔다.

<a id="step-acl"></a>
## 4-3. 태그 기반 최소 권한 ACL — **함정 #1** `invalid dst : autogroup:member`

- **실행 환경:** Tailscale Admin Console → Access controls(정책 파일, HuJSON). 관리자 권한이 필요하다.
- **사전 조건:** `tagOwners`에 `<TAG_AGENT>`가 이미 정의돼 있고, 에이전트 Auth Key에 `<TAG_AGENT>`가 붙어 있다.

### 증상(실측)

`grants`·`ssh`의 `dst`를 `autogroup:member`로 쓰고 저장하면 정책이 거절된다.

```text
invalid dst : autogroup:member
```

### 원인

- Tailscale 정책에서 `autogroup:member`는 **SSH destination(`dst`)으로 쓸 수 없다**. SSH 규칙의 `dst`는 태그, `autogroup:self`, 또는 (src가 같은) 단일 사용자만 허용한다. 정책 파일은 저장할 때 전체 문법과 `tests`를 검증하고, 하나라도 실패하면 이전 정책이 그대로 유지된다.
- 접근 규칙(`grants`)의 `dst`도 `autogroup:member` 같은 넓은 대상보다 **대상 서버 전용 태그**로 좁히는 편이 최소 권한에 맞다.

### 해결 — 대상 전용 태그 `<TAG_TARGET>`를 추가하고 모두 태그로 좁힌다

1. `tagOwners`에 `<TAG_TARGET>`를 추가한다.
2. 정책의 `grants`·`ssh`·`tests`를 아래처럼 태그 기준으로 바꾼다.
3. Tailscale Admin → Machines → **`<VM_HOSTNAME>`** → Edit ACL tags → **`<TAG_TARGET>`만** 체크해 저장한다(에이전트에는 `<TAG_AGENT>`만, VM에는 `<TAG_TARGET>`만 — 함정 #2).
4. 정책을 저장하면 `tests`가 함께 실행된다. 저장이 성공하면 §4-4로 간다.

아래 블록의 `<TAG_AGENT>`·`<TAG_TARGET>` 자리는 **실제 태그 이름으로 치환**해 붙여넣는다(이 문서에는 실제 태그 이름을 쓰지 않는다).

```jsonc
{
  "tagOwners": {
    "<TAG_AGENT>":  ["autogroup:admin"],
    "<TAG_TARGET>": ["autogroup:admin"]
  },
  "grants": [
    // tailnet 구성원(사람): 본인 기기와 대상 태그 장비 관리용. 구성원도 막으려면 이 규칙을 빼고
    // 필요한 태그 규칙만 남긴다.
    {
      "src": ["autogroup:member"],
      "dst": ["autogroup:self", "<TAG_TARGET>"],
      "ip":  ["*"]
    },
    // 에이전트 → 대상 VM: TCP 22 단방향만
    {
      "src": ["<TAG_AGENT>"],
      "dst": ["<TAG_TARGET>"],
      "ip":  ["tcp:22"]
    }
  ],
  "ssh": [
    // Tailscale SSH: 비-root 계정 로그인만. 특정 계정 하나로 좁히려면 users를 ["<SSH_USER>"]로 쓴다.
    {
      "action": "accept",
      "src":    ["<TAG_AGENT>"],
      "dst":    ["<TAG_TARGET>"],
      "users":  ["autogroup:nonroot"]
    }
  ],
  "tests": [
    {
      "src":    "<TAG_AGENT>",
      "accept": ["<TAG_TARGET>:22"],
      "deny":   ["<TAG_TARGET>:443"]
    },
    {
      "src":  "<TAG_TARGET>",
      "deny": ["<TAG_AGENT>:22"]
    }
  ]
}
```

- **`autogroup:nonroot` 주의:** 공식 문서는 `dst`를 `autogroup:self`에서 태그로 바꾸면 `users`의 `autogroup:nonroot`도 함께 살펴보라고 경고한다. `autogroup:nonroot`는 그 `src`로 허용된 쪽이 대상 기기의 **모든 비-root 계정**으로 로그인할 수 있게 한다. 계정 하나만 열려면 `"users": ["<SSH_USER>"]`로 명시한다(Tailscale SSH는 호스트에 이미 존재하는 계정만 쓴다).
- **최소 권한 확인:** `tests`는 `<TAG_AGENT>` → `<TAG_TARGET>:22` 허용, `:443` 거부, 역방향 `<TAG_TARGET>` → `<TAG_AGENT>:22` 거부를 고정한다. 새 정책 문법이면 `grants`(권장)와 `ssh`를 함께 쓴다. `grants`가 포트를 지정하는 필드는 `ip`다.
- **함정 #2 — 태그는 소스·대상 각각 하나만:** 실측에서 에이전트 노드에 `<TAG_AGENT>`와 `<TAG_TARGET>`이 둘 다 붙고 VM에 태그가 없던 적이 있었다. 그 상태의 `status --json`은 에이전트 `Self.Tags`에 두 태그, 대상 VM은 `Tags: None`으로 나와 `<TAG_TARGET>` 규칙에 걸리지 않는다. 반대로 VM에 `<TAG_AGENT>`까지 달면 VM이 거꾸로 다른 태그 대상(`tag:sandbox` 등)에 접근할 수 있어 최소 권한 원칙을 어긴다. **에이전트 = `<TAG_AGENT>`만, VM = `<TAG_TARGET>`만.**
- **`Peer count: 0`:** ACL에 `<TAG_AGENT>` 규칙이 없거나 노드에 태그가 붙기 전에는 피어 목록이 비어(0) 보인다. 정책 저장과 태그 확인 뒤 2~3초 쉬고 다시 조회한다(§4-4).

<a id="step-verify"></a>
## 4-4. 성공 판정 — **함정 #3**

- **실행 환경:** 에이전트 샌드박스 Linux x86_64 · bash · **`cwd`:** 어디든
- **사전 조건:** §4-2의 `tailscaled`가 같은 명령 안에서 살아 있고 `$TS`·`$SOCK` 변수가 있는 상태. §4-3 정책 저장 완료.

```bash
# 실행 환경: 에이전트 샌드박스 Linux x86_64 (bash) · cwd: 어디든
# 사전 조건: §4-2 블록 안에서 이어 실행($TS·$SOCK·$SOCKS_PORT·$TS_DIR 가 설정된 상태)
"$TS" --socket="$SOCK" status --json | python3 -c '
import sys, json
d = json.load(sys.stdin)
self_node = d.get("Self", {})
print("Self tags:", self_node.get("Tags"))
for v in (d.get("Peer") or {}).values():
    if v.get("HostName") == "<VM_HOSTNAME>":
        print("target:", v.get("HostName"), v.get("TailscaleIPs"),
              "Online:", v.get("Online"),
              "sshHostKeys:", v.get("sshHostKeys") is not None,
              "Tags:", v.get("Tags"))
'
"$TS" --socket="$SOCK" ping --c=2 --timeout=5s "<TAILNET_VM_IP>"
```

- **성공 기준(4항목 + ping):**

  | 확인 항목 | 기대값 | 실측 예시 |
  | --- | --- | --- |
  | `Self.Tags` | `['<TAG_AGENT>']` 하나만 | `Self tags: ['<TAG_AGENT>']` |
  | 대상 `Tags` | `['<TAG_TARGET>']` 하나만 | `target: <VM_HOSTNAME> ['<TAILNET_VM_IP>', 'fd7a:…'] Online: True sshHostKeys: True Tags: ['<TAG_TARGET>']` |
  | 대상 `Online` | `True` | `Online: True` |
  | 대상 `sshHostKeys` | `None`이 아님(= VM에서 `--ssh` 켜짐) | `sshHostKeys: True` |
  | `tailscale ping` | `pong from …` 응답 | `pong from <VM_HOSTNAME> (<TAILNET_VM_IP>) via DERP(<DERP_REGION>) in 16ms` ×2 |

- **`direct connection not established`가 함께 나와도 성공이다.** DERP 릴레이 경유로 `pong`이 오면 tailnet 도달은 성립한 것이다(실측: `direct connection not established` + `via DERP(<DERP_REGION>)`).
- `tailscale ping`은 호스트 이름이 아니라 `<TAILNET_VM_IP>`로 보낸다. `--accept-dns=false`라서 MagicDNS 이름으로 조회하면 `error looking up IP of "<VM_HOSTNAME>": lookup <VM_HOSTNAME> on …: no such host`가 난다(실측). 이름 대신 `TailscaleIPs`의 IPv4를 쓴다.
- 한 항목이라도 어긋나면 순서대로 본다: `Peer count: 0` → §4-3 정책·`Peer` 존재 → `Self.Tags`에 두 태그 → 함정 #2(에이전트 태그 정리) → 대상 `Tags: None` → VM에 `<TAG_TARGET>` 부여 → `sshHostKeys: False` → VM에서 `tailscale up --ssh` 재확인.

<a id="step-socks5"></a>
## 4-5. SOCKS5 → SSH 배너 확인

- **실행 환경:** 에이전트 샌드박스 Linux x86_64 · `python3` · **`cwd`:** 어디든
- **사전 조건:** §4-2의 `tailscaled`가 `127.0.0.1:<SOCKS_PORT>` SOCKS5 서버로 살아 있음 · §4-4 성공

```bash
# 실행 환경: 에이전트 샌드박스 Linux x86_64 (bash, python3) · cwd: 어디든
# 사전 조건: §4-2 tailscaled(SOCKS5 127.0.0.1:<SOCKS_PORT>) 살아 있음, §4-4 성공
python3 - <<'PY'
import socket, struct

PROXY = ("127.0.0.1", int("<SOCKS_PORT>"))
TARGET_IP = "<TAILNET_VM_IP>"
TARGET_PORT = 22

s = socket.create_connection(PROXY, timeout=10)
s.sendall(b"\x05\x01\x00")                      # SOCKS5 · 인증 없음
assert s.recv(2) == b"\x05\x00", "socks5 method selection failed"
s.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(TARGET_IP) + struct.pack(">H", TARGET_PORT))
resp = s.recv(10)
print("SOCKS5 resp:", resp.hex())
assert len(resp) >= 2 and resp[1] == 0, f"SOCKS5 connect failed: {resp.hex()}"
print("SSH banner:", s.recv(128))
s.close()
PY
```

- **성공 기준:** `SOCKS5 resp: 05000001…`(응답 2번째 바이트 `0x00` = 성공)과 `SSH banner: b'SSH-2.0-Tailscale\r\n'`가 출력된다. 실측 원문 두 줄이 이 형태였다.
- `resp[1]`이 `0`이 아니면(SOCKS5 실패 코드) 대상이 꺼져 있거나, ACL·태그가 §4-3·§4-4 기준과 다르다. §4-4부터 다시 본다.
- `struct`/`socket.inet_aton`은 IPv4 전용이다. IPv6(`fd7a:…`)로 붙으려면 `ATYP=4`와 16바이트 주소로 바꿔야 하는데, 이 문서의 실측 범위는 IPv4뿐이다.

<a id="step-ssh"></a>
## 4-6. 무키(Identity) SSH 실행 — `paramiko` over SOCKS5

- **실행 환경:** 에이전트 샌드박스 Linux x86_64 · `python3` + `paramiko`(실측 `5.1.0`) · **`cwd`:** 어디든
- **사전 조건:** §4-2 `tailscaled`(SOCKS5) 살아 있음 · §4-5 배너 확인 · `pip install paramiko` 완료 · `<SSH_USER>`가 대상 VM에 존재

```bash
# 실행 환경: 에이전트 샌드박스 Linux x86_64 (bash, python3, paramiko) · cwd: 어디든
# 사전 조건: §4-2 tailscaled(SOCKS5), §4-5 배너 확인, 대상 VM에 <SSH_USER> 계정 존재
python3 - <<'PY'
import socket, struct, paramiko

def socks5_connect(proxy_host, proxy_port, target_ip, target_port, timeout=15):
    s = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    s.sendall(b"\x05\x01\x00")
    assert s.recv(2) == b"\x05\x00", "socks5 auth failed"
    s.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(target_ip) + struct.pack(">H", target_port))
    resp = s.recv(10)
    assert len(resp) >= 2 and resp[1] == 0, f"socks5 connect failed: {resp.hex()}"
    return s

sock = socks5_connect("127.0.0.1", int("<SOCKS_PORT>"), "<TAILNET_VM_IP>", 22)
t = paramiko.Transport(sock)
t.connect()
t.auth_none("<SSH_USER>")              # 개인키 없이 Tailscale 신원으로 인증
print("AUTH_OK:", t.is_authenticated())

ch = t.open_session()
ch.exec_command("uname -a; id")
out = []
while True:
    data = ch.recv(4096)               # EOF까지 루프 — 한 번만 받으면 잘린다
    if not data:
        break
    out.append(data)
err = []
while ch.recv_stderr_ready():
    err.append(ch.recv_stderr(4096))
rc = ch.recv_exit_status()
print(b"".join(out).decode("utf-8", "replace"))
if err:
    print("STDERR:", b"".join(err).decode("utf-8", "replace"))
print("RC:", rc)
t.close()
PY
```

- **성공 기준:** `AUTH_OK: True` → `uname -a`·`id` 출력 → `RC: 0`. 실측에서 `AUTH_OK: True`와 `RC: 0`을 받았고, 같은 방식으로 대상 VM의 `git --version`·`docker --version`·파일 목록을 읽었다.
- **`auth_none`이 성공하는 이유:** Tailscale SSH 서버는 WireGuard로 연결된 상대의 tailnet 신원을 이미 알고 SSH 인증 단계를 넘겨받아, SSH 클라이언트에 추가 증명(키 서명 등)을 요구하지 않는다(`none` 인증 타입). 그래서 개인키·`ssh` 바이너리·known_hosts가 필요 없다.
- **`recv` 루프가 필수다(실측).** 첫 시도에서 `ch.recv(65536)`을 한 번만 불렀더니 `AUTH_OK: True`·`RC: 0`인데도 stdout이 `=== HOST ===` 첫 줄만 들어왔다. EOF까지 `recv(4096)`을 반복해야 전체 출력을 받는다. stderr가 큰 명령이면 `ch.set_combine_stderr(True)`로 합쳐 받거나 stderr도 함께 비운다.
- **계정·권한:** Tailscale SSH는 호스트에 **이미 있는** 계정만 쓴다. `users: ["autogroup:nonroot"]` 정책이면 `<SSH_USER>`가 아닌 다른 비-root 계정으로도 로그인될 수 있으므로, 계정을 고정하려면 정책 `users`를 `["<SSH_USER>"]`로 좁힌다. 로그인 뒤 `sudo` 가능 여부는 VM의 sudoers가 정한다(이 플레이북은 SSH 인증·ACL 경계만 다룬다).
- **긴 명령:** `ch.recv_exit_status()`는 채널이 끝날 때까지 블록된다. 타임아웃이 필요하면 `ch.settimeout(...)`이나 상위 래퍼를 쓴다.
- **정리:** 데몬은 §4-2 명령이 끝나면 `trap`으로 내려간다. 같은 명령 안에서 SSH까지 이어 돌릴 때만 살아 있다.

<a id="traps"></a>
## 5. 함정 3선 요약 (2026-12-30 실측)

| # | 증상(메시지) | 원인 | 해결 | 확인 |
| --- | --- | --- | --- | --- |
| 1 | `invalid dst : autogroup:member` — 정책 저장 거절 | SSH `dst`에 `autogroup:member`는 허용되지 않음(`dst`는 태그·`autogroup:self`·단일 사용자만) | `tagOwners`에 `<TAG_TARGET>` 추가 → VM에 부여 → `grants`·`ssh`·`tests`를 태그 기준으로([§4-3](#step-acl)) | 정책 저장 성공 + `tests` 통과 |
| 2 | `Peer count: 0` 또는 태그 반전(에이전트 `Tags`에 두 태그, 대상 `Tags: None`) | ACL 규칙·태그 미반영, 또는 소스·대상에 태그를 섞어 달음 | 에이전트=`<TAG_AGENT>`만, VM=`<TAG_TARGET>`만([§4-3](#step-acl) 함정 #2) | `Self.Tags == ['<TAG_AGENT>']`, 대상 `Tags == ['<TAG_TARGET>']`([§4-4](#step-verify)) |
| 3 | "거의 붙었다"에서 멈춤(성공 판정 누락) | `Online`·`sshHostKeys`·`Tags`·`ping`·SOCKS5 배너를 확인하지 않음 | 4항목+`ping`([§4-4](#step-verify)), SOCKS5 배너 `SSH-2.0-Tailscale`([§4-5](#step-socks5)) | `pong … via DERP`, `SSH-2.0-Tailscale`, `AUTH_OK: True`, `RC: 0` |

보조 함정(같은 날 실측):

- `tailscale ping <VM_HOSTNAME>` → `error looking up IP of "<VM_HOSTNAME>": lookup <VM_HOSTNAME> on …: no such host` — `--accept-dns=false`라 MagicDNS가 시스템 리졸버에 없다. `<TAILNET_VM_IP>`를 쓴다([§4-4](#step-verify)).
- `ch.recv(65536)` 1회 호출은 stdout을 첫 줄만 받는다 — `recv(4096)` EOF 루프([§4-6](#step-ssh)).

<a id="comparison"></a>
## 6. 보안 비교 — 공개 22번 포트 0개 유지

| 항목 | GCP IAP SSH 터널 ([gcp-iap-ssh-windows-nushell](../gcp-iap-ssh-windows-nushell/README.md)) | Tailscale Userspace + ACL + 무키 SSH (이 플레이북) |
| --- | --- | --- |
| 주요 사용자 | 사람이 Windows 터미널(Nushell)에서 대화형 셸 | 비특권 AI 에이전트 샌드박스가 명령 실행·자동화 |
| 전송 | HTTPS IAP TCP forwarding(`gcloud compute start-iap-tunnel`) · 소스 `35.235.240.0/20` | WireGuard tailnet · `--tun=userspace-networking` → SOCKS5 `127.0.0.1:<SOCKS_PORT>` |
| 인증 | Google 계정 IAM(`roles/iap.tunnelResourceAccessor`) + VM SSH 키(`google_compute_engine`) | Tailscale 노드 신원(WireGuard 노드 키) · Auth Key로 노드 등록 · SSH 인증은 `none` |
| 개인키 파일 | 필요(개인키 ACL·고아 SID 함정) | **0개**(무키) |
| 접근 범위 | 프로젝트 IAM + VM 방화벽 `35.235.240.0/20` → `tcp:22` | ACL: `<TAG_AGENT>` → `<TAG_TARGET>` `tcp:22` + `ssh accept` `users: autogroup:nonroot`(또는 `<SSH_USER>`) |
| 공개 22 포트 | **0**(IAP 소스 대역만 허용) | **0**(tailnet 밖에서 22에 닿지 않음) |
| 클라이언트 도구 | `gcloud` + Windows OpenSSH(`ssh.exe`) | 정적 `tailscale`·`tailscaled` + `python3`·`paramiko` |
| 수명 | 창 1 터널이 열려 있는 동안(1시간 비활성 시 끊김) | 명령 1개 안에서 데몬 기동 → `trap … EXIT`로 종료 |
| 설정 위치 | IAM·방화벽·VM `ssh-keys` 메타데이터 | Tailscale Admin 정책(HuJSON) + 기기 태그 |
| 대표 함정 | tty/plink·경로 이스케이프·호스트 키 충돌·고아 SID ACL·Docker 패키지명 | `invalid dst : autogroup:member`·태그 반전·`--accept-dns=false` DNS |
| 결과 확인 | `Listening on port` + 원격 프롬프트 | `Self.Tags`/대상 `Tags`·`Online`·`sshHostKeys`·`pong`·`SSH-2.0-Tailscale`·`AUTH_OK: True`·`RC: 0` |

<a id="public-private-boundary"></a>
## 7. 공개/비공개 경계

공개 저장소에는 아래 실제 값을 쓰지 않는다. 오류 메시지·출력을 인용할 때도 플레이스홀더로 바꾼다.

| 남기지 않는다 | 대신 |
| --- | --- |
| 실제 이메일·SSH 사용자명 | `<SSH_USER>` |
| Auth Key·OAuth client secret 값 | 환경변수 이름 `<AUTH_KEY_ENV>` |
| 실제 tailnet DNS(`*.ts.net`) | `<TAILNET_VM_IP>` |
| 실제 Tailscale IP(`100.x.y.z`, `fd7a:…`) | `<TAILNET_VM_IP>` |
| 실제 머신 이름·호스트 이름 | `<AGENT_HOSTNAME>` · `<VM_HOSTNAME>` |
| 프로젝트 전용 태그 이름 | `<TAG_AGENT>` · `<TAG_TARGET>` |
| GCP 프로젝트 ID·도메인 | `<PROJECT_ID>` |
| 실제 상태·소켓·로그 경로 | `<TS_DIR>` · `<STATE_FILE>` · `<SOCK_FILE>` |

<a id="evidence"></a>
## 8. 실측 검증·확인 범위 (2026-12-30 KST)

| 항목 | 결과 | 근거·범위 |
| --- | --- | --- |
| 비특권 샌드박스 확인 | 실측 | `id -u`=`1000`, `x86_64`, `/dev/net/tun` 없음, `ssh`·`tailscale` 없음, `paramiko`·`asyncssh` 미설치(이후 `pip install paramiko` → `5.1.0`) |
| 정적 바이너리 준비 | 실측 | `pkgs.tailscale.com/stable/?mode=json` → `TarballsVersion` `1.106.6`, `tailscale_1.106.6_amd64.tgz` 압축 해제 → `tailscale`·`tailscaled` 2개 생성 |
| userspace `tailscaled` + `up` | 실측 | `--tun=userspace-networking --socks5-server=127.0.0.1:1055 --state … --socket …` + `up --authkey=… --hostname=… --accept-dns=false --ssh=false` → `Self` `Tags: ['<TAG_AGENT>']` |
| ACL 반영 전 `Peer count: 0` | 실측 | `tag:agent` 규칙·대상 태그가 반영되기 전 `status --json`에서 `Peer count: 0` |
| 함정 #1 `invalid dst : autogroup:member` | 실측(오류) / 해결 | Admin 정책 저장 거절 → 대상 전용 태그를 `tagOwners`에 추가하고 `grants`·`ssh`·`tests`를 태그 기준으로 재작성 |
| 함정 #2 태그 반전 | 실측 | 에이전트에 두 태그·VM 태그 없음 → 대상 `Tags: None` → 위치 교체 후 `Self tags: ['<TAG_AGENT>']`, VM `tags: ['<TAG_TARGET>']` |
| 성공 판정 `status --json` | 실측 | 대상 `Online: True`, `sshHostKeys: True`(`ssh=True`), `Tags: ['<TAG_TARGET>']` |
| `tailscale ping` | 실측 | `pong from <VM_HOSTNAME> (<TAILNET_VM_IP>) via DERP(<DERP_REGION>) in 16ms` ×2, `direct connection not established` |
| SOCKS5 + SSH 배너 | 실측 | `SOCKS5 resp: 05000001…`(`resp[1] == 0`), `SSH banner: b'SSH-2.0-Tailscale\r\n'` |
| 무키 SSH(`paramiko auth_none`) | 실측 | `AUTH_OK: True`, `RC: 0` — VM `uname`·`id`·`git --version`·`docker --version`·`docker compose version` 조회 성공 |
| `recv` 루프 필요성 | 실측 | 1회 `recv(65536)`은 첫 줄만 수신 → EOF까지 `recv(4096)` 루프로 전체 stdout 수신 |
| 문서 명령 재실행 | 확인 안 함 | 이 플레이북 작성 작업에서는 라이브 실행을 다시 하지 않았고, 2026-12-30 세션 기록에서 명령·출력을 옮겼다 |
| `til-verify` CI | PR에서 확인 | PR의 `til-verify` 워크플로 결과 |

<a id="sources"></a>
## 9. 공식 근거 (2026-12-30 확인)

| 사실 | 공식 출처 |
| --- | --- |
| userspace networking: `/dev/net/tun` 없는 환경, `tailscaled --tun=userspace-networking --socks5-server=…`, SOCKS5는 v1.8+, ephemeral 노드+Auth Key 권장 | [Userspace networking mode (for containers)](https://tailscale.com/kb/1112/userspace-networking) |
| 정적 바이너리 `tar xvf tailscale_<version>_<architecture>.tgz`, `tailscaled --state=…`, 설치 확인 `tailscale status` | [Install Tailscale on Linux — Static binaries](https://tailscale.com/docs/install/linux) |
| `tailscale up` 플래그: `--auth-key`, `--hostname`, `--accept-dns`(기본 켜짐), `--ssh`(기본 `false`), `--advertise-tags`, `--timeout` | [tailscale up command](https://tailscale.com/docs/reference/tailscale-cli/up) |
| Auth Key에 태그를 쓰면 장치가 키의 태그 신원을 가진다 · Ephemeral · 키 만료 1~90일 · 태그 장치는 노드 키 만료 기본 비활성 | [Auth keys](https://tailscale.com/docs/features/access-control/auth-keys) · [Ephemeral nodes](https://tailscale.com/docs/features/ephemeral-nodes) |
| Tailscale SSH: WireGuard 노드 키로 인증·암호화, SSH 인증 단계는 `none` 인증 타입 사용, tailnet 22만 점유(sshd_config·authorized_keys 미변경) | [Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh) |
| SSH `dst`는 태그·`autogroup:self`·단일 사용자만, `autogroup:member`는 SSH destination 불가 · `users: autogroup:nonroot` 주의 | [Targets and selectors](https://tailscale.com/docs/reference/targets-and-selectors) · [Syntax reference for the tailnet policy file](https://tailscale.com/docs/reference/syntax/policy-file) |
| 정책 저장 시 전체 파일과 `tests`를 검증하고 하나라도 실패하면 저장 거절 | [Grants explained — Policy validation and tests](https://tailscale.com/docs/features/access-control/grants/grants-explained) |
| `grants`(권장, `ip`로 포트 지정) vs `acls` · `tagOwners` | [Syntax reference for the tailnet policy file](https://tailscale.com/docs/reference/syntax/policy-file) |
| paramiko `Transport(sock)` · `auth_none()` · `open_session()` / `Channel.recv()` · `recv_exit_status()` | [Paramiko — Transport](https://docs.paramiko.org/en/stable/api/transport.html) · [Paramiko — Channel](https://docs.paramiko.org/en/stable/api/channel.html) |

<a id="limits"></a>
## 10. 한계·범위 밖

- **사람의 대화형 Windows 접속**은 [`gcp-iap-ssh-windows-nushell`](../gcp-iap-ssh-windows-nushell/README.md)이 다룬다.
- **`sbx` microVM이 SSH 서버가 되는 구조**, `sbx policy`, OAuth client Auth Key 발급·폐기·교체 자동화는 [`local-sandbox-validation`](../local-sandbox-validation/README.md#sandbox-access)(§3.1, §3.4)이 다룬다.
- **Windows/macOS 에이전트 클라이언트**의 정적 바이너리 경로·명령은 실측하지 않았다. 이 문서는 Linux x86_64 샌드박스 기준이다.
- **IPv6로의 SOCKS5 접속**은 실측하지 않았다([§4-5](#step-socks5)는 IPv4 전용).
- **MagicDNS 이름으로의 접속**은 다루지 않는다(`--accept-dns=false` → `<TAILNET_VM_IP>` 사용).
- **Tailscale SSH `check` 모드, 세션 녹화, Funnel, 서브넷 라우터, exit node**는 다루지 않는다.
- **ACL·기기 태그 편집**은 관리자 콘솔의 수동 작업이다. 이 플레이북은 정책 예시와 확인 절차만 다룬다.
- **노드 정리:** Auth Key를 Ephemeral로 만들면 비활성 상태로 잠시 지나면 tailnet에서 자동 제거되고, `tailscale logout`이면 즉시 제거된다(공식 Ephemeral nodes 문서). 재사용 키를 썼다면 Admin → Machines에서 노드를 지우거나 키를 폐기한다.
- **`trap` 한계:** 명령이 SIGKILL로 죽으면 `trap`이 실행되지 않는다. `<TS_DIR>`에 상태·소켓·로그를 모아 두고 `pkill -f "$TS_DIR/tailscaled"`로 정리한다.
