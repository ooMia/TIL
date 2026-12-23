# 03. 클라우드·로컬 이중 재현

같은 `reviewer.py`를 **클라우드(호스트의 Docker Compose + cloudflared)** 와 **로컬(서버 직접 실행·`--replay`)** 두 방식으로 재현하는 절차다.

## 방식 비교

| 항목 | 클라우드(A) | 로컬(B) |
| --- | --- | --- |
| 실행 | 호스트에서 `docker compose up -d --build` | `python3 reviewer.py --serve` 또는 `--replay` |
| 외부 노출 | `cloudflared` 터널이 `http://localhost:8080`으로 전달 | 웹훅 없이 `--replay`, 또는 같은 `cloudflared tunnel --url`로 임시 포워딩 |
| 상태 보존 | `./state:/data` 볼륨(SQLite) | 기본 `./state/state.sqlite3`(replay는 임시 파일) |
| 비밀값 주입 | 배포 폴더 `.env`(compose `env_file`) | 셸 환경변수 |
| 적합한 용도 | 24시간 수신·실제 리뷰 게시 | 기능 확인, 페이로드 디버깅, 프롬프트 다듬기, CI 재현 |

`scaffold.sh`가 두 방식을 안내·준비한다.

```bash
cd ai/playbooks/openrouter-reviewer
bash scaffold.sh --help
```

## A. 클라우드: cloudflared 뒤 Docker Compose

### 1) 배포 폴더 준비

```bash
bash scaffold.sh --mode cloud --target ./openrouter-reviewer-deploy
```

- `--dry-run`을 붙이면 파일을 만들지 않고 무엇을 복사·생성할지 먼저 확인한다.
- 실제 실행하면 `--target` 폴더에 `reviewer.py`, `Dockerfile`, `docker-compose.yml`, `fixtures/*.json`, 빈 `state/`가 복사되고, 빈 값 템플릿 `.env`(chmod 600)가 생성된다.
- 이미 `.env`가 있으면 덮어쓰지 않는다.

### 2) `.env` 채우기

`.env`의 변수는 아래 4개가 핵심이다. 값은 저장소·문서·터미널 로그에 남기지 않는다.

```dotenv
OPENROUTER_API_KEY=
GITHUB_WEBHOOK_SECRET=
GITHUB_TOKEN=
REVIEWER_BOT_LOGIN=
REVIEWER_DEBOUNCE_SECONDS=30
REVIEWER_STATE_DIR=/data
REVIEWER_LOG_LEVEL=INFO
```

- `GITHUB_TOKEN`은 fine-grained PAT로 대상 저장소에 **Issues: Read and write** 또는 **Pull requests: Read and write** 중 하나만 주면 코멘트 게시가 된다(GitHub "Create an issue comment" 문서).
- 3종 금고 중 어디에 둘지는 [`04-secrets-and-limits.md`](04-secrets-and-limits.md)를 따른다.

### 3) 기동과 확인

```bash
cd ./openrouter-reviewer-deploy
docker compose up -d --build
docker compose ps
curl -sf http://127.0.0.1:8080/healthz    # {"status": "ok"}
docker compose logs -f openrouter-reviewer
```

- compose는 포트를 `127.0.0.1:8080:8080`으로만 열어 외부에서 직접 접근하지 못하게 한다.
- 컨테이너는 비루트 사용자(`uid 10001`)로 돌고 `/data`에만 쓴다.
- 게시를 켜기 전에는 로컬에서 `python3 reviewer.py --serve --dry-run`을 먼저 확인하거나, compose의 `command`를 `["--serve", "--host", "0.0.0.0", "--port", "8080", "--dry-run"]`으로 바꿔 만기된 코멘트가 로그에만 찍히는지 확인한다. 일반 실행은 `GITHUB_TOKEN`이 없으면 시작 시 종료 코드 2로 멈춘다.

### 4) cloudflared 터널

```bash
cloudflared tunnel --url http://localhost:8080
```

- Quick Tunnel은 **테스트·개발용**이다. 실행 중에는 출력된 `trycloudflare.com` 주소를 아는 누구나 접근할 수 있고, 프로세스를 멈추면 주소가 사라지며 재시작하면 주소가 바뀐다(<https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/>).
- 주소가 바뀌면 GitHub Webhook Payload URL도 다시 설정해야 한다. 상시 운영에는 Cloudflare Named Tunnel이나 자체 도메인을 검토한다.
- 서명 검증(`GITHUB_WEBHOOK_SECRET`)이 공개 주소로 들어오는 위조 요청을 막는다. 그럼에도 사용하지 않을 때는 터널을 내린다.

### 5) GitHub Webhook 설정

대상 저장소 → Settings → Webhooks → Add webhook:

| 항목 | 값 |
| --- | --- |
| Payload URL | `https://<cloudflared-호스트>/webhook` |
| Content type | `application/json` |
| Secret | `.env`의 `GITHUB_WEBHOOK_SECRET`과 같은 값 |
| SSL verification | Enable |
| Which events? | Let me select individual events: `Issue comments`, `Pull requests`, `Pull request reviews`, `Pull request review comments`, `Issues` |
| Active | 체크 |

등록 후 Recent Deliveries에서 응답 코드와 본문을 확인한다.

| 응답 | 의미 |
| --- | --- |
| `202 {"status":"queued",...}` | 서명·중복·자기 루프·필터 통과, 30초 뒤 모델 호출 예정 |
| `200 {"status":"ignored","reason":"duplicate_delivery"}` | 같은 전달 ID 재전송 |
| `200 {"status":"ignored","reason":"self_loop"}` | 봇 자신 또는 `agent: openrouter` 첫 줄 |
| `200 {"status":"ignored","reason":"unsupported_event"}` | 처리하지 않는 이벤트·action |
| `401 {"status":"ignored","reason":"invalid_signature"}` | Secret 불일치·본문 변조·헤더 누락 |

## B. 로컬: 서버 실행과 페이로드 재현

### 1) 단위 테스트와 문법 검사

```bash
bash scaffold.sh --mode local --dry-run   # 계획만 출력
bash scaffold.sh --mode local             # python3 확인 + test_reviewer.py 실행 + 안내
bash -n scaffold.sh
```

### 2) 저장된 페이로드 재현(`--replay`)

실제 GitHub Webhook 없이 `fixtures/*.json`을 그대로 재생한다. 기본은 GitHub 게시 없음(`--dry-run`과 같음)이다.

```bash
export OPENROUTER_API_KEY="..."   # 셸에서만
python3 reviewer.py --replay fixtures/sample-issue-comment.json --dry-run
python3 reviewer.py --replay fixtures/sample-pr-sync.json --dry-run
python3 reviewer.py --replay fixtures/sample-self-loop.json --dry-run
```

- `sample-issue-comment.json`: `issue_comment` created 가상 페이로드. 실제 `openrouter/free`를 1회 호출하고 `model:`·코멘트 본문을 출력한다.
- `sample-pr-sync.json`: `pull_request` synchronize 가상 페이로드.
- `sample-self-loop.json`: 첫 줄이 `agent: openrouter`인 봇 코멘트. 모델을 호출하지 않고 `ignored: self_loop`를 출력한다.
- 서명·중복까지 재현하려면 `--delivery-id`, `--signature`(값은 `sha256=…`)와 `GITHUB_WEBHOOK_SECRET`을 함께 준다.

### 3) 로컬 웹훅 서버 + 임시 터널

```bash
export OPENROUTER_API_KEY="..."
export GITHUB_WEBHOOK_SECRET="..."
export GITHUB_TOKEN="..."          # --dry-run이면 없어도 된다
python3 reviewer.py --serve --host 127.0.0.1 --port 8080 --debounce-seconds 30
```

다른 터미널에서 `cloudflared tunnel --url http://localhost:8080`을 실행하고 GitHub Webhook Payload URL을 `https://<cloudflared-호스트>/webhook`으로 등록하면 A와 같은 흐름이 로컬에서 돌아간다. 서버는 `--dry-run`을 붙이면 만기된 리뷰 코멘트를 GitHub에 올리지 않고 표준출력에만 찍는다.

### 4) 로컬 mock으로 종단 테스트

`test_reviewer.py`의 `ReplayCliTests`는 `ThreadingHTTPServer`로 로컬 mock OpenRouter를 띄우고 `reviewer.py --replay ... --dry-run`을 서브프로세스로 실행해 아래를 확인한다.

- OpenAI 호환 요청 경로·`model: openrouter/free`·`Authorization: Bearer …` 헤더
- 응답의 `data.model` 파싱과 `agent: openrouter` 첫 줄·모델 하단 표기
- 표준출력·표준오류에 API 키 평문이 나오지 않음
- 자기 루프 fixture는 모델 호출 0회

## 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| 웹훅이 401 | GitHub Webhook Secret과 `GITHUB_WEBHOOK_SECRET`이 같은지, Content type이 `application/json`인지, 중간 프록시가 본문을 바꾸지 않는지 |
| 웹훅이 404 | Payload URL 경로가 `/webhook`인지 |
| 413 | 페이로드가 2 MiB 초과(대형 PR 이벤트 등). 이벤트 종류를 줄이거나 `MAX_BODY_BYTES`를 조정 |
| 모델 호출이 429 | `python3 reviewer.py --check-limits`로 `free_model_daily_requests.remaining` 확인. `Retry-After` 존중, 일일 한도 소진 시 다음 UTC 날짜까지 대기 |
| 리뷰가 안 올라옴 | 30초 디바운스 대기 중인지, `GITHUB_TOKEN` 권한(Issues write 또는 Pull requests write)과 대상 저장소 범위가 맞는지, 컨테이너 로그 확인 |
| 게시 후 응답이 `ignored: self_loop` | 정상이다. 리뷰어 코멘트가 만든 후속 이벤트를 차단한 것 |
| 컨테이너 재시작 후 상태 | `./state` 볼륨이 `/data`로 마운트됐는지 확인 |

## 재현 체크리스트(공통)

- [ ] `python3 test_reviewer.py -v` 통과
- [ ] `bash -n scaffold.sh` 통과, `bash scaffold.sh --dry-run` 종료 코드 0
- [ ] 로컬 `--replay fixtures/sample-issue-comment.json --dry-run`에서 실제 `data.model`과 `agent: openrouter` 포맷 확인
- [ ] `--replay fixtures/sample-self-loop.json --dry-run`에서 `ignored: self_loop`, 호출 0회 확인
- [ ] `docker compose config`로 compose 문법 확인(배포 환경에서)
- [ ] `/healthz` 200 확인
- [ ] GitHub Webhook Recent Deliveries에서 `202 queued` 확인, 잠시 뒤 코멘트 게시·모델 표기 확인
- [ ] 게시된 코멘트로 생긴 후속 전달이 `200 ignored(self_loop)`인지 확인
