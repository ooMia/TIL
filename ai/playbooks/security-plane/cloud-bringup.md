# Security Plane 클라우드 개통·검증 플레이북 (security-plane-cloud)

2026-12-30(KST) `ooMia/ops-infra` `deploy/cloud-security-plane/`(GCP `e2-small` 단일 노드)에서 **6개 컨테이너(`agent-bus` · `caddy` · `cloudflared` · `llm-router` · `openbao` · `pocket-id`)** 와 **4개 공개 도메인(`id` · `bus` · `bao` · `llm`)** 을 실제로 개통하고, **Fail-Closed 보안 프로브 3종**과 **OpenBao `gcpckms` 자동 언실**을 라이브로 검증한 기록이다. 본편 [`README.md`](README.md)의 로컬 클린 설치(§4-1부터 §4-9까지)와 Cloudflare Origin CA·`gcpckms` IAM(§4-10·§4-11)을 잇는 형제 모듈로, 클라우드 개통에서 **실측한 절차(4-1부터 4-5까지) + 함정 3선(#8부터 #10까지) + 검증 증거**와 **절차 1개(4-6, 같은 날 소유자 실행 완료 보고)** 를 모았다. 개통 직후의 후속 개통(OpenBao OIDC 실행 상태·활성 레포 7개 Webhook 일괄 설정)과 Day-2 재검증은 [day2-verification.md](day2-verification.md)에 이어서 정리했다.

> **상태 구분.** 4-1~4-5는 **실측 통과(2026-12-30)** 다. 4-6(OpenBao KV v2 + Pocket ID OIDC `ops-admin` 활성화)은 이 문서 작성 시점에 **절차 제공 완료 · 확인 안 함(실행 대기)** 이었고, 같은 날 14:28 KST 소유자가 VM 터미널에서 실행해 완료를 보고했다 — 에이전트는 read-back 출력·브라우저 OIDC 로그인 왕복을 수집·확인하지 않았다. 실행 상태와 확인 체크리스트는 [day2-verification.md §4-1](day2-verification.md#step-oidc-status)에 있다. 두 상태를 [§7](#evidence)에 표로 다시 분리했다.

> **개인정보·실값 없음.** 실제 도메인·프로젝트 ID·존·VM 이름·SSH 사용자·터널 ID·OIDC Client ID/Secret·Pocket ID 관리자 `sub`(UUID)·서비스 계정·Tailscale IP·호스트 키 지문·토큰·복구 키는 공개 저장소에 쓰지 않는다. 이 문서의 값은 전부 플레이스홀더다: `<DOMAIN>`(예 `example.com`), `<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>`(예 `id.example.com`), `<GCP_PROJECT_ID>`, `<ZONE>`, `<VM_NAME>`, `<SSH_ALIAS>`, `<SSH_USER>`, `<POCKET_ID_ADMIN_SUB>`, `<CLIENT_ID>`, `<CF_TUNNEL_ID>`, `<TAILNET_IP>`.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 피하는가 | [§1](#purpose) |
| 아키텍처 | 6컨테이너 · 4도메인 · 3네트워크 | [§2](#architecture) |
| 플레이스홀더·사전 조건·실행 환경 | 변수표, Windows Nushell / VM bash 구분 | [§3](#variables) |
| 4-1 Windows `~/.ssh/config` IAP `ProxyCommand` | 멱등 append(`path join`·`str contains`) · `HostKeyAlias` | [§4-1](#step-sshconfig) |
| 4-2 Cloudflare Named Tunnel 4개 경로 | `id`·`bus`·`bao`·`llm` → `https://caddy:443` · `originServerName` + `noTLSVerify ON` | [§4-2](#step-tunnel) |
| 4-3 OpenBao `gcpckms` 자동 언실 회복 + `operator init` | IAM 해소 후 `gcpckms` · Recovery Key 1-of-1 | [§4-3](#step-unseal) |
| 4-4 Pocket ID 관리자 `sub` 판독 | **함정 #8·#9·#10** `sub` vs 서비스 계정 · `francis.db` · distroless `sh` 없음 | [§4-4](#step-pocketid-sub) |
| 4-5 라이브 개통·Fail-Closed 프로브 | 6/6 컨테이너 · 4도메인 상태 · 401·401·200 | [§4-5](#step-probes) |
| 4-6 OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) | 절차(소유자 실행 완료 보고) `read -rs`·정책 stdin·`bound_subject` | [§4-6](#step-oidc) |
| 후속 개통·Day-2 검증(형제 문서) | OpenBao OIDC 실행 상태·활성 레포 7개 Webhook/`delete_branch_on_merge`·Day-2 프로브·소비자 `read` 스코프·함정 #11~#12 | [day2-verification.md](day2-verification.md) |
| 함정 3선 요약 | 증상 → 원인 → 해결 → 확인 | [§5](#traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 검증 결과·범위 | 실측 통과 vs 확인 안 함(실행 전) | [§7](#evidence) |
| 공식 근거 | 확인한 공식 문서 | [§8](#sources) |
| 한계·범위 밖 | 후속 단계 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 본편 `README.md`로 만든 로컬 Security Plane을 **GCP `e2-small` 단일 노드**에서 24시간 상시 가동 상태로 개통한다: OpenBao(`gcpckms` 자동 언실) + Pocket ID + Caddy + `cloudflared` + `llm-router` + `agent-bus`.
- **공개 도메인 4개(`id` · `bus` · `bao` · `llm`)를 Cloudflare Named Tunnel 하나로** Caddy `:443`까지 연결하고, 각 경로의 SNI를 `originServerName`으로 고정한다.
- 개통이 끝나면 **공개 응답으로 실패-안전(Fail-Closed)을 증명**한다: 인증 없는 LLM 요청 `401`, 서명 없는 GitHub Webhook `401`, OIDC discovery `200`.

### 적용 조건 (이럴 때 쓴다)

- `ooMia/ops-infra` `deploy/cloud-security-plane/` 스택을 새 VM에서 처음 올리거나, 자동 언실·초기화 상태를 점검할 때
- Windows Nushell에서 `~/.ssh/config`에 IAP `ProxyCommand` 한 블록을 **중복 없이** 추가해 `ssh <SSH_ALIAS>` 한 줄로 VM에 붙을 때 — [§4-1](#step-sshconfig)
- Cloudflare Tunnel 경로가 4개(`id`·`bus`·`bao`·`llm`)로 늘었는데 `502`가 나거나 SNI 설정을 확인할 때 — [§4-2](#step-tunnel)
- OpenBao가 `gcpckms`로 재시작하지 않거나, `roles/cloudkms.viewer` 부여 뒤 회복·초기화를 확인할 때 — [§4-3](#step-unseal)
- `LLM_ROUTER_ALLOWED_SUBS`·`bound_subject`에 무엇을 넣어야 하는지 헷갈릴 때 — [§4-4](#step-pocketid-sub)
- OpenBao KV v2·Pocket ID OIDC(`ops-admin`)를 켜기 전에 절차와 함정을 확인할 때 — [§4-6](#step-oidc)

### 적용하지 않을 때

- 로컬 PC에서 빈 상태로 스택을 처음 세우는 절차 — 본편 [`README.md`](README.md) §4-1~§4-9
- Cloudflare Origin CA 인증서와 `noTLSVerify` vs `originServerName` + `caPool` 트레이드오프 — 본편 [`README.md` §4-10](README.md#step-origin-ca)
- `gcpckms` 외부 플러그인이 `cloudkms.cryptoKeys.get`으로 재시작할 때의 IAM 해결 — 본편 [`README.md` §4-11](README.md#step-gcpckms)
- GitHub Webhook 일괄 등록·`delete_branch_on_merge` 설정·기존 DPAPI `.osec` 이관 — 후속 단계([§9](#limits))

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| `~/.ssh/config`에 Host 블록을 매번 수동으로 덧붙임 | 같은 `Host` 블록이 두 번 쌓여 `ProxyCommand`·키가 마지막 블록으로 덮인다 | `path exists`·`str contains` 가드 뒤에만 `save --append`([§4-1](#step-sshconfig)) |
| Nu 보간 문자열에 `$\"($env.USERPROFILE)\\.ssh\\config\"` | `\\.`가 `unrecognized escape sequence` 파싱 오류 | `let cfg = ($env.USERPROFILE \| path join ".ssh" "config")`([§4-1](#step-sshconfig)) |
| 4개 경로를 `noTLSVerify ON`만 켜고 붙임 | SNI가 `caddy`로 가서 Caddy가 핸드셰이크를 거부 → `502` | 경로마다 **Origin Server Name = 실제 호스트명**([§4-2](#step-tunnel)) |
| `LLM_ROUTER_ALLOWED_SUBS`에 VM 서비스 계정 이메일을 넣음 | `sub` 클레임 허용 목록이라 어떤 JWT도 통과하지 못한다 | Pocket ID 관리자 **UUID(`sub`)** 를 읽어 넣는다([§4-4](#step-pocketid-sub)) |
| `os.listdir('/data')`에서 첫 `.db`를 고름 | `francis.db`가 먼저 잡혀 `no such table: users` | `file:/data/pocket-id.db?mode=ro`, `uri=True`([§4-4](#step-pocketid-sub)) |
| `docker compose exec pocket-id sh`로 DB를 엶 | Pocket ID v3.5.0은 distroless라 `$PATH`에 `sh`가 없다 | `python:3.12-slim` 읽기 전용 helper 컨테이너로 볼륨만 마운트([§4-4](#step-pocketid-sub)) |
| `operator init` 출력을 채팅·로그에 남김 | Recovery Key·Initial Root Token이 기록에 남는다 | VM 터미널에서 사람이 직접 실행, 채팅·저장소·에이전트에 전달 금지([§4-3](#step-unseal)) |
| OIDC config에 `client_id`·`client_secret`을 보냄 | OpenBao가 204로 조용히 무시해 read-back `oidc_client_id`가 빈 값 | `oidc_client_id`·`oidc_client_secret` + read-back 확인([§4-6](#step-oidc) · 본편 §4-8) |

<a id="architecture"></a>
## 2. 아키텍처 — 6컨테이너 · 4도메인

```
공개 인터넷 (사람 Passkey/OIDC · 에이전트 JWT · GitHub Webhook)
        │  Cloudflare Named Tunnel · 무료 티어
        ▼
cloudflared 2026.12.2 — profiles: ["tunnel"] · 게시 포트 0 · mem 64m
        │  https://caddy:443   (경로마다 originServerName = 실제 호스트명 · noTLSVerify ON)
        ▼
caddy:2.11.9-alpine — TLS 종단 · 4사이트 · 127.0.0.1:18080/:18443만 게시 · mem 64m
        ├── edge (internal) ──► pocket-id v3.5.0 :1411   (<ID_HOST>   Passkey → OIDC IdP · mem 128m)
        ├── edge (internal) ──► llm-router :8080         (<LLM_HOST>  Gemini Free → OpenRouter :free · mem 96m)
        ├── edge (internal) ──► agent-bus :8080          (<BUS_HOST>  REST+SSE · GitHub Webhook HMAC · mem 128m)
        └── vault (egress)  ──► openbao/openbao:2.7.4 :8200 (<BAO_HOST> Raft·KV v2·OIDC·audit · mem 192m)
                                      │  seal "gcpckms" (외부 KMS 플러그인 · GCP Cloud KMS)
                                      ▼
                                  GCP Cloud KMS (대칭 키 1개)

Named Volume 8개: security-plane_{caddy_data,caddy_config,openbao_data,openbao_audit,
                                 openbao_plugins,pocketid_data,pocketid_cache,bus_data}
호스트 bind 1곳: <data-root>/caddy/tls → /etc/caddy/tls:ro (인증서 4쌍: bao·id·llm·bus)
공개 인바운드 0개 · SSH는 IAP TCP 전달(35.235.240.0/20)만
```

- **저장소 정본:** 비공개 [`ooMia/ops-infra`](https://github.com/ooMia/ops-infra) `deploy/cloud-security-plane/`(compose·Caddyfile·`openbao/config.hcl`·`llm-router/`·`agent-bus/`·`scripts/setup.nu ↔ verify.nu`)과 `infra/cloud-security-plane/terraform/`(VM·Cloud KMS·방화벽·IAM). 이 플레이북은 그 저장소를 그대로 쓰고, 클라우드 개통에서 실제로 통한 명령·검증만 뽑았다.
- **본편과의 관계:** TLS 신뢰 경계(`noTLSVerify` vs `originServerName` + `caPool`)는 [본편 §4-10](README.md#step-origin-ca), `gcpckms` 외부 플러그인 IAM(`cloudkms.cryptoKeys.get` → `roles/cloudkms.viewer`)은 [본편 §4-11](README.md#step-gcpckms)을 그대로 따른다. 이 문서는 그 뒤에 이어지는 **개통·초기화·검증**이다.
- **실제 기동은 6컨테이너:** `agent-bus` · `caddy` · `cloudflared` · `llm-router` · `openbao` · `pocket-id`. `bus-mcp`는 `profiles: ["mcp"]`라 기본 기동에 포함되지 않는다.

<a id="variables"></a>
## 3. 플레이스홀더·사전 조건·실행 환경

### 변수

| 플레이스홀더 | 의미 | 예 |
| --- | --- | --- |
| `<DOMAIN>` | Cloudflare zone(Origin CA 와일드카드·OIDC issuer 상위 도메인) | `example.com` |
| `<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>` | 공개 호스트 4개. `.env`·TLS·Tunnel·OIDC discovery가 **모두 같은 값** | `id.example.com` · `bus.example.com` · `bao.example.com` · `llm.example.com` |
| `<VM_NAME>` · `<ZONE>` · `<GCP_PROJECT_ID>` | Compute Engine 인스턴스·존·프로젝트 | `example-vm` · `us-central1-a` · `example-project` |
| `<SSH_ALIAS>` | Windows `~/.ssh/config`의 `Host` 별칭 | `sp-cloud` |
| `<SSH_USER>` | VM 리눅스 SSH 사용자 | `ubuntu` |
| `<compose-dir>` | VM의 compose 디렉터리. VM 명령의 `cwd` | `~/ops-infra/deploy/cloud-security-plane` |
| `<POCKET_ID_ADMIN_SUB>` | Pocket ID 관리자 사용자의 UUID(`users.id`). **개인 식별자 — 문서·채팅·로그 금지** | — |
| `<CLIENT_ID>` · `<CLIENT_SECRET>` | Pocket ID OIDC Client(OpenBao) 값. 비밀값은 문서·채팅 금지 | — |
| `<CF_TUNNEL_ID>` | Cloudflare Named Tunnel ID. 비공개 | — |
| `<TAILNET_IP>` | VM의 Tailscale 주소(있다면). 공개 저장소 금지 | — |
| `<RECOVERY_KEY>` · `<ROOT_TOKEN>` | OpenBao `1-of-1` Recovery Key·Initial Root Token. 어디에도 적지 않는다 | — |

### 실행 환경 (명령마다 다시 표기한다)

- **로컬(Windows):** Windows Native **Nushell 0.118.0** — §4-1만 해당한다. 모든 Nu 블록은 Nushell 0.118.0 `nu --no-config-file --ide-check` 진단에서 Error 0건이어야 한다.
- **VM(GCP Debian 12):** POSIX **bash** — §4-2~§4-6. SSH 접속은 §4-1로 만든 `ssh <SSH_ALIAS>` 또는 `gcloud compute ssh`.
- **사전 조건(공통):**
  - 본편 `README.md` §4-10(Origin CA TLS)·§4-11(`gcpckms` IAM용 `roles/cloudkms.viewer` 부여) 완료
  - VM에 `ooMia/ops-infra` 체크아웃, `<compose-dir>/.env`에 4개 호스트·`SECURITY_PLANE_POCKETID_ENCRYPTION_KEY`·`SECURITY_PLANE_CF_TUNNEL_TOKEN`·`LLM_ROUTER_GEMINI_API_KEY`·`LLM_ROUTER_OPENROUTER_API_KEY` 입력 완료
  - 공개 호스트 4개의 DNS는 Cloudflare 프록시를 경유하고, Cloudflare Named Tunnel에 4개 Public Hostname이 등록돼 있음
  - 검증된 버전: `OpenBao v2.7.4` · `Pocket ID v3.5.0` · `Caddy v2.11.9` · `cloudflared 2026.12.2` · `Nushell 0.118.0`

<a id="step-sshconfig"></a>
## 4-1. Windows `~/.ssh/config` — IAP `ProxyCommand` 멱등 추가

- **실행 환경:** Windows Native Nushell 0.118.0 · **`cwd`:** 어디든 · **사전 조건:** `~/.ssh/google_compute_engine` 개인키 존재(본편과 달리 새 키를 만들지 않는다), `gcloud` 로그인 완료, VM 방화벽이 `35.235.240.0/20`의 `tcp:22`만 허용
- 이 블록을 한 번 넣으면 `ssh <SSH_ALIAS>` 한 줄로 IAP 터널을 거쳐 VM bash에 붙는다(2-터미널 우회가 필요 없다).
- `HostName`은 IP가 아니라 **인스턴스 이름**이다. `HostKeyAlias`는 `known_hosts`에 호스트 키를 저장·검증할 이름을 `<VM_NAME>.<ZONE>`으로 고정한다. `ProxyCommand`의 `gcloud.cmd`는 Windows용 gcloud CLI다(PATH에 없으면 전체 경로).

```sshconfig
Host <SSH_ALIAS>
  HostName <VM_NAME>
  HostKeyAlias <VM_NAME>.<ZONE>
  User <SSH_USER>
  IdentityFile ~/.ssh/google_compute_engine
  IdentitiesOnly yes
  ProxyCommand gcloud.cmd compute start-iap-tunnel %h %p --listen-on-stdin --project=<GCP_PROJECT_ID> --zone=<ZONE> --verbosity=critical
```

- 위 블록을 그대로 쓰지 않고 `~/.ssh/config`에 **중복 없이** 붙이는 Nushell 0.118 스니펫: 경로는 `path join`으로 만들고(보간 문자열 `$\"...\\...\"`의 `unrecognized escape sequence` 회피), `Host <SSH_ALIAS>`가 이미 있으면 아무것도 쓰지 않는다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든
# 사전 조건: ~/.ssh/google_compute_engine 개인키 존재, gcloud 로그인 완료
let cfg = ($env.USERPROFILE | path join ".ssh" "config")
let lines = [
  ""
  "Host <SSH_ALIAS>"
  "  HostName <VM_NAME>"
  "  HostKeyAlias <VM_NAME>.<ZONE>"
  "  User <SSH_USER>"
  "  IdentityFile ~/.ssh/google_compute_engine"
  "  IdentitiesOnly yes"
  "  ProxyCommand gcloud.cmd compute start-iap-tunnel %h %p --listen-on-stdin --project=<GCP_PROJECT_ID> --zone=<ZONE> --verbosity=critical"
  ""
]
let block = ($lines | str join (char nl))
let cur = if ($cfg | path exists) { open --raw $cfg } else { "" }
if ($cur | str contains "Host <SSH_ALIAS>") {
  print "already present"
} else {
  let dir = ($cfg | path dirname)
  if not ($dir | path exists) { mkdir $dir }
  $block | save --append $cfg
  print $"appended to ($cfg)"
}
```

성공 기준: `already present` 또는 `appended to <경로>` 한 줄이 출력되고, `~/.ssh/config`의 기존 Host 블록은 그대로다. 이어서 접속을 확인한다.

```nu
# 실행 환경: Windows Native Nushell 0.118.0 · cwd: 어디든 · 사전 조건: 위 스니펫으로 블록 추가 완료
ssh -G <SSH_ALIAS> | lines | where {|l| $l | str starts-with "proxycommand "}
ssh <SSH_ALIAS> "echo IAP_OK"
```

- 성공 기준: 첫 줄에 `proxycommand gcloud.cmd compute start-iap-tunnel ...`이 보이고, 둘째 명령이 `IAP_OK`를 출력한다.
- **첫 연결 1회:** `HostKeyAlias <VM_NAME>.<ZONE>` 때문에 처음에는 지문 확인 문구가 뜬다. VM 소유자가 확인한 호스트 키 지문과 맞는지 본 뒤 `yes`를 한 번 입력한다. 그다음부터는 묻지 않고 바로 접속한다. 지문은 문서·채팅·커밋에 남기지 않는다.
- `--verbosity=critical`은 터널 로그를 오류만 남기게 줄인다(본편 one-gateway 예시의 `warning`과 같은 자리). `--listen-on-stdin`은 `%h %p`에서 넘어온 호스트·포트로 IAP 터널을 열고 ssh가 연결할 때까지 유지된다. 공식 문서: [IAP TCP forwarding](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding) · [`gcloud compute start-iap-tunnel`](https://docs.cloud.google.com/sdk/gcloud/reference/compute/start-iap-tunnel) · [`ssh_config` HostKeyAlias](https://man.openbsd.org/ssh_config#HostKeyAlias)

<a id="step-tunnel"></a>
## 4-2. Cloudflare Named Tunnel 4개 경로 — `https://caddy:443` + 경로별 `originServerName`

- **실행 환경:** Cloudflare Zero Trust 대시보드(무료 티어) · **사전 조건:** Named Tunnel 생성, `<compose-dir>/.env`의 `SECURITY_PLANE_CF_TUNNEL_TOKEN` 입력, 본편 [§4-10](README.md#step-origin-ca)의 TLS 4쌍이 Caddy에 로드됨
- 대시보드 **Networks → Tunnels → 해당 터널 → Public Hostname → Add a public hostname**을 4개 호스트에 각각 반복한다. 공통 설정은 **Service URL = `https://caddy:443`** 이고, Additional application settings → TLS에서 다음 두 값을 호스트마다 맞춘다:
  - **Origin Server Name:** 그 경로의 실제 호스트명 (`<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>`)
  - **Disable TLS certificate verification(No TLS Verify):** ON

| 공개 호스트 | 뒤의 서비스(`Caddyfile`) | Service URL | Origin Server Name | No TLS Verify |
| --- | --- | --- | --- | --- |
| `<ID_HOST>` | `pocket-id:1411` (Passkey → OIDC IdP) | `https://caddy:443` | `<ID_HOST>` | ON |
| `<BUS_HOST>` | `agent-bus:8080` (SSE `/v1/stream` · `/mcp*` → `bus-mcp:8081`) | `https://caddy:443` | `<BUS_HOST>` | ON |
| `<BAO_HOST>` | `openbao:8200` (API + UI) | `https://caddy:443` | `<BAO_HOST>` | ON |
| `<LLM_HOST>` | `llm-router:8080` (OpenAI 호환) | `https://caddy:443` | `<LLM_HOST>` | ON |

- **왜 둘 다 필요한가:** `noTLSVerify ON`은 `cloudflared` → Caddy 구간의 **인증서 검증만** 끄고 **SNI는 바꾸지 않는다**. `originServerName`이 없으면 SNI가 Service URL의 호스트(`caddy`)로 가서 Caddy가 `tls: internal error` → `502`를 낸다(본편 [함정 #2](README.md#step-tunnel)). 이 문서의 실측 구성은 ① `noTLSVerify ON + originServerName`이고, 검증까지 켜는 ② `noTLSVerify: false + originServerName + caPool`은 본편 [§4-10](README.md#step-origin-ca)의 공식 문서 기반 강화 경로다.
- 저장하면 각 호스트의 proxied CNAME이 DNS에 자동 생성된다. 터널 프로세스가 `--profile tunnel`로 떠 있는지는 VM에서 확인한다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: .env에 SECURITY_PLANE_CF_TUNNEL_TOKEN 입력 완료
docker compose --profile tunnel up -d cloudflared
docker compose ps cloudflared
```

성공 기준: `cloudflared`가 `Up`으로 유지되고, 이어서 [§4-5](#step-probes)의 4개 호스트가 응답한다. `502`가 나거나 `cloudflared` 로그에 `tls: internal error`가 보이면 그 경로의 **Origin Server Name**을 먼저 확인한다.

<a id="step-unseal"></a>
## 4-3. OpenBao `gcpckms` 자동 언실 회복 + `operator init`

- **실행 환경:** VM SSH (Debian 12, bash) · **`cwd`:** `~/ops-infra/deploy/cloud-security-plane` · **사전 조건:** 본편 [§4-11](README.md#step-gcpckms)의 `roles/cloudkms.viewer`를 KMS 키에 부여 완료(또는 `cloudkms.cryptoKeys.get` 포함 커스텀 역할), `openbao` 이미지·`openbao_plugins` 볼륨 준비
- `gcpckms`는 OpenBao 2.7.4의 내장 seal이 아니라 외부 KMS 플러그인이다. IAM 권한이 맞으면 `openbao`가 재시작 반복을 멈추고 `Seal Type: gcpckms`로 올라온다.

### 1) 회복 확인 (초기화 전)

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: roles/cloudkms.viewer 부여 후 openbao 재시작
docker compose ps openbao
docker compose logs --tail=50 openbao | grep -c "PermissionDenied"
docker compose exec -T openbao bao status
```

- 성공 기준: `openbao`가 `Up`(초기화 전에는 `healthy`가 아닌 상태가 정상) · 마지막 `grep -c`가 `0` · `bao status`에 **`Seal Type gcpckms`** · `Initialized false` · `Sealed true` · `Storage Type raft`가 보인다. 이때 `Initialized false`는 고장이 아니라 seal은 준비됐고 금고가 아직 초기화되지 않은 상태다.

### 2) `operator init` — Recovery Key 1-of-1 (사람이 직접 실행)

```bash
# 실행 환경: VM SSH (Debian 12, bash) — 사람이 자기 터미널에서 직접 실행 (에이전트·채팅·로그에 출력을 남기지 않는다)
# cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: 위 회복 확인에서 Initialized false · Sealed true
docker compose exec openbao bao operator init -recovery-shares=1 -recovery-threshold=1
```

- **딱 한 번만** 실행한다. 출력에 `Recovery Key 1/1`과 `Initial Root Token`이 한 번 나온다. 둘 다 오프라인 2곳에 분리 보관하고, 채팅·저장소·로그·에이전트 컨텍스트에 남기지 않는다. `Initial Root Token`은 후속 설정이 끝나면 `bao token revoke`로 폐기한다.
- `-recovery-shares=1 -recovery-threshold=1`은 관리자 Recovery Key 1개만 두는 구성이다. 자동 언실(`gcpckms`)은 KMS가 맡고, Recovery Key는 긴급 복구·재키·정책 복구용이다.

### 3) 초기화 후 상태 확인

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: 위 operator init 완료
docker compose exec -T openbao bao status
docker compose ps openbao
curl -sS -o /dev/null -w "bao /v1/sys/health -> HTTP %{http_code}\n" "https://<BAO_HOST>/v1/sys/health"
```

성공 기준(실측 출력):
- `Seal Type gcpckms` · `Recovery Seal Type shamir` · `Initialized true` · `Sealed false` · `HA Mode active` · `Storage Type raft` · `Committed/Applied Index 32`(그 시점 값) · `Version 2.7.4`
- `openbao`가 `Up (healthy)` · 공개 `GET https://<BAO_HOST>/v1/sys/health`가 **`HTTP 501 → HTTP 200`** 으로 바뀜

<a id="step-pocketid-sub"></a>
## 4-4. Pocket ID 관리자 `sub`(UUID) 판독 — **함정 #8·#9·#10**

- **실행 환경:** VM SSH (Debian 12, bash) + Docker · **`cwd`:** `~/ops-infra/deploy/cloud-security-plane` · **사전 조건:** `pocket-id` 컨테이너 기동 완료, 브라우저 `https://<ID_HOST>/setup`에서 관리자 계정·Passkey 등록 완료
- **함정 #8 — `sub`는 GCP VM 서비스 계정이 아니다.** `LLM_ROUTER_ALLOWED_SUBS`(llm-router가 JWT `sub` 클레임으로 허용 사용자를 가르는 목록)와 OpenBao OIDC 역할의 `bound_subject`는 **Pocket ID 관리자 사용자 UUID(`users.id` = JWT `sub`)** 를 요구한다. GCP VM 서비스 계정(`serviceAccount:<sa>@<GCP_PROJECT_ID>.iam.gserviceaccount.com`)은 GCP API용 신원이라 여기 넣으면 어떤 로그인 JWT도 통과하지 못한다.
- **함정 #9 — `francis.db`를 먼저 집는다.** Pocket ID v3.5.0 데이터 볼륨 `/app/data`에는 `.db` 파일이 **둘** 있다(`francis.db`, `pocket-id.db`). `[f for f in os.listdir('/data') if f.endswith('.db')][0]` 처럼 목록의 첫 `.db`를 고르면 `francis.db`가 잡혀 `sqlite3.OperationalError: no such table: users`로 실패한다. **항상 `pocket-id.db`를 명시**하고 `file:/data/pocket-id.db?mode=ro` · `uri=True`로 **읽기 전용**으로 연다.
- **함정 #10 — distroless에는 `sh`가 없다.** Pocket ID v3.5.0 이미지는 distroless라 `docker compose exec pocket-id sh`가 통하지 않는다. 대신 데이터 볼륨만 `:ro`로 붙인 일회용 helper 컨테이너(`python:3.12-slim`)에서 SQLite를 읽는다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) + Docker · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: pocket-id 기동 + 관리자 Passkey 등록 완료
docker run --rm -v security-plane_pocketid_data:/data:ro python:3.12-slim python3 -c "import sqlite3; con = sqlite3.connect('file:/data/pocket-id.db?mode=ro', uri=True); print([(r[0], r[1], r[2]) for r in con.execute('SELECT id, username, is_admin FROM users')])"
```

- 성공 기준: `users` 표에서 관리자(`is_admin`가 참/1) 행의 UUID가 보인다. 이 UUID가 `<POCKET_ID_ADMIN_SUB>`다. **화면·채팅·문서·로그에 옮기지 않는다.**
- 쓰는 곳은 두 곳뿐이다: VM `.env`의 `LLM_ROUTER_ALLOWED_SUBS=<POCKET_ID_ADMIN_SUB>`, OpenBao OIDC 역할의 `bound_subject="<POCKET_ID_ADMIN_SUB>"`([§4-6](#step-oidc)). `.env`에 넣은 뒤 `llm-router`를 다시 올려 반영한다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: .env에 LLM_ROUTER_ALLOWED_SUBS=replace-me 가 있고, 위 문서에서 관리자 UUID를 확인함
# 값을 화면에 출력하지 않고 .env에만 반영한다 (UUID는 개인 식별자)
read -r -p "Pocket ID admin sub (UUID): " SUB
sed -i "s/^LLM_ROUTER_ALLOWED_SUBS=.*/LLM_ROUTER_ALLOWED_SUBS=$SUB/" .env
unset SUB
docker compose up -d llm-router
```

성공 기준: `sed -i` 뒤 `.env`의 `LLM_ROUTER_ALLOWED_SUBS`가 비어 있지 않고, `llm-router`가 `Up (healthy)`다. `read -r` 입력은 터미널 echo를 막지 않으므로 다른 사람이 화면을 보는 자리에서는 `read -rs`를 쓴다. `.env`는 `600` 권한으로 두고 커밋하지 않는다.

> SQLite URI와 읽기 전용 모드: [SQLite URI filenames](https://www.sqlite.org/uri.html). Pocket ID 설치·첫 관리자: [Installation](https://pocket-id.org/docs/setup/installation) · [Create your admin account](https://pocket-id.org/docs/setup/first-admin).

<a id="step-probes"></a>
## 4-5. 라이브 개통·Fail-Closed 프로브 (실측 통과)

- **실행 환경:** VM SSH (Debian 12, bash) 또는 `curl`이 있는 아무 셸 · **`cwd`:** `~/ops-infra/deploy/cloud-security-plane` · **사전 조건:** §4-2의 4개 경로·§4-3 초기화 완료
- 4개 호스트 응답과 Fail-Closed 프로브 3종은 **공개 인터넷에서** 친다. 성공은 상태 코드와 `error.code`로만 판정하고 응답의 클러스터 ID·서버 시간·토큰은 인용하지 않는다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: 4-2 경로 적용 · 4-3 초기화 완료
for h in "<ID_HOST>" "<BUS_HOST>" "<BAO_HOST>" "<LLM_HOST>"; do
  echo "$h/ -> HTTP $(curl -sS -o /dev/null -w '%{http_code}' --max-time 8 "https://$h/")"
done
curl -sS -o /dev/null -w "bus /healthz -> HTTP %{http_code}\n" --max-time 8 "https://<BUS_HOST>/healthz"
curl -sS -o /dev/null -w "llm /healthz -> HTTP %{http_code}\n" --max-time 8 "https://<LLM_HOST>/healthz"
curl -sS -o /dev/null -w "id discovery -> HTTP %{http_code}\n" --max-time 8 "https://<ID_HOST>/.well-known/openid-configuration"
curl -sS -o /dev/null -w "bao /v1/sys/health -> HTTP %{http_code}\n" --max-time 8 "https://<BAO_HOST>/v1/sys/health"
```

```bash
# Fail-Closed 프로브 3종 (공개 인터넷)
# 1) 무인증 LLM 요청 → 401
curl -sS -w "\nHTTP %{http_code}\n" --max-time 8 "https://<LLM_HOST>/v1/models"
# 2) 서명 없는 GitHub Webhook → 401
curl -sS -X POST -H "Content-Type: application/json" -d '{}' -w "\nHTTP %{http_code}\n" --max-time 8 "https://<BUS_HOST>/v1/webhooks/github"
# 3) Pocket ID OIDC discovery → 200
curl -sS -o /dev/null -w "id discovery -> HTTP %{http_code}\n" --max-time 8 "https://<ID_HOST>/.well-known/openid-configuration"
```

성공 기준(2026-12-30 실측):

| 대상 | 관찰 결과 | 의미 |
| --- | --- | --- |
| `GET https://<ID_HOST>/` | `HTTP 200` | Pocket ID 화면 도달 |
| `GET https://<ID_HOST>/.well-known/openid-configuration` | `HTTP 200` | OIDC discovery 정상 |
| `GET https://<BUS_HOST>/healthz` | `HTTP 200` | agent-bus 정상 |
| `GET https://<BAO_HOST>/` | `HTTP 307` | OpenBao UI 리다이렉트 |
| `GET https://<BAO_HOST>/v1/sys/health` | 초기화 전 `HTTP 501` → 초기화 후 `HTTP 200` | 초기화·언실 상태 반영 |
| `GET https://<LLM_HOST>/healthz` | `HTTP 200` | llm-router 정상 (`/`는 API 전용이라 `404`가 정상) |
| 무인증 `GET https://<LLM_HOST>/v1/models` | `HTTP 401` · `{"error": {"code": "missing_token", ...}}` | Fail-Closed 통과 |
| 무서명 `POST https://<BUS_HOST>/v1/webhooks/github` | `HTTP 401` · `{"error": {"code": "invalid_signature", ...}}` | Fail-Closed 통과 |
| `GET https://<ID_HOST>/.well-known/openid-configuration` | `HTTP 200` | OIDC 개방 통과 |

- 컨테이너 6개가 모두 살아 있는지 같은 VM에서 확인한다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: 4-2·4-3 완료
docker compose ps
```

성공 기준: **6/6** — `agent-bus` · `caddy` · `cloudflared` · `llm-router` · `openbao` · `pocket-id`가 모두 `Up`(가능한 서비스는 `healthy`)다. `bus-mcp`는 `profiles: ["mcp"]`라 여기서 빠져 있는 것이 정상이다.

<a id="step-oidc"></a>
## 4-6. OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) 활성화 — **절차(2026-12-30 소유자 실행 완료 보고)**

> **상태(2026-12-30 갱신): 소유자가 VM 터미널에서 이 절차를 실행해 완료를 보고했다(14:28 KST).** 에이전트는 read-back 출력·브라우저 OIDC 로그인 왕복·Initial Root Token `bao token revoke`를 직접 수집·확인하지 않았다 — 실행 상태 표와 확인 체크리스트는 [day2-verification.md §4-1](day2-verification.md#step-oidc-status)에 있다. 아래 블록은 2026-12-30 클라우드 개통 시점에 안내한 순서를 플레이스홀더로 정리한 것이며, 본편 §4-8에서 실측한 함정(`oidc_client_id`·정책 stdin)을 그대로 따른다.

- **실행 환경:** VM SSH (Debian 12, bash) — **사람이 자기 터미널에서 직접 실행** (Initial Root Token·Client Secret을 에이전트·채팅·로그에 남기지 않는다) · **`cwd`:** `~/ops-infra/deploy/cloud-security-plane`
- **사전 조건:** `openbao` `Initialized: true` · `Sealed: false`(§4-3), 브라우저 `https://<ID_HOST>/setup`에서 관리자 Passkey 등록 완료, Pocket ID에 **Confidential** OIDC Client 생성 완료(OpenBao용 callback `https://<BAO_HOST>/ui/vault/auth/oidc/oidc/callback`과 `http://localhost:8250/oidc/callback`), `.env`에 `SECURITY_PLANE_BAO_OIDC_CLIENT_ID`·`SECURITY_PLANE_BAO_OIDC_CLIENT_SECRET`·`LLM_ROUTER_ALLOWED_SUBS` 입력 완료(§4-4), 관리자 `sub`(UUID) 판독 완료
- `read -rs`는 입력을 화면·셸 기록에 남기지 않는다. Client ID/Secret은 `.env`에서 직접 읽어 변수에만 둔다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) — 사람이 직접 실행 · cwd: ~/ops-infra/deploy/cloud-security-plane
# 사전 조건: 4-3 완료(Initialized true, Sealed false) · .env에 OIDC Client ID/Secret·ALLOWED_SUBS 입력 완료
cd ~/ops-infra/deploy/cloud-security-plane

# 1) Initial Root Token을 화면에 남기지 않고 현재 셸에만 입력
read -rs -p "Initial Root Token: " BAO_TOKEN && echo

# 2) KV v2 엔진 활성화 (이미 켜져 있으면 already in use 메시지로 끝난다)
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao \
  bao secrets enable -path=secret kv-v2

# 3) OIDC 인증 활성화 + Pocket ID 연동 (값은 VM .env에서 읽는다 — client_id/client_secret 이름은 쓰지 않는다)
OIDC_ID=$(grep '^SECURITY_PLANE_BAO_OIDC_CLIENT_ID=' .env | cut -d= -f2-)
OIDC_SECRET=$(grep '^SECURITY_PLANE_BAO_OIDC_CLIENT_SECRET=' .env | cut -d= -f2-)
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao bao auth enable oidc
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao \
  bao write auth/oidc/config \
    oidc_discovery_url="https://<ID_HOST>" \
    oidc_client_id="$OIDC_ID" \
    oidc_client_secret="$OIDC_SECRET" \
    default_role="ops-admin"

# 4) 관리자 정책 + OIDC 역할 (Pocket ID 관리자 sub를 bound_subject에 고정)
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao \
  sh -c 'bao policy write ops-admin - <<EOF
path "secret/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "sys/health" { capabilities = ["read"] }
EOF'
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao \
  bao write auth/oidc/role/ops-admin \
    user_claim="sub" \
    bound_subject="<POCKET_ID_ADMIN_SUB>" \
    bound_audiences="$OIDC_ID" \
    allowed_redirect_uris="https://<BAO_HOST>/ui/vault/auth/oidc/oidc/callback,http://localhost:8250/oidc/callback" \
    token_policies="ops-admin" \
    token_ttl="1h"

# 4-b) read-back 확인 (secret 줄은 거른다): oidc_client_id가 비어 있지 않고 status가 valid여야 한다
docker compose exec -T -e BAO_TOKEN="$BAO_TOKEN" openbao bao read auth/oidc/config | grep -v -i 'secret'

# 5) 셸 메모리에서 변수 제거
unset BAO_TOKEN OIDC_ID OIDC_SECRET
```

- 환경변수 이름: OpenBao CLI는 `BAO_*` 접두를 우선하고 없으면 `VAULT_*`를 읽는다(공식 문서). 위 블록의 `-e BAO_TOKEN="$BAO_TOKEN"`과 같은 자리의 `-e VAULT_TOKEN="$BAO_TOKEN"`은 둘 다 동작한다(실제 실행은 뒤쪽 이름을 썼다).

성공 기준(실행 후 확인할 것 — 소유자 실행 완료 보고, 에이전트 출력 미수집 → [day2-verification.md §4-1](day2-verification.md#step-oidc-status) 체크리스트로 닫는다):

- 2)~4)의 `bao secrets enable`·`bao auth enable`·`bao write`가 각각 `Success!`(또는 이미 있으면 `already in use`)
- 4-b) read-back에 **`oidc_client_id`가 방금 준 값과 같고 비어 있지 않음** · `oidc_discovery_url https://<ID_HOST>` · `default_role ops-admin` · **`status valid`**
- 브라우저: `https://<BAO_HOST>/ui` → Method **OIDC** · Role `ops-admin` → Pocket ID Passkey 승인 → OpenBao 대시보드 진입

<a id="traps"></a>
## 5. 클라우드 개통 함정 3선 요약 (#8~#10)

본편 [`README.md` §5](README.md#traps)의 함정 #1~#7에 이어지는 번호다. #6(Origin CA·`noTLSVerify`)·#7(`gcpckms` IAM)은 본편에 있다.

| # | 증상(실측) | 원인 | 해결 | 확인 |
| --- | --- | --- | --- | --- |
| 8 ([§4-4](#step-pocketid-sub)) | `LLM_ROUTER_ALLOWED_SUBS`·`bound_subject`에 VM 서비스 계정 이메일을 넣어 JWT 허용·OIDC 바인딩이 성립하지 않음 | 두 값은 Pocket ID 사용자 UUID(JWT `sub`)를 요구한다. GCP 서비스 계정은 GCP API용 신원 | Pocket ID `users.id`(관리자, `is_admin`) UUID를 읽어 `.env`와 `bound_subject`에 넣는다 | helper 조회에서 UUID 확인 · 로그인 후 200 |
| 9 ([§4-4](#step-pocketid-sub)) | `sqlite3.OperationalError: no such table: users` | `/app/data`에 `francis.db`·`pocket-id.db` 두 `.db`가 있어 첫 `.db` 선택이 `francis.db`를 집음 | `file:/data/pocket-id.db?mode=ro`, `uri=True`로 명시 | `SELECT id, username, is_admin FROM users`가 행을 반환 |
| 10 ([§4-4](#step-pocketid-sub)) | `docker compose exec pocket-id sh` 불가 | Pocket ID v3.5.0 이미지는 distroless라 `$PATH`에 `sh`가 없음 | `--rm -v security-plane_pocketid_data:/data:ro python:3.12-slim python3 -c ...` helper로 읽기 전용 조회 | helper가 관리자 UUID 출력 |

> 후속 함정 #11(GitHub App 통합 토큰 `/repos/<REPO>/hooks` 403)·#12(Windows 터미널 여러 줄 `with-env` 깨짐)는 [day2-verification.md §5](day2-verification.md#traps)에 있다.

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 값 | 공개 저장소(이 문서)에 쓰는 것 | 실제 값이 있어야 하는 곳 |
| --- | --- | --- |
| 도메인·공개 호스트 4개 | `<DOMAIN>` · `<ID_HOST>` · `<BUS_HOST>` · `<BAO_HOST>` · `<LLM_HOST>`(`example.com`) | VM `.env`, Cloudflare 대시보드 |
| 프로젝트·존·VM·SSH 사용자 | `<GCP_PROJECT_ID>` · `<ZONE>` · `<VM_NAME>` · `<SSH_USER>` | 로컬 `~/.ssh/config`·`.env` |
| Pocket ID 관리자 `sub`(UUID) | `<POCKET_ID_ADMIN_SUB>` | VM `.env`·OpenBao OIDC 역할 |
| OIDC Client ID/Secret | `<CLIENT_ID>` · `<CLIENT_SECRET>` | Pocket ID·VM `.env`·금고 |
| 터널 ID·토큰 | `<CF_TUNNEL_ID>` · `<TUNNEL_TOKEN>` | Cloudflare 대시보드·VM `.env` |
| Recovery Key·Initial Root Token | 없음(명령만, 사람이 직접 실행) | 오프라인 2곳 분리 보관 |
| Tailscale 주소·호스트 키 지문 | `<TAILNET_IP>` · 없음 | VM·`known_hosts` |

- `.env`는 `.gitignore` 대상이라 커밋하지 않는다. 문서·PR·로그에는 상태 코드·`true/false`·개수·에러 코드만 남기고, 응답의 클러스터 ID·서버 시간·UUID·토큰은 인용하지 않는다.

<a id="evidence"></a>
## 7. 검증 결과·범위 (2026-12-30 클라우드 실측)

### 실측 통과 (실제 응답에서 확인)

| 항목 | 결과 |
| --- | --- |
| Windows Nushell `~/.ssh/config` IAP `ProxyCommand` | `path join`·`str contains` 가드로 중복 없이 추가, `ssh <SSH_ALIAS>` 한 줄 접속(`IAP_OK`) · `HostKeyAlias` 첫 연결 지문 확인 `yes` 1회 |
| Cloudflare Named Tunnel 4개 경로 | `id`·`bus`·`bao`·`llm` → `https://caddy:443`, 경로별 `originServerName` + `noTLSVerify ON` 적용 후 4개 호스트 응답 |
| `id.<domain>` | `/` → `HTTP 200` · `/.well-known/openid-configuration` → `HTTP 200` |
| `bus.<domain>` | `/healthz` → `HTTP 200` |
| `bao.<domain>` | `/` → `HTTP 307` · `/v1/sys/health` 초기화 전 `501` → 초기화 후 `200` |
| `llm.<domain>` | `/healthz` → `HTTP 200` · `/` → `HTTP 404`(API 전용) |
| OpenBao `gcpckms` 자동 언실 회복 | `roles/cloudkms.viewer` 부여 후 재시작 반복 중단 · `bao status` `Seal Type gcpckms` · `Initialized false` · `Sealed true`(초기화 전 정상) · `PermissionDenied` 로그 0건 |
| OpenBao `operator init` | VM에서 `-recovery-shares=1 -recovery-threshold=1` 실행 → `Seal Type gcpckms` · `Recovery Seal Type shamir`(`1/1`) · `Initialized true` · `Sealed false` · `HA Mode active` · `Storage Type raft` · `Committed/Applied Index 32` · `openbao` `healthy` |
| 컨테이너 | **6/6** `Up`/`healthy` — `agent-bus` · `caddy` · `cloudflared` · `llm-router` · `openbao` · `pocket-id` |
| Fail-Closed 프로브 | 무인증 `GET /v1/models` → `401 missing_token` · 무서명 `POST /v1/webhooks/github` → `401 invalid_signature` · OIDC discovery → `200` |
| Pocket ID 관리자 `sub` 판독 | 읽기 전용 helper(`pocket-id.db`)에서 관리자 UUID 확인 — 값은 비공개 |

### 확인 안 함 · 실행 전 (정직 분리)

- **§4-6 OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) 활성화**: 이 문서 작성 시점에는 실행 전 절차였다. 같은 날 14:28 KST 소유자가 VM 터미널에서 실행해 완료를 보고했고, **에이전트는 read-back 출력·브라우저 OIDC 로그인 왕복을 수집·확인하지 않았다** — [day2-verification.md §4-1](day2-verification.md#step-oidc-status)에 실행 상태와 확인 체크리스트를 적었다.
- `noTLSVerify: ON`은 클라우드 개통에 적용한 ① 구성이다. 검증까지 켜는 ② `noTLSVerify: false + originServerName + caPool`은 본편 [§4-10](README.md#step-origin-ca)의 공식 문서 기반 경로이며 실기 재현은 확인 안 했다.
- `bus-mcp`(`profiles: ["mcp"]`)는 6컨테이너 기동에 포함하지 않았다.
- VM 재부팅 후 `gcpckms` 자동 언실 재검증, Recovery Key 1-of-1의 오프라인 2곳 보관 리허설, Initial Root Token `bao token revoke`는 이 기록 범위 밖이다.
- GitHub Webhook 일괄 등록·`delete_branch_on_merge` 설정은 [day2-verification.md §4-2](day2-verification.md#step-repo-settings)에서 이어서 다룬다. 기존 DPAPI `.osec` 이관은 다음 단계다([§9](#limits)).
- 이 문서의 Nushell 블록 2개는 Nushell 0.118.0 `nu --no-config-file --ide-check` 진단에서 Error 0건이고, `~/.ssh/config` append 블록은 임시 홈에서 두 번 실행해 1회 append·2회째 `already present`를 확인했다. bash 블록 10개는 `bash -n` 구문 검사를 통과했다. 4-1~4-5는 실측 실행과 같고, 4-6은 소유자가 실행 완료를 보고한 절차다.

<a id="sources"></a>
## 8. 공식 근거

- OpenBao — [`operator init`](https://openbao.org/docs/commands/operator/init/) · [JWT/OIDC auth API(`oidc_client_id`·`oidc_client_secret`·`bound_subject`)](https://openbao.org/docs/api/auth/jwt/) · [`gcpckms` seal](https://openbao.org/docs/configuration/seal/gcpckms/) · [Operator quick start](https://openbao.org/docs/get-started/operator-qs/)
- Cloudflare Tunnel — [Origin parameters(`originServerName`·`noTLSVerify`·`caPool`)](https://developers.cloudflare.com/tunnel/reference/origin-parameters/) · [Troubleshoot HTTPS origins(SNI·Origin Server Name)](https://developers.cloudflare.com/tunnel/troubleshooting/https-origins/) · [Set up Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/get-started/)
- Google Cloud — [IAP TCP forwarding](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding) · [`gcloud compute start-iap-tunnel`](https://docs.cloud.google.com/sdk/gcloud/reference/compute/start-iap-tunnel) · [Cloud KMS roles and permissions(`roles/cloudkms.viewer`)](https://docs.cloud.google.com/iam/docs/roles-permissions/cloudkms)
- Pocket ID — [Installation](https://pocket-id.org/docs/setup/installation) · [Create your admin account](https://pocket-id.org/docs/setup/first-admin) · [Connect your first app(Confidential·Callback URL)](https://pocket-id.org/docs/setup/connect-an-app)
- SSH — [`ssh_config` HostKeyAlias](https://man.openbsd.org/ssh_config#HostKeyAlias) · SQLite — [URI filenames(`mode=ro`)](https://www.sqlite.org/uri.html)
- Nushell — [`path join`](https://www.nushell.sh/commands/docs/path_join.html) · [`str contains`](https://www.nushell.sh/commands/docs/str_contains.html) · [`save`](https://www.nushell.sh/commands/docs/save.html) · [`input`](https://www.nushell.sh/commands/docs/input.html)

<a id="limits"></a>
## 9. 한계·범위 밖

- 본편 [`README.md`](README.md)의 로컬 클린 설치(§4-1~§4-9)·Origin CA 검증 트레이드오프(§4-10)·`gcpckms` IAM(§4-11)은 반복하지 않는다.
- 이 문서는 **2026-12-30 클라우드 개통·검증**과 **§4-6 절차**만 담는다. GitHub Webhook 일괄 등록·레포 설정(`setup-repo-settings.nu ↔ verify-repo-settings.nu`)·소비자 토큰 최소 권한·Day-2 재검증은 형제 문서 [day2-verification.md](day2-verification.md)에 이어서 정리했다. 기존 DPAPI `.osec` 34개 확인·이관, VM 중복 클론 정리는 후속 단계로 남긴다.
- Terraform 프로비저닝(`infra/cloud-security-plane/terraform/`)·Cloud KMS 키 회전·Raft 다중 노드·백업/복구 리허설은 다루지 않는다(정본: 비공개 `ooMia/ops-infra` `deploy/cloud-security-plane/README.md`·`infra/cloud-security-plane/terraform/README.md`).
