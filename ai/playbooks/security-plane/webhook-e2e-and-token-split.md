# Security Plane Webhook E2E·토큰 분리 플레이북 (security-plane-webhook-e2e)

2026-12-30(UTC) [day2-verification.md](day2-verification.md)로 클라우드 `security-plane`의 Webhook·OIDC·레포 설정을 닫은 직후, 같은 날 끝까지 실측한 **① agent-bus 최소 권한 토큰 분리(`<ADMIN>` 유지 + `<CONSUMER>` `["read"]`)**와 **② GitHub 댓글 → Webhook → agent-bus SQLite → 소비자 읽기 E2E 측정**을 실제로 통과한 순서대로 모은 형제 모듈이다. 토큰 분리 절차 뒤에 이어진 **소비자 통합·런타임 경계 함정 2건**(#13 샌드박스 시크릿 경계·#14 `github.issue_comment` allowlist 누락)과 **라이브 웹 성능 측정 정직성 규칙**(#15)을 함께 적는다. 셸은 VM 구간 **Debian 12 bash + python3 표준 라이브러리**, 로컬 토큰 생성은 **Nushell 0.118.0** 예와 bash 예를 둔다.

> **상태 구분(정직 분리).** 에이전트가 **직접 관찰한 실측**은 §4-1의 토큰 분리 뒤 공개 HTTPS 3-way(`401`·`200`·`403`), §4-2의 댓글 게시 → Webhook 도착 → `events`·`webhook_deliveries` 각 1행 → 종단 지연 **2.333초** → 소비자 `GET /v1/events` `200`이다. **미연결·확인 안 함**은 소비자 백엔드 동기화(런타임 시크릿 주입 통로가 없어 `last_error: "unconfigured"`, 함정 #13)와 `github.issue_comment` 반영 누락(소비자 코드 열람으로 발견만 했고 수정 후 재실행은 하지 않음, 함정 #14), 그리고 §4-4의 FCP/LCP 절대 시간 비교(하네스·스로틀·캐시 상태가 달라 직접 비교하지 않음)다.

> **개인정보·실값 없음.** 실제 도메인·레포·이슈 번호·프린시펄 이름·평문 토큰·sha256 해시 값·댓글/이벤트/delivery ID·UUID·이메일·프로젝트 ID·Tailscale IP·개인 경로는 공개 저장소에 쓰지 않는다. 이 문서의 값은 전부 플레이스홀더다: `<BUS_HOST>`(예 `bus.example.com`), `<REPO>`(`owner/repo`), `<ISSUE_NUMBER>`, `<ADMIN>`, `<CONSUMER>`, `<CONSUMER_TOKEN>`, `<CONSUMER_SHA256>`, `<COMMENT_ID>`, `<EVENT_ID>`, `<DELIVERY_ID>`, `<SEQ>`, `<BEFORE_SEQ>`, `<compose-dir>`.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 피하는가 | [§1](#purpose) |
| 아키텍처·흐름 | 토큰 분리 → 댓글 → Webhook → agent-bus → 소비자 `read` | [§2](#architecture) |
| 플레이스홀더·사전 조건·실행 환경 | 변수표, bash/Nushell/curl 구분 | [§3](#variables) |
| 4-1 최소 권한 토큰 분리 | 프린시펄 점검 → 타임스탬프 백업 → 원자적 교체 → `agent-bus`만 재생성 → 3-way HTTPS 검증 | [§4-1](#step-token-split) |
| 4-2 댓글 → Webhook → agent-bus → 소비자 E2E 측정 | 기준 커서 → 댓글 `comment_id`·UTC → SQLite `events`·`webhook_deliveries` → 종단 지연 → `/v1/events?since_id=` 대조 | [§4-2](#step-webhook-e2e) |
| 4-3 소비자 통합·런타임 경계 함정 | 샌드박스 시크릿 경계(#13) · `issue_comment` allowlist(#14) | [§4-3](#step-consumer-boundary) |
| 4-4 라이브 웹 성능 측정 정직성 | 자산 수·바이트 직접 비교, 하네스·스로틀 차이 명시(#15) | [§4-4](#step-web-perf-honesty) |
| 함정 3선 요약 | 증상 → 원인 → 해결 → 확인 (#13~#15) | [§5](#traps) |
| 공개/비공개 경계 | 공개 저장소에 남기지 않는 값 | [§6](#public-private-boundary) |
| 검증 결과·범위 | 실측 통과 vs 미연결·확인 안 함 | [§7](#evidence) |
| 공식 근거 | 확인한 공식 문서 | [§8](#sources) |
| 한계·범위 밖 | 배치로 미룬 운영 과제 | [§9](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 기존 관리자 토큰(`<ADMIN>`, `["read","write","admin"]`)을 **한 글자도 바꾸지 않고** 읽기 전용 소비자 `<CONSUMER>`(`["read"]`)를 agent-bus에 추가한다. 평문 토큰은 금고에만, VM `.env`에는 **sha256 해시만** 둔다.
- GitHub 댓글 하나가 Webhook → agent-bus SQLite까지 도착하는 **종단 지연**을 실측하고, 소비자가 같은 이벤트를 `GET /v1/events?since_id=`로 정확히 읽는지 대조한다.
- 소비자 통합이 실패할 때 **토큰 위생을 깨지 않고** 원인을 분리 기록한다(`unconfigured` vs 이벤트 allowlist 누락). 라이브 웹 성능은 **비교 가능한 지표만** 비교한다.

### 적용 조건 (이럴 때 쓴다)

- agent-bus에 읽기 전용 소비자(대시보드 BFF·이벤트 동기화) 토큰을 최소 권한으로 발급할 때 — [§4-1](#step-token-split)
- GitHub 댓글 → Webhook → agent-bus 경로가 실제로 몇 초 만에 도착하는지 측정할 때 — [§4-2](#step-webhook-e2e)
- 샌드박스형 미니앱 백엔드처럼 **사용자 정의 환경변수·시크릿 주입 통로가 없는 런타임**에 소비자를 붙일 때 — [§4-3](#step-consumer-boundary) 함정 #13
- 소비자 커서는 전진하는데 UI 상태가 안 바뀔 때(`github.issue_comment` 누락) — [§4-3](#step-consumer-boundary) 함정 #14
- 라이브 웹 성능(FCP/LCP/CLS·전송량)을 이전 측정과 비교할 때 — [§4-4](#step-web-perf-honesty) 함정 #15

### 적용하지 않을 때

- agent-bus 최초 개통·터널·서버 설정 — [cloud-bringup.md](cloud-bringup.md) · [day2-verification.md](day2-verification.md)
- 활성 레포에 Webhook 5종을 일괄 설정하는 절차 — [day2-verification.md §4-2](day2-verification.md#step-repo-settings)
- 토큰 회전·폐기·여러 소비자 동시 관리 — 본편 [`README.md`](README.md)와 [`../agent-bus/README.md`](../agent-bus/README.md#4-인증권한)
- 성능 개선 자체(폰트 서브셋·preload 변경) — 사이트 저장소의 작업이며 이 문서는 측정 비교 규칙만 다룬다

### 안티패턴 (이 플레이북이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| 평문 토큰을 `.env`·저장소·워크스페이스 파일에 둔다 | 저장소·백업·로그로 평문이 새고, 유출 시 서버 해시만 교체하면 끝나는 최소 권한 설계가 깨진다 | `.env`에는 sha256 64자만, 평문은 **금고 stdin 파이프**로만([§4-1](#step-token-split)) |
| 기존 `<ADMIN>` 토큰(`read,write,admin`)을 소비자에게 재사용 | 읽기만 하는 소비자가 쓰기·관리 권한을 갖는 최소 권한 위반 | 새 프린시펄 `<CONSUMER>`에 `scopes: ["read"]`만 추가([§4-1](#step-token-split)) |
| `.env`를 직접 편집하거나 `>` 리다이렉트로 덮어쓴다 | 다른 키·주석·개행이 유실되거나 권한이 풀린다 | 타임스탬프 백업(`0600`) → 임시 파일 `0600` → fsync → 재파싱 검증 → `os.replace`([§4-1](#step-token-split)) |
| `docker compose up -d`로 전체 서비스를 재생성 | 무관한 컨테이너까지 내려간다 | `docker compose up -d --no-deps agent-bus`로 **한 컨테이너만** → `healthy` 대기([§4-1](#step-token-split)) |
| `docker inspect`·`.env` 요약에 토큰 해시를 찍는다 | 해시·토큰이 로그·대화 기록에 남는다 | 프린시펄 **이름·스코프 배열만** 출력(해시는 길이만)([§4-1](#step-token-split)) |
| 미니앱 백엔드가 토큰을 못 받으니 평문 토큰을 저장소·워크스페이스 파일에 둔다 | 시크릿 위생 위반 — 런타임 경계를 코드로 우회하는 셈 | `last_error: "unconfigured"`로 정직하게 남김([§4-3](#step-consumer-boundary) 함정 #13) |
| 소비자 `event_sync`가 `pull_request`·`issues`만 처리 | `github.issue_comment`는 커서만 전진하고 UI 상태는 안 바뀐다 | allowlist·매핑에 `github.issue_comment`를 명시([§4-3](#step-consumer-boundary) 함정 #14) |
| 다른 하네스에서 잰 FCP/LCP 시간을 그대로 비교 | 네트워크 모델·캐시·스로틀이 다르면 숫자가 개선으로 보일 뿐이다 | 자산 수·전송 바이트만 직접 비교, 시간은 조건과 함께 참고용([§4-4](#step-web-perf-honesty) 함정 #15) |

<a id="architecture"></a>
## 2. 아키텍처·흐름 — 토큰 분리 → 댓글 → Webhook → agent-bus → 소비자 `read`

```
[로컬 — 토큰 생성·금고 저장 (평문 0 노출)]
  토큰 생성 → 평문은 금고 AGENT_BUS_<CONSUMER>_TOKEN 에 stdin 파이프로만
             → sha256(64자 소문자 hex) 하나만 VM으로 (화면·로그·파일 0회)
        │ (해시만)
        ▼
[VM <compose-dir>/.env — AGENT_BUS_TOKENS_JSON]
  <ADMIN>:    ["read","write","admin"]   (기존, 그대로 보존)
  <CONSUMER>: ["read"]                   (신규)
  .env.bak.<UTC> (0600) ← 임시 파일 0600 → fsync → 재파싱 검증 → os.replace → dir fsync
        │ docker compose up -d --no-deps agent-bus → healthy
        ▼
  agent-bus :8080 (internal edge · SQLite WAL /data/bus.sqlite3)
        ▲  POST /v1/webhooks/github (X-Hub-Signature-256 HMAC)
        │
[GitHub <REPO> issue 댓글] ── comment_id=<COMMENT_ID> · createdAt=UTC(초 단위)
        │
        ▼
  events 1행: seq=<SEQ> · type=github.issue_comment · action=created · created_at=received_at
  webhook_deliveries 1행: delivery_id=<DELIVERY_ID> · event_type=github.issue_comment · event_seq=<SEQ>
  종단 지연 = received_at − GitHub comment createdAt   (실측 예: 2.333초)

[소비자 <CONSUMER> — Authorization: Bearer <CONSUMER_TOKEN> (scopes ["read"])
  GET  /v1/events?since_id=<BEFORE_SEQ>&limit=10 → HTTP 200 · events=[정확히 그 이벤트]
  POST /v1/threads                               → HTTP 403 forbidden ("lacks required scope: write")
  무인증 GET /v1/events                          → HTTP 401 unauthorized
```

- **저장소 정본:** 비공개 [`ooMia/ops-infra`](https://github.com/ooMia/ops-infra) `agent-bus/app/auth.py`(`VALID_SCOPES = ("read","write","admin")` · `sha256(token).hexdigest()` 비교 · `require(scope)`), `agent-bus/app/server.py`(`GET /v1/events`·`GET /v1/stream` = `principal.require("read")`, `POST /v1/threads` = `require("write")`), `deploy/cloud-security-plane/.env`(`AGENT_BUS_TOKENS_JSON` → 컨테이너 `BUS_TOKENS_JSON`).
- **본편·형제 문서와의 관계:** TLS·개통·Webhook 일괄 설정은 [cloud-bringup.md](cloud-bringup.md)·[day2-verification.md](day2-verification.md)를 따른다. 이 문서는 그 뒤에 실행된 **토큰 분리·E2E 측정·소비자 경계 확인**만 담는다.

<a id="variables"></a>
## 3. 플레이스홀더·사전 조건·실행 환경

### 변수

| 플레이스홀더 | 의미 | 예 |
| --- | --- | --- |
| `<BUS_HOST>` | 공개 agent-bus 호스트. `https://<BUS_HOST>` | `bus.example.com` |
| `<REPO>` · `<ISSUE_NUMBER>` | E2E 측정용 댓글을 다는 GitHub 레포와 이슈 번호 | `owner/repo` · `123` |
| `<ADMIN>` | 기존 관리자 프린시펄 이름(`scopes: ["read","write","admin"]`). 건드리지 않는다 | — |
| `<CONSUMER>` | 신규 읽기 전용 소비자 프린시펄 이름(소문자 식별자) | `dashboard-bff` |
| `<CONSUMER_TOKEN>` | `<CONSUMER>`의 평문 Bearer 토큰. **금고에만** — 문서·로그·파일 금지 | — |
| `<CONSUMER_SHA256>` | `<CONSUMER_TOKEN>`의 sha256 64자 소문자 hex. VM `.env`에만 — 문서·로그 금지 | — |
| `<COMMENT_ID>` · `<EVENT_ID>` · `<DELIVERY_ID>` · `<SEQ>` · `<BEFORE_SEQ>` | 측정 대상 식별자. 공개 문서에는 실값을 쓰지 않는다 | — |
| `<compose-dir>` | VM의 compose 디렉터리. VM 명령의 `cwd` | `~/ops-infra/deploy/cloud-security-plane` |
| `<vault-cli>` | 금고 도구의 이름·명령 자리표시자. 표준 이름은 [`ai/VAULT_NAMING.md`](../../VAULT_NAMING.md) | — |

### 실행 환경 (명령마다 다시 표기한다)

- **로컬 토큰 생성·금고 저장:** Nushell 0.118.0 또는 bash + python3. 평문 토큰은 변수·파이프에만 둔다
- **VM(bash + python3 표준 라이브러리 + Docker compose v2):** §4-1 2)부터 4)까지, §4-2 1)부터 2)까지. `docker compose` 컨테이너 안에서 읽기 전용 SQLite(`file:/data/bus.sqlite3?mode=ro`) 조회
- **공개 인터넷 + `curl` + `python3`:** §4-1 5), §4-2 3). 토큰은 `--config -` stdin으로만 넘긴다(argv·히스토리 0)
- **`gh` CLI 2.x(인증됨):** §4-2 1) 댓글 게시·REST 대조
- **사전 조건(공통):**
  - [day2-verification.md §4-2](day2-verification.md#step-repo-settings) 완료 — 대상 `<REPO>`에 `https://<BUS_HOST>/v1/webhooks/github` Webhook이 `active=true`, 이벤트 5종(`pull_request` · `issues` · `issue_comment` · `pull_request_review` · `workflow_run`) 구독
  - [cloud-bringup.md §4-5](cloud-bringup.md#step-probes) 공개 프로브 통과(`bus /healthz` 200, 무서명 webhook 401)
  - VM `<compose-dir>/.env` 권한 `0600`, `agent-bus` 컨테이너 `healthy`
  - 검증된 버전: `OpenBao v2.7.4` · `Pocket ID v3.5.0` · `Nushell 0.118.0` · `gh` 2.x · GitHub REST API

<a id="step-token-split"></a>
## 4-1. agent-bus 최소 권한 토큰 분리 — `<ADMIN>` 유지 + `<CONSUMER>` `["read"]`

- **실행 환경:** 로컬(토큰 생성) → VM SSH(Debian 12 bash + python3 + Docker) → 공개 인터넷 `curl` · **`cwd`:** VM `<compose-dir>` · **사전 조건:** [§3](#variables)
- `.env` 키는 `AGENT_BUS_TOKENS_JSON`이고 compose가 컨테이너 `BUS_TOKENS_JSON`으로 주입한다. 값은 `{"<name>": {"sha256": "<64자 소문자 hex>", "scopes": ["read", ...]}}` 형태다. 토큰 생성·해시 CLI 규약은 [`../agent-bus/README.md`](../agent-bus/README.md#토큰-해시-생성-cli)를 따른다.

### 1) 토큰 생성·금고 저장(로컬) — 평문은 금고로만

- 평문 토큰은 로컬에서 생성해 **금고 표준 이름** `AGENT_BUS_<CONSUMER>_TOKEN`(공백 없는 대문자 `UPPER_SNAKE_CASE`)에 **stdin 파이프**로만 넣는다. 화면·파일·로그·채팅에 0회.
- 서버에 넣을 값은 평문이 아니라 **sha256(hex) 하나**뿐이다. 이 값도 화면·로그에 남기지 말고 VM `read -rs` 입력으로만 넘긴다.

```nu
# 실행 환경: 로컬 Nushell 0.118.0 · 평문 토큰은 변수·파이프에만 둔다 (출력·파일 0회)
let tok = (random chars --length 48)
$tok | <vault-cli> set AGENT_BUS_<CONSUMER>_TOKEN --stdin
print $"sha256=($tok | hash sha256)"   # 64자 소문자 hex 하나만 출력 → VM 프롬프트로만 전달
```

bash 대안(같은 순서):

```bash
# 실행 환경: 로컬 bash + python3 · 평문은 변수·파이프에만 둔다 (출력·파일 0회)
TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf '%s' "$TOKEN" | <vault-cli> set AGENT_BUS_<CONSUMER>_TOKEN --stdin
printf '%s' "$TOKEN" | python3 -c 'import sys, hashlib; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'
unset TOKEN
```

성공 기준: 금고에 `AGENT_BUS_<CONSUMER>_TOKEN` 이름이 보이고, stdout에는 64자 소문자 hex 한 줄만 나온다. `<vault-cli> …`는 금고 도구별 명령의 자리표시자다 — 핵심은 평문이 **stdin 파이프**로만 금고에 들어가고 argv·환경변수·파일·터미널에 남지 않는다는 것이다.

### 2) 기존 프린시펄 점검 — 이름·스코프 배열만(해시 값 0 출력)

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: <compose-dir> · 사전 조건: §3
# .env 요약 — 키 목록·프린시펄 이름·스코프·해시 '길이'만 출력한다 (토큰·해시 값은 절대 출력하지 않는다)
python3 - <<'PY'
import json
from pathlib import Path

p = Path(".env")
print("env_mode", oct(p.stat().st_mode & 0o777), "size", p.stat().st_size)
vals = {}
for ln in p.read_text().splitlines():
    s = ln.strip()
    if s and not s.startswith("#") and "=" in s:
        k, v = s.split("=", 1)
        vals[k.strip()] = v.strip().strip('"').strip("'")
j = json.loads(vals["AGENT_BUS_TOKENS_JSON"])
print("principals", json.dumps({k: (v or {}).get("scopes") for k, v in j.items()}))
print("sha_len", {k: len((v or {}).get("sha256", "")) for k, v in j.items()})
PY
```

성공 기준: `env_mode 0o600` · `principals`에 `<ADMIN>`의 스코프 배열(`["read","write","admin"]`)이 있고 아직 `<CONSUMER>`는 없다 · `sha_len`은 64(값이 아니라 길이만 확인).

### 3) 타임스탬프 백업 + 원자적 교체 — `<ADMIN>` 유지, `<CONSUMER>` `["read"]` 추가

- 백업은 같은 디렉터리의 `.env.bak.<UTC 타임스탬프>`(`0600`). 교체는 **같은 디렉터리 임시 파일**에 쓰고 → `flush` + `os.fsync` → `chmod 0600` → 다시 파싱해 `<ADMIN>` 불변·`<CONSUMER>` 추가를 확인 → `os.replace` → 부모 디렉터리 fsync. 다른 줄·키 33개는 그대로 둔다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: <compose-dir> · 사전 조건: 2) 점검 완료, 1)의 sha256 준비
# sha256은 화면·채팅·로그에 남기지 않도록 숨김 입력으로 받는다.
read -rs -p "sha256 (64 hex): " CONSUMER_SHA256 && echo
export CONSUMER_SHA256 ADMIN_NAME="<ADMIN>" CONSUMER_NAME="<CONSUMER>"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
BAK=".env.bak.$TS"
cp -p .env "$BAK" && chmod 600 "$BAK"
echo "backup=$BAK mode=$(stat -c '%a' "$BAK")"

python3 - <<'PY'
import json, os, tempfile
from pathlib import Path

env_path = Path(".env")
sha = os.environ["CONSUMER_SHA256"]
admin = os.environ["ADMIN_NAME"]
consumer = os.environ["CONSUMER_NAME"]
assert len(sha) == 64 and all(c in "0123456789abcdef" for c in sha), "bad sha256"

raw = env_path.read_text(encoding="utf-8")
lines = raw.splitlines(keepends=True)
idx = next((i for i, ln in enumerate(lines) if ln.startswith("AGENT_BUS_TOKENS_JSON=")), None)
if idx is None:
    raise SystemExit("AGENT_BUS_TOKENS_JSON line not found")

line = lines[idx]
body = line.rstrip("\n")
nl = line[len(body):] or "\n"
key, val = body.split("=", 1)
quote = ""
if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
    quote = val[0]
    inner = val[1:-1]
else:
    inner = val
current = json.loads(inner)
if not isinstance(current, dict) or admin not in current:
    raise SystemExit(f"unexpected AGENT_BUS_TOKENS_JSON structure: missing {admin}")
before = {k: (v or {}).get("scopes") for k, v in current.items()}
new = dict(current)
new[consumer] = {"sha256": sha, "scopes": ["read"]}
serialized = json.dumps(new, ensure_ascii=False, separators=(",", ":"))
if quote == '"':
    serialized_for_line = serialized.replace("\\", "\\\\").replace('"', '\\"')
    new_line = f'{key}="{serialized_for_line}"{nl}'
elif quote == "'":
    new_line = f"{key}='{serialized}'{nl}"
else:
    new_line = f"{key}={serialized}{nl}"
lines[idx] = new_line

tmp_fd, tmp_name = tempfile.mkstemp(prefix=".env.tmp.", dir=str(env_path.parent))
try:
    with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
        fh.write("".join(lines))
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp_name, 0o600)
    check = Path(tmp_name).read_text(encoding="utf-8")
    ck_val = next(l for l in check.splitlines() if l.startswith("AGENT_BUS_TOKENS_JSON=")).split("=", 1)[1]
    if ck_val and ck_val[0] in ("'", '"'):
        ck_val = ck_val[1:-1]
    ck = json.loads(ck_val)
    assert ck.get(admin) == current[admin] and ck.get(consumer, {}).get("scopes") == ["read"]
    os.replace(tmp_name, env_path)
    d = os.open(str(env_path.parent), os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)
finally:
    if os.path.exists(tmp_name):
        os.unlink(tmp_name)

print("principals_before", json.dumps(before))
print("principals_after", json.dumps({k: (v or {}).get("scopes") for k, v in ck.items()}))
print("env_mode_after", oct(env_path.stat().st_mode & 0o777))
PY
unset CONSUMER_SHA256
```

성공 기준: `backup=.env.bak.<UTC> mode=600` · `principals_before`에 `<ADMIN>` `["read","write","admin"]` · `principals_after`에 `<ADMIN>`(같은 배열 그대로) + `<CONSUMER>` `["read"]` · `env_mode_after 0o600` · 출력에 해시 값 0건.

### 4) 단일 컨테이너 재생성 — `agent-bus`만

- `--no-deps`로 **agent-bus 한 컨테이너만** 재생성해 새 환경변수를 반영한다. healthcheck가 `healthy`가 될 때까지 최대 90초 폴링한다. 다른 컨테이너는 내리지 않는다.

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: <compose-dir> · 사전 조건: 3) 교체 완료
docker compose up -d --no-deps agent-bus
cid="$(docker compose ps -q agent-bus)"
for i in $(seq 1 90); do
  st=$(docker inspect --format '{{.State.Health.Status}}' "$cid" 2>/dev/null || echo missing)
  [ "$st" = "healthy" ] && break
  sleep 1
done
echo "agent_bus_health=$st"

# 컨테이너에 주입된 프린시펄(이름·스코프만, 해시 0 출력)
docker inspect "$cid" --format '{{range .Config.Env}}{{println .}}{{end}}' | python3 -c '
import sys, json
for line in sys.stdin:
    if line.startswith("BUS_TOKENS_JSON="):
        j = json.loads(line.split("=", 1)[1])
        print("container_principals", json.dumps({k: (v or {}).get("scopes") for k, v in j.items()}))
'
```

성공 기준: `docker compose up -d --no-deps agent-bus` 출력에 `Container … Recreated/Started`, `agent_bus_health=healthy`, `container_principals`에 `<ADMIN>` `["read","write","admin"]` + `<CONSUMER>` `["read"]`(해시 0 출력).

### 5) 공개 HTTPS 3-way 검증 — 무인증 `401` · 읽기 `200` · 쓰기 `403`

- 판정은 상태 코드와 `error.code`로만 한다. 토큰은 `curl --config -` stdin으로만 넘겨 argv·셸 히스토리에 남기지 않는다.

```bash
# 실행 환경: 공개 인터넷 가능한 셸 + curl + python3 · 사전 조건: 4) healthy, 1)의 평문 토큰
read -rs -p "consumer token: " BUS_READ_TOKEN && echo

# 1) 무인증 GET /v1/events → 401
curl -sS -o /dev/null -w "noauth_events=%{http_code}\n" --max-time 10 \
  "https://<BUS_HOST>/v1/events?since_id=0&limit=5"

# 2) <CONSUMER>(read) GET /v1/events → 200
printf 'header = "Authorization: Bearer %s"\n' "$BUS_READ_TOKEN" | curl -sS --config - -o /dev/null -w "read_events=%{http_code}\n" --max-time 10 \
  "https://<BUS_HOST>/v1/events?since_id=0&limit=5"

# 3) <CONSUMER>(read) POST /v1/threads → 403 forbidden (lacks required scope: write)
printf 'header = "Authorization: Bearer %s"\n' "$BUS_READ_TOKEN" | curl -sS --config - -X POST -H "Content-Type: application/json" -d '{"title":"scope check"}' -o /tmp/scope403.json -w "write_threads=%{http_code}\n" --max-time 10 \
  "https://<BUS_HOST>/v1/threads"
python3 -c 'import json; d=json.load(open("/tmp/scope403.json")); e=d.get("error") or {}; print("error_code=", e.get("code"), "message=", e.get("message"))'
unset BUS_READ_TOKEN
```

성공 기준(2026-12-30 실측): `noauth_events=401`(`error.code=unauthorized`) · `read_events=200`(events 5건) · `write_threads=403`(`error_code=forbidden`, `message=token for '<CONSUMER>' lacks required scope: write`).

<a id="step-webhook-e2e"></a>
## 4-2. GitHub 댓글 → Webhook → agent-bus → 소비자 E2E 측정

- **실행 환경:** VM SSH(SQLite 읽기 전용) + `gh` 인증 셸(댓글 게시) + `curl`(소비자 읽기) · **사전 조건:** [§4-1](#step-token-split) 완료, 대상 레포 Webhook 5종 활성
- 측정 순서: **기준 커서(`BEFORE_SEQ`) 기록 → 댓글 게시(`comment_id`·`createdAt` UTC 기록) → SQLite에서 `events`·`webhook_deliveries` 행 확인·지연 계산 → 소비자 토큰으로 같은 이벤트 읽기 대조**. GitHub의 `created_at`은 초 단위이므로 계산한 지연은 **±1초 오차**를 가진 상한 근사치다.

### 1) 기준 커서 기록 + 댓글 게시

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: <compose-dir> · 읽기 전용 (mode=ro)
docker compose exec -T agent-bus python3 - <<'PY'
import sqlite3
c = sqlite3.connect("file:/data/bus.sqlite3?mode=ro", uri=True)
print("events,max_seq", c.execute("select count(*), coalesce(max(seq),0) from events").fetchone())
print("deliveries", c.execute("select count(*) from webhook_deliveries").fetchone()[0])
PY
```

`max_seq`를 `<BEFORE_SEQ>`로 적어 둔 뒤, `gh` 인증된 셸에서 대상 이슈에 댓글을 하나 단다:

```bash
# 실행 환경: gh 인증된 셸 · 사전 조건: 대상 레포 쓰기 권한 (댓글 1건)
gh api "repos/<REPO>/issues/<ISSUE_NUMBER>/comments" \
  -f body='E2E latency probe (placeholder text)' \
  --jq '{comment_id: .id, node_id: .node_id, created_at: .created_at}'
```

성공 기준: `comment_id=<COMMENT_ID>`와 초 단위 UTC `created_at`이 출력된다. 두 값을 다음 단계로 넘긴다.

### 2) Webhook → agent-bus SQLite 도착 확인·종단 지연 계산 (읽기 전용)

```bash
# 실행 환경: VM SSH (Debian 12, bash) · cwd: <compose-dir> · 읽기 전용 (mode=ro)
export COMMENT_ID="<COMMENT_ID>" COMMENT_CREATED_AT="<COMMENT_CREATED_AT_UTC>"
docker compose exec -T -e COMMENT_ID="$COMMENT_ID" -e COMMENT_CREATED_AT="$COMMENT_CREATED_AT" agent-bus python3 - <<'PY'
import json, os, sqlite3

comment_id = int(os.environ["COMMENT_ID"])
c = sqlite3.connect("file:/data/bus.sqlite3?mode=ro", uri=True)
rows = c.execute("select seq, type, actor, created_at, payload from events order by seq desc limit 50").fetchall()
hit = None
for seq, typ, actor, created, payload in rows:
    try:
        d = json.loads(payload)
    except Exception:
        continue
    if d.get("comment_id") == comment_id:
        hit = (seq, typ, actor, created, d)
        break
if not hit:
    print("arrived=no")
else:
    from datetime import datetime
    seq, typ, actor, created, d = hit
    print(json.dumps({
        "arrived": "yes", "seq": seq, "type": typ, "event": d.get("event"),
        "action": d.get("action"), "comment_id": d.get("comment_id"),
        "repository": d.get("repository"), "number": d.get("number"),
        "created_at": created, "received_at": d.get("received_at"),
        "updated_at": d.get("updated_at"), "delivery": d.get("delivery"),
    }, ensure_ascii=False))
    row = c.execute(
        "select delivery_id, event_type, event_seq, received_at from webhook_deliveries where event_seq=?",
        (seq,),
    ).fetchone()
    print("delivery_row", row)
    gh_ts = os.environ["COMMENT_CREATED_AT"].replace("Z", "+00:00")
    rx = (d.get("received_at") or created).replace("Z", "+00:00")
    delta = datetime.fromisoformat(rx) - datetime.fromisoformat(gh_ts)
    print("latency_seconds", round(delta.total_seconds(), 3))
PY
```

성공 기준: `arrived=yes` · `type=github.issue_comment` · `action=created` · `seq=<SEQ>` · `repository=<REPO>` · `comment_id=<COMMENT_ID>` · `created_at`(=`received_at`)에 밀리초가 붙는다 · `delivery_row`에 `(delivery_id, event_type='github.issue_comment', event_seq=<SEQ>, received_at)` 1행 · `latency_seconds` > 0.

### 3) 소비자 `<CONSUMER>` 토큰으로 `GET /v1/events?since_id=<BEFORE_SEQ>&limit=10` 대조 (읽기 200)

```bash
# 실행 환경: 공개 인터넷 가능한 셸 + curl + python3 · 사전 조건: [§4-1](#step-token-split) 5) 토큰, <BEFORE_SEQ>·<COMMENT_ID>
read -rs -p "consumer token: " BUS_READ_TOKEN && echo
printf 'header = "Authorization: Bearer %s"\n' "$BUS_READ_TOKEN" | curl -sS --config - --max-time 10 \
  "https://<BUS_HOST>/v1/events?since_id=<BEFORE_SEQ>&limit=10" -o /tmp/events_after.json -w "events_read=%{http_code}\n"
python3 - <<'PY'
import json
d = json.load(open("/tmp/events_after.json"))
events = d.get("events", [])
print("next_since_id", d.get("next_since_id"), "has_more", d.get("has_more"), "count", len(events))
match = [e for e in events if (e.get("data") or {}).get("comment_id") == int("<COMMENT_ID>")]
print("exact_event", bool(match), "type", [e.get("type") for e in match], "seq", [e.get("id") for e in match])
PY
unset BUS_READ_TOKEN
```

성공 기준: `events_read=200` · `events`에 `type=github.issue_comment`·`action=created`·`comment_id=<COMMENT_ID>`인 정확히 그 이벤트 1건 · `next_since_id=<SEQ>` · `has_more=false`(다른 이벤트가 없을 때).

### 4) 실측 예시(2026-12-30 UTC)

| 항목 | 실측 값 |
| --- | --- |
| 댓글 `createdAt`(GitHub REST) | 초 단위 UTC (`…:15Z`) |
| event `seq` / `type` / `action` | `<SEQ>`(예: 62) · `github.issue_comment` · `created` |
| `events.created_at`(= `received_at`) | 밀리초 단위 UTC (`…:17.333Z`) |
| **종단 지연**(GitHub 댓글 생성 → DB 기록) | **2.333초** (GitHub 시각이 초 단위라 ±1초) |
| `webhook_deliveries` | 1행 — `event_type=github.issue_comment` · `event_seq=<SEQ>` · 같은 `received_at` |
| DB 총량 변화 | events 1행·deliveries 1행 증가(총 62/62) |
| 소비자 읽기 | `GET /v1/events?since_id=<BEFORE_SEQ>&limit=10` → `200` · 정확히 그 이벤트 1건 · `next_since_id=62` |

<a id="step-consumer-boundary"></a>
## 4-3. 소비자 통합·런타임 경계 함정

### 함정 #13 — 샌드박스 미니앱 백엔드는 사용자 정의 시크릿을 받지 못한다 (`unconfigured`)

- **증상(실측):** 소비자 백엔드의 `GET api/load` 응답에서 `sync`가 `{"agents":…,"has_more":0,"last_cursor":0,"last_error":"unconfigured","last_synced_at":null}`로 돌아온다. `AGENT_BUS_READ_TOKEN`이 비면 소비자의 `sync_events()`가 **네트워크 호출 전에** `last_error="unconfigured"`를 반환한다.
- **원인:** 샌드박스형 미니앱 백엔드의 런타임 환경변수는 `DATA_DIR`·`STATE_FILE` 같은 **플랫폼 정의값뿐**이고, 사용자 정의 환경변수(시크릿) 주입 수단이 없다(CLI 명령 목록에도 없음). 문서상 백엔드 코드의 아웃바운드 인터넷 fetch는 허용되지만, 토큰이 프로세스에 전달되지 않으므로 **이 흐름에서 실제 bus 호출은 시도되지 않았다**(측정값 아님 = 확인 안 함).
- **금지 폴백:** 토큰을 백엔드가 읽게 하려고 평문 토큰을 저장소·워크스페이스 파일에 커밋·저장하지 않는다. 이 런타임에는 안전한 전달 경로가 없다.
- **해결·대기:** 플랫폼에 시크릿/환경변수 주입 통로(예: 플랫폼 secret store)가 생길 때까지 상태를 **`unconfigured`로 정직하게 유지**한다. 통로가 생기면 `AGENT_BUS_READ_TOKEN`에 금고의 `AGENT_BUS_<CONSUMER>_TOKEN` 값을 주입한다.
- **확인:** `last_error == "unconfigured"` · `last_synced_at == null` · `last_cursor == 0`. (토큰 주입 후에는 §4-2 3)의 읽기 200과 소비자 스냅샷 반영을 함께 대조한다.)

### 함정 #14 — `github.issue_comment`가 소비자 allowlist 밖이면 커서만 전진한다

- **증상(코드 열람):** 소비자 `event_sync`의 `apply_status()`가 `github.issue_comment`를 알 수 없는 `github.*` 이벤트로 보고 무시한다(`github_kind()` → `None`). 그래서 토큰이 주입돼 sync가 돌아도 **`issue_comment`는 커서만 전진하고 큐·UI 스냅샷은 변하지 않는다**(큐 반영 대상은 `pull_request`·`issues` 이벤트뿐).
- **원인:** 소비자 핸들러의 `github.*` kind 매핑·allowlist가 `github.pull_request`·`github.issues`만 나열하고 `github.issue_comment`를 빠뜨렸다.
- **해결:** 소비자 `event_sync` 핸들러의 `github.*` allowlist·kind 매핑에 **`github.issue_comment`**(`action: created` 등)를 명시적으로 추가하고, 소비자 오프라인 테스트 이벤트에 `issue_comment` 1건을 포함한다. 커서 전진과 상태 반영이 같은 이벤트에서 함께 일어나는지 확인한다.
- **확인:** §4-2 3)의 `events` 1건이 소비자 스냅샷(큐 항목 수·`last_synced_at`·`last_cursor`) 변화와 1:1로 맞는지 이벤트 1건으로 대조. **이 발견은 코드 열람에 근거하며, 수정 후 재실행은 이 기록에서 확인 안 함이다.**

<a id="step-web-perf-honesty"></a>
## 4-4. 라이브 웹 성능 측정 정직성 (`A-14`)

- **원칙:** 이전 측정과 비교할 때 **자산 요청 수·encoded/transfer 바이트·preload 태그 수·`font-display`**처럼 하네스와 무관한 지표만 직접 비교한다. **FCP/LCP/CLS 절대 시간**은 하네스·네트워크 모델·캐시 상태가 같을 때만 비교하고, 다르면 "직접 비교 대상 아님"으로 표기한다.
- **실측 조건(2026-12-30 UTC):** Playwright + `chrome-headless-shell` · 뷰포트 `390×844`(`is_mobile=True`, DPR 2) · 새 컨텍스트(콜드 캐시) · 무제한 3회 + CDP `Network.emulateNetworkConditions` Slow 4G(1.6 Mbps/750 kbps/150 ms RTT) 2회.
- **과거 기준선과 다른 점:** 2026-10-16 수치는 Docs·Chrome·서버 request-level throttling 3회 중앙값이었다. 오늘은 하네스(Playwright headless) · 네트워크 모델(CDP Slow 4G) · 캐시 상태가 달라 **시간 값은 참고용**이고 전송량·요청 수만 비교했다. LCP 엘리먼트 URL은 PerformanceObserver가 빈 문자열로 보고해 미확인이다.

### 비교 가능/불가 구분

| 직접 비교 가능(하네스 무관) | 조건이 다르면 직접 비교 불가 |
| --- | --- |
| 폰트·CSS 요청 수, `encoded body`/`transfer` 바이트 | FCP·LCP·CLS 절대 시간(ms) |
| preload 태그 수·속성(`as=font`, `type=font/woff2`, `crossorigin`) | LCP 엘리먼트 URL(보고 비어 있었음) |
| `@font-face` 수와 `font-display` 값 | 스로틀 조건이 다른 시간 표 |

### 실측 표(2026-12-30 · 390×844)

| 항목 | 2026-10-16 PR #81 이전 | PR #81 이후 | 2026-12-30 실측 |
| --- | --- | --- | --- |
| 폰트 요청 수 | 26 | 15 | **21** (Workshop Display 1 + Noto Sans KR Variable 20 subset) |
| 폰트 bytes | 263,908 | 267,301 | **402,488** encoded body (transfer 406,818) |
| CSS bytes | 72,809 | 44,986 | **45,106** encoded body (decoded 188,986, transfer 45,287) |
| 전송량 | 477,370 | 453,076 | **563,679** encoded body (transfer 592,539) |
| preload 태그 | 확인 안 함 | 확인 안 함 | **1개** (`/_astro/fonts/<HASH>.woff2`, `as=font`, `type=font/woff2`, `crossorigin`) |
| font-display | 확인 안 함 | 확인 안 함 | `@font-face` 124개 전부 `swap` + HTML 인라인 2개 `swap` |
| FCP / LCP (스로틀, 참고용·비교 불가) | 1.841s / 2.381s | 1.648s / 2.256s | 780ms / 780ms (CDP Slow 4G 2회 동일) |
| CLS (스로틀, 참고용) | 3회 중 1회 0.122156 잔여 | 동일 | 0.00128 (2회 동일) |
| FCP / LCP / CLS (무제한) | — | — | 152–652 ms / 152–784 ms / 0 (3회) |

- 폰트 402,488 B 중 Noto Sans KR Variable 20 subset이 380,200 B, Workshop Display(preload 1개)가 22,288 B다.
- **보고 규칙:** 시간을 인용할 때는 하네스·스로틀·캐시 조건을 같은 문장에 적고, 조건이 다른 기준선과 비교하지 않는다. 비교할 수 없는 항목은 표에서 `확인 안 함`·`참고용·비교 불가`로 표시한다.

<a id="traps"></a>
## 5. 함정 3선 요약 (#13~#15)

[day2-verification.md §5](day2-verification.md#traps)의 함정 #11·#12에 이어지는 번호다. 앞의 함정 #1부터 #7까지는 본편 [`README.md` §5](README.md#traps), #8부터 #10까지는 [cloud-bringup.md §5](cloud-bringup.md#traps)에 있다.

| # | 증상(실측/코드 열람) | 원인 | 해결 | 확인 |
| --- | --- | --- | --- | --- |
| 13 ([§4-3](#step-consumer-boundary)) | 소비자 백엔드 sync가 `last_error:"unconfigured"` · `last_synced_at:null` · 네트워크 호출 0회 | 샌드박스 미니앱 백엔드 런타임에 사용자 정의 env/시크릿 주입 통로가 없음 | 평문 토큰을 저장소·워크스페이스 파일에 두지 않고, 플랫폼 secret 주입 통로가 생길 때까지 `unconfigured` 유지 | `last_error=="unconfigured"` (주입 후엔 읽기 200 대조) |
| 14 ([§4-3](#step-consumer-boundary)) | `github.issue_comment`가 커서만 전진하고 UI 스냅샷 미변경(코드 열람) | 소비자 `event_sync`의 `github.*` 매핑·allowlist가 `pull_request`·`issues`만 담고 `issue_comment` 누락 | allowlist에 `github.issue_comment` 추가 + 오프라인 테스트 이벤트 1건 | 받은 이벤트 1건 ↔ 스냅샷 변화 1:1 대조(수정 후 실측 필요) |
| 15 ([§4-4](#step-web-perf-honesty)) | 다른 하네스·스로틀에서 잰 FCP/LCP 시간을 그대로 비교 | 하네스·네트워크 모델·캐시 상태가 달라 시간 비교가 성립하지 않음 | 요청 수·전송 바이트만 직접 비교, 시간은 조건 명시·참고용으로만 | 같은 조건 반복값 분리(무제한 3회 · Slow 4G 2회) |

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 값 | 공개 저장소(이 문서)에 쓰는 것 | 실제 값이 있어야 하는 곳 |
| --- | --- | --- |
| 도메인·공개 호스트 | `<BUS_HOST>`(예 `bus.example.com`) | VM `.env`, Cloudflare 대시보드 |
| 레포·이슈 | `<REPO>` · `<ISSUE_NUMBER>` | 대상 GitHub 레포 |
| 프린시펄 이름 | `<ADMIN>` · `<CONSUMER>` | VM `.env` `AGENT_BUS_TOKENS_JSON` |
| 평문 토큰 | 없음(이름만) `<CONSUMER_TOKEN>` | 금고 named secret `AGENT_BUS_<CONSUMER>_TOKEN` |
| sha256 해시 | 없음(길이 64만) `<CONSUMER_SHA256>` | VM `.env`(컨테이너 `BUS_TOKENS_JSON`) |
| 댓글·이벤트·delivery·seq | `<COMMENT_ID>` · `<EVENT_ID>` · `<DELIVERY_ID>` · `<SEQ>` · `<BEFORE_SEQ>` | SQLite `/data/bus.sqlite3` |
| 소비자 런타임·프로젝트 ID | 없음 | 미니앱 플랫폼 메타데이터 |
| 개인 경로·VM 이름·SSH 사용자·Tailscale IP | `<compose-dir>` | 로컬 `~/.ssh/config`·VM `.env` |

- 문서·PR·로그에는 상태 코드·`true/false`·개수·지연 초·바이트만 남긴다. 토큰·해시 값·UUID·이메일·실제 도메인·레포 목록·프로젝트 ID는 옮기지 않는다.

<a id="evidence"></a>
## 7. 검증 결과·범위 (2026-12-30 UTC 실측)

### 실측 통과 (에이전트가 직접 관찰)

| 항목 | 결과 |
| --- | --- |
| 토큰 분리 전 점검([§4-1](#step-token-split) 2) | `.env` mode `0600` · 프린시펄 1개 `<ADMIN>` `["read","write","admin"]` · `sha_len` 64 (값 미출력) |
| 백업·원자적 교체([§4-1](#step-token-split) 3) | `.env.bak.<UTC>` `0600` · 다른 키 33개 유지 · 재파싱 검증 후 `os.replace` · `<ADMIN>` 스코프 불변 + `<CONSUMER>` `["read"]` · 교체 후 mode `0600` |
| 단일 컨테이너 재생성([§4-1](#step-token-split) 4) | `docker compose up -d --no-deps agent-bus` 성공 → `healthy` · 컨테이너 env 프린시펄에 `<ADMIN>`+`<CONSUMER>`(스코프만 확인) |
| 공개 HTTPS 3-way([§4-1](#step-token-split) 5) | 무인증 `GET /v1/events` **401** `unauthorized` · `<CONSUMER>` `GET /v1/events` **200** · `<CONSUMER>` `POST /v1/threads` **403** `forbidden`(`lacks required scope: write`) |
| 댓글 게시([§4-2](#step-webhook-e2e) 1) | `comment_id=<COMMENT_ID>` · 초 단위 UTC `createdAt` 기록 |
| Webhook → SQLite([§4-2](#step-webhook-e2e) 2) | `events` 1행(`seq=<SEQ>` · `github.issue_comment` · `created`) + `webhook_deliveries` 1행(같은 `event_seq`) · 종단 지연 **2.333초** · DB 총량 62/62 |
| 소비자 읽기([§4-2](#step-webhook-e2e) 3) | `GET /v1/events?since_id=<BEFORE_SEQ>&limit=10` **200** · `next_since_id=<SEQ>` · `has_more=false` · 정확히 그 이벤트 1건 |
| 라이브 웹 성능([§4-4](#step-web-perf-honesty)) | 390×844 headless Chromium · 무제한 3회 + Slow 4G 2회 · 자산 수·바이트 실측(폰트 21요청 402,488 B · CSS 45,106 B · 전송 563,679 B · preload 1개) |
| Nu/bash 블록 | 이 문서의 Nu 블록 `nu --ide-check 0` 오류 0건 · bash 블록 `bash -n` 오류 0건 (수치는 PR 본문) |
| 문서 검증 | `bash ai/tests/run.sh` 통과 · `python3 -B ai/scripts/check-frontmatter.py` 위반 0 · `bash ai/scripts/check-allowed-paths.sh origin/main` 통과 · `git diff --check` rc 0 (수치는 PR 본문) |

### 미연결·확인 안 함 (정직 분리)

- **소비자 백엔드 동기화:** `last_error: "unconfigured"` · `last_synced_at: null` · `last_cursor: 0`. 토큰이 프로세스에 전달되지 않아 **실제 bus 호출은 시도되지 않았다** — 측정값이 아니며, 플랫폼 시크릿 주입 통로가 생긴 뒤에 측정한다(함정 #13).
- **`github.issue_comment` 소비자 반영:** 소비자 코드 열람으로 allowlist 누락을 확인했을 뿐, 수정과 재실행은 하지 않았다(함정 #14).
- **FCP/LCP 절대 시간의 과거 대비 동등성:** 하네스·스로틀·캐시 상태가 달라 직접 비교하지 않았다. LCP 엘리먼트 URL은 PerformanceObserver가 빈 문자열로 보고해 미확인이다(함정 #15).
- 토큰 회전·폐기, VM 재부팅 후 재검증, 소비자 런타임의 시크릿 주입 기능 자체는 이 기록 범위 밖이다.

<a id="sources"></a>
## 8. 공식 근거

- GitHub REST — [Create an issue comment](https://docs.github.com/en/rest/issues/comments#create-an-issue-comment) · [Webhook events and payloads(`issue_comment`)](https://docs.github.com/en/webhooks/webhook-events-and-payloads#issue_comment) · [Validating webhook deliveries(`X-Hub-Signature-256`)](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
- SQLite — [Uniform Resource Identifiers(`file:…?mode=ro` read-only)](https://www.sqlite.org/uri.html)
- Docker Compose — [`up --no-deps`](https://docs.docker.com/reference/cli/docker/compose/up/) · Docker — [`inspect`](https://docs.docker.com/reference/cli/docker/inspect/)
- curl — [`--config`(stdin `-`으로 옵션 전달)](https://curl.se/docs/manpage.html#--config)
- Nushell — [`random chars`](https://www.nushell.sh/commands/docs/random_chars.html) · [`hash sha256`](https://www.nushell.sh/commands/docs/hash_sha256.html)
- Web performance — [Chrome DevTools Protocol `Network.emulateNetworkConditions`](https://chromedevtools.github.io/devtools-protocol/tot/Network/#method-emulateNetworkConditions) · [web.dev Web Vitals](https://web.dev/articles/vitals)
- 저장소 내부 규약 — [`../agent-bus/README.md`](../agent-bus/README.md#4-인증권한) · [`ai/VAULT_NAMING.md`](../../VAULT_NAMING.md)

<a id="limits"></a>
## 9. 한계·범위 밖

- 본편 [`README.md`](README.md)(§4-1부터 §4-11까지·함정 #1부터 #7까지) · [cloud-bringup.md](cloud-bringup.md)(§4-1부터 §4-6까지·함정 #8부터 #10까지) · [day2-verification.md](day2-verification.md)(§4-1부터 §4-4까지·함정 #11·#12)는 반복하지 않는다.
- 토큰 회전·폐기·여러 소비자 동시 관리·`agent-bus-ops.sh add-token` 경로는 [`../agent-bus/README.md`](../agent-bus/README.md#운영-보조-스크립트-scriptsagent-bus-opssh)를 따른다.
- 소비자 코드 수정(`github.issue_comment` allowlist)과 플랫폼의 시크릿 주입 기능은 이 기록 시점에 **미확인·미구현**이다. 성능 최적화 자체(폰트 서브셋·preload 변경)는 사이트 저장소 작업이며, 이 문서는 측정 비교 규칙만 담는다.
