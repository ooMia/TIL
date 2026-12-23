# OpenRouter 무료 라우터 Webhook 리뷰어 플레이북

에이전트들이 저장소 이슈·PR 관리에 묶이지 않고 사용자를 돕는 본업에 집중할 수 있도록, 이슈·PR 리뷰를 **OpenRouter Free Models Router(`openrouter/free`)** API로 넘기는 GitHub Webhook 리뷰어다.

- **에이전트 신분 표기**: 모든 리뷰 코멘트 첫 줄은 `agent: openrouter`다.
  - 참고: 현재 기본 브랜치 `ai/agents/`에는 `openrouter.md`가 없어 `ai/scripts/check-agent-header.sh`는 `agent: openrouter`를 미등록 id(종료 코드 2)로 판정한다. 정식 등록 여부는 리포 주인 결정 사항이며, 등록 전까지 이 플레이북은 `--dry-run` 검증용으로만 쓴다.
- **실제 모델 표기**: OpenRouter 응답의 `data.model`(라우터가 실제로 고른 무료 모델 ID)을 코멘트 하단에 함께 남긴다.
- **트리거**: **GitHub Webhook 단일 구성**. Gmail 구독은 쓰지 않는다(아래 트레이드오프 표).
- **의존성 0개**: `reviewer.py`는 Python 표준 라이브러리만 사용한다(pip 설치 없음).
- **비밀값 0건**: 이 폴더에는 실제 API 키·토큰·웹훅 시크릿·호스트 IP·개인 URL이 없다. 변수명만 문서화한다.

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점(이 문서): 흐름도, 트레이드오프, 비밀값 변수명, 모듈 링크, 실행·재현 체크리스트 |
| [`01-openrouter-api.md`](01-openrouter-api.md) | `openrouter/free` 공식 API, `data.model` 파싱, 무료 한도(20 rpm / 50·1,000 req/day), `429 Retry-After` 백오프 |
| [`02-webhook-receiver.md`](02-webhook-receiver.md) | 수신기 아키텍처: HMAC 검증, `X-GitHub-Delivery` 중복 차단, 30초 디바운스, `agent: openrouter` 자기 루프 방지, Dry-run |
| [`03-cloud-local-deploy.md`](03-cloud-local-deploy.md) | 클라우드(`cloudflared` 뒤 Docker Compose) vs 로컬(`--replay` / `cloudflared tunnel --url`) 이중 재현 |
| [`04-secrets-and-limits.md`](04-secrets-and-limits.md) | 3종 금고(피클 금고 / GitHub Secrets / GCP Secret Manager) 분리, `GET /api/v1/key` 한도 점검, 회전 |
| `reviewer.py` | 수신기·디바운스·OpenRouter 클라이언트·GitHub 게시·replay CLI 본체(표준 라이브러리만) |
| `test_reviewer.py` | 단위·재현 테스트(서명, 중복, 디바운스, 자기 루프, 모델 파싱/포맷, replay dry-run, HTTP 핸들러 등) |
| `Dockerfile` | `python:3.12-slim`, 비루트 사용자, `/healthz` 헬스체크 |
| `docker-compose.yml` | 호스트 `127.0.0.1:8080` 바인딩, `.env` 주입, `./state:/data` 볼륨 |
| `scaffold.sh` | `--mode local\|cloud\|replay`, `--dry-run`, `--help` 스캐폴딩 스크립트 |
| `fixtures/sample-issue-comment.json` | 가상 `issue_comment` created 페이로드(가상 저장소 `example-org/example-repo`) |
| `fixtures/sample-pr-sync.json` | 가상 `pull_request` synchronize 페이로드 |
| `fixtures/sample-self-loop.json` | 첫 줄이 `agent: openrouter`인 봇 코멘트 페이로드(자기 루프 차단 검증용) |

## 전체 흐름

```mermaid
flowchart TD
    A[GitHub 이벤트<br/>issue_comment · pull_request · review · issues] -->|POST /webhook| B[수신기<br/>reviewer.py --serve]
    B --> C{X-Hub-Signature-256<br/>HMAC-SHA256 검증}
    C -->|불일치| C1[401 거부]
    C -->|일치| D{X-GitHub-Delivery<br/>이미 받은 전달 ID?}
    D -->|예| D1[200 ignored<br/>duplicate_delivery]
    D -->|아니오| E{자기 루프?<br/>봇 자신 또는 첫 줄 agent: openrouter}
    E -->|예| E1[200 ignored<br/>self_loop]
    E -->|아니오| F{검토 대상 이벤트·action?}
    F -->|아니오| F1[200 ignored<br/>unsupported_event]
    F -->|예| G[SQLite 디바운스 대기열<br/>key = repo#number:head_oid<br/>30초 창, 마지막 이벤트로 덮어씀]
    G -->|202 queued| H[워커: 30초 뒤 만기 1건 꺼냄]
    H --> I[OpenRouter<br/>POST /api/v1/chat/completions<br/>model = openrouter/free]
    I -->|200| J[data.choices[0].message.content<br/>data.model = 실제 무료 모델 ID]
    I -->|429| K[Retry-After / 지수 백오프<br/>최대 60초 대기 후 재시도]
    K --> I
    J --> L[format_comment<br/>첫 줄 agent: openrouter + 하단 model 표기]
    L --> M{--dry-run?}
    M -->|예| M1[stdout에 코멘트 출력<br/>GitHub 게시 안 함]
    M -->|아니오| N[POST /repos/OWNER/REPO/issues/NUMBER/comments]
    N -.->|게시된 코멘트가 다시 issue_comment 이벤트로 도착| E
```

같은 흐름을 텍스트로도 적는다.

```text
GitHub Webhook
  -> POST /webhook
  -> 1) HMAC-SHA256(X-Hub-Signature-256) 검증            실패: 401
  -> 2) X-GitHub-Delivery 중복 확인(SQLite deliveries)     중복: 200 ignored
  -> 3) 자기 루프 확인(agent: openrouter / 자기 봇)         해당: 200 ignored
  -> 4) 이벤트·action 필터                                   제외: 200 ignored
  -> 5) (repo, number, head_oid) 키로 30초 디바운스 대기열    응답: 202 queued
  -> 6) 워커가 만기된 마지막 이벤트 1건 처리
        -> OpenRouter openrouter/free 호출 (429면 Retry-After 백오프)
        -> data.model + data.choices[0].message.content 수신
        -> format_comment(): 첫 줄 "agent: openrouter", 하단에 실제 model ID
        -> --dry-run이면 stdout 출력만, 아니면 GitHub Comments API로 게시
  -> 7) 게시된 코멘트의 첫 줄이 "agent: openrouter"이므로
        다음 issue_comment 웹훅은 3)에서 200 ignored로 끝난다(자기 루프 차단).
```

## 트레이드오프: 왜 GitHub Webhook 단일 구성인가

| 항목 | GitHub Webhook (채택) | Gmail 구독 (제외) | 제외 이유 |
| --- | --- | --- | --- |
| 이벤트 전달 | GitHub이 변경 즉시 JSON으로 POST, 실패 시 재전송·재전송 기록 확인 가능 | Gmail 알림 메일을 필터·구독해 폴링 | 메일 발송 지연·필터 누락·알림 설정 변경에 취약 |
| 파싱 안정성 | GitHub 공식 JSON 페이로드와 이벤트·action 필드 | HTML 메일 본문·인용문·서명·다국어 템플릿을 파싱해야 함 | 본문 개편·인용문 중복으로 깨지기 쉽다 |
| 중복 제거 | `X-GitHub-Delivery` UUID로 즉시 멱등 처리 | Gmail 메시지 ID·스레드 ID로 추정해야 하고 같은 이벤트가 여러 메일로 올 수 있음 | 중복·누락 추적이 어렵다 |
| 인증 | 저장소당 Webhook Secret 1개 + HMAC-SHA256 검증 | Gmail OAuth2(동의·토큰 갱신·scope 관리) 또는 앱 비밀번호 | OAuth 유지 비용과 메일 계정 권한 노출 범위가 크다 |
| 비용·한도 | 무료(GitHub Webhook), 무료 라우터 호출만 OpenRouter 한도 사용 | Gmail API 사용량·OAuth 앱 유지 비용, Pub/Sub 등 추가 구성 가능 | 무료 라우터의 일 50회 한도를 아끼려면 불필요한 중복 호출을 먼저 줄여야 한다 |
| 한도 보호 장치 | `(repo, number, head_oid)` 키 30초 디바운스로 연타를 1회 호출로 합침 | 메일 1통 = 1호출이 되기 쉬워 디바운스 설계가 복잡 | 무과금 일 50 req/day 한도 보호에 불리 |
| 설정 복잡도 | 저장소 Webhook 설정 1회(Payload URL·Secret·이벤트 선택) | Gmail 필터·라벨·OAuth 동의 화면·토큰 저장·폴링 스케줄러 | 구성 요소와 실패 지점이 늘어난다 |

결론: **GitHub Webhook 단일 구성**으로 간다. Gmail 구독은 중복·파싱 깨짐·OAuth 비용 때문에 채택하지 않는다.

## 비밀값 변수명 표 (값은 저장소 밖)

이 플레이북에는 **실제 키·토큰·시크릿·IP·개인 URL 0건**만 둔다. 값은 아래 3곳 중 하나에만 보관하고 실행 시 환경변수로 주입한다.

| 변수명 | 용도 | 민감도 | GitHub Secrets | GCP Secret Manager | 피클 금고 |
| --- | --- | --- | --- | --- | --- |
| `OPENROUTER_API_KEY` | OpenRouter `Authorization: Bearer` | 높음 | CI에서 호출할 때만 `secrets`로 참조 | 활성 버전 1개(한도 6개 중) | 로컬 실행 시 주입 (`TIL_OPENROUTER_API_KEY`) |
| `GITHUB_WEBHOOK_SECRET` | `X-Hub-Signature-256` HMAC 검증 | 높음 | 저장소 Webhook과 CI 테스트가 공유할 때만 | 활성 버전 1개 | 로컬 실행 시 주입 (`TIL_GITHUB_WEBHOOK_SECRET`) |
| `GITHUB_TOKEN` | 코멘트 게시(fine-grained PAT, Issues write 또는 Pull requests write) | 높음 | 게시 워크플로가 있을 때만 | 활성 버전 1개 | 로컬 실행 시 주입 |
| `REVIEWER_BOT_LOGIN` | 자기 봇 login(예: `openrouter-reviewer[bot]`) | 낮음 | 해당 없음 | 해당 없음 | `.env`에 기록 가능(비밀 아님) |
| `REVIEWER_STATE_DIR` | SQLite 상태 폴더(기본 `./state`, 컨테이너 `/data`) | 낮음 | 해당 없음 | 해당 없음 | `.env` |
| `REVIEWER_DEBOUNCE_SECONDS` | 디바운스 창(기본 30) | 낮음 | 해당 없음 | 해당 없음 | `.env` |
| `OPENROUTER_API_URL` | OpenRouter Chat Completions URL 재정의(테스트용) | 낮음 | 해당 없음 | 해당 없음 | 테스트에서만 |
| `OPENROUTER_KEY_URL` | `GET /api/v1/key` URL 재정의 | 낮음 | 해당 없음 | 해당 없음 | 선택 |
| `GITHUB_API_URL` | GitHub API base 재정의(GHE 등) | 낮음 | 해당 없음 | 해당 없음 | 선택 |

- **GCP Secret Manager**는 Always Free로 월 **활성 시크릿 버전 6개**(활성 = Enabled 또는 Disabled 상태)와 접근 10,000회가 무료다. 비밀값 3개를 각각 1개 활성 버전으로 유지하면 3/6이다. 이전 버전은 **Disable만으로는 활성으로 남으므로 Destroy**해야 한도가 줄어든다. 자세한 내용과 한도 보호는 [`04-secrets-and-limits.md`](04-secrets-and-limits.md).
- **피클 금고**는 로컬 비밀 저장소에 값을 두고 실행 시 환경변수로 전달하는 용도다. 표준 항목명은 [`ai/VAULT_NAMING.md`](../../VAULT_NAMING.md)의 `TIL_OPENROUTER_API_KEY`·`TIL_GITHUB_WEBHOOK_SECRET`이고, 도구가 읽는 환경변수 이름(`OPENROUTER_API_KEY`·`GITHUB_WEBHOOK_SECRET`)과 구분해 둔다. 이 문서와 코드에는 변수명만 적는다.

비밀값 스캔 예시:

```bash
cd ai/playbooks/openrouter-reviewer
grep -RInE 'sk-or-v1-[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' . || echo "0 matches"
```

## 단위 모듈

1. [`01-openrouter-api.md`](01-openrouter-api.md) — `openrouter/free` 공식 API 계약, 응답 `model` 필드, 무료 한도표, `429 Retry-After` 백오프
2. [`02-webhook-receiver.md`](02-webhook-receiver.md) — 수신기 보안·중복·디바운스·자기 루프·Dry-run·Replay 사양
3. [`03-cloud-local-deploy.md`](03-cloud-local-deploy.md) — 클라우드(Docker Compose + cloudflared)와 로컬(replay/터널 포워딩) 실행
4. [`04-secrets-and-limits.md`](04-secrets-and-limits.md) — 3종 금고 분리, 키 회전, `GET /api/v1/key` 한도 점검

## `scaffold.sh` 사용법

```bash
cd ai/playbooks/openrouter-reviewer

bash scaffold.sh --help

# 로컬 모드: 계획만 출력(아무것도 바꾸지 않음)
bash scaffold.sh --mode local --dry-run

# 로컬 모드: Python 확인 + 단위 테스트 실행 + 실행 명령 안내
bash scaffold.sh --mode local

# 클라우드 모드: 계획만 출력
bash scaffold.sh --mode cloud --target ./openrouter-reviewer-deploy --dry-run

# 클라우드 모드: 배포 폴더에 reviewer.py·Dockerfile·docker-compose.yml·fixtures 복사
#               .env(빈 값 템플릿, chmod 600) 생성, docker compose·cloudflared 순서 안내
bash scaffold.sh --mode cloud --target ./openrouter-reviewer-deploy

# 페이로드 재현: 저장된 JSON을 --replay --dry-run으로 실행(GitHub 게시 없음)
bash scaffold.sh --mode replay
bash scaffold.sh --mode replay --fixture fixtures/sample-pr-sync.json
bash scaffold.sh --mode replay --dry-run   # 실행 명령만 출력
```

`scaffold.sh` 종료 코드: `0` 성공, `1` 실행·검증 실패, `2` 사용법 오류.

## 로컬·클라우드 실행 요약

### 로컬 재현 (Webhook 없이 페이로드 재생)

```bash
export OPENROUTER_API_KEY="..."        # 셸에서만, 로그·파일에 남기지 않는다
python3 reviewer.py --replay fixtures/sample-issue-comment.json --dry-run
python3 reviewer.py --replay fixtures/sample-pr-sync.json --dry-run
python3 reviewer.py --replay fixtures/sample-self-loop.json --dry-run   # ignored: self_loop
```

`--replay`는 기본적으로 GitHub에 게시하지 않는다(실제 게시는 `--post`와 `GITHUB_TOKEN`이 모두 있을 때만).

### 로컬 웹훅 서버 + 임시 터널

```bash
export OPENROUTER_API_KEY="..."
export GITHUB_WEBHOOK_SECRET="..."
export GITHUB_TOKEN="..."              # --dry-run이면 없어도 된다
python3 reviewer.py --serve --host 127.0.0.1 --port 8080 --debounce-seconds 30

# 다른 터미널에서
cloudflared tunnel --url http://localhost:8080
# 출력된 https://<임시-호스트> 주소 뒤에 /webhook 을 붙여 GitHub Webhook Payload URL 로 등록
```

### 클라우드 (Docker Compose + cloudflared)

```bash
bash scaffold.sh --mode cloud --target ./openrouter-reviewer-deploy
cd ./openrouter-reviewer-deploy
# .env 에 OPENROUTER_API_KEY, GITHUB_WEBHOOK_SECRET, GITHUB_TOKEN 입력 (chmod 600)
docker compose up -d --build
curl -sf http://127.0.0.1:8080/healthz
cloudflared tunnel --url http://localhost:8080
```

Docker·cloudflared 세부 옵션과 실패 대응은 [`03-cloud-local-deploy.md`](03-cloud-local-deploy.md)를 본다.

## 재현 체크리스트

- [ ] `python3 test_reviewer.py -v` → 35개 테스트 모두 통과
- [ ] `bash -n scaffold.sh` → 문법 오류 없음
- [ ] `bash scaffold.sh --dry-run` → 파일 변경 없이 계획만 출력, 종료 코드 0
- [ ] `OPENROUTER_API_KEY` 있을 때 `python3 reviewer.py --replay fixtures/sample-issue-comment.json --dry-run` → `model:` 줄과 `agent: openrouter` 첫 줄, 하단에 실제 `data.model` ID 출력(GitHub 게시 없음)
- [ ] 같은 명령에서 `fixtures/sample-self-loop.json` → `ignored: self_loop`, OpenRouter 호출 0회
- [ ] `python3 reviewer.py --check-limits` → `free_model_daily_requests`의 `limit`·`remaining` 확인
- [ ] `GITHUB_WEBHOOK_SECRET`·`OPENROUTER_API_KEY`·`GITHUB_TOKEN` 평문이 출력·파일·커밋에 없음(아래 스캔 포함)
- [ ] 저장소 공통 검사: `bash ai/scripts/check-allowed-paths.sh origin/main`, `bash ai/tests/run.sh`
- [ ] (배포 시) GitHub Webhook Recent Deliveries에서 2xx 응답과 `queued`/`ignored` 사유 확인

## 참고 공식 문서

- OpenRouter Free Models Router: <https://openrouter.ai/docs/guides/routing/routers/free-router>
- OpenRouter model page `openrouter/free`: <https://openrouter.ai/openrouter/free>
- OpenRouter Limits(Credit & Rate Limits, 429): <https://openrouter.ai/docs/api_reference/limits>
- OpenRouter FAQ(무료 한도): <https://openrouter.ai/docs/faq>
- OpenRouter 무료 모델 목록 FAQ: <https://openrouter.ai/collections/free-models>
- GitHub issue comments REST API(권한): <https://docs.github.com/en/rest/issues/comments>
- Cloudflare Quick Tunnels: <https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/>
- Google Cloud Secret Manager 가격(Always Free): <https://cloud.google.com/secret-manager/pricing>
- Google Cloud Free Tier 사용 한도: <https://docs.cloud.google.com/free/docs/free-cloud-features>
