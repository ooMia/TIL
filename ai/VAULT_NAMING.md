# VAULT NAMING — 모든 금고 공통 표준 이름

> **모든 금고에서 같은 비밀값은 1:1 동일한 이름을 쓴다.** Pickle Vault · Windows PowerShell `SecretManagement`(`LocalVault`) · `.env` · CI Secrets(GitHub Actions 등) · 클라우드 시크릿 저장소가 모두 같은 이름을 쓰므로, 어느 환경에서 어떤 도구로 읽어도 이름을 바꿀 필요가 없다.
> 이 문서에는 **이름만** 적는다. 비밀값·실제 도메인·IP·계정 식별자는 적지 않는다.

## 0. 누가 어떻게 인증하는가 (사람 실수 제거)

이름을 정하기 전에, 값을 **누구를 거쳐 어디로 보내는지**를 먼저 나눈다.

| 주체 | 인증 방식 | 최소화할 일 |
| --- | --- | --- |
| 사람(브라우저) | Cloudflare Access 또는 IAP **SSO 로그인 1개** | 토큰 복사·붙여넣기, 콘솔·금고에서 값을 꺼내 다른 곳에 넣기 |
| 에이전트·서버 | 금고(`Vault`·`Secret Manager`)의 표준 이름 값을 `token_ctl.py` 같은 단일 도구로 주입 | 수동 `.env` 편집, SSH 접속, 채팅으로 토큰 전달 |

- 어떤 토큰을 어떻게 전달할지 사람이 매번 신경 써야 하는 상태를 결함으로 본다(판단 기준: [`OWNER_PROFILE.md`](OWNER_PROFILE.md#38-자격-증명은-사람과-에이전트를-분리한다-human-error-제거)).
- 토큰 발급·해시·회전 도구는 [`playbooks/agent-bus/tools/token_ctl.py`](playbooks/agent-bus/tools/token_ctl.py)와 [`playbooks/agent-bus/README.md`](playbooks/agent-bus/README.md#4-인증권한)를 따른다.

## 1. 이름 규칙

- **형식:** 공백 없는 영문 대문자 `UPPER_SNAKE_CASE`, **`<SCOPE>_<SERVICE>_<ROLE>`** 3단 이상.
- **허용 문자:** 영문 대문자(`A`–`Z`), 숫자(`0`–`9`), 밑줄(`_`)만. **`/` · 소문자 · 공백 · 하이픈(`-`) · 점(`.`) 금지.**
  - 정규식: `^[A-Z][A-Z0-9]*(_[A-Z0-9]+){2,}$`
  - 이유: 환경 변수 이름으로 **그대로** 쓸 수 있어야 한다(많은 셸·도구가 `/`·소문자·공백·하이픈을 환경 변수로 받지 않는다).
- **각 자리의 뜻:**
  - `<SCOPE>`: 소유·용도 영역. 예: `AGENT`(에이전트 협업), `CF`(Cloudflare), `GCP`(GCP 게이트웨이 VM 배포), `GEMINI`, `MCP`, `TIL`(TIL 저장소 자동화), `MODUAI`(모두의 AI)
  - `<SERVICE>`: 대상 서비스·자원. 예: `BUS`(agent-bus), `GATEWAY`, `TUNNEL`, `AIGW`(AI Gateway), `ROUTER`, `OPENROUTER`, `GITHUB`, `VM`
  - `<ROLE>`: 무엇에 쓰는 값인지. 예: `TOKEN`, `FIRE`, `API_KEY`, `BEARER_TOKEN`, `WEBHOOK_SECRET`, `SSH_KEY_B64`, `SSH_PASSWORD`, `CLIENT_ID`, `CLIENT_SECRET`
- **1:1 동일:** Pickle Vault에서 `AGENT_BUS_PICKLE_TOKEN`이면 로컬 `LocalVault`·`.env`·CI Secrets도 같은 이름으로 둔다.
- **도구의 기존 환경 변수 이름:** 도구가 이미 정해 둔 이름(예: `BUS_TOKEN`, `TUNNEL_TOKEN`)은 바꾸지 않는다. 표준 이름의 값을 **주입할 때** 그 이름에 연결한다(예: `.env`의 `BUS_TOKEN`에 `AGENT_BUS_PICKLE_TOKEN` 값을 넣거나, 셸에서 표준 이름으로 읽어 그 프로세스에만 넘긴다).
- **값은 저장소 밖에:** 이 문서·플레이북·PR·채팅에 비밀값을 쓰지 않는다. 이름은 문서에, 값은 금고에만 둔다.

## 2. 이름 매핑 예시

> 방법론·스크립트는 벤더 중립으로 쓰고, 시크릿 이름만은 스코프를 명시한 `<SCOPE>_<SERVICE>_<ROLE>` 표준 이름을 쓴다.

| 표준 이름 (`<SCOPE>_<SERVICE>_<ROLE>`) | 쓰는 곳 | 도구 쪽 연결 이름(예) |
| --- | --- | --- |
| `AGENT_BUS_PICKLE_TOKEN` | pickle-dot의 agent-bus Bearer 토큰 | `bus_cli.py`의 `BUS_TOKEN` |
| `AGENT_BUS_DUET_FIRE` | claude-duet 알림(Fire) 설정 토큰 | — |
| `AGENT_BUS_CODE_TOKEN` | 실행 에이전트(Code 등) 전용 최소 권한 agent-bus Bearer 토큰(직통 실행 패킷용) | `bus_cli.py`의 `BUS_TOKEN` |
| `CF_TUNNEL_AGENT_BUS_TOKEN` | agent-bus Cloudflare Named Tunnel 토큰 | `docker-compose.tunnel.yml`의 `TUNNEL_TOKEN` |
| `CF_AIGW_GEMINI_TOKEN` | Cloudflare AI Gateway 인증 토큰 | `gemini-free-router`의 `CF_AIG_TOKEN` |
| `GEMINI_ROUTER_FREE_API_KEY` | Gemini 무료 티어 API 키 | `gemini-free-router`의 `GEMINI_API_KEY` |
| `MCP_MODUAI_BEARER_TOKEN` | 모두의 AI MCP Bearer 토큰 | `MCP_BEARER_TOKEN` |
| `TIL_OPENROUTER_API_KEY` | TIL 리뷰어 OpenRouter API 키 | `OPENROUTER_API_KEY` |
| `TIL_GITHUB_WEBHOOK_SECRET` | GitHub 웹훅 시크릿 | `WEBHOOK_SECRET` |
| `MODUAI_VM_SSH_KEY_B64` | 모두의 AI VM SSH 키(base64) | `MODUAI_SSH_KEY_B64` |
| `MODUAI_VM_SSH_PASSWORD` | 모두의 AI VM SSH 비밀번호 | `MODUAI_SSH_PASSWORD` |
| `GCP_GATEWAY_SSH_HOST` | GCP 게이트웨이 VM SSH 호스트 | — |
| `GCP_GATEWAY_SSH_USER` | GCP 게이트웨이 VM SSH 사용자 | — |
| `GCP_GATEWAY_SSH_PRIVATE_KEY` | GCP 게이트웨이 VM 배포 전용 SSH 개인키(PEM 원문) | — |
| `GCP_GATEWAY_REPO_TOKEN` | GCP 게이트웨이 배포용 저장소 clone 토큰(선택, 비면 `GITHUB_TOKEN`) | — |
| `CF_ACCESS_TTS_CLIENT_ID` | Cloudflare Access TTS 서비스 토큰 ID | — |
| `CF_ACCESS_TTS_CLIENT_SECRET` | Cloudflare Access TTS 서비스 토큰 비밀 | — |
| `CF_TUNNEL_TTS_LOCAL_TOKEN` | TTS 로컬 터널 토큰 | `TUNNEL_TOKEN` |
| `CF_WORKER_MCP_ROUTER_TOKEN` | Cloudflare Worker MCP 라우터 토큰 | — |

> 위 표의 오른쪽 열은 **도구가 이미 쓰는 환경 변수 이름**일 뿐이다. 금고에 저장할 때는 왼쪽의 표준 이름을 쓴다.

## 3. Windows PowerShell DPAPI(`LocalVault`) 3줄 스니펫

`LocalVault`는 `Microsoft.PowerShell.SecretManagement`에 `Microsoft.PowerShell.SecretStore` 로컬 금고를 등록한 이름이다. **클립보드를 쓰지 않고, 평문을 화면·히스토리에 남기지 않는다.**
(처음 한 번만: `Register-SecretVault -Name LocalVault -ModuleName Microsoft.PowerShell.SecretStore -DefaultVault`)

**저장**
```powershell
$s = Read-Host -Prompt 'AGENT_BUS_PICKLE_TOKEN' -AsSecureString
Set-Secret -Name 'AGENT_BUS_PICKLE_TOKEN' -Vault LocalVault -SecureStringSecret $s
Remove-Variable s
```

**조회** (있음·길이만 확인, 평문 출력 금지)
```powershell
if (-not (Get-SecretVault -Name LocalVault -ErrorAction SilentlyContinue)) { throw 'LocalVault 없음: 먼저 Register-SecretVault -Name LocalVault -ModuleName Microsoft.PowerShell.SecretStore -DefaultVault' }
$s = Get-Secret -Name 'AGENT_BUS_PICKLE_TOKEN' -Vault LocalVault
if ($s) { "있음 (길이 $($s.Length))" } else { '없음' }
Remove-Variable s -ErrorAction SilentlyContinue
```
값이 꼭 문자열이어야 하는 호출에서는 `-AsPlainText`를 변수에만 받아 같은 프로세스의 헤더·stdin으로 넘기고, 화면·로그·명령줄 인자·히스토리에 남기지 않는다(`Remove-Variable`로 즉시 지운다).

**삭제**
```powershell
if (-not (Get-SecretVault -Name LocalVault -ErrorAction SilentlyContinue)) { throw 'LocalVault 없음: 먼저 Register-SecretVault -Name LocalVault -ModuleName Microsoft.PowerShell.SecretStore -DefaultVault' }
Remove-Secret -Name 'AGENT_BUS_PICKLE_TOKEN' -Vault LocalVault
if (Get-Secret -Name 'AGENT_BUS_PICKLE_TOKEN' -Vault LocalVault -ErrorAction SilentlyContinue) { '아직 남음' } else { '삭제 확인' }
```

## 4. 이름 변경·삭제 안전 절차 (4단계)

이름을 바꾸거나 키를 폐기할 때는 **옛 키를 먼저 지우지 않는다.** 아래 순서를 지킨다.

1. **복사:** 기존 이름의 값을 새 표준 이름으로 복사한다(값은 출력하지 않는다. 예: 같은 PowerShell 세션에서 `Get-Secret`으로 읽어 `Set-Secret`으로 새 이름에 저장). 기존 키는 그대로 둔다.
2. **바이트·길이 일치 검증(`==`):** 두 값을 메모리에서 비교해 `True`와 길이만 출력한다.
   ```powershell
   $old = Get-Secret -Name '기존_이름' -Vault LocalVault -AsPlainText
   $new = Get-Secret -Name '새_표준_이름' -Vault LocalVault -AsPlainText
   ($old -ceq $new), $old.Length, $new.Length   # True 와 길이만 출력, 값은 출력하지 않는다
   Remove-Variable old, new
   ```
3. **실호출 확인:** 새 이름의 값으로 실제 서비스를 1회 호출해 성공을 확인한다(예: `GET /v1/threads` → `200`, `GET /healthz` → `200`). 하나라도 실패하면 4단계로 가지 않는다.
4. **기존 키 삭제:** 실호출이 통과한 뒤에만 `Remove-Secret -Name '기존_이름' -Vault LocalVault`로 옛 키를 지운다. 같은 값을 쓰는 `.env`·CI Secrets·클라우드 시크릿 저장소가 있으면 같은 표준 이름으로 함께 맞춘다.

- **폐기 목적이면:** 복사 없이 대상 키가 정말 더 이상 쓰이지 않는지(호출 `401`·참조 0건 확인) 먼저 확인한 뒤 삭제한다.
- **되돌리기:** 삭제 전에는 옛 이름을 남겨 두므로, 새 이름 호출이 실패하면 옛 이름으로 즉시 되돌릴 수 있다.

## 5. 체크리스트

- [ ] 이름이 `^[A-Z][A-Z0-9]*(_[A-Z0-9]+){2,}$`를 만족하는가(`/`·소문자·공백·하이픈 없음)
- [ ] Pickle Vault · `LocalVault` · `.env` · CI Secrets에서 이름이 1:1 같은가
- [ ] 이 문서·PR·채팅·로그에 값이 없는가(이름만 있는가)
- [ ] 이름 변경·삭제 시 4단계(복사 → `==`·길이 검증 → 실호출 → 기존 키 삭제)를 지켰는가

## 참고 (공식 문서)

- [`Set-Secret`](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.secretmanagement/set-secret)
- [`Get-Secret`](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.secretmanagement/get-secret)
- [`Remove-Secret`](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.secretmanagement/remove-secret)
- [SecretStore 금고 관리](https://learn.microsoft.com/en-us/powershell/utility-modules/secretmanagement/how-to/manage-secretstore)
