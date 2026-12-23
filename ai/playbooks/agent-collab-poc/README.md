# Pickle × Claude Duet 로컬-원격 협업 PoC 플레이북 (Draft PR 왕복 1사이클)

Pickle (`dot`, 원격)과 Claude Duet(로컬 오케스트레이션, 하위 실행: Claude Code)이 **Draft PR 하나를 공용 작업실**로 두고, 사람이 중간에서 PowerShell을 복붙하던 병목을 없애는 협업 PoC의 절차를 모듈형으로 정리한 플레이북이다.

> 2026-12-23(KST) 작성한 **Draft PR 단계의 초안**이다(v1 기록 — v2에는 이미 `main`에 있는 플레이북이다). 이 PR 자체는 실제 배포·GCP·Cloudflare·비밀값 변경을 하지 않는다. 아래 명령은 로컬의 Claude Duet(⊃ Claude Code)이 사전 점검할 때 쓰는 복붙용 옵션이다. 실제 IP·프로젝트 ID·계정명·개인 경로·토큰은 0건이고 모두 플레이스홀더와 `$env:...` 환경변수만 쓴다.

## 작전 구조

```text
Pickle (dot)  ── 원격 · 리포 · 설계 · 검증 ──┐
       │  Draft PR = 공용 작업실              │  ← 1:1 협업
       │  ai/playbooks/agent-collab-poc/      │
       ▼                                      │
Claude Duet   ── 1:1 협업 · 로컬 오케스트레이션 ┘
       │  로컬 Windows 작업 지시 · 결과 취합
       ▼
Claude Code   ── Duet에 종속된 Windows native 로컬 실행기
```

| 구분 | 역할 | 하는 일 | 하지 않는 일 |
| --- | --- | --- | --- |
| **Pickle (`dot`)** | 원격 / 리포 / 설계 / 검증 | PR·이슈 작성, 설계·리뷰·문서, CI 검증, `ai/` 허용 경로 안의 브랜치 커밋, 테스트 실행, 사용자 선호 반영 | 로컬 파일·시크릿 직접 접근, Windows PowerShell·SSH·Docker 실행 |
| **Claude Duet** | 1:1 협업 / 로컬 오케스트레이션 | PR 구독, 로컬 Windows 실행 총괄, Claude Code에 작업 지시·프롬프트 작성, 결과를 비밀값 없이 PR 코멘트로 취합, Ready 전환 | Pickle의 `ai/` PR 브랜치를 합의 없이 덮어쓰기 |
| **Claude Code** | Duet에 종속된 Windows native 로컬 실행기 | Duet이 지시한 PowerShell·SSH·Docker·`gcloud`·`gh secret set` 실행, 결과를 Duet에 반환 | 독립 주체로 Pickle과 직접 협상하거나 PR에 따로 나서기 |
| **사람 (리포 주인)** | 방향·최종 결정 | 방향 설정, 승인 경계의 명시 승인, 에이전트가 막혔을 때의 **일시적 해결자** | 중간에서 모든 명령을 대신 실행 |

**협업 규칙**: Pickle은 **Claude Duet과 1:1로 소통**한다. Claude Code는 Duet에 작업 호출 권한이 있을 때 Duet이 직접 지시하는 **종속 실행기**로 취급하고, Pickle은 Claude Code와 별도 채널을 만들지 않는다. PR에 남는 협업 글은 TIL의 신분 표기 규칙(첫 줄 `agent: <id>`)을 따른다.

## 1사이클 PoC 범위 — `W-07` 마감용 최소 왕복

가장 쉬운 작업 1개를 골라 "Draft → 로컬 점검 → Ready → 역할 분담" 한 바퀴를 오류 0건으로 끝내는 것이 이번 PoC의 1사이클이다. 대상은 **`W-07` 마감**을 돕는 최소 왕복이다.

### 1사이클 체크리스트 (모두 "확인·준비"까지 — 실제 변경은 별도 승인 전 금지)

1. **로컬 SSH 접속 확인** — Windows에서 게이트웨이 VM으로 `ssh ... "echo OK"`를 실행해 stdout이 `OK`인지 확인한다(사전 점검 ①).
2. **`GCP_GATEWAY_SSH_HOST` 시크릿 최신화** — `gh secret list`는 **이름·갱신 시각만** 보고, 값은 터미널·로그·PR에 0건으로 유지한다. 값은 표준입력으로 `gh secret set GCP_GATEWAY_SSH_HOST --repo <OWNER>/<REPO>`에 넘긴다(사전 점검 ②).
3. **`deploy-one-gateway.yml` `dry_run=true` 호출 가능 상태 확보** — 워크플로가 기본 브랜치의 `.github/workflows/`에 있고, 필요한 시크릿 **이름**(`GCP_GATEWAY_REPO_TOKEN`, `GCP_GATEWAY_SSH_HOST`, `GCP_GATEWAY_SSH_USER`, `GCP_GATEWAY_SSH_PRIVATE_KEY`, 선택 `GCP_GATEWAY_SSH_PORT`)이 준비돼 Actions에서 `workflow_dispatch`의 `dry_run=true`를 선택할 수 있는 상태를 확인한다. 호출이 필요하더라도 **`dry_run=true`만** 허용한다.
   - 워크플로 파일을 `.github/workflows/`로 옮기는 활성화는 리포 주인의 몫이다(에이전트 앱 권한 밖). 이 PoC가 임의로 하지 않는다.
   - `workflow_dispatch`는 기본 브랜치(`main`)에 워크플로 파일이 있어야 실행 가능하므로, 실제 `dry_run=true` 호출은 해당 워크플로가 `main`에 병합된 뒤 수행한다(v1 기록: PR #83 또는 #85가 `.github/workflows/deploy-one-gateway.yml`을 포함했다. v2에서는 기본 브랜치에 그 워크플로가 있을 때만 유효하다).
   - `dry_run=true`는 체크아웃과 정적 검증만 하고 SSH 변경을 하지 않는다. `dry_run=false`(실제 SSH 동기화·`docker compose up -d --build`·`caddy reload`)는 **아래 승인 경계에 따라 별도 명시 승인 전 금지**한다.
4. **결과 기록과 Ready 전환** — ①~④ 통과 결과를 비밀값 없이 PR 코멘트로 남기고, Claude Duet이 `gh pr ready <PR_NUMBER> --repo <OWNER>/<REPO>`로 Ready for review로 전환한다. (이 PoC를 여는 PR 자체는 Draft로 두며, 여기서 Ready 전환·승인·머지는 하지 않는다.)

## 상태 전이 (Draft PR → Ready for review)

| # | 상태 | 진입 조건 | 주체 | 기록·명령 |
| --- | --- | --- | --- | --- |
| 0 | **Draft PR** | Pickle이 플레이북 초안과 PR 본문을 `gh pr create --draft`로 개설 | Pickle (`dot`) | 이 PR |
| 1 | **로컬 점검 중** | Duet이 PR을 구독하고 [FAILURE_FIRST_CHECKLIST.md](FAILURE_FIRST_CHECKLIST.md) ①→④를 순서대로 실행 | Claude Duet ⊃ Claude Code | 결과를 [COMMANDS_LOG.md](COMMANDS_LOG.md) 형식으로 익명화 |
| 2 | **Ready for review** | ①~④ 모두 통과 + 비밀값 없는 코멘트 | Claude Duet | `[HANDOFF] READY` 코멘트 → `gh pr ready <PR_NUMBER> --repo <OWNER>/<REPO>` |
| 3 | **역할 분담 실행** | Ready 전환 완료 | Pickle ↔ Claude Duet | 작업별 `owner: pickle` / `owner: claude-code`, 요청은 `[HANDOFF]` 헤더로 1회 묶음 |

`[HANDOFF] READY` 코멘트 예시(값 없이 통과 여부만 남긴다):

```markdown
agent: <AGENT_ID>
[HANDOFF] READY — 로컬 사전 점검 ①~④ 완료
- ① OpenSSH `.ssh\config` 권한 + `ed25519` 접속(`echo OK`): 통과
- ② `gh` 인증 + secret 이름·갱신 시각 확인 + `Win-Secret-*.cmd` 점검: 통과
- ③ `gcloud` 인증·프로젝트·존 기본값: 통과
- ④ 작업 공간 `<WORK_DRIVE>:\FDE\GPT-SoVITS` + Docker Desktop 응답: 통과
비밀값·IP·계정명·개인 경로 없음. Ready 전환 요청합니다.
```

- 실패하거나 막힌 단계가 있으면 Ready로 바꾸지 않고, `[HANDOFF]` 헤더로 막힌 지점·시도·필요한 결정만 1회 묶어서 묻는다.

## PoC 성공 / 실패 기준

기본 전제: **에이전트가 주도적으로 의견을 내고 해결책을 찾는다.** 사용자는 중간에 이상하거나 막히는 부분을 풀어 주는 **일시적 해결자**로만 등장한다.

### 성공 기준 (모두 만족)

- 중간 사용자 호출을 최소화한다 — 아래 승인 경계 밖의 사용자 호출 0건.
- 에이전트 간 핸드오프가 오류 없이 완결된다 — Draft → 로컬 점검 → Ready → 역할 분담이 끊기지 않는다.
- 완료 보고 후 재현·검증 오류 0건 — 보고한 결과를 같은 명령으로 다시 확인해도 오류가 없다.

### 실패 기준 (하나라도 발생하면 실패)

- 사용자 호출이 반복된다.
- 에이전트 간 작업 인계가 막힌다.
- "완료" 보고 뒤 오류가 발생한다.

## 실전 회고 및 핸드오프 개선 원칙 (1사이클 중 발견)

1사이클을 실제로 돌리며 확인한 두 가지 단절 원인과 다음 사이클에 적용할 원칙이다.

- **원인 ① 비동기 화면 단절** — 한 채널(앱 채팅)에만 남긴 사용자 실행 명령은 사용자가 그 화면을 보지 않으면 공용 PR 쪽 에이전트가 멈춘다.
  - **원칙**: 사용자 조치가 꼭 필요한 항목은 PR 코멘트에도 `[ACTION: OWNER]` 한 줄 요약을 남기되, 가능하면 **사람 경유 자체를 줄이는 비대화형 경로**로 설계한다.
- **원인 ② 비밀값 비노출 자동화 사전 준비 & 맥락 완결** — 번호 선택형 대화 스크립트(`Win-Secret-Read.cmd`)는 에이전트 파이프에 바로 쓸 수 없었다.
  - **원칙**: 협업 시작 **전**에 "비대화형 비밀 조회 가능 여부"를 먼저 검증하고, 핸드오프 요청에는 이전 작업 맥락(무엇이 이미 생성·갱신됐고 무엇이 남았는지, 값 제외)을 빠짐없이 싣는다.

### 2026-12-24 실전에서 더 확인한 것

- **원인 ③ 중계하면서 말의 뜻이 바뀜** — 리포 주인이 "확인"이라고 한 말이 전달문에서 "승인"으로 적혔다.
  - **대응**: 실행 에이전트는 전달문이 아니라 리포 주인의 원문을 기준으로 삼고, 뜻이 갈리면 실행 전에 묻는다.
- **원인 ④ 그대로 실행할 수 없는 지시서** — "기존 프록시는 건드리지 말 것"과 "80/443이 닫혀야 통과"를 함께 요구한 지시서가 있었다. 모듈 경로가 틀려 실패하는 명령도 있었다.
  - **대응**: 목표·금지선·성공 기준이 서로 맞는지 먼저 본다. 명령이 틀리면 금지선 안에서 고치고, 원문과 달라진 점을 보고한다.
- **원인 ⑤ 확인하지 않은 예상을 사실처럼 보고** — 캐시를 지우면 8GB가 빈다고 했지만 실제로는 164MB였다.
  - **대응**: 예상에는 `추론:`을 붙인다. Docker 용량은 표시 크기의 합이 아니라 `docker system df -v`의 `UNIQUE SIZE`로 본다. 이미지끼리 공유하는 레이어는 하나를 지워도 비워지지 않는다.

## 승인 경계 (실행 전 리포 주인의 명시 승인 필수)

| 변경 종류 | 예시 | 승인 전에 할 수 있는 것 |
| --- | --- | --- |
| **파괴적 삭제** | VM·디스크·방화벽·시크릿·DNS 레코드·브랜치 삭제 | 대상·영향 범위·되돌리기 방법 정리 |
| **과금·플랜 변경** | 유료 리소스 생성/업그레이드, 플랜 변경 | 비용 견적과 무료 티어 한도 확인 |
| **`main` 머지** | PR 머지, 기본 브랜치 직접 push | PR 상태·검사 결과 정리 |
| **외부 공개 URL 컷오버** | DNS·터널·라우팅·Caddy 라우트 전환 | 전환 전후 점검표와 롤백 절차 준비 |
| **새 권한 부여** | PAT 스코프·GitHub App 권한·IAM·방화벽 개방 | 최소 권한 제안과 근거 |
| **실제 배포** | `dry_run=false` 실행(`docker compose up -d --build`, `caddy reload`) | `dry_run=true` 결과와 배포 계획 |

승인 전에는 준비(명령·근거·영향 범위)만 해 두고 실행하지 않는다. 승인 없이 실행된 변경을 발견하면 되돌리기 전에 현재 상태와 근거를 먼저 기록한다.

## 보안 경계 — PR·코멘트·로그에 남기지 않는 것

- **금지(0건)**: 토큰·PAT·비밀번호, SSH 개인키 원문, 실제 IP, 실제 프로젝트 ID·번호, 실제 계정명·이메일, 개인 경로(드라이브 문자 포함), 실제 도메인.
- **사용하는 플레이스홀더**:

| 플레이스홀더 | 뜻 |
| --- | --- |
| `<NEW_VM_IP>` | 게이트웨이 VM 주소 |
| `<PROJECT_ID>` | GCP 프로젝트 ID |
| `<REGION>` / `<ZONE>` / `<VM_ZONE>` | 리전 / gcloud 기본 존 / 실제 VM 존 |
| `<VM_NAME>` | VM 인스턴스 이름 |
| `<SSH_USER>` | SSH 접속 사용자 |
| `<HOST_ALIAS>` | `.ssh\config`의 Host 별칭 |
| `<KEY_NAME>` | 개인키 **파일 이름**(경로 아님) |
| `<SECRET_KEY_NAME>` | `Win-Secret-*.cmd`에 넘기는 비밀 항목 이름 |
| `<OWNER>/<REPO>` | GitHub 저장소 |
| `<PR_NUMBER>` | PR 번호 |
| `<AGENT_ID>` | TIL에 등록된 에이전트 신분 id |
| `<WORK_DRIVE>` | 로컬 Windows 드라이브 문자 |
| `<GATEWAY_DOMAIN>` | Caddy가 서빙하는 공개 호스트명 |
| `$env:USERPROFILE` · `$env:USERNAME` | 로컬 환경 변수(경로·계정명을 파일에 쓰지 않는다) |

- 값이 필요하면 파이프·표준입력으로 넘겨 화면·히스토리·로그에 남기지 않는다. 명령 기록은 [COMMANDS_LOG.md](COMMANDS_LOG.md)에 익명화해서 남긴다.
- 비밀값이 노출된 것으로 보이면 그 값을 다시 적지 말고 노출 사실만 알린 뒤 회전을 제안한다(회전·권한 변경은 승인 후).

## 로컬 환경 힌트 (일반화)

- Claude Code는 Windows native로 `<WORK_DRIVE>:\` 루트에서 실행한다.
- 작업 공간: `<WORK_DRIVE>:\FDE\GPT-SoVITS`
- 비밀 관리 스크립트: `<WORK_DRIVE>:\scripts\Win-Secret-Create.cmd`, `Win-Secret-Read.cmd`, `Win-Secret-Delete.cmd`, `Win-Secret-Update.cmd`가 있다.
  - 비밀 키를 터미널·로그·PR에 노출하지 않고 관리할 때 **우선 활용**한다.
  - 다만 동작 방식(인자 형식, stdout 출력 여부, 저장 위치, 로그 기록 여부)은 **Duet/Code가 먼저 읽고 점검한 뒤에만** 파이프에 쓴다. 문서만 보고 동작을 가정하지 않는다.
  - 스크립트 내용은 `Get-Content -LiteralPath '<WORK_DRIVE>:\scripts\Win-Secret-Read.cmd'`로 확인하되, 스크립트가 가리키는 비밀값 파일 자체는 열어 보지 않는다.

## 사전 점검 · 명령 기록

- **사전 점검**: [FAILURE_FIRST_CHECKLIST.md](FAILURE_FIRST_CHECKLIST.md) — 로컬에서 제일 안 될 것 같은 순서 ①→④로 정렬한 4단계 체크리스트와 복붙용 PowerShell 명령.
- **명령 기록**: [COMMANDS_LOG.md](COMMANDS_LOG.md) — 실행한 명령을 환류 가능·익명화된 형태로 남기는 공용 기록 템플릿.

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| [`README.md`](README.md) | 진입점(이 문서): 작전 구조, 1사이클 PoC 범위, 상태 전이, 성공·실패 기준, 승인·보안 경계, 로컬 환경 힌트 |
| [`FAILURE_FIRST_CHECKLIST.md`](FAILURE_FIRST_CHECKLIST.md) | 실패 우선 사전 점검 체크리스트(① OpenSSH → ② `gh`/`Win-Secret-*.cmd` → ③ `gcloud` → ④ 작업 공간·Docker) |
| [`COMMANDS_LOG.md`](COMMANDS_LOG.md) | 익명화 명령 기록 템플릿과 형식 예시 |
| [`scripts/test_collab_docs.py`](scripts/test_collab_docs.py) | 문서 필수 섹션·순서·플레이스홀더와 비밀값 0건을 검사하는 `unittest` |
| [`.gitignore`](.gitignore) | `__pycache__/`, `*.pyc` |

## 검증 방법

```bash
python3 -m unittest discover -s ai/playbooks/agent-collab-poc/scripts -p "test_*.py" -v
bash ai/tests/run.sh
bash ai/scripts/check-allowed-paths.sh origin/main
git diff --cached --check
```

- `test_collab_docs.py`는 세 문서의 필수 섹션·표현, 사전 점검 순서 ①→④, 플레이스홀더 사용, 실제 IPv4·이메일·개인키·토큰·구체적 Windows 사용자 경로·드라이브 문자 경로·실제 프로젝트 ID·개인 도메인/계정 문자열 0건, PowerShell 코드 블록의 비밀값 출력·`--body` 시크릿 전달 금지를 정적으로 검사한다.
- **한계**: 이 플레이북을 작성한 환경은 Linux 샌드박스라 Windows PowerShell·OpenSSH·Docker Desktop·`gh`·`gcloud` 명령을 실제 VM/저장소 대상으로 실행하지 못했다. 정적 검증만 통과한 상태이며, 실제 Windows에서 [FAILURE_FIRST_CHECKLIST.md](FAILURE_FIRST_CHECKLIST.md) 순서로 확인해야 한다. 이 PR은 GCP·GitHub 시크릿·워크플로·배포 상태를 바꾸지 않는다.

## 공식 문서 근거 (2026-12-23 확인)

- GitHub Actions Secrets REST API — 시크릿 값은 다시 읽을 수 없고 목록은 이름·갱신 시각만: https://docs.github.com/en/rest/actions/secrets
- Fine-grained PAT 권한(`Secrets` repository permission read/write, 클래식 토큰은 `repo` 스코프): https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens
- GitHub CLI — `gh secret set`(값 미지정 시 표준입력), `gh secret list`: https://cli.github.com/manual/gh_secret_set · https://cli.github.com/manual/gh_secret_list
- GitHub CLI — `gh pr ready`: https://cli.github.com/manual/gh_pr_ready
- OpenSSH `ssh_config`(`BatchMode`, `ConnectTimeout`, `StrictHostKeyChecking`): https://man.openbsd.org/ssh_config
- Windows OpenSSH(설치·클라이언트): https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse
- gcloud `config set`: https://cloud.google.com/sdk/gcloud/reference/config/set
- GCP Linux VM SSH 접속(`--project`·`--zone` 명시): https://cloud.google.com/compute/docs/connect/standard-ssh
