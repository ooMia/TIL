# Windows GCP·SSH 배포 부트스트랩 플레이북 (gcloud + OpenSSH + GitHub Actions Secrets)

Windows에서 GCP VM 배포 자동화를 처음 붙일 때 매번 반복하는 4단계(① `gcloud` 설치·초기화·project/region/zone, ② OpenSSH `.ssh\config` 권한 오류 해결, ③ `ed25519` deploy 키 생성·접속 확인, ④ `gh secret set` 등록)를 **모든 확인 단계가 복붙용 CLI**인 모듈형 플레이북으로 정리했다. 2026-12-23(KST)에 GCP·Microsoft Learn·GitHub·OpenSSH 공식 문서를 확인해 작성했고, 스크립트 검증은 단위 테스트로 재현한다.

> **개인정보·실값 없음.** 프로젝트 ID·리전·존·VM 이름·외부 IP·SSH 사용자·GitHub 저장소는 `<PROJECT_ID>`, `<REGION>`, `<ZONE>`, `<VM_ZONE>`, `<VM_NAME>`, `<VM_PUBLIC_IP>`, `<SSH_USER>`, `<OWNER>/<REPO>` 플레이스홀더만 쓴다. Windows 경로는 `$env:USERPROFILE`·`$env:USERNAME` 환경변수만 사용한다. 실제 비밀값(개인키·PAT)은 로컬 `.ssh` 폴더와 GitHub Actions Secrets에만 두고 이 문서·커밋·로그에 남기지 않는다.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 근거 | 공식 문서·확인 날짜 | [§0](#sources) |
| 변수 | 플레이스홀더·환경변수 표 | [§변수](#placeholders) |
| 1 | `gcloud` 설치·`init`·project/region/zone 설정, 실제 VM 존 확인 | [§1](#step1-gcloud) |
| 2 | OpenSSH `.ssh\config` 권한 오류(`takeown` + `icacls`) | [§2](#step2-ssh-config) |
| 3 | `ed25519` deploy 키 생성·GCP 메타데이터 등록·SSH 접속 확인 | [§3](#step3-ed25519-key) |
| 4 | `gh secret set` 등록·Fine-grained PAT `Contents: Read-only` | [§4](#step4-gh-secrets) |
| 5 | PowerShell 부트스트랩 점검 스크립트 | [§5](#bootstrap-script) |
| 6 | 자주 막히는 곳 | [§6](#troubleshooting) |
| 7 | 재현 검증 | [§7](#verify) |
| 8 | 한계·확인 안 함 | [§8](#limits) |

<a id="sources"></a>
## 0. 공식 근거 (2026-12-23 확인)

| 사실 | 공식 출처 | 확인 내용 |
| --- | --- | --- |
| Windows용 gcloud CLI 설치 | [Install the gcloud CLI](https://cloud.google.com/sdk/docs/install) | Windows는 `GoogleCloudSDKInstaller.exe`를 실행해 설치하고, 설치 후 새 터미널에서 `gcloud`를 쓴다 |
| gcloud 초기화 | [Initialize the gcloud CLI](https://cloud.google.com/sdk/docs/initializing) | `gcloud init`이 브라우저 로그인·프로젝트 선택·기본 리전/존 설정을 안내한다 |
| 기본 프로젝트·리전·존 | [gcloud config set](https://cloud.google.com/sdk/gcloud/reference/config/set) | `gcloud config set project/region/zone`은 로컬 CLI 기본값만 바꾼다 |
| `gcloud compute ssh`의 존 | [Connect to Linux VMs](https://cloud.google.com/compute/docs/connect/standard-ssh) | `gcloud compute ssh INSTANCE_NAME --project=<PROJECT_ID> --zone=<ZONE>`. 기본값을 설정했을 때만 `--project`/`--zone`을 생략할 수 있다 |
| `gcloud compute ssh`의 클라이언트 | [Post-quantum SSH best practices](https://cloud.google.com/compute/docs/connect/ssh-best-practices/post-quantum-ssh) | `gcloud compute ssh`는 로컬 워크스테이션에 설치된 OpenSSH 클라이언트를 사용한다 |
| 커스텀 SSH 키 생성 | [Create SSH keys](https://cloud.google.com/compute/docs/connect/create-ssh-keys) | `ssh-keygen -t ... -f KEY_PATH -C USERNAME`. `USERNAME`은 VM의 Linux 사용자다 |
| 메타데이터 SSH 키 등록 형식 | [Add SSH keys to VMs](https://cloud.google.com/compute/docs/connect/add-ssh-keys) | `ssh-keys` 메타데이터는 `USERNAME:KEY_VALUE` 형식이고, 기존 키를 다시 넣지 않고 새 키를 추가하면 기존 값이 덮어써진다 |
| 메타데이터 키의 사용자명 | [About SSH connections](https://cloud.google.com/compute/docs/instances/ssh) | Compute Engine이 메타데이터에서 키와 사용자명을 읽어 Linux 계정을 만들고 `~/.ssh/authorized_keys`에 넣는다. OS Login VM은 메타데이터 키를 무시한다 |
| Windows OpenSSH 설치 | [Get started with OpenSSH for Windows](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse) | Windows 10 1809+·11은 설정의 선택적 기능에서 `OpenSSH Client`를 추가하거나, `Get-WindowsCapability`로 정확한 기능 이름을 조회해 `Add-WindowsCapability -Online`로 설치한다 |
| `takeown` | [takeown](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/takeown) | 파일/폴더 소유권을 현재 사용자로 바꾼다 |
| `icacls` | [icacls](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls) | `/inheritance:r`(상속 제거), `/grant:r`(권한 덮어쓰기), `/T`(하위 적용) |
| `ssh-keygen`·`ssh` 클라이언트 | [OpenBSD ssh-keygen manual](https://man.openbsd.org/ssh-keygen) · [ssh_config](https://man.openbsd.org/ssh_config) | `-t ed25519`, `-f`, `-C` comment. `IdentitiesOnly`, `StrictHostKeyChecking accept-new` |
| `gh secret set` | [GitHub CLI manual — gh secret set](https://cli.github.com/manual/gh_secret_set) | `--body` 또는 표준 입력으로 값을 읽는다. `gh secret list`는 이름만 보여준다 |
| Fine-grained PAT | [Managing your personal access tokens](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) | 저장소를 선택하고 권한을 최소로 준다. 비공개 저장소 읽기·clone에는 `Contents: Read-only`로 충분하다 |

<a id="placeholders"></a>
## 변수명 표 (값은 여기에 적지 않는다)

| 변수 | 의미 | 비고 |
| --- | --- | --- |
| `<PROJECT_ID>` | 대상 GCP 프로젝트 ID | `gcloud config set project` 값 |
| `<REGION>` | 기본 Compute 리전 | 예: `asia-northeast3` |
| `<ZONE>` | `gcloud config set compute/zone`에 넣는 기본 존 | 예: `asia-northeast3-a` |
| `<VM_ZONE>` | 대상 VM이 **실제로 있는** 존 | `gcloud compute instances list`로 확인. 기본 존과 다르면 `--zone=<VM_ZONE>` 필수 |
| `<VM_NAME>` | Compute Engine 인스턴스 이름 | — |
| `<VM_PUBLIC_IP>` | VM 외부 IP 또는 호스트명 | VM을 중지했다 켜면 임시 IP는 바뀐다 |
| `<SSH_USER>` | VM의 Linux 계정명 | 공개키 `-C` comment·메타데이터 앞부분·메타데이터 trailing comment가 모두 이 값이어야 한다 |
| `<SSH_ALIAS>` | 로컬 `.ssh\config`의 `Host` 별칭 | 예: `gcp-deploy` |
| `<OWNER>/<REPO>` | GitHub 저장소 | 예: `example-org/example-repo` |
| `$env:USERPROFILE` | Windows 사용자 폴더 | `~` 대신 명시적으로 쓴다. 예: `C:\Users\<WINDOWS_USER>` |
| `$env:USERNAME` | 현재 Windows 계정명 | `takeown`/`icacls` 권한 대상 |

<a id="step1-gcloud"></a>
## 1단계 — `gcloud` 설치·init·project/region/zone

### 1-1. 설치와 버전 확인

공식 Windows 설치 프로그램을 내려받아 실행한다. 설치가 끝나면 **새 PowerShell 창**을 열어 PATH 변경을 반영한다.

```powershell
$installer = "$env:TEMP\GoogleCloudSDKInstaller.exe"
Invoke-WebRequest -Uri "https://dl.google.com/dl/cloudsdk/channels/rapid/GoogleCloudSDKInstaller.exe" -OutFile $installer
& $installer

# 새 터미널에서
gcloud --version
```

### 1-2. 초기화와 기본값

```powershell
gcloud init
gcloud auth list
gcloud config list

gcloud config set project <PROJECT_ID>
gcloud config set compute/region <REGION>
gcloud config set compute/zone <ZONE>
gcloud config list
```

- `gcloud init`은 브라우저 로그인, 프로젝트 선택, 기본 리전/존 선택을 차례로 안내한다. 여기서 고른 프로젝트·존이 실제 대상과 다르면 위 `gcloud config set`으로 덮는다.
- `gcloud config list`로 `account`, `project`, `region`, `zone`을 한 번에 확인한다.

### 1-3. VM의 실제 존·외부 IP 확인 (필수)

```powershell
gcloud compute instances list --format="table(name,zone,networkInterfaces[0].accessConfigs[0].natIP,status)"
gcloud compute instances describe <VM_NAME> --zone=<VM_ZONE> --format="value(status,networkInterfaces[0].accessConfigs[0].natIP)"
```

> **주의 — 기본 존과 VM 실제 존이 다를 수 있다.** `gcloud config set compute/zone <ZONE>`(예: `asia-northeast3-a`)은 로컬 기본값일 뿐이다. 기존 VM이 다른 존에 있으면 `--zone` 없이 실행한 `gcloud compute ssh <VM_NAME>`·`gcloud compute instances describe <VM_NAME>` 등은 `The resource ... was not found`로 실패하거나 엉뚱한 존을 기준으로 동작한다. **모든 `gcloud compute` 명령에 `--zone=<VM_ZONE>`을 명시**하거나, 기본 존을 VM의 실제 존으로 맞춘다.

### 1-4. `gcloud compute ssh`의 키와 deploy 키를 섞지 않기

`gcloud compute ssh <VM_NAME> --zone=<VM_ZONE>`는 첫 접속 때 자체 키 쌍(`google_compute_engine`)을 만들어 프로젝트/인스턴스 메타데이터에 등록한다. 이 플레이북의 배포 전용 `ed25519` 키는 CI와 OpenSSH 직접 접속을 위한 별도 키이므로 둘을 섞지 않는다.

<a id="step2-ssh-config"></a>
## 2단계 — OpenSSH `.ssh\config` 권한 오류 해결 (`takeown` + `icacls`)

### 2-1. OpenSSH 클라이언트 확인

```powershell
ssh -V
```

`ssh`가 없으면 Windows 10 1809+·11의 선택적 기능 `OpenSSH Client`를 켠다. 관리자 PowerShell에서 정확한 기능 이름을 조회해 설치한다.

```powershell
Get-WindowsCapability -Online -Name 'OpenSSH.Client*' | Select-Object Name, State
Add-WindowsCapability -Online -Name (Get-WindowsCapability -Online -Name 'OpenSSH.Client*').Name
```

또는 설정 → 시스템 → 선택적 기능 → 기능 보기에서 **OpenSSH 클라이언트**를 추가한다.

### 2-2. 증상과 진단

대표 오류:

```text
Bad owner or permissions on C:\Users\<WINDOWS_USER>/.ssh/config
Permissions for '...' are too open.
UNPROTECTED PRIVATE KEY FILE!
```

원인은 Windows OpenSSH가 `.ssh\config`·개인키 파일의 **소유자**가 현재 사용자가 아니거나, 다른 계정·관리자 그룹·이전 SID가 ACL에 남아 있어 파일을 거부하는 것이다. 먼저 현재 상태를 본다.

```powershell
whoami
icacls "$env:USERPROFILE\.ssh\config"
Get-Acl "$env:USERPROFILE\.ssh\config" | Format-List Owner, AccessToString
```

`whoami`가 `DOMAIN\user`처럼 도메인 형식이면 `icacls`의 `/grant:r`에 `$env:USERNAME`만으로 대상이 잡히지 않을 수 있다. 그때는 `whoami` 출력값을 그대로 권한 대상으로 쓴다.

### 2-3. 수정 (`config` 파일 먼저, 필요하면 폴더 전체)

```powershell
# 0) 백업 (되돌릴 수 있게)
Copy-Item "$env:USERPROFILE\.ssh\config" "$env:USERPROFILE\.ssh\config.bak" -Force -ErrorAction SilentlyContinue

# 1) 소유권을 현재 사용자로
takeown /f "$env:USERPROFILE\.ssh\config"

# 2) 상속을 끊고 현재 사용자에게만 권한
icacls "$env:USERPROFILE\.ssh\config" /inheritance:r
icacls "$env:USERPROFILE\.ssh\config" /grant:r "$($env:USERNAME):F"
```

폴더와 개인키까지 한 번에 정리하려면(관리자 PowerShell 권장):

```powershell
takeown /f "$env:USERPROFILE\.ssh" /r /d y
icacls "$env:USERPROFILE\.ssh" /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" /T
```

개인키 파일만 따로 "too open"이면:

```powershell
icacls "$env:USERPROFILE\.ssh\id_ed25519_deploy" /inheritance:r /grant:r "$($env:USERNAME):R"
```

### 2-4. 확인

```powershell
icacls "$env:USERPROFILE\.ssh\config"
# config 문법만 검사한다(접속하지 않는다). 권한 오류가 없으면 값이 출력된다.
ssh -G <SSH_ALIAS> | Select-String '^(hostname|user|identityfile|identitiesonly) '
```

<a id="step3-ed25519-key"></a>
## 3단계 — `ed25519` deploy 키 생성·GCP 등록·접속 확인

### 3-1. 키 만들기

CI 배포 전용 키는 passphrase 없이 만든다(프롬프트에서 Enter 두 번). 개인키는 로컬에만 두고 절대 출력·커밋하지 않는다.

```powershell
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\id_ed25519_deploy" -C <SSH_USER>
ssh-keygen -lf "$env:USERPROFILE\.ssh\id_ed25519_deploy.pub"
Get-Content "$env:USERPROFILE\.ssh\id_ed25519_deploy.pub"
```

> **trailing comment = Linux 계정명.** GCP 인스턴스/프로젝트 메타데이터의 `ssh-keys`에 공개키를 등록하면, **공개키 끝의 trailing comment가 VM의 Linux 계정명으로 매핑된다.** `-C`에 Windows 사용자명이나 이메일을 넣지 말고 실제 `<SSH_USER>`를 넣는다. 메타데이터 한 줄은 `<SSH_USER>:ssh-ed25519 <PUBLIC_KEY_BLOB> <SSH_USER>` 형식으로, 앞의 `USERNAME:`과 끝의 comment가 같은 `<SSH_USER>`여야 한다. OS Login이 켜진 VM은 메타데이터 SSH 키를 무시한다.

### 3-2. GCP 인스턴스 메타데이터에 공개키 등록

기존 키가 있으면 **반드시 보존**해야 한다. `--metadata=ssh-keys=...`로 새 값만 넣으면 기존 값이 통째로 덮어써진다. 아래처럼 기존 줄을 읽어 새 줄을 뒤에 붙인 파일을 만든다.

```powershell
# 현재 등록된 ssh-keys 확인
gcloud compute instances describe <VM_NAME> --zone=<VM_ZONE> --format="value(metadata.items[ssh-keys])"

$pub = (Get-Content "$env:USERPROFILE\.ssh\id_ed25519_deploy.pub" -Raw).Trim()
$newLine = "<SSH_USER>:" + $pub

$existing = gcloud compute instances describe <VM_NAME> --zone=<VM_ZONE> --format="value(metadata.items[ssh-keys])"
$keys = @()
if ($existing) { $keys += ($existing -split "`n" | Where-Object { $_.Trim() -ne '' }) }
$keys += $newLine

Set-Content -Path "$env:TEMP\gcp-ssh-keys.txt" -Value $keys -Encoding ascii
Get-Content "$env:TEMP\gcp-ssh-keys.txt"   # 공개키 목록이다(비밀값 아님)

gcloud compute instances add-metadata <VM_NAME> --zone=<VM_ZONE> --metadata-from-file=ssh-keys="$env:TEMP\gcp-ssh-keys.txt"
```

- Cloud 콘솔의 VM → SSH 키 편집 화면에서 추가해도 기존 키가 보존된다.
- 메타데이터 키를 등록하면 Compute Engine이 `<SSH_USER>` Linux 계정을 만들고(없으면) `~/.ssh/authorized_keys`에 공개키를 넣는다. VM에 이미 같은 이름의 계정이 있으면 그 계정에 권한이 붙는다.
- 등록 직후 반영까지 수십 초 걸릴 수 있다.

### 3-3. 로컬 `.ssh\config`에 Host 추가

`~`는 Windows OpenSSH에서 `%USERPROFILE%`(`$env:USERPROFILE`)을 뜻한다. `IdentitiesOnly yes`로 다른 키가 먼저 제시되는 것을 막고, `StrictHostKeyChecking accept-new`로 처음 본 호스트 키를 `known_hosts`에 기록한 뒤 변경 시 거부하게 한다(OpenSSH 7.6+).

```powershell
@'

Host <SSH_ALIAS>
    HostName <VM_PUBLIC_IP>
    User <SSH_USER>
    IdentityFile ~/.ssh/id_ed25519_deploy
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
'@ | Add-Content -Path "$env:USERPROFILE\.ssh\config" -Encoding ascii
```

### 3-4. 접속 확인

```powershell
# config 별칭으로 접속
ssh <SSH_ALIAS> "whoami && hostname"

# config 없이 직접
ssh -i "$env:USERPROFILE\.ssh\id_ed25519_deploy" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new <SSH_USER>@<VM_PUBLIC_IP> "whoami && hostname"
```

출력의 `whoami`가 `<SSH_USER>`와 같아야 성공이다. 실패하면 [6절](#troubleshooting)을 본다.

<a id="step4-gh-secrets"></a>
## 4단계 — `gh secret set` 등록·Fine-grained PAT 최소 권한

### 4-1. `gh` 준비

```powershell
gh --version
gh auth login
gh auth status
```

### 4-2. GitHub Actions Secrets 등록

워크플로가 기대하는 Secret 이름은 [`ai/VAULT_NAMING.md`](../../VAULT_NAMING.md)의 표준명(`<SCOPE>_<SERVICE>_<ROLE>`)을 쓴다. 두 번째 VM을 따로 배포하면 스코프·서비스 접두사를 달리한다.

```powershell
gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO> --body "<VM_PUBLIC_IP>"
gh secret set GCP_GATEWAY_SSH_USER --repo <OWNER>/<REPO> --body "<SSH_USER>"
gh secret set GCP_GATEWAY_SSH_PORT --repo <OWNER>/<REPO> --body "22"

# 개인키는 파일 내용을 그대로 stdin으로 넘긴다(화면 출력·명령줄 인자 금지)
Get-Content "$env:USERPROFILE\.ssh\id_ed25519_deploy" -Raw | gh secret set GCP_GATEWAY_SSH_PRIVATE_KEY --repo <OWNER>/<REPO>

# 이름과 갱신 시각만 확인한다(값은 다시 볼 수 없다)
gh secret list --repo <OWNER>/<REPO>
```

PowerShell 5.1 파이프가 줄바꿈을 바꿔 private key 파싱이 실패하면, `cmd` 리다이렉션으로 원본을 그대로 넘긴다. `<OWNER>/<REPO>`를 실제 값으로 바꾼 뒤 실행한다.

```powershell
cmd /c 'gh secret set GCP_GATEWAY_SSH_PRIVATE_KEY --repo <OWNER>/<REPO> < "%USERPROFILE%\.ssh\id_ed25519_deploy"'
```

- Secret 값은 여러 줄 OpenSSH/PEM 개인키 원문이어야 한다(base64 한 줄 문자열이 아님).
- `gh secret set`의 `--body`는 프로세스 목록·셸 히스토리에 남을 수 있으므로 개인키·PAT에는 쓰지 않는다. stdin 파이프나 대화형 프롬프트를 쓴다.

### 4-3. Fine-grained PAT — `Contents: Read-only` (필요할 때만)

CI가 **비공개 저장소를 clone/pull**해야 할 때만 토큰이 필요하다(워크플로 Secret 예시: `GCP_GATEWAY_REPO_TOKEN`). 같은 저장소 안에서는 Actions의 `GITHUB_TOKEN` 기본 권한(`contents: read`)으로 대개 충분하므로 남발하지 않는다.

1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
2. Resource owner를 계정/조직으로 고르고, Repository access는 **Only select repositories** → `<OWNER>/<REPO>`만 선택.
3. Permissions → Repository permissions → **Contents: Read-only**만 허용한다. (`Metadata: Read-only`는 필수 자동 선택, 나머지는 `No access`.) 읽기만 필요한데 `Contents: Read and write`나 `Administration`을 주지 않는다.
4. 만료일을 정하고 토큰 값을 명령줄에 넣지 말고 대화형 프롬프트로 등록한다.

```powershell
gh secret set GCP_GATEWAY_REPO_TOKEN --repo <OWNER>/<REPO>
# 프롬프트에 붙여넣는다(값은 화면·히스토리에 남지 않음)
```

<a id="bootstrap-script"></a>
## 5. PowerShell 부트스트랩 점검 스크립트

[scripts/bootstrap_windows_deploy.ps1](scripts/bootstrap_windows_deploy.ps1)는 위 4단계를 순서대로 점검하고 복붙용 명령을 출력한다.

- 기본 동작: `gcloud`·`ssh`·`ssh-keygen`·`gh` 존재 확인, 현재 gcloud 설정 표시, 키 존재 여부와 **공개키 경로** 안내, `gh secret set` 명령 안내.
- 상태 변경은 두 가지뿐이다. ① 값이 주어지면 `gcloud config set project/region/zone`(=`-DryRun`이면 안 함), ② `-FixSshConfig`가 있고 `-DryRun`이 아니면 `takeown`+`icacls`로 `.ssh` ACL 복구.
- 개인키를 생성하지 않고, `gh secret set`을 대신 실행하지 않으며, **개인키 내용을 절대 출력하지 않는다.**
- 스크립트는 ASCII로만 작성해 Windows PowerShell 5.1(BOM 없는 UTF-8을 ANSI로 읽는 문제)과 PowerShell 7 모두에서 깨지지 않는다.

```powershell
# 1) 먼저 dry-run으로 현재 상태·계획만 확인 (변경 없음)
pwsh -NoProfile -File .\ai\playbooks\windows-cloud-bootstrap\scripts\bootstrap_windows_deploy.ps1 -DryRun `
  -ProjectId "<PROJECT_ID>" -Region "<REGION>" -Zone "<VM_ZONE>" `
  -Repo "<OWNER>/<REPO>" -SshHost "<VM_PUBLIC_IP>" -SshUser "<SSH_USER>"

# 2) gcloud 기본값 반영 + .ssh ACL 복구까지 (관리자 PowerShell 권장)
pwsh -NoProfile -File .\ai\playbooks\windows-cloud-bootstrap\scripts\bootstrap_windows_deploy.ps1 `
  -FixSshConfig -ProjectId "<PROJECT_ID>" -Region "<REGION>" -Zone "<VM_ZONE>" `
  -Repo "<OWNER>/<REPO>" -SshHost "<VM_PUBLIC_IP>" -SshUser "<SSH_USER>"
```

`pwsh`가 없으면 `powershell -NoProfile -File ...`로 같은 스크립트를 실행한다.

| 옵션 | 형식 | 필수 | 설명 |
| --- | --- | --- | --- |
| `-DryRun` | switch | 아니오 | 상태 변경 없이 계획·명령만 출력 |
| `-ProjectId` | string | 아니오 | `gcloud config set project`에 쓸 값. 비우면 현재 설정만 표시 |
| `-Region` | string | 아니오 | `gcloud config set compute/region` 값 |
| `-Zone` | string | 아니오 | `gcloud config set compute/zone` 값. VM 실제 존인지 [1-3](#step1-gcloud)에서 확인 |
| `-KeyPath` | string | 아니오 | 개인키 경로. 기본값 `$env:USERPROFILE\.ssh\id_ed25519_deploy`. 파일 **내용**은 출력하지 않음 |
| `-Repo` | string | 아니오 | `<OWNER>/<REPO>`. `gh secret set` 안내 명령에만 사용 |
| `-SshHost` | string | 아니오 | `<VM_PUBLIC_IP>`. SSH 접속 안내 명령에 사용 |
| `-SshUser` | string | 아니오 | `<SSH_USER>`. 키 `-C` 값·SSH 사용자 안내에 사용 |
| `-FixSshConfig` | switch | 아니오 | `takeown`+`icacls`로 `.ssh` ACL 선택 실행. `-DryRun`이면 실행하지 않음 |

<a id="troubleshooting"></a>
## 6. 자주 막히는 곳

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| `gcloud compute ssh`·`describe`가 `The resource ... was not found` | 기본 존(`<ZONE>`)과 VM의 실제 존(`<VM_ZONE>`)이 다름 | 모든 compute 명령에 `--zone=<VM_ZONE>` 명시. [1-3](#step1-gcloud) |
| `Bad owner or permissions on ...\.ssh\config` | 파일 소유자·ACL에 다른 주체가 남음 | [2-3](#step2-ssh-config)의 `takeown`+`icacls` |
| `Permissions for '...' are too open` / `UNPROTECTED PRIVATE KEY FILE!` | 개인키 ACL에 다른 사용자 권한 | `icacls <키 파일> /inheritance:r /grant:r "<사용자>:R"` |
| `Permission denied (publickey)` | 키 comment와 메타데이터 사용자명 불일치, 키 미등록, OS Login 활성(메타데이터 키 무시), 잘못된 사용자, 다른 키 먼저 제시 | 공개키 comment·메타데이터 줄이 모두 `<SSH_USER>`인지 확인. `.ssh\config`에 `IdentitiesOnly yes` 추가. `gcloud compute instances describe`로 `ssh-keys` 확인. `ssh -v <SSH_ALIAS>`로 어떤 키를 제시하는지 확인 |
| `Connection timed out` (22번 포트) | VM 중지로 임시 외부 IP 변경, 방화벽 규칙에 22 차단 | VM 상태·외부 IP를 다시 확인([1-3](#step1-gcloud))하고 `GCP_GATEWAY_SSH_HOST` Secret 갱신. 방화벽 규칙 확인 |
| `Host key verification failed` / `REMOTE HOST IDENTIFICATION HAS CHANGED` | VM 재생성·IP 재사용으로 호스트 키 변경 | `ssh-keygen -R <VM_PUBLIC_IP>` 후 다시 접속해 지문 확인 |
| `gh secret set`이 `not found`·권한 오류 | `--repo` 오타 또는 저장소 관리 권한 없음 | `gh auth status`와 저장소 이름 확인 |
| Secret에 넣은 키로 CI SSH 실패 | 한 줄 base64·CRLF·앞뒤 공백이 섞임 | `cmd /c` 리다이렉션([4-2](#step4-gh-secrets))으로 원본을 넘기고, 값이 아닌 이름만 `gh secret list`로 확인 |
| 기존에 되던 SSH가 갑자기 `authorized_keys`에서 사라짐 | 메타데이터 `ssh-keys`를 새 키만으로 덮어씀 | 기존 키를 다시 읽어 함께 등록([3-2](#step3-ed25519-key)) |

<a id="verify"></a>
## 7. 파일과 재현 검증

| 파일 | 역할 |
| --- | --- |
| [README.md](README.md) | 이 플레이북(4단계 복붙 CLI·주의·문제 해결) |
| [scripts/bootstrap_windows_deploy.ps1](scripts/bootstrap_windows_deploy.ps1) | 4단계 점검·안내. `-DryRun` 기본 지원, `-FixSshConfig` 선택 시에만 `takeown`/`icacls` |
| [scripts/test_bootstrap_doc.py](scripts/test_bootstrap_doc.py) | 문서·스크립트 정적 검증(`unittest`): 실 IP·실 사용자 경로·비밀값·하드코딩 프로젝트 ID 0건, 필수 안전 옵션(`-DryRun`, `StrictMode`, 파라미터 검증) 확인 |
| [.gitignore](.gitignore) | `__pycache__/`, `*.pyc` |

```bash
python3 -m unittest discover -s ai/playbooks/windows-cloud-bootstrap/scripts -p "test_*.py" -v
bash ai/tests/run.sh
bash ai/scripts/check-allowed-paths.sh origin/main
```

<a id="limits"></a>
## 8. 한계·확인 안 함

- **확인 안 함:** 이 저장소 작업 환경은 Linux 샌드박스라 Windows에서 PowerShell 스크립트를 실제 실행해 보지 않았다. 스크립트는 `unittest` 정적 검증(필수 옵션·파라미터 검증·`StrictMode`·비밀값 미출력·ASCII)만 통과한 상태다. 실제 Windows에서 먼저 `-DryRun`으로 실행해 결과를 확인한다.
- **확인 안 함:** `takeown`/`icacls`로 ACL을 바꾼 뒤의 Windows OpenSSH 접속 성공 여부는 사용자 PC 상태(도메인 계정·관리자 권한·기존 ACL)에 따라 달라질 수 있다.
- VM·방화벽 규칙·PAT 생성은 이 플레이북이 대신 하지 않는다.
- OS Login, Windows VM, PuTTY, IPv6 호스트는 다루지 않는다(`-SshHost` 패턴도 IPv6를 허용하지 않는다).
- **IAP 전용 VM:** 외부 IP·22 직접 접속 대신 [`../one-gateway-recovery/RUNBOOK.md`의 Windows OpenSSH `ProxyCommand` 예시](../one-gateway-recovery/RUNBOOK.md#windows-openssh-sshconfig-iap-proxycommand--hostkeyalias)를 따르고, `-SshHost` 직접 접속은 쓰지 않는다.
- `gcloud compute ssh` 첫 실행이 만드는 자체 키(`google_compute_engine`)와 프로젝트 메타데이터 등록은 이 플레이북이 관리하지 않는다.
- 등록한 GitHub Secret 값은 다시 조회할 수 없으므로, 이름·갱신 시각만 `gh secret list`로 확인한다.
