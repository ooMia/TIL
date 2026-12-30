# Security Plane 클라우드 후속 개통·Day-2 검증 플레이북 (security-plane-day2)

2026-12-30(KST) `ooMia/ops-infra` `deploy/cloud-security-plane/`(GCP VM 단일 노드)에서 [cloud-bringup.md](cloud-bringup.md)로 **6컨테이너·4도메인·Fail-Closed 프로브**를 개통한 직후, 같은 날 이어진 **후속 개통 2건과 Day-2 재검증**을 실제로 통과한 순서대로 모은 형제 모듈이다: ① OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) 활성화(소유자 VM 터미널) ② 활성 레포 7개의 `delete_branch_on_merge=true` + GitHub Webhook 일괄 설정(`setup-repo-settings.nu --apply` → `verify-repo-settings.nu`) ③ 공개 상태 재검증과 소비자 토큰 최소 권한(`read`) 정렬. 본편 [`README.md`](README.md)의 로컬 클린 설치와 [cloud-bringup.md](cloud-bringup.md)의 개통(§4-1~§4-6)을 이어받아, **개통 뒤에 남는 확인·일괄 설정·재검증**만 다룬다.

> **상태 구분(정직 분리).** 에이전트가 **직접 관찰한 실측**은 §4-3의 Day-2 공개 프로브 10종(2026-12-30 15:33 KST), `GET /repos/<REPO>`의 `delete_branch_on_merge` 7/7 `true`(15:29 KST), GitHub App 통합 토큰의 `/repos/<REPO>/hooks` 7/7 `403` 재현(15:32 KST)이다. **§4-1 OIDC 활성화**와 **§4-2 레포 일괄 설정의 `--apply`·`verify`**는 소유자가 실행 완료를 보고했고(14:28·14:31 KST), 에이전트는 그 read-back·verify 출력을 직접 수집하지 않았다 — [§7](#evidence)에 표로 다시 분리했다.

> **개인정보·실값 없음.** 실제 도메인·프로젝트 ID·존·VM 이름·SSH 사용자·터널 ID·OIDC Client ID/Secret·Pocket ID 관리자 `sub`(UUID)·서비스 계정·Tailscale IP·호스트 키 지문·토큰·복구 키·레포 목록·웹훅 시크릿은 공개 저장소에 쓰지 않는다. 이 문서의 값은 전부 플레이스홀더다: `<DOMAIN>` · `<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>`(예 `example.com` · `id.example.com`), `<SSH_ALIAS>`, `<compose-dir>`, `<REPO>`(`owner/name`), `<POCKET_ID_ADMIN_SUB>`, `<GITHUB_WEBHOOK_SECRET>`, `<TOKEN>`.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 피하는가 | [§1](#purpose) |
| 아키텍처·흐름 | 소유자 터미널 OIDC → 레포 7개 Webhook → 소비자 `read` | [§2](#architecture) |
| 플레이스홀더·사전 조건·실행 환경 | 변수표, Nushell / VM bash / curl 구분 | [§3](#variables) |
| 4-1 OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) 실행 상태 | 소유자 실행 보고 · 확인 체크리스트 · `VAULT_TOKEN` 폴백 | [§4-1](#step-oidc-status) |
| 4-2 활성 레포 7개 일괄 설정 | dry-run → apply(한 줄 `with-env`) → verify · **함정 #11·#12** | [§4-2](#step-repo-settings) |
| 4-3 Day-2 공개 상태 재검증 | 4호스트 · Fail-Closed · 무토큰 `/v1/events`·`/v1/stream` 401 | [§4-3](#step-day2-probes) |
| 4-4 소비자 토큰 최소 권한 | `/v1/events`·`/v1/stream` = `read`(`events:read` 없음) | [§4-4](#step-consumer-scope) |
| 함정 2선 요약 | 증상 → 원인 → 해결 → 확인 | [§5](#traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 검증 결과·범위 | 실측 통과 vs 소유자 실행 보고(에이전트 미수집) | [§7](#evidence) |
| 공식 근거 | 확인한 공식 문서 | [§8](#sources) |
| 한계·범위 밖 | 후속 단계 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 개통 다음 확인을 **두 방향으로** 다시 증명한다: **열면 안 되는 입구는 401**(무인증 LLM·무서명 Webhook·무토큰 이벤트/스트림), **열려야 하는 개통은 200/exit 0**(4개 공개 호스트·OIDC discovery·레포 설정 verify).
- 개통 뒤 남는 운영 작업을 **멱등한 paired script**(`setup-repo-settings.nu` ↔ `verify-repo-settings.nu`)로 끝낸다: 활성 레포 7개의 `delete_branch_on_merge=true`와 GitHub Webhook을 한 번에 맞추고 읽기 전용 `verify`로 닫는다.
- 소비자(대시보드 BFF·이벤트 동기화)가 받는 토큰을 **최소 권한**으로 정렬한다: `GET /v1/events`·`GET /v1/stream`이 요구하는 스코프는 `read` 하나뿐이다.

### 적용 조건 (이럴 때 쓴다)

- [cloud-bringup.md](cloud-bringup.md) §4-5까지 통과한 뒤 OpenBao KV v2 + Pocket ID OIDC(`ops-admin`)의 실행 결과를 확인하고 남은 read-back을 닫을 때 — [§4-1](#step-oidc-status)
- GitHub App 통합 토큰으로 `repos/<REPO>/hooks`가 `403 Resource not accessible by integration`이고, 소유자 `gh` 세션으로 레포 설정을 일괄 적용해야 할 때 — [§4-2](#step-repo-settings) · 함정 #11
- Windows Nushell 터미널에서 여러 줄 `with-env { ... }` 블록이 줄 단위로 깨졌을 때 — [§4-2](#step-repo-settings) · 함정 #12
- 개통 다음 날(또는 배포 직후) 공개 상태를 다시 점검할 때 — [§4-3](#step-day2-probes)
- 새 소비자에게 agent-bus 토큰을 발급하는데 스코프를 무엇으로 줄지 정할 때 — [§4-4](#step-consumer-scope)

### 적용하지 않을 때

- 로컬 PC에서 빈 상태로 스택을 처음 세우는 절차 — 본편 [`README.md`](README.md) §4-1~§4-9
- 클라우드 최초 개통(`~/.ssh/config`·Named Tunnel·`gcpckms` 자동 언실·`operator init`·Pocket ID `sub` 판독·Fail-Closed 3프로브) — [cloud-bringup.md](cloud-bringup.md) §4-1~§4-5
- `.osec` 34개 ↔ OpenBao KV 대조·이관, VM 중복 클론 정리, `noTLSVerify: false + caPool` 강화 — 범위 밖([§9](#limits))

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| GitHub App 통합 토큰으로 `GET /repos/<REPO>/hooks` 호출 | `403 Resource not accessible by integration` — 이 앱 설치에는 Repository Webhooks 권한이 없다 | 레포 admin인 **소유자의 로컬 `gh auth login` 세션**에서 `setup-repo-settings.nu` 실행([§4-2](#step-repo-settings)) |
| `--apply`부터 실행하거나 dry-run을 건너뜀 | 쓰기 0회 미리보기 없이 PATCH·POST가 나간다 | 먼저 dry-run 표(쓰기 0회) 확인 → `--apply` → `verify`([§4-2](#step-repo-settings)) |
| Windows 터미널에 여러 줄 `with-env { ... }` 블록을 붙여넣음 | 줄 단위로 따로 실행돼 `GITHUB_WEBHOOK_SECRET 이 비어 있다`·`unbalanced_delimiter` | **줄바꿈 없는 한 줄** 명령, 또는 `.nu` 파일로 저장해 실행([§4-2](#step-repo-settings)) |
| GitHub Webhook secret에 서버 회전용 `옛,새` 값을 넣음 | GitHub은 webhook secret을 단일 값만 저장한다(스크립트도 쉼표 값을 거부) | 단일 값 `GITHUB_WEBHOOK_SECRET`만 넣고, 회전은 새 단일 값으로 교체 |
| 읽기만 하는 소비자에 `read,write,admin` 토큰을 발급 | 최소 권한 위반 | `scopes: ["read"]`만 발급([§4-4](#step-consumer-scope)) |
| `GET /v1/events` 전용 스코프가 있다고 가정(`events:read`) | agent-bus 스코프는 `read`·`write`·`admin` 셋뿐이다 | 소비자 계약의 권한 이름을 `read`로 정렬([§4-4](#step-consumer-scope)) |
| `bound_subject`에 GCP VM 서비스 계정 이메일을 넣음 | JWT `sub`는 Pocket ID 사용자 UUID다(함정 #8) | `<POCKET_ID_ADMIN_SUB>`(cloud-bringup §4-4) |

<a id="architecture"></a>
## 2. 아키텍처·흐름 — 소유자 터미널 OIDC → 레포 7개 Webhook → 소비자 `read`

```
[소유자 VM 터미널 — 사람이 직접, 토큰은 셸 메모리에만]
  cloud-bringup §4-3 bao operator init (Recovery Key 1-of-1 + Initial Root Token)
        │ read -rs 로 Initial Root Token 입력
        ▼
  OpenBao v2.7.4 (gcpckms 자동 언실 · Raft)              Pocket ID v3.5.0 (Passkey → OIDC IdP)
        │ ① bao secrets enable -path=secret kv-v2          ▲
        │ ② bao auth enable oidc → auth/oidc/config         │  oidc_discovery_url = https://<ID_HOST>
        │    oidc_client_id · oidc_client_secret            │
        │ ③ policy ops-admin (stdin) + role ops-admin       │
        │    user_claim=sub · bound_subject=<ADMIN_SUB>     │
        └───────────────────────────────────────────────────┘
[소유자 Windows 로컬 — Nushell 0.118.0 · gh auth login (레포 admin)]
  setup-repo-settings.nu (dry-run, 쓰기 0회)
        │  --apply (GITHUB_WEBHOOK_SECRET 은 ssh stdout → with-env 한 줄)
        ▼
  GitHub 활성 레포 7개 — PATCH delete_branch_on_merge=true · POST/PATCH Webhook
        │  POST https://<BUS_HOST>/v1/webhooks/github   (X-Hub-Signature-256 HMAC · 5 이벤트)
        ▼
  agent-bus :8080 (internal edge · SQLite WAL) ── events ──► 소비자 토큰 scopes ["read"]만
        ▲                                                      GET /v1/events?since_id=<cursor>
        │ Fail-Closed: 서명 없음 401 invalid_signature          GET /v1/stream (SSE, Last-Event-ID)
        │              토큰 없음 401                            (events:read 스코프는 없다)
[Day-2 공개 재검증 — 아무 셸 + curl, 읽기 전용]
  id 200 · discovery 200 · id /healthz 204 · bus /healthz 200 · bao health 200 · llm /healthz 200
  llm /v1/models 무인증 401 · bus webhook 무서명 401 · bus /v1/events 무토큰 401 · bus /v1/stream 무토큰 401
```

- **저장소 정본:** 비공개 [`ooMia/ops-infra`](https://github.com/ooMia/ops-infra) `scripts/github/`(`setup-repo-settings.nu`·`verify-repo-settings.nu`·`mock_gh.py`·`test_repo_settings.py`), `agent-bus/`(`app/auth.py`·`app/server.py`), `deploy/cloud-security-plane/`(`scripts/setup.nu` ↔ `verify.nu`).
- **본편과의 관계:** TLS 신뢰 경계·`gcpckms` IAM은 본편 [`README.md` §4-10·§4-11](README.md#step-origin-ca), 클라우드 개통·프로브·Pocket ID `sub`·OIDC 절차 본문은 [cloud-bringup.md](cloud-bringup.md)를 따른다. 이 문서는 그 뒤에 실행된 **후속 개통과 재검증**만 담는다.
- **실제 값 비공개:** 레포 기본 목록(활성 레포 7개)·실제 호스트 4개·Webhook URL의 호스트는 `ooMia/ops-infra` 상수·VM `.env`에만 두고, 이 문서는 `<REPO>`·`<BUS_HOST>` 플레이스홀더로 쓴다.

<a id="variables"></a>
## 3. 플레이스홀더·사전 조건·실행 환경

### 변수

| 플레이스홀더 | 의미 | 예 |
| --- | --- | --- |
| `<DOMAIN>` · `<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>` | cloud-bringup §3과 같은 공개 도메인·호스트 4개. `.env`·TLS·Tunnel·OIDC discovery가 모두 같은 값 | `example.com` · `id.example.com` · `bus.example.com` · `bao.example.com` · `llm.example.com` |
| `<SSH_ALIAS>` | Windows `~/.ssh/config`의 VM `Host` 별칭(cloud-bringup §4-1) | `sp-cloud` |
| `<compose-dir>` | VM의 compose 디렉터리. VM 명령의 `cwd` | `~/ops-infra/deploy/cloud-security-plane` |
| `<REPO>` | `owner/name` 형식의 대상 레포. 스크립트 기본 목록은 활성 레포 7개 | `owner/repo` |
| `<POCKET_ID_ADMIN_SUB>` | Pocket ID 관리자 `users.id` UUID. **개인 식별자 — 문서·채팅·로그 금지** | — |
| `<GITHUB_WEBHOOK_SECRET>` | GitHub Webhook HMAC 시크릿. agent-bus `BUS_WEBHOOK_SECRET`과 **같은 단일 값**. 문서·화면·로그 금지 | — |
| `<TOKEN>` | 소비자용 agent-bus Bearer 토큰(`scopes: ["read"]`). 문서·로그 금지 | — |

### 실행 환경 (명령마다 다시 표기한다)

- **VM(GCP Debian 12, bash):** §4-1 확인 체크리스트. SSH 접속은 `ssh <SSH_ALIAS>`(cloud-bringup §4-1) 또는 `gcloud compute ssh`
- **Windows 로컬(Nushell 0.118.0):** §4-2. 모든 Nu 블록은 Nushell 0.118.0 `nu --no-config-file --ide-check` 진단에서 Error 0건이어야 한다
- **공개 인터넷 + `curl`:** §4-3. 읽기 전용 공개 요청
- **사전 조건(공통):**
  - [cloud-bringup.md](cloud-bringup.md) §4-1~§4-5 완료(4개 공개 호스트 응답, OpenBao `Initialized true`·`Sealed false`)
  - 소유자 `gh` CLI 2.x에 `gh auth login` 완료, 대상 레포 admin 권한(Webhook 생성·수정은 admin 필요)
  - VM `<compose-dir>/.env`에 `GITHUB_WEBHOOK_SECRET`과 `BUS_WEBHOOK_SECRET`이 **같은 값**으로 입력됨
  - 검증된 버전: `OpenBao v2.7.4` · `Pocket ID v3.5.0` · `Nushell 0.118.0` · `gh` 2.x · GitHub REST API

<a id="step-oidc-status"></a>
## 4-1. OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) — 실행 상태와 확인 체크리스트

- **절차 본문:** [cloud-bringup.md §4-6](cloud-bringup.md#step-oidc)이 정본이다(같은 블록을 반복하지 않는다). 이 절은 **실행 상태**와 실행 뒤 남은 확인만 적는다.
- **실행 상태(2026-12-30 KST):**

| 단계 | 상태 | 근거 |
| --- | --- | --- |
| 절차 작성([cloud-bringup.md §4-6](cloud-bringup.md#step-oidc)) | 제공 완료 | PR #74(실측 아님) |
| 소유자 VM 터미널 실행 | **실행 완료 보고(14:28 KST)** | 소유자가 "완료" 보고. 에이전트는 read-back 출력·브라우저 OIDC 로그인 화면을 **직접 수집하지 않음** |
| `-e VAULT_TOKEN="$BAO_TOKEN"` 전달 | 동작(공식 문서 + 완료 보고) | 실제 실행 명령은 `docker compose exec -T -e VAULT_TOKEN="$BAO_TOKEN" openbao …`였다. OpenBao CLI는 `BAO_*` 접두를 우선하고 없으면 `VAULT_*`를 읽는다(공식 문서). [cloud-bringup §4-6](cloud-bringup.md#step-oidc) 블록의 `-e BAO_TOKEN=…`도 같은 자리에서 동작한다 |
| read-back 실제 출력·브라우저 OIDC 왕복·Initial Root Token `bao token revoke` | **확인 안 함** | 아래 체크리스트 1회 실행으로 닫는다 |

- **확인 체크리스트** — 소유자가 VM 터미널에서 1회 실행한다. Initial Root Token은 `read -rs`로만 현재 셸에 넣고 화면·채팅·로그에 남기지 않는다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) — 사람이 자기 터미널에서 직접 실행 (토큰을 화면·채팅·로그에 남기지 않는다)
# cwd: <compose-dir>
# 사전 조건: cloud-bringup §4-6 실행 완료, Initial Root Token 준비
read -rs -p "Initial Root Token: " BAO_TOKEN && echo

# 1) KV v2·OIDC auth method 가 켜졌는가 — secret/ kv · oidc/ oidc
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao bao secrets list
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao bao auth list

# 2) OIDC config read-back — oidc_client_id 가 비어 있지 않고 status valid (secret 줄은 거른다)
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao bao read auth/oidc/config | grep -v -i 'secret'

# 3) ops-admin 역할 — user_claim=sub · bound_subject=<POCKET_ID_ADMIN_SUB> · token_policies=ops-admin
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao bao read auth/oidc/role/ops-admin

unset BAO_TOKEN
```

- 성공 기준: `secrets list`에 `secret/ kv` · `auth list`에 `oidc/ oidc` · config read-back에 `oidc_client_id`(비어 있지 않음) · `oidc_discovery_url https://<ID_HOST>` · `default_role ops-admin` · **`status valid`** · role에 `bound_subject <POCKET_ID_ADMIN_SUB>` · `user_claim sub` · `token_policies [ops-admin]`
- 브라우저 확인(사람 화면): `https://<BAO_HOST>/ui` → Method **OIDC** · Role `ops-admin` → Pocket ID Passkey 승인 → OpenBao 대시보드 진입. 이 왕복은 **아직 확인 안 함**이다.
- 초기 설정이 끝나면 Initial Root Token은 쓰임을 닫는다 — `bao token revoke <token>`으로 폐기하고, 이후 사람은 OIDC, 기계는 AppRole(또는 소비자 Bearer 토큰)을 쓴다. 폐기 여부는 **확인 안 함**이다.

<a id="step-repo-settings"></a>
## 4-2. 활성 레포 7개 일괄 설정 — `setup-repo-settings.nu` ↔ `verify-repo-settings.nu`

- **실행 환경:** Windows Native Nushell 0.118.0 · 소유자 `gh` CLI 2.x(`gh auth login` 완료 · 대상 레포 admin) · **`cwd`:** `ooMia/ops-infra` 저장소 루트 · **사전 조건:** [cloud-bringup.md §4-5](cloud-bringup.md#step-probes) 4개 호스트 개통, VM `<compose-dir>/.env`의 `GITHUB_WEBHOOK_SECRET` = `BUS_WEBHOOK_SECRET`, `ssh <SSH_ALIAS>` 접속 가능
- **정본:** 비공개 `ooMia/ops-infra` `scripts/github/setup-repo-settings.nu`(기본 dry-run · `--apply`로만 쓰기) ↔ `scripts/github/verify-repo-settings.nu`(읽기 전용 · 불일치 1건 이상이면 `exit 1`). 대상은 기본 활성 레포 7개, 공통 URL은 `https://<BUS_HOST>/v1/webhooks/github`, 구독 이벤트는 5종(`pull_request` · `issues` · `issue_comment` · `pull_request_review` · `workflow_run`)이다.

### 1) dry-run — 쓰기 0회 · 시크릿 없이 실행

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: ooMia/ops-infra 저장소 루트
# 사전 조건: gh auth login 완료(대상 레포 admin)
nu --no-config-file scripts/github/setup-repo-settings.nu
```

성공 기준(2026-12-30 실측 기준선): `setup-repo-settings DRY-RUN — repos=7 …` 표에서 `delete_branch_on_merge`는 **PATCH `false to true` 5곳 · SKIP `(true)` 2곳**, `webhook`은 **7곳 모두 `POST (신규)`**(`동일 URL webhook 없음 → 신규 생성`)다. dry-run은 `gh api` GET만 호출한다.

### 2) apply — 시크릿은 VM `.env`에서 메모리로만(한 줄 명령)

- Windows 터미널은 **줄바꿈 없는 한 줄**로 붙여넣는다(**함정 #12**). 시크릿은 `ssh` stdout → Nu `str trim` → `with-env` 레코드로만 들어가고 화면·파일·로그에 남지 않는다. 스크립트는 `--apply`에서 시크릿이 비면 **API 호출 전에 `exit 2`**로 멈춘다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: ooMia/ops-infra 저장소 루트 (아래 한 줄 전체를 그대로 붙여넣는다)
# 사전 조건: dry-run 표 확인 완료 · ssh <SSH_ALIAS> 접속 가능 · VM <compose-dir>/.env에 GITHUB_WEBHOOK_SECRET 입력 완료
with-env { GITHUB_WEBHOOK_SECRET: (ssh <SSH_ALIAS> "grep '^GITHUB_WEBHOOK_SECRET=' <compose-dir>/.env | cut -d= -f2-" | str trim) } { nu --no-config-file scripts/github/setup-repo-settings.nu --apply }
```

성공 기준: 7개 레포 표가 모두 성공(`exit 0`), 시크릿 평문 0건. 한 레포에서 실패(`403`·오타·API 오류)하면 **그 레포에서 멈추고** 처리분까지 표로 남기며 `exit 1` — 남은 레포는 건드리지 않는다. 원인을 고친 뒤 같은 명령을 다시 실행하면 멱등이다.

### 3) verify — 읽기 전용

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: ooMia/ops-infra 저장소 루트 · 사전 조건: --apply 완료
nu --no-config-file scripts/github/verify-repo-settings.nu
```

성공 기준: 표 7행 모두 `PASS` · `FAIL=0` → **`exit 0`**. 하나라도 어긋나면(누락·불일치·중복) `FAIL` 행과 함께 `exit 1`이다. `--apply` 전에 이 verify를 돌리면 반영 전 상태(`FAIL=7`)가 그대로 보인다(실측: 14:30 KST 소유자 실행).

### 멱등 규칙과 쓰기 범위

| 상황 | API | 비고 |
| --- | --- | --- |
| `delete_branch_on_merge`가 `true`가 아님 | `PATCH /repos/{repo}` | 이미 `true`면 호출하지 않는다(SKIP) |
| 같은 URL webhook 없음 | `POST /repos/{repo}/hooks` | `active=true` · 이벤트 5종 · `content_type=json` · `insecure_ssl=0` · `secret` |
| 같은 URL webhook 있음 | `PATCH /repos/{repo}/hooks/{id}` | 같은 설정 + secret 재동기화(재실행해도 같은 URL webhook은 1개) |
| 다른 URL webhook | **건드리지 않음** | 수정·삭제 호출 자체가 없다(DELETE 0회) |

- **webhook secret은 단일 값:** GitHub webhook은 secret을 한 값만 저장한다. agent-bus 서버의 무중단 회전용 후보 목록(`옛,새` 쉼표)을 그대로 넣지 않는다(스크립트가 거부). 회전은 새 단일 값으로 교체한다.
- **검증은 소유자 `gh` 세션에서만:** 아래 함정 #11처럼 에이전트 통합 토큰은 `/hooks`를 읽지 못한다. `verify-repo-settings.nu`가 유일한 사후 확인 경로다.

### 함정 #11 — GitHub App 통합 토큰은 `/repos/<REPO>/hooks`가 403

- 증상(2026-12-30 15:32 KST 실측, 7개 레포 전부):

```text
gh api "repos/<REPO>/hooks?per_page=100"
→ HTTP 403 "Resource not accessible by integration" (documentation_url: .../rest/repos/webhooks#list-repository-webhooks)
```

- 원인: 레포 webhook API는 GitHub App의 **Repository permissions → Webhooks**(read/write) 권한이 필요하다(공식 문서). 이 에이전트가 쓰는 GitHub App 설치에는 그 권한이 없다. **같은 통합 토큰으로 `GET /repos/<REPO>`의 `delete_branch_on_merge` 읽기는 성공했다(7/7 `true`, 15:29 KST 실측).** 읽히는 것과 403이 나는 것을 구분하면 원인을 바로 좁힌다.
- 해결: Webhook을 만들고 설정을 바꾸는 `setup-repo-settings.nu --apply`(및 사후 `verify-repo-settings.nu`)는 **레포 admin인 소유자의 로컬 `gh auth login` 세션에서 1회 실행**한다. 에이전트는 이 스크립트를 대신 실행하거나 hooks를 읽어 확인할 수 없다 — 소유자가 실행한 `verify` 출력이 확인 근거다.

### 함정 #12 — Windows 터미널에서 여러 줄 `with-env { ... }` 블록이 줄 단위로 깨진다

- 증상(2026-12-30 14:30 KST 실측): 여러 줄로 붙여넣은 블록이 `let wh_secret = ...` 줄과 `with-env {` 줄 등으로 **따로 실행**돼 `GITHUB_WEBHOOK_SECRET 이 비어 있다`(exit 2)·`unbalanced_delimiter`가 났고, 바로 이어 돌린 `verify`는 `FAIL=7`(아무것도 반영되지 않은 상태)을 냈다.
- 원인: Windows 터미널의 붙여넣기가 블록을 한 번에 보내지 않고 줄마다 따로 실행하는 경우가 있다. Nu의 `let`·`with-env` 블록이 줄 경계에서 분리되면 상태가 이어지지 않는다.
- 해결: `let`으로 변수를 만든 뒤 다음 줄에서 쓰는 대신, **한 줄짜리 식**으로 합친다: `with-env { GITHUB_WEBHOOK_SECRET: (<비밀값을 읽는 식> | str trim) } { nu --no-config-file scripts/github/setup-repo-settings.nu --apply }`. 길 복잡한 블록은 `.nu` 파일로 저장해 `nu <파일>`로 실행한다.
- 성공 확인: `--apply` 표가 7개 레포 모두 성공으로 끝나고(`exit 0`), 바로 이어서 `verify-repo-settings.nu`가 `FAIL=0`·`exit 0`을 낸다.

<a id="step-day2-probes"></a>
## 4-3. Day-2 공개 상태 재검증 (실측 통과)

- **실행 환경:** `curl`이 있는 아무 셸 · **`cwd`:** 어디든 · **사전 조건:** 없음(읽기 전용 공개 요청)
- [cloud-bringup.md §4-5](cloud-bringup.md#step-probes)의 4호스트·Fail-Closed 프로브에 **토큰 없이 bus API(`/v1/events`·`/v1/stream`)도 닫혀 있는지**를 더했다. 판정은 상태 코드와 `error.code`로만 하고, 응답의 클러스터 ID·서버 시간·토큰은 인용하지 않는다.

```bash
# 실행 환경: curl이 있는 아무 셸 · 공개 인터넷 · 읽기 전용 (2026-12-30 15:33 KST 실측)
curl -sS -o /dev/null -w "id / -> HTTP %{http_code}\n" --max-time 8 "https://<ID_HOST>/"
curl -sS -o /dev/null -w "id discovery -> HTTP %{http_code}\n" --max-time 8 "https://<ID_HOST>/.well-known/openid-configuration"
curl -sS -o /dev/null -w "id healthz -> HTTP %{http_code}\n" --max-time 8 "https://<ID_HOST>/healthz"
curl -sS -o /dev/null -w "bus healthz -> HTTP %{http_code}\n" --max-time 8 "https://<BUS_HOST>/healthz"
curl -sS -o /dev/null -w "bao health -> HTTP %{http_code}\n" --max-time 8 "https://<BAO_HOST>/v1/sys/health"
curl -sS -o /dev/null -w "llm healthz -> HTTP %{http_code}\n" --max-time 8 "https://<LLM_HOST>/healthz"
curl -sS -o /dev/null -w "llm models noauth -> HTTP %{http_code}\n" --max-time 8 "https://<LLM_HOST>/v1/models"
curl -sS -X POST -H "Content-Type: application/json" -d '{}' -o /dev/null -w "bus webhook nosig -> HTTP %{http_code}\n" --max-time 8 "https://<BUS_HOST>/v1/webhooks/github"
curl -sS -o /dev/null -w "bus events noauth -> HTTP %{http_code}\n" --max-time 8 "https://<BUS_HOST>/v1/events?since_id=0&limit=1"
curl -sS -o /dev/null -w "bus stream noauth -> HTTP %{http_code}\n" --max-time 8 "https://<BUS_HOST>/v1/stream"
```

성공 기준(2026-12-30 15:33 KST 실측):

| 대상 | 관찰 결과 | 의미 |
| --- | --- | --- |
| `GET https://<ID_HOST>/` | `HTTP 200` | Pocket ID 화면 도달 |
| `GET https://<ID_HOST>/.well-known/openid-configuration` | `HTTP 200` | OIDC discovery 정상 |
| `GET https://<ID_HOST>/healthz` | `HTTP 204` | Pocket ID 헬스 정상 |
| `GET https://<BUS_HOST>/healthz` | `HTTP 200` | agent-bus 정상 |
| `GET https://<BAO_HOST>/v1/sys/health` | `HTTP 200` — `initialized true` · `sealed false` · `version 2.7.4` | `gcpckms` 자동 언실 유지 |
| `GET https://<LLM_HOST>/healthz` | `HTTP 200` | llm-router 정상 |
| 무인증 `GET https://<LLM_HOST>/v1/models` | `HTTP 401` · `error.code = missing_token` | Fail-Closed 통과 |
| 무서명 `POST https://<BUS_HOST>/v1/webhooks/github` | `HTTP 401` · `error.code = invalid_signature` | Fail-Closed 통과 |
| 무토큰 `GET https://<BUS_HOST>/v1/events?since_id=0&limit=1` | `HTTP 401` | 이벤트 읽기도 인증 필요 |
| 무토큰 `GET https://<BUS_HOST>/v1/stream` | `HTTP 401` | SSE 스트림도 인증 필요 |

- `delete_branch_on_merge`는 통합 토큰으로도 읽힌다(함정 #11 참조). 2026-12-30 15:29 KST 7개 레포 전부 `true`를 실측했다.

```bash
# 실행 환경: gh 인증된 셸 — 읽기 전용 GET
gh api repos/<REPO> --jq '.delete_branch_on_merge'
```

성공 기준: 대상 레포마다 `true`. **webhook 존재·설정 일치**는 통합 토큰이 `/hooks`를 읽지 못하므로(403) 소유자 `gh` 세션의 `verify-repo-settings.nu`(§4-2 3)로만 확인한다.

<a id="step-consumer-scope"></a>
## 4-4. 소비자 토큰 최소 권한 — `/v1/events`·`/v1/stream`은 `read`

- **실행 환경:** `ooMia/ops-infra` `agent-bus/` 코드 열람과 소비자 토큰 발급 시점 · **사전 조건:** 없음
- `agent-bus`의 토큰 스코프는 `read` · `write` · `admin` 셋뿐이다(`agent-bus/app/auth.py` `VALID_SCOPES = ("read", "write", "admin")`). **`events:read` 같은 별도 스코프는 없다.**
- `GET /v1/events?since_id=`와 `GET /v1/stream`(SSE)은 둘 다 `principal.require("read")`로 막는다(`agent-bus/app/server.py`의 `[v1, events]`·`[v1, stream]` 라우트). `read` 스코프 설명에도 두 경로가 들어 있다(`agent-bus/app/auth.py` 모듈 주석: `read   GET /v1/threads, /v1/threads/{id}, /v1/events, /v1/stream`).
- 그래서 이벤트 동기화·대시보드 백엔드처럼 **읽기만 하는 소비자**에는 `scopes: ["read"]` 토큰 하나만 발급한다(쓰기·관리 권한을 함께 주지 않는다). 무토큰 호출이 401이라는 실측은 [§4-3](#step-day2-probes) 표에 있다.
- 소비자 계약 문서에 권한 이름을 `events:read`로 적었다면 **`read`로 정렬**한다. 세분 스코프가 꼭 필요하면 서버 코드 변경(`VALID_SCOPES`·라우트·토큰 생성 CLI)이 선행이다.

<a id="traps"></a>
## 5. 함정 2선 요약 (#11~#12)

[cloud-bringup.md §5](cloud-bringup.md#traps)의 함정 #8부터 #10까지에 이어지는 번호다. 앞의 함정 #1부터 #7까지는 본편 [`README.md` §5](README.md#traps)에 있다.

| # | 증상(실측) | 원인 | 해결 | 확인 |
| --- | --- | --- | --- | --- |
| 11 ([§4-2](#step-repo-settings)) | `GET /repos/<REPO>/hooks` → `HTTP 403 Resource not accessible by integration`(7개 레포 전부) · 같은 토큰으로 `GET /repos/<REPO>`의 `delete_branch_on_merge`는 읽힘(7/7 `true`) | GitHub App 설치에 Repository **Webhooks** 권한이 없다(공식 문서) | 레포 admin인 소유자의 로컬 `gh auth login` 세션에서 `setup-repo-settings.nu --apply` → `verify-repo-settings.nu` | `verify-repo-settings.nu` 7/7 `PASS` · `exit 0` |
| 12 ([§4-2](#step-repo-settings)) | Windows 터미널에 여러 줄 `with-env { ... }` 붙여넣기 → `GITHUB_WEBHOOK_SECRET 이 비어 있다` · `unbalanced_delimiter` · 이어진 `verify` `FAIL=7` | 붙여넣기가 줄 단위로 실행돼 `let`·`with-env` 블록이 분리됨 | 줄바꿈 없는 한 줄 `with-env { GITHUB_WEBHOOK_SECRET: (<식> \| str trim) } { nu --no-config-file … --apply }`(또는 `.nu` 파일 저장 실행) | `--apply` `exit 0` → `verify` `FAIL=0` |

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 값 | 공개 저장소(이 문서)에 쓰는 것 | 실제 값이 있어야 하는 곳 |
| --- | --- | --- |
| 도메인·공개 호스트 4개 | `<DOMAIN>` · `<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>`(`example.com`) | VM `.env`, Cloudflare 대시보드 |
| 대상 레포 목록 | `<REPO>` · "활성 레포 7개" | `scripts/github/setup-repo-settings.nu` 기본 목록·`--repos` |
| Webhook URL | `https://<BUS_HOST>/v1/webhooks/github` | 스크립트 상수·GitHub webhook 설정 |
| Webhook 시크릿 | `<GITHUB_WEBHOOK_SECRET>`(명령·이름만) | VM `.env`·OpenBao KV `secret/security-plane/*`·GitHub webhook |
| Pocket ID 관리자 `sub` | `<POCKET_ID_ADMIN_SUB>` | VM `.env`·OpenBao OIDC 역할 |
| 소비자 토큰 | `<TOKEN>` | 소비자 `.env`/vault, 서버에는 sha256 해시만 |
| Initial Root Token·Recovery Key | 없음(명령만, 사람이 직접 실행) | 오프라인 2곳 분리 보관 |
| 프로젝트·존·VM·SSH 사용자·Tailscale 주소 | cloud-bringup §6과 같음 | 로컬 `~/.ssh/config`·VM `.env` |

- 문서·PR·로그에는 상태 코드·`true/false`·개수·에러 코드만 남긴다. 스크립트 출력 표의 레포 이름·hook id는 공개 저장소에 옮기지 않는다.

<a id="evidence"></a>
## 7. 검증 결과·범위 (2026-12-30)

### 실측 통과 (에이전트가 직접 관찰)

| 항목 | 결과 |
| --- | --- |
| Day-2 공개 프로브 10종([§4-3](#step-day2-probes)) | `id /` 200 · discovery 200 · `id /healthz` 204 · `bus /healthz` 200 · `bao /v1/sys/health` 200(`initialized true`·`sealed false`·`2.7.4`) · `llm /healthz` 200 · 무인증 `/v1/models` 401 `missing_token` · 무서명 webhook 401 `invalid_signature` · 무토큰 `/v1/events` 401 · 무토큰 `/v1/stream` 401 (15:33 KST) |
| `delete_branch_on_merge` 읽기 | 7/7 `true` — `gh api repos/<REPO>` GET (15:29 KST) |
| 통합 토큰 `/repos/<REPO>/hooks` | 7/7 `403 Resource not accessible by integration` 재현 (15:32 KST) |
| Nu 블록 | §§4-2의 Nu 블록 3개 모두 Nushell 0.118.0 `nu --no-config-file --ide-check` Error 0건 |
| bash 블록 | `bash -n` 구문 오류 0건 |
| 문서 검증 | `bash ai/tests/run.sh` 통과 · `python3 -B ai/scripts/check-frontmatter.py` 위반 0 · `bash ai/scripts/check-allowed-paths.sh origin/main` 통과 (수치는 PR 본문) |

### 소유자 실행 보고 · 에이전트 미수집 (정직 분리)

| 항목 | 상태 |
| --- | --- |
| §4-1 OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) 활성화 | 소유자가 VM 터미널에서 실행 후 "완료" 보고(14:28 KST). **read-back 출력·브라우저 OIDC 로그인 왕복·Initial Root Token 폐기는 에이전트 미확인** — §4-1 체크리스트로 닫는다 |
| §4-2 dry-run 기준선 | 소유자 실행 출력(14:30 KST): `delete_branch_on_merge` PATCH 5 · SKIP 2 · webhook POST 7 |
| §4-2 `--apply`/`verify` | 소유자가 한 줄 명령으로 실행 후 "설정 완료" 보고(14:31 KST). **`verify` 7/7 PASS 출력은 에이전트 미수집** — 통합 토큰 `/hooks` 403 때문에 에이전트가 재확인할 수 없다(함정 #11) |

### 확인 안 함 · 범위 밖

- `noTLSVerify: false` + `originServerName` + `caPool` 강화는 본편 [`README.md` §4-10](README.md#step-origin-ca)의 공식 문서 기반 경로이며 실기 재현은 확인 안 했다.
- VM 재부팅 후 `gcpckms` 자동 언실 재검증, Recovery Key 1-of-1의 오프라인 2곳 보관, Initial Root Token `bao token revoke`는 이 기록 범위 밖이다.
- DPAPI `.osec` 34개 ↔ OpenBao KV 대조·이관, VM 중복 클론 정리, `bus-mcp` 프로필은 범위 밖이다.

<a id="sources"></a>
## 8. 공식 근거

- GitHub REST — [Update a repository(`delete_branch_on_merge`)](https://docs.github.com/en/rest/repos/repos#update-a-repository) · [REST API endpoints for repository webhooks("Webhooks" repository permissions)](https://docs.github.com/en/rest/repos/webhooks) · [Permissions required for GitHub Apps](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps) · [Permissions required for fine-grained personal access tokens(Repository permissions for "Webhooks")](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens)
- OpenBao — [Commands (CLI) 환경 변수(`BAO_` 우선 · `VAULT_` 폴백)](https://openbao.org/docs/commands/) · [`token revoke`](https://openbao.org/docs/commands/token/revoke/) · [JWT/OIDC auth API](https://openbao.org/docs/api/auth/jwt/)
- Nushell — [`with-env`](https://www.nushell.sh/commands/docs/with-env.html)
- Cloudflare Tunnel — [Origin parameters](https://developers.cloudflare.com/tunnel/reference/origin-parameters/) · Google Cloud — [IAP TCP forwarding](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding)

<a id="limits"></a>
## 9. 한계·범위 밖

- 본편 [`README.md`](README.md)의 로컬 클린 설치(§4-1부터 §4-9까지)·Origin CA(§4-10)·`gcpckms` IAM(§4-11)과 [cloud-bringup.md](cloud-bringup.md)의 클라우드 개통(§4-1부터 §4-5까지)·함정 #8부터 #10까지는 반복하지 않는다.
- 이 문서는 **2026-12-30 후속 개통 2건(OIDC 활성화·활성 레포 7개 일괄 설정)과 Day-2 재검증**만 담는다. §4-1·§4-2의 소유자 실행분은 read-back/verify 출력을 에이전트가 수집하지 않았으므로, 실행 상태를 바꾸지 않는 확인 체크리스트(§4-1)와 읽기 전용 `verify`(§4-2)로 닫는다.
- `.osec` 34개 ↔ OpenBao KV 대조·이관, VM 중복 클론 정리, VM 재부팅 후 자동 언실 재검증, 백업/복구 리허설은 다루지 않는다(정본: 비공개 `ooMia/ops-infra` `deploy/cloud-security-plane/README.md`·`scripts/github/README.md`).
