# Security Plane 클린 설치·OIDC·시크릿 이관 플레이북 (security-plane)

빈 상태에서 **`OpenBao v2.7.4`(시크릿 SSOT) + `Pocket ID v3.5.0`(Passkey → OIDC IdP) + `Caddy v2.11.9`(TLS 종단) + `cloudflared 2026.12.2`(선택 Cloudflare Tunnel)** 스택을 띄우고, **사람 Passkey 신원·OpenBao OIDC 연동**과 **로컬 DPAPI `.osec` 비밀값 → `OpenBao` KV v2 일괄 이관(평문 노출 0)**까지 실제로 끝까지 성공·검증한 명령과 함정만 모은 모듈형 플레이북이다. 2026-12-30 클라우드 전환에서 실측한 **Cloudflare Origin CA 신뢰 경계(`noTLSVerify` vs `originServerName` + `caPool`)**와 **OpenBao `gcpckms` 외부 플러그인 IAM 권한(`cloudkms.cryptoKeys.get`)** 함정을 [§4-10](#step-origin-ca)·[§4-11](#step-gcpckms)에 보강했다. 클라우드(`deploy/cloud-security-plane/`) 개통·6컨테이너/4도메인 Fail-Closed 검증·Pocket ID `sub` 판독·실행 전 OIDC 절차는 형제 문서 [cloud-bringup.md](cloud-bringup.md)에 이어서 정리했다. 셸은 **Windows Native Nushell 0.118.0** 한 줄 명령을 기본으로 하고, 모든 Nu 블록은 같은 버전의 `nu --ide-check 0`을 통과해야 한다.

> **개인정보·실값 없음.** 실제 호스트명·터널 ID·OIDC Client ID/Secret·클러스터 ID·계정 ID·프로젝트 ID·KMS 키 이름·서비스 계정·토큰·루트 키·`.osec` 키 이름 목록·개인 경로는 공개 저장소에 쓰지 않는다. 이 문서의 값은 전부 플레이스홀더다: `<BAO_HOST>`(예 `bao.example.com`), `<ID_HOST>`(예 `id.example.com`), `<ZONE>`(예 `example.com`), `<data-root>`, `<repo>`, `<user-home>`, `<compose-dir>`, `<TUNNEL_ID>`, `<OIDC_CLIENT_ID>`, `<OIDC_CLIENT_SECRET>`, `<CLUSTER_ID>`, `<GCP_PROJECT_ID>`, `<KMS_LOCATION>`, `<KEY_RING>`, `<CRYPTO_KEY>`, `<VM_SERVICE_ACCOUNT>`, `<ORIGIN_CA_ROOT>`.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 없애는가 | [§1](#purpose) |
| 아키텍처·저장소 근거 | 스택 경계, `ooMia/ops-infra` PR #27·#28 | [§2](#architecture) |
| 플레이스홀더·사전 조건·실행 환경 | 변수표, 버전, 공통 사전 조건 | [§3](#variables) |
| 4-1 클론 + `.env` 생성 | 도메인·데이터 루트·암호키 비노출 생성 | [§4-1](#step-env) |
| 4-2 TLS 인증서 2쌍 | `alpine/openssl` Docker로 SAN 자체서명 | [§4-2](#step-tls) |
| 4-3 기동 + 1회 chown | **함정 #1** `cap_drop: [ALL]`·Named Volume 권한 | [§4-3](#step-chown) |
| 4-4 Shamir 2-of-3 초기화·언실 | 화면 비노출 JSON 저장, 조각 2개 언실 | [§4-4](#step-init) |
| 4-5 KV v2·선언형 감사·헬스체크 | `secret/`, `audit.jsonl`, 종단간 HTTPS | [§4-5](#step-kv) |
| 4-6 Cloudflare Tunnel | **함정 #2** `Origin Server Name`·502 TLS 해소 | [§4-6](#step-tunnel) |
| 4-7 Pocket ID Passkey·OIDC Client | **함정 #3** `/setup` vs `/login`, 기밀 클라이언트 | [§4-7](#step-pocketid) |
| 4-8 OpenBao OIDC 연동 | **함정 #4** 정책 stdin·`oidc_client_id`·role 필드 | [§4-8](#step-oidc) |
| 4-9 `.osec` → OpenBao 이관 | **함정 #5** `ops-secret` 서브커맨드·glob·평문 비노출 | [§4-9](#step-migrate) |
| 4-10 Cloudflare Origin CA·TLS 검증 강화 | **함정 #6** `noTLSVerify` vs `originServerName`+`caPool` 신뢰 경계 | [§4-10](#step-origin-ca) |
| 4-11 OpenBao `gcpckms` 자동 언실 IAM | **함정 #7** `cloudkms.cryptoKeys.get` → `roles/cloudkms.viewer` | [§4-11](#step-gcpckms) |
| 클라우드 개통·검증(형제 문서) | 6컨테이너·4도메인 Fail-Closed 프로브·Pocket ID `sub` 판독·IAP `~/.ssh/config`·OIDC 절차 | [cloud-bringup.md](cloud-bringup.md) |
| 후속 개통·Day-2 검증(형제 문서) | OpenBao OIDC 실행 상태·활성 레포 7개 Webhook/`delete_branch_on_merge` 일괄 설정·Day-2 프로브·소비자 `read` 스코프·함정 #11~#12 | [day2-verification.md](day2-verification.md) |
| Webhook E2E·토큰 분리(형제 문서) | 최소 권한 토큰 분리(`<ADMIN>` 유지 + `<CONSUMER>` `["read"]`)·원자적 `.env` 교체·댓글→Webhook→SQLite 종단 지연 측정·소비자 경계 함정 #13~#15 | [webhook-e2e-and-token-split.md](webhook-e2e-and-token-split.md) |
| 함정 7선 요약 | 증상 → 원인 → 해결 → 확인 | [§5](#traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 검증 결과·범위 | 실측 vs 미검증(정직 분리) | [§7](#evidence) |
| 공식 근거 | 확인한 공식 문서 | [§8](#sources) |
| 한계·범위 밖 | 배치로 미룬 운영 과제 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 새 금고 하나를 **빈 디렉터리에서** 띄워 `Shamir 2-of-3` 초기화·언실·KV v2·감사 로그·HTTPS 종단까지 확인한다.
- 사람 신원은 **Pocket ID Passkey**(도메인에 묶인 WebAuthn)로, 기계·앱 인증은 **OpenBao OIDC**로 잇는다. 공개 포트는 0개(로컬 루프백 게시만)로 두고, 공개 진입만 Cloudflare Named Tunnel이 맡는다.
- 로컬 `.osec`(DPAPI) 비밀값을 **평문을 화면·argv·파일·로그에 남기지 않고** `OpenBao` KV v2로 일괄 이관한다.

### 적용 조건 (이럴 때 쓴다)

- Docker Engine + compose 플러그인(Windows Docker Desktop·macOS·Linux 동일)으로 보안 평면을 새로 세울 때
- Cloudflare Tunnel 뒤의 HTTPS origin(Caddy + 파일 인증서)에서 `502`·`tls: internal error`를 겪을 때 — [함정 #2](#step-tunnel)
- OpenBao OIDC config를 썼는데 read-back의 `oidc_client_id`가 비어 있을 때 — [함정 #4](#step-oidc)
- Nushell 0.118에서 `ops-secret` 목록·이관 스크립트를 짜다가 막혔을 때 — [함정 #5](#step-migrate)
- Cloudflare Origin CA 인증서로 바꾼 뒤 `cloudflared` → Caddy 구간 TLS 검증을 켜고 싶을 때 — [함정 #6](#step-origin-ca)
- OpenBao `gcpckms` 자동 언실이 `Permission 'cloudkms.cryptoKeys.get' denied`로 재시작할 때 — [함정 #7](#step-gcpckms)

### 적용하지 않을 때

- 이미 운영 중인 금고의 키 회전·정책 변경 — 이 플레이북은 **클린 설치와 최초 이관**만 다룬다
- 비밀값 **값 자체**를 공유해야 하는 상황 — 값은 금고에만 두고 문서·채팅·로그에는 이름만 쓴다

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| `bao operator init` 출력을 그대로 화면에 남김 | 언실 조각·루트 토큰이 터미널 버퍼·대화 기록에 남는다 | `-format=json \| save -f <파일>`로 저장하고 개수·임계값만 출력([§4-4](#step-init)) |
| `docker compose run --user 0`으로 볼륨 권한 수정 | 서비스의 `cap_drop: [ALL]`이 `CAP_CHOWN`도 막아 `Operation not permitted`가 난다 | 일회용 `alpine` 컨테이너로 볼륨 4개만 `chown`([§4-3](#step-chown)) |
| Tunnel origin에 `https://caddy:443` + No TLS Verify만 설정 | SNI가 `caddy`로 가서 Caddy 인증서와 어긋나 `502` | 경로마다 **Origin Server Name = 실제 호스트명**([§4-6](#step-tunnel)) |
| Origin CA 인증서를 설치하고 `noTLSVerify: true`를 영구 유지 | 암호화는 유지되지만 만료·호스트 불일치·신뢰 체인을 검증하지 않아 설정 오류를 숨긴다 | `originServerName` + Origin CA 루트 `caPool` 마운트, `noTLSVerify: false`([§4-10](#step-origin-ca)) |
| OpenBao `gcpckms`에 `roles/cloudkms.cryptoKeyEncrypterDecrypter`만 부여 | 이 역할에는 `cloudkms.cryptoKeys.get`가 없어 seal 초기화가 `PermissionDenied`로 실패한다 | 같은 키에 `roles/cloudkms.viewer` 추가(또는 `cloudkms.cryptoKeys.get`만 담은 커스텀 역할)([§4-11](#step-gcpckms)) |
| OIDC config에 `client_id`·`client_secret` 전송 | OpenBao가 HTTP 204로 조용히 무시하고 `oidc_client_id`가 빈 값이 된다 | `oidc_client_id`·`oidc_client_secret` + read-back 확인([§4-8](#step-oidc)) |
| 비밀값을 `bao kv put` 인자·환경변수로 넘김 | argv·프로세스 목록·로그에 평문이 남는다 | JSON을 **stdin 파이프**로만 보내고 `complete`로 출력 흡수([§4-9](#step-migrate)) |
| 문자열 `"*.osec"`로 `ls` | Nushell 0.118은 문자열을 glob으로 확장하지 않는다 | `ls <dir> \| where {\|f\| $f.name \| str ends-with ".osec"}`([함정 #5](#step-migrate)) |
| `--context` 없이 복호화 실패를 빈 값으로 이관 | 빈 비밀값이 금고에 덮여 원본을 잃는다 | `try`로 `--context $name` 재시도, 빈 값이면 `decrypt_failed`로 남기고 쓰지 않음([§4-9](#step-migrate)) |

<a id="architecture"></a>
## 2. 아키텍처·저장소 근거

```
공개 인터넷 (사람 브라우저 Passkey/OIDC · 에이전트)
        │  Cloudflare Named Tunnel (무료 티어, $0)
        ▼
cloudflared 2026.12.2 — profiles: ["tunnel"] · 게시 포트 0 · outbound 전용 · mem 64m
        │  https://caddy:443  (경로마다 Origin Server Name = <BAO_HOST> | <ID_HOST>)
        ▼
caddy:2.11.9-alpine — TLS 종단 · 리버스 프록시 · 127.0.0.1:18080→:80(/healthz만) · 127.0.0.1:18443→:443 · mem 64m
        ├── edge (internal: true) ──► pocket-id v3.5.0 :1411 (Passkey→OIDC IdP, uid 65532:65532, mem 128m)
        └── vault (egress 허용)    ──► openbao/openbao:2.7.4 :8200 (KV v2·OIDC·Raft·audit, uid 100:1000, mem 192m)

호스트 bind 1곳: <data-root>/caddy/tls → /etc/caddy/tls:ro  (bao.{crt,key} · id.{crt,key})
Named Volume 6개: security-plane_{caddy_data,caddy_config,openbao_data,openbao_audit,pocketid_data,pocketid_cache}
```

- **저장소 정본:** 비공개 [`ooMia/ops-infra`](https://github.com/ooMia/ops-infra) `deploy/security-plane/`. 이 플레이북은 그 저장소의 compose·설정을 그대로 쓰며, 실행 명령만 실제 성공 순서로 뽑았다.
- **기반 PR #27**([PR](https://github.com/ooMia/ops-infra/pull/27), `357571a`): `deploy/security-plane/` 최초 추가 — 공식 이미지 3종(`openbao/openbao:2.7.4`, `ghcr.io/pocket-id/pocket-id:v3.5.0`, `caddy:2.11.9-alpine`) 분리, 공개 포트 0개, `edge` internal/vault 분리, 선언형 `audit "file" "file"`, **`oidc_client_id` 함정 가드**(`scripts/verify-oidc-config.py`), `scripts/setup.nu ↔ verify.nu` 쌍. 공식 실바이너리 3종을 직접 실행해 검증(오프라인 테스트 42/42).
- **기반 PR #28**([PR](https://github.com/ooMia/ops-infra/pull/28), `9571dbe`): **OS 공통 Named Volume 6개** 기본화(호스트 bind는 TLS 디렉터리 1곳만) + **`cloudflare/cloudflared:2026.12.2` `profiles: ["tunnel"]`** 추가(기본 `up -d`는 3컨테이너, `--profile tunnel`일 때 4컨테이너). 메모리 예산 기본 384m / tunnel 포함 448m(`e2-micro` 1GB 예산). 오프라인 테스트 43/43.
- **실행 당시 메모(정직 기록):** 최초 기동(4-1~4-5)은 PR #28 머지 전이라 같은 Named Volume 6개를 임시 override 파일로 얹어 실행했고, 4-6 터널 기동 때 `git pull`로 머지된 공통 `compose.yaml`을 받아 `--profile tunnel up -d cloudflared`가 성공했다. 지금 재현할 때는 **임시 override 없이 저장소의 `compose.yaml` 하나로 같은 구성**을 만든다. 컨테이너 uid 실측(`openbao 100:1000`, `pocket-id 65532:65532`, `caddy` root)은 PR #27·#28의 이미지 메타 실측값이다.
- **클라우드 실측(2026-12-30):** 같은 스택을 GCP VM의 `deploy/cloud-security-plane/`으로 옮기며 `gcpckms` 자동 언실·Cloudflare Origin CA·별도 Named Tunnel을 붙였다. 이 과정의 TLS 신뢰 경계는 [§4-10](#step-origin-ca), KMS IAM 함정은 [§4-11](#step-gcpckms)에 보강했다. 실제 개통·검증(6컨테이너·4도메인·Fail-Closed 프로브·Pocket ID `sub` 판독·실행 전 OIDC 절차)은 [cloud-bringup.md](cloud-bringup.md)에, 개통 직후의 후속 개통(OpenBao OIDC 실행·활성 레포 7개 Webhook 일괄 설정)과 Day-2 재검증은 [day2-verification.md](day2-verification.md)에, 그 뒤 토큰 분리·댓글→Webhook E2E 측정·소비자 경계 함정은 [webhook-e2e-and-token-split.md](webhook-e2e-and-token-split.md)에 정리했다.

<a id="variables"></a>
## 3. 플레이스홀더·사전 조건·실행 환경

### 변수

| 플레이스홀더 | 의미 | 예 |
| --- | --- | --- |
| `<repo>` | `ooMia/ops-infra` 클론 폴더. **모든 명령의 `cwd`** | `<workspace>/ops-infra` |
| `<compose-dir>` | compose·설정 디렉터리 | `deploy/security-plane`(로컬 구성) · `deploy/cloud-security-plane`(GCP 클라우드 구성) |
| `<data-root>` | 호스트 데이터 루트. 호스트 bind는 `<data-root>/caddy/tls` 한 곳뿐 | Windows `D:/ops-data/security-plane` · Linux `/srv/ops-data/security-plane` |
| `<BAO_HOST>` · `<ID_HOST>` | 공개 호스트. `.env`·TLS·Tunnel·OIDC discovery가 **모두 같은 값**이어야 한다 | `bao.example.com` · `id.example.com` |
| `<ZONE>` | Origin CA 인증서가 덮는 도메인(와일드카드 `*.<ZONE>`) | `example.com` |
| `<user-home>` | `.osec` 폴더의 홈. Windows Native는 `$env.USERPROFILE` | `<user-home>/.config/nu-ops-secret` |
| `<ORIGIN_CA_ROOT>` | 호스트에 둔 Cloudflare Origin CA 루트 PEM 경로 | `<data-root>/cloudflared/origin_ca_rsa_root.pem` |
| `<GCP_PROJECT_ID>` · `<KMS_LOCATION>` · `<KEY_RING>` · `<CRYPTO_KEY>` · `<VM_SERVICE_ACCOUNT>` | GCP Cloud KMS 자원·VM 서비스 계정. 실제 값은 비공개 | `<gcp-project>` · `us-west1` · `<key-ring>` · `<crypto-key>` · `<sa>@<gcp-project>.iam.gserviceaccount.com` |
| `<TUNNEL_ID>` · `<OIDC_CLIENT_ID>` · `<OIDC_CLIENT_SECRET>` · `<CLUSTER_ID>` | 실제 값은 비밀/비공개. 문서·채팅·로그에 쓰지 않는다 | — |

### 공통 실행 환경

- **셸:** Windows Native **Nushell 0.118.0** (Linux/macOS에서도 같은 Nu 문법, 단 `curl.exe`/`NUL`은 `curl`/`/dev/null`로 바꾼다)
- **`cwd`:** `<repo>` (저장소 루트). 예외는 명령마다 표기한다
- **사전 조건:** Docker Engine + compose 플러그인, `git`, `curl`, (4-8 OIDC discovery용) 공개 HTTPS, (4-9) `nu_plugin_ops_secret` 등록됨
- **검증된 버전:** `OpenBao v2.7.4`(commit `2026-12-17T15:05:40Z`) · `Pocket ID v3.5.0` · `Caddy v2.11.9` · `cloudflared 2026.12.2` · `Nushell 0.118.0`
- **Nu 블록 검증:** 이 문서의 모든 Nushell 코드 블록은 `nu --ide-check 0`으로 파싱·문법을 확인한다

<a id="step-env"></a>
## 4-1. 클론 + `deploy/security-plane/.env` 생성

- 실행 환경: Windows Native Nushell 0.118.0 · `cwd`: `<workspace>` → `<repo>` · 사전 조건: `git` 네트워크, `<data-root>` 부모에 쓰기 권한
- `.env` 키 12개 중 비밀 4개(`*_POCKETID_ENCRYPTION_KEY`, `*_BAO_OIDC_CLIENT_ID/SECRET`, `*_CF_TUNNEL_TOKEN`)는 `.env.example`에 `replace-me`만 있다.

```nu
mkdir <workspace>
cd <workspace>
git clone https://github.com/ooMia/ops-infra.git
cd ops-infra
ls deploy/security-plane
cp deploy/security-plane/.env.example deploy/security-plane/.env
open --raw deploy/security-plane/.env | lines | where {|l| not ($l | str starts-with "#") and ($l | str length) > 0}
```

성공 기준: `compose.yaml`, `Caddyfile`, `openbao/`, `scripts/`, `README.md`가 보이고, `.env` 키 12개가 출력된다.

### 도메인·데이터 루트·Pocket ID 암호키 설정 (키 비노출)

- 실행 환경: Windows Native Nushell 0.118.0 · `cwd`: `<repo>` · 사전 조건: 4-1 `.env` 복사 완료
- `random chars --length 32`로 만든 값을 **출력하지 않고** `.env`에만 쓴다(16자 이상 요구를 채운다).

```nu
let env_path = "deploy/security-plane/.env"
let key = (random chars --length 32)
(open --raw $env_path
  | str replace "bao.example.com" "<BAO_HOST>"
  | str replace "id.example.com" "<ID_HOST>"
  | str replace "SECURITY_PLANE_DATA_ROOT=/srv/ops-data/security-plane" "SECURITY_PLANE_DATA_ROOT=<data-root>"
  | str replace "SECURITY_PLANE_POCKETID_ENCRYPTION_KEY=replace-me" $"SECURITY_PLANE_POCKETID_ENCRYPTION_KEY=($key)"
  | save -f $env_path)
mkdir <data-root>/caddy/tls
print "ENV_UPDATED_OK (encryption key saved, not printed)"
```

성공 기준: `ENV_UPDATED_OK (encryption key saved, not printed)` 한 줄만 출력되고 키 값은 화면에 0회 나타난다. `SECURITY_PLANE_CF_TUNNEL_TOKEN`은 4-6에서 채운다.

<a id="step-tls"></a>
## 4-2. SAN 자체서명 TLS 인증서 2쌍 발급

- 실행 환경: Windows Native Nushell 0.118.0 + Docker · `cwd`: `<repo>` · 사전 조건: 4-1의 `<data-root>/caddy/tls` 존재, 호스트에 `openssl` 없어도 된다
- Caddy는 자동 ACME를 끄고 `bao.{crt,key}`·`id.{crt,key}` 4파일을 읽는다. `-addext subjectAltName=DNS:<host>`가 없으면 SNI 검증에서 실패한다.

```nu
docker run --rm -v "<data-root>/caddy/tls:/tls" alpine/openssl req -x509 -newkey rsa:2048 -nodes -keyout /tls/bao.key -out /tls/bao.crt -days 365 -subj "/CN=<BAO_HOST>" -addext "subjectAltName=DNS:<BAO_HOST>"
docker run --rm -v "<data-root>/caddy/tls:/tls" alpine/openssl req -x509 -newkey rsa:2048 -nodes -keyout /tls/id.key -out /tls/id.crt -days 365 -subj "/CN=<ID_HOST>" -addext "subjectAltName=DNS:<ID_HOST>"
ls <data-root>/caddy/tls
```

성공 기준: `bao.crt` · `bao.key` · `id.crt` · `id.key` 4파일. Cloudflare Tunnel은 4-6처럼 **No TLS Verify ON + Origin Server Name**이면 이 자체서명서도 통한다. Cloudflare Origin CA로 바꿔도 4-6 절차는 같고, 검증까지 켜는 방법은 [§4-10](#step-origin-ca).

<a id="step-chown"></a>
## 4-3. 기동 + Named Volume 1회 chown — **함정 #1**

- 실행 환경: Windows Native Nushell 0.118.0 + Docker · `cwd`: `<repo>` · 사전 조건: 4-1·4-2 완료
- 먼저 기본 3컨테이너를 올린다.

```nu
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml up -d
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml ps
```

### 함정 #1 — `cap_drop: [ALL]` + 새 Named Volume 권한

첫 기동에서 `openbao`가 아래처럼 죽는다. 새 Named Volume이 `root:root`로 만들어졌는데 이미지 uid는 `100:1000`이고, 서비스에 `cap_drop: [ALL]`이 걸려 스스로 `chown`할 수 없기 때문이다(Pocket ID는 `65532:65532`).

```text
error initializing storage of type raft: failed to create fsm: failed to open bolt file: open /openbao/data/vault.db: permission denied
```

`docker compose run --user 0`으로 바꾸려 해도 소용없다 — `cap_drop: [ALL]`이 컨테이너 cap을 그대로 이어받아 막힌다.

```nu
# 실패한 시도 (함정 #1)
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml run --rm --user 0 --entrypoint sh openbao -c "chown -R 100:1000 /openbao/data /openbao/audit"
# → chown: /openbao/data: Operation not permitted
```

**해결: 서비스의 `cap_drop: [ALL]`을 풀지 않고**, 기본 capability를 가진 일회용 `alpine` 컨테이너로 볼륨 4개만 `chown`한 뒤 재시작한다. `-v`에 **볼륨 이름**(`security-plane_<키>`, compose `volumes.name`으로 고정)을 그대로 쓴다.

```nu
docker run --rm -v security-plane_openbao_data:/data -v security-plane_openbao_audit:/audit alpine sh -c "chown -R 100:1000 /data /audit && ls -ld /data /audit"
docker run --rm -v security-plane_pocketid_data:/data -v security-plane_pocketid_cache:/cache alpine sh -c "chown -R 65532:65532 /data /cache && ls -ld /data /cache"
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml restart openbao pocket-id
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml ps
```

성공 기준: `ls -ld`가 openbao 쪽 `100 1000`, pocket-id 쪽 `65532 65532`를 보여 주고, 재시작 뒤 `openbao` · `pocket-id`가 죽지 않고 `Up`을 유지한다(초기화 전 `openbao` healthcheck는 unhealthy가 정상). `caddy`는 이미지가 root라 `chown`하지 않는다.

<a id="step-init"></a>
## 4-4. OpenBao Shamir 2-of-3 초기화 → 조각 2개 언실

- 실행 환경: Windows Native Nushell 0.118.0 + Docker · `cwd`: `<repo>` · 사전 조건: 4-3 완료, `<data-root>/openbao-init.json`이 아직 없다
- **딱 한 번만** 실행한다. `-format=json` 출력을 **파일로만** 저장하고 화면에는 개수·임계값만 찍는다.

```nu
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T openbao bao operator init -key-shares=3 -key-threshold=2 -format=json | save -f <data-root>/openbao-init.json
let init = (open <data-root>/openbao-init.json)
print $"initialized_keys=($init.unseal_keys_b64 | length) threshold=($init.unseal_threshold)"
```

```nu
let init = (open <data-root>/openbao-init.json)
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T openbao bao operator unseal $init.unseal_keys_b64.0 | lines | where {|l| not ($l | str contains "Key")}
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T openbao bao operator unseal $init.unseal_keys_b64.1 | lines | where {|l| not ($l | str contains "Key")}
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T openbao bao status
```

성공 기준: `initialized_keys=3 threshold=2` → 마지막 `bao status`에 `Seal Type shamir` · `Initialized true` · `Sealed false` · `Total Shares 3` · `Threshold 2` · `Version 2.7.4` · `Storage Type raft`가 보인다. `openbao-init.json`에는 언실 조각 3개와 루트 토큰이 들어 있으니 채팅·저장소·화면에 절대 붙여 넣지 않는다. 조각 2개 이상의 오프라인 백업과 임시 파일 삭제 절차는 [§9](#limits)의 별도 운영 과제다.

<a id="step-kv"></a>
## 4-5. `secret/` KV v2 활성 + 선언형 감사 확인 + 종단간 HTTPS 헬스체크

- 실행 환경: Windows Native Nushell 0.118.0 + Docker · `cwd`: `<repo>` · 사전 조건: 4-4 완료(`Sealed false`)
- 감사 장치는 `openbao/config.hcl`의 **선언형 `audit "file" "file"`**이 이미 켜 둔다. OpenBao 2.4+에서 API `bao audit enable`는 400으로 거부되므로 호출하지 않는다(PR #27 실측). 새 금고에는 `secret/` 마운트가 없어 KV v2를 직접 켠다.

```nu
let root = (open <data-root>/openbao-init.json).root_token
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T -e $"BAO_TOKEN=($root)" openbao bao secrets enable -path=secret -version=2 kv
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T -e $"BAO_TOKEN=($root)" openbao bao secrets list
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml exec -T openbao wc -l /openbao/audit/audit.jsonl
curl.exe -s -o NUL -w "caddy_http=%{http_code}\n" http://127.0.0.1:18080/healthz
curl.exe -sk --resolve <ID_HOST>:18443:127.0.0.1 -o NUL -w "pocket_id_https=%{http_code}\n" https://<ID_HOST>:18443/healthz
curl.exe -sk --resolve <BAO_HOST>:18443:127.0.0.1 -o NUL -w "openbao_https=%{http_code}\n" https://<BAO_HOST>:18443/v1/sys/health
```

Linux/macOS에서는 `curl.exe … -o NUL`을 `curl … -o /dev/null`로만 바꾼다.

성공 기준: `Success! Enabled the kv secrets engine at: secret/` · `secrets list`에 `secret/ kv` · `wc -l`이 0보다 큼(실행 시 5줄) · **`caddy_http=200` · `pocket_id_https=204` · `openbao_https=200`**.

<a id="step-tunnel"></a>
## 4-6. Cloudflare Tunnel 연결 — **함정 #2 (502 `tls: internal error`)**

- 실행 환경: Cloudflare Zero Trust 대시보드(무료 티어) + Windows Native Nushell 0.118.0 + Docker · `cwd`: `<repo>` · 사전 조건: 4-5 완료, 도메인 zone이 Cloudflare에 있음
- **대시보드 설정(순서대로):**
  1. **Networks → Tunnels → Create a tunnel** → 이름(예: `security-plane-local`) → 토큰을 복사한다(값은 채팅·로그에 쓰지 않는다).
  2. Public Hostname 2개를 추가한다. 둘 다 Service URL은 **`https://caddy:443`**이고, Additional application settings → TLS → **Disable TLS certificate verification(No TLS Verify) ON**.
     - `<ID_HOST>` → `https://caddy:443`
     - `<BAO_HOST>` → `https://caddy:443`
     - DNS에 두 호스트의 proxied CNAME이 자동 생성된다.
  3. `.env`의 `SECURITY_PLANE_CF_TUNNEL_TOKEN=<토큰>`을 채운다.
- **저장소 업데이트 + tunnel 프로필 기동:**

```nu
git pull
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel up -d cloudflared
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel ps
```

성공 기준: `cloudflared`가 `profiles: ["tunnel"]`로만 떠서 총 4컨테이너가 `Up`이고, Cloudflare 대시보드 터널 상태가 정상으로 바뀐다.

### 함정 #2 — SNI가 `caddy`로 가서 502

터널을 붙인 뒤 `https://<ID_HOST>/setup`이 **502 Bad Gateway**이면 로그가 이렇게 나온다(실측):

```text
cloudflared-1 | ERR error="Unable to reach the origin service. The service may be down or it may not be responding to traffic from cloudflared: remote error: tls: internal error" connIndex=1 event=1 ingressRule=0 originService=https://caddy:443
caddy-1       | {"level":"info","logger":"http.auto_https","msg":"skipping automatic certificate management because one or more matching certificates are already loaded","domain":"<ID_HOST>","server_name":"srv0"}
```

원인: `cloudflared`는 Service URL이 `https://caddy:443`이면 **SNI를 `caddy`**로 보낸다. Caddy는 `<BAO_HOST>`·`<ID_HOST>` 인증서만 로드돼 있어 핸드셰이크를 거부한다. **No TLS Verify ON은 cloudflared의 인증서 검증만 끄지 SNI를 바꾸지 않는다.**

**해결:** 각 경로 편집 → TLS → **Origin Server Name**을 실제 호스트명으로 저장한다(Service URL과 No TLS Verify는 그대로 둔다).

| 경로 | Service URL | TLS 설정 | Origin Server Name |
| --- | --- | --- | --- |
| `<ID_HOST>` | `https://caddy:443` | No TLS Verify **ON** | **`<ID_HOST>`** |
| `<BAO_HOST>` | `https://caddy:443` | No TLS Verify **ON** | **`<BAO_HOST>`** |

저장 직후 검증(수정 없이 이 3개가 통과했다):

```nu
curl -sS -o /dev/null -w "id_healthz=%{http_code}\n" https://<ID_HOST>/healthz
curl -sS -o /dev/null -w "id_setup=%{http_code}\n" https://<ID_HOST>/setup
curl -sS -o /dev/null -w "bao_health=%{http_code}\n" https://<BAO_HOST>/v1/sys/health
```

성공 기준: `id_healthz=204`(연속 3회 204, 0.52~0.78s) · `id_setup=200` · `bao_health=200` — 본문에 `"initialized":true,"sealed":false,"version":"2.7.4"`. 응답에 있는 클러스터 이름·ID·`server_time_utc`는 비공개 값이므로 그대로 인용하지 않는다. 이 구성은 TLS 검증을 끈 ①이며, Cloudflare Origin CA + `caPool`로 검증까지 켜는 ②는 [§4-10](#step-origin-ca).

<a id="step-pocketid"></a>
## 4-7. Pocket ID 첫 관리자 Passkey·OIDC Client — **함정 #3**

- 실행 환경: 브라우저(Passkey 지원 기기) + 클라우드 셸(Nushell) · 사전 조건: 4-6에서 `https://<ID_HOST>/healthz`가 204
- **함정 #3 — `/setup` vs `/login`:** 아직 관리자가 없을 때만 `GET https://<ID_HOST>/api/signup/setup`이 **204**다. 관리자 계정을 만들면 **404**로 잠긴다. 처음 열 때 `/login`으로 가면 로그인 화면(패스키 입력창)만 보이므로 **주소창에 `/setup`을 직접 연다**. Pocket ID는 `APP_URL`(`https://<ID_HOST>`)과 브라우저 주소가 정확히 같아야 Passkey를 등록받는다.

```nu
curl -sS -i https://<ID_HOST>/api/signup/setup | head -n 15
# 설정 전: HTTP 204 (미설정) / 설정 후: HTTP 404 (잠김)
```

브라우저에서 할 일(대시보드 수동, 코드 없음):
1. `https://<ID_HOST>/setup` → 관리자 계정 + **Passkey 등록**(Windows Hello·지문·기기 패스키). 등록 직후 아래로 잠김 확인:

```nu
curl -sS -o /dev/null -w "setup_status_after_claim=%{http_code}\n" https://<ID_HOST>/api/signup/setup
```

2. **Administration → OIDC Clients → Add OIDC Client**:
   - Name: `OpenBao`
   - **Client type: `Confidential`(기밀)** — OpenBao가 서버에서 `Client Secret`을 보관·교환한다. Public(PKCE)이 아니다.
   - Callback URLs 2개:
     - `https://<BAO_HOST>/ui/vault/auth/oidc/oidc/callback`
     - `http://localhost:8250/oidc/callback`
   - Allowed groups/users: 본인 계정 허용
   - Client ID는 자동 생성. 만든 뒤 **Client ID · Client Secret**을 복사해 둔다(Secret은 한 번만 보여 준다. 채팅·로그·저장소 금지).

성공 기준: `setup_status_after_claim=404`, OIDC Client 생성 화면에서 Client ID/Secret 발급.

<a id="step-oidc"></a>
## 4-8. OpenBao OIDC 연동 — **함정 #4 (정책 파일 경로 · `oidc_client_id`)**

- 실행 환경: Windows Native Nushell 0.118.0 + Docker · `cwd`: `<repo>` · 사전 조건: 4-4(`Sealed false`) · 4-7 Client ID/Secret
- 4-7의 `OIDC Client` 값은 **대화 기록에 남기지 않는다.** `input -s`로 받아 파이프라인 변수에만 둔다.
- OIDC auth method는 먼저 한 번 켠다(`Success! Enabled oidc auth method at: oidc/`).

```nu
let root = (open <data-root>/openbao-init.json).root_token
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel exec -T -e $"BAO_TOKEN=($root)" openbao bao auth enable oidc
```

### 함정 #4-a — 정책 파일은 컨테이너에 없다

`bao policy write ops-readonly /openbao/policies/ops-readonly.hcl`를 그대로 쓰면 이렇게 실패한다(실측).

```text
Error opening policy file: open /openbao/policies/ops-readonly.hcl: no such file or directory
```

compose는 `config.hcl`만 config로 마운트하고 정책 파일은 컨테이너에 넣지 않는다. **호스트 파일을 `open --raw`로 읽어 stdin 파이프(`-`)로 넘긴다.**

### 함정 #4-b — OIDC config는 `oidc_client_id`·`oidc_client_secret`, `oidc_scopes`는 role 필드

- `client_id`·`client_secret`을 보내면 OpenBao가 **HTTP 204로 조용히 무시**하고 read-back `oidc_client_id`가 빈 값이 된다(PR #27 실측).
- `oidc_scopes`는 config가 아니라 **role**의 필드다.
- `oidc_discovery_url`은 Pocket ID의 issuer(`APP_URL` = `https://<ID_HOST>`)와 정확히 같아야 한다(다르면 400 issuer mismatch).

```nu
let root = (open <data-root>/openbao-init.json).root_token
open --raw deploy/security-plane/openbao/policies/ops-readonly.hcl | docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel exec -T -e $"BAO_TOKEN=($root)" openbao bao policy write ops-readonly -
let oidc_id = (input "Pocket ID Client ID: ")
let oidc_secret = (input -s "Pocket ID Client Secret: ")
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel exec -T -e $"BAO_TOKEN=($root)" openbao bao write auth/oidc/config oidc_discovery_url=https://<ID_HOST> $"oidc_client_id=($oidc_id)" $"oidc_client_secret=($oidc_secret)" default_role=admin
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel exec -T -e $"BAO_TOKEN=($root)" openbao bao write auth/oidc/role/admin user_claim=preferred_username oidc_scopes=openid,profile,email policies=ops-readonly ttl=1h allowed_redirect_uris="https://<BAO_HOST>/ui/vault/auth/oidc/oidc/callback,http://localhost:8250/oidc/callback"
docker compose --env-file deploy/security-plane/.env -f deploy/security-plane/compose.yaml --profile tunnel exec -T -e $"BAO_TOKEN=($root)" openbao bao read auth/oidc/config | lines | where {|l| not ($l | str contains "secret")}
```

성공 기준(실측 출력):
- `Success! Uploaded policy: ops-readonly` · `Success! Data written to: auth/oidc/config` · `Success! Data written to: auth/oidc/role/admin`
- 마지막 read-back 표에 **`oidc_client_id`가 방금 준 값과 같고 비어 있지 않음** · `oidc_discovery_url https://<ID_HOST>` · `default_role admin` · **`status valid`**
- `secret`이 들어간 줄은 필터링해 출력하지 않는다(`oidc_client_secret`은 어차피 쓰기 전용이라 read-back에 돌아오지 않는다).

브라우저 확인(사용자 화면): `https://<BAO_HOST>/ui` → Method **OIDC** → Role은 비워 둠(`default_role=admin`) → **Sign in with OIDC Provider** → Pocket ID Passkey 승인.

<a id="step-migrate"></a>
## 4-9. `.osec` → OpenBao KV v2 일괄 이관 (평문 노출 0) — **함정 #5**

- 실행 환경: Windows Native Nushell 0.118.0 + `nu_plugin_ops_secret` + Docker · `cwd`: `<repo>` · 사전 조건: 4-5 KV v2·4-8 완료, `ops-secret` 플러그인이 로드돼 있고 `.osec` 파일이 `<user-home>/.config/nu-ops-secret`에 있다
- 이관 대상은 `.osec` 파일 전부다(실행 시 **34개**). 스크립트는 [`scripts/migrate-osec-to-openbao.nu`](scripts/migrate-osec-to-openbao.nu)에 같은 본문이 있다.

### 함정 #5 — `ops-secret` 서브커맨드·Nushell 문자열 glob

- `ops-secret`에는 **`backend` · `decrypt` · `encrypt`** 3개만 있다. `ops-secret get`은 `Command not found`다(실측 제안: `Did you mean ops-secret backend, ops-secret decrypt or ops-secret encrypt?`).
- Nushell 0.118에서 **문자열 `"*.osec"`은 glob으로 확장되지 않는다** → `No matches found for '...\*.osec'`. 디렉터리를 `ls`한 뒤 `where` 필터로 거른다.

```nu
# 목록·개수 확인 (값은 출력하지 않는다)
let files = (ls ($env.USERPROFILE | path join ".config" "nu-ops-secret") | where {|f| $f.name | str ends-with ".osec"} | sort-by name)
print $"osec_count=($files | length)"
$files | each {|f| $f.name | path parse | get stem}
```

성공 기준: `osec_count=34`와 키 **이름**(stem) 34개만 출력 — 비밀값 0회. Linux/macOS는 `$env.USERPROFILE`을 `$env.HOME`으로 바꾼다.

### 이관 스크립트 (저장 후 `nu`로 실행)

- 반드시 **`.nu` 파일로 저장해 실행**한다. REPL에 여러 줄 파이프를 붙여 넣으면 줄이 따로 실행돼 비밀값이 평문으로 노출될 수 있다(과거 사고 원인).
- 평문 비노출 설계 4가지:
  1. 복호화 값은 `let val` 변수에만 들어가고 `print`하지 않는다. 결과 표는 `name`·`ok`·`len`·`note` 네 열뿐이다.
  2. `--context` 없이 복호화가 실패하면(컨텍스트로 봉인된 항목) `--context $name`으로 재시도하고, 그래도 빈 값이면 쓰지 않고 `decrypt_failed`로 기록한다.
  3. `{ "value": <평문> }`를 `to json -r`로 만들어 **stdin 파이프**로만 `bao kv put -mount=secret "security-plane/($name)" -`에 보낸다(값이 argv·환경변수에 없음).
  4. `bao` 출력은 `complete`로 흡수해 화면에 내보내지 않고 `exit_code`만 남긴다.

저장과 실행(파일 본문은 이 폴더의 [`scripts/migrate-osec-to-openbao.nu`](scripts/migrate-osec-to-openbao.nu). `<til>`은 `ooMia/TIL` 클론 경로):

```nu
nu <til>/ai/playbooks/security-plane/scripts/migrate-osec-to-openbao.nu --init-json <data-root>/openbao-init.json --env-file deploy/security-plane/.env --compose-file deploy/security-plane/compose.yaml --profile tunnel
```

성공 기준: `migrated=34/34`와 표의 34행 모두 `ok: true` · `note: ok` · `len` > 0(실행 시 30~313). 비밀값 출력은 **0건**이다. 표에 `decrypt_failed`·`put_failed`가 하나라도 있으면 그 항목만 고쳐 재실행한다(성공한 항목은 `kv put`이 같은 경로에 덮어쓰므로 멱등이다).

> 실행 당시 REPL에서 쓴 원형 스크립트(같은 순서·같은 식): `let root = (open <data-root>/openbao-init.json).root_token` → `.osec` 목록 → `each` 안에서 `try { $raw | ops-secret decrypt --utf8 } catch { try { ... --context $name } catch { "" } }` → 빈 값 분기 → `{value: $val} | to json -r` → `docker compose … exec -T -e $"BAO_TOKEN=($root)" openbao bao kv put -mount=secret $"security-plane/($name)" - | complete` → `{name, ok, len, note}` → `print $"migrated=(($results | where ok).name | length)/($results | length)"` → `$results | select name ok len note`. 이관된 키 경로는 `secret/security-plane/<키 이름>`이다.

<a id="step-origin-ca"></a>
## 4-10. Cloudflare Origin CA·TLS 검증 강화 — **함정 #6 (`noTLSVerify` vs `originServerName` + `caPool`)**

- 실행 환경: Cloudflare Zero Trust 대시보드(무료 티어) + Linux VM `cloudflared 2026.12.2` + Docker · `cwd`: `<repo>` · 사전 조건: 4-6 터널 동작, Caddy에 파일 인증서(자체서명 또는 Cloudflare Origin CA) 로드
- 4-6은 `noTLSVerify ON` + `originServerName`으로 먼저 연결한다. 이 절은 그 설정이 정확히 무엇을 끄는지, Cloudflare Origin CA로 바꾼 뒤 검증까지 켜는 방법을 정리한다.

### `noTLSVerify`가 하는 일과 하지 않는 일

- `noTLSVerify: true`(대시보드 **Disable TLS certificate verification**)는 `cloudflared` → 원본(`https://caddy:443`) 구간에서 **TLS 인증서 검증만** 끈다. TLS 핸드셰이크와 전송 암호화는 그대로 유지된다.
- 끄면 원본이 내민 인증서의 만료·호스트명(`originServerName`) 일치·신뢰 체인·자체서명 여부를 구분하지 않고 **어떤 인증서든 수락**한다. 같은 VM Docker 브리지 안에서만 통신하면 외부로 평문이 나가지는 않지만, 인증서 만료·호스트 오배치 같은 설정 오류를 숨긴다.
- **SNI는 바꾸지 않는다.** `originServerName` 없이 `noTLSVerify`만 켜면 `cloudflared`가 Service URL의 호스트(`caddy`)를 SNI로 보내 Caddy가 `502`(`tls: internal error`)를 낸다(함정 #2). 4-6의 동작 조합은 "`originServerName` + `noTLSVerify ON`"이다.

### Cloudflare Origin CA의 신뢰 범위

- Cloudflare Origin CA 인증서(`*.<ZONE>`, `<ZONE>`)는 **Cloudflare Edge와 원본 사이**를 암호화하도록 Cloudflare가 서명한 인증서다. Cloudflare Edge(프록시)는 이를 신뢰해 Full (strict) 모드와 함께 쓸 수 있다.
- **공인 CA가 아니다.** 브라우저가 원본에 직접(DNS-only·프록시 해제) 접속하면 신뢰 오류가 나고, `cloudflared` 컨테이너의 기본 OS 루트 신뢰 저장소에도 Cloudflare Origin CA 루트 인증서가 없다.
- 그래서 Origin CA 인증서를 Caddy에 설치한 뒤 `noTLSVerify: false`로만 바꾸면 `cloudflared`가 `x509: certificate signed by unknown authority`로 거부한다(공식 문서). `caPool`로 Cloudflare Origin CA 루트 PEM을 명시해 주어야 검증이 통과한다.

### 대안 비교표

| 항목 | ① `noTLSVerify: true` + `originServerName` | ② `noTLSVerify: false` + `originServerName` + `caPool` |
| --- | --- | --- |
| `cloudflared` → Caddy 검증 | 끔(암호화만 유지) | 체인·만료·호스트명 전부 검증 |
| SNI | `originServerName` = 실제 호스트명 | `originServerName` = 실제 호스트명 |
| 인증서 | 자체서명·Origin CA 모두 수락 | Origin CA 루트를 `caPool`에 지정해야 통과 |
| 추가 설정 | 없음 | Origin CA 루트 PEM 마운트 + `caPool` 경로 |
| 적용 시점 | 같은 VM Docker 브리지 내부망의 임시·실용 구성 | 상시 운영의 권장 강화 구성 |

> 2026-12-30 클라우드 구축에서 적용한 것은 ①이다. ②는 Cloudflare 공식 문서 근거로 정리한 강화 경로이며, 이 플레이북의 기록 범위에서 실기 재현은 확인 안 함([§7](#evidence)).

### ② 검증 켜기 — Origin CA 루트를 `caPool`에 마운트

1. Cloudflare 대시보드 → SSL/TLS → Origin Server → **Origin CA Root Certificate**에서 Origin CA RSA PEM(또는 ECC PEM)을 내려받아 호스트의 `<ORIGIN_CA_ROOT>`에 둔다(공개 인증서라 비밀값이 아니다).
2. `cloudflared` 컨테이너에 루트 PEM을 읽기 전용으로 마운트한다: `<ORIGIN_CA_ROOT>` → `/etc/cloudflared/origin_ca_rsa_root.pem:ro`.
3. 대시보드의 각 경로 → Additional application settings → TLS:
   - **Origin Server Name:** `<BAO_HOST>` (경로별 실제 호스트명)
   - **Disable TLS certificate verification:** OFF
   - **CA Pool:** `/etc/cloudflared/origin_ca_rsa_root.pem` (컨테이너 안 경로)
4. 로컬 관리 터널이면 `config.yml`의 `originRequest`에 같은 값을 적는다.

```yaml
ingress:
  - hostname: <BAO_HOST>
    service: https://caddy:443
    originRequest:
      originServerName: <BAO_HOST>
      caPool: /etc/cloudflared/origin_ca_rsa_root.pem
      noTLSVerify: false
  - service: http_status:404
```

검증:

```nu
curl -sS -o /dev/null -w "id_healthz=%{http_code}\n" https://<ID_HOST>/healthz
curl -sS -o /dev/null -w "bao_health=%{http_code}\n" https://<BAO_HOST>/v1/sys/health
docker compose --env-file <compose-dir>/.env -f <compose-dir>/compose.yaml logs --tail=50 cloudflared | where {|l| $l | str contains "x509"} | length
```

성공 기준: 4-6과 같은 `id_healthz=204` · `bao_health=200`, 마지막 값 `0`(x509 오류 0건). 실패 메시지 구분: `x509: certificate is valid for <다른 호스트>, not ...`은 `originServerName` 불일치, `x509: certificate signed by unknown authority`는 `caPool` 경로·마운트 문제다.

<a id="step-gcpckms"></a>
## 4-11. OpenBao `gcpckms` 자동 언실 IAM — **함정 #7 (`cloudkms.cryptoKeys.get`)**

- 실행 환경: GCP VM의 OpenBao(Docker) + 로컬 PC의 `gcloud` · `cwd`: `<repo>` · 사전 조건: Cloud KMS 키 링 `<KEY_RING>`·키 `<CRYPTO_KEY>`, VM 서비스 계정 `<VM_SERVICE_ACCOUNT>`, OpenBao 설정에 `seal "gcpckms"`와 외부 KMS 플러그인 구성 완료
- `gcpckms`는 OpenBao 2.7.4의 내장 seal이 아니라 외부 KMS 플러그인으로 로드한다(공식 문서). seal 초기화 때 키가 존재하는지 먼저 조회한다.

### 함정 #7 — `Permission 'cloudkms.cryptoKeys.get' denied`

`openbao` 컨테이너가 재시작을 반복하고 로그에 이 오류가 남는다(2026-12-30 실측):

```text
Error configuring seal "gcpckms": error checking key existence: rpc error: code = PermissionDenied desc = Permission 'cloudkms.cryptoKeys.get' denied on resource '<resource>/keyRings/<KEY_RING>/cryptoKeys/<CRYPTO_KEY>'
```

- **원인:** VM 서비스 계정에 준 `roles/cloudkms.cryptoKeyEncrypterDecrypter`에는 `cloudkms.cryptoKeyVersions.useToEncrypt`·`useToDecrypt`만 있고 **`cloudkms.cryptoKeys.get`가 없다**. OpenBao 공식 문서도 최소 권한으로 `useToEncrypt`·`useToDecrypt`·`cloudkms.cryptoKeys.get`을 나열하고, Google IAM 역할 목록에서 `cloudkms.cryptoKeys.get`는 `roles/cloudkms.viewer`에 있다.
- **해결:** **같은 키에만** `roles/cloudkms.viewer`를 한 번 더 부여한다. 프로젝트 전체가 아니라 키(`<CRYPTO_KEY>`) 리소스에 바인딩한다. `cloudkms.cryptoKeys.get` 하나만 담은 커스텀 역할로 더 좁힐 수도 있다.

```nu
gcloud kms keys add-iam-policy-binding <CRYPTO_KEY> --keyring=<KEY_RING> --location=<KMS_LOCATION> --project=<GCP_PROJECT_ID> --member="serviceAccount:<VM_SERVICE_ACCOUNT>" --role="roles/cloudkms.viewer"
gcloud kms keys get-iam-policy <CRYPTO_KEY> --keyring=<KEY_RING> --location=<KMS_LOCATION> --project=<GCP_PROJECT_ID>
```

확인:

```nu
docker compose --env-file <compose-dir>/.env -f <compose-dir>/compose.yaml ps openbao
docker compose --env-file <compose-dir>/.env -f <compose-dir>/compose.yaml logs --tail=50 openbao | where {|l| $l | str contains "PermissionDenied"} | length
```

성공 기준: `openbao`가 `Up`/`healthy`로 유지되고 마지막 값 `0`(PermissionDenied 0건). 이어서 `bao status`에서 `Seal Type gcpckms` · `Sealed false`를 확인한다. IAM 반영이 즉시 붙지 않으면 `docker compose --env-file <compose-dir>/.env -f <compose-dir>/compose.yaml restart openbao`로 재시도한다.

<a id="traps"></a>
## 5. 함정 7선 요약

| # | 증상(실측) | 원인 | 해결 | 확인 |
| --- | --- | --- | --- | --- |
| 1 ([§4-3](#step-chown)) | openbao `failed to open bolt file: open /openbao/data/vault.db: permission denied` · `run --user 0` → `chown: Operation not permitted` | 새 Named Volume `root:root` + 이미지 uid `100:1000`/`65532:65532` + 서비스 `cap_drop: [ALL]` | 일회용 `alpine` 컨테이너로 볼륨 4개만 `chown`, 서비스 cap은 유지 → `restart openbao pocket-id` | `ls -ld` 소유권, `Up` 유지 |
| 2 ([§4-6](#step-tunnel)) | 공개 호스트 `502 Bad Gateway` · cloudflared `remote error: tls: internal error` (`originService=https://caddy:443`) | SNI=`caddy`인데 Caddy 인증서는 `<BAO_HOST>`·`<ID_HOST>`용만 로드 | 경로 TLS **Origin Server Name = 실제 호스트명**(No TLS Verify ON 유지) | `/healthz 204` · `/setup 200` · `/v1/sys/health 200` |
| 3 ([§4-7](#step-pocketid)) | `/setup`을 열었는데 로그인·패스키 입력창만 뜸 | `/login`으로 들어갔거나 이미 관리자가 생성됨 | `GET /api/signup/setup`이 **204**일 때만 `/setup` 직접 열기(생성 후 404) · OIDC Client는 **Confidential(기밀)** | 204 → 404 변화 |
| 4 ([§4-8](#step-oidc)) | `Error opening policy file: open /openbao/policies/ops-readonly.hcl: no such file or directory` · `client_id`를 쓰면 read-back `oidc_client_id=""` | 정책 파일은 마운트되지 않음 · OpenBao 2.7.4는 `client_id`/`client_secret`을 204로 무시 · `oidc_scopes`는 role 필드 | `open --raw … \| … bao policy write ops-readonly -` · `oidc_client_id`/`oidc_client_secret` · role에 `oidc_scopes` | `Success! Uploaded policy` · `status valid` · `oidc_client_id` 비어 있지 않음 |
| 5 ([§4-9](#step-migrate)) | `ops-secret get` → `Command not found` · `ls "…*.osec"` → `No matches found` | 플러그인 서브커맨드는 `backend`/`decrypt`/`encrypt`뿐 · Nushell 0.118은 문자열 glob 미확장 | `ls <dir> \| where { $f.name \| str ends-with ".osec" }` · `ops-secret decrypt --utf8`(+`--context`) | `osec_count=34` · `migrated=34/34` |
| 6 ([§4-10](#step-origin-ca)) | Origin CA + `noTLSVerify: false`면 `x509: certificate signed by unknown authority`(공식 문서) · `noTLSVerify ON`만 유지하면 만료·호스트 불일치를 검증하지 않음(실측 구성) | Origin CA는 Cloudflare Edge 신뢰용이고 `cloudflared` 기본 OS 루트 신뢰 저장소에 루트가 없음 · `noTLSVerify`는 SNI도 바꾸지 않음 | Origin CA 루트 PEM을 `caPool`에 마운트 + `originServerName` + `noTLSVerify: false`(임시로만 ①) | `id_healthz=204` · `bao_health=200` · x509 로그 0건 |
| 7 ([§4-11](#step-gcpckms)) | OpenBao 재시작 반복 · `Error configuring seal "gcpckms": ... Permission 'cloudkms.cryptoKeys.get' denied on resource ...` | `roles/cloudkms.cryptoKeyEncrypterDecrypter`에 `cloudkms.cryptoKeys.get`가 없음 | 같은 키에 `roles/cloudkms.viewer` 추가(또는 `cloudkms.cryptoKeys.get`만 담은 커스텀 역할) | `openbao` `Up`/`healthy` · PermissionDenied 0건 · `bao status` `Seal Type gcpckms` |

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 값 | 공개 저장소(이 문서)에 쓰는 것 | 실제 값이 있어야 하는 곳 |
| --- | --- | --- |
| 도메인·호스트 | `<BAO_HOST>` · `<ID_HOST>`(`example.com`) | `.env`(로컬 전용), Cloudflare 대시보드 |
| 터널 토큰·터널 ID | `<TUNNEL_TOKEN>` · `<TUNNEL_ID>` | `.env`(로컬)·금고 |
| OpenBao 언실 조각·루트 토큰 | 없음(파일 경로만) | 오프라인 백업 미디어(조각 2개 이상 분산) |
| OIDC Client ID/Secret | `<OIDC_CLIENT_ID>` · `<OIDC_CLIENT_SECRET>` | Pocket ID·OpenBao·금고 |
| 클러스터 이름·ID·계정 ID | `<CLUSTER_ID>` | 없음(로그·응답에서도 마스킹) |
| `.osec` 키 이름 목록·값 | 없음 | 로컬 `<user-home>/.config/nu-ops-secret`·OpenBao `secret/security-plane/*` |
| 개인 PC 경로 | `<workspace>` · `<data-root>` · `<user-home>` | 로컬 `.env`·문서 밖 메모 |

- `.env`는 `.gitignore` 대상이라 커밋하지 않는다. `.env.example`은 `replace-me` placeholder만 둔다.
- `README`에 실제 `cluster_id`·`server_time_utc`·계정 ID·클라이언트 ID를 붙여 넣지 않는다. 검증은 상태 코드·`true/false`·개수·키 이름만으로 판정한다.

<a id="evidence"></a>
## 7. 검증 결과·범위 (2026-12-28 로컬 실측 · 2026-12-30 클라우드 실측)

### 실측 완료 (이 플레이북 명령이 직접 낸 결과)

| 항목 | 결과 |
| --- | --- |
| 클론·`.env` | `deploy/security-plane/` 파일 목록 확인 · `.env` 키 12개 · 암호키 비노출 저장(`ENV_UPDATED_OK`) |
| TLS 자체서명 2쌍 | `bao.crt/key`·`id.crt/key` 4파일 생성 |
| Named Volume chown | `run --user 0`은 `Operation not permitted`(함정 #1 재현) → 일회용 `alpine` chown 후 `restart` → openbao·pocket-id 가동 |
| OpenBao 초기화·언실 | `initialized_keys=3 threshold=2` · `Seal Type shamir` · `Initialized true` · `Sealed false` · `Version 2.7.4` · `Storage Type raft` |
| KV v2·감사 | `Success! Enabled the kv secrets engine at: secret/` · `secret/ kv` 목록 · `5 /openbao/audit/audit.jsonl` |
| 종단간 HTTPS(로컬) | `caddy_http=200` · `pocket_id_https=204` · `openbao_https=200` |
| Cloudflare Tunnel | `--profile tunnel up -d cloudflared` 성공 · 502(함정 #2) 재현 → Origin Server Name 저장 후 `id_healthz=204`(3/3, 0.52~0.78s) · `id_setup=200` · `bao_health=200`(`initialized:true`, `sealed:false`, `version:2.7.4`) |
| Pocket ID | `/api/signup/setup` **204 → 관리자·Passkey 등록 → 404** · OIDC Client(Confidential, callback 2개) 생성 |
| OpenBao OIDC | `Success! Uploaded policy: ops-readonly` · `Success! Data written to: auth/oidc/config` · `... role/admin` · read-back `oidc_client_id` 일치·비어 있지 않음 · `oidc_discovery_url https://<ID_HOST>` · `default_role admin` · **`status valid`** |
| `.osec` 이관 | `osec_count=34` → `migrated=34/34` · 34행 모두 `ok: true` · `len` 30~313 · 비밀값 출력 **0건** |
| Cloudflare Origin CA·라우트(2026-12-30, 클라우드) | Origin CA `*.<ZONE>` 인증서 발급 → Caddy TLS 4쌍 설치 · Named Tunnel 생성·토큰 비노출 주입 · `cloudflared` QUIC 연결 정상 · 공개 호스트 라우트에 `https://caddy:443` + `originServerName` + `noTLSVerify ON` 적용 |
| OpenBao `gcpckms` IAM(2026-12-30, 클라우드) | `openbao` 재시작 로그에서 `Error configuring seal "gcpckms" ... Permission 'cloudkms.cryptoKeys.get' denied` 실측 → 같은 키에 `roles/cloudkms.viewer` 부여 명령 준비 — **부여 후 회복·초기화·`healthy` 전환은 [cloud-bringup.md §4-3](cloud-bringup.md#step-unseal)에서 실측 재확인** |

### 미검증·확인 범위 밖 (정직 분리)

- **브라우저 OIDC 로그인 왕복**(`https://<BAO_HOST>/ui` → Pocket ID Passkey 승인 → OpenBao 대시보드 진입)은 사용자 화면 확인 단계로 남겼고, 이 실행의 기계 검증은 OIDC config read-back `status: valid`까지다.
- **e2-micro(1GB) 실메모리**·`docker stats` 실측, VM 이관 후 `sealed` 재시작·재언실, 다중 노드·자동 언실은 하지 않았다.
- Pocket ID `allowed groups/users`가 UI에서 실제로 어떻게 저장됐는지는 API로 대조하지 않았다(클라이언트 생성·로그인 준비까지만 확인).
- 이 문서의 Nu 블록은 `nu --ide-check 0` 문법 검증만 했고, 4-9 이관 스크립트는 34개로 실제 `nu` 실행에 성공한 원형과 같은 식·순서를 옮긴 것이다.
- **4-10 ② `noTLSVerify: false` + `originServerName` + `caPool` 경로는 공식 문서 기반 권장 강화 경로**이며, 2026-12-30 클라우드 구축에서는 ① `noTLSVerify ON + originServerName`을 적용했다. ②의 실기 재현과 `x509` 해소 확인은 이 기록 범위 밖이다.
- **`roles/cloudkms.viewer` 부여 후 OpenBao의 자동 회복**은 이 기록(PR #73) 시점에는 확인하지 못했고, 같은 날 뒤이어 [cloud-bringup.md §4-3](cloud-bringup.md#step-unseal)에서 실측으로 확인했다(`Seal Type gcpckms`·`Sealed false`·`healthy`, 공개 `/v1/sys/health` 501→200).

<a id="sources"></a>
## 8. 공식 근거

- OpenBao — [`operator init`](https://openbao.org/docs/commands/operator/init/) · [Operator quick start(초기화·언실·감사)](https://openbao.org/docs/get-started/operator-qs/) · [JWT/OIDC auth method](https://openbao.org/docs/auth/jwt/) · [JWT/OIDC auth API(`oidc_client_id`·`oidc_client_secret`·`oidc_discovery_url`)](https://openbao.org/docs/api/auth/jwt/) · [Declarative Audit Devices](https://openbao.org/docs/configuration/audit/)
- Pocket ID — [Install(APP_URL·ENCRYPTION_KEY)](https://pocket-id.org/docs/setup/installation) · [Create your admin account(첫 관리자·Passkey)](https://pocket-id.org/docs/setup/first-admin) · [Connect your first app(Confidential·Callback URL)](https://pocket-id.org/docs/setup/connect-an-app) · [Client settings](https://pocket-id.org/docs/guides/clients)
- Cloudflare Tunnel — [Origin parameters(`originServerName`·`noTLSVerify`·`caPool`)](https://developers.cloudflare.com/tunnel/reference/origin-parameters/) · [Troubleshoot HTTPS origins(SNI·Origin Server Name·CA Pool)](https://developers.cloudflare.com/tunnel/troubleshooting/https-origins/) · [Cloudflare origin CA(Origin CA 루트 인증서)](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/) · [Set up Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/get-started/)
- OpenBao `gcpckms` — [`gcpckms` seal(최소 권한 `useToEncrypt`·`useToDecrypt`·`cloudkms.cryptoKeys.get`)](https://openbao.org/docs/configuration/seal/gcpckms/)
- Google Cloud — [Cloud KMS roles and permissions(`roles/cloudkms.viewer`에 `cloudkms.cryptoKeys.get`)](https://docs.cloud.google.com/iam/docs/roles-permissions/cloudkms)
- Caddy — [Caddyfile `tls` 디렉티브](https://caddyserver.com/docs/caddyfile/directives/tls) · Docker Compose — [Profiles](https://docs.docker.com/compose/how-tos/profiles/)
- Nushell — [Working with the Terminal(`input -s`)](https://www.nushell.sh/book/terminal.html) · [`complete`](https://www.nushell.sh/commands/docs/complete.html)

<a id="limits"></a>
## 9. 한계·범위 밖

- 이 플레이북은 **이미 성공한 클린 설치·연동·이관 명령만** 담는다. 다음은 별도 운영 과제(배치 백로그)로 미뤄 두었다 — 한 줄만 적는다:
  - `.env`·`openbao-init.json`의 **오프라인 백업 후 로컬 임시 파일 삭제** 절차, `GEMINI_API_KEY` 재발급 가이드, `e2-micro` 24/7 이관·오프라인 `.osec` 폴백 범위 같은 **로컬 추가 설정 가이드**.
- 자동 언실(KMS)의 전체 프로비저닝(Terraform 키 링·키 생성)·Raft 다중 노드·`verify-oidc-config.py` 실행·백업/복구 리허설은 다루지 않는다(정본: `ooMia/ops-infra` `deploy/security-plane/README.md`·`deploy/cloud-security-plane/`). IAM 함정은 [§4-11](#step-gcpckms), Origin CA 검증 강화는 [§4-10](#step-origin-ca)에 정리했다. 클라우드 개통·6컨테이너/4도메인 검증·Pocket ID `sub` 판독·실행 전 OIDC 절차는 [cloud-bringup.md](cloud-bringup.md)에, 후속 개통·Day-2 검증은 [day2-verification.md](day2-verification.md)에, 토큰 분리·Webhook E2E 측정은 [webhook-e2e-and-token-split.md](webhook-e2e-and-token-split.md)에 이어서 정리했다.
- 기존 운영 중인 서비스·터널·`local-mcp` 구성은 건드리지 않는다. 새 네트워크 서브넷(`172.30.251.0/24`·`172.30.252.0/24`)은 기존 `172.30.250.0/24`와 겹치지 않는다.
