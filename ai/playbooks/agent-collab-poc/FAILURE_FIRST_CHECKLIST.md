# 실패 우선 사전 점검 체크리스트 (로컬 Windows — Claude Duet ⊃ Claude Code)

Pickle (`dot`) ↔ Claude Duet 1사이클의 **로컬 사전 점검**을, **로컬에서 제일 안 될 것 같은 순서**대로 ①→④로 정렬한 체크리스트다. 각 단계는 앞 단계가 막히면 다음 단계 결과를 믿을 수 없으므로 **순서대로** 진행하고, 막히면 그 단계에서 멈춘 뒤 `[HANDOFF]`로 막힌 지점만 묻는다.

- 모든 명령은 **PowerShell 5.1+** 복붙용이다. `<...>` 자리표시자를 실제 값으로 바꿔 실행하되, **값은 PR·코멘트·로그에 남기지 않는다**.
- 실행 결과는 통과/실패 여부만 [COMMANDS_LOG.md](COMMANDS_LOG.md)에 익명화해서 남긴다.
- 이 문서의 어떤 명령도 실제 배포·삭제·과금·권한 변경을 하지 않는다. 시크릿 갱신(`gh secret set`)만 1사이클 범위이고, 그 밖의 변경은 [README.md](README.md)의 승인 경계를 따른다.

## 한눈에 보기

| 순서 | 점검 | 왜 이 순서인가 (로컬에서 잘 막히는 이유) |
| --- | --- | --- |
| ① | OpenSSH `.ssh\config` 권한 & `ed25519` 실제 접속 | `.ssh\config` ACL(`Bad owner or permissions`), passphrase, host key prompt, Windows OpenSSH vs Git Bash 혼동이 가장 먼저 막힌다 |
| ② | `gh` CLI 인증 & `secrets` 쓰기 권한 + `Win-Secret-*.cmd` 인터페이스 | 인증 스코프·collaborator 권한이 없으면 `gh secret list/set`이 403/404로 막히고, 비밀 스크립트 출력 형식을 모르면 값이 노출된다 |
| ③ | `gcloud` 인증 · 프로젝트 · 리전/존 기본값 | 기본 존과 VM 실제 존이 달라 `--zone` 없는 명령이 `not found`로 막힌다 |
| ④ | 로컬 작업 공간 & Docker Desktop 응답 | 경로·Docker daemon·GPU는 상대적으로 늦게 확인해도 되는 항목이다 |

## ① OpenSSH `.ssh\config` 권한 & `ed25519` 실제 접속

### 1-1. 어떤 `ssh` 클라이언트인지 고정

```powershell
Get-Command ssh -All | Select-Object CommandType, Source
ssh -V
```

- Windows native OpenSSH(`$env:SystemRoot\System32\OpenSSH\ssh.exe`)와 Git Bash의 `ssh`는 `config`·키 경로·agent를 다르게 해석할 수 있다. **PoC는 한 클라이언트(Windows native PowerShell)를 기준으로 고정**하고 섞지 않는다.

### 1-2. `.ssh` 파일과 권한 확인 (내용은 출력하지 않는다)

```powershell
Get-ChildItem -Force "$env:USERPROFILE\.ssh" | Select-Object Name, Length, LastWriteTime
icacls "$env:USERPROFILE\.ssh\config"
```

- 통과 기준: `config`와 개인키 파일 소유자가 현재 사용자(`$env:USERNAME`)이고, 다른 표준 사용자 주체에 쓰기 권한이 없다.
- `.ssh\config`·개인키의 **내용은 출력하지 않는다**. 파일 이름·크기·권한만 본다.

### 1-3. `Bad owner or permissions` 해결 (권한 오류가 있을 때만)

```powershell
takeown /f "$env:USERPROFILE\.ssh\config"
icacls "$env:USERPROFILE\.ssh\config" /inheritance:r
icacls "$env:USERPROFILE\.ssh\config" /grant:r "$($env:USERNAME):(F)"
```

- 개인키 파일도 같은 오류나 소유자 불일치가 있으면 읽기 권한만 남긴다:

```powershell
icacls "$env:USERPROFILE\.ssh\<KEY_NAME>" /inheritance:r
icacls "$env:USERPROFILE\.ssh\<KEY_NAME>" /grant:r "$($env:USERNAME):(R)"
```

- `$env:USERNAME`이 실제 소유 계정과 다르면(도메인 계정 등) `whoami` 출력의 계정명을 권한 대상으로 쓴다. 계정명은 기록에 남기지 않는다.

### 1-4. 실제 접속 확인 (`echo OK`, 비밀값 출력 없음)

직접 키로:

```powershell
ssh -o BatchMode=yes -o ConnectTimeout=10 -i "$env:USERPROFILE\.ssh\<KEY_NAME>" <SSH_USER>@<NEW_VM_IP> "echo OK"
```

`.ssh\config`의 Host 별칭으로:

```powershell
ssh -o BatchMode=yes -o ConnectTimeout=10 <HOST_ALIAS> "echo OK"
```

- **통과 기준**: 종료 코드 `0`, 표준출력이 정확히 `OK`.
- `BatchMode=yes`: passphrase·비밀번호 프롬프트가 필요하면 즉시 실패한다. 프롬프트가 원인이면 ssh-agent에 키를 등록하거나 passphrase 없는 배포 전용 키를 따로 쓴다(새 키 생성·등록은 승인 범위 확인).
- **호스트 키 지문**: 첫 접속이면 지문 확인 프롬프트가 뜰 수 있다. 지문은 별도 신뢰 경로(VM 콘솔 등)에서 대조한 뒤에만 수락한다. `StrictHostKeyChecking=no`로 우회하지 않는다.
- `REMOTE HOST IDENTIFICATION HAS CHANGED`가 나오면 VM 재생성 여부를 먼저 확인하고, 지문을 다시 대조한 뒤에만 `known_hosts`를 갱신한다.

### 1-5. 자주 막히는 곳

| 증상 | 흔한 원인 | 다음 확인 |
| --- | --- | --- |
| `Bad owner or permissions on ...\.ssh\config` | config 소유자가 현재 사용자가 아니거나 상속 권한이 남음 | 1-3 실행 후 1-4 재시도 |
| `Permission denied (publickey)` | `<SSH_USER>`와 키 쌍 불일치, 공개키 미등록 | 키 쌍·VM 메타데이터의 공개키 확인(값은 기록 금지) |
| `ssh: connect to host ... port 22: Connection timed out` | VM 중지, 방화벽 source CIDR 불일치 | VM 상태·방화벽 규칙 확인(변경은 승인 후) |
| BatchMode에서만 실패 | passphrase prompt 또는 host key prompt | 대화형으로 원인만 확인(비밀값 입력·기록 금지), ssh-agent 등록 |
| Git Bash에서는 되고 PowerShell에서는 실패 | 클라이언트·config·키 경로 해석이 다름 | 1-1로 클라이언트 고정 |

## ② `gh` CLI 인증 & `secrets` 쓰기 권한 + `Win-Secret-*.cmd` 인터페이스

### 2-1. `gh` 설치·인증 확인 (토큰 값 미출력)

```powershell
Get-Command gh | Select-Object Source
gh --version
gh auth status
```

- `gh auth status`는 호스트·계정·토큰 스코프만 출력하고 토큰 값은 출력하지 않는다.
- 미인증이면 대화형 로그인을 쓴다:

```powershell
gh auth login --hostname github.com --git-protocol https --web
```

### 2-2. 시크릿 **이름·갱신 시각만** 확인 (값 0건)

```powershell
gh secret list --repo <OWNER>/<REPO>
gh secret list --repo <OWNER>/<REPO> --json name,updatedAt
```

- **통과 기준**: `GCP_GATEWAY_REPO_TOKEN`, `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PRIVATE_KEY`(+선택 `GCP_GATEWAY_SSH_PORT`)가 **이름으로** 보인다. `GCP_GATEWAY_SSH_HOST`의 `updatedAt`이 이번 사이클에 갱신됐는지 본다.
- 시크릿 값은 GitHub API로도 다시 읽을 수 없다. 값이 아니라 **이름과 갱신 시각**으로 성공을 판정한다.
- `HTTP 403`/`404`가 나오면 저장소 collaborator 권한과 토큰 권한을 확인한다. 클래식 OAuth 토큰은 `repo` 스코프, fine-grained PAT은 `Secrets` repository permission(write)이 필요하다.

### 2-3. `Win-Secret-*.cmd` 인터페이스 점검 (실행 전에 스크립트를 먼저 읽는다)

```powershell
Get-ChildItem -LiteralPath '<WORK_DRIVE>:\scripts' -Filter 'Win-Secret-*.cmd' | Select-Object Name, Length, LastWriteTime
Get-Content -LiteralPath '<WORK_DRIVE>:\scripts\Win-Secret-Read.cmd' -TotalCount 120
```

점검 항목:

- 인자 형식(비밀 이름만 받는지, 저장소·파일 경로가 필요한지)
- 표준출력으로 값을 내보내는지(파이프 가능한지), 파일로만 쓰는지
- 로그·히스토리에 값을 기록하는지
- 실패 시 종료 코드와 오류 메시지에 값이 섞이는지
- 실제 저장 위치(자격 증명 관리자·DPAPI·파일)와 파일이면 ACL

> 스크립트 본문을 읽는 것은 안전하지만, 스크립트가 가리키는 **비밀값 파일 자체는 열어 보지 않는다**.

### 2-4. `GCP_GATEWAY_SSH_HOST` 최신화 (값을 터미널·로그·PR에 남기지 않는다)

> **실측 정정(1사이클 중):** `Win-Secret-Read.cmd`는 **번호 선택형 대화 스크립트**라 출력에 목록·프롬프트가 섞이고 값을 화면에 평문 표시·클립보드 복사한다. 그래서 `& '<WORK_DRIVE>:\scripts\Win-Secret-Read.cmd' <SECRET_KEY_NAME> | gh secret set ...` 파이프 예시는 **대화형이라 자동화에 쓸 수 없다.**

자동화 파이프 없이 값을 넘기는 경로는 아래 둘 중 하나를 쓴다:

1. **리포 주인이 대화형으로 갱신** — 리포 주인이 `Win-Secret-Read.cmd`(또는 `Win-Secret-Update.cmd`)에서 값을 확인한 뒤, 아래 명령의 표준입력 프롬프트에 직접 붙여넣는다. 에이전트가 대신 실행하지 않는다.

```powershell
gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO>
```

2. **SecretManagement에서 직접 읽어 파이프 (미시험)** — `Win-Secret-*.cmd`가 부르는 PowerShell `SecretManagement` 저장소를 PowerShell에서 직접 읽어 표준입력으로 넘긴다. **아직 실제 실행으로 검증하지 않았다**(`-Vault` 이름·`-AsPlainText` 동작 포함).

```powershell
Get-Secret -Name <SECRET_KEY_NAME> -AsPlainText |
  gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO>
```

- `--body`에 값을 직접 적지 않는다(PowerShell 히스토리와 프로세스 명령줄에 남는다). `gh secret set`은 `--body`가 없으면 표준입력에서 읽는다.
- 2-3에서 비밀값이 파일로만 저장되는 방식이 확인되면, 파일 내용을 출력하지 않고 `-Raw`로 표준입력에 넘긴다:

```powershell
Get-Content -LiteralPath '<VALUE_FILE>' -Raw |
  gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO>
```

- 2-3에서 확인한 출력 형식을 따라 값 앞뒤에 불필요한 공백·개행이 섞이지 않게 한다.
- **검증**: `gh secret list --repo <OWNER>/<REPO> --json name,updatedAt`에서 `GCP_GATEWAY_SSH_HOST`의 `updatedAt`이 방금 시각으로 바뀌었는지 확인한다(값 자체는 볼 수 없다).

## ③ `gcloud` 인증 · 프로젝트 · 리전/존 기본값

### 3-1. 인증·설정 확인

```powershell
gcloud --version
gcloud auth list
gcloud config list
gcloud config get-value project
gcloud config get-value compute/region
gcloud config get-value compute/zone
```

- **통과 기준**: 활성 계정이 보이고 project가 `<PROJECT_ID>`, region/zone 기본값이 기대값(`<REGION>`/`<ZONE>`)과 맞는다.
- 미인증이면 `gcloud auth login`(브라우저 로그인), 프로젝트 기본값은 `gcloud config set project <PROJECT_ID>`로 맞춘다(로컬 기본값만 바꾼다).
- 토큰을 출력하는 인증 명령(`print-access-token`, `print-identity-token` 등)은 실행하지 않는다.

### 3-2. VM의 **실제 존** 확인 (`--zone=<VM_ZONE>` 불일치 방지)

```powershell
gcloud compute instances list --project <PROJECT_ID> --format="table(name,zone,status)"
gcloud compute instances describe <VM_NAME> --project <PROJECT_ID> --zone=<VM_ZONE> --format="value(name,zone,status)"
```

- `gcloud config`의 기본 존은 로컬 기본값일 뿐이다. 실제 VM이 다른 존이면 `--zone` 없는 `gcloud compute` 명령이 `The resource ... was not found`로 실패한다. **모든 compute 명령에 `--zone=<VM_ZONE>`을 명시한다.**
- 주소(`natIP` 등)를 출력하는 필드는 조회에서 빼서 로그·PR에 남지 않게 한다.

## ④ 로컬 작업 공간 & Docker Desktop 응답

```powershell
Get-Location
$PSVersionTable.PSVersion
Test-Path -LiteralPath '<WORK_DRIVE>:\FDE\GPT-SoVITS'
Test-Path -LiteralPath '<WORK_DRIVE>:\scripts'
docker version
docker compose version
nvidia-smi
```

- **통과 기준**: 두 경로가 `True`, Claude Code가 `<WORK_DRIVE>:\` 루트(또는 지정 작업 경로)에서 실행됨, `docker version`에 Client와 Server가 둘 다 표시됨.
- `docker version`의 Server 항목에 `error during connect`가 보이면 Docker Desktop이 실행 중인지 확인한다.
- `nvidia-smi`는 **참고 항목**이다. GPU가 필요 없는 1사이클이면 실패해도 진행을 막지 않고 결과만 기록한다.

## 통과 기록 양식 (값 없이)

| 단계 | 결과 (`통과`/`실패`/`보류`/`미실행`) | 비고 (값·IP·계정명 없음) |
| --- | --- | --- |
| ① OpenSSH `.ssh\config` 권한 + `ed25519` 접속(`echo OK`) |  |  |
| ② `gh` 인증 + secret 이름·갱신 시각 + `Win-Secret-*.cmd` 점검 + `GCP_GATEWAY_SSH_HOST` 최신화 |  |  |
| ③ `gcloud` 인증·프로젝트·리전/존 기본값 |  |  |
| ④ 작업 공간 + Docker Desktop 응답(+`nvidia-smi` 참고) |  |  |

- 4단계 모두 `통과`면 [README.md](README.md)의 `[HANDOFF] READY` 코멘트로 결과를 남기고 Claude Duet이 `gh pr ready <PR_NUMBER> --repo <OWNER>/<REPO>`로 Ready 전환한다.
- 통과하지 못한 단계가 있으면 Ready로 바꾸지 않는다. 실행한 익명화 명령과 결과를 [COMMANDS_LOG.md](COMMANDS_LOG.md)에 남기고, 막힌 지점만 `[HANDOFF]`로 묶어서 묻는다.
