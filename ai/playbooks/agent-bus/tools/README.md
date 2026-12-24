# 🔑 agent-bus 토큰 도구 (`token_ctl.py` · `bus-token.nu`)

`BUS_TOKENS_JSON` 갱신 · `sha256` 해시 계산 · `vim` 수정 · 원문 토큰 검증을 한 번에 처리하는
**Python 3.12 표준 라이브러리 전용** 토큰 운영 도구입니다.
OS 비밀 저장소(Windows DPAPI 등)는 코어에 넣지 않고 **표준 입출력 어댑터 커맨드**로 주입합니다.
외부 패키지 · 추가 과금(`$0/월`) 없음.

---

## 1. 아키텍처

```
 Nushell (bus-token.nu) / PowerShell / bash / 직접 python3
        │   인자만 전달 (원문 토큰은 stdin · HTTP 헤더로만)
        ▼
 token_ctl.py  (Python 3.12 stdlib 코어 — OS 비밀 저장소를 모름)
   ├─ add : 토큰 확보 → sha256(64 hex) → 저장 어댑터 → 원격 .env 병합 → 재기동 → HTTP 200 검증
   │        ├─ --save-cmd  ← stdin으로 토큰 저장   (예: DPAPI 래퍼 / pass / Keychain / …)
   │        ├─ --read-cmd  ← stdout 첫 줄로 토큰    (기존 토큰 재사용 · 회전)
   │        └─ --ssh-cmd "…" + `python3 -`  → 원격: .env 정확 매칭 탐색
   │                                             → .bak.<YYYYMMDD_HHMMSS> 백업
   │                                             → BUS_TOKENS_JSON 한 줄 JSON 병합(해시만)
   │                                             → docker compose up -d --force-recreate agent-bus
   └─ hash : stdin / getpass / read-cmd → 64자 sha256 해시 1줄만 출력 (로컬 전용)
```

**비밀 경계**

- 원문 토큰은 로컬 메모리, `--save-cmd`의 stdin, `--bus-url` 검증 요청의 `Authorization: Bearer` 헤더에만 나타납니다.
  stdout · stderr · 로그 · SSH 명령 인자 · 원격 스크립트 어디에도 원문을 넣지 않습니다.
- 원격에는 **64자 `sha256` 해시만** 전달합니다(원격 스크립트의 stdin). 원격 명령 인자는 항상 `python3 -` 뿐입니다.
- `add`의 출력에는 원문 토큰도, 해시 값도 출력하지 않습니다(이름 · 스코프 · 경로 · 키 목록만).
- 예외는 `hash` 서브커맨드 하나입니다. 로컬에서 토큰을 읽어 64자 해시 1줄만 출력합니다.
- 실패 메시지 · 원격 출력 꼬리에서 토큰과 해시는 `<redacted>`로 지워집니다.

**파일**

| 파일 | 설명 |
| --- | --- |
| `token_ctl.py` | 코어 CLI (`add` · `hash`). Python 3.12 stdlib만 사용 |
| `bus-token.nu` | Nushell 얇은 UX 래퍼 (`bus-token add` · `bus-token hash`). 인자만 전달 |
| `test_token_ctl.py` | `unittest` 38사례 — 순수 함수 · 대역 SSH/docker · Mock HTTP 서버 |

기존 `app/` · `tests/` · `schemas/` · `client/` · `README.md`는 건드리지 않습니다.

---

## 2. 사용 예 — Nushell 래퍼

[`bus-token.nu`](bus-token.nu)를 `source`(또는 모듈로 import)한 뒤 환경 변수로 어댑터를 주입합니다.
DPAPI 명령은 래퍼에 하드코딩하지 않습니다.

```nu
$env.BUS_TOKEN_SAVE_CMD = "<YOUR_DPAPI_SAVE_CMD>"   # stdin으로 토큰을 받아 저장
$env.BUS_TOKEN_READ_CMD = "<YOUR_DPAPI_READ_CMD>"   # 저장된 토큰을 stdout 첫 줄로
$env.BUS_SSH_CMD = "gcloud compute ssh <VM_NAME> --zone <ZONE> --tunnel-through-iap --command"
$env.BUS_URL = "https://bus.example.com"
# 선택: $env.BUS_ENV_FILE = "/home/<USER>/agent-bus/.env"

bus-token add claude-code --scopes read,write --dry-run   # ① 계획만 먼저 확인
bus-token add claude-code --scopes read,write             # ② 실제 실행
bus-token hash                                            # 로컬 토큰 → 64자 sha256 1줄
```

- `--save-cmd` / `--ssh-cmd` / `--bus-url` / `--env-file` 인자를 주면 환경 변수보다 우선합니다.
- `$env.BUS_PYTHON`으로 파이썬 실행 파일을 바꿀 수 있습니다(기본 `python`).

## 3. 사용 예 — 직접 `python3`

```bash
cd ai/playbooks/agent-bus/tools

# 새 토큰 생성 → 저장 → 원격 .env 병합 → 재기동 → HTTP 200 검증 (--dry-run 선검증 권장)
python3 token_ctl.py add --name claude-code --scopes read,write \
  --bus-url https://bus.example.com \
  --ssh-cmd "gcloud compute ssh <VM_NAME> --zone <ZONE> --tunnel-through-iap --command" \
  --save-cmd "<YOUR_DPAPI_SAVE_CMD>" \
  --dry-run

# 이미 가진 토큰의 해시만 계산 (원문은 출력하지 않음)
printf '%s\n' "$BUS_TOKEN" | python3 token_ctl.py hash

# 저장 어댑터에서 토큰을 읽어 해시만 계산
python3 token_ctl.py hash --read-cmd "<YOUR_DPAPI_READ_CMD>"

# 기존 토큰을 그대로 등록 (새 토큰 생성 없음)
printf '%s\n' "$BUS_TOKEN" | python3 token_ctl.py add --name claude-code --scopes read,write \
  --token-stdin --ssh-cmd "<YOUR_SSH_CMD>" --bus-url https://bus.example.com
```

### 어댑터 계약

| 옵션 / 환경 변수 | 계약 |
| --- | --- |
| `--save-cmd` · `BUS_TOKEN_SAVE_CMD` | 플랫폼 셸로 실행. **stdin = 토큰 + 줄바꿈 1개**(그 외 아무것도 없음). exit 0이면 저장 성공. 출력은 읽지 않음 |
| `--read-cmd` · `BUS_TOKEN_READ_CMD` | 플랫폼 셸로 실행. **stdout 첫 줄 = 토큰 1개**(앞뒤 공백 제거). exit 0이어야 함 |
| `--ssh-cmd` · `BUS_SSH_CMD` | 원격 명령 실행 래퍼. 뒤에 `python3 -`를 붙여 실행하며, 원격 스크립트는 stdin으로 들어감 |
| `--env-file` · `BUS_ENV_FILE` | 원격 `.env` 경로. 파일 이름이 **정확히 `.env`** 여야 함 |
| `--bus-url` · `BUS_URL` | 검증 URL. `GET <bus-url>/v1/threads?limit=1`에 `Authorization: Bearer <원문>` → `HTTP 200`이면 성공 |

어댑터 예시(모두 플레이스홀더, 실제 값 · 도메인 · IP 기재 금지):

- Windows DPAPI 래퍼: 저장/조회 PowerShell 스크립트를 감싼 커맨드 (`--save-cmd "powershell -NoProfile -File <PATH>/dpapi-save.ps1"`)
- `pass`: 저장 `pass insert -m agent-bus/<name>`, 조회 `pass show agent-bus/<name> | head -n 1`
- macOS Keychain: 저장은 stdin을 받아 `security add-generic-password -U -s agent-bus-<name> -w <토큰>`을 호출하는 래퍼 스크립트로 감싸기
- SSH: `gcloud compute ssh <VM_NAME> --zone <ZONE> --tunnel-through-iap --command` 또는 `ssh <SSH_ALIAS>`

## 4. `add`가 하는 일

1. **토큰 확보** — `--token-stdin`(stdin) 또는 `--read-cmd`(stdout) 또는 `secrets.token_urlsafe(32)`로 새로 생성.
   새로 만들 때 `--save-cmd`가 없으면 저장할 곳이 없으므로 중단합니다(원문을 화면에 출력하지 않기 때문).
2. **해시 계산** — `sha256(원문)` 64자 hex만 계산(값은 출력하지 않음).
3. **로컬 저장** — `--save-cmd`가 있으면 토큰을 stdin으로 넘겨 저장. 저장 실패(exit≠0)면 원격 단계로 진행하지 않음.
4. **원격 `.env` 병합** (`--ssh-cmd`가 있을 때)
   - `--env-file`이 없으면 홈(`~`) · `/opt` · `/srv`를 깊이 4까지 탐색해 **파일 이름이 정확히 `.env`** 이고 `BUS_TOKENS_JSON` 줄이 있는 파일만 후보로 봅니다.
     `.env.example` · `.env.bak` · `.env.bak.<타임스탬프>`는 절대 후보가 아닙니다. 후보가 0개 또는 2개 이상이면 `--env-file`을 요구하고 멈춥니다.
   - `.env.<이름>.bak.<YYYYMMDD_HHMMSS>` 타임스탬프 백업을 만든 뒤, 기존 `BUS_TOKENS_JSON`(단일 줄/여러 줄, 따옴표 유무 모두)을 파싱해
     `<name>: {"sha256": "<64 hex>", "scopes": [...]}` 엔트리만 병합하고 **한 줄 JSON**으로 원자적 저장합니다(임시 파일 mode 600 → `os.replace`, 최종 mode 600).
   - 다른 줄(주석 · 다른 변수)과 기존 엔트리 값은 그대로 둡니다.
   - `docker compose --project-directory <env 디렉터리> up -d --force-recreate agent-bus`로 재기동합니다.
   - 원격에는 해시만 가고 원문 토큰은 가지 않습니다.
5. **검증** — 기본 활성. `--bus-url`이 있으면 `GET <bus-url>/v1/threads?limit=1`에 Bearer 원문으로 요청해 `200`이면 성공, 아니면 실패(exit 1)입니다. `--no-verify`로 생략합니다.

### `--dry-run`

토큰 생성 · 저장 · SSH · 원격 변경 · HTTP 호출을 **하나도 실행하지 않고** 마스킹된 실행 계획만 출력합니다.
출력에는 어떤 토큰/해시 값도 들어가지 않습니다.

## 5. 종료 코드

| 코드 | 의미 |
| --- | --- |
| `0` | 성공 |
| `1` | 실행 · 검증 실패 (save-cmd/read-cmd/원격/compose/HTTP 401 등) |
| `2` | 사용법 · 입력 오류 (이름 · 스코프 · sha256 · `.env` 이름 불일치 등) |

## 6. 테스트

```bash
python3 -m unittest -v ai/playbooks/agent-bus/tools/test_token_ctl.py
```

- `merge_tokens_json_text`: 단일 줄/여러 줄/따옴표 `BUS_TOKENS_JSON` 병합, 기존 키 보존, 한 줄 출력, 잘못된 JSON · 해시 거부
- `.env` 탐색: `.env.example` · `.env.bak` 무시, 정확한 `.env`만 매칭
- `--save-cmd`: 원문이 stdin으로만 전달되고 stdout/stderr/SSH 명령에 노출되지 않음
- `--dry-run`: SSH · HTTP · 파일 쓰기 미실행
- Mock HTTP 서버: `200` 성공 · `401` 실패
- `hash`: 64자 sha256 hex만 반환, 원문 미출력

실제 SSH · VM · 네트워크 · 비밀값 없이 대역(fake ssh/docker, `127.0.0.1` Mock HTTP)으로만 실행됩니다.

## 7. 익명성 · 보안 규칙

- 이 문서와 코드에는 `bus.example.com` · `<VM_NAME>` · `<ZONE>` 같은 플레이스홀더만 둡니다. 실제 도메인 · IP · 토큰 · 개인 경로를 쓰지 않습니다.
- `.env`는 커밋하지 않습니다(기존 agent-bus `.gitignore` 범위 밖의 파일을 만들지 않음).
- 원문 토큰은 금고/비밀 저장소에만 두고, `BUS_TOKENS_JSON`에는 `sha256` 해시만 기록합니다.
