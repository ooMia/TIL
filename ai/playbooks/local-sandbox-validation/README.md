# 로컬 한정 샌드박스 검증 · Nushell 0.118 실측 함정 플레이북 (local-sandbox-validation)

에이전트의 샌드박스 안에서 직접 실행할 수 없는 OS·런타임(Windows Native `pwsh`/`nu`, Windows DPAPI, 로컬 GPU 등)을 **추측 명령 왕복으로 사후 디버깅하지 않도록**, 세 가지를 한 폴더에 모은 모듈형 플레이북이다.

1. **Information-First** — 내부에서 실행·검증할 수 없는 환경은 추측 명령을 여러 번 던지지 않고, 필요한 환경 팩트를 **한 번에 구체적으로** 요청한다([§2](#information-first)).
2. **로컬 한정 샌드박스 접속(최소 권한)** — 사용자가 허용한 **단일 디렉터리(`<sandbox-dir>`) 안**에서만 실험·검증하도록 전송·인증·계정·경로 경계를 설계한다([§3](#sandbox-access)).
3. **Nushell 0.118 + Windows Native 실측 함정 5선** — 2026-12-26에 실환경에서 확인한 증상·원인·해결책([§5](#nushell-traps)).

> **개인정보·실값 없음.** 이 폴더의 경로·키 이름·호스트·계정은 전부 플레이스홀더다: `<sandbox-dir>`, `<sandbox-user>`, `<sandbox-host>`, `<tunnel-host>`, `<plugin>`, `EXAMPLE_KEY`, `ENV_VAR`. 개인 PC 실경로(`<drive>:\...`, `<user-home>\...`), 실제 비밀키 이름 목록, 실제 프로젝트 ID·IP·도메인·이메일은 공개 저장소에 쓰지 않는다([§6](#public-private-boundary)).

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 없애는가 | [§1](#purpose) |
| Information-First 체크리스트 | 한 번에 받아올 최소 환경 팩트 4종과 질문 템플릿 | [§2](#information-first) |
| 로컬 한정 샌드박스 접속 | 전송·인증·계정/경로 경계·금지선·감사/종료 | [§3](#sandbox-access) |
| 사전 질문 체크리스트 | 사용자·PC 에이전트가 먼저 답할 것 | [§4](#preflight-questions) |
| Nushell 0.118 함정 5선 | 2026-12-26 실측: 증상 → 원인 → 해결 → 확인 | [§5](#nushell-traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 빠른 시작 | 접속 확인·실험·회수 호출 형태 | [§7](#quick-start) |
| 공식 근거 | 확인한 공식 문서와 사실 | [§8](#sources) |
| 한계·확인 안 함 | 다루지 않는 것 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 샌드박스에서 실행할 수 없는 환경은 **질문을 먼저** 하고, 질문에는 다른 에이전트(PC 쪽)가 대신 답할 수 있을 만큼 구체적인 명령과 기대 출력을 붙인다.
- 로컬 확인이 필요할 때는 **사용자가 허용한 디렉터리 1개**만 열고, 나머지는 권한·경로·네트워크 세 층에서 닫는다.
- 실측으로 확인한 셸·플러그인 함정은 같은 실수를 되풀이하지 않도록 기록한다.

### 적용 조건 (이럴 때 쓴다)

- Windows Native `pwsh`/`nu`, DPAPI, 로컬 GPU, 데스크톱 앱처럼 **샌드박스 밖에서만 실행**되는 검증이 필요할 때
- 사용자가 만든 로컬 산출물(플러그인 빌드, 암호문, 로그)을 실환경에서 확인해야 할 때
- "이 명령이 왜 실패했는지"를 추측으로 여러 번 되묻고 있을 때 — **멈추고 Information-First 질문으로 전환한다**

### 적용하지 않을 때

- 샌드박스 안에서 그대로 실행·검증할 수 있는 작업(파일 편집, GitHub API, 테스트 실행)
- 사람이 직접 해야 하는 결정·승인(비밀값 값 공개, 계정 비밀번호, 결제) — 이 플레이북은 **최소 권한 검증 통로**만 다루고, 비밀값 **값 자체**는 다루지 않는다

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| 추측 명령을 여러 차례 던지며 사후 디버깅 | 사용자·PC 에이전트와의 왕복이 길어지고, 틀린 명령이 비밀값 노출 사고로 이어질 수 있다 | [§2](#information-first) Information-First 질문 한 묶음 |
| 질문마다 정보를 하나씩 핑퐁 | 버전·OS·에러 원문이 한 번에 모이지 않아 진단이 느리다 | 4종 팩트(OS/셸 버전·도구 버전·에러 원문·경로 존재)를 한 번에 묻는다 |
| 공유기 포트포워딩·DMZ로 22번 공개 | 스캔·무차별 대입에 바로 노출된다 | Tailscale tailnet 또는 Cloudflare Access+Tunnel([§3](#sandbox-access)) |
| 비밀번호 인증·메인 로그인 계정 사용 | 유출 시 개인 계정 전체가 열린다 | Ed25519 키 전용 + 전용 비권한 계정 + `<sandbox-dir>` 경계 |
| 비밀값을 명령 인자·화면·로그에 출력 | 셸 히스토리·터미널 버퍼·에이전트 기록에 남는다 | 값은 파이프로만 흐르게 하고, 판정은 `<set>`/`<missing>`·길이·`true/false` |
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

사용자가 허용한 **특정 디렉터리 `<sandbox-dir>` 안**에서만 실험·검증할 수 있게 한다. 열지 않아도 되는 것은 네트워크·인증·계정·경로 네 층에서 닫는다.

### 계층별 설계

| 계층 | 선택지 | 해야 하는 것 | 하지 않는 것 |
| --- | --- | --- | --- |
| **전송** | A. **Tailscale** tailnet · B. **Cloudflare Access + Tunnel** (`cloudflared`) | tailnet 안 또는 Access 정책 뒤에서만 SSH에 도달. Cloudflare Tunnel은 **아웃바운드 전용** 연결 | 공개 인터넷에 22 노출, 공유기 포트포워딩·UPnP·DMZ, `0.0.0.0` 바인딩 |
| **인증** | **Ed25519 키 전용** (또는 Access for Infrastructure 단기 인증서) | `ssh-keygen -t ed25519`, `PasswordAuthentication no`, `PubkeyAuthentication yes`, `AuthenticationMethods publickey`, `authorized_keys`에 `restrict`·`from=`·`command=` | 비밀번호·키보드 대화형 인증, 메인 계정 키 공유, 재사용하는 장기 키 |
| **계정** | 전용 비권한 계정 `<sandbox-user>` | 관리자 권한 없음, 홈·ACL을 `<sandbox-dir>` 중심으로 제한 | 개인 로그인 계정으로 접속, 관리자 그룹 소속 |
| **경로 경계** | OS ACL + (선택) `ForceCommand`/`ChrootDirectory` | `<sandbox-dir>`만 읽기·쓰기, 시작 `cwd` 고정 | 사용자 홈 전체·다른 프로젝트 폴더 접근 |
| **감사·종료** | 세션 기록 + 즉시 폐기 | 명령 로그·세션 기록, 작업 끝나면 키 줄 삭제·계정 비활성·ACL 회수 | 로그에 비밀값 기록, 키 방치 |

### A. Tailscale 경로

- Tailscale은 tailnet(WireGuard) 안에서만 기기에 도달한다. Windows에서는 **일반 OpenSSH Server를 tailnet 인터페이스로만** 열고, Tailscale ACL로 접속 가능한 소스 기기를 제한한다.
- **Tailscale SSH 서버는 Linux와 macOS(open-source `tailscaled`)만 지원한다**(2026-01 공식 문서 기준). Windows는 Tailscale SSH 서버가 될 수 없으므로 `sshd` + tailnet 조합을 쓴다.
- 방화벽 인바운드 규칙도 tailnet 인터페이스(예: Tailscale 어댑터)로만 좁힌다. tailnet 밖 주소에서 22에 닿지 않는지 실측한다.
- Tailscale SSH를 쓸 수 있는 환경(Linux/macOS)에서는 tailnet에서만 22를 점유하고, 세션 기록(SSH recording)을 켤 수 있다.

### B. Cloudflare Access + Tunnel 경로

- `cloudflared`가 Cloudflare 글로벌 네트워크로 **아웃바운드 연결만** 맺으므로 인바운드 포트를 열지 않는다. 공유기 포트포워딩이 필요 없다.
- SSH는 Tunnel의 공개 호스트명(`<tunnel-host>`)에 매핑하고 **Access 정책**으로 허용 사용자·기기를 제한한다. 클라이언트는 `ProxyCommand`로 `cloudflared access ssh`를 쓴다.
- **Access for Infrastructure**를 쓰면 대상·SSH 사용자·허용 동작(대화형 셸/원격 명령/SFTP/포트 포워딩)을 정책으로 좁히고, SSH 명령 로깅을 남기며, 장기 키 대신 단기 인증서를 쓸 수 있다. (요금·플랜 조건은 [§9](#limits) 참고)

### `sshd_config` 최소 예시 (플레이스홀더)

```text
# 예시 — 실제 계정·경로·호스트는 비공개로 두고 플레이스홀더로만 적는다
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
AllowUsers <sandbox-user>
AllowTcpForwarding no
AllowAgentForwarding no
# 선택: 시작 셸을 <sandbox-dir>에 가두는 래퍼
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

### 접근 금지선

`<sandbox-dir>` 밖은 **열지 않는다.** 아래는 특히 건드리지 않는다.

- 개인 금고·DPAPI 저장소(암호문 `.osec`·로컬 비밀 저장소 파일·자격 증명 관리자 항목). DPAPI(`CryptProtectData`)는 같은 로그온 자격 증명·같은 컴퓨터에서만 복호화되지만, 그 조건이 맞는 프로세스는 읽을 수 있다 — 그래서 **경로와 계정으로 막는다**.
- 브라우저 프로필·쿠키·비밀번호 저장소
- 시스템 경로(`C:\Windows`, `C:\Program Files`, `/etc`, `/usr`, `/System`)
- 다른 프로젝트 폴더·저장소 클론
- SSH 키·클라우드 자격 증명(`~/.ssh`, `~/.aws`, `~/.config/gcloud`, `%APPDATA%` 등)
- 메인 사용자의 홈 디렉터리 전체

> 원칙은 **허용 목록(allowlist)만 연다**이다. 금지 목록은 사고 방지용 참고이고, 경계 자체는 OS ACL·계정 권한·`ForceCommand`로 강제한다.

### 감사·종료 절차

1. **작업 전** — 전용 키(`sandbox-<날짜>` 등)를 새로 만들고, 공개키만 `authorized_keys`에 `restrict`·`from=`·`command=` 옵션과 함께 등록한다. 키 파일·비밀번호는 채팅에 붙이지 않는다.
2. **작업 중** — 비밀값은 명령줄 인자가 아니라 **파이프·환경변수로만** 흐르게 한다. 명령 기록·세션 로그에 값이 남지 않게 한다.
3. **작업 끝** — `authorized_keys`에서 해당 키 줄을 **삭제** → 새 세션이 `Permission denied (publickey)`인지 실측 → 계정 비활성 → ACL 회수 → 로그 보관.
4. **유출 의심** — 전용 키였으므로 키 줄 삭제만으로 차단되고, 값이 화면·로그에 나갔다면 해당 비밀값을 **폐기·재발급**한다. 터미널 버퍼는 `clear` 후 창을 닫는다.
5. **회수 확인** — 남은 세션이 없는지, `authorized_keys`에 다른 키가 없는지 다시 읽는다.

<a id="preflight-questions"></a>
## 4. 사용자·PC 에이전트 사전 질문 체크리스트

접속 설계를 그리기 전에 **추측하지 말고 먼저 묻는다.** 사용자 또는 PC 쪽 에이전트가 답할 수 있는 형태로 한 번에 묻는다.

| # | 질문 | 답이 결정하는 것 | 답이 없으면 못 하는 것 |
| --- | --- | --- | --- |
| 1 | **전송 경로**: Tailscale tailnet vs Cloudflare Access+Tunnel 중 어느 쪽인가 | 접속 주소·클라이언트 명령·ACL/정책 위치 | 접속 명령을 정할 수 없다 |
| 2 | **허용 디렉터리 1개**: 비어 있는 `<sandbox-dir>`로 무엇을 쓸 수 있는가(실경로는 비공개로만) | 경로 경계·ACL 대상 | 어디까지 쓸 수 있는지 정할 수 없다 |
| 3 | **SSH 서버 위치**: Windows Native OpenSSH(`sshd`) vs WSL `sshd` (`Get-Service sshd` / `which sshd`) | `sshd_config` 경로·셸·인증 방식 | 서버 설정을 어디에 적용할지 모른다 |
| 4 | **인증 방식**: 비밀번호 OFF·전용 Ed25519 공개키 등록이 가능한가 | 키 등록·회수 절차 | 비밀번호 인증 없이 붙을 수 없다 |
| 5 | **계정**: 전용 비권한 계정을 새로 만들 수 있는가(관리자 승인 필요 여부) | 계정 경계·ACL | 메인 계정으로만 접속하게 돼 폭발 반경이 커진다 |
| 6 | **접근 금지선 확인**: 금고·브라우저 프로필·다른 프로젝트가 `<sandbox-dir>` 밖에 있는가 | 금지선·ACL 설계 | 경계를 확정할 수 없다 |
| 7 | **회수 담당자**: 작업 종료 후 키 줄 삭제·계정 비활성을 누가 확인하는가 | 종료 절차 | 키가 방치될 수 있다 |

### 질문 예시 (짧게)

```text
- 전송: Tailscale tailnet / Cloudflare Tunnel+Access 중 어느 쪽? (권장: <한 쪽>)
- 샌드박스 디렉터리: 실험 전용 빈 폴더 1개를 허용해 주실 수 있나요? (실경로는 비공개로)
- SSH 서버: Windows Native `sshd` / WSL `sshd` 중 어느 쪽? (`Get-Service sshd` 또는 `which sshd`)
- 인증: 비밀번호 OFF + 전용 Ed25519 공개키 등록 가능한가요?
- 계정: 전용 비권한 계정을 새로 만들 수 있나요? (관리자 권한 필요?)
```

<a id="nushell-traps"></a>
## 5. 원칙 3 — Nushell 0.118 + Windows Native 실측 함정 5선 (2026-12-26 검증됨)

> 실측 환경: **Nushell 0.118.0 · Windows Native**. 아래 코드의 `<plugin>`, `<dir>`, `EXAMPLE_KEY`, `ENV_VAR`는 플레이스홀더다.

### 빠른 요약

| # | 증상 | 한 줄 해결 |
| --- | --- | --- |
| 1 | `plugin add ./target/release/<plugin>.exe` → `nu::shell::io::broken_pipe` | `plugin add ($env.PWD \| path join "target" "release" "<plugin>.exe")` |
| 2 | REPL에서 줄 바꿈 뒤의 `\|`가 앞 줄과 이어지지 않음(비밀값 stdout 노출 사고 위험) | 항상 **한 줄 `(...)`** 또는 **`.nu` 스크립트 파일** |
| 3 | `$"..."` 안에 PowerShell 괄호 `(...)`를 직접 보간하면 외부 명령 실패 | `EXAMPLE_NAME=$name ^pwsh -Command '... $env:EXAMPLE_NAME ...'` |
| 4 | 문자열 경로가 `ls`에서 glob으로 확장되지 않음 | `ls (($dir \| path join "*.ext") \| into glob)` |
| 5 | `try { ... } catch { false }`가 원인을 삼킴 | `catch {\|e\| $e.msg }` + 비밀값이 에러 메시지에 없게 설계 |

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

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 무엇 | 공개 `ooMia/TIL` | 비공개 저장소·로컬 PC |
| --- | :---: | :---: |
| 절차·템플릿·에러 코드·플레이스홀더 | ✅ | ✅ |
| 개인 PC 실경로(`<drive>:\...`, 사용자 홈 경로) | ❌ `<sandbox-dir>` | ✅ |
| 실제 비밀키 **이름 목록**·금고 이름·암호문 경로 | ❌ `EXAMPLE_KEY` | ✅ |
| 비밀값 **값** | ❌ | ❌ 상주 금지(금고에서 프로세스 환경변수로만) |
| 실제 프로젝트 ID·계정·호스트·IP·도메인·이메일 | ❌ `<sandbox-user>`·`<tunnel-host>` | ✅ 필요한 것만 |
| 세션 로그·명령 기록 | ❌ | ✅ 비밀값 마스킹 후 |

- 공개 저장소는 검색·포크·캐시로 남는다. 커밋에서 지워도 히스토리에 남는다.
- 플레이북 예시는 항상 `<sandbox-dir>`, `<sandbox-user>`, `<sandbox-host>`, `<tunnel-host>`, `<plugin>`, `EXAMPLE_KEY`, `ENV_VAR` 같은 추상 이름만 쓴다.

<a id="quick-start"></a>
## 7. 빠른 시작 (호출 형태)

### A. 먼저 묻는다 (Information-First)

- 질문 템플릿은 [§2](#information-first), 사전 질문은 [§4](#preflight-questions).

### B. 접속 준비 (사용자·PC 에이전트)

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

### C. 실험 환경 확인 (한 줄)

```nu
# Windows Native Nushell 0.118.0 예시 — 모두 한 줄로 실행한다
nu --version
plugin add ($env.PWD | path join "target" "release" "<plugin>.exe")
ls (($dir | path join "*.osec") | into glob)
try { ("roundtrip-check" | ops-secret encrypt --context EXAMPLE_KEY | ops-secret decrypt --context EXAMPLE_KEY --utf8) == "roundtrip-check" } catch {|e| $e.msg }
```

- **성공 기준**: `0.118.x` · 무에러 등록 · 파일 표 · `true`.

### D. 종료·회수

1. `authorized_keys`에서 `<sandbox-key>` 줄 삭제.
2. 새 세션 거부 확인: `ssh -i <key-path> <sandbox-user>@<sandbox-host>` → **`Permission denied (publickey)`**.
3. 계정 비활성·ACL 회수·로그 보관.

<a id="sources"></a>
## 8. 공식 근거 (2026-12-26 확인)

| 사실 | 공식 출처 | 확인한 것 |
| --- | --- | --- |
| `into glob` | [Nushell `into glob`](https://www.nushell.sh/commands/docs/into_glob.html) | 문자열을 glob으로 변환한다 |
| 보간 문자열과 `(...)` | [Nushell Working with Strings](https://www.nushell.sh/book/working_with_strings.html) | `$"..."`은 `(...)`를 Nushell 식으로 평가하므로 리터럴 `()`는 이스케이프가 필요하다 |
| `try`/`catch` 문법과 에러 레코드 | [Nushell `try`/`catch`](https://www.nushell.sh/lang-guide/chapters/flow_control/try-catch.html) · [`try` 명령](https://www.nushell.sh/commands/docs/try.html) | `catch`·`finally`는 `}`와 같은 줄에 있어야 한다. 에러 레코드에 `msg`·`details.code`·`exit_code`가 있다 |
| 플러그인 프로토콜 버전 | [Nushell Plugins](https://www.nushell.sh/book/plugins.html) | 플러그인은 Nushell의 `nu-plugin` 프로토콜 버전과 같아야 한다. `plugin add`는 절대 경로를 허용한다 |
| OpenSSH 서버 옵션 | [sshd_config(5)](https://man.openbsd.org/sshd_config) | `AllowUsers`, `PasswordAuthentication`, `PubkeyAuthentication`, `AuthenticationMethods`, `ForceCommand`, `ChrootDirectory`, `AllowTcpForwarding` |
| Windows OpenSSH 설정 위치 | [OpenSSH Server configuration for Windows](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_server_configuration) | 기본 설정 파일은 `%ProgramData%\ssh\sshd_config` |
| Windows ACL | [icacls](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls) | 파일·디렉터리 DACL을 표시·수정한다 |
| Tailscale SSH | [Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh) | tailnet에서만 22를 점유하고 WireGuard로 암호화한다. 서버 구성 요소는 Linux와 macOS open-source만 지원한다. 세션 기록을 지원한다 |
| Cloudflare Tunnel | [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/) | `cloudflared`가 아웃바운드 전용 연결을 맺는다(인바운드 포트 불필요) |
| Cloudflare SSH 접속 | [SSH with Access for Infrastructure](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/use-cases/ssh/ssh-infrastructure-access/) · [client-side cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/use-cases/ssh/ssh-cloudflared-authentication/) | 단기 인증서·SSH 사용자/동작 제한·명령 로깅. `ProxyCommand cloudflared access ssh --hostname %h` |
| Windows DPAPI | [CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) | 일반적으로 같은 로그온 자격 증명·같은 컴퓨터에서만 복호화한다. `CRYPTPROTECT_LOCAL_MACHINE`은 컴퓨터 범위 |

<a id="limits"></a>
## 9. 한계·확인 안 함

- 실측 함정 5선은 **Nushell 0.118.0 · Windows Native** 한 환경에서 2026-12-26에 확인한 것이다. 다른 Nushell 버전·OS에서는 문법·동작이 다를 수 있다.
- 플러그인 이름·명령(`<plugin>`, `ops-secret`)은 예시다. 실제 플러그인·암호문 형식의 정본은 실행 저장소(예: 비공개 `ooMia/ops-infra`)에 둔다.
- Tailscale SSH 서버는 Linux/macOS(open-source `tailscaled`)만 지원한다(2026-01 기준). Windows에서는 일반 OpenSSH Server를 tailnet 위에서 쓴다. 이후 버전에서 바뀔 수 있으니 공식 문서를 다시 확인한다.
- Cloudflare Access for Infrastructure·단기 인증서·SSH 명령 로깅의 플랜·요금 조건은 확인하지 않았다. 무료 범위를 고르려면 실제 계정에서 먼저 확인한다(FinOps).
- OS ACL·`ForceCommand`로 경로를 좁혀도, 전용 계정이 같은 PC의 다른 파일에 OS 수준으로 완전히 차단되는지는 ACL 설정에 달렸다. 실제 적용 뒤 **허용 밖 경로 접근이 거부되는지 실측**한다.
- 브라우저·지문·백신·MDM 정책, VPN·프록시 환경에서의 Tunnel 동작은 다루지 않았다.
- `확인 안 함:` Windows `sshd`의 `ForceCommand`·`ChrootDirectory` 동작(Windows OpenSSH에서의 지원 범위)은 이 환경에서 실측하지 않았다. Windows에서는 `sshd -T`와 실제 세션으로 확인한다.
