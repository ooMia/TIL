# Windows Docker Desktop 설정 플레이북 (settings-store.json + .wslconfig)

Windows + WSL 2 백엔드 Docker Desktop의 설정 파일을 **공식 문서 근거로 점검·백업·패치·복구**할 수 있게 모듈로 정리한 플레이북이다. 2026-12-23(KST) 기준 Docker Docs·Microsoft Learn, 커뮤니티 보고와 Windows 11 실측(Docker Desktop `4.99.0`) 결과를 정리했고, 스크립트 동작은 임시 폴더에서 재현 테스트한다.

> **개인정보·실경로 없음.** 경로는 `%APPDATA%\Docker\settings-store.json`, `%USERPROFILE%\.wslconfig`, `%LOCALAPPDATA%\Docker\wsl`, `<DRIVE>:\DockerDesktopWSL` 같은 플레이스홀더만 쓴다. 실측에 쓰인 실제 계정명·드라이브 문자·폰트명·사용자 경로는 일반화해 0건을 유지했다.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 근거 | 공식 문서·릴리스 노트와 확인 날짜 | [§0](#sources) |
| 실측 | Windows 실측 검증 결과 (Docker Desktop 4.99.0) | [§0-1](#measured) |
| 1 | 사전 점검 PowerShell CLI (복붙용) | [§1](#preflight) |
| 2 | `settings-store.json` 권장 옵션 표 | [§2](#settings-store) |
| 3 | `.wslconfig` 권장 옵션 표 (32GB RAM 예시) | [§3](#wslconfig) |
| 4 | 패치 스크립트 사용법 (dry-run 기본, 백업, 멱등) | [§4](#apply-script) |
| 5 | 기존 `.vhdx` 안전 이동·롤백·외장 HDD 주의 | [§5](#move-vhdx) |
| 6 | 자주 막히는 곳 | [§6](#troubleshooting) |
| 7 | 구성 파일과 재현 검증 | [§7](#files) |
| 8 | 확인 안 함·한계 | [§8](#limits) |

<a id="sources"></a>
## 0. 공식 근거 (2026-12-23 확인)

| 사실 | 공식 출처 | 확인 내용 |
| --- | --- | --- |
| Windows 설정 파일 경로 | [Docker Docs — Change your Docker Desktop settings](https://docs.docker.com/desktop/settings-and-maintenance/settings/) | Windows는 `C:\Users\[USERNAME]\AppData\Roaming\Docker\settings-store.json` = `%APPDATA%\Docker\settings-store.json` |
| `settings.json` → `settings-store.json` 개명 | [Docker Desktop release notes 4.35.0](https://docs.docker.com/desktop/release-notes/#4350) | 2024-10-24 4.35.0: `settings.json` has been renamed to `settings-store.json`. 4.34 이하가 `settings.json` |
| 새 파일 형식의 키 대소문자 | [docker/docs PR #21003](https://github.com/docker/docs/pull/21003) (Docker 직원 댓글) | 읽을 때는 PascalCase·camelCase 모두 처리하고, 새 버전이 파일을 되쓸 때는 PascalCase로 쓴다. 구버전 `settings.json`은 새 파일로 업그레이드하되 구파일도 남겨 둔다 |
| WSL 2 모드의 CPU·RAM·Swap 제한 위치 | [Docker Docs — Change settings, VM resources](https://docs.docker.com/desktop/settings-and-maintenance/settings/#advanced) | "In WSL 2 mode, configure memory, CPU, and swap limits on the WSL 2 utility VM." → `settings-store.json`이 아니라 `%USERPROFILE%\.wslconfig` |
| `.wslconfig` 위치와 키 | [Microsoft Learn — Advanced settings configuration in WSL](https://learn.microsoft.com/en-us/windows/wsl/wsl-config) | `%UserProfile%\.wslconfig`는 기본적으로 존재하지 않으며, `[wsl2]`의 `memory`(기본 Windows RAM의 50%), `swap`(기본 memory의 25%), `processors`(기본 Windows 논리 프로세서 수), `[experimental]`의 `autoMemoryReclaim`(기본 `dropCache`, 값 `disabled`/`gradual`/`dropCache`) |
| WSL 설정 반영 | [Microsoft Learn — .wslconfig](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#the-8-second-rule-for-configuration-changes) | 변경은 `wsl --shutdown` 후 WSL VM 재시작 때 반영된다. 형식이 깨진 파일은 WSL이 무시하고 기본값으로 시작한다 |
| WSL 2 데이터 기본 위치 | [Docker Docs — Docker Desktop WSL 2 backend](https://docs.docker.com/desktop/features/wsl/) | 기본 `C:\Users\[USERNAME]\AppData\Local\Docker\wsl`. 변경은 Settings → Resources → Advanced |
| WSL 2 데이터 디스크 파일 | [Docker Docs — Back up and restore](https://docs.docker.com/desktop/settings-and-maintenance/backup-and-restore/) | `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`. **백업 전 Docker Desktop을 완전히 중지**해야 한다 |
| 다른 드라이브로 데이터 이동 지원 | [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/) | 4.32.0에 Windows WSL 2 백엔드 데이터 이동 지원. 4.92.0에 다른 드라이브 이동 실패 수정(desktop-feedback #548·#550), 4.95.0에 설치 폴더를 디스크 위치로 받던 문제 수정, 4.97.0에 이동 관련 추가 수정 |
| Resource Saver의 Windows WSL 동작 | [Docker Docs — Resource Saver](https://docs.docker.com/desktop/use-desktop/resource-saver/) | Resource Saver는 기본 활성화. Windows WSL에서는 엔진만 일시정지하고 WSL VM을 멈추지 않아 **메모리는 줄지 않는다**. 메모리 회수는 WSL `autoMemoryReclaim`을 쓴다. WSL integration을 켜면 계속 활동 중으로 본다 |
| containerd 이미지 저장소 | [Docker Docs — containerd image store](https://docs.docker.com/desktop/features/containerd/) | 기본 활성화. classic 저장소와 별도로 유지되며 전환하면 비활성 저장소의 이미지·컨테이너는 디스크에 남지만 보이지 않고, 다시 전환하면 돌아온다 |
| UTF-8 BOM 주의 | [Docker Desktop release notes 4.93.0](https://docs.docker.com/desktop/release-notes/#4930) | Windows에서 `settings-store.json`·`daemon.json`이 UTF-8 BOM으로 저장되면 시작 크래시(exit code 151)가 나던 문제가 4.93.0에서 수정됐다. 그 이전 버전은 특히 주의 |
| `settings-store.json` 전체 키 목록 | [docker/docs issue #23706](https://github.com/docker/docs/issues/23706) | 공식 문서는 관리자용 `admin-settings.json` 키([Settings reference](https://docs.docker.com/desktop/enterprise/hardened-desktop/settings-management/settings-reference/))만 문서화한다. `settings-store.json` 전체 키 표는 공식 문서에 없다 |

커뮤니티·실측 근거(공식 문서 아님, 표에서 `비공식`으로 표시):

- [Docker Community Forums — Docker fails to change the Disk image location](https://forums.docker.com/t/docker-fails-to-change-the-disk-image-location/151938) (2026-06): `settings-store.json`의 경로 키와, 그 값만 바꿔도 가상 디스크가 자동 이동하지 않는다는 점.
- [docker/desktop-feedback #550](https://github.com/docker/desktop-feedback/issues/550) (2026-07 – 2026-10): 다른 드라이브 이동이 robocopy 오류로 실패할 때의 수동 절차(`wsl --unregister docker-desktop`, `wsl --unmount`, `docker_data.vhdx` 복사, `CustomWslDistroDir` 기록)와 4.92.0 수정.
- [Qiita — Docker Desktopのvhdx移動に失敗してEngineが起動しなくなった話](https://qiita.com/shun123/items/b24e429c8bcaccdcd72c) (2026-10): Docker Desktop 4.35.1→4.95.0에서 UI로 옮긴 뒤 `settings-store.json`에 `CustomWslDistroDir`가 기록되고 `<폴더>\disk\docker_data.vhdx`, `<폴더>\main\ext4.vhdx`가 놓이는 구조.
- [docker/for-win #14126](https://github.com/docker/for-win/issues/14126) (2024-06, Docker 직원 답변): `docker-desktop` 배포판은 상태가 없어 `wsl --unregister docker-desktop` 뒤 새 폴더 아래 `main`에 다시 만들어지고, `CustomWslDistroDir`가 그 위치를 정한다.
- [docker/for-win #14163](https://github.com/docker/for-win/issues/14163) (2024-06, Docker 직원 답변): `customWslDistroDir` 변경 워크어라운드는 데이터를 옮기지 않으므로 `docker_data.vhdx`를 새 폴더로 직접 복사해야 한다.

<a id="measured"></a>
### 0-1. Windows 실측 검증 (2026-12-23)

Windows 11에서 Docker Desktop `4.99.0`(WSL 2 백엔드)으로 직접 확인한 결과다. 드라이브 문자·사용자명·폰트명 같은 기기 특정 값은 모두 일반화했다.

| 항목 | 실측값 |
| --- | --- |
| Docker Desktop / Engine / API | `4.99.0` / `29.9.3` / `1.56` |
| containerd | `v2.4.2` |
| WSL / 커널 | `3.0.5.0` / `6.18.58.1-1` |
| Windows | 11 (`10.0.26300`) |
| 호스트 RAM | 32GB |
| `settings-store.json` | `SettingsVersion: 48` |

**핵심 실측 ①: `DataFolder`와 `CustomWslDistroDir` 동작**

- Docker Desktop GUI의 Disk image location으로 옮기고 설정을 저장하면 `settings-store.json`에 `DataFolder`와 `CustomWslDistroDir` 두 키가 모두 같은 최종 폴더(`<DRIVE>:\DockerDesktopWSL`)로 기록됐다. 폴더가 둘로 나뉘지 않는다.
- 그 아래 `disk\docker_data.vhdx`와 `main\ext4.vhdx`가 생성됐다.
- 레지스트리 `HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss`의 `docker-desktop` 배포판 `BasePath`는 `\\?\<DRIVE>:\DockerDesktopWSL\main`으로 확인됐다.

**핵심 실측 ②: 존재하지 않는 파일·기본 키 구분**

- `settings.json` 존재 확인은 `False`, `settings-store.json`만 `True`였다.
- 기본 생성·보존된 키: `AnalyticsEnabled`, `AutoStart`, `CustomWslDistroDir`, `DataFolder`, `UseResourceSaver`, `SettingsVersion` 등.

**핵심 실측 ③: 이미지 삭제 뒤 `.vhdx` 크기 회수**

- 이미지를 지워도 `.vhdx` 파일 크기는 즉시 줄지 않는다. `docker system df`로 `RECLAIMABLE`을 확인 → `docker system prune -a` → `wsl --shutdown` → `diskpart compact vdisk` 순서로 회수한다([§5](#reclaim-vhdx) 명령 예시).

<a id="preflight"></a>
## 1. 사전 점검 CLI (PowerShell 복붙)

Windows PowerShell 5.1과 PowerShell 7에서 공통으로 쓰는 명령만 모았다. 결과를 기록해 두면 이동 전후 비교에 쓸 수 있다.

### 1-1. Docker Desktop 버전·경로·엔진

```powershell
(Get-Item "C:\Program Files\Docker\Docker\Docker Desktop.exe").VersionInfo.ProductVersion
docker version
docker info --format 'Server={{.ServerVersion}} Root={{.DockerRootDir}} OSType={{.OSType}}'
```

### 1-2. 설정 파일 존재·내용·BOM

```powershell
Test-Path "$env:APPDATA\Docker\settings-store.json"
Test-Path "$env:APPDATA\Docker\settings.json"
Get-Content "$env:APPDATA\Docker\settings-store.json" -Raw -ErrorAction SilentlyContinue
Get-Content "$env:USERPROFILE\.wslconfig" -Raw -ErrorAction SilentlyContinue

# BOM 확인: 239 187 191 이 나오면 UTF-8 BOM이 붙은 것이다(스크립트로 고치거나 BOM 없이 저장)
$bytes = [System.IO.File]::ReadAllBytes("$env:APPDATA\Docker\settings-store.json")
$bytes[0..2] -join ' '
```

핵심 키만 표로 뽑기:

```powershell
$s = Get-Content "$env:APPDATA\Docker\settings-store.json" -Raw | ConvertFrom-Json
$s.PSObject.Properties |
  Where-Object { $_.Name -match '^(CustomWslDistroDir|DataFolder|UseResourceSaver|AutoStart|AnalyticsEnabled|UseContainerdSnapshotter|WslEngineEnabled|DisplayRestartDialog|SettingsVersion)$' } |
  Select-Object Name, Value | Format-Table -AutoSize
```

- 실측(`4.99.0`)에서는 `settings.json` 존재 확인이 `False`, `settings-store.json`만 `True`였다. 기본 생성·보존된 키에 `AnalyticsEnabled`, `AutoStart`, `CustomWslDistroDir`, `DataFolder`, `UseResourceSaver`, `SettingsVersion` 등이 있었다.

### 1-3. WSL 상태·배포판·실행 여부

```powershell
wsl --version
wsl --status
wsl --list --verbose
wsl --list --running
Get-ChildItem HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss | Get-ItemProperty | Select-Object DistributionName, BasePath
```

### 1-4. RAM·드라이브 파일 시스템·여유 공간

```powershell
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
Get-Volume | Select-Object DriveLetter, FileSystem, @{n='SizeGB';e={[math]::Round($_.Size/1GB,1)}}, @{n='FreeGB';e={[math]::Round($_.SizeRemaining/1GB,1)}} | Format-Table -AutoSize
Get-Volume -DriveLetter $drive | Select-Object DriveLetter, FileSystem, SizeRemaining, Size
```

### 1-5. Docker 사용량과 vhdx 크기

```powershell
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
docker system df
Get-ChildItem "$env:LOCALAPPDATA\Docker\wsl" -Recurse -Filter *.vhdx -ErrorAction SilentlyContinue |
  Select-Object FullName, @{n='SizeGB';e={[math]::Round($_.Length/1GB,2)}}, LastWriteTime
Get-Item "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx" -ErrorAction SilentlyContinue |
  Select-Object FullName, @{n='SizeGB';e={[math]::Round($_.Length/1GB,2)}}, LastWriteTime
Get-ChildItem "${drive}:\DockerDesktopWSL" -Recurse -Filter *.vhdx -ErrorAction SilentlyContinue |
  Select-Object FullName, @{n='SizeGB';e={[math]::Round($_.Length/1GB,2)}}
```

### 1-6. Docker 프로세스 (완전 종료 확인)

```powershell
Get-Process | Where-Object { $_.Name -eq 'Docker Desktop' -or $_.Name -like 'com.docker.*' -or $_.Name -eq 'vpnkit' } |
  Select-Object Name, Id, StartTime
```

<a id="settings-store"></a>
## 2. `settings-store.json` 권장 옵션 표

- 경로: `%APPDATA%\Docker\settings-store.json` (Docker Desktop 4.35+). 4.34 이하 구버전은 `%APPDATA%\Docker\settings.json`.
- 새 형식은 PascalCase 키를 쓰고, 읽을 때는 대소문자를 구분하지 않는다([docker/docs PR #21003](https://github.com/docker/docs/pull/21003)). 구버전 `settings.json`의 camelCase 키와 섞여도 스크립트가 중복 키 없이 기존 키 이름을 유지한다.
- **WSL 2 모드의 CPU·RAM·Swap 제한은 이 파일에 없다.** [§3 `.wslconfig`](#wslconfig)에서 설정한다.
- 공식 문서는 `settings-store.json` 전체 키 목록을 제공하지 않는다([docker/docs #23706](https://github.com/docker/docs/issues/23706)). 그래서 "공식 확인"은 설정 이름·기본값을, "비공식"은 커뮤니티·실측에서 관찰된 파일 키 이름을 뜻한다.

| 키 | 권장값 | 이유 | 기본값 / 주의 | 근거 구분 |
| --- | --- | --- | --- | --- |
| `CustomWslDistroDir` | `<DRIVE>:\DockerDesktopWSL` (실제 드라이브) | WSL 2 엔진의 디스크 이미지 루트. 그 아래 `disk\docker_data.vhdx`, `main\ext4.vhdx`가 놓인다 | 기본 `""` → `%LOCALAPPDATA%\Docker\wsl`. **값만 바꿔도 기존 `.vhdx`는 자동 이동하지 않는다.** [§5](#move-vhdx) 절차가 필요하다. 실측(4.99.0)에서는 GUI 이동·저장 뒤 `DataFolder`와 함께 같은 최종 폴더로 기록됐다 | 비공식(키 이름). UI의 Disk image location 설정이 이 키를 쓴다는 커뮤니티 보고(4.83·4.95) + 4.99.0 실측 |
| `DataFolder` | WSL 2 실측(4.99.0)에서는 GUI 이동 시 `CustomWslDistroDir`와 같은 최종 폴더로 함께 기록된다. Hyper-V·구형 VM 데이터 폴더용 | Hyper-V 백엔드의 VM 디스크 위치. WSL 2 실측(4.99.0)에서는 Disk image location 이동 뒤 `CustomWslDistroDir`와 함께 같은 최종 폴더(`<DRIVE>:\DockerDesktopWSL`)로 기록됐다 | Hyper-V 기본 `%ProgramData%\DockerDesktop\vm-data`. WSL 2 실측에서는 두 키가 같은 값이었다 | 비공식(키 이름). 커뮤니티 보고 + 4.99.0 실측 |
| `UseResourceSaver` | `true` | 유휴 시 Docker 엔진을 멈춰 CPU·메모리를 아낀다 | 공식: Resource Saver는 기본 활성화. Windows WSL에서는 엔진만 일시정지해 **메모리는 줄지 않는다**(→ `.wslconfig autoMemoryReclaim`). WSL integration을 켜면 계속 활동 중으로 본다 | UI 설정·기본값 공식, 키 이름 비공식 |
| `AutoStart` | `false` (부팅 즉시 쓸 때만 `true`) | 로그인 시 자동 시작을 꺼서 외장 드라이브 준비 전 기동을 막는다 | 공식 기본값 Disabled | UI 설정·기본값 공식, 키 이름 비공식 |
| `AnalyticsEnabled` | `false` (사용 통계 전송을 원치 않을 때) | 로컬 사용 통계·충돌 보고서 전송 중지 | 공식 기본값 Enabled. 공식 Settings reference의 JSON 키는 `analyticsEnabled`(camelCase, `admin-settings.json` 기준) | UI 설정·기본값 공식, settings-store 표기 비공식 |
| `UseContainerdSnapshotter` | `true` (기본 유지) | containerd 이미지 저장소 사용. 공식 기본값 Enabled. 멀티플랫폼 이미지·attestation 지원 | classic 저장소와 별도 유지. 전환하면 비활성 저장소의 이미지·컨테이너는 디스크에 남지만 보이지 않고 다시 전환하면 돌아온다 | UI 설정·기본값·동작 공식, 키 이름 비공식 |
| `WslEngineEnabled` | `true` (Windows + WSL 2일 때) | Hyper-V 대신 WSL 2 백엔드 사용 | 공식 표 기본값 Disabled. 단 WSL 2 지원 PC에서는 설치 시 기본 켜짐이고 화면에 보이지 않을 수 있다. 공식 `admin-settings.json` 키는 `wslEngineEnabled` | UI·기본값 공식, settings-store 표기 비공식 |
| `DisplayRestartDialog` | `true` (기본 유지) | 다시 시작 확인 대화상자 유지 | 공식 문서의 대응 UI 항목·기본값은 **확인 안 함**(커뮤니티 dump에서 기본 `true`) | 비공식 |

**표에 넣지 않은 키**: 공식 문서에서 의미·기본값을 확인하지 못한 키와 추정 키는 넣지 않았다. Docker Desktop UI에서 설정을 바꾸면 프로그램이 파일에 키를 추가·정규화하므로, 적용 전 백업을 남기고 [§1-2](#preflight)로 키 표기를 확인한다. 4.99.0 실측에서는 `SettingsVersion: 48`이 함께 보였고, GUI로 Disk image location을 옮긴 뒤 `DataFolder`와 `CustomWslDistroDir`가 같은 최종 폴더를 가리켰다. 두 키 중 하나만 옛 값으로 남지 않도록 [§1-2](#preflight)로 둘 다 확인한다.

- BOM 주의: Docker Desktop 4.93.0 이전 버전은 UTF-8 BOM이 붙은 `settings-store.json`에서 시작 크래시(exit code 151)가 날 수 있었다([release notes 4.93.0](https://docs.docker.com/desktop/release-notes/#4930)). Windows PowerShell 5.1의 `Set-Content -Encoding UTF8`/`Out-File`은 BOM을 붙이므로, 이 플레이북 스크립트(UTF-8 BOM 없음)나 BOM 없는 편집기를 쓴다.
- 설정 파일은 Docker Desktop이 실행 중일 때 메모리의 값으로 덮어쓸 수 있다. **Docker Desktop을 완전히 종료한 상태에서 바꾼다.**

<a id="wslconfig"></a>
## 3. `.wslconfig` 권장 옵션 표 (32GB RAM 기준)

- 경로: `%USERPROFILE%\.wslconfig`. Microsoft Learn에 따르면 이 파일은 기본적으로 없고, `%UserProfile%` 아래에 직접 만든다.
- 전역 WSL 2 설정이다. `wsl.conf`(`/etc/wsl.conf`, 배포판별)와 다르다.
- Microsoft는 가능하면 WSL Settings 앱으로 설정하라고 권고한다. 파일을 직접 쓸 때는 형식이 깨지면 WSL이 파일 전체를 무시하고 기본값으로 시작한다는 점에 주의한다.
- 변경은 `wsl --shutdown` 후 다시 시작할 때 반영된다. `wsl --list --running`이 비어 있음을 확인한다.

| 섹션·키 | 32GB RAM 예시 | 이유 | 기본값 / 주의 | 근거 |
| --- | --- | --- | --- | --- |
| `[wsl2] memory` | `16GB` | WSL 2 유틸리티 VM의 RAM 상한. **Docker Desktop WSL 2 모드에서 RAM 제한은 이 값으로 한다** | Microsoft 기본값: Windows 전체 RAM의 50%. 너무 작으면 이미지 빌드·컨테이너가 OOM으로 실패한다 | MS Learn, Docker Docs |
| `[wsl2] swap` | `4GB` | 메모리 상한을 넘을 때 쓸 디스크 스왑. memory의 25%를 권장 | Microsoft 기본값: memory의 25%(GB 올림). `0`이면 swap 파일을 만들지 않는다 | MS Learn |
| `[wsl2] processors` (선택) | `8` (논리 프로세서의 절반 예시) | WSL 2 VM에 줄 논리 프로세서 수 상한 | Microsoft 기본값: Windows와 같은 수. 생략하면 기본값 | MS Learn |
| `[experimental] autoMemoryReclaim` | `gradual` | 컨테이너 빌드 뒤 Linux 페이지 캐시가 Windows RAM을 붙잡는 것을 천천히 자동 회수 | Microsoft 기본값 `dropCache`(즉시 회수). 값 `disabled`/`gradual`/`dropCache`. Docker Docs는 WSL 1.3.10+ 실험 기능으로 권장 | MS Learn, Docker WSL·Resource Saver Docs |

- Docker Docs의 CPU limit·Memory limit·Swap 설정 표는 플랫폼을 **Mac, Linux, Windows Hyper-V**로 적고, "In WSL 2 mode, configure memory, CPU, and swap limits on the WSL 2 utility VM."이라고 명시한다. WSL 2 모드에서는 `settings-store.json`이 아니라 이 `.wslconfig`를 쓴다.
- RAM에 맞춰 값을 계산하는 PowerShell 한 줄:

```powershell
$ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
"RAM=${ramGb}GB -> memory=$([math]::Round($ramGb/2))GB, swap=$([math]::Max(1,[math]::Round($ramGb/8)))GB"
```

- 복사용 템플릿: [`templates/wslconfig.example`](templates/wslconfig.example)
- 적용 뒤 `.wslconfig` 값이 반영됐는지 보는 명령: `wsl --shutdown` → `wsl --list --running`(비어 있음) → Docker Desktop 시작 → `docker info --format '{{.MemTotal}}'`로 보고되는 총 메모리를 이전과 비교한다(약 `16GB`면 16GiB 부근 값이 나온다).

<a id="apply-script"></a>
## 4. 패치 스크립트 사용법 (`scripts/apply_docker_config.py`)

Python 3 표준 라이브러리만 쓴다. 기본은 **dry-run(쓰기 없음)**이고 `--apply`를 줬을 때만 백업 후 쓴다.

```powershell
# 이 폴더(ai\playbooks\docker-windows-config)에서 실행
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
python scripts\apply_docker_config.py `
  --patch-json templates\settings-patch.example.json `
  --target-dir "${drive}:\DockerDesktopWSL" `
  --memory-gb 16 --swap-gb 4 --auto-memory-reclaim gradual
# 출력(변경 계획)을 먼저 보고, 문제없으면 같은 명령 끝에 --apply 를 붙인다
python scripts\apply_docker_config.py `
  --patch-json templates\settings-patch.example.json `
  --target-dir "${drive}:\DockerDesktopWSL" `
  --memory-gb 16 --swap-gb 4 --auto-memory-reclaim gradual --apply
```

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--settings-path` | `%APPDATA%\Docker\settings-store.json` | 4.34 이하면 `--settings-path "$env:APPDATA\Docker\settings.json"` |
| `--wslconfig-path` | `%USERPROFILE%\.wslconfig` | 없으면 새로 만든다 |
| `--patch-json` | 없음 | `settings-store.json`에 병합할 최상위 키의 JSON 객체. [`templates/settings-patch.example.json`](templates/settings-patch.example.json) |
| `--target-dir` | 없음 | 디스크 이미지 루트 폴더. 절대 Windows 경로(드라이브 문자)만 허용. 예: `<DRIVE>:\DockerDesktopWSL` |
| `--target-key` | `CustomWslDistroDir` | `--target-dir`를 기록할 키. Hyper-V·구형은 `DataFolder` |
| `--memory-gb` | 없음 | `.wslconfig [wsl2] memory` 값(GB, 0보다 큼, 1024 이하) |
| `--swap-gb` | 없음 | `.wslconfig [wsl2] swap` 값(GB, 0 이상. `0`이면 swap 비활성화) |
| `--auto-memory-reclaim` | 없음 | `.wslconfig [experimental] autoMemoryReclaim` 값: `disabled` / `gradual` / `dropCache` |
| `--apply` | 꺼짐 | 실제로 백업하고 쓴다 |
| `--dry-run` | 켜짐 | 쓰기 없음을 명시한다(`--apply`와 함께 쓸 수 없음) |

동작 규칙:

1. **지정한 키만 병합**한다. `--patch-json`에 없는 기존 키와 값은 그대로 둔다. 기존 키와 대소문자만 다른 요청 키는 기존 키 이름을 유지한 채 값만 바꿔 중복 키를 만들지 않는다.
2. 값을 바꾸는 기존 파일은 쓰기 전 `<파일>.bak.<YYYYMMDD-HHMMSS>`로 백업한다(파일 이름 예: `settings-store.json.bak.20261223-184700`). 파일이 없던 `.wslconfig`는 새로 만들 뿐 백업 대상이 아니다.
3. **멱등**이다. 같은 명령을 다시 실행하면 `변경 없음`으로 끝나고 파일·백업을 건드리지 않는다.
4. UTF-8 **BOM 없음**으로 쓴다(입력에 BOM이 있어도 읽고 정리한다). 임시 파일에 쓴 뒤 `os.replace`로 교체한다.
5. `settings-store.json`이 없으면 만들지 않고 종료 코드 2로 멈춘다. Docker Desktop을 한 번 실행했는지, 구버전이라 `settings.json`인지 점검한다.
6. `--target-dir`는 상대 경로, 드라이브 없는 경로, UNC(`\\server\share`), 드라이브 루트(`D:\`), `.`/`..` 요소, `<DRIVE>` 플레이스홀더, 사용할 수 없는 문자를 거부한다(종료 코드 2). `--patch-json` 안의 `CustomWslDistroDir`/`DataFolder` 값도 같은 검증을 한다(빈 문자열 `""`은 기본 위치로 되돌리는 값이라 허용).
7. 변경할 항목이 하나도 없으면 사용법 오류(종료 코드 2)로 멈춘다.
8. 종료 코드: `0` 정상(변경 없음 포함), `2` 입력·검증 오류, `3` 백업·쓰기 오류 또는 비지원 OS(Windows에서만 동작, 문구로 구분).
9. 실측(`4.99.0`)에서 GUI Disk image location 이동은 `DataFolder`와 `CustomWslDistroDir`를 같은 최종 폴더로 함께 기록했다. B안에서 스크립트로 두 키를 맞추려면 `--target-key CustomWslDistroDir`와 `--target-key DataFolder`를 차례로 실행하거나 `--patch-json`에 `DataFolder`를 넣는다(둘 다 같은 경로 검증을 거친다).

- 이 스크립트는 `settings-store.json`의 경로 값만 바꾼다. **기존 `.vhdx`를 옮기지 않는다.** 기존 데이터 이동은 [§5](#move-vhdx)이다.

<a id="move-vhdx"></a>
## 5. 기존 `.vhdx` 안전 이동 절차

### 먼저 알아둘 것

- `CustomWslDistroDir`/`DataFolder`를 직접 고치는 것만으로는 **기존 `.vhdx`가 자동 이동하지 않는다**. WSL에 이미 등록된 `docker-desktop` 배포판은 예전 경로를 계속 볼 수 있고, 디스크가 두 곳에 있으면 같은 UUID로 충돌할 수 있다(커뮤니티 보고 [desktop-feedback #550](https://github.com/docker/desktop-feedback/issues/550), [forums 151938](https://forums.docker.com/t/docker-fails-to-change-the-disk-image-location/151938)).
- **A안(권장): Docker Desktop UI의 Disk image location.** 공식 지원 경로이고, Docker가 엔진을 멈추고 디스크를 복사·이동한 뒤 재시작한다. 4.32.0에 다른 드라이브 이동이 들어왔고 4.92.0에 다른 드라이브 이동 실패가 수정됐다([release notes](https://docs.docker.com/desktop/release-notes/)). 4.103 계열이면 우선 A안을 쓴다.
- **B안(수동): 설정 파일 + 파일 복사.** A안이 "Failed to apply settings" 등으로 실패하거나, 스크립트로 재현 가능한 절차가 필요할 때 쓴다. 순서를 지키고 원본을 검증 전까지 남겨 둔다.

### A안: UI로 이동 (권장)

1. 실행 중 컨테이너를 멈춘다(`docker ps`에서 확인, 필요하면 `docker stop`).
2. 대상 드라이브가 로컬 **NTFS**이고 여유 공간이 `docker_data.vhdx` 크기 이상인지 [§1-4](#preflight)·[§1-5](#preflight)로 점검한다.
3. Docker Desktop → Settings → Resources → Advanced → **Disk image location** → Browse → 최종 폴더(`<DRIVE>:\DockerDesktopWSL`) 선택 → **Apply & restart**.
4. Docker가 다시 올라오면 [아래 검증 명령](#verify-after-move)으로 이미지·볼륨·새 경로를 확인한다.
5. 최종 폴더 이름은 처음부터 확정해 고른다. 이동 뒤에는 Docker가 경로를 잡고 있어 폴더 이름을 손으로 바꾸기 어렵다(커뮤니티 보고).

### B안: 수동 이동 (설정 파일 + `.vhdx` 복사)

> ⚠️ Docker Desktop이나 WSL이 실행 중일 때 `.vhdx`를 복사하면 손상될 수 있다. 아래 1–2단계를 반드시 지킨다. 원본 `docker_data.vhdx`는 검증이 끝날 때까지 **복사만 하고 지우지 않는다**.

**0) 이동 전 점검**

```powershell
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
docker ps --format 'table {{.ID}}\t{{.Names}}\t{{.Status}}'
$src = "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx"
$dstRoot = "${drive}:\DockerDesktopWSL"
$srcGb = (Get-Item $src).Length / 1GB
$freeGb = (Get-Volume -DriveLetter ($dstRoot[0])).SizeRemaining / 1GB
"{0:N2}GB (source), {1:N2}GB (free on target)" -f $srcGb, $freeGb
(Get-Volume -DriveLetter ($dstRoot[0])).FileSystem   # NTFS 여야 한다
wsl --list --verbose                               # docker-desktop 이 Stopped 인지
```

**1) Docker Desktop 완전 종료**

트레이 아이콘 → **Quit Docker Desktop**. 아래 출력이 비어 있을 때만 다음으로 넘어간다.

```powershell
Get-Process | Where-Object { $_.Name -eq 'Docker Desktop' -or $_.Name -like 'com.docker.*' -or $_.Name -eq 'vpnkit' } |
  Select-Object Name, Id
# 남아 있으면 종료한다
Get-Process | Where-Object { $_.Name -eq 'Docker Desktop' -or $_.Name -like 'com.docker.*' -or $_.Name -eq 'vpnkit' } |
  Stop-Process -Force
```

**2) WSL 종료와 실행 중 배포판 없음 확인**

```powershell
wsl --shutdown
wsl --list --running     # 실행 중인 배포판이 없어야 한다
wsl --list --verbose     # docker-desktop 이 Stopped 인지
```

**3) 설정 파일 백업**

```powershell
$ts = Get-Date -Format 'yyyyMMdd-HHmmss'
$settings = "$env:APPDATA\Docker\settings-store.json"
Copy-Item $settings "$settings.bak.$ts"
if (Test-Path "$env:USERPROFILE\.wslconfig") {
  Copy-Item "$env:USERPROFILE\.wslconfig" "$env:USERPROFILE\.wslconfig.bak.$ts"
}
"백업 시각: $ts"
```

**4) 데이터 디스크 복사 (원본은 백업으로 남긴다)**

```powershell
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
$src = "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx"
$dstDir = "${drive}:\DockerDesktopWSL\disk"
New-Item -ItemType Directory -Force $dstDir | Out-Null
Copy-Item $src (Join-Path $dstDir 'docker_data.vhdx')
Get-Item $src, (Join-Path $dstDir 'docker_data.vhdx') | Select-Object FullName, Length, LastWriteTime
```

두 파일의 `Length`가 같아야 한다. 다르면 다시 복사한다. 외장 HDD는 복사에 시간이 걸린다.

**5) 이전 디스크 마운트 해제와 상태 없는 `docker-desktop` 배포판 등록 해제**

```powershell
wsl --unmount "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx"
wsl --unregister docker-desktop
```

- `wsl --unregister docker-desktop`는 상태가 없는 `main\ext4.vhdx` 배포판만 지운다. **`disk\docker_data.vhdx`는 지우지 않는다**(Docker 직원 설명, [for-win #14126](https://github.com/docker/for-win/issues/14126)). 이 배포판이 그새 없어졌으면 오류가 나도 정상이다(Docker Desktop이 시작할 때 다시 만든다).
- `wsl --list --verbose`에 `docker-desktop-data`가 보이면 구버전(4.46 무렵 이전) 구조다. 그 배포판을 `wsl --unregister`하면 데이터 `.vhdx`가 삭제되므로 **하지 말고** A안을 쓰거나 별도 절차를 쓴다.
- `--unmount`가 "not mounted" 오류를 내도 다음 단계로 넘어가면 된다. 환경 변수 확장이 안 되면 `$env:LOCALAPPDATA`를 실제 경로로 풀어 쓴다. 중요한 것은 예전 `docker_data.vhdx`와 새 복사본이 동시에 마운트된 상태로 두지 않는 것이다.

**6) 설정 파일에 새 경로 기록**

```powershell
# ai\playbooks\docker-windows-config 폴더에서 실행한다.
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
# 먼저 dry-run
python scripts\apply_docker_config.py --target-dir "${drive}:\DockerDesktopWSL"
# 출력 확인 후 적용 (settings-store.json 백업은 스크립트가 다시 만든다)
python scripts\apply_docker_config.py --target-dir "${drive}:\DockerDesktopWSL" --apply
```

- 기본으로 `CustomWslDistroDir`에 기록한다(WSL 2). Hyper-V·구형은 `--target-key DataFolder`.
- 구버전 `settings.json`이면 `--settings-path "$env:APPDATA\Docker\settings.json"`.
- `.wslconfig`도 함께 바꾸려면 `--memory-gb`, `--swap-gb`, `--auto-memory-reclaim`을 붙인다.

**7) 재기동과 검증**

```powershell
$drive = '<DRIVE>'   # 실제 대상 드라이브 문자로 바꾼다(예: 'F')
Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
# Docker 엔진이 Running 이 될 때까지 기다린 뒤 실행
docker version
docker info --format 'DockerRootDir={{.DockerRootDir}} Server={{.ServerVersion}} OSType={{.OSType}}'
docker system df
docker images
docker volume ls
Get-ChildItem "${drive}:\DockerDesktopWSL" -Recurse -Filter *.vhdx | Select-Object FullName, Length, LastWriteTime
Get-Item "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx" | Select-Object FullName, Length, LastWriteTime
$s = Get-Content "$env:APPDATA\Docker\settings-store.json" -Raw | ConvertFrom-Json
$s.CustomWslDistroDir
```

<a id="verify-after-move"></a>
**정상 기준**

| 확인 | 기대 |
| --- | --- |
| `docker images`, `docker volume ls`, `docker system df` | 이동 전과 같은 이미지·볼륨·사용량이 보인다 |
| `<DRIVE>:\DockerDesktopWSL\disk\docker_data.vhdx` | 존재하고 `LastWriteTime`이 Docker 기동 뒤 갱신된다 |
| `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx` (원본) | 남아 있지만 `LastWriteTime`이 더 이상 바뀌지 않는다 |
| `settings-store.json`의 `CustomWslDistroDir` | `<DRIVE>:\DockerDesktopWSL` |
| `HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss`의 `docker-desktop` BasePath | 새 드라이브 아래 `main` |
| 예전 경로가 계속 갱신되거나 엔진이 안 뜸 | **롤백**한다 |

검증이 끝나고 며칠 정상이라면 예전 `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`(또는 새 경로에서 쓰지 않는 복사본)를 직접 정리한다. 삭제는 되돌릴 수 없으므로 백업 확인 뒤 수동으로 한다.

### 롤백 절차 (B안을 되돌릴 때)

```powershell
# 1) 완전 종료
Get-Process | Where-Object { $_.Name -eq 'Docker Desktop' -or $_.Name -like 'com.docker.*' -or $_.Name -eq 'vpnkit' } |
  Stop-Process -Force
wsl --shutdown
wsl --unregister docker-desktop

# 2) 설정 복원 (아래 $ts 는 3단계에서 출력한 값을 넣는다)
$ts = '<백업 시각 yyyyMMdd-HHmmss>'
Copy-Item "$env:APPDATA\Docker\settings-store.json.bak.$ts" "$env:APPDATA\Docker\settings-store.json" -Force
if (Test-Path "$env:USERPROFILE\.wslconfig.bak.$ts") {
  Copy-Item "$env:USERPROFILE\.wslconfig.bak.$ts" "$env:USERPROFILE\.wslconfig" -Force
}

# 3) 원본 vhdx 가 원래 위치에 그대로 있는지 (B안은 복사만 했으므로 남아 있어야 한다)
Get-Item "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx" | Select-Object FullName, Length, LastWriteTime
```

원본이 없으면 옮겨 둔 `<DRIVE>:\DockerDesktopWSL\disk\docker_data.vhdx`를 원래 위치로 복사한 뒤(원본을 복사했다면 그대로 유지) `wsl --unmount`로 새 경로 마운트를 해제하고 Docker Desktop을 시작한다. 그 뒤 [정상 기준](#verify-after-move) 표로 확인한다.

<a id="reclaim-vhdx"></a>
### 이미지 삭제 뒤 `.vhdx` 크기 회수 (`diskpart compact vdisk`)

이미지·컨테이너를 지워도 `.vhdx` 파일 크기는 즉시 줄지 않는다(실측, Docker Desktop `4.99.0`). 실제 크기를 회수하는 순서는 다음과 같다.

1. `docker system df`로 각 항목의 `RECLAIMABLE`을 확인한다.
2. `docker system prune -a`로 중지된 컨테이너·사용하지 않는 이미지·네트워크·빌드 캐시를 정리한다. 사용하지 않는 이미지도 지워지므로 필요한 이미지는 먼저 확인한다.
3. Docker Desktop을 완전히 종료하고 `wsl --shutdown`을 실행한다. `wsl --list --running`이 비어 있어야 한다.
4. 관리자 권한 PowerShell에서 `diskpart`로 `.vhdx`를 읽기 전용 연결한 뒤 압축한다.

```powershell
docker system df
docker system prune -a
wsl --shutdown
wsl --list --running     # 비어 있어야 한다

# 관리자 권한 PowerShell에서 실행
$script = @"
select vdisk file="<DRIVE>:\DockerDesktopWSL\disk\docker_data.vhdx"
attach vdisk readonly
compact vdisk
detach vdisk
exit
"@
$script | diskpart
Get-Item "<DRIVE>:\DockerDesktopWSL\disk\docker_data.vhdx" | Select-Object FullName, Length
```

- `main\ext4.vhdx`도 크기를 줄이려면 같은 방식으로 `select vdisk file="<DRIVE>:\DockerDesktopWSL\main\ext4.vhdx"`를 쓴다.
- 압축 전에 Docker Desktop과 WSL이 완전히 종료돼 있어야 한다.

### 외장 HDD 주의사항

- **NTFS 로컬 볼륨**만 쓴다. exFAT/FAT32, 네트워크 공유, OneDrive 같은 클라우드 동기화 폴더는 `.vhdx`에 부적합하다. `Get-Volume -DriveLetter <DRIVE> | Select FileSystem`(`<DRIVE>`는 실제 드라이브 문자)로 NTFS를 확인한다.
- **분리 전 반드시 종료**: Docker Desktop Quit → `wsl --shutdown` → `wsl --list --running`이 비어 있음 → Windows의 하드웨어 안전 제거. WSL이 디스크를 마운트한 채 USB를 뽑으면 `.vhdx`가 손상되거나 마운트가 남는다.
- HDD는 SSD보다 랜덤 I/O가 크게 느리다. 컨테이너 시작·이미지 빌드·`docker compose up`이 느려지므로 빌드용으로는 SSD를 권장한다.
- 외장 드라이브 문자는 바뀔 수 있다. Docker는 절대 경로를 저장하므로 드라이브 문자를 고정하거나, 바뀌면 설정을 다시 고친다.
- USB 절전·슬립으로 드라이브가 끊기면 엔진이 죽는다. 전원 설정에서 USB 선택적 절전을 끄고, BitLocker를 쓰면 Docker 시작 전에 잠금을 해제한다.
- 외장 HDD를 데이터 위치로 쓰면 `AutoStart`를 `false`로 두어 Windows 로그인 직후 드라이브 준비 전에 Docker가 뜨는 일을 막는다.

<a id="troubleshooting"></a>
## 6. 자주 막히는 곳

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| `settings.json`이 없다 | Docker Desktop 4.35+는 `settings-store.json`으로 개명됐다 | [§1-2](#preflight)로 두 경로를 모두 확인한다 |
| `settings-store.json`을 고쳤는데 디스크가 안 옮겨지고 C:를 계속 쓴다 | 설정 값만 바꾸면 등록된 `docker-desktop` 배포판과 기존 `.vhdx`가 그대로 남는다 | A안(UI Disk image location) 또는 B안(완전 종료 → 이동 → 재등록) 절차를 쓴다 |
| 이미지를 지웠는데 `.vhdx` 크기가 그대로다 | `.vhdx`는 삭제된 블록을 스스로 줄이지 않는다 | `docker system df`로 `RECLAIMABLE` 확인 → `docker system prune -a` → `wsl --shutdown` → `diskpart compact vdisk`([회수 절차](#reclaim-vhdx)) |
| WSL 메모리가 제한되지 않는다 | WSL 2 제한은 `settings-store.json`이 아니라 `.wslconfig`에 있다 | [§3](#wslconfig)을 적용하고 `wsl --shutdown` 후 재시작한다 |
| 이미지 빌드·컨테이너가 OOM으로 죽는다 | `.wslconfig memory`가 너무 작다 | memory를 늘리거나 기본값(호스트 RAM의 50%)을 쓴다 |
| Docker Desktop이 시작되지 않고 exit code 151 등이 난다 | `settings-store.json`·`daemon.json`이 UTF-8 BOM으로 저장됐을 수 있다 | BOM 없는 UTF-8로 다시 저장한다(스크립트 사용). 4.93.0 이상으로 업데이트한다 |
| Disk image location 이동이 "Failed to apply settings"·robocopy 오류로 실패한다 | 4.92.0 이전의 다른 드라이브 이동 버그 등 | 4.92.0 이상(가급적 최신)으로 업데이트하거나 B안을 쓴다 |
| 외장 드라이브를 뽑은 뒤 엔진이 죽는다 | WSL이 마운트한 `.vhdx`가 사라짐 | 드라이브를 같은 문자로 다시 연결하거나 [롤백 절차](#move-vhdx)로 되돌린다 |
| `wsl --list -v`에 `docker-desktop-data`가 보인다 | 구버전(4.46 무렵 이전) 아키텍처 | `wsl --unregister docker-desktop-data`는 데이터를 지우므로 하지 말고 A안을 쓰거나 `wsl --export`/`--import` 절차를 검토한다 |
| Resource Saver가 동작하지 않는다 | WSL integration을 켜면 계속 활동 중으로 본다 | 공식 동작. CPU 절감은 Resource Saver, 메모리 회수는 `autoMemoryReclaim` |
| 컨테이너를 지워도 Windows 메모리가 안 비운다 | WSL Linux 페이지 캐시가 붙잡고 있고, WSL의 Resource Saver는 메모리를 줄이지 않는다 | `.wslconfig`에 `autoMemoryReclaim=gradual`을 넣고 `wsl --shutdown` |
| `.wslconfig`를 고쳤는데 값이 안 바뀐다 | WSL VM이 아직 실행 중이거나 파일 형식이 깨졌다 | `wsl --shutdown` 후 재시작. 형식이 깨진 파일은 WSL이 통째로 무시한다 |

<a id="files"></a>
## 7. 구성 파일과 재현 검증

| 파일 | 역할 |
| --- | --- |
| [`README.md`](README.md) | 진입점: 근거, 사전 점검 CLI, 두 설정 표, 적용·이동·롤백 절차, 문제 해결 |
| [`scripts/apply_docker_config.py`](scripts/apply_docker_config.py) | `settings-store.json` 키 병합과 `.wslconfig` 갱신. dry-run 기본, `.bak.<timestamp>` 백업, 멱등, 위험 경로 거부, UTF-8 BOM 없음 |
| [`scripts/test_apply_docker_config.py`](scripts/test_apply_docker_config.py) | `unittest` 17개: dry-run 무변경, 백업 생성, 기존 키 보존, 대소문자 키 병합, 멱등성, `.wslconfig` 생성·갱신, 잘못된 경로·수치·JSON 거부, BOM 처리 |
| [`templates/wslconfig.example`](templates/wslconfig.example) | 32GB RAM 기준 `.wslconfig` 복사용 템플릿 |
| [`templates/settings-patch.example.json`](templates/settings-patch.example.json) | `settings-store.json` 병합용 키 템플릿(비밀값·개인 경로 없음) |
| [`.gitignore`](.gitignore) | 이 폴더의 `__pycache__`·`*.pyc` 커밋 방지 |

재현 검증 명령(저장소 루트에서):

```bash
python3 -m unittest discover -s ai/playbooks/docker-windows-config/scripts -p "test_*.py" -v
bash ai/tests/run.sh
bash ai/scripts/check-allowed-paths.sh origin/main
git diff --cached --check
```

- `ai/tests/run.sh`는 저장소 스크립트 검증 전용이고, 이 플레이북의 Python 테스트는 저장소 CI(`til-verify`)가 자동으로 실행하지 않는다. 로컬·수동으로 위 명령을 실행한다.
- 테스트는 임시 폴더에서 실행하며 실제 Windows·WSL·Docker Desktop을 호출하지 않는다.

<a id="limits"></a>
## 8. 확인 안 함 · 한계

- **Windows 실측 범위.** Docker Desktop `4.99.0`(WSL 2 백엔드, Windows 11, 32GB RAM)에서 Disk image location 이동 후 `settings-store.json`·레지스트리(`Lxss`)·`.vhdx` 생성 위치를 확인한 결과를 [§0-1](#measured)에 일반화해 적었다. 스크립트 자체는 Linux 임시 폴더에서 Windows 경로 문자열과 임시 파일로만 검증했고, Windows에서 스크립트를 직접 실행하거나 다른 버전(4.103.0 등)·외장 HDD에서 이동을 재현하지는 않았다.
- `settings-store.json`의 파일 키 이름(`DataFolder`, `CustomWslDistroDir`, `UseResourceSaver`, `AutoStart`, `AnalyticsEnabled`, `UseContainerdSnapshotter`, `WslEngineEnabled`, `DisplayRestartDialog`)은 공식 문서에 없고 커뮤니티·실측에서 확인한 것이다(표의 "근거 구분" 열). Docker Desktop 버전이 바뀌면 키 이름·폴더 구조가 달라질 수 있으니 적용 전 [§1-2](#preflight)로 실제 파일을 확인한다.
- `DisplayRestartDialog`의 공식 대응 UI 항목과 기본값은 확인하지 못했다.
- WSL 2 엔진 디스크 키가 버전에 따라 `CustomWslDistroDir`(4.35.1·4.83·4.95 보고)와 `DataFolder`(Mac·Hyper-V 보고)로 다르게 언급된다. 4.99.0 실측에서는 GUI로 이동한 뒤 두 키가 같은 최종 폴더로 함께 기록됐다. 이 플레이북은 `CustomWslDistroDir`를 기본으로 하고 `--target-key DataFolder`와 `--patch-json` 병합을 함께 제공한다.
- Docker Desktop 공식 문서의 Settings reference는 `admin-settings.json` 키를 camelCase로 문서화하며, `settings-store.json`의 전체 키 목록은 공식 문서화되지 않았다.
- Docker Desktop 4.32.0 미만은 다른 드라이브 이동이 공식 지원되지 않고, 4.92.0 미만은 다른 드라이브 이동 실패 보고가 있다. 최신 버전(2026-12-23 기준 4.103.0)을 기준으로 정리했다.
- 공식 문서·커뮤니티 보고의 후보만 적었고, 확인하지 않은 키·경로·옵션을 추정으로 채우지 않았다.
