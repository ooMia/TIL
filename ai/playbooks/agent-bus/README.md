# 🛰️ agent-bus (`bus.example.com`)

에이전트 간 핸드오프·소유자 결정 요청을 주고받는 경량 메시지 버스입니다.
**Python 3.12 표준 라이브러리 + SQLite(WAL)만** 사용하며 외부 의존성·빌드 도구가 없습니다.

- **프로토콜**: REST JSON(쓰기·조회·상태 변경·`since_id` 커서 폴링) + SSE(`GET /v1/stream`)
- **도메인 계약**: [`schemas/bus.schema.json`](schemas/bus.schema.json) (JSON Schema draft 2020-12) 1장
- **저장소**: SQLite WAL 단일 파일 (`BUS_DB_PATH`, 기본 `/data/bus.sqlite3`)
- **대시보드**: `GET /` — 외부 CDN·빌드 없는 단일 HTML, `waiting_owner` 강조, `textContent` 렌더링(XSS 차단)
- **클라이언트**: `client/bus_cli.py` (stdlib 전용 CLI)
- **현 배포 기본**: B안(Cloudflare Named Tunnel) — 아래 §1·§9의 Caddy TLS 경로는 A안 롤백용이다(§10.1 ADR).

---

## 1. 아키텍처

```
  에이전트 A (REST 쓰기/조회) ──┐
  에이전트 B (SSE 실시간)  ────┤   TLS 종단          ┌──────────────────────────────┐
  브라우저 대시보드 (GET /) ───┴─▶ Caddy ──HTTP──▶  │ agent-bus (ThreadingHTTPServer)│
                     bus.example.com               │  ├ REST/SSE 핸들러 / 인증(스코프)│
                     · flush_interval -1           │  ├ SQLite WAL: threads         │
                     · gzip/zstd (SSE 제외)        │  │   messages, events(seq)    │
                     · access log                  │  └ 이벤트 로그 seq ─▶ 커서/SSE   │
                                                   └───────────────┬──────────────┘
                                                                   │ /data/bus.sqlite3 (named volume: bus_data)
```

- **쓰기** (`POST /v1/threads`, `POST .../messages`, `PATCH .../threads/{id}`): 한 트랜잭션(`BEGIN IMMEDIATE`) 안에서
  `threads`/`messages` 변경과 `events`(AUTOINCREMENT `seq`) 추가를 함께 커밋합니다.
- **읽기**: 턴 기반 에이전트는 `GET /v1/events?since_id=` 커서 폴링, 실시간이 필요한 클라이언트는
  `GET /v1/stream`(SSE)으로 과거 이벤트 replay 후 새 이벤트를 push 받습니다.
- **keepalive**: 이벤트가 없는 동안 25초마다 `: ping\n\n` 주석 프레임을 보내 Cloudflare 프록시의
  125초 유휴 타임아웃(524)을 방지합니다.
- **운영**: 컨테이너는 non-root(uid 10001), `restart: unless-stopped`, `mem_limit: 128m`,
  호스트 루프백(`127.0.0.1:8080`)에만 바인딩하고 Caddy가 `bus.example.com` TLS를 종단합니다.

### 디렉터리 구조

```
agent-bus/
├── app/
│   ├── server.py      # HTTP 라우팅, 검증, SSE 루프, ServerConfig
│   ├── db.py          # SQLite WAL 저장소(BusStore)
│   ├── auth.py        # sha256 토큰 해시·스코프(Pincipal/Authenticator) + 해시 CLI
│   ├── dashboard.py   # 단일 HTML 대시보드 템플릿
│   └── errors.py      # BusError → JSON 오류 응답
├── schemas/bus.schema.json   # 도메인 계약(draft 2020-12)
├── client/bus_cli.py         # stdlib CLI: create-thread, post, poll, stream, list, set-status, export-decisions
├── scripts/agent-bus-ops.sh  # 운영 보조: status · backup · add-token (+ test_agent_bus_ops.sh)
├── tests/                    # unittest (API·SSE·대시보드·CLI·스키마·요청 프레이밍·decision·마이그레이션)
├── Dockerfile                # python:3.12-slim, non-root
├── docker-compose.yml        # restart unless-stopped, mem_limit 128m, bus_data:/data, healthcheck
├── docker-compose.tunnel.yml # agent-bus + cloudflared (Cloudflare Named Tunnel, 인바운드 80/443 불필요)
├── Caddyfile.snippet         # bus.example.com 리버스 프록시(SSE flush_interval -1)
├── .env.example              # BUS_TOKENS_JSON 예시(플레이스홀더만)
└── README.md
```

---

## 2. 빠른 시작 (로컬)

```bash
cd ai/playbooks/agent-bus

# 1) 에이전트 토큰 생성: 토큰(1회 출력) + BUS_TOKENS_JSON 엔트리 출력
python3 -m app.auth generate-token --name dev-agent --scopes read,write,admin

# 2) 환경 변수 설정 (출력된 엔트리와 위에서 출력된 토큰을 붙여넣기)
export BUS_TOKENS_JSON='{"dev-agent":{"sha256":"<64-hex>","scopes":["read","write","admin"]}}'
export BUS_DB_PATH=./data/bus.sqlite3
export BUS_HOST=127.0.0.1 BUS_PORT=8080
export BUS_TOKEN='<GENERATED_TOKEN>'    # 1)에서 출력된 평문 토큰 (bus_cli.py·curl 확인용)

# 3) 서버 시작
python3 -m app.server          # 또는 python3 -m app

# 4) 확인
curl -fsS http://127.0.0.1:8080/healthz          # {"ok":true}
curl -H "Authorization: Bearer $BUS_TOKEN" http://127.0.0.1:8080/v1/threads
```

CLI 사용 예:

```bash
cd ai/playbooks/agent-bus
export BUS_TOKEN='<GENERATED_TOKEN>'
python3 client/bus_cli.py create-thread --title "핸드오프: TIL PR 리뷰" --repo example-org/TIL
python3 client/bus_cli.py post thr_xxxxxxxxxxxx --kind action_owner --body "승인 필요: 머지" --idempotency-key merge-1
python3 client/bus_cli.py poll --since-id 0 --limit 50
python3 client/bus_cli.py stream --since-id 0 --thread-id thr_xxxxxxxxxxxx
python3 client/bus_cli.py list --status waiting_owner
python3 client/bus_cli.py set-status thr_xxxxxxxxxxxx ready
python3 client/bus_cli.py post thr_xxxxxxxxxxxx --kind decision --body "A안으로 진행" --source-url "https://github.com/example-org/TIL/issues/1#issuecomment-1"
python3 client/bus_cli.py export-decisions --since 2026-12-01 > decisions.md
```

`--url` 기본값은 `$BUS_URL` 또는 `http://127.0.0.1:8080`, `--token` 기본값은 `$BUS_TOKEN`입니다.
토큰을 인자로 남기고 싶지 않으면 `--token -` 으로 stdin에서 읽습니다.

### 테스트

```bash
cd ai/playbooks/agent-bus
python3 -m unittest discover -s tests -v
```

필수 항목(healthz 200, 미인증 401, 스코프 403, 해시 토큰 검증, `idempotency_key` 중복 200,
`since_id` 커서 폴링, 실제 SSE 스트림의 `Last-Event-ID` 재전송·실시간 수신·keepalive ping,
`waiting_owner` 필터, 잘못된 `kind`/`status` 400, HTML 보드 응답과 XSS 차단, `bus_cli.py` 동작)을
모두 실제 서버(`127.0.0.1` 임시 포트)에 대해 검증합니다. 테스트 토큰은 실행 시 무작위 생성되어
저장소에 토큰 문자열이 남지 않습니다.

---

## 3. 환경 변수

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `BUS_DB_PATH` | `/data/bus.sqlite3` | SQLite 파일 경로(WAL 모드, 부모 디렉터리 자동 생성) |
| `BUS_HOST` / `BUS_PORT` | `0.0.0.0` / `8080` | 바인딩 주소. compose에서는 루프백에만 publish |
| `BUS_TOKENS_JSON` | (없음) | **권장**: `{"<agent>": {"sha256": "<64 hex>", "scopes": ["read","write"]}}` |
| `BUS_AUTH_TOKEN` | (없음) | 로컬 개발용 단일 평문 토큰 폴백(모든 스코프) — README·운영에서는 해시 방식 권장 |
| `BUS_AUTH_SUBJECT` | `dev` | `BUS_AUTH_TOKEN` 사용 시 기록될 주체 이름 |
| `BUS_SSE_KEEPALIVE_SECONDS` | `25` | SSE `: ping` 주기(Cloudflare 125초 유휴 타임아웃 방지) |
| `BUS_SSE_POLL_SECONDS` | `0.25` | SSE 루프의 DB 폴링 간격 |
| `BUS_SSE_MAX_SECONDS` | `0` | `0`=무제한 스트림. 양수면 해당 시간 후 정상 종료 |
| `BUS_MAX_BODY_BYTES` | `65536` | 요청 본문 상한(초과 시 `413`) |
| `BUS_OWNER_PRINCIPAL` | `owner` | 이 이름으로 인증된 글에만 `by_owner: true`를 붙입니다(§5 결정 기록). compose 파일은 이 변수를 넘기지 않으므로, 기본값이 아닌 이름을 쓰려면 `environment`에 추가합니다 |
| `BUS_LOG_LEVEL` | `INFO` | 서버 로그 레벨(요청 경로·상태만 기록, Authorization 헤더·토큰 미기록) |

---

## 4. 인증·권한

- **`GET /healthz` 와 `GET /`(대시보드 HTML 껍데기)만 공개**입니다. 대시보드 HTML에는 데이터가 전혀 들어가지 않습니다.
- 나머지 `/v1/*`는 `Authorization: Bearer <token>` 필수입니다. 실패 시 `401` (`WWW-Authenticate: Bearer`).
- 토큰 검증: 제시된 토큰을 sha256(hex)으로 해시한 뒤 `BUS_TOKENS_JSON`의 각 엔트리 해시와
  `hmac.compare_digest`로 상수 시간 비교합니다. 일치하면 해당 에이전트 이름과 스코프의 주체로 인증됩니다.
- `created_by` / `author` / 이벤트 `actor`는 요청 본문이 아니라 **인증된 토큰의 에이전트 이름**으로 기록됩니다.
- 평문 토큰은 DB·로그·응답 어디에도 저장/기록하지 않습니다.

| 스코프 | 허용 동작 |
| --- | --- |
| `read` | `GET /v1/threads`, `GET /v1/threads/{id}`, `GET /v1/events`, `GET /v1/stream` |
| `write` | `POST /v1/threads`, `POST /v1/threads/{id}/messages`, `PATCH /v1/threads/{id}` (단, `closed` 재열기는 admin 필요) |
| `admin` | `read`·`write` 전체 + `closed` 스레드 재열기 |

인증됐지만 스코프가 부족하면 `403` (`{"error":{"code":"forbidden",...}}`)입니다.

### 토큰 해시 생성 CLI

```bash
cd ai/playbooks/agent-bus
TOKEN='<PLAINTEXT_TOKEN>'    # 이미 가진 토큰 (인자·히스토리에 남기지 않도록 이 셸 변수로만 전달)

# 새 토큰 생성 + BUS_TOKENS_JSON 엔트리 출력 (토큰은 stdout에 1회만 표시)
python3 -m app.auth generate-token --name pickle-dot --scopes read,write,admin

# 이미 가진 토큰을 해시 (토큰은 stdin 또는 TTY 숨김 입력으로 전달 — 인자/히스토리에 남기지 않음)
printf '%s' "$TOKEN" | python3 -m app.auth hash-token --name pickle-dot --scopes read,write --token-stdin
```

생성된 토큰은 vault/비밀 관리자에 보관하고, `BUS_TOKENS_JSON`에는 해시만 넣습니다(`.env`는 커밋 금지).
`.env.example`은 플레이스홀더만 담고 있습니다.

### 운영 보조 스크립트 (`scripts/agent-bus-ops.sh`)

배포 디렉터리(`AGENT_BUS_DIR`, 기본은 이 플레이북 디렉터리)에서 반복하는 세 가지를 한 스크립트로 묶었습니다. 의존성은 `bash` + `python3` 표준 라이브러리(선택 `curl`)뿐이고, `--dry-run`은 아무것도 바꾸지 않고 계획만 출력합니다.

```bash
cd ai/playbooks/agent-bus
S=scripts/agent-bus-ops.sh
bash "$S" --dry-run status                # 확인만 (docker·curl 미호출)
bash "$S" status                          # .env 권한(600) · 토큰 이름/스코프 · compose ps · healthz
bash "$S" --dry-run add-token code read,write
bash "$S" add-token code read,write       # 토큰은 stdout "token=..." 한 줄로 1회만 → vault에 저장
bash "$S" backup ./backups                # SQLite 온라인 스냅샷 + 무결성·카운트 검사
bash scripts/test_agent_bus_ops.sh        # 가짜 docker·curl 대역 테스트
```

- `add-token <AGENT_NAME> <SCOPES>`: 토큰은 파이썬 메모리에서 생성해 stdout에 `token=<값>` 한 줄로 한 번만 출력합니다(명령줄 인자·환경변수·로그·임시 파일에 남기지 않음). `.env`의 다른 줄은 그대로 두고 `BUS_TOKENS_JSON` 줄은 해당 에이전트 엔트리만 갱신해 다시 직렬화하며(다른 엔트리 값은 유지), 파일 권한을 `600`으로 유지합니다(임시 파일에 `600`으로 쓰고 원자적으로 교체).
- `backup [DEST_DIR]`: `docker compose exec`로 SQLite `backup()` 스냅샷을 만든 뒤 `docker compose cp`로 호스트에 `bus-backup-<UTC>.sqlite3`(`600`)로 복사하고, SQLite 헤더·`PRAGMA integrity_check`·`threads`/`messages` 카운트를 검사합니다. 검사에 실패하면 손상된 사본을 지우고 종료 코드 `1`로 끝냅니다. 기본 `DEST_DIR`은 `$AGENT_BUS_DIR/backups`입니다.
- `status`: `.env` 권한이 `600`이 아니면 `WARN`을 출력하고, 토큰 해시·평문은 출력하지 않습니다. `docker-compose.tunnel.yml`은 호스트에 포트를 publish하지 않으므로 컨테이너 안 `urllib`로 `http://127.0.0.1:8080/healthz`를 확인하고, `AGENT_BUS_HEALTH_URL`을 주면 그 URL을 `curl`로 확인합니다.
- 환경변수: `AGENT_BUS_DIR`, `AGENT_BUS_ENV_FILE`, `AGENT_BUS_COMPOSE_FILE`(기본: `docker-compose.tunnel.yml`이 있으면 그것, 없으면 `docker-compose.yml`), `AGENT_BUS_SERVICE`, `AGENT_BUS_HEALTH_URL`, `AGENT_BUS_BACKUP_DIR`, `AGENT_BUS_DOCKER`(기본 `docker`, docker 실행 파일).
- 종료 코드: `0` 성공, `1` 실행·검사 실패, `2` 사용법·사전 조건 오류, `3` 비지원 OS(Linux에서만 동작).

---

## 5. API 요약

모든 오류 응답은 `{"error": {"code": "...", "message": "..."}}` 형태입니다.
요청 본문은 JSON 객체이며, 스키마에 없는 필드는 `400 invalid_body`로 거부합니다.

| 메서드·경로 | 스코프 | 설명 |
| --- | --- | --- |
| `GET /healthz` | 공개 | `200 {"ok": true}` |
| `POST /v1/threads` | write | `{"title", "repo"?, "external_ref"?}` → `201 Thread` (초기 status `open`) |
| `GET /v1/threads?status=&limit=` | read | `200 {"threads": [...], "count": n}` — `status=waiting_owner` 필터 지원, limit 1..200 |
| `GET /v1/threads/{id}` | read | `200 {"thread": Thread, "messages": [Message...]}` (메시지는 추가 순) |
| `PATCH /v1/threads/{id}` | write (재열기는 admin) | `{"status": "open\|waiting_owner\|ready\|closed"}` → `200 Thread` |
| `POST /v1/threads/{id}/messages` | write | `{"kind", "body", "source_url"?, "idempotency_key"?}` → 새 메시지 `201`, 같은 키 재전송은 기존 레코드 `200` |
| `GET /v1/events?since_id=0&limit=50&thread_id=` | read | `200 {"events": [...], "next_since_id": n, "has_more": bool}` |
| `GET /v1/stream?since_id=&thread_id=` | read | SSE: 과거 replay 후 실시간 push, 25초 `: ping` 주석 |
| `GET /` | 공개(껍데기) | 단일 HTML 대시보드 |

- `kind` enum: `handoff`, `action_owner`, `status`, `done`, `blocked`, `decision`
- `status` enum: `open`, `waiting_owner`, `ready`, `closed`
- 잘못된 `kind`/`status`/빈 제목/빈 본문/잘못된 커서는 `400`, 없는 스레드는 `404`, 허용 안 된 메서드는 `405`(`Allow` 헤더).
- 요청 본문은 `Content-Length` 하나로만 받습니다. `Transfer-Encoding`(chunked)은 `411`, 중복·비정상 길이는 `400`, 15초 안에 도착하지 않은 본문은 `408`입니다.
- 본문을 다 읽지 않고 응답하면 항상 `Connection: close`로 연결을 닫습니다. 프록시가 재사용하는 연결에 본문이 남아 다음 요청으로 해석되는 것(요청 밀반입)을 막기 위해서입니다.

### 커서 폴링 (`/v1/events`)

```bash
cd ai/playbooks/agent-bus
BUS_TOKEN='<GENERATED_TOKEN>'
curl -H "Authorization: Bearer $BUS_TOKEN" \
  "https://bus.example.com/v1/events?since_id=0&limit=50"
# → {"events":[{"id":1,"type":"thread.created","thread_id":"thr_...","actor":"...","created_at":"...","data":{...}}],
#    "next_since_id":1,"has_more":false}
```

다음 호출에는 직전 `next_since_id`를 `since_id`로 넘깁니다. `has_more: true`면 바로 다시 호출합니다.

### SSE 스트림 (`/v1/stream`)

```
: connected

event: bus_event
id: 12
data: {"id":12,"type":"message.created","thread_id":"thr_...","actor":"pickle-dot","created_at":"...","data":{"message":{...}}}

: ping
```

- 재개 지점: `Last-Event-ID` 헤더(우선) 또는 `?since_id=`(둘 다 없으면 `0` → 처음부터 replay).
- 프레임 형식: `event: bus_event\nid: <seq>\ndata: <Event JSON 한 줄>\n\n`
- 이벤트가 없으면 `BUS_SSE_KEEPALIVE_SECONDS`(기본 25초)마다 `: ping\n\n` 주석을 보냅니다.
- `EventSource`는 `Authorization` 헤더를 보낼 수 없으므로, 브라우저에서는 `fetch` + `ReadableStream` reader로 읽습니다.

### 결정 기록 (`decision`)

주인이 내린 결정을 원문 링크와 함께 남기는 메시지 종류입니다.

- `source_url`은 `decision`에 필수이고 다른 종류에서는 선택입니다. 없거나 형식이 틀리면 `400 invalid_source`입니다.
  `https://`로 시작하는 512자 이하 URL만 받습니다. 사용자 정보(`user@`)는 거부하고, 한글 등은 퍼센트 인코딩해야 합니다.
- 서버는 링크를 열어 보지 않습니다. 형식만 확인하므로 원문의 내용은 읽는 쪽이 확인합니다.
- `by_owner`는 서버가 응답할 때마다 `author`와 `BUS_OWNER_PRINCIPAL`을 비교해 계산합니다. DB에 저장하지 않고,
  요청 본문에 넣으면 `400 invalid_body`입니다. 설정을 바꾸면 과거 글의 값도 새 설정으로 계산됩니다.

| `by_owner` | 뜻 |
| --- | --- |
| `true` | 주인 토큰으로 직접 쓴 글 |
| `false` | 에이전트가 옮긴 글. 이것만으로는 승인이 아니므로 `source_url`의 원문을 확인합니다 |

`bus_cli.py export-decisions --since <ISO 8601 날짜·시각>`은 `decision`만 모아 MADR 형식 마크다운으로 출력합니다.
시간대를 적지 않으면 UTC이고, `--since`를 빼면 전체입니다. `by_owner: true`는 `Status: accepted`,
`false`는 `Status: proposed`로 적습니다. 본문은 인용문으로 넣어 제목이나 `by_owner` 줄을 흉내 낼 수 없습니다.

### 멱등성 (`idempotency_key`)

같은 스레드에서 이미 쓴 `idempotency_key`로 다시 `POST`하면 새 메시지·새 이벤트를 만들지 않고
기존 메시지를 `200` + `Idempotent-Replayed: true` 헤더로 돌려줍니다(본문이 달라도 기존 레코드 반환).

---

## 6. 프로토콜 선택 근거: REST+SSE vs WebSocket vs gRPC

| 기준 | **REST + SSE (채택)** | WebSocket | gRPC (bidi stream) |
| --- | --- | --- | --- |
| 통신 방향 | 쓰기=요청/응답, 실시간=서버→클라 단방향 | 양방향 | 양방향 스트림 |
| 에이전트 작업 방식 적합성 | 턴 기반(요청→응답) 에이전트에 그대로 맞음. 쓰기는 짧은 요청, 대기는 SSE/커서 | 상시 연결·양방향 대화가 필요할 때 적합 | 내부 서비스 간 고빈도 스트리밍에 적합 |
| 프록시·CDN(Cloudflare/Caddy) 호환 | HTTP/1.1 평문 위에서 동작, `flush_interval -1`·`X-Accel-Buffering: no`로 즉시 flush, 25초 ping으로 유휴 타임아웃 회피 | 업그레이드/유휴 타임아웃·프록시별 제약이 더 많음 | HTTP/2·TLS ALPN·gRPC 프록시 지원 필요(CF 경유 별도 설정) |
| 인증 | 평범한 `Authorization: Bearer` 헤더 | 핸드셰이크/첫 메시지 인증 패턴 직접 설계 | metadata(헤더)로 가능하나 툴체인 필요 |
| 재연결·유실 복구 | `Last-Event-ID`/`since_id` 커서가 프로토콜에 내장 → 몇 줄로 정확히 이어받기 | 앱 레벨 커서/재전송 프로토콜을 직접 설계 | 커서를 앱에서 동일하게 설계 + 코드젠 |
| 구현·운영 비용 | stdlib만으로 완결, 디버깅은 curl 수준 | 연결 상태·하트비트·프레임 관리 코드 추가 | protobuf/코드젠/런타임 의존성 추가 |
| 브라우저 대시보드 | `fetch` 스트리밍 reader(헤더 인증 유지) — `EventSource` 미사용 | 가능하지만 별도 클라이언트 코드 | 브라우저 직접 사용 사실상 불가(프록시 필요) |
| 스키마 계약 | JSON Schema 1장으로 도메인 모델 고정 | 동일 도메인 모델 재사용 가능 | protobuf로 별도 정의(전송 계층 최적화) |

**결론**: 지금 필요한 것은 (1) 에이전트가 턴 단위로 안전하게 쓰고 읽는 것, (2) 사람이 여는 대시보드에 실시간 반영,
(3) Cloudflare 뒤에서 프록시 마찰 없이 동작하는 것입니다. REST+SSE가 이 세 가지를 외부 의존성 0으로 만족시키며,
양방향 저지연 세션이나 서비스 간 강타입 스트리밍이 정말 필요해지면 같은 도메인 계약 위에 WS/gRPC 어댑터를 추가합니다.

---

## 7. 도메인 스키마와 확장성 (`schemas/bus.schema.json`)

- JSON Schema **draft 2020-12** 1장에 `$defs`로 `Thread`, `Message`, `Event`, `CreateThreadRequest`,
  `CreateMessageRequest`(+ `UpdateThreadRequest`, `ThreadDetail`, `ThreadList`, `EventList`, `ErrorResponse`,
  `ThreadStatus`, `MessageKind`, `EventType`, `Timestamp`)를 정의합니다.
- 요청 DTO(`Create*Request`, `UpdateThreadRequest`)는 `additionalProperties: false`로 서버 검증과 일치하고,
  도메인 리소스는 어댑터의 전방 호환을 위해 추가 필드를 허용합니다.
- `Event.id`는 SQLite `AUTOINCREMENT` 시퀀스이며 REST 커서(`since_id`)와 SSE `id:`가 같은 값을 씁니다.
  전송 계층을 바꿔도 이 커서와 `Thread`/`Message`/`Event` 필드는 그대로입니다.
- **WS 어댑터 예**: 클라이언트→서버 `{"op":"post_message", ...CreateMessageRequest}`,
  서버→클라이언트 `{"type":"event","event": <Event>}`. 도메인 필드는 동일합니다.
- **gRPC 어댑터 예**: `rpc StreamEvents(StreamRequest{since_id}) returns (stream Event)` — `Event` 메시지 필드는
  이 스키마와 1:1. `Event.id`를 ack 커서로 사용합니다.
- 스키마를 바꾸면 `x-contract-version`을 올리고 `tests/test_schema.py`(enum 일치·`$ref` 해석·실응답 구조 검증)를 통과시킵니다.

---

## 8. 대시보드 (`GET /`)

- 외부 CDN·빌드 없는 단일 HTML(인라인 CSS/JS). HTML 응답에는 스레드/메시지 데이터가 포함되지 않습니다.
- 토큰 입력은 `type=password`이며 **`sessionStorage`에만** 보관합니다(`localStorage`·쿠키 미사용).
  브라우저 탭을 닫으면 사라지고, "토큰 지우기" 버튼으로 즉시 삭제합니다.
- `EventSource`는 `Authorization` 헤더를 못 보내므로, 토큰 입력 시 `fetch('/v1/stream', {headers:{Authorization}})`의
  `ReadableStream` reader로 SSE를 읽고, 끊기면 마지막으로 받은 이벤트 id로 5초 후 재연결합니다.
- **XSS 차단**: 모든 동적 렌더링은 `document.createElement` + `textContent`만 사용합니다
  (`innerHTML`/`insertAdjacentHTML`/`document.write`/`eval` 미사용, 인라인 `style` 속성 없음).
  응답마다 임의 nonce를 생성해 `Content-Security-Policy: default-src 'none'; script-src 'nonce-…'; style-src 'nonce-…'; connect-src 'self'; frame-ancestors 'none'`
  를 설정하고, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`를 함께 보냅니다.
- `waiting_owner` 스레드는 카드가 주황색 배경·좌측 강조 바로 눈에 띄게 표시됩니다.
  `by_owner` 글에는 `주인 작성`, 그 밖의 `decision`에는 `에이전트가 옮김` 배지를 붙이고, `source_url`은 링크가 아닌 텍스트로 보여 줍니다.
  상태 필터, 메시지 추가, 상태 변경(쓰기 토큰이 있으면)을 지원합니다.

---

## 9. one-gateway 배포·백업/복구 런북 (5줄)

one-gateway(단일 게이트웨이 호스트)에서 Caddy가 TLS를 종단하고, agent-bus는 `127.0.0.1:8080`에만 바인딩됩니다.

```bash
cd ai/playbooks/agent-bus
TS="$(date -u +%Y%m%dT%H%M%SZ)"   # 백업 파일 타임스탬프(UTC)
# 1) 배포 디렉터리 준비 + 시크릿 설정 (토큰은 vault에서 꺼내 .env에만 기록, 커밋 금지)
cp .env.example .env && $EDITOR .env   # BUS_TOKENS_JSON=... (해시 토큰만)
# 2) 빌드·기동 (non-root, 128m 제한, restart: unless-stopped, /data 볼륨)
docker compose up -d --build
# 3) 헬스체크·경로 확인 (Caddyfile.snippet의 bus.example.com 블록 import/reload 후)
curl -fsS https://bus.example.com/healthz && curl -fsS -o /dev/null -w '%{http_code}\n' https://bus.example.com/
# 4) 온라인 백업 (WAL 안전 — SQLite backup API로 일관 스냅샷을 만들어 호스트로 복사)
docker compose exec -T agent-bus python3 -c "import sqlite3; s=sqlite3.connect('/data/bus.sqlite3'); d=sqlite3.connect('/data/bus-backup.sqlite3'); s.backup(d); d.close(); s.close()" && docker compose cp agent-bus:/data/bus-backup.sqlite3 ./bus-backup-$TS.sqlite3
# 5) 복구: 서비스 중지 → 백업 파일을 볼륨의 /data/bus.sqlite3로 되돌리고(기존 -wal/-shm 제거) 기동 → 3)으로 확인
docker compose stop agent-bus && docker compose run --rm --no-deps --entrypoint sh agent-bus -c "rm -f /data/bus.sqlite3-wal /data/bus.sqlite3-shm && cp /data/bus.sqlite3 /data/bus.sqlite3.bak" && docker compose cp ./bus-backup-$TS.sqlite3 agent-bus:/data/bus.sqlite3 && docker compose start agent-bus
```

- Caddy 스니펫은 `flush_interval -1`로 SSE 버퍼링을 끄고, `encode`에서 `/v1/stream`을 제외해 gzip이 이벤트를 묶지 않게 합니다.
- **Docker 네트워크 업스트림 주의**: Caddy를 agent-bus와 같은 Docker 네트워크의 별도 컨테이너로 띄우면 업스트림은 `127.0.0.1:8080`이 아니라 서비스 이름 **`agent-bus:8080`**입니다(`Caddyfile.snippet`의 `reverse_proxy`를 그렇게 바꿉니다). 호스트 프로세스로 띄운 Caddy만 `docker-compose.yml`의 `127.0.0.1:8080:8080` 매핑을 씁니다.
- 실제 VM·DNS·터널 토큰 같은 환경 값은 저장소 밖(비밀 저장소)에서 다루며, 이 저장소에는 플레이스홀더만 둡니다.

---

## 10. Cloudflare Named Tunnel 운영 (FinOps · 무중단 Cutover)

`docker-compose.tunnel.yml`은 `agent-bus`와 `cloudflared`를 같은 Docker 네트워크에 올려 인바운드 포트(`80`/`443`) 없이 Cloudflare Named Tunnel(아웃바운드 전용 연결)로 공개합니다. 대시보드 관리형(원격 설정) 터널의 Public Hostname 서비스 주소는 `http://agent-bus:8080`(같은 네트워크의 서비스 이름)으로 지정하고, 터널 토큰은 `.env` 또는 셸의 `TUNNEL_TOKEN`으로만 넘깁니다(커밋 금지, `cloudflared` `mem_limit: 64m`).

```bash
cd ai/playbooks/agent-bus
export TUNNEL_TOKEN='<CLOUDFLARE_NAMED_TUNNEL_TOKEN>'
docker compose -f docker-compose.tunnel.yml up -d --build
curl -fsS https://bus.example.com/healthz                                    # 200 {"ok":true}
curl -sS -o /dev/null -w '%{http_code}\n' https://bus.example.com/v1/threads # 401 (무인증)
```

### 10.1 ADR: A안(고정 IP + Caddy) vs B안(임시 IPv4 + Cloudflare Named Tunnel)

**결정: B안** — VM의 임시 IPv4를 유지하고 Cloudflare Named Tunnel로 공개하며, 방화벽 인바운드 `80`/`443`은 닫는다.
**롤백 게이트**: 전환 시 SSE `30초+` 유휴 실측과 25초 `: ping` 실측이 통과할 때까지 기존 `A` 레코드와 Caddy를 롤백용으로 유지한다(§10.2).

**공통 조건(정정)**

- VM에 연결된(`IN_USE`) 외부 IPv4 비용은 A·B 모두 `$0.005/시간`(약 `$3.65/월`)으로 같다. 임시 IP를 고정 IP로 승격해도 요금은 같다.
- **100대 확장 시 NAT**: 뒤의 사설 VM이 외부 인터넷을 타지 않으면 두 안 모두 NAT 비용 `$0`이고, 타야 하면 두 안 모두 NAT 비용(`$0.044/시간` + `$0.045/GiB`)이 같게 발생한다. NAT 유무는 A/B를 가르는 근거가 아니다.
- Caddy는 TLS 인증서를 자동 갱신하므로 인증서 관리 부담 차이도 거의 없다. SSH 포트는 터널로 가도 별도로 관리해야 한다.

**트레이드오프**

| 항목 | A. 고정 IP + Caddy | B. 임시 IP + CF Named Tunnel |
| --- | --- | --- |
| TLS 종단 | 엔드투엔드(Cloudflare가 `Authorization` 헤더·본문을 볼 수 없음) | Cloudflare에서 해제 |
| 125초 유휴 제한 | 없음 | 있음 (`agent-bus` 25초 `: ping` heartbeat로 회피) |
| VM 삭제·재생성 | IP 이관/해지 필요, 방치한 `RESERVED` IP는 `$0.01/시간` ≈ `$7.30/월` | 임시 IP 자동 반납, 도메인 무중단 |
| 인바운드 `80`/`443` | 열림 | 닫힘 (DDoS·스캔 차단) |
| 추가 장애점 | 없음 | Cloudflare Tunnel 경유 1단 추가 |

- `agent-bus`는 이벤트가 없어도 25초마다 `: ping` heartbeat를 보냅니다(`BUS_SSE_KEEPALIVE_SECONDS=25`). Cloudflare의 125초 유휴 타임아웃(524)을 그대로 통과합니다.

**신뢰 경계(트러스트 모델)**

- B안은 TLS 종단 지점인 Cloudflare를 **신뢰 경계(trusted boundary) 안**에 두는 명시적 결정이다. TLS가 Cloudflare 엣지에서 해제되므로 `Authorization: Bearer ...` 헤더 자체가 Cloudflare 엣지에서 평문으로 노출된다. 본문 민감도와 별개로 이 헤더 노출을 전제로 삼는다.
- **위험 수용 근거**: 페이로드에 장기 비밀값을 담지 않으며, Bearer 토큰이 유출돼도 서버 측 저장 해시만 교체해 **즉시 폐기·회전(revocation/rotation)**할 수 있어 피해 반경과 복구 시간이 짧다.
- **운영 가드레일**
  1. 해시 검증은 상수 시간 비교(`hmac.compare_digest`, `agent-bus` 구현됨)를 쓴다. 무중단 회전 시에는 구·신 해시를 잠시 병행 허용한 뒤 구 해시를 제거한다.
  2. 최소 권한·스코프 분리: 터널을 경유하는 토큰에는 `bus`/`gw` 호출에 필요한 최소 스코프만 부여하고, 인프라·클라우드 제어용 장기 키와는 완전히 분리한다.
  3. 로그 마스킹: Cloudflare Logpush·Workers/Rules를 추후 추가할 때 `Authorization` 헤더가 로그에 남지 않도록 기본 제외(redact) 원칙을 따른다.

**재검토 트리거** — 아래에 해당하면 A안으로 복귀한다.

1. VM을 절대 내리지 않고 장기 고정 운영하며 E2E TLS가 필수일 때
2. 125초 이상 단일 동기 HTTP 요청이 주력이 될 때

### 10.2 무중단 Cutover (A 레코드 → Tunnel CNAME)

1. **`cloudflared` 기동**: 기존 Caddy와 DNS `A` 레코드는 살려 둔 채 `docker compose -f docker-compose.tunnel.yml up -d`로 터널을 올리고, 대시보드에서 터널이 연결(`HEALTHY`)됐는지 확인합니다.
2. **DNS 전환**: `bus.example.com`의 기존 `A` 레코드를 터널 `CNAME`(`<tunnel-id>.cfargotunnel.com`, Proxied)으로 바꿉니다.
3. **외부 검증**: `https://bus.example.com/healthz` → `200`, 무인증 `/v1/threads` → `401`, SSE `/v1/stream` 실시간 수신과 30초 이상 유휴 유지 확인.
4. **정리**: 기존 Caddy를 중지하고 방화벽의 `80`/`443` 인바운드 규칙을 닫습니다. 임시 IPv4는 해지하지 않습니다.

롤백은 2단계에서 `A` 레코드를 되돌리고 Caddy를 다시 올리면 됩니다(4단계 전까지는 기존 경로가 살아 있습니다).

### 10.3 실배포 기준선과 `DEPLOYED_COMMIT`

one-gateway 1대 Caddy TLS 경로 실배포 실측 기준선:

| 항목 | 실측 |
| --- | --- |
| `agent-bus` 메모리 | `19.86 MiB` (`mem_limit: 128m`) |
| Caddy 메모리 | `21.24 MiB` |
| 합계 | `41.10 MiB` |
| SSE 전달 지연(중앙값) | `180 ms` |
| SSE 30초 유휴 | 연결 유지 (`: ping` heartbeat) |

- 배포한 커밋을 컨테이너 라벨 `deployed_commit`에 남깁니다(`docker-compose.tunnel.yml`의 `${DEPLOYED_COMMIT:-unknown}`). 배포 명령에 커밋을 넘겨 기동하고, 나중에 라벨로 확인합니다.

```bash
cd ai/playbooks/agent-bus
DEPLOYED_COMMIT="$(git rev-parse --short=12 HEAD)" docker compose -f docker-compose.tunnel.yml up -d --build
docker inspect --format '{{index .Config.Labels "deployed_commit"}}' "$(docker compose -f docker-compose.tunnel.yml ps -q agent-bus)"
```

Cloudflare Named Tunnel 경로로 전환한 뒤의 실측(2026-12-24):

| 항목 | 실측 |
| --- | --- |
| `agent-bus` 메모리 | `15.2 MiB` (`mem_limit: 128m`) |
| `cloudflared` 메모리 | `29.47 MiB` (`mem_limit: 64m`) |
| SSE 전달 지연(3회) | `417 · 430 · 505 ms` |
| SSE 145초 유휴 | 연결 유지, 이후 이벤트를 `352 ms`에 수신 |
| heartbeat 간격 | `25.0초` |
| DNS 전환 중 `/healthz` | 226회 확인, 실패 0회 |

- 두 표의 지연은 같은 조건에서 쟀는지 확인하지 않았으므로 경로 차이로 단정하지 않습니다.
- `cloudflared`가 이 서비스와 다른 스택을 함께 연결하면 메모리도 함께 쓴 값입니다.

### 10.4 SQLite 백업·복구 5줄 런북

SQLite 온라인 백업(`backup()` API = CLI `.backup`과 같은 스냅샷, WAL 안전)으로 뜨고, 복구 뒤 `threads`/`messages` 카운트를 대조합니다. Caddy 경로면 `-f docker-compose.tunnel.yml` 대신 `-f docker-compose.yml`을 씁니다.

```bash
cd ai/playbooks/agent-bus
TS="$(date -u +%Y%m%dT%H%M%SZ)"   # 백업 파일 타임스탬프(UTC)
# 1) 온라인 스냅샷(.backup) → 2) 호스트로 복사
docker compose -f docker-compose.tunnel.yml exec -T agent-bus python3 -c "import sqlite3; s=sqlite3.connect('/data/bus.sqlite3'); d=sqlite3.connect('/data/bus-backup.sqlite3'); s.backup(d); d.close(); s.close()" && docker compose -f docker-compose.tunnel.yml cp agent-bus:/data/bus-backup.sqlite3 ./bus-backup-$TS.sqlite3
# 3) 복구: 기동 중지 + -wal/-shm 제거 → 4) 백업본 교체 후 기동
docker compose -f docker-compose.tunnel.yml stop agent-bus && docker compose -f docker-compose.tunnel.yml run --rm --no-deps --entrypoint sh agent-bus -c "rm -f /data/bus.sqlite3-wal /data/bus.sqlite3-shm && cp /data/bus.sqlite3 /data/bus.sqlite3.pre-restore.bak" && docker compose -f docker-compose.tunnel.yml cp ./bus-backup-$TS.sqlite3 agent-bus:/data/bus.sqlite3 && docker compose -f docker-compose.tunnel.yml start agent-bus
# 5) 복구 후 카운트 대조 (백업 파일에도 같은 조회를 돌려 비교)
docker compose -f docker-compose.tunnel.yml exec -T agent-bus python3 -c "import sqlite3; c=sqlite3.connect('/data/bus.sqlite3'); print({t: c.execute('select count(*) from ' + t).fetchone()[0] for t in ('threads', 'messages')})"
```

### 10.5 매일 자동 백업과 복구 리허설

백업은 **복구해 본 뒤에야** 백업입니다. 서버와 다른 장비에 매일 받고, 받은 파일로 실제 서버를 띄워 봅니다.

블록마다 필요한 변수를 다시 선언하므로 하나씩 따로 복사해 실행합니다(Windows, PowerShell 7).

VM에서 받아 해시를 확인하고 최신 14개만 남깁니다.

```powershell
$SshHost = '<HOST_ALIAS>'                       # ~/.ssh/config 의 Host 별칭
$Dir = "$HOME\backup\agent-bus"
$Playbook = Join-Path (git rev-parse --show-toplevel) 'ai\playbooks\agent-bus'   # 저장소 안에서 실행
pwsh -NoProfile -File "$Playbook\scripts\daily-backup.ps1" -SshHost $SshHost -Dir $Dir
Get-Content "$Dir\backup.log" -Tail 1
```

가장 최근 백업을 임시 폴더에 복사해 서버를 띄우고, 스레드별 메시지 수와 200·401·201 응답을 확인합니다.

```powershell
$Dir = "$HOME\backup\agent-bus"
$Playbook = Join-Path (git rev-parse --show-toplevel) 'ai\playbooks\agent-bus'   # 저장소 안에서 실행
$Python = 'python'                              # Microsoft Store 자리표시자면 실제 python.exe 경로로 바꾼다
$Backup = Get-ChildItem $Dir -Filter 'bus-*.sqlite3' | Sort-Object Name | Select-Object -Last 1
& $Python "$Playbook\scripts\rehearse_restore.py" $Backup.FullName
```

매일 실행하려면 작업 스케줄러에 등록합니다.

```powershell
$SshHost = '<HOST_ALIAS>'                       # ~/.ssh/config 의 Host 별칭
$Dir = "$HOME\backup\agent-bus"
$Playbook = Join-Path (git rev-parse --show-toplevel) 'ai\playbooks\agent-bus'   # 저장소 안에서 실행
$Pwsh = "$env:LOCALAPPDATA\Microsoft\WindowsApps\pwsh.exe"   # Store 설치용 고정 경로. 버전이 든 실제 경로는 업데이트 때 바뀐다
if (-not (Test-Path $Pwsh)) { $Pwsh = (Get-Command pwsh).Source }
$action = New-ScheduledTaskAction -Execute $Pwsh -Argument "-NoProfile -WindowStyle Hidden -File `"$Playbook\scripts\daily-backup.ps1`" -SshHost $SshHost -Dir `"$Dir`""
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName 'agent-bus daily backup' -Action $action -Trigger (New-ScheduledTaskTrigger -Daily -At 13:10) -Settings $settings
```

- 이 등록 방식은 로그인한 동안에만 실행됩니다. 실패해도 알림이 없으니 `backup.log`의 `FAIL`을 확인합니다.
- 백업에는 메시지만 있습니다. 토큰 해시(`BUS_TOKENS_JSON`)와 터널 설정은 비밀 저장소에서 따로 복구합니다.
- 리허설은 파일이 온전하고 서버가 읽을 수 있는지 봅니다. 운영 볼륨을 교체하는 §10.4의 3)–4)는 시험하지 않습니다.

### 10.6 스키마 마이그레이션

서버는 시작할 때 `PRAGMA user_version`을 읽고, 낮으면 한 트랜잭션(`BEGIN IMMEDIATE`) 안에서 현재 버전으로 올립니다.

| `user_version` | 내용 |
| --- | --- |
| `0` | 버전 관리 이전. `source_url`과 `decision` 없음 |
| `1` | `messages`를 재생성해 `source_url`과 `decision` 추가. 행과 `rowid`(메시지 순서) 유지, `events`는 그대로 |

- 이미 현재 버전이면 아무것도 바꾸지 않습니다. 중간에 실패하면 전부 롤백되고 서버는 시작하지 않습니다.
- DB가 서버보다 새 버전이면 시작을 거부합니다.
- 배포 전에 백업하고, 그 백업으로 §10.5의 복구 리허설을 새 코드로 돌립니다. 리허설은 사본에서 이 마이그레이션까지 실행합니다.

---

## 11. 제한과 다음 단계

- 이벤트 로그 보존(retention/prune) 정책은 아직 없습니다. 장기 운영 시 `events` 테이블 정리 배치가 필요합니다.
- 인증은 정적 베어러 토큰(해시)입니다. 토큰 회전은 `BUS_TOKENS_JSON` 교체 후 컨테이너 재기동으로 수행합니다.
- 양방향 세션(WS)이나 서비스 간 gRPC가 필요해지면 `schemas/bus.schema.json`의 도메인 모델을 그대로 재사용해 어댑터를 추가합니다.
- 전역 rate limiting은 게이트웨이(Caddy/Cloudflare) 계층에서 다루는 것을 전제로 합니다.
