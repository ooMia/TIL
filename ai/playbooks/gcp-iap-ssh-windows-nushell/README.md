# GCP IAP SSH — Windows + Nushell 플레이북 (gcp-iap-ssh-windows-nushell)

Windows Native **Nushell 0.118.0**에서 GCP Compute Engine VM에 **IAP 터널(`gcloud compute start-iap-tunnel`) + Windows 기본 OpenSSH(`ssh.exe`)** 2-터미널 조합으로 접속하고, 그 과정에서 실제로 밟은 함정 5종과 해결 절차를 모은 모듈형 플레이북이다. 2026-12-30(KST) 실측에서 나온 명령과 오류만 담았고, 문서의 모든 Nushell 블록은 Nushell 0.118.0 `nu --no-config-file --ide-check 0`에서 진단 0건을 확인했다.

> **개인정보·실값 없음.** 실제 이메일·SSH 사용자명·Windows 사용자명/경로·고아 SID·GCP 프로젝트 ID·VM 이름·존·호스트 키 지문은 쓰지 않는다. 이 문서의 값은 모두 플레이스홀더다: `<VM_NAME>` · `<ZONE>` · `<PROJECT_ID>` · `<SSH_USER>` · `<LOCAL_PORT>` · `<ORPHAN_SID>` · `<KEY_PATH>` · `<USER_HOME>` · `<FINGERPRINT>`.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 피하는가 | [§1](#purpose) |
| 구조 | 2-터미널 + IAP 터널 경로 | [§2](#architecture) |
| 플레이스홀더·사전 조건·실행 환경 | 변수표, IAM·방화벽·도구 | [§3](#variables) |
| 4-1 창 1 — IAP 터널 | `gcloud compute start-iap-tunnel` | [§4-1](#step-tunnel) |
| 4-2 창 2 — OpenSSH 접속 | `ssh.exe` + `google_compute_engine` 키 | [§4-2](#step-ssh) |
| 4-3 Nushell 경로 이스케이프 | **함정 #2** `unrecognized escape sequence` → `path join` | [§4-3](#step-escape) |
| 4-4 로컬 포트 호스트 키 충돌 | **함정 #3** `REMOTE HOST IDENTIFICATION HAS CHANGED` | [§4-4](#step-hostkey) |
| 4-5 개인키 ACL·고아 SID | **함정 #4** `UNPROTECTED PRIVATE KEY FILE` → `icacls` | [§4-5](#step-acl) |
| 4-6 접속 직후 Docker(+gh) 설치 | **함정 #5** Debian Bookworm 공식 Docker 저장소·`docker-compose-plugin` 단일 블록 | [§4-6](#step-docker) |
| 함정 5선 요약 | 증상 → 원인 → 해결 → 확인 | [§5](#traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 검증 결과·범위 | 실측 vs 확인 안 함 | [§7](#evidence) |
| 공식 근거 | 확인한 공식 문서 | [§8](#sources) |
| 한계·범위 밖 | 다루지 않는 것 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- Windows 터미널(Nushell) 안에서 GCP VM의 대화형 셸까지 **PuTTY/tty 창 없이** 도달한다.
- `gcloud compute ssh --tunnel-through-iap`가 Windows에서 막힐 때 우회 경로(창 1 터널 + 창 2 `ssh.exe`)를 쓴다.
- `gcloud compute ssh`가 만든 개인키(`~/.ssh/google_compute_engine`)를 로컬 OpenSSH로 그대로 쓴다. 새 키를 만들지 않는다.

### 적용 조건 (이럴 때 쓴다)

- Windows에서 `gcloud compute ssh --tunnel-through-iap`가 **별도 PuTTY/tty 창을 띄우거나** 내장 `plink.exe` 오류(`FATAL ERROR: Remote side unexpectedly closed network connection` 등)를 낼 때 — [함정 #1](#step-tunnel)
- Nushell `$"..."` 안에 Windows 경로 `\`를 넣어 `unrecognized escape sequence '\.' in string`이 났을 때 — [함정 #2](#step-escape)
- 다른 VM에 쓰던 `[localhost]:<LOCAL_PORT>`를 그대로 다시 쓰다가 `REMOTE HOST IDENTIFICATION HAS CHANGED!`가 났을 때 — [함정 #3](#step-hostkey)
- `UNPROTECTED PRIVATE KEY FILE!` / `Bad permissions. Try removing permissions for user: UNKNOWN\UNKNOWN (<ORPHAN_SID>)`가 났을 때 — [함정 #4](#step-acl)
- 접속 직후 Debian Bookworm VM에서 `docker-compose-v2`를 찾지 못했을 때 — [함정 #5](#step-docker)

### 적용하지 않을 때

- 이미 `~/.ssh/config`에 `ProxyCommand ... start-iap-tunnel`과 `HostKeyAlias`를 넣어 `ssh <VM_NAME>` 한 줄로 붙는 환경 — [one-gateway-recovery RUNBOOK §0](../one-gateway-recovery/RUNBOOK.md#0-공통-접속)을 쓴다.
- Linux/macOS — Nu 문법은 같지만 `icacls`·`$env.USERPROFILE`·`ssh.exe` 경로는 Windows 전용이다.
- OS Login 전용 환경의 역할 설계, IAP Desktop, PuTTY 자체 설정 — 이 플레이북은 다루지 않는다.

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| Windows에서 `gcloud compute ssh --tunnel-through-iap`만 반복 | 별도 PuTTY/tty 창이 뜨거나 내장 `plink.exe`에서 끊긴다 | 창 1 `start-iap-tunnel` + 창 2 `ssh.exe`([§4-1](#step-tunnel)·[§4-2](#step-ssh)) |
| Nu 보간 문자열에 `$"($env.USERPROFILE)\.ssh\..."` | `\.`가 이스케이프 오류로 파싱 단계에서 막힌다 | `let key = ($env.USERPROFILE \| path join ".ssh" "google_compute_engine")`([§4-3](#step-escape)) |
| 다른 VM에 같은 `[localhost]:<LOCAL_PORT>` 재사용 | `known_hosts`가 `[localhost]:포트` 단위로 키를 기억해 호스트 키 변경 경고가 난다 | VM마다 포트를 다르게, 또는 VM 교체 확인 후 `ssh-keygen -R`([§4-4](#step-hostkey)) |
| 고아 SID를 남긴 채 `/grant`만 추가 | OpenSSH가 다른 보안 주체 권한을 보고 키를 무시한다 | `/inheritance:r` → `/grant:r` → `/remove "*<ORPHAN_SID>"`([§4-5](#step-acl)) |
| Debian VM에 Ubuntu 패키지명 `docker-compose-v2` 설치 | 공식 Docker APT 저장소는 `*-plugin` 이름이라 `E: Unable to locate package` | 공식 keyring·저장소와 `docker-ce`·`docker-buildx-plugin`·`docker-compose-plugin`을 한 블록으로 설치([§4-6](#step-docker)) |
| Browser SSH에 긴 명령을 붙여넣기 | bracketed paste 이스케이프(`^[[200~`)가 섞여 `command not found`가 난다 | 로컬 Windows Terminal(Nushell)에서 실행([§4-1](#step-tunnel)) |

<a id="architecture"></a>
## 2. 구조 — 2-터미널 + IAP 터널

```
┌─ Windows Terminal 창 1 ───────────────┐        ┌─ Windows Terminal 창 2 ───────────────────┐
│ gcloud compute start-iap-tunnel       │        │ let key = ($env.USERPROFILE | path join …)│
│   <VM_NAME> 22                        │        │ ssh -p <LOCAL_PORT> -i $key <SSH_USER>@…  │
│   --local-host-port=localhost:<PORT>  │        │ → <SSH_USER>@<VM_NAME>:~$                 │
│ Listening on port [<LOCAL_PORT>].     │        │                                           │
└──────────────────┬────────────────────┘        └─────────────────────┬─────────────────────┘
                   │   로컬 루프백 localhost:<LOCAL_PORT>              │
                   └────────────────────────┬──────────────────────────┘
                                            ▼
                         IAP TCP forwarding (HTTPS · 소스 35.235.240.0/20)
                                            ▼
                         Compute Engine VM :22 (sshd · 공인 IP 없어도 됨)
```

- 창 1은 **켜 둔 채로** 둔다. 창 1을 닫으면 창 2의 SSH도 끊긴다.
- `gcloud compute start-iap-tunnel`은 IAP TCP 포워딩을 연다. 공식 문서 기준으로 `gcloud`가 연결 시험 뒤 `Listening on port [LOCAL_PORT].`를 출력하고, 그 포트의 로컬 트래픽을 VM의 해당 포트로 보낸다. IAP는 1시간 비활성 시 세션을 끊고, `gcloud`는 터널이 끊기면 재연결을 시도한다.
- SSH 사용자·키는 `gcloud compute ssh`가 한 번 만든 것을 그대로 쓴다. `ssh.exe`는 `-i`로 `google_compute_engine` 개인키를 지정한다.

<a id="variables"></a>
## 3. 플레이스홀더·사전 조건·실행 환경

### 변수

| 플레이스홀더 | 의미 | 예 |
| --- | --- | --- |
| `<VM_NAME>` | Compute Engine 인스턴스 이름 | `example-vm` |
| `<ZONE>` | 인스턴스 존 | `us-central1-a` |
| `<PROJECT_ID>` | 프로젝트 ID | `example-project` |
| `<SSH_USER>` | VM 리눅스 사용자명(OS Login이면 OS Login 사용자명) | `ubuntu` |
| `<LOCAL_PORT>` | 창 1이 바인딩할 로컬 루프백 포트. VM마다 다르게 잡는다 | `2222` |
| `<ORPHAN_SID>` | 개인키 ACL에 남은 고아 SID(`S-1-5-21-...`) | — |
| `<KEY_PATH>` | 개인키 경로. 기본 `$env.USERPROFILE \| path join ".ssh" "google_compute_engine"` | — |
| `<USER_HOME>` | Windows 홈 디렉터리(`$env.USERPROFILE`) | — |
| `<FINGERPRINT>` | SSH 호스트 키 지문(화면 표시값). **문서·채팅에 옮기지 않는다** | — |

### 공통 실행 환경

- **셸:** 창 1·창 2 모두 Windows Native **Nushell 0.118.0**. SSH 접속 뒤 VM 안은 bash다.
- **`cwd`:** 어디든(저장소 경로 의존 없음).
- **검증된 버전:** Nushell 0.118.0 · Windows OpenSSH Client(`ssh.exe`·`ssh-keygen`) · Windows 11
- **Nu 블록 검증:** 이 문서의 모든 Nushell 블록을 `nu --no-config-file --ide-check 0`으로 확인했다(진단 0건).

### 사전 조건 (하나라도 어긋나면 창 1이 `Listening on port ...`까지 가지 못한다)

| 항목 | 확인 명령(Windows · Nushell) | 성공 기준 |
| --- | --- | --- |
| gcloud 인증 | `gcloud auth list` | 사용할 계정에 `*` 표시 |
| VM 상태 | `gcloud compute instances describe <VM_NAME> --zone=<ZONE> --project=<PROJECT_ID> --format="value(status)"` | `RUNNING` |
| IAM 역할 | 프로젝트에서 **IAP-secured Tunnel User**(`roles/iap.tunnelResourceAccessor`) | 공식 문서의 TCP forwarding 역할. SSH 권한은 OS Login/메타데이터 키 설정에 따른다 |
| 방화벽 | 인그레스가 `35.235.240.0/20`에서 `tcp:22` 허용(IPv6 VM은 `2600:2d00:1:7::/64`) | IAP 소스 대역만 열면 된다 |
| IAP API | 처음 쓰는 프로젝트면 `iap.googleapis.com` 사용 설정 | `gcloud services list --enabled --filter=iap.googleapis.com` |
| Windows OpenSSH | `ssh -V` · `ssh-keygen` | 버전 출력(없으면 Windows 선택적 기능 `OpenSSH Client` 설치) |
| 개인키 | `ls ($env.USERPROFILE \| path join ".ssh" "google_compute_engine")` | 파일이 있고 VM `ssh-keys` 메타데이터에 공개키 등록 |

<a id="step-tunnel"></a>
## 4-1. 창 1 — IAP 터널 열기

- **실행 환경:** Windows Native Nushell 0.118.0 · **`cwd`:** 어디든
- **사전 조건:** 위 §3의 gcloud 인증·IAM·방화벽·VM `RUNNING` 확인
- 이 창은 명령이 끝나지 않고 열린 채 대기한다. **창을 닫지 않는다.**

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
# 사전 조건: gcloud 인증 완료, roles/iap.tunnelResourceAccessor, 22번 IAP 방화벽 허용
gcloud compute start-iap-tunnel <VM_NAME> 22 --local-host-port=localhost:<LOCAL_PORT> --zone=<ZONE> --project=<PROJECT_ID>
```

- **성공 기준:** `Testing if tunnel connection works.`에 이어 `Listening on port [<LOCAL_PORT>].`가 출력되고 프롬프트가 돌아오지 않는다(대기). 그 상태에서 창 2를 실행한다.
- `--local-host-port` 기본값은 `localhost:0`(빈 포트 자동 선택)이다. 고정 포트를 쓰려면 위처럼 `localhost:<LOCAL_PORT>`를 적는다.
- 오류가 나면 `--zone`·`--project` 오타, IAM 역할(`roles/iap.tunnelResourceAccessor`) 누락, 방화벽 소스 대역(`35.235.240.0/20`), IAP API 사용 설정을 먼저 확인한다.

<a id="step-ssh"></a>
## 4-2. 창 2 — 기본 OpenSSH(`ssh.exe`)로 접속

- **실행 환경:** Windows Native Nushell 0.118.0 · **`cwd`:** 어디든
- **사전 조건:** 창 1이 `Listening on port [<LOCAL_PORT>].` 상태로 열려 있음

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
# 사전 조건: 창 1의 IAP 터널이 Listening on port [<LOCAL_PORT>]. 상태
let key = ($env.USERPROFILE | path join ".ssh" "google_compute_engine")
ssh -p <LOCAL_PORT> -i $key <SSH_USER>@localhost
```

- **성공 기준:** 처음 접속이면 아래처럼 지문을 보여 주고 묻는다. `yes`를 입력하면 `Warning: Permanently added '[localhost]:<LOCAL_PORT>' (ED25519) to the list of known hosts.` 뒤에 `<SSH_USER>@<VM_NAME>:~$` 프롬프트가 나온다.

  ```
  The authenticity of host '[localhost]:<LOCAL_PORT> ([::1]:<LOCAL_PORT>)' can't be established.
  ED25519 key fingerprint is SHA256:<FINGERPRINT>.
  Are you sure you want to continue connecting (yes/no/[fingerprint])? yes
  ```

- 첫 연결의 지문은 VM 소유자가 알려 준 호스트 키와 맞는지 확인한다. 지문을 문서·채팅·커밋에 남기지 않는다.
- 새 호스트를 자동 등록하되 변경된 키는 계속 거부하려면 `-o StrictHostKeyChecking=accept-new`를 붙여도 된다(첫 지문 확인은 생략된다).
- 이 단계에서 막히면 아래 함정 순서로 본다: [4-3 경로 이스케이프](#step-escape) → [4-4 호스트 키 충돌](#step-hostkey) → [4-5 개인키 ACL](#step-acl).

<a id="step-escape"></a>
## 4-3. 함정 — Nushell `$"..."` 역슬래시 이스케이프 (함정 #2)

- **증상:** 경로를 보간 문자열에 직접 넣으면 파싱 단계에서 막힌다.

  ```text
  ssh -p <LOCAL_PORT> -i $"($env.USERPROFILE)\.ssh\google_compute_engine" <SSH_USER>@localhost
  ```

  ```
  Error: nu::parser::error
    × Invalid literal
     ╰── unrecognized escape sequence '\.' in string
  ```

- **원인:** Nushell 보간 문자열 `$"..."`에서 `\`는 이스케이프 문자를 시작한다. `\.`·`\g`는 정의된 이스케이프가 아니어서 문자열 파싱 자체가 실패한다.
- **해결:** 경로는 `path join`으로 만든다. OS 구분자를 Nu가 맞춰 준다.
- **실행 환경:** Windows Native Nushell 0.118.0 · **`cwd`:** 어디든 · **사전 조건:** 없음

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
let key = ($env.USERPROFILE | path join ".ssh" "google_compute_engine")
ls $key
```

- **성공 기준:** `ls $key`가 `<KEY_PATH>` 파일 1건을 출력한다(파싱 오류 없음). 이 `$key`를 [§4-2](#step-ssh)의 `ssh -i`에 넘긴다.
- `$key`를 쓰는 명령이 다른 세션이나 다른 블록이면 그 블록 맨 위에서 `let key = ...`를 다시 선언한다.

<a id="step-hostkey"></a>
## 4-4. 함정 — 로컬 포트 재사용 시 호스트 키 충돌 (함정 #3)

- **증상:**

  ```
  @@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@
  @    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @
  @@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@
  Someone could be eavesdropping on you right now (man-in-the-middle attack)!
  Host key for [localhost]:<LOCAL_PORT> has changed and you have requested strict checking.
  Host key verification failed.
  ```

- **원인:** OpenSSH `known_hosts`는 호스트를 `[localhost]:<LOCAL_PORT>` 단위로 기억한다. 예전 다른 VM에 같은 포트로 붙으면서 저장한 키가 남아 있으면, 새 VM의 호스트 키가 "바뀐 키"로 보여 연결을 거부한다.
- **먼저 확인(필수):** 지우기 전에 **실제로 VM을 새로 만들었거나 교체한 것이 맞는지** 확인한다. 확인 없이 지우지 않는다.

  ```nu
  # 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
  # 사전 조건: gcloud 인증 완료
  gcloud compute instances describe <VM_NAME> --zone=<ZONE> --project=<PROJECT_ID> --format="value(name,creationTimestamp)"
  ```

  - 오류 메시지의 `Offending ED25519 key in <USER_HOME>/.ssh/known_hosts:<LINE>` 줄로 어느 기록이 걸렸는지 본다.
  - 인스턴스 `creationTimestamp`와 기존에 쓰던 VM이 다르다는 것을 확인했거나, VM 소유자가 제공한 지문과 새 지문이 같을 때만 다음으로 간다. 확인할 수 없으면 멈추고 VM 소유자·콘솔에서 확인한다.
- **해결:** 해당 `[localhost]:<LOCAL_PORT>` 기록만 지운다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
# 사전 조건: 4-4에서 실제 VM 교체/신규 생성임을 확인함
let key = ($env.USERPROFILE | path join ".ssh" "google_compute_engine")
ssh-keygen -R "[localhost]:<LOCAL_PORT>"
ssh -p <LOCAL_PORT> -i $key <SSH_USER>@localhost
```

- **성공 기준:** `ssh-keygen -R`이 `known_hosts`에서 해당 항목을 지웠다고 출력하고(백업 `known_hosts.old`), 다시 접속할 때 `Are you sure you want to continue connecting ...?` 프롬프트에서 `yes` → 원격 프롬프트가 나온다.
- **재발 방지:** VM마다 `<LOCAL_PORT>`를 다르게 잡는다. 고정 접속이 잦으면 `~/.ssh/config`에 `HostKeyAlias`를 둔 [one-gateway-recovery RUNBOOK §0](../one-gateway-recovery/RUNBOOK.md#0-공통-접속)의 블록을 쓴다.

<a id="step-acl"></a>
## 4-5. 함정 — Windows 개인키 ACL·고아 SID (함정 #4)

- **증상:** 호스트 키 확인을 통과한 뒤에 아래가 난다.

  ```
  Bad permissions. Try removing permissions for user: UNKNOWN\UNKNOWN (<ORPHAN_SID>) on file <USER_HOME>/.ssh/google_compute_engine.
  @@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@
  @         WARNING: UNPROTECTED PRIVATE KEY FILE!          @
  @@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@
  Permissions for '<KEY_PATH>' are too open.
  It is required that your private key files are NOT accessible by others.
  This private key will be ignored.
  Load key "<KEY_PATH>": bad permissions
  <SSH_USER>@localhost: Permission denied (publickey).
  ```

- **원인:** Windows OpenSSH는 개인키에 현재 사용자 외 다른 보안 주체의 권한이 있으면 키를 무시한다. Windows 프로필을 다시 만들었거나 복사·복원한 키에는 **계정이 사라진 SID**(`UNKNOWN\UNKNOWN`, `S-1-5-21-...`) ACE가 남는데, 이름이 풀리지 않아 `/grant`만 추가해서는 해결되지 않는다.
- **먼저 확인:** 현재 ACL을 출력해 `UNKNOWN\UNKNOWN` 또는 괄호 안 숫자 SID를 찾는다. 그 SID를 `<ORPHAN_SID>` 자리에 쓴다.
- **실행 환경:** Windows Native Nushell 0.118.0 · **`cwd`:** 어디든 · **사전 조건:** 개인키 파일 존재

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
let key = ($env.USERPROFILE | path join ".ssh" "google_compute_engine")
icacls $key
```

- **성공 기준:** 출력에 현재 사용자 외 `UNKNOWN\UNKNOWN` 또는 `(S-1-5-21-...)` ACE가 보인다. 그 숫자 SID를 확인한다.
- **해결:** 상속을 끊고, 현재 사용자에게만 전체 권한을 주고, 고아 SID ACE를 뺀다. 숫자 SID는 `icacls`에서 앞에 `*`를 붙인다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
# 사전 조건: 위 icacls $key 출력에서 확인한 고아 SID를 <ORPHAN_SID>에 넣음
let key = ($env.USERPROFILE | path join ".ssh" "google_compute_engine")
icacls $key /inheritance:r
icacls $key /grant:r $"($env.USERNAME):F"
icacls $key /remove "*<ORPHAN_SID>"
icacls $key
```

- **성공 기준:** 마지막 `icacls $key` 출력에 `<ORPHAN_SID>`가 사라지고 현재 사용자(`$env.USERNAME`) ACE만 남는다. 이어서 [§4-2](#step-ssh)의 `ssh -p <LOCAL_PORT> -i $key <SSH_USER>@localhost`를 실행해 `<SSH_USER>@<VM_NAME>:~$` 프롬프트가 나오면 완료다.
- `/remove`가 이미 없는 SID를 대상으로 하면 "지우지 못했다"는 출력이 날 수 있다. 그 경우는 마지막 `icacls $key`로 ACE가 정리됐는지만 본다.
- `/inheritance:r`은 상속만 끊고 **명시적 ACE는 남긴다**. 그래서 고아 SID가 명시적 ACE라면 `/remove`까지 꼭 실행한다.

<a id="step-docker"></a>
## 4-6. 접속 직후 — Debian Bookworm Docker(+gh) 설치 (함정 #5 · 보너스)

- **실행 환경:** GCP VM 안 **Debian 12(Bookworm)** bash · **`cwd`:** `~` · **사전 조건:** SSH 접속 완료
- **증상:** VM의 APT 출력에 `Hit: https://download.docker.com/linux/debian bookworm InRelease`가 보이는데 `docker-compose-v2`를 설치하려 하면 거절된다.

  ```
  E: Unable to locate package docker-compose-v2
  ```

- **원인:** Ubuntu 계열 패키지명 `docker-compose-v2`를 Debian 공식 Docker 저장소에 요청했다. Docker 공식 Debian 문서의 패키지는 `docker-ce` · `docker-ce-cli` · `containerd.io` · `docker-buildx-plugin` · `docker-compose-plugin`이다.
- **검증 블록:** 공식 Docker Debian 문서 기준이며, 앞(`apt update`·`git`·`ca-certificates`·`curl`·keyrings)과 뒤(저장소 등록)가 겹치지 않게 **한 블록으로 통합**했다. Debian 12에서 그대로 실행한다.

```bash
# 실행 환경: GCP Debian 12(Bookworm) VM (bash) · cwd: ~
# 사전 조건: SSH 접속 완료, sudo 사용 가능
sudo apt-get update && sudo apt-get install -y ca-certificates curl git gh
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update && sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"

git --version && gh --version && docker --version && docker compose version
```

- **성공 기준:** 마지막 줄이 `git`·`gh`·`docker`·`docker compose` 버전을 모두 출력한다(`docker compose version`은 `Docker Compose version v2.x`).
- **코드네임:** 저장소 줄은 `bookworm`을 하드코딩하지 않고 `/etc/os-release`의 `$VERSION_CODENAME`을 읽는다(Debian 12에서 `bookworm`). 이 문서의 검증 환경은 Debian 12(`bookworm`) 기준이다.
- **keyring·저장소 줄:** GPG 키는 `/etc/apt/keyrings/docker.asc`, 저장소는 `/etc/apt/sources.list.d/docker.list`에 `arch=$(dpkg --print-architecture)`·`signed-by=/etc/apt/keyrings/docker.asc`로 쓴다(공식 Docker Debian 문서 형식). 이미 공식 Docker APT 저장소가 등록돼 있으면 `sudo curl ...`~`tee ...` 단계는 건너뛰어도 되고, 그대로 다시 실행해 덮어써도 멱등적으로 안전하다.
- **`docker-buildx-plugin`:** 이 패키지를 빼면 `docker compose build`에서 buildx 관련 경고가 난다. 공식 문서 설치 목록처럼 함께 설치한다.
- **docker 그룹:** `sudo usermod -aG docker "$USER"`는 다음 로그인부터 적용된다. 바로 쓰려면 `newgrp docker`를 실행하거나 SSH를 한 번 재접속한다.
- **`gh` 버전 참고:** `gh`는 Debian Bookworm 기본 저장소에 들어 있지만 버전이 구형(`2.23.x`대)일 수 있다. 최신이 필요하면 [GitHub CLI 공식 APT 저장소](https://github.com/cli/cli/blob/trunk/docs/install_linux.md)(`cli.github.com/packages`, `githubcli-archive-keyring.gpg`)를 추가해 `gh`를 설치한다.
- 이미 `docker.io` 같은 배포판 패키지가 깔린 VM에서는 공식 Docker 저장소 패키지와 충돌할 수 있다. 그런 VM은 공식 문서의 충돌 패키지 제거 단계를 먼저 따른다.

<a id="traps"></a>
## 5. 함정 5선 요약

| # | 증상(에러 메시지) | 원인 | 해결 | 확인 |
| --- | --- | --- | --- | --- |
| 1 | `gcloud compute ssh --tunnel-through-iap`가 별도 PuTTY/tty 창을 띄우거나 `plink.exe` 오류(`FATAL ERROR: Remote side unexpectedly closed network connection`) | Windows gcloud가 내장 PuTTY를 쓴다 | 창 1 `start-iap-tunnel` + 창 2 `ssh.exe`([§4-1](#step-tunnel)·[§4-2](#step-ssh)) | `Listening on port [<LOCAL_PORT>].` + 원격 프롬프트 |
| 2 | `unrecognized escape sequence '\.' in string` | Nu 보간 문자열 `$"..."`의 `\` 이스케이프 | `path join`으로 경로 생성([§4-3](#step-escape)) | `ls $key` 통과 |
| 3 | `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!` | 다른 VM에 같은 `[localhost]:<LOCAL_PORT>` 재사용 | VM 교체 확인 후 `ssh-keygen -R "[localhost]:<LOCAL_PORT>"`([§4-4](#step-hostkey)) | 재접속 지문 확인 → 프롬프트 |
| 4 | `UNPROTECTED PRIVATE KEY FILE!` · `UNKNOWN\UNKNOWN (<ORPHAN_SID>)` | 상속된 권한 + 계정 없는 고아 SID ACE | `icacls /inheritance:r` → `/grant:r` → `/remove "*<ORPHAN_SID>"`([§4-5](#step-acl)) | `icacls $key`에 현재 사용자만 |
| 5 | `E: Unable to locate package docker-compose-v2` | Debian 공식 Docker 저장소는 `docker-compose-plugin`(+`docker-buildx-plugin`) | 공식 keyring·저장소와 `docker-ce`·`docker-buildx-plugin`·`docker-compose-plugin` 한 블록 설치, `usermod -aG docker`([§4-6](#step-docker)) | 마지막 `git --version && gh --version && docker --version && docker compose version` |

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

공개 저장소에는 아래 실제 값을 쓰지 않는다. 오류 메시지를 인용할 때도 플레이스홀더로 바꾼다.

| 남기지 않는다 | 대신 |
| --- | --- |
| 실제 이메일·OS Login 사용자명(`..._gmail_com` 등) | `<SSH_USER>` |
| Windows 사용자명·홈 경로(`C:\Users\...`) | `<USER_HOME>` · `$env.USERPROFILE` |
| 고아 SID 숫자(`S-1-5-21-...`) | `<ORPHAN_SID>` |
| GCP 프로젝트 ID·VM 이름·존(선택) | `<PROJECT_ID>` · `<VM_NAME>` · `<ZONE>` |
| SSH 호스트 키 지문(`SHA256:...`) | `<FINGERPRINT>` |
| 개인키·공개키 내용 | 경로만(`<KEY_PATH>`) |

<a id="evidence"></a>
## 7. 실측 검증·확인 범위

| 항목 | 결과 | 근거·범위 |
| --- | --- | --- |
| 함정 #1 (PuTTY/tty·plink) | 실측 | 2026-12-30 Windows Terminal에서 `gcloud compute ssh --tunnel-through-iap`가 tty를 다시 띄움. 2026-12-29에는 `FATAL ERROR: Remote side unexpectedly closed network connection`로 중단 |
| 창 1 `start-iap-tunnel` | 실측 | 창 2의 `ssh`가 host key 확인과 키 권한 검사 단계까지 도달(터널 경유 연결 성립). `Listening on port` 원문 출력은 대화 기록에 남지 않음 |
| 함정 #2 (`unrecognized escape sequence '\.'`) | 실측 | 2026-12-30 Nushell 0.118.0 파서 오류. `path join` 대체 후 파싱 통과 |
| 함정 #3 (`REMOTE HOST IDENTIFICATION HAS CHANGED!`) | 실측 | 2026-12-30. `ssh-keygen -R "[localhost]:<LOCAL_PORT>"` 후 `Are you sure you want to continue connecting` 프롬프트와 `Permanently added` 출력 확인 |
| 함정 #4 (`UNPROTECTED PRIVATE KEY FILE!`·고아 SID) | 실측(오류) / 처방 | 오류 원문 확인. `icacls` 3단계 후 재접속 성공 출력은 그 세션 기록에 없음(사용자가 다음 지시로 전환). 명령 문법은 Microsoft icacls 공식 문서 기준 |
| 함정 #5 (`E: Unable to locate package docker-compose-v2`) | 실측(오류) / 처방 | 2026-12-30 VM apt 출력 확인. 사용자 검증 요청으로 공식 Docker Debian 문서 기준 단일 설치 블록(`docker.asc` keyring·`$VERSION_CODENAME`·`docker-buildx-plugin`·`gh` 포함)으로 교체. 이 블록의 실제 VM 실행 성공 출력은 확인 안 함 |
| 문서 Nu 블록 문법 | 통과 | Nushell 0.118.0 `nu --no-config-file --ide-check 0` — 이 문서의 Nu 블록 모두 diagnostic 0건(2026-12-30, 문서 작성 시) |
| Windows 실기 재실행 | 확인 안 함 | 이 문서 작성 작업에서는 Windows 명령을 다시 실행하지 않았다. 명령은 2026-12-30 실패·성공 기록에서 옮겼다 |
| `til-verify` CI | PR에서 확인 | PR의 `til-verify` 워크플로 결과 |

<a id="sources"></a>
## 8. 공식 근거 (2026-12-30 확인)

| 사실 | 공식 출처 |
| --- | --- |
| IAP TCP 포워딩 방화벽 `35.235.240.0/20`(IPv6 `2600:2d00:1:7::/64`), TCP forwarding 역할 `roles/iap.tunnelResourceAccessor` | [Use IAP for TCP forwarding](https://cloud.google.com/iap/docs/using-tcp-forwarding) |
| `gcloud compute start-iap-tunnel ... --local-host-port=localhost:LOCAL_PORT` 동작, 출력 `Listening on port [LOCAL_PORT].`, 1시간 비활성 시 연결 끊김·재연결 시도 | [Use IAP for TCP forwarding — gcloud](https://cloud.google.com/iap/docs/using-tcp-forwarding) |
| `gcloud compute ssh --tunnel-through-iap`, OpenSSH `~/.ssh/config`의 `ProxyCommand gcloud compute start-iap-tunnel ... --listen-on-stdin`, PuTTY 설정 | [Connect to Linux VMs using Identity-Aware Proxy](https://cloud.google.com/compute/docs/connect/ssh-using-iap) |
| `start-iap-tunnel` 인자(`INSTANCE_NAME`, `INSTANCE_PORT`, `--local-host-port` 기본 `localhost:0`, `--zone`) | [`gcloud compute start-iap-tunnel`](https://cloud.google.com/sdk/gcloud/reference/compute/start-iap-tunnel) |
| `gcloud compute ssh`의 `--tunnel-through-iap`, `--ssh-key-file`, 사용자 기본값 | [`gcloud compute ssh`](https://cloud.google.com/sdk/gcloud/reference/compute/ssh) |
| `icacls /inheritance:r`(상속 끊기·상속 ACE 제거), `/grant:r`, `/remove`, 숫자 SID 앞 `*` | [icacls — Microsoft Learn](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls) |
| `ssh-keygen -R hostname`의 `known_hosts` 항목 제거 | [ssh-keygen(1) — OpenBSD manual](https://man.openbsd.org/ssh-keygen) |
| Docker 공식 Debian 저장소: GPG 키 `/etc/apt/keyrings/docker.asc`, `signed-by=`, 패키지 `docker-ce`·`docker-ce-cli`·`containerd.io`·`docker-buildx-plugin`·`docker-compose-plugin`, `usermod -aG docker` | [Install Docker Engine on Debian](https://docs.docker.com/engine/install/debian/) · [Linux post-install — docker group](https://docs.docker.com/engine/install/linux-postinstall/) |
| `gh` 공식 APT 저장소(`cli.github.com/packages`, `githubcli-archive-keyring.gpg`) | [Installing gh on Linux — GitHub CLI](https://github.com/cli/cli/blob/trunk/docs/install_linux.md) |
| Nushell `path join` | [path join — Nushell](https://www.nushell.sh/commands/docs/path_join.html) |

<a id="limits"></a>
## 9. 한계·범위 밖

- **`~/.ssh/config` 한 줄 접속**은 [one-gateway-recovery RUNBOOK §0](../one-gateway-recovery/RUNBOOK.md#0-공통-접속)이 다룬다. 이 플레이북은 2-터미널 절차만 다룬다.
- **AI 에이전트·자동화용 무키 접속**은 [tailscale-userspace-keyless-ssh](../tailscale-userspace-keyless-ssh/README.md)를 쓴다(Tailscale userspace + 태그 ACL + `paramiko` over SOCKS5, 공개 22 포트 0개 유지).
- **OS Login 전용 환경의 역할·키 배포**, IAP Desktop, PuTTY 자체 설정은 다루지 않는다.
- **함정 #4·#5의 최종 성공 출력**은 이 기록에서 확인되지 않았다(§7). 같은 환경에서 다시 실행하면 마지막 `icacls $key` 출력과 `docker compose version` 출력으로 확정한다.
- IAP 터널은 **1시간 비활성 시 끊길 수 있다**. 끊기면 창 2의 SSH가 종료되므로 창 1을 다시 열고 창 2 명령을 재실행한다.
- `gcloud compute ssh --troubleshoot` 진단 절차와 방화벽 규칙 생성·변경(승인 대상)은 이 플레이북 범위 밖이다.
