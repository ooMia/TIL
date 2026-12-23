# 협업 PoC 명령 기록 (환류용 템플릿)

Pickle (`dot`) ↔ Claude Duet(⊃ Claude Code) 1사이클에서 실제로 실행한 명령을 **익명화·환류 가능한 형태**로 남기는 공용 기록 템플릿이다. 목적은 같은 작업을 다시 실행(replay)할 수 있게 하고, 다음 사이클에서 같은 실패를 반복하지 않게 하는 것이다.

> 기록은 "무엇을·왜 돌렸고·결과가 어땠는지"만 남긴다. **비밀값·실제 IP·프로젝트 ID·계정명·개인 경로·도메인은 남기지 않는다.** 이 파일은 Draft PR 단계의 템플릿이며, 실제 실행 기록은 사이클을 진행하며 아래 표에 추가한다.

## 기록 원칙 (필수)

1. **익명화**: 모든 구체값을 플레이스홀더로 바꾼다 — `<NEW_VM_IP>`, `<PROJECT_ID>`, `<REGION>`, `<ZONE>`, `<VM_ZONE>`, `<VM_NAME>`, `<SSH_USER>`, `<HOST_ALIAS>`, `<KEY_NAME>`, `<SECRET_KEY_NAME>`, `<OWNER>/<REPO>`, `<PR_NUMBER>`, `<WORK_DRIVE>`, `<GATEWAY_DOMAIN>`, `$env:USERPROFILE`, `$env:USERNAME`.
2. **비밀값 0건**: PAT·토큰·비밀번호, SSH 개인키 원문, `--debug` 출력, 환경변수 전체 덤프는 기록하지 않는다.
3. **값 미출력 표시**: 출력에 값이 없더라도 이름·갱신 시각만 보는 명령에는 "(값 미출력)"을 적는다.
4. **실패도 남긴다**: 실패한 명령을 지우지 않고 상태를 `실패`로 두고 원인·배운 점을 적는다.
5. **상태는 하나만**: `통과`, `실패`, `보류`, `미실행` 중 하나만 쓴다.
6. **노출 시 대응**: 실제 값이 섞여 들어온 것을 발견하면 그 줄을 지우는 것으로 끝내지 않는다. 노출된 것이 비밀이면 노출 사실만 알리고 회전을 제안한다(회전·권한 변경은 승인 후).

## 기록 표

| 날짜(KST) | 주체 | 목적 | 익명화한 명령 | 결과 상태 | 배운 점 |
| --- | --- | --- | --- | --- | --- |
| YYYY-MM-DD HH:MM | pickle-dot / claude-duet / claude-code | 사전 점검 ① SSH 접속 | `ssh -o BatchMode=yes -i "$env:USERPROFILE\.ssh\<KEY_NAME>" <SSH_USER>@<NEW_VM_IP> "echo OK"` → `OK` | 통과 | 예시 행 — 실제 기록으로 교체한다 |
| 2026-12-23 21:53 | claude-code | ① OpenSSH 클라이언트·`.ssh\config` 권한 | `ssh -V` / `Get-Acl "$env:USERPROFILE\.ssh\config"` (주체를 현재 사용자·SYSTEM·Administrators·기타로 분류해 출력) | 통과 | Windows native OpenSSH 1개. `icacls`는 계정명이 출력돼 `Get-Acl` 분류로 대체했다 |
| 2026-12-23 21:54 | claude-code | ① 별칭 대상·`echo OK` 접속 | `ssh -G <HOST_ALIAS>` (대상 종류만 참/거짓) / `ssh -o BatchMode=yes -o ConnectTimeout=10 -o UpdateHostKeys=no <HOST_ALIAS> "echo OK"` | 보류 | `.ssh\config`의 유일한 구체 별칭이 VM이 아니라 Git 호스팅용이라 exit 1("Invalid command" 응답). VM용 Host 항목이 없어 VM 접속은 미검증 |
| 2026-12-23 21:53 | claude-code | ② `gh` 인증·권한·시크릿 이름 | `gh auth status` (스코프·토큰 종류만) / `gh api repos/<OWNER>/<REPO> --jq .permissions.admin` / `gh secret list --repo <OWNER>/<REPO> --json name,updatedAt` (값 미출력) | 통과 | OAuth 토큰, `repo`·`workflow` 스코프 포함, admin 권한. 필수 시크릿 4개 모두 이번 사이클에 갱신 |
| 2026-12-23 21:54 | claude-code | ② 활성 워크플로 확인 | `gh api repos/<OWNER>/<REPO>/actions/workflows --jq '.workflows[].path'` | 보류 | `deploy-one-gateway.yml`은 기본 브랜치에 없다. `workflow_dispatch`는 기본 브랜치 파일만 실행되므로 이 PR 병합 전에는 `dry_run=true` 호출 불가 |
| 2026-12-23 21:54 | claude-code | ② `Win-Secret-*.cmd` 인터페이스 | `Get-Content -LiteralPath '<WORK_DRIVE>:\scripts\Win-Secret-<NAME>.cmd'` 및 래퍼가 부르는 PowerShell 스크립트 (경로·식별자 가림, 실행 안 함) | 통과 | cmd는 PowerShell SecretManagement 스크립트를 부르는 래퍼. Read는 번호 선택형 대화 스크립트로 값을 평문 표시·클립보드 복사하며 목록·프롬프트가 섞여 **파이프 자동화에 쓸 수 없다**. Create·Update는 가림 입력, 파일 로그 코드 없음 |
| 2026-12-23 21:54 | claude-code | ③ `gcloud` PATH·인증·설정 | `Get-Command gcloud -All` / `gcloud auth list --format="value(status)"` / `gcloud config get-value <KEY>` (설정 여부만) / `gcloud compute instances list --format="csv[no-heading](zone.basename(),status)"` | 통과 | 이 세션에서는 PATH 문제 재현 안 됨(SDK는 사용자 PATH에만 등록). 활성 인증·project·region·zone 설정, VM 1개 RUNNING·기본 존 일치. 문제가 났던 터미널은 SDK 설치 전에 열려 이전 PATH를 쓴 것으로 추정(미확인) |
| 2026-12-23 21:53 | claude-code | ④ 작업 공간·Docker·GPU | `Test-Path -LiteralPath '<WORK_DRIVE>:\FDE\GPT-SoVITS'` / `docker version` / `docker compose version` / `nvidia-smi --query-gpu=name,driver_version --format=csv,noheader` | 통과 | 두 경로 True, Docker Client·Server 둘 다 응답, Compose 응답, GPU 드라이버 확인. 로컬 이미지 `mia/gpt-sovits` 확인·CUDA 비교는 미실행 |
| 2026-12-23 22:06 | claude-code | ① VM 별칭 검증 | `ssh -G <HOST_ALIAS>` (hostname=VM 외부 IP, identityfile=VM 메타데이터 키와 지문 일치 여부만 참/거짓) / `ssh-keygen -lf -` | 통과 | 리포 주인이 VM용 별칭을 추가. 같은 시각 로컬 실행기도 별칭을 추가해 중복이 생겼고, 실행기가 자기 블록만 지워 정리했다(쓰기 직전 다시 읽기 필요) |
| 2026-12-23 22:07 | claude-code | ① VM `echo OK` 재시험 | `ssh -o BatchMode=yes -o ConnectTimeout=10 -o UpdateHostKeys=no <HOST_ALIAS> "echo OK"` | 통과 | exit 0, stdout `OK`. 호스트 키는 known_hosts에 이미 있던 키와 일치(VM 게스트 속성이 꺼져 있어 GCP 쪽 지문과의 독립 대조는 못 함) |
| 2026-12-23 22:05 | claude-code | ④ 로컬 이미지·CUDA 호환 | `docker image inspect mia/gpt-sovits:local` (태그·생성일·크기, CUDA 관련 Env만) / `nvidia-smi` (CUDA Version 줄만) | 통과 | 이미지 존재(`latest` 태그 없음, 태그 명시 필요). 드라이버 지원 CUDA가 이미지 CUDA 이상이라 호환. 컨테이너 실행·pull 없음 |

## 1사이클 형식 예시 (실제 실행 결과가 아니다)

| 날짜(KST) | 주체 | 목적 | 익명화한 명령 | 결과 상태 | 배운 점 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-23 21:00 | claude-duet | ① OpenSSH `.ssh\config` 권한 확인 | `icacls "$env:USERPROFILE\.ssh\config"` (권한만 출력) | 통과 | 소유자가 현재 사용자, 상속 권한 없음 |
| 2026-12-23 21:02 | claude-code | ① `ed25519` 실제 접속 | `ssh -o BatchMode=yes -o ConnectTimeout=10 -i "$env:USERPROFILE\.ssh\<KEY_NAME>" <SSH_USER>@<NEW_VM_IP> "echo OK"` → `OK` | 통과 | passphrase 없음, 첫 접속 지문 대조 완료 |
| 2026-12-23 21:05 | claude-duet | ② `gh` 인증·시크릿 이름 확인 | `gh secret list --repo <OWNER>/<REPO> --json name,updatedAt` (값 미출력) | 통과 | 필요한 시크릿 이름 4개 확인 |
| 2026-12-23 21:07 | claude-code | ② `Win-Secret-*.cmd` 인터페이스 점검 | `Get-Content -LiteralPath '<WORK_DRIVE>:\scripts\Win-Secret-Read.cmd' -TotalCount 120` | 통과 | 인자는 비밀 이름 1개, 값은 표준출력 |
| 2026-12-23 21:09 | claude-duet | ② `GCP_GATEWAY_SSH_HOST` 최신화 | `& '<WORK_DRIVE>:\scripts\Win-Secret-Read.cmd' <SECRET_KEY_NAME> \| gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO>` (값 미출력) | 통과 | 갱신 시각이 방금으로 바뀐 것 확인 |
| 2026-12-23 21:12 | claude-code | ③ `gcloud` 설정 확인 | `gcloud config list` | 통과 | 기본 존과 VM 실제 존이 달라 `--zone=<VM_ZONE>` 명시 필요 |
| 2026-12-23 21:14 | claude-code | ④ 작업 공간·Docker 응답 | `Test-Path -LiteralPath '<WORK_DRIVE>:\FDE\GPT-SoVITS'` / `docker version` | 통과 | Client·Server 모두 표시 |
| 2026-12-23 21:20 | pickle-dot | 문서 정적 검증 | `python3 -m unittest discover -s ai/playbooks/agent-collab-poc/scripts -p "test_*.py" -v` | 통과 | 테스트 개수는 실행 결과로 적는다 |

## 금지 — 기록하거나 코드 블록에 넣지 않는 것

- 토큰을 화면에 출력하는 명령: `gh auth token`, `gcloud auth print-access-token`, `gcloud auth print-identity-token`
- 개인키 원문 읽기: `Get-Content "$env:USERPROFILE\.ssh\<KEY_NAME>"`
- 환경변수 전체 덤프: `Get-ChildItem Env:`, `set`
- 실제 값이 그대로 든 붙여넣기: IP, 프로젝트 ID, 계정명, 드라이브 문자 경로, 도메인, `--body`에 넣은 비밀값
- 비밀값 전달에 `--body` 사용: `gh secret set`은 표준입력(`|`)으로 값을 넘긴다
