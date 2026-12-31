# 로컬 한정 샌드박스 검증 · Nushell 0.118 실측 함정 플레이북 (local-sandbox-validation)

에이전트의 샌드박스 안에서 직접 실행할 수 없는 OS·런타임(Windows Native `pwsh`/`nu`, Windows DPAPI, 로컬 GPU 등)을 **추측 명령 왕복으로 사후 디버깅하지 않도록**, 다섯 가지를 한 폴더에 모은 모듈형 플레이북이다.

1. **Information-First** — 내부에서 실행·검증할 수 없는 환경은 추측 명령을 여러 번 던지지 않고, 필요한 환경 팩트를 **한 번에 구체적으로** 요청한다([§2](#information-first)).
2. **로컬 한정 샌드박스 접속(최소 권한)** — 권장 아키텍처는 **Docker Sandboxes(`sbx`) microVM + Tailscale SSH**(OpenSSH `sshd` 불필요)다. `<sandbox-workspace>` 한 폴더만 마운트한 microVM 안에서만 실험·검증하고, 전송(tailnet)·ACL·`sbx` 네트워크 정책·계정·경로 경계를 겹쳐 닫는다([§3](#sandbox-access), [§3.1](#sbx-microvm)).
3. **Tailscale Auth Key 생명주기 자동화(Nushell 단일 스택)** — OAuth client로 Auth Key를 **발급(`new-ts-authkey`) · 목록(`list-ts-authkeys`) · 폐기(`revoke-ts-authkey`) · 교체(`rotate-ts-authkey`)** 한다. Nushell 내장 `http post`/`http get`/`http delete`만 쓰므로 Go가 필요 없다([§3.4](#tailscale-authkey)).
4. **Nushell 0.118 + Windows Native 실측 함정 6선** — 2026-12-26에 실환경에서 확인한 증상·원인·해결책([§5](#nushell-traps)).
5. **비밀값·캐시·데이터 이관 경계** — `ops-secret`·`.osec` 3-OS 암호화 백엔드([§3.6](#ops-secret)), `sbx` 호스트 영구 캐시 분리([§3.7](#host-cache)), 간접 SSH 번들·Docker named volume `:ro` 백업([§3.8](#indirect-ssh-backup)).

> **개인정보·실값 없음.** 이 폴더의 경로·키 이름·호스트·계정은 전부 플레이스홀더다: `<sandbox-workspace>`, `<sandbox-dir>`, `<sandbox-name>`, `<sandbox-user>`, `<sandbox-host>`, `<agent-host>`, `<host-drive>`, `<vault-dir>`, `<tunnel-host>`, `<plugin>`, `<client_id>`, `<client_secret>`, `EXAMPLE_KEY`, `ENV_VAR`. 개인 PC 실경로(`<drive>:\...`, `<user-home>\...`), 실제 tailnet 도메인·Tailscale IP, 실제 OAuth/Auth Key 값, 실제 비밀키 이름 목록, 실제 프로젝트 ID·이메일은 공개 저장소에 쓰지 않는다([§6](#public-private-boundary)).

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 없애는가 | [§1](#purpose) |
| Information-First 체크리스트 | 한 번에 받아올 최소 환경 팩트 4종과 질문 템플릿 | [§2](#information-first) |
| 로컬 한정 샌드박스 접속 | 격리 계층·전송·인증·계정/경로·금지선·감사/종료 | [§3](#sandbox-access) |
| 권장 아키텍처: `sbx` microVM + Tailscale SSH | 호스트/VM 실측 스펙·네트워크 정책·ACL 예시·실측 검증 결과 | [§3.1](#sbx-microvm) |
| 대안: 호스트 `sshd` + tailnet/Cloudflare | `sshd_config`·`authorized_keys`·`icacls` 최소 예시 | [§3.2](#host-sshd) |
| Tailscale Auth Key 생명주기(OAuth·Nushell) | `new`/`list`/`revoke`/`rotate-ts-authkey`, 비밀값 보호 | [§3.4](#tailscale-authkey) |
| `ops-secret`·`.osec` 3-OS 암호화 백엔드 | `nu_plugin_ops_secret`(Windows DPAPI·Linux/macOS 별도 백엔드), 파이프 전용 저장·복호화 | [§3.6](#ops-secret) |
| `sbx` 호스트 영구 캐시 분리 | Windows `:ro` 참조 · Linux `rw` 압축 아카이브 · `-e` 캐시 env 5개 고정 | [§3.7](#host-cache) |
| 간접 SSH 번들 이관 · named volume `:ro` 백업 | SSH 키는 호스트에만, 임시 컨테이너 `:ro` tar·검증 후 정리 | [§3.8](#indirect-ssh-backup) |
| 사전 질문 체크리스트 | 사용자·PC 에이전트가 먼저 답할 것 | [§4](#preflight-questions) |
| Nushell 0.118 함정 6선 | 2026-12-26 실측: 증상 → 원인 → 해결 → 확인 | [§5](#nushell-traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 빠른 시작 (`sbx-bootstrap`) | 기동 → 정책 → Tailscale 설치 → 키 발급 → Tailscale SSH → 검증 → 회수 | [§7](#quick-start) |
| 공식 근거 | 확인한 공식 문서와 사실 | [§8](#sources) |
| 한계·확인 안 함 | 다루지 않는 것 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 샌드박스에서 실행할 수 없는 환경은 **질문을 먼저** 하고, 질문에는 다른 에이전트(PC 쪽)가 대신 답할 수 있을 만큼 구체적인 명령과 기대 출력을 붙인다.
- 로컬 확인이 필요할 때는 **사용자가 허용한 워크스페이스 `<sandbox-workspace>` 1개만 마운트한 `sbx` microVM**만 열고, 나머지는 격리·권한·경로·네트워크 네 층에서 닫는다.
- 실측으로 확인한 셸·플러그인·격리 함정은 같은 실수를 되풀이하지 않도록 기록한다.

### 적용 조건 (이럴 때 쓴다)

- Windows Native `pwsh`/`nu`, DPAPI, 로컬 GPU, 데스크톱 앱처럼 **샌드박스 밖에서만 실행**되는 검증이 필요할 때
- 사용자가 만든 로컬 산출물(플러그인 빌드, 암호문, 로그)을 실환경에서 확인해야 할 때
- 다른 에이전트가 사용자 PC에서 **실험·검증만 하도록** 최소 권한 통로를 열어야 할 때
- "이 명령이 왜 실패했는지"를 추측으로 여러 번 되묻고 있을 때 — **멈추고 Information-First 질문으로 전환한다**

### 적용하지 않을 때

- 샌드박스 안에서 그대로 실행·검증할 수 있는 작업(파일 편집, GitHub API, 테스트 실행)
- 사람이 직접 해야 하는 결정·승인(비밀값 값 공개, 계정 비밀번호, 결제) — 이 플레이북은 **최소 권한 검증 통로**와 키 생명주기만 다루고, 비밀값 **값 자체**를 문서·로그에 남기지 않는다

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| 추측 명령을 여러 차례 던지며 사후 디버깅 | 사용자·PC 에이전트와의 왕복이 길어지고, 틀린 명령이 비밀값 노출 사고로 이어질 수 있다 | [§2](#information-first) Information-First 질문 한 묶음 |
| 질문마다 정보를 하나씩 핑퐁 | 버전·OS·에러 원문이 한 번에 모이지 않아 진단이 느리다 | 4종 팩트(OS/셸 버전·도구 버전·에러 원문·경로 존재)를 한 번에 묻는다 |
| 호스트 PC에 에이전트를 직접 들임(`sshd` 셸) | 경로 안내만으로는 Windows DPAPI 금고·브라우저 프로필·다른 프로젝트를 커널 수준에서 막기 어렵다 | [`sbx` microVM + 단일 워크스페이스 마운트](#sbx-microvm) |
| 공유기 포트포워딩·DMZ로 22번 공개 | 스캔·무차별 대입에 바로 노출된다 | Tailscale tailnet 또는 Cloudflare Access+Tunnel([§3](#sandbox-access)) |
| 비밀번호 인증·메인 로그인 계정 사용 | 유출 시 개인 계정 전체가 열린다 | Tailscale SSH(`autogroup:nonroot`) 또는 Ed25519 키 전용 + 전용 계정 + `<sandbox-workspace>` 경계 |
| 장기 Auth Key 하나를 계속 재사용 | 유출 시 90일 내내 새 노드 등록이 가능하다 | OAuth client로 단기·일회용 키를 발급·폐기·교체([§3.4](#tailscale-authkey)) |
| 비밀값을 명령 인자·화면·로그에 출력 | 셸 히스토리·터미널 버퍼·에이전트 기록에 남는다 | 값은 `let`·파이프·환경변수(`--auth-key="$TS_KEY"`·`sbx exec -e`)로만 흐르게 하고, 판정은 `<set>`/`<missing>`·길이·`true/false` |
| `catch { false }`로 에러를 삼킴 | 원인 추적 불가 | `catch {\|e\| $e.msg }`로 메시지만 받는다([§5.5](#nushell-trap-5)) |
| 검증 없이 "됐을 겁니다"로 다음 단계 | 실패를 늦게 알게 된다 | 성공 기준(기대 출력)을 적고 출력을 받아 판정 |

<a id="information-first"></a>
## 2. 원칙 1 — Information-First 체크리스트

### 원칙

내부에서 실행·검증할 수 없는 환경은 **추측으로 명령을 여러 번 던지지 않는다.** 필요한 환경·버전·에러 정보를 **한 번에 구체적으로** 질문한다. 질문은 사용자뿐 아니라 **PC 쪽 에이전트가 대신 답할 수 있는 형태**(복붙 가능한 명령 + 기대 출력 형식 + 플레이스홀더)로 만든다.

### 한 번에 받아올 최소 환경 팩트 4종

| # | 팩트 | 왜 필요한가 | 요청 예 (읽기 전용) | 받을 형식 |
| --- | --- | --- | --- | --- |
| 1 | **OS·셸 버전** | Windows Native인지 WSL/Linux/macOS인지, `pwsh` 7인지 5.1인지, `nu` 버전이 무엇인지에 따라 문법·경로·기능이 달라진다 | `nu --version` · `pwsh --version` · `$PSVersionTable.OS` | 버전 문자열 그대로 |
| 2 | **도구 버전·경로** | 도구 부재·버전 불일치·다른 `PATH` 우선순위(예: Windows Store 스텁 `python3.exe`가 `rc=9009`)를 가려낸다. 플러그인은 `nu-plugin` 프로토콜 버전이 Nushell 버전과 같아야 한다 | `<tool> --version` · `which <tool>` / `Get-Command <tool>` | 버전 + 경로 + 종료 코드 |
| 3 | **에러 원문** | 에러 코드(`nu::shell::io::broken_pipe`, `nu::parser::error` 등)와 메시지가 원인을 좁힌다. 의역·요약하면 추측이 늘어난다 | 없음 — 방금 실행한 출력 그대로 | 실행한 명령 1줄 + 에러 원문 전체(코드 포함) |
| 4 | **관련 경로 존재 여부** | 파일·디렉터리가 실제로 있는지, 파일인지 디렉터리인지, 크기가 얼마인지 | `ls <path>` · `Test-Path <path>` · `$env.PWD` | 있음(`file`/`dir`, 크기) 또는 없음 |

### 질문 규칙

1. **한 번에 묶어 묻는다.** 4종 팩트를 한 메시지에 담고, 단계마다 핑퐁하지 않는다.
2. **비밀값을 출력하는 명령은 요청하지 않는다.** 비밀값 확인은 무노출 판정으로 바꾼다: `(... | bytes length) > 0`, `<set>`/`<missing>`, `true/false`, 개수.
3. **질문마다 성공 기준(기대 출력)을 적는다.** "이렇게 나오면 통과"가 없으면 받은 출력으로 판정할 수 없다.
4. **실행 환경·`cwd`·사전 조건을 명시한다.** 안내 형식은 [`paired-script-env-alias` §5](../paired-script-env-alias/README.md#agent-checklist)를 따른다.
5. **받은 답은 실측값만 근거로 쓴다.** 추측을 사실처럼 적지 않는다. 받은 출력으로 판정할 수 없으면 같은 질문을 반복하지 말고, 무엇이 더 필요한지 한 줄로 좁혀 묻는다.

### 질문 템플릿 (복붙용)

```text
- 실행 환경: <OS 이름/빌드 · 터미널 · Windows Native | WSL | macOS | Linux>
- 셸: `nu --version` → <0.118.0> / `pwsh --version` → <7.x>
- 도구: `<tool> --version` → <...> · 경로 `which <tool>` → <...>
- 실행한 명령(그대로):
  <명령 1줄>
- 에러 원문(전체, 코드 포함):
  <에러 코드 + 메시지>
- 경로 존재: `ls <path>` → <있음(file, 11.7 MB) | 없음>
- 성공 기준: <무엇이 보이면 통과인지>
```

### 나쁜 질문 → 좋은 질문

| 나쁜 질문 | 왜 부족한가 | 좋은 질문 |
| --- | --- | --- |
| "에러가 났어요" | 에러 코드·명령·환경이 없다 | 실행한 명령 1줄 + 에러 원문 전체 + `nu --version` |
| "플러그인 등록이 안 돼요" | 버전 불일치·경로 문제·핸드셰이크 실패를 가를 수 없다 | `nu --version`, `ls <plugin-path>`, 실패한 `plugin add` 명령과 에러 코드 |
| "파일이 있나요?" | 존재만으로는 부족하고, 권한·종류·크기가 필요하다 | `ls <path>` 출력(종류·크기 포함) |
| "키가 잘 들어갔나요?" | 비밀값을 보여 달라는 요구가 된다 | `(... \| bytes length) > 0`의 `true/false`와 파일 개수 |

<a id="sandbox-access"></a>
## 3. 원칙 2 — 로컬 한정 샌드박스 접속 아키텍처 (최소 권한)

### 목표

사용자가 허용한 **워크스페이스 `<sandbox-workspace>` 1개**만 마운트한 격리 환경에서만 실험·검증할 수 있게 한다. 열지 않아도 되는 것은 격리·전송·인증·계정·경로·네트워크 층에서 닫는다.

### 계층별 설계

| 계층 | 선택지 | 해야 하는 것 | 하지 않는 것 |
| --- | --- | --- | --- |
| **격리** | **Docker Sandboxes(`sbx`) microVM(권장)** · 호스트 `sshd`(대안) | 워크스페이스 `<sandbox-workspace>` 단독 마운트, `Ports: none published`·`Secrets: none`·`MCP servers: none`, 활성 세션 유지 | 호스트 PC에 `sshd` 셸 직접 개방, 탐색기 드라이브 전체 마운트, VM에 비밀값 주입 |
| **전송** | A. **Tailscale** tailnet · B. **Cloudflare Access + Tunnel** (`cloudflared`) | tailnet 안 또는 Access 정책 뒤에서만 SSH에 도달. Cloudflare Tunnel은 **아웃바운드 전용** 연결 | 공개 인터넷에 22 노출, 공유기 포트포워딩·UPnP·DMZ, `0.0.0.0` 바인딩 |
| **인증** | **Tailscale SSH**(`tailscale up --ssh`, `autogroup:nonroot`) 또는 **Ed25519 키 전용**(호스트 `sshd` 대안) | Tailscale ACL `ssh.action=accept`·`users: autogroup:nonroot`; Ed25519라면 `PasswordAuthentication no`, `AuthenticationMethods publickey`, `authorized_keys`에 `restrict`·`from=`·`command=` | 비밀번호·키보드 대화형 인증, 메인 계정 키 공유, 재사용하는 장기 키 |
| **계정** | 전용 비권한 계정 `<sandbox-user>` (`sbx` `shell` 킷은 기본 `agent`, `uid=1000`) | 관리자 권한 없음, 홈을 워크스페이스 중심으로 사용 | 개인 로그인 계정으로 접속 |
| **경로 경계** | microVM 파일시스템 + `<sandbox-workspace>` 단독 마운트 · (대안) OS ACL + `ForceCommand` | `<sandbox-workspace>`만 읽기·쓰기, 시작 `cwd` 고정 | 사용자 홈 전체·다른 프로젝트 폴더·호스트 드라이브 접근 |
| **네트워크** | `sbx` 정책(`default-deny-all` fallback + Tailscale 전용 규칙) + tailnet ACL | 최소 호스트·포트만 허용(`tag:agent → tag:sandbox tcp:22` 단방향) | `balanced` 기본 허용을 그대로 둔 채 인터넷 전면 개방, 역방향·`:443` 허용 |
| **감사·종료** | 세션 기록 + 즉시 폐기 | Auth Key 폐기(`revoke-ts-authkey`), microVM 정지·제거(`sbx stop`/`sbx rm`), 호스트 `sshd` 대안이면 키 줄 삭제·계정 비활성·ACL 회수 | 로그에 비밀값 기록, 키 방치 |

<a id="sbx-microvm"></a>
### 3.1 권장 아키텍처 — Docker Sandboxes(`sbx`) microVM + Tailscale SSH (2026-12-26~27 실측)

호스트 OS의 `sshd`에 에이전트를 직접 들이는 대신 **`sbx` microVM을 격리 계층**으로 쓴다. VM 안에는 OpenSSH `sshd`를 띄우지 않고, VM 안에서 띄운 `tailscaled`의 `--ssh`(Tailscale SSH)가 `tcp:22`를 직접 처리한다.

#### 실측 스펙

| 항목 | 실측값 (2026-12-26~27) |
| --- | --- |
| CLI·데몬 | `sbx v0.57.0` (`sbx create` · `sbx exec` · `sbx inspect` · `sbx policy`) |
| 에이전트·킷 | `shell` (agent-less Bash 로그인 셸) · 이미지 `docker.io/sbx/shell` |
| VM OS·커널 | Docker Hardened Images / Debian GNU/Linux `13 (trixie)` · microVM 커널 `7.0.14-sailor.15-x86_64-4k` (`uname -a`) |
| `/dev/net/tun` | **없음** → `tailscaled --tun=userspace-networking` 필수 |
| 기본 도구 | `bash`·`git`·`python3`·`docker`·`curl`·`jq` (미설치: `node`·`npm`·`nu`·`cargo`) |
| VM 계정 | `agent` (`uid=1000`, 비-root, 그룹 `sudo`·`docker` — 일회용 microVM 안이라 호스트 영향 없음) |
| 호스트 마운트 | `<sandbox-workspace>` → VM 내부 경로 **단 1개만** |
| 노출 | `Ports: none published` · `Secrets: none` · `MCP servers: none` |
| VM 안 Tailscale | `tailscaled 1.106.8` userspace + `--ssh`, 태그 `tag:sandbox` |
| OpenSSH `sshd` | **불필요** (`tailscaled be-child ssh-monitor --uid=1000 … --local-user=agent` 프로세스로 확인) |

#### 호스트 준비 (Windows, 공식 문서 기준)

- Windows 11 + 64-bit x86 CPU + **Windows Hypervisor Platform** 활성화(`Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All`). `sbx`는 Docker Desktop·Docker Engine 없이 설치한다.
- 설치: `winget install -h Docker.sbx` → `sbx login` → `sbx create --name <sandbox-name> shell <sandbox-workspace>` → `sbx inspect <sandbox-name>`.
- **성공 기준**: `sbx inspect`에 `Ports: none published` · `Secrets: none` · `MCP servers: none` · `Sessions: 1`(활성 세션 유지) · `Configured host mounts: <sandbox-workspace>` 1개만 보인다.

#### VM 내부에 Tailscale 설치 (Debian 13 · 실측 성공 명령)

Docker Hardened Images Debian 13 microVM 안에는 `tailscale`이 기본 설치돼 있지 않다. 아래는 2026-12-27 VM 안에서 **실제로 성공한 apt 명령**이다(사전 조건: `/etc/apt/sources.list.d/tailscale.list` Tailscale apt 저장소 목록이 준비된 상태 — 이 목록을 만든 경로는 확인 안 함).

```bash
# VM 내부 (sbx exec <sandbox-name> bash -lc '...')
# apt 캐시를 VM 워크스페이스($PWD/.cache/apt) 안에 두어 호스트가 아닌 VM 안에만 쌓이게 한다
set -e
mkdir -p ./.cache/apt/partial
sudo apt-get update \
  -o Dir::Etc::sourcelist="sources.list.d/tailscale.list" \
  -o Dir::Etc::sourceparts="-" \
  -o APT::Get::List-Cleanup="0"
sudo apt-get install -y \
  -o Dir::Cache::archives="$PWD/.cache/apt" \
  tailscale tailscale-archive-keyring
```

- 이미 설치돼 있으면 건너뛴다(`if ! command -v tailscale >/dev/null 2>&1; then … fi` — `sbx-ts-install`([§7](#quick-start))).
- `*.tailscale.com` TCP 허용 규칙(`pkgs.tailscale.com` 포함)과 `default-os-packages`(Debian 저장소) 허용 묶음 안에서 설치된다.

#### VM 내부에서 `tailscaled` + Tailscale SSH 기동

```bash
# VM 내부 (sbx exec <sandbox-name> bash -lc '...') — /dev/net/tun 이 없으므로 userspace 모드
sudo mkdir -p /var/lib/tailscale /var/run/tailscale
sudo nohup tailscaled --tun=userspace-networking \
  --state=/var/lib/tailscale/tailscaled.state \
  --socket=/var/run/tailscale/tailscaled.sock >/tmp/tailscaled.log 2>&1 </dev/null &

# --ssh · --advertise-tags 는 tailscaled 가 아니라 tailscale up 의 플래그다
# 키는 리터럴이 아니라 환경변수($TS_AUTH_KEY)로만 참조한다
sudo tailscale --socket=/var/run/tailscale/tailscaled.sock up \
  --auth-key="$TS_AUTH_KEY" --hostname="<sandbox-host>" \
  --ssh --advertise-tags="tag:sandbox" --timeout=30s

sudo tailscale --socket=/var/run/tailscale/tailscaled.sock status
```

- **비밀값 전달 표준(기본):** `--auth-key="..."`에 키를 **리터럴로 쓰지 않는다.** 호스트 DPAPI 금고(`ops-secret` 등) → 환경변수 주입 → 1회 명령 실행의 형태로, 명령에는 항상 **`--auth-key="$TS_AUTH_KEY"`**(또는 `$TS_KEY`)처럼 환경변수 이름만 쓴다. 호스트에서는 `sbx exec -e TS_AUTH_KEY`(값이 아닌 **이름**만 넘김 — sbx 0.39.0+)로 VM에 전달한다. 명령줄·파일·셸 히스토리·로그에 평문 0바이트 → 환류·마스킹 작업이 필요 없다.
- **수명주기 주의:** `sbx`는 활성 세션이 0이 되면 자동 정지된다(공식 문서: 세션이 없으면 정지, 실측 `Sessions: 1`). **VM을 다시 띄우면 내부 `tailscaled`도 다시 띄워야 한다** → `sbx-ts-start`로 한 줄 자동화([§7](#quick-start)).
- 참고: `sbx`는 `create` 뒤 세션이 없으면 정지 상태이므로, 재기동은 `sbx exec`(정지된 샌드박스를 먼저 시작) 또는 `sbx run`으로 한다.

#### 네트워크 정책 (`sbx` 로컬 정책 — 실측)

- `sbx policy ls <sandbox-name>` 실측: **`fallback: deny when no rule decides from default-deny-all`** + `allow 199 hosts from … local-policy`.
- 199개 허용 = **`balanced` 프리셋 기본 6묶음** (`default-ai-services` · `default-package-managers` · `default-code-and-containers` · `default-cloud-infrastructure` · `default-os-packages` · `default-cert-validation`) + **Tailscale 전용 5규칙**(sandbox-scoped):

```nu
# 실행 환경: Windows Native Nushell · cwd 무관 — `<sandbox-name>`은 실제 이름으로 치환
sbx policy allow network "*.tailscale.com" --protocol tcp --sandbox <sandbox-name>
sbx policy allow network "*.tailscale.io"  --protocol tcp --sandbox <sandbox-name>
sbx policy allow network "tailscale.com"   --protocol tcp,udp --sandbox <sandbox-name>
sbx policy allow network "*.tailscale.com" --protocol udp --sandbox <sandbox-name>
sbx policy allow network "*.tailscale.io"  --protocol udp --sandbox <sandbox-name>
sbx policy ls <sandbox-name>
```

- **UDP 주의(공식 문서):** 로컬 샌드박스의 UDP egress는 실험 기능이며 기본 꺼짐이다. UDP 규칙을 쓰려면 `sbx settings set platform.allowExperimentalFeatures true` · `sbx settings set feature.udp-egress true`가 필요하다. TCP 3규칙만으로도 DERP(TCP 443) 경유 연결은 성립한다(실측: direct 연결은 미성립, `DERP(tok)` 경유 131ms).
- **더 엄격히 잠그려면:** `balanced`를 끄고(프리셋 Locked Down = `sbx policy init deny-all`) 작업에 필요한 레지스트리·Tailscale 규칙만 추가한다. 프리셋은 `sbx policy init allow-all|balanced|deny-all`로 최초 1회 정하고, 이미 정한 뒤 바꾸려면 `sbx policy reset`(모든 로컬 정책을 비우고 다시 시작) 또는 `sbx policy rm network`로 개별 규칙을 뺀다(공식 문서). `balanced`가 켜져 있으면 AI 서비스·패키지 매니저 등 194개 호스트가 열린 상태이므로, 실험 밖으로 나가지 않게 하려면 Locked Down에서 시작하는 편이 낫다.

#### ACL 경계 (Tailscale, 예시 JSON)

```json
{
  "tagOwners": {
    "tag:agent": ["autogroup:admin"],
    "tag:sandbox": ["autogroup:admin"]
  },
  "grants": [
    {"src": ["autogroup:member"], "dst": ["autogroup:self", "tag:sandbox"], "ip": ["*"]},
    {"src": ["tag:agent"], "dst": ["tag:sandbox"], "ip": ["tcp:22"]}
  ],
  "ssh": [
    {
      "action": "accept",
      "src": ["autogroup:member", "tag:agent"],
      "dst": ["tag:sandbox"],
      "users": ["autogroup:nonroot"]
    }
  ],
  "tests": [
    {"src": "tag:agent", "accept": ["tag:sandbox:22"], "deny": ["tag:sandbox:443"]},
    {"src": "tag:sandbox", "deny": ["tag:agent:22"]}
  ]
}
```

- **`tag:agent` → `tag:sandbox` `tcp:22` 단방향만** 허용한다. `:443` 및 역방향 `tag:sandbox → tag:agent:22`는 차단하고, `tests`로 저장 시 확인한다.
- Tailscale SSH는 `action: accept`, `users: ["autogroup:nonroot"]`로 **비-root 계정(`<sandbox-user>`)만** 연다.
- `autogroup:member` → `tag:sandbox` `*` 규칙은 tailnet 구성원의 운영용 접근이다. 구성원도 막고 싶으면 이 규칙을 빼고 필요한 `tag:*`만 남긴다.

#### 실측 검증 결과 (에이전트 → `sbx` microVM)

에이전트 측도 `/dev/net/tun`이 없어 **userspace `tailscaled` + SOCKS5(`127.0.0.1:1055`)** 로 붙었다.

| 검증 항목 | 결과 | 실측 근거 |
| --- | --- | --- |
| `tag:agent` → `tag:sandbox` `tcp:22` (IP·MagicDNS) | **허용** | SOCKS5 경유 `socks_rep=0`, 배너 `SSH-2.0-Tailscale` |
| `tcp:443` | **차단** | `socks_rep=1` |
| Tailscale SSH 로그인 (`<sandbox-user>@<sandbox-host>`) | **성공** | 시스템 `ssh` 없이 Python `paramiko` `auth_none` → `AUTH OK: True`, `exit 0` · `uid=1000(agent)` · `pwd=/home/agent` |
| 호스트 드라이브 | **격리** | `/mnt/<host-drive>` → `No such file or directory` |
| 호스트 DPAPI 금고 | **격리** | `<vault-dir>` → `No such file or directory` |
| 외부 인터넷 | **차단** | `curl https://example.com` → `Could not resolve host` · `HTTP=000` |
| 피어 연결 | DERP 경유 | `pong from <sandbox-host> via DERP(tok) in 131ms` (direct 미성립) |

- `paramiko`는 시스템 `ssh` 바이너리가 없는 에이전트 환경에서도 SOCKS5 소켓을 그대로 `paramiko.Transport`에 넘겨 `auth_none`으로 Tailscale SSH에 로그인한다([§7](#quick-start) C).

<a id="host-sshd"></a>
### 3.2 대안 — 호스트 `sshd` + tailnet / Cloudflare Access + Tunnel

`sbx` microVM을 쓸 수 없을 때만 쓰는 대안이다. 호스트 `sshd` 직접 셸은 경로 안내만으로 민감 경로를 커널 수준에서 막기 어렵다는 점을 전제로, 최소한 전송·인증·계정·경로를 겹쳐 건다.

#### A. Tailscale 경로

- Tailscale은 tailnet(WireGuard) 안에서만 기기에 도달한다. Windows에서는 **일반 OpenSSH Server를 tailnet 인터페이스로만** 열고, Tailscale ACL로 접속 가능한 소스 기기를 제한한다.
- **Tailscale SSH 서버는 Linux와 macOS(open-source `tailscaled`)만 지원한다**(2026-01 공식 문서 기준). Windows 호스트를 Tailscale SSH 서버로 만들 수 없으므로 `sshd` + tailnet 조합을 쓴다. (Linux/macOS 호스트라면 `tailscale up --ssh`가 Tailscale SSH 서버를 제공한다.)
- 방화벽 인바운드 규칙도 tailnet 인터페이스(예: Tailscale 어댑터)로만 좁힌다. tailnet 밖 주소에서 22에 닿지 않는지 실측한다.

#### B. Cloudflare Access + Tunnel 경로

- `cloudflared`가 Cloudflare 글로벌 네트워크로 **아웃바운드 연결만** 맺으므로 인바운드 포트를 열지 않는다. 공유기 포트포워딩이 필요 없다.
- SSH는 Tunnel의 공개 호스트명(`<tunnel-host>`)에 매핑하고 **Access 정책**으로 허용 사용자·기기를 제한한다. 클라이언트는 `ProxyCommand`로 `cloudflared access ssh`를 쓴다.
- **Access for Infrastructure**를 쓰면 대상·SSH 사용자·허용 동작(대화형 셸/원격 명령/SFTP/포트 포워딩)을 정책으로 좁히고, SSH 명령 로깅을 남기며, 장기 키 대신 단기 인증서를 쓸 수 있다. (요금·플랜 조건은 [§9](#limits) 참고)

#### `sshd_config` 최소 예시 (플레이스홀더)

```text
# 예시 — 실제 계정·경로·호스트는 비공개로 두고 플레이스홀더로만 적는다
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
AllowUsers <sandbox-user>
AllowTcpForwarding no
AllowAgentForwarding no
# 선택: 시작 셸을 <sandbox-dir>에 가두는 래퍼 (Windows OpenSSH에서의 동작은 실측 필요)
ForceCommand <sandbox-shell-wrapper>
```

- Windows OpenSSH Server의 설정 파일 기본 위치는 `%ProgramData%\ssh\sshd_config`이고 서비스 이름은 `sshd`다.
- `authorized_keys` 한 줄에도 제한을 건다:

```text
restrict,command="<sandbox-shell-wrapper>" ssh-ed25519 AAAA...<sandbox-key>
```

- Windows에서 `<sandbox-dir>` 권한을 `<sandbox-user>`에게만 열려면 상속을 끊고 최소 권한을 준다:

```powershell
icacls "<sandbox-dir>" /inheritance:r /grant:r "<sandbox-user>:(OI)(CI)M"
```

<a id="sandbox-boundaries"></a>
### 3.3 접근 금지선

`<sandbox-workspace>` 밖은 **열지 않는다.** `sbx` microVM에는 호스트 드라이브·금고가 아예 마운트되지 않지만(위 실측), 호스트 `sshd` 대안에서는 아래를 특히 건드리지 않는다.

- 개인 금고·DPAPI 저장소(암호문 `.osec`·로컬 비밀 저장소 파일·자격 증명 관리자 항목 — 예: `<vault-dir>`). DPAPI(`CryptProtectData`)는 같은 로그온 자격 증명·같은 컴퓨터에서만 복호화되지만, 그 조건이 맞는 프로세스는 읽을 수 있다 — 그래서 **경로와 계정(그리고 microVM)으로 막는다**.
- 브라우저 프로필·쿠키·비밀번호 저장소
- 시스템 경로(`C:\Windows`, `C:\Program Files`, `/etc`, `/usr`, `/System`)
- 다른 프로젝트 폴더·저장소 클론
- SSH 키·클라우드 자격 증명(`~/.ssh`, `~/.aws`, `~/.config/gcloud`, `%APPDATA%` 등)
- 메인 사용자의 홈 디렉터리 전체

> 원칙은 **허용 목록(allowlist)만 연다**이다. 금지 목록은 사고 방지용 참고이고, 경계 자체는 OS ACL·계정 권한·`ForceCommand`·microVM 마운트로 강제한다.

<a id="tailscale-authkey"></a>
### 3.4 Tailscale Auth Key 생명주기 자동화 — OAuth client + Nushell 내장 `http`

장기 Auth Key를 고정해 두지 않는다. **OAuth client**(`auth_keys` 쓰기 권한 + 허용 태그)를 한 번 만들어 두고, 필요할 때마다 **Nushell 내장 `http post`/`http get`/`http delete`** 로 토큰 교환 → 키 발급 → 목록 → 폐기 → 교체를 수행한다(Go·외부 CLI 불필요).

#### 사전 준비 (최초 1회, 공식 문서)

1. Tailscale Admin Console → **Trust credentials** → **Credential** → **OAuth**.
2. Scopes에서 **Auth Keys 쓰기(`auth_keys`)** 를 켜고, 허용 태그로 **`tag:sandbox` · `tag:agent`** 를 지정한다.
3. Client ID와 Client secret을 복사한다. **secret은 생성 화면을 닫으면 다시 볼 수 없다.** 대소문자를 구분한다.
4. 보관 위치: `TS_API_CLIENT_ID` / `TS_API_CLIENT_SECRET`을 **호스트 PC 환경변수 또는 DPAPI 금고**에만 둔다. 공개 저장소·에이전트·샌드박스 VM에 넣지 않는다.

#### 엔드포인트 (공식 문서 확인, 2026-12-27)

| 단계 | 요청 | 비고 |
| --- | --- | --- |
| 토큰 | `POST https://api.tailscale.com/api/v2/oauth/token` | `application/x-www-form-urlencoded` · `client_id` · `client_secret` · `grant_type=client_credentials`. 액세스 토큰은 **1시간 만료** |
| 발급 | `POST https://api.tailscale.com/api/v2/tailnet/-/keys` | `Authorization: Bearer <access_token>` · JSON `capabilities.devices.create.{reusable, ephemeral, preauthorized, tags}` · `expirySeconds` · 선택 `description`(≤50자). `-` = 토큰의 기본 tailnet. OAuth(client)가 만든 키는 **tags 필수**(OAuth client 허용 태그와 일치) |
| 목록 | `GET https://api.tailscale.com/api/v2/tailnet/-/keys` | `{"keys": [{"id": "..."}]}` — **ID만** 반환. 메타데이터는 `GET .../keys/{keyId}` |
| 폐기 | `DELETE https://api.tailscale.com/api/v2/tailnet/-/keys/{keyId}` | 성공 시 200(본문 없음). 폐기는 **새 등록만 막고** 이미 등록된 노드는 해제하지 않는다(노드 해제는 Machines에서 별도) |

- 키 원문(`key`)은 **생성 응답에서 한 번만** 돌려주고, 이후 조회·목록으로는 복구할 수 없다. 잃어버리면 폐기하고 새로 발급한다.
- 키 유효기간은 요청의 `expirySeconds`(또는 발급 UI에서 1~90일)로 정한다. OAuth로 만든 키도 90일을 넘길 수 없다.

#### Nushell 함수 (`sandbox-ctl.nu`에 함께 둔다)

```nu
# 실행 환경: Windows Native Nushell 0.118+ · cwd 무관
# 사전 조건: $env.TS_API_CLIENT_ID / $env.TS_API_CLIENT_SECRET (호스트 환경변수 또는 DPAPI 금고에서 로드)
#            — 값은 print·로그·명령 인자로 절대 내보내지 않는다.
const TS_API = "https://api.tailscale.com/api/v2"

# 1) OAuth client credentials → API access token (액세스 토큰은 1시간 만료)
export def ts-access-token [] {
  http post --content-type application/x-www-form-urlencoded
    $"($TS_API)/oauth/token"
    {
      client_id: $env.TS_API_CLIENT_ID
      client_secret: $env.TS_API_CLIENT_SECRET
      grant_type: "client_credentials"
    }
  | get access_token
}

# 2) Auth Key 발급 — 기본: 일회용 · ephemeral · 사전 승인, expirySeconds 86400
#    반환값은 키 원문이다. 반드시 `let k = (...)`로 받고 화면에 출력하지 않는다.
export def new-ts-authkey [
  tag: string                      # 예: tag:sandbox / tag:agent (OAuth client 허용 태그 안에서)
  --reusable                       # 기본 false = 일회용
  --expiry-seconds: int = 86400    # 1~90일 범위(초)
  --description: string = ""
] {
  let token = (ts-access-token)
  let body = {
    capabilities: {
      devices: {
        create: {
          reusable: $reusable
          ephemeral: true
          preauthorized: true
          tags: [$tag]
        }
      }
    }
    expirySeconds: $expiry_seconds
  }
  let body = if ($description | is-empty) { $body } else { $body | insert description $description }
  http post --content-type application/json
    --headers { Authorization: $"Bearer ($token)" }
    $"($TS_API)/tailnet/-/keys"
    $body
  | get key
}

# 3) 목록 — 서버가 key 원문을 다시 주지 않으므로 메타데이터만 조회한다(무노출)
export def list-ts-authkeys [] {
  let token = (ts-access-token)
  let hdr = { Authorization: $"Bearer ($token)" }
  let ids = (http get --headers $hdr $"($TS_API)/tailnet/-/keys" | get keys | get id)
  $ids | each {|id|
    let k = (http get --headers $hdr $"($TS_API)/tailnet/-/keys/($id)")
    {
      id: $k.id
      description: ($k.description? | default "")
      created: $k.created
      expires: $k.expires
      revoked: ($k.revoked? | default "")
      ephemeral: ($k.capabilities.devices.create.ephemeral? | default false)
      reusable: ($k.capabilities.devices.create.reusable? | default false)
      preauthorized: ($k.capabilities.devices.create.preauthorized? | default false)
      tags: ($k.capabilities.devices.create.tags? | default [])
    }
  }
}

# 4) 폐기 — status 200 이면 성공. 이미 등록된 노드는 해제되지 않는다(공식 문서).
export def revoke-ts-authkey [key_id: string] {
  let token = (ts-access-token)
  let r = (http delete --full
    --headers { Authorization: $"Bearer ($token)" }
    $"($TS_API)/tailnet/-/keys/($key_id)")
  { id: $key_id, status: $r.status }
}

# 5) 교체 — 새 키 발급에 성공한 뒤에만 기존 키를 폐기한다(발급 실패 시 기존 키 유지)
export def rotate-ts-authkey [
  old_id: string
  tag: string
  --reusable
  --expiry-seconds: int = 86400
] {
  let new_key = (
    if $reusable {
      new-ts-authkey $tag --reusable --expiry-seconds $expiry_seconds
    } else {
      new-ts-authkey $tag --expiry-seconds $expiry_seconds
    }
  )
  let r = (revoke-ts-authkey $old_id)
  { old_id: $r.id, revoke_status: $r.status, new_key: $new_key }
}
```

#### 사용 예 (평문 키 무출력)

```nu
# let으로만 받는다 — 반환값을 REPL에 그대로 두면 키가 화면·히스토리에 남는다
let sbx_key   = (new-ts-authkey "tag:sandbox" --expiry-seconds 3600)
let agent_key = (new-ts-authkey "tag:agent" --reusable --expiry-seconds 86400)

# 목록·폐기·교체 — key 원문 필드는 없다
list-ts-authkeys | select id description expires revoked tags ephemeral reusable
revoke-ts-authkey <key-id>
let r = (rotate-ts-authkey <old-key-id> "tag:sandbox")
print $"폐기: ($r.old_id) status=($r.revoke_status)"    # 키 값 없음
# 새 키는 $r.new_key — 다음 sbx-ts-start에 그대로 넘긴다(출력 금지)
```

#### 비밀값 보호 규칙

- **명령 표준(기본):** 키를 명령줄에 리터럴로 넣지 않는다. 로컬 DPAPI 금고(`ops-secret` 등) → 환경변수 주입 → 1회 명령 실행으로 통일하고, 명령은 항상 **`--auth-key="$TS_KEY"`**처럼 환경변수만 참조한다. 환류·마스킹용 텍스트에 키가 등장하지 않는다(파일·히스토리 평문 0).
- `TS_API_CLIENT_SECRET`은 **호스트 PC에만** 둔다(환경변수 또는 DPAPI 금고). 외부 에이전트·샌드박스 VM·공개 저장소에 넘기지 않는다.
- 외부 에이전트에는 **`tag:agent` + `ephemeral` + 짧은 `expirySeconds`**(예: 3600~86400초)로 발급한 Auth Key만 전달한다. 재사용이 꼭 필요할 때만 `--reusable`을 붙인다(공식 문서도 재사용 키는 더 위험하다고 경고한다).
- 키 발급 응답의 `key` 값은 `let`으로 받아 **`sbx exec -e TS_AUTH_KEY` 같은 환경변수로만** 넘긴다. `print`·리다이렉트·로그·명령 인자·셸 히스토리·커밋에 남기지 않는다. `list-ts-authkeys`는 `key` 필드를 반환하지 않는다.
- `rotate-ts-authkey`는 **새 키 발급 성공 뒤에만** 기존 키를 폐기한다. 폐기는 기존 노드 연결을 끊지 않으므로, 노드를 없애려면 Admin Console → Machines에서 따로 삭제한다(공식 문서).
- `ephemeral` 키로 등록한 노드는 오프라인 후 자동 정리된다(공식 문서). 일회성 검증용으로 적합하다.

#### 공식 대안 (1줄 참고)

Go 1.23+ `get-authkey` CLI(공식 문서): `TS_API_CLIENT_ID`·`TS_API_CLIENT_SECRET`을 설정한 뒤

```bash
go run tailscale.com/cmd/get-authkey@latest -tags tag:sandbox -ephemeral -preauth
```

- 공식 기본값: `-reusable=false`, `-ephemeral=false`, `-preauth=true`. 재사용 키는 `-reusable`을 추가한다. 이 플레이북의 기본 스택은 Go가 필요 없는 위의 Nushell 단일 스택이다.

<a id="audit-close"></a>
### 3.5 감사·종료 절차

1. **작업 전** — OAuth client로 일회용·ephemeral Auth Key를 발급한다(`new-ts-authkey` — 값은 `let`으로만 받는다). 호스트 `sshd` 대안이면 전용 Ed25519 키(`sandbox-<날짜>`)를 새로 만들고 공개키만 `authorized_keys`에 `restrict`·`from=`·`command=` 옵션과 함께 등록한다. 키 파일·비밀번호는 채팅에 붙이지 않는다.
2. **작업 중** — 비밀값은 명령줄 인자가 아니라 **파이프·환경변수(`sbx exec -e`, `--auth-key="$TS_KEY"`)로만** 흐르게 한다. DPAPI 금고/`ops-secret`에서 환경변수로 주입해 1회 명령만 실행하고, 명령 기록·세션 로그·히스토리에 값이 남지 않게 한다.
3. **작업 끝** — `revoke-ts-authkey <key-id>`로 키를 폐기한다(목록에서 `list-ts-authkeys`로 ID 확인) → `sbx stop <sandbox-name>`(파일 유지) 또는 `sbx rm <sandbox-name>`(제거). 호스트 `sshd` 대안이면 `authorized_keys`에서 해당 키 줄을 **삭제** → 새 세션이 `Permission denied (publickey)`인지 실측 → 계정 비활성 → ACL 회수 → 로그 보관.
4. **유출 의심** — 키를 즉시 폐기하고 `rotate-ts-authkey`로 교체한다. **폐기는 이미 등록된 노드를 해제하지 않으므로** Machines에서 노드도 삭제한다. 값이 화면·로그에 나갔다면 터미널 버퍼는 `clear` 후 창을 닫고, 다른 비밀값이었다면 폐기·재발급한다.
5. **회수 확인** — `list-ts-authkeys`에 미폐기 키가 남지 않았는지, 남은 세션이 없는지, `authorized_keys`에 다른 키가 없는지 다시 읽는다.

<a id="ops-secret"></a>
### 3.6 비밀값 1차 저장소 — `nu_plugin_ops_secret`(`ops-secret`) · `.osec` (3-OS Rust 플러그인)

호스트 PC의 비밀값을 Nushell 파이프라인 안에서 다루는 표준 도구는 **`nu_plugin_ops_secret`**(명령 접두 `ops-secret`)다. Nushell 0.118용 Rust 플러그인 하나가 OS별 암호화 백엔드를 통합 추상화한다. 정본 코드·빌드 문서는 비공개 [`ooMia/ops-infra`](https://github.com/ooMia/ops-infra) `plugins/nu_plugin_ops_secret/`에 있다.

| OS | 암호화 백엔드 | 마스터키 보관 |
| --- | --- | --- |
| Windows | DPAPI(`CryptProtectData`/`CryptUnprotectData`, current user) | 없음(stateless — 로그온 세션 키) |
| macOS | Keychain generic password + AES-256-GCM | macOS Keychain |
| Linux | Secret Service(D-Bus) + AES-256-GCM | GNOME Keyring / KDE KWallet |

- **버전·백엔드:** Nushell **0.118.x**와 플러그인 프로토콜(`nu-plugin` 0.118.0) minor가 같아야 한다. Windows DPAPI를 쓰려면 **Windows Native Nushell + Windows `.exe`**로 빌드·실행한다(WSL에서 빌드하면 Linux 백엔드가 된다).
- **명령 3개:** `ops-secret encrypt`(stdin `string`/`binary` → `binary`), `ops-secret decrypt`(`--utf8` 선택), `ops-secret backend`(비밀값 0건 진단). `--context`는 같은 키를 다른 용도와 섞지 않는 도메인 분리값이다.
- **평문 무노출·파이프 전용:** 비밀값은 평문 환경변수·명령 인자·터미널 출력에 내보내지 않고 **파이프로만** 흐른다. 금고(`LocalVault`)에서 읽은 값은 한 줄 `(...)` 파이프로 `ops-secret encrypt --context EXAMPLE_KEY | save -f <out>.osec`에 넣고, 복호화도 파이프 안에서 끝내 `bytes length`·비교 `true/false` 같은 판정값만 꺼낸다. 암호문 파일 확장자는 **`.osec`**다.
- **저장 위치:** 사용자 설정 디렉터리 아래 전용 폴더(공개 문서에는 `<vault-dir>`로만)에 두고, 실제 `.osec` 경로·키 이름 목록은 공개 저장소에 쓰지 않는다.
- **Nushell 0.118 함정과 함께 쓴다:** 이 파이프에서 밟는 함정 3개 — REPL 줄 바꿈 `|`([§5.2](#nushell-trap-2)), 보간 문자열 `$"..."` 안의 PowerShell 괄호 `(...)`를 Nushell이 먼저 해석하는 문제([§5.3](#nushell-trap-3) — `NAME=$name ^pwsh ... $env:NAME` 환경변수 주입으로 우회), 에러 메시지에서 값이 새지 않게 `catch {|e| $e.msg }`([§5.5](#nushell-trap-5)).
- **실측 범위:** 2026-12-27 Windows Native에서 `ops-secret backend`=`windows-dpapi`, 문자열 라운드트립 `true`, 기존 DPAPI 금고 키 전부를 `.osec`로 이관·복호화 검증(실패 0)했다. Linux 백엔드는 Secret Service 데몬이 없는 샌드박스에서 env opt-in 경로로 라운드트립을 확인했고, macOS Keychain 실행은 확인 안 함이다.

<a id="host-cache"></a>
### 3.7 호스트 영구 캐시 분리 원칙 (`sbx create` 마운트·`-e` 캐시 env)

VM을 다시 만들어도 다운로드가 반복되지 않게 캐시를 호스트에 두되, **참조 전용(`:ro`)과 쓰기 캐시(`rw`)를 섞지 않는다.** 공식 문법은 `sbx create ... [-e KEY=VALUE] [PATH:TARGET[:ro]]`다([`sbx create`](https://docs.docker.com/reference/cli/sbx/create/)).

| 호스트 폴더 (예시 env) | VM 마운트 | 모드 | 용도 |
| --- | --- | --- | --- |
| Windows 패키지 폴더(`SBX_WIN_PACKAGES`) | `/opt/win-packages` | `:ro` | Windows에서 받아 둔 설치 파일 **참조 전용**. 쓰기 캐시 env(`PIP_CACHE_DIR`·`CARGO_HOME` 등)로 직접 연결하지 않는다 — 패키지 매니저는 읽는 중에도 `.lock`·임시 파일·인덱스 메타데이터를 쓰려 해서 `:ro`에서 실패한다 |
| Linux 영구 캐시(`SBX_LINUX_CACHE`) | `/opt/linux-cache` | `rw` | **압축 아카이브** 전용 캐시(`pip/`·`uv/`·`npm/`·`go/mod/`·`cargo/`·`apt/`) |

- **`create` 시점에 고정하는 캐시 env 5개** (`-e`, Linux 캐시 마운트가 있을 때만): `PIP_CACHE_DIR=/opt/linux-cache/pip` · `UV_CACHE_DIR=/opt/linux-cache/uv` · `NPM_CONFIG_CACHE=/opt/linux-cache/npm` · `GOMODCACHE=/opt/linux-cache/go/mod` · `CARGO_HOME=/opt/linux-cache/cargo`.
- **전개 트리 금지:** `node_modules`·`.venv`·`target/`처럼 파일 수천 개·symlink·실행 권한·하드링크가 섞인 트리는 호스트 마운트 경계에서 깨지기 쉽다 → VM 내부 디스크에 둔다. 호스트 캐시에는 압축 아카이브만 둔다.
- **병렬 샌드박스:** 동시 쓰기 충돌을 막으려면 샌드박스별 하위 폴더(`<host-linux-cache>\<sandbox-name>`)를 캐시 소스로 준다.
- **실패해도 호스트 캐시 삭제 금지:** VM 생성이 실패하면 불완전 VM(`sbx rm`)과 이번에 새로 만든 빈 워크스페이스만 원복하고, 호스트 캐시 폴더는 없을 때 만들어 두기만 한다. 정리(`rm -rf`) 대상이 호스트 캐시 경로나 그 하위와 겹치면 거부한다.
- **마운트 생략:** 해당 env를 빈 문자열로 주면 그 마운트를 생략한다. Linux 캐시는 마운트와 `-e` 5개를 **함께** 생략한다(마운트 없는 경로를 쓰기 캐시로 가리키면 패키지 매니저가 실패한다).
- **성공 기준(VM 안):** `/opt/win-packages`에 쓰기가 거부되고(`:ro`), `/opt/linux-cache`에 임시 파일 쓰기·삭제가 되며, 캐시 env 5개 값이 `create` 시점 값과 같다.
- **실기 상태:** 문법(`-e`·`PATH:TARGET[:ro]`)은 공식 문서와 mock 테스트로 확인했고, 실제 Windows `sbx`에서의 첫 생성 확인이 남아 있다.

<a id="indirect-ssh-backup"></a>
### 3.8 간접 SSH 번들 이관 · Docker named volume `:ro` 백업

샌드박스(VM)는 SSH 자격증명을 갖지 않는다. **개인 SSH 키(`~/.ssh/*`)와 SSH config는 호스트에만 유지하고 샌드박스 공유 폴더로 복사하지 않는다.** VM에 데이터를 넘길 때는 호스트가 SSH를 대신 수행해 검증된 **번들(`.zip` + `.sha256`)**만 공유 폴더 `<sandbox-workspace>\import\`에 떨어뜨린다.

- **간접 SSH 이관 흐름:** 호스트 `gcloud compute ssh`(IAP) → 원격 읽기 전용 `tar` → `gcloud compute scp` → 호스트 `%TEMP%` 스테이징 전개 → 경로·내용 검사 → `zip` → `sha256` → 원자적 이동. 개인키는 읽지도, 복사하지도 않는다.
- **Docker named volume `:ro` 백업:** 클라우드 컨테이너의 실제 누적 데이터는 소스 디렉터리가 아니라 **Docker named volume**에 있다. 소스 디렉터리를 `tar`하지 말고, 볼륨을 임시 컨테이너에 **`:ro`로 마운트**해 `tar`를 만든다.

```bash
# 원격 VM 위 임시 컨테이너 — 네트워크 없음 · named volume은 읽기 전용
# 실행 환경: SSH로 들어간 Linux VM · cwd 무관 · 사전 조건: docker 사용 가능
# 실제 볼륨 이름은 `<named-volume>` 자리에 넣는다
docker run --rm --network none \
  -v <named-volume>:/data:ro \
  alpine:3.20 tar --exclude='.env' --exclude='*.key' --exclude='*.osec' -czf - -C /data . \
  > /tmp/backup.tar.gz
```

- **제외 3겹·검증:** `.env`·시크릿·키 파일(`*.key`·`*.pem`·`*.osec`·`id_ed25519*` 등)은 원격 `tar --exclude`, 추출 경로 검사, 압축 전 내용 스캔 3겹으로 거른다. 받은 아카이브는 `tar -tzf`(목록)와 크기·`sha256`으로 검증한다.
- **정리 순서:** `tar -tzf`와 크기 검증이 통과한 뒤에만 임시 아카이브를 정리한다. **원본 named volume은 어떤 경우에도 삭제하지 않는다**(`:ro` 마운트만 쓴다). 실패하면 이번 실행이 만든 산출물만 지우고 원래 상태로 되돌린다(`success-or-reset-on-failure`).
- **스트리밍 주의:** Windows PowerShell 파이프로 아카이브를 스트리밍(`> backup.tar.gz`)하면 인코딩이 깨질 수 있다 → 원격 임시 파일 생성 → `scp` 1→2단계가 안전하다.
- **BusyBox `find` 호환 (2026-12-27 실측):** `alpine:3.20` 임시 컨테이너에서 `find /src -maxdepth 4 -ls`는 `find: unrecognized: -ls`로 실패한다(**BusyBox v1.38.0**, 2026-12-01 빌드 — GNU `find`의 `-ls`가 없다). `-exec ls -ld {} +`로 바꾼다. 같은 명령에서 `du -sh /src/*`는 정상 동작했다.

```bash
# 실행 환경: SSH로 들어간 Linux VM · cwd 무관 · 사전 조건: docker 사용 가능
# BusyBox alpine의 find에는 -ls가 없으므로 -exec ls -ld {} + 를 쓴다
docker run --rm --network none -v <named-volume>:/src/data:ro alpine:3.20 \
  sh -c 'du -sh /src/* && find /src -maxdepth 4 -exec ls -ld {} +'
```

- **정본·검증 범위:** 간접 SSH `.zip` 번들은 `ooMia/ops-infra` `tools/gcp-zip-transfer/`에 있고 정적·mock 테스트만 통과했다. 실제 GCP 추출·`terraform plan`은 로컬 실기 대기다(확인 안 함).

<a id="preflight-questions"></a>
## 4. 사용자·PC 에이전트 사전 질문 체크리스트

접속 설계를 그리기 전에 **추측하지 말고 먼저 묻는다.** 사용자 또는 PC 쪽 에이전트가 답할 수 있는 형태로 한 번에 묻는다.

| # | 질문 | 답이 결정하는 것 | 답이 없으면 못 하는 것 |
| --- | --- | --- | --- |
| 1 | **전송 경로**: Tailscale tailnet vs Cloudflare Access+Tunnel 중 어느 쪽인가 | 접속 주소·클라이언트 명령·ACL/정책 위치 | 접속 명령을 정할 수 없다 |
| 2 | **격리 계층**: Docker Sandboxes `sbx` microVM vs 호스트 `sshd` (`sbx --version` / `Get-Service sshd`) | microVM 마운트·네트워크 정책 vs OS ACL·`ForceCommand` | 격리 경계를 정할 수 없다 |
| 3 | **허용 디렉터리 1개**: `<sandbox-workspace>`로 무엇을 쓸 수 있는가(실경로는 비공개로만) | 경로 경계·마운트·ACL 대상 | 어디까지 쓸 수 있는지 정할 수 없다 |
| 4 | **SSH 서버·인증**: Tailscale SSH(`tailscaled --ssh`) vs OpenSSH Ed25519 키 전용(비밀번호 OFF·전용 공개키 등록 가능 여부) | `tailscale up --ssh`·ACL `ssh` 규칙 vs `sshd_config`·`authorized_keys` | 인증 없이 붙을 수 없다 |
| 5 | **OAuth client 준비**: Trust credentials에 `auth_keys` 쓰기 + 허용 태그(`tag:sandbox`, `tag:agent`) OAuth client가 있는가 | 키 생명주기 자동화(`new`/`list`/`revoke`/`rotate-ts-authkey`) | 키를 매번 수동 발급해야 한다 |
| 6 | **계정**: `<sandbox-user>`(또는 `sbx` `shell` 킷 기본 `agent`)로 충분한가, 관리자 권한이 필요한가 | 계정 경계·ACL | 메인 계정으로만 접속하게 돼 폭발 반경이 커진다 |
| 7 | **접근 금지선 확인**: 금고(`<vault-dir>`)·브라우저 프로필·다른 프로젝트가 `<sandbox-workspace>` 밖에 있는가 | 금지선·마운트·ACL 설계 | 경계를 확정할 수 없다 |
| 8 | **회수 담당자**: 작업 종료 후 키 폐기(`revoke-ts-authkey`)·microVM 정지(`sbx stop`/`rm`)·키 줄 삭제를 누가 확인하는가 | 종료 절차 | 키가 방치될 수 있다 |

### 질문 예시 (짧게)

```text
- 전송: Tailscale tailnet / Cloudflare Tunnel+Access 중 어느 쪽? (권장: <한 쪽>)
- 격리: Docker Sandboxes `sbx` microVM / 호스트 `sshd` 중 어느 쪽? (`sbx --version` 또는 `Get-Service sshd`)
- 샌드박스 워크스페이스: 실험 전용 빈 폴더 1개를 허용해 주실 수 있나요? (실경로는 비공개로)
- 인증: Tailscale SSH(`--ssh`, nonroot) / OpenSSH Ed25519 키 전용 중 어느 쪽?
- OAuth client: Trust credentials에 `auth_keys` 쓰기 + `tag:sandbox`·`tag:agent` 허용 태그로 만들어 두셨나요?
- 회수: 작업 끝나면 `revoke-ts-authkey`·`sbx stop`을 누가 확인하나요?
```

<a id="nushell-traps"></a>
## 5. 원칙 3 — Nushell 0.118 + Windows Native 실측 함정 6선 + 보강 (2026-12-26~27 검증됨)

> 실측 환경: **Nushell 0.118.0 · Windows Native**. 아래 코드의 `<plugin>`, `<dir>`, `EXAMPLE_KEY`, `ENV_VAR`는 플레이스홀더다.

### 빠른 요약

| # | 증상 | 한 줄 해결 |
| --- | --- | --- |
| 1 | `plugin add ./target/release/<plugin>.exe` → `nu::shell::io::broken_pipe` | `plugin add ($env.PWD \| path join "target" "release" "<plugin>.exe")` |
| 2 | REPL에서 줄 바꿈 뒤의 `\|`가 앞 줄과 이어지지 않음(비밀값 stdout 노출 사고 위험) | 항상 **한 줄 `(...)`** 또는 **`.nu` 스크립트 파일** |
| 3 | `$"..."` 안에 PowerShell 괄호 `(...)`를 직접 보간하면 외부 명령 실패, 작은따옴표·보간이 겹치면 파서 오류 | `EXAMPLE_NAME=$name ^pwsh -Command '... $env:EXAMPLE_NAME ...'` 또는 `with-env { _CUR: $cur } { ^pwsh -Command '... $env._CUR ...' }`([§5.3](#nushell-trap-3)) |
| 4 | 문자열 경로가 `ls`에서 glob으로 확장되지 않음 | `ls (($dir \| path join "*.ext") \| into glob)` |
| 5 | `try { ... } catch { false }`가 원인을 삼킴 | `catch {\|e\| $e.msg }` + 비밀값이 에러 메시지에 없게 설계 |
| 6 | `where { not $it.ok }` → `nu::shell::variable_not_found` | `where { not $in.ok }` 또는 `where ok == false` |
| 7 | `du` 결과에 `files`·`directories` 컬럼을 가정 → `column_not_found` | 0.118.0 `du` 컬럼은 `path`·`apparent`·`physical` 3개뿐 — `nu -c`로 먼저 확인([§5.7](#nushell-trap-7)) |
| 8 | PowerShell 인라인 `^pwsh -Command "..."`로 템플릿 치환 → `nu::parser::error` | `open --raw` + `str replace -a` + 슬래시 경로 + `save -f`, 읽기 전용 대조는 `^robocopy ... /L`([§5.8](#windows-native-fs-snippets)) |

<a id="nushell-trap-1"></a>
### 5.1 `plugin add ./target/release/<plugin>.exe` → `broken_pipe`

- **증상**: `Error: nu::shell::io::broken_pipe` / `PluginWrite could not flush` / `Broken pipe`.
- **원인**: Windows Native Nushell 0.118.0에서 `/` 상대 경로(`./...`)로 플러그인을 등록하면 핸드셰이크가 끊긴다. 같은 바이너리가 `--stdio`로는 정상 핸드셰이크(`nu-plugin` `0.118.0`)를 보였다 — 플러그인·프로토콜 버전 문제가 아니라 **경로 형태** 문제였다.
- **해결**: 절대 경로로 바꾼다.

```nu
# 실패
plugin add ./target/release/<plugin>.exe

# 성공 — cwd 기준 절대 경로(Windows 백슬래시 포함)
plugin add ($env.PWD | path join "target" "release" "<plugin>.exe")
```

- **확인**: 무에러로 프롬프트 복귀 → `plugin use <plugin-name>` → `plugin list`에 등록. `--stdio` 핸드셰이크로 프로토콜 버전(`nu-plugin` ↔ Nushell)이 같은지도 확인한다.
- **주의**: 절대 경로로도 `broken_pipe`면 `nu --version`과 플러그인을 만든 `nu-plugin` 크레이트 버전을 먼저 비교한다(플러그인 프로토콜은 Nushell 버전과 같아야 한다).

<a id="nushell-trap-2"></a>
### 5.2 REPL에서 줄 바꿈 뒤의 `|`는 앞 줄과 이어지지 않음 (비밀값 노출 위험)

- **증상 A (실제 사고)**: `^pwsh ...` 다음 줄에 `| ops-secret encrypt ...`를 쓰자, 첫 줄이 파이프 없이 **단독 실행**되어 비밀값이 표준 출력에 그대로 출력됐다.
- **증상 B**: 블록 안에서 줄을 바꿔 `| ...`를 쓰면 `... [false]` · `[External command failed]`가 전부 실패했다.
- **원인**: Nushell REPL은 입력 줄마다 따로 파싱한다. `|`를 줄 첫머리에 두면 새 파이프라인이 된다. 같은 이유로 `try { ... }` **다음 줄**의 `catch`·`finally`도 별도 명령이 된다 — `catch`·`finally`는 `}`와 **같은 줄**에 있어야 한다.
- **해결**: 비밀값이 흐르는 파이프는 **절대 줄을 나누지 않는다.** 한 줄 `(...)` 또는 `.nu` 스크립트 파일로 실행한다.

```nu
# 금지 — 줄을 나누면 첫 줄이 단독 실행되어 값이 stdout으로 나간다
EXAMPLE_NAME="<secret-name>" ^pwsh -NoProfile -NonInteractive -Command '[Console]::Out.Write((Get-Secret -Name $env:EXAMPLE_NAME -AsPlainText))'
  | ops-secret encrypt --context EXAMPLE_KEY

# 성공 — 한 줄 (...)
(EXAMPLE_NAME="<secret-name>" ^pwsh -NoProfile -NonInteractive -Command '[Console]::Out.Write((Get-Secret -Name $env:EXAMPLE_NAME -AsPlainText))' | ops-secret encrypt --context EXAMPLE_KEY | save -f <out-file>)
```

- **확인**: 성공 기준 — 명령이 무에러로 끝나고 `<out-file>`이 생기며, 화면에 비밀값이 0바이트도 나오지 않는다.
- **사고가 났다면**: 터미널에서 `clear` → 창 닫기 → 해당 비밀값 **폐기·재발급**.

<a id="nushell-trap-3"></a>
### 5.3 `$"..."` 안에 PowerShell 괄호 `(...)`를 직접 보간하면 외부 명령 실패

- **증상**: `^pwsh ... -Command $"... (Get-Secret -Name '($name)' -AsPlainText) ..."` → `[External command failed]` (이름마다 전부 실패).
- **원인**: Nushell 보간 문자열 `$"..."`은 `(...)`를 **Nushell 식으로 평가**한다. PowerShell 명령의 괄호가 Nushell 파서에 걸리고, 이름에 `/`·`-` 같은 문자가 있으면 더 어긋난다.
- **해결**: 보간을 완전히 제거하고, 값은 **환경변수로 넘겨 PowerShell 쪽에서 `$env:...`로 읽는다.**

```nu
# 실패 — $"..." 안의 (...)는 Nushell이 해석한다
^pwsh -NoProfile -NonInteractive -Command $"[Console]::Out.Write((Get-Secret -Name '($name)' -AsPlainText))"

# 성공 — 값은 환경변수로, PowerShell 명령은 작은따옴표 리터럴로
EXAMPLE_NAME=$name ^pwsh -NoProfile -NonInteractive -Command '[Console]::Out.Write((Get-Secret -Name $env:EXAMPLE_NAME -AsPlainText))'
```

- **확인**: 성공 기준 — 파이프라인 전체가 `OK`(또는 `true`)로 끝나고 비밀값은 화면에 없다. 실패하면 값이 아닌 **에러 문구만** 받는다([§5.5](#nushell-trap-5)).

- **증상 B (2027-01-01, Windows Native Nushell 0.118.0):** `$"..."` 안에 PowerShell 작은따옴표 `'...'`와 보간 `($cur);($bin_dir)`가 섞이면 `[External command failed]`가 아니라 실행 전 **파서 단계**에서 멈춘다 — `Error: nu::parser::extra_token_after_closing_delimiter × Invalid characters after closing delimiter`. `if` 블록 안에서 PATH를 바꾸려던 명령이었다.

```nu
# 실패 — $"..." 안의 PowerShell 괄호·작은따옴표·세미콜론이 Nushell 파서와 충돌한다 (실행 전 파서 오류)
if not ($cur | str contains $bin_dir) { ^pwsh -NoProfile -Command $"([Environment]::SetEnvironmentVariable('Path', '($cur);($bin_dir)', 'User'))" }

# 성공 — 값은 with-env로 넘기고, -Command는 작은따옴표 리터럴로 둔다
if not ($cur | str contains $bin_dir) { with-env { _CUR: $cur, _BIN: $bin_dir } { ^pwsh -NoProfile -Command '[Environment]::SetEnvironmentVariable("Path", ($env._CUR + ";" + $env._BIN), "User")' } }
```

- **확인 (2027-01-01, Linux x64 Nushell 0.118.0):** 실패 스니펫은 `--ide-check 100`에서 `Invalid characters after closing delimiter`·`Unclosed delimiter` 진단이 나왔고, 고친 스니펫은 오류 진단 0건으로 파싱돼 `pwsh` 실행 지점까지 갔다. `with-env`의 `_CUR`·`_BIN`이 자식 프로세스 환경변수로 전달되는 것도 확인했다. Windows Native에서의 원 보고 오류는 `nu::parser::extra_token_after_closing_delimiter`, `pwsh` 실행 성공은 이 샌드박스에 `pwsh`가 없어 **확인 안 함**.

<a id="nushell-trap-4"></a>
### 5.4 문자열 경로는 `ls`에서 glob으로 확장되지 않음 → `into glob`

- **증상**: `ls ($dir | path join "*.osec")` → `Error: nu::shell::error × No matches found for '<dir>\*.osec'`.
- **원인**: `ls`는 문자열을 경로로 보고 glob으로 확장하지 않는다. 도움말 그대로다: *"Strings are not expanded as glob patterns. If you meant a glob, use `into glob` or backticks"*.
- **해결**:

```nu
# 실패
ls ($dir | path join "*.osec")

# 성공 1 — into glob
ls (($dir | path join "*.osec") | into glob)

# 성공 2 — 백틱 glob
ls `...\*.osec`
```

- **확인**: 성공 기준 — 파일 표(`name`·`type`·`size`·`modified`)가 출력된다.

<a id="nushell-trap-5"></a>
### 5.5 `try { ... } catch { false }`로 에러를 삼키면 원인 추적 불가

- **증상**: 34건 전부 `[false]` — 실제 원인은 [§5.2](#nushell-trap-2)의 줄 바꿈 `|`였는데 `false`만 보여서 알 수 없었다.
- **원인**: `catch { false }`는 에러 레코드를 버린다.
- **해결**: `catch {|e| $e.msg }`(또는 `$e.details.code`·`$e.rendered`)로 **메시지만** 받는다. 비밀값을 다루는 호출이라도 **에러 메시지 자체에 비밀값이 없도록** 설계한다: 비밀값은 파이프 본문으로만 흐르게 하고, 명령 인자·환경변수 **이름**·`print`에 값이 등장하지 않게 한다.

```nu
# 나쁨 — 원인 소실
try { <파이프라인>; true } catch { false }

# 좋음 — 성공은 "OK", 실패는 에러 문구 한 줄(비밀값 0바이트)
try { <파이프라인>; "OK" } catch {|e| $e.msg }
```

- **확인**: 성공 기준 — 성공 시 `OK`, 실패 시 `External command failed`·`nu::shell::...` 같은 문구 한 줄. 문구 안에 비밀값이 없어야 한다.
- **참고**: Nushell 0.118부터 `try`를 `catch` 없이 쓴 경우의 `$env.LAST_EXIT_CODE` 동작이 달라졌다(공식 `try`/`catch` 문서). 성공·실패 판정은 종료 코드 의존 대신 `try`의 반환값으로 명시한다.

<a id="nushell-trap-6"></a>
### 5.6 `where { not $it.ok }` → `variable_not_found`

- **증상**: 레코드 목록에서 실패 행만 세려고 `$checks | where { not $it.ok } | length`를 쓰자 `Error: nu::shell::variable_not_found` — `× Variable not found`.
- **원인**: 이 환경(Nushell 0.118.0 · Windows Native)의 `where { ... }` 클로저에서 `$it`가 정의되지 않았다. 같은 줄의 `where ok`(열 이름 조건)는 정상 동작했다.
- **해결**: 클로저 입력은 `$in`으로 받거나, 열 이름 조건으로 쓴다.

```nu
# 실패 — $it 없음 (variable_not_found)
$checks | where { not $it.ok } | length

# 성공 1 — $in
$checks | where { not $in.ok } | length

# 성공 2 — 열 이름 조건 (클로저 불필요)
$checks | where ok == false | length
```

- **확인**: 성공 기준 — 에러 없이 실패 건수 숫자가 출력된다(`총 34개 / 성공 34개 / 실패 0개` 형식).
- **참고**: `where`에 식을 바로 넘기는 형태(`where ($it | ...)`)나 다른 Nushell 버전에서 `$it`가 되는지는 확인하지 않았다. 이 환경 기준으로는 `$in`/열 이름 비교만 쓴다.

<a id="nushell-trap-7"></a>
### 5.7 `du` 컬럼은 `path`·`apparent`·`physical` 3개뿐 + 스니펫 사전 검증 (`--ide-check` / `-c`)

- **증상 (2026-12-27 실측):** `du '<dir>' | first | select apparent files directories` → `Error: nu::shell::column_not_found` / `× Cannot find column 'files'`.
- **원인:** Nushell **0.118.0**의 `du`는 `path`·`apparent`·`physical` 3열만 돌려준다(Windows Native 2026-12-27, Linux x64 0.118.0에서도 같은 3열). 파일 수·디렉터리 수 컬럼은 없다.
- **해결:** 있는 컬럼만 골라 쓴다. `apparent`는 논리 크기, `physical`은 디스크 할당 크기다. 표시 문자열(`99.4 MB`)은 반올림될 수 있으니 바이트 비교는 `into int`로 한다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd 무관
# du 0.118.0의 컬럼은 path · apparent · physical 3개뿐이다
du '<dir>' | first | select apparent physical
du '<dir>' | first | get apparent | into int
```

- **사전 검증 규칙:** Nushell 스니펫을 안내하기 전에 로컬 `nu`로 먼저 거른다. `nu --no-config-file --ide-check 100 <file.nu>`는 **파서 진단**을 JSON 줄로 출력하고, `nu -c '<한 줄>'`은 **실행 오류**(없는 컬럼·타입 불일치 등)를 잡는다. 실측(Linux x64 0.118.0, 2027-01-01 재확인): `--ide-check`의 인자는 출력할 진단 수 상한이라 `0`을 주면 오류가 있어도 진단을 한 건도 내지 않고, 진단이 있어도 종료 코드는 0이다 — `1` 이상을 주고 출력에 `"severity":"Error"`가 있는지로 판정한다. `du ... | select apparent files` 같은 없는 컬럼은 `--ide-check`에서 잡히지 않고(힌트·종류 정보만 출력), `nu -c`는 `column_not_found`로 멈춘다. PowerShell 보간·작은따옴표가 섞인 스니펫은 `--ide-check` 단계에서 `Invalid characters after closing delimiter` 같은 오류로 걸러진다([§5.3](#nushell-trap-3) 증상 B).

<a id="windows-native-fs-snippets"></a>
### 5.8 Windows Native 파일·문자열 스니펫 — `open --raw` + `str replace -a` · `robocopy /L`

2026-12-27 Windows Native Nushell 0.118.0에서 실제로 실행해 확인한 패턴이다.

- **템플릿 치환:** PowerShell 인라인(`^pwsh -NoProfile -Command "..."`)으로 템플릿을 치환하자 Nushell 파서가 `nu::parser::error × Invalid literal`로 거부했다. `open --raw`로 템플릿을 읽고 `str replace -a`로 모든 플레이스홀더를 바꿔 `save -f`로 저장하면 성공한다. 경로는 슬래시(`<host-drive>:/...`)를 쓴다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 설정 폴더
# 비밀값은 .env에서 읽어 변수에만 두고 화면에 출력하지 않는다
let val = (open --raw .env | lines | where { $in =~ '^EXAMPLE_SECRET=' } | first | str replace -r '^EXAMPLE_SECRET=' '' | str trim)
open --raw '<template-file>' | str replace -a '__EXAMPLE_SECRET__' $val | save -f '<out-file>'
```

- **읽기 전용 파일·바이트 대조:** `robocopy /L`은 복사하지 않고 차이만 비교한다(`Copied 0`, 파일 변경 0). Windows 11에서 두 폴더를 비교한 실측 요약은 `Dirs 41 · Files 713 · Bytes 94.59 m`가 모두 `Skipped`로 집계되고 `Copied 0 · Mismatch 0 · FAILED 0 · Extras 0`이었다. 성공 기준은 요약 표의 `Copied`·`Mismatch`·`FAILED`·`Extras`가 모두 `0`이고 `Total`의 `Dirs`·`Files`·`Bytes`가 양쪽 같은 것이다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · 사전 조건: 두 폴더가 로컬 NTFS에 존재
# /L은 읽기 전용 비교 — 복사·변경 0
^robocopy '<src-dir>' '<dst-dir>' /E /L /NP /NFL /NDL
```

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 무엇 | 공개 `ooMia/TIL` | 비공개 저장소·로컬 PC |
| --- | :---: | :---: |
| 절차·템플릿·에러 코드·플레이스홀더 | ✅ | ✅ |
| 개인 PC 실경로(`<drive>:\...`, `<sandbox-workspace>` 실경로, 사용자 홈 경로) | ❌ `<sandbox-workspace>`·`<host-drive>` | ✅ |
| 실제 tailnet 도메인·Tailscale IP·샌드박스 노드 이름 | ❌ `<sandbox-host>`·`<agent-host>` | ✅ |
| 실제 OAuth client ID/secret·Auth Key 값(`tskey-auth-…`) | ❌ `<client_id>`·`<client_secret>`·`<tskey-auth-key>` | ❌ 상주 금지(호스트 환경변수·DPAPI 금고에서 프로세스 환경변수로만) |
| 실제 비밀키 **이름 목록**·금고 이름·암호문 경로 | ❌ `EXAMPLE_KEY`·`<vault-dir>` | ✅ |
| 실제 프로젝트 ID·계정·호스트·IP·도메인·이메일 | ❌ `<sandbox-user>`·`<tunnel-host>` | ✅ 필요한 것만 |
| 세션 로그·명령 기록 | ❌ | ✅ 비밀값 마스킹 후 |

- 공개 저장소는 검색·포크·캐시로 남는다. 커밋에서 지워도 히스토리에 남는다.
- 플레이북 예시는 항상 `<sandbox-workspace>`, `<sandbox-name>`, `<sandbox-user>`, `<sandbox-host>`, `<tunnel-host>`, `<plugin>`, `<client_id>`, `<client_secret>`, `EXAMPLE_KEY`, `ENV_VAR` 같은 추상 이름만 쓴다.

<a id="quick-start"></a>
## 7. 빠른 시작 (호출 형태)

### A. 먼저 묻는다 (Information-First)

- 질문 템플릿은 [§2](#information-first), 사전 질문은 [§4](#preflight-questions).

### B. `sbx-bootstrap` — microVM 기동부터 경계 검증까지 한 흐름

- **실행 환경**: Windows Native Nushell(`nu`) · **cwd**: `sandbox-ctl.nu`가 있는 폴더 · **사전 조건**: `sbx login` 완료, Tailscale ACL([§3.1](#sbx-microvm)) 적용, `$env.TS_API_CLIENT_ID`/`$env.TS_API_CLIENT_SECRET` 준비([§3.4](#tailscale-authkey)).
- 아래 `sbx-*` 함수와 [§3.4](#tailscale-authkey)의 `ts-access-token`·`new-ts-authkey`·`list-ts-authkeys`·`revoke-ts-authkey`·`rotate-ts-authkey`를 **같은 `sandbox-ctl.nu` 파일**에 둔다.

```nu
# sandbox-ctl.nu — sbx microVM + Tailscale SSH (호스트: Windows Native Nushell 0.118+)
const SBX_NAME = "sandbox"                       # 예시 이름 — 실제 이름으로 바꾼다
const SBX_HOST = "sbx-sandbox"                   # Tailscale 노드 호스트명
const SBX_TAG  = "tag:sandbox"

def sbx-cfg [] {
  {
    name: ($env.SBX_NAME? | default $SBX_NAME)
    hostname: ($env.SBX_HOST? | default $SBX_HOST)
    workspace: ($env.SBX_WORKSPACE? | default "<sandbox-workspace>")
    tag: ($env.SBX_TS_TAG? | default $SBX_TAG)
  }
}

# 1) microVM 생성/확인 — 워크스페이스 1개만 마운트
export def sbx-up [] {
  let c = (sbx-cfg)
  if not ($c.workspace | path exists) { mkdir $c.workspace }
  let exists = (try { ((^sbx ls) | str contains $c.name) } catch { false })
  if not $exists { ^sbx create --name $c.name shell $c.workspace }
  ^sbx inspect $c.name
}

# 2) Tailscale 전용 네트워크 5규칙 (sandbox-scoped)
export def sbx-policy-ts [] {
  let c = (sbx-cfg)
  ^sbx policy allow network "*.tailscale.com" --protocol tcp --sandbox $c.name
  ^sbx policy allow network "*.tailscale.io"  --protocol tcp --sandbox $c.name
  ^sbx policy allow network "tailscale.com"   --protocol tcp,udp --sandbox $c.name
  ^sbx policy allow network "*.tailscale.com" --protocol udp --sandbox $c.name
  ^sbx policy allow network "*.tailscale.io"  --protocol udp --sandbox $c.name
  ^sbx policy ls $c.name
}

# 3) VM 안에 Tailscale 설치 (Debian 13 실측 명령 — 이미 있으면 건너뜀)
#    apt 캐시는 VM 워크스페이스($PWD/.cache/apt) 안에만 쌓인다.
export def sbx-ts-install [] {
  let c = (sbx-cfg)
  let install = 'set -e; if ! command -v tailscale >/dev/null 2>&1; then mkdir -p ./.cache/apt/partial; sudo apt-get update -o Dir::Etc::sourcelist="sources.list.d/tailscale.list" -o Dir::Etc::sourceparts="-" -o APT::Get::List-Cleanup="0"; sudo apt-get install -y -o Dir::Cache::archives="$PWD/.cache/apt" tailscale tailscale-archive-keyring; fi; tailscale version'
  ^sbx exec $c.name bash -lc $install
}

# 4) VM 안 userspace tailscaled + Tailscale SSH 기동
#    키는 `sbx exec -e` 환경변수로만 넘긴다 — 명령줄·로그·화면에 값이 남지 않는다.
export def sbx-ts-start [key: string] {
  let c = (sbx-cfg)
  let start = 'mkdir -p /var/lib/tailscale /var/run/tailscale; if ! pgrep -x tailscaled >/dev/null 2>&1; then sudo nohup tailscaled --tun=userspace-networking --state=/var/lib/tailscale/tailscaled.state --socket=/var/run/tailscale/tailscaled.sock >/tmp/tailscaled.log 2>&1 </dev/null & sleep 2; fi'
  ^sbx exec $c.name bash -lc $start
  let up = 'sudo tailscale --socket=/var/run/tailscale/tailscaled.sock up --auth-key="$TS_AUTH_KEY" --hostname="$TS_HOSTNAME" --ssh --advertise-tags="$TS_ADVERTISE_TAG" --timeout=30s'
  TS_AUTH_KEY=$key TS_HOSTNAME=$c.hostname TS_ADVERTISE_TAG=$c.tag ^sbx exec -e TS_AUTH_KEY -e TS_HOSTNAME -e TS_ADVERTISE_TAG $c.name bash -lc $up
}

export def sbx-status [] {
  let c = (sbx-cfg)
  ^sbx ls
  ^sbx inspect $c.name
  ^sbx exec $c.name bash -lc 'sudo tailscale --socket=/var/run/tailscale/tailscaled.sock status 2>&1 || true'
}

export def sbx-verify [] {
  let c = (sbx-cfg)
  ^sbx policy ls $c.name
  let check = 'echo "=== ID ==="; id; echo "=== HOST DRIVES ==="; ls /mnt/<host-drive> 2>&1 || true; echo "=== VAULT ==="; ls "$HOME/<vault-dir>" 2>&1 || true; echo "=== OUTBOUND ==="; curl -sS --max-time 4 https://example.com -o /dev/null -w "HTTP=%{http_code}\n" 2>&1 || echo "OUTBOUND_BLOCKED"'
  ^sbx exec $c.name bash -lc $check
}

# 5) up → policy-ts → ts-install → key 발급 → ts-start → status → verify
export def sbx-bootstrap [] {
  let c = (sbx-cfg)
  sbx-up
  sbx-policy-ts
  sbx-ts-install
  let key = (new-ts-authkey $c.tag --expiry-seconds 3600)   # 일회용·ephemeral·preauth, 1시간
  sbx-ts-start $key
  sbx-status
  sbx-verify
}
```

호출은 한 줄이다:

```nu
use ./sandbox-ctl.nu *
sbx-bootstrap
```

- **성공 기준**:
  - `sbx-up` → `sbx inspect`에 `Ports: none published` · `Secrets: none` · `MCP servers: none` · `Sessions: 1` · `Configured host mounts` 1개.
  - `sbx-policy-ts` → `sbx policy ls`에 Tailscale 5규칙 + `fallback: deny … default-deny-all`.
  - `sbx-ts-install` → `tailscale version`이 출력(이미 있으면 설치를 건너뜀).
  - `sbx-status` → VM 안 `tailscale status`에 `<sandbox-host>`가 노드로 보임(`tag:sandbox`).
  - `sbx-verify` → 호스트 드라이브·`<vault-dir>` `No such file or directory`, `example.com` `HTTP=000`(`OUTBOUND_BLOCKED`).

### C. 에이전트 측 접속·경계 검증 (userspace `tailscaled` + SOCKS5)

에이전트 환경에 `/dev/net/tun`이 없을 때의 실측 경로다. **실행 환경**: Linux 컨테이너 셸(bash) · cwd 무관.

```bash
# 에이전트 측 userspace tailscaled + SOCKS5 (127.0.0.1:1055)
tailscaled --tun=userspace-networking \
  --state=<state-path> --socket=<socket-path> \
  --socks5-server=127.0.0.1:1055 &
# 키는 리터럴이 아니라 환경변수로만 — TS_KEY는 금고/DPAPI에서 주입되어 환경에만 존재한다
tailscale --socket=<socket-path> up \
  --auth-key="$TS_KEY" --hostname="<agent-host>"
tailscale --socket=<socket-path> status
```

```python
# ACL 포트 경계 확인 — 표준 라이브러리만 사용. 0 = 연결됨(허용), 1 = 차단
import socket, struct

def socks5_connect(host, port):
    s = socket.create_connection(("127.0.0.1", 1055), timeout=10)
    s.sendall(b"\x05\x01\x00")
    assert s.recv(2) == b"\x05\x00"
    hb = host.encode()
    s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + struct.pack("!H", port))
    rep = s.recv(10)[1]
    return s, rep

for port in (22, 443):
    s, rep = socks5_connect("<sandbox-host>", port)
    banner = s.recv(128) if rep == 0 else b""
    print(port, "socks_rep=", rep, "banner=", banner)
# 실측 기대: 22 → rep 0 · banner b'SSH-2.0-Tailscale\r\n' / 443 → rep 1
```

```python
# 시스템 ssh 바이너리가 없을 때 — paramiko auth_none (키 파일 없이 tailnet 신원으로 인증)
import paramiko
sock, rep = socks5_connect("<sandbox-host>", 22)
assert rep == 0
t = paramiko.Transport(sock)
t.connect(username="<sandbox-user>")
t.auth_none("<sandbox-user>")
print("AUTH OK:", t.is_authenticated())
ch = t.open_session()
ch.exec_command("uname -a && id && pwd")
print(ch.makefile("r", -1).read())
# 실측 기대: AUTH OK: True · uid=1000(<sandbox-user>) · exit 0
```

- **성공 기준**: `tcp:22` 허용(`SSH-2.0-Tailscale`) · `tcp:443` 차단 · Tailscale SSH 로그인 성공 · VM 안에서 호스트 드라이브·`<vault-dir>` 없음 · `example.com` 차단.

### D. 대안 — 호스트 `sshd` 경로 빠른 시작

- **클라이언트 키 만들기** (키 파일·비밀번호는 채팅에 붙이지 않는다):

```bash
ssh-keygen -t ed25519 -a 100 -f <key-path> -C "sandbox-<date>"
```

- **공개키 등록** — `authorized_keys`에 `restrict`·옵션과 함께 한 줄로:

```text
restrict,command="<sandbox-shell-wrapper>" ssh-ed25519 AAAA...<sandbox-key>
```

- **서버 설정 확인** — 비밀번호 인증이 꺼져 있는지:

```bash
sshd -T | grep -Ei '^(passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication|allowusers|forcecommand) '
```

- **접속**:

```bash
# Tailscale 경로
ssh -i <key-path> <sandbox-user>@<sandbox-host>

# Cloudflare Access + Tunnel 경로 (~/.ssh/config에 ProxyCommand)
# Host <tunnel-host>
#   ProxyCommand cloudflared access ssh --hostname %h
ssh -i <key-path> <sandbox-user>@<tunnel-host>
```

- **성공 기준**: `<sandbox-dir>`로 시작하고, `whoami`가 `<sandbox-user>`, `<sandbox-dir>` 밖 접근이 거부된다.

### E. 실험 환경 확인 (한 줄) — Nushell 0.118 자체 점검

```nu
# Windows Native Nushell 0.118.0 예시 — 모두 한 줄로 실행한다
nu --version
plugin add ($env.PWD | path join "target" "release" "<plugin>.exe")
ls (($dir | path join "*.osec") | into glob)
try { ("roundtrip-check" | ops-secret encrypt --context EXAMPLE_KEY | ops-secret decrypt --context EXAMPLE_KEY --utf8) == "roundtrip-check" } catch {|e| $e.msg }
```

- **성공 기준**: `0.118.x` · 무에러 등록 · 파일 표 · `true`.

### F. 종료·회수

1. `list-ts-authkeys`로 키 ID를 확인하고 `revoke-ts-authkey <key-id>`로 폐기.
2. `sbx stop <sandbox-name>`(파일 유지) 또는 `sbx rm <sandbox-name>`(제거). 호스트 `sshd` 대안이면 `authorized_keys`에서 `<sandbox-key>` 줄 삭제.
3. 새 세션 거부 확인: `ssh -i <key-path> <sandbox-user>@<sandbox-host>` → **`Permission denied (publickey)`** (SSH 경로), 노드 상태는 `tailscale status`/Admin Console Machines에서 확인.
4. 계정 비활성·ACL 회수·로그 보관.

<a id="sources"></a>
## 8. 공식 근거 (2026-12-26~27 확인)

| 사실 | 공식 출처 | 확인한 것 |
| --- | --- | --- |
| `into glob` | [Nushell `into glob`](https://www.nushell.sh/commands/docs/into_glob.html) | 문자열을 glob으로 변환한다 |
| 보간 문자열과 `(...)` | [Nushell Working with Strings](https://www.nushell.sh/book/working_with_strings.html) | `$"..."`은 `(...)`를 Nushell 식으로 평가하므로 리터럴 `()`는 이스케이프가 필요하다 |
| `try`/`catch` 문법과 에러 레코드 | [Nushell `try`/`catch`](https://www.nushell.sh/lang-guide/chapters/flow_control/try-catch.html) · [`try` 명령](https://www.nushell.sh/commands/docs/try.html) | `catch`·`finally`는 `}`와 같은 줄에 있어야 한다. 에러 레코드에 `msg`·`details.code`·`exit_code`가 있다 |
| 플러그인 프로토콜 버전 | [Nushell Plugins](https://www.nushell.sh/book/plugins.html) | 플러그인은 Nushell의 `nu-plugin` 프로토콜 버전과 같아야 한다. `plugin add`는 절대 경로를 허용한다 |
| `http` 명령(폼 인코딩·헤더·`--full`) | [Nushell HTTP cookbook](https://www.nushell.sh/cookbook/http.html) · [`http post`](https://www.nushell.sh/commands/docs/http_post.html) · [`http get`](https://www.nushell.sh/commands/docs/http_get.html) · [`http delete`](https://www.nushell.sh/commands/docs/http_delete.html) | `application/x-www-form-urlencoded` + 레코드 = URL 인코딩 폼, `application/json` + 레코드 = JSON. `--headers {Authorization: "Bearer ..."}`, `--full`은 `status`·`body`·`headers` 레코드 |
| Nushell 0.118 변경점 | [Nushell 0.118.0 릴리스 노트](https://www.nushell.sh/blog/2026-12-19-nushell_v0_118_0.html) | `$in` 스트리밍, `http --content-type` MIME 완성, `http delete` list stream 오류 등 |
| OpenSSH 서버 옵션 | [sshd_config(5)](https://man.openbsd.org/sshd_config) | `AllowUsers`, `PasswordAuthentication`, `PubkeyAuthentication`, `AuthenticationMethods`, `ForceCommand`, `ChrootDirectory`, `AllowTcpForwarding` |
| Windows OpenSSH 설정 위치 | [OpenSSH Server configuration for Windows](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_server_configuration) | 기본 설정 파일은 `%ProgramData%\ssh\sshd_config` |
| Windows ACL | [icacls](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls) | 파일·디렉터리 DACL을 표시·수정한다 |
| Tailscale SSH | [Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh) | tailnet에서만 22를 점유하고 WireGuard로 암호화한다. 서버 구성 요소는 Linux와 macOS open-source만 지원한다. 세션 기록을 지원한다 |
| Tailscale OAuth clients | [OAuth clients](https://tailscale.com/docs/features/oauth-clients) | OAuth client 생성(Trust credentials), `auth_keys` scope + 허용 태그 필수, 토큰 엔드포인트 `https://api.tailscale.com/api/v2/oauth/token`(액세스 토큰 1시간 만료), `get-authkey`(Go 1.23+, `-reusable=false`·`-ephemeral=false`·`-preauth=true` 기본) |
| Tailscale Trust credentials·scopes | [Trust credentials](https://tailscale.com/docs/reference/trust-credentials) | `auth_keys`(쓰기, 읽기 포함) scope는 `POST/GET/DELETE /api/v2/tailnet/{tailnet}/keys`를 허용한다 |
| Tailscale API — tailnet keys | [Tailscale API](https://tailscale.com/docs/reference/tailscale-api) | `GET /api/v2/tailnet/-/keys`(ID만), `POST .../keys`(`capabilities.devices.create`·`expirySeconds`, `key`는 응답에서 한 번만), `GET/DELETE .../keys/{keyId}`(삭제 200) |
| Tailscale Auth keys | [Auth keys](https://tailscale.com/docs/features/access-control/auth-keys) | 키 만료 1~90일, 일회용/재사용, ephemeral·pre-approved·tags, **폐기는 이미 등록된 노드를 해제하지 않음**("Revoking a key does not deauthorize nodes using the key") |
| Cloudflare Tunnel | [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/) | `cloudflared`가 아웃바운드 전용 연결을 맺는다(인바운드 포트 불필요) |
| Cloudflare SSH 접속 | [SSH with Access for Infrastructure](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/use-cases/ssh/ssh-infrastructure-access/) · [client-side cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/use-cases/ssh/ssh-cloudflared-authentication/) | 단기 인증서·SSH 사용자/동작 제한·명령 로깅. `ProxyCommand cloudflared access ssh --hostname %h` |
| Windows DPAPI | [CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) | 일반적으로 같은 로그온 자격 증명·같은 컴퓨터에서만 복호화한다. `CRYPTPROTECT_LOCAL_MACHINE`은 컴퓨터 범위 |
| Docker Sandboxes | [Docker Sandboxes](https://docs.docker.com/sandboxes/) · [Install Docker Sandboxes](https://docs.docker.com/sandboxes-cli/install/) | 로컬 샌드박스는 경량 microVM. Windows 11·Windows Hypervisor Platform 필요, `winget install -h Docker.sbx`, `sbx login` |
| Docker Sandboxes CLI 사용 | [Usage](https://docs.docker.com/sandboxes-cli/usage/) | `sbx create --name <name> shell <workspace>`(경로 1개 마운트, 생략 시 마운트 없음), `sbx exec`, 세션이 없으면 자동 정지 |
| `sbx exec` | [sbx exec](https://docs.docker.com/reference/cli/sbx/exec/) | `-e/--env`(sbx 0.39.0+): 명령 1회 환경변수. 이름만 주면 호스트 환경변수 값을 복사 |
| `sbx` 로컬 정책 프리셋 | [Local policy](https://docs.docker.com/ai-governance/local/) · [sbx policy init](https://docs.docker.com/reference/cli/sbx/policy/init/) | 프리셋 `allow-all`(Open)·`balanced`·`deny-all`(Locked Down), `sbx policy init`은 최초 1회 |
| `sbx` 네트워크 규칙 | [Manage local network rules](https://docs.docker.com/ai/governance/local/network-rules) · [sbx policy allow network](https://docs.docker.com/reference/cli/sbx/policy/allow/network/) | `--sandbox` 범위, `--protocol` 값 `tcp` · `udp` · `tcp,udp`, UDP egress는 실험 기능(`sbx settings set platform.allowExperimentalFeatures true` · `feature.udp-egress true`), deny가 allow보다 우선 |

<a id="limits"></a>
## 9. 한계·확인 안 함

- 실측 함정 6선은 **Nushell 0.118.0 · Windows Native** 한 환경에서 2026-12-26에 확인한 것이다. 다른 Nushell 버전·OS에서는 문법·동작이 다를 수 있다. 특히 `where { ... }` 클로저의 `$it`는 이 환경에서 `variable_not_found`였고, 다른 버전·문맥에서의 지원 여부는 확인하지 않았다([§5.6](#nushell-trap-6)).
- §5.7~5.8 보강은 2026-12-27 Windows Native Nushell 0.118.0 실측이다. `du`의 3열 컬럼과 `--ide-check`/`-c` 사전 검증 동작은 Linux x64 0.118.0에서도 확인했고, `robocopy /L`·`open --raw` 치환은 Windows Native에서만 확인했다.
- §5.3 증상 B는 2027-01-01 Windows Native Nushell 0.118.0에서 난 `nu::parser::extra_token_after_closing_delimiter`를 Linux x64 0.118.0 `--ide-check 100`으로 재현·검증했다. 실패 스니펫은 `Invalid characters after closing delimiter`·`Unclosed delimiter` 진단이 나왔고, 고친 스니펫은 오류 진단 0건으로 파싱돼 `pwsh` 실행 지점까지 갔다. `with-env`의 환경변수 전달은 `sh`로 대신 확인했고 Windows `pwsh` 실행 자체는 확인 안 함이다. 같은 날 `--ide-check 0`이 진단을 0건으로 제한하고 종료 코드가 항상 0임을 확인해 §5.7 문장을 고쳤다.
- `<plugin>`은 예시 이름이고, `ops-secret`은 비공개 `ooMia/ops-infra`의 `nu_plugin_ops_secret` 실제 명령 접두다. 암호문 형식·실제 경로의 정본도 `ooMia/ops-infra`에 둔다.
- `sbx` 실측은 `v0.57.0` · Windows 11 호스트 · `shell` 킷 한 환경의 결과다. 버전에 따라 CLI 옵션·정책 이름·기본 이미지가 바뀔 수 있으니 `sbx --version`과 공식 문서를 다시 확인한다.
- VM 안 Tailscale 설치 명령(`apt-get update`/`install` + `tailscale tailscale-archive-keyring`)은 2026-12-27 VM 셸에서 실제 성공한 명령을 옮긴 것이다. 사전에 필요했던 `/etc/apt/sources.list.d/tailscale.list`를 만든 경로는 확인 안 했다. `sbx-ts-install`을 비롯한 `sandbox-ctl.nu` 함수는 문서 예제로만 작성했고 Windows `nu`에서 실행하지 않았다.
- `sbx` 로컬 UDP egress 실험 플래그(`platform.allowExperimentalFeatures`·`feature.udp-egress`)는 공식 문서 기준이며 이 PR에서 직접 켜서 검증하지 않았다. 실측 호스트의 `sbx policy ls --wide`에는 UDP 2규칙이 `active`로 보였고, 연결은 `DERP(tok)` 경유로 성립했다(direct 미성립).
- Tailscale OAuth·keys API의 토큰·발급·목록·폐기는 **공식 문서(2026-12-27)** 로 확인했고, 이 PR에서 실제 계정으로 호출해 검증하지는 않았다. 처음 실행할 때는 `list-ts-authkeys`(읽기)부터 확인하고, 키 발급/폐기 결과를 꼭 화면이 아닌 개수·상태로 판정한다.
- `get-authkey` 대안(Go 1.23+)은 공식 문서의 명령·기본값만 확인했고 이 환경에서 실행하지 않았다.
- Tailscale SSH 서버는 Linux/macOS(open-source `tailscaled`)만 지원한다(2026-01 기준). Windows 호스트 직접 경로에서는 일반 OpenSSH Server를 tailnet 위에서 쓴다. 이후 버전에서 바뀔 수 있으니 공식 문서를 다시 확인한다.
- `sbx` microVM 안의 `agent` 계정은 `sudo`·`docker` 그룹에 속한다(실측). 일회용 microVM이라 호스트 영향은 없지만, VM 안에서 root 권한이 필요한 작업은 그룹 권한 경계를 따로 검토한다.
- Cloudflare Access for Infrastructure·단기 인증서·SSH 명령 로깅의 플랜·요금 조건은 확인하지 않았다. 무료 범위를 고르려면 실제 계정에서 먼저 확인한다(FinOps).
- OS ACL·`ForceCommand`로 경로를 좁혀도, 전용 계정이 같은 PC의 다른 파일에 OS 수준으로 완전히 차단되는지는 ACL 설정에 달렸다. 실제 적용 뒤 **허용 밖 경로 접근이 거부되는지 실측**한다.
- 브라우저·지문·백신·MDM 정책, VPN·프록시 환경에서의 Tunnel 동작은 다루지 않았다.
- `확인 안 함:` Windows `sshd`의 `ForceCommand`·`ChrootDirectory` 동작(Windows OpenSSH에서의 지원 범위)은 이 환경에서 실측하지 않았다. Windows에서는 `sshd -T`와 실제 세션으로 확인한다.
