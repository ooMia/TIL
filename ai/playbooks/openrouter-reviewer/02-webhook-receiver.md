# 02. Webhook 수신기 아키텍처

[`reviewer.py`](reviewer.py)의 수신 파이프라인(`Reviewer.ingest`, `DebounceQueue`, `StateStore`, `make_handler`, `worker_loop`) 사양이다.

## 처리 순서

```text
POST /webhook (또는 /)
  │  헤더: X-GitHub-Event, X-GitHub-Delivery, X-Hub-Signature-256
  │  본문: 원시 바이트(JSON)
  ▼
[1] 서명 검증 ── 실패 ──▶ 401 {"status":"ignored","reason":"invalid_signature"}
  ▼
[2] 전달 ID 중복 확인(SQLite deliveries) ── 중복 ──▶ 200 {"status":"ignored","reason":"duplicate_delivery"}
  ▼
[3] 자기 루프 확인 ── 해당 ──▶ 200 {"status":"ignored","reason":"self_loop"}
  ▼
[4] 이벤트·action 필터 ── 제외 ──▶ 200 {"status":"ignored","reason":"unsupported_event"}
  ▼
[5] 디바운스 대기열(SQLite pending)에 upsert ──▶ 202 {"status":"queued","key":"repo#number:head_oid"}
  ▼
(워커 스레드, poll_seconds=0.5 기본)
만기된(due_at <= now) 키를 꺼내 → OpenRouter 호출 → format_comment → 게시 또는 dry-run 출력
```

- 1~4단계는 요청 처리 스레드에서 즉시 끝난다. 5단계의 모델 호출은 워커가 맡아 웹훅 응답을 기다리게 하지 않는다.
- GitHub은 웹훅 응답이 늦거나 실패하면 같은 전달을 다시 보낸다. 같은 `X-GitHub-Delivery`가 재전송되면 2단계에서 바로 200 ignored로 끝난다.

## 1) `X-Hub-Signature-256` HMAC-SHA256 검증

- GitHub은 요청 본문 전체를 Webhook Secret으로 HMAC-SHA256 계산한 `sha256=<hex>` 값을 `X-Hub-Signature-256` 헤더에 담아 보낸다.
- `verify_signature(secret, body, header)`는 **JSON 파싱 전의 원시 바이트**로 기대값을 계산하고 `hmac.compare_digest`로 상수시간 비교한다.
- 헤더가 없거나, 접두사가 `sha256=`이 아니거나, Non-ASCII 문자가 섞이거나, Secret이 비었으면 즉시 `False`다.
- 서버(`--serve`)는 `GITHUB_WEBHOOK_SECRET`이 없으면 시작하지 않는다(종료 코드 2). 비밀값을 빈 문자열로 둔 채 공개 URL을 여는 실수를 막기 위해서다.
- 본문은 최대 2 MiB(`MAX_BODY_BYTES`)까지만 받고 초과하면 413이다. `Content-Length`가 없거나 숫자가 아니면 411이다.
- 프록시가 본문을 변환하면 서명이 깨진다. `cloudflared`는 본문을 그대로 전달하지만, 중간에 리라이트 프록시를 두지 않는다.

## 2) `X-GitHub-Delivery` 중복 차단

- GitHub이 각 전달에 붙이는 고유 ID(`X-GitHub-Delivery`)를 SQLite `deliveries` 테이블에 저장한다.
- 같은 ID가 다시 오면 `store.seen_delivery()`가 True → 200 ignored(`duplicate_delivery`), 모델 호출·대기열 삽입 없음.
- 상태 파일은 `REVIEWER_STATE_DIR`(기본 `./state/state.sqlite3`, 컨테이너 `/data/state.sqlite3`)에 남아 프로세스를 재시작해도 유지된다(WAL 모드).
- 같은 이벤트라도 GitHub이 새 전달 ID로 재전송하면 중복 차단에 걸리지 않는다. 이 경우 같은 `(repo, number, head_oid)` 키면 디바운스 대기열에서 한 번 더 합쳐진다.

## 3) 30초 디바운스

요구사항: **`(repo, issue/pr number, head_oid)` 키 기준 30초 디바운스**, 연타 푸시·편집 시 마지막 이벤트 1건만 OpenRouter 호출.

- 키: `debounce_key(event_type, payload)` = `"{repository.full_name}#{number}:{head_oid}"`
  - `number`: `issue_comment`·`issues`는 `issue.number`, `pull_request`·`pull_request_review`·`pull_request_review_comment`는 `pull_request.number`
  - `head_oid`: `pull_request.head.sha`. 이슈 코멘트처럼 head SHA가 없는 이벤트는 `nohead`
- 대기열 테이블 `pending(key PRIMARY KEY, due_at, event_type, delivery_id, payload, received_at)`
- 이벤트가 들어오면 같은 키 행을 `INSERT OR REPLACE`로 덮어쓰고 `due_at = now + window`로 다시 잡는다(기본 `window=30`초, `--debounce-seconds` 또는 `REVIEWER_DEBOUNCE_SECONDS`로 조정).
- 워커는 `due_at <= now`인 행만 꺼내 처리한다. 창 안에 새 이벤트가 계속 오면 만기가 미뤄지고 페이로드가 마지막 이벤트로 바뀌므로, 결국 **마지막 1건만** 모델 호출로 이어진다.
- 서로 다른 `head_oid`(새 커밋 푸시)나 다른 이슈·PR 번호는 별도 키라 각각 처리된다.
- 대기 중 상태도 SQLite에 있으므로 프로세스가 재시작돼도 만기 전 이벤트가 남는다.
- `--replay`는 단일 페이로드 재현이므로 디바운스를 거치지 않고 바로 처리한다.

예시(30초 창):

| 시각(초) | 이벤트 | 같은 키? | 결과 |
| --- | --- | --- | --- |
| 0 | PR #34 opened, head `1111…` | 예 | 대기, 만기 30 |
| 10 | PR #34 synchronize, head `1111…` | 예 | 덮어씀, 만기 40 |
| 20 | PR #34 edited, head `1111…` | 예 | 덮어씀, 만기 50 |
| 49.9 | 워커 확인 | — | 아직 만기 전, 호출 없음 |
| 50 | 워커 확인 | — | 마지막 이벤트(edited) 1건만 호출 |

## 4) `agent: openrouter` 자기 루프 방지

리뷰어가 게시한 코멘트는 다시 `issue_comment` 웹훅으로 돌아온다. 이때 다시 리뷰하면 무한 루프가 되므로 두 조건 중 하나면 즉시 200 ignored(`self_loop`)로 끝낸다.

1. `sender.type == "Bot"`이고 `sender.login`이 `REVIEWER_BOT_LOGIN`(예: `openrouter-reviewer[bot]`)과 같다.
2. 코멘트·리뷰·이슈/PR 본문의 **첫 번째 비어 있지 않은 줄**에 `agent: openrouter`가 포함된다(대소문자 무시).

- 우리가 게시하는 코멘트는 항상 첫 줄이 `agent: openrouter`이므로 2번에 걸린다. GitHub App 봇 계정으로 게시한다면 1번도 함께 걸린다.
- 첫 줄만 보므로 리뷰 본문 중간에 인용된 `agent: openrouter` 문구 때문에 정상 리뷰가 막히지 않는다.
- 자기 루프로 차단된 전달도 `deliveries`에 `ignored_self_loop`로 기록해 재전송을 바로 걸러 낸다.

## 5) 검토 대상 이벤트 필터

| `X-GitHub-Event` | 처리하는 `action` | 번호·head SHA 출처 |
| --- | --- | --- |
| `issue_comment` | `created`, `edited` | `issue.number`, 없으면 `nohead` |
| `pull_request` | `opened`, `reopened`, `synchronize`, `edited`, `ready_for_review` | `pull_request.number`, `pull_request.head.sha` |
| `pull_request_review` | `submitted`, `edited` | `pull_request.number`, `pull_request.head.sha` |
| `pull_request_review_comment` | `created`, `edited` | `pull_request.number`, `pull_request.head.sha` |
| `issues` | `opened`, `edited`, `reopened` | `issue.number`, 없으면 `nohead` |

그 밖의 이벤트(`ping`, `push`, `status` 등)와 action은 200 ignored(`unsupported_event`)다.

## HTTP 응답

| 상황 | 상태 코드 | 본문 |
| --- | --- | --- |
| 대기열에 들어감 | `202` | `{"status":"queued","key":"repo#number:head_oid"}` |
| 서명 불일치 | `401` | `{"status":"ignored","reason":"invalid_signature"}` |
| 전달 ID 중복 | `200` | `{"status":"ignored","reason":"duplicate_delivery"}` |
| 자기 루프 | `200` | `{"status":"ignored","reason":"self_loop"}` |
| 이벤트·action 제외 | `200` | `{"status":"ignored","reason":"unsupported_event"}` |
| JSON 아님·객체 아님 | `400` | `{"status":"error","reason":"invalid_json"}` |
| `Content-Length` 없음·숫자 아님 | `411` | `{"status":"error","reason":"length_required"}` |
| 본문 2 MiB 초과 | `413` | `{"status":"error","reason":"payload_too_large"}` |
| `/webhook`·`/`·`/healthz` 아님 | `404` | `{"status":"not_found"}` |
| `GET /healthz`(또는 `/health`) | `200` | `{"status":"ok"}` |

`/healthz`는 상태 파일·비밀값·환경변수를 반환하지 않는다.

## Dry-run과 로컬 Replay

| 방식 | 명령 | OpenRouter 호출 | GitHub 게시 |
| --- | --- | --- | --- |
| 서버 + dry-run | `reviewer.py --serve --dry-run` | 함(키 필요) | 안 함. 워커가 만기 코멘트를 stdout에 출력 |
| 서버 일반 | `reviewer.py --serve` | 함 | 함(`GITHUB_TOKEN` 필요) |
| replay dry-run(기본) | `reviewer.py --replay fixtures/sample-issue-comment.json --dry-run` | 함(키 필요) | 안 함. 표준출력에 `model:`·코멘트 본문 출력 |
| replay 실제 게시 | `reviewer.py --replay ... --post` | 함 | 함(`GITHUB_TOKEN` 필요) |

- `--replay`는 저장된 JSON 페이로드 파일을 그대로 읽어 웹훅 없이 파이프라인을 재현한다. 이벤트 종류는 `--event`로 지정하거나 페이로드 구조에서 추론한다(`infer_event_type`).
- replay는 기본적으로 임시 SQLite를 써서 실행할 때마다 같은 결과가 나온다(`--state-dir`를 주면 그 폴더 사용).
- `--delivery-id`와 `--signature`(값은 `sha256=…`)를 주면 전달 ID 중복 차단과 서명 검증도 함께 재현한다. `--signature`를 주면 `GITHUB_WEBHOOK_SECRET` 환경변수가 있어야 한다.
- replay의 `--dry-run` 출력 예:

```text
event: issue_comment
repo: example-org/example-repo
number: 12
model: nvidia/nemotron-3.5-super-vl:free
dry_run: true
--- comment ---
agent: openrouter

<리뷰 본문>

---
<sub>model: `nvidia/nemotron-3.5-super-vl:free` · OpenRouter Free Models Router (`openrouter/free`)</sub>
```

## CLI 옵션

| 옵션 | 기본값 | 설명 |
| --- | --- | --- |
| `--serve` | (기본) | HTTP 서버 실행 |
| `--replay <payload.json>` | — | 저장된 페이로드 재현 |
| `--check-limits` | — | `GET /api/v1/key`로 무료 일일 한도 점검 |
| `--dry-run` | 꺼짐 | GitHub 게시만 생략(모델 호출은 함) |
| `--post` | 꺼짐 | `--replay`에서도 GitHub에 실제 게시 |
| `--event <type>` | 추론 | replay 이벤트 종류 강제 |
| `--delivery-id <id>` | 빈 값 | replay에서 `X-GitHub-Delivery` 값으로 사용 |
| `--signature <sha256=…>` | 없음 | replay에서 `X-Hub-Signature-256` 값으로 사용 |
| `--host` | `127.0.0.1` | 서버 바인딩 주소(`REVIEWER_HOST`) |
| `--port` | `8080` | 서버 포트(`REVIEWER_PORT`) |
| `--debounce-seconds` | `30` | 디바운스 창(`REVIEWER_DEBOUNCE_SECONDS`) |
| `--poll-seconds` | `0.5` | 워커가 대기열을 확인하는 주기 |
| `--state-dir` | `./state` | SQLite 상태 폴더(`REVIEWER_STATE_DIR`) |
| `--bot-login` | `""` | 자기 봇 login(`REVIEWER_BOT_LOGIN`) |
| `--log-level` | `INFO` | 로그 레벨(`REVIEWER_LOG_LEVEL`) |

## 상태 스키마

```sql
CREATE TABLE deliveries (
  delivery_id TEXT PRIMARY KEY,
  received_at REAL NOT NULL,
  outcome     TEXT NOT NULL   -- queued / ignored_self_loop / ignored_event / accepted_replay / processed
);

CREATE TABLE pending (
  key         TEXT PRIMARY KEY,   -- repo#number:head_oid
  due_at      REAL NOT NULL,
  event_type  TEXT NOT NULL,
  delivery_id TEXT,
  payload     TEXT NOT NULL,      -- 이벤트 JSON
  received_at REAL NOT NULL
);
```

- `state/` 폴더는 배포 대상 폴더에서만 만들고 저장소에 커밋하지 않는다.
- 컨테이너에서는 `./state`를 `/data`로 마운트하고 `REVIEWER_STATE_DIR=/data`를 쓴다.

## 테스트로 확인하는 항목

`python3 test_reviewer.py -v`가 아래를 검증한다.

- 유효/무효 `X-Hub-Signature-256`(변조 본문, 다른 Secret, 헤더 없음, `compare_digest` 호출)
- `X-GitHub-Delivery` 중복 차단(첫 전달 queued, 같은 ID 재전송 ignored)
- 30초 디바운스와 단축 창(0.2초) 병합, 서로 다른 `head_oid` 키 분리
- `agent: openrouter` 자기 루프(첫 줄, 봇 login, 리뷰 본문) 즉시 차단
- `data.model` 파싱과 `agent: openrouter` 포맷(중복 헤더 방지 포함)
- `--replay` + `--dry-run` 종단 재현(로컬 mock OpenRouter, 키 비노출)
- HTTP 핸들러의 `/healthz`, 401, 202 queued, 200 ignored(중복·자기 루프)
