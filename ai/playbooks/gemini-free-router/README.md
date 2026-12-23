# Gemini 무료 티어 라우터 (Docker · Cloudflare AI Gateway 하이브리드)

결제 미연결 **Gemini API Free Tier** 프로젝트의 모델 체인을 OpenAI 호환 API로 감싸고, 모델별 `429` 쿨다운을 정밀하게 추적하는 초경량 라우터다. 앞단에는 **Cloudflare AI Gateway(무료 플랜)** 를 두어 캐시·로그·대시보드 집계·BYOK를 얻고, 뒤단 라우터는 **Python 3.12 표준 라이브러리만** 사용해 컨테이너를 수십 MB·빌드 수 초 규모로 유지한다.

- **의존성 0개**: `router.py`는 표준 라이브러리만 사용한다(pip 설치 없음, `python:3.12-slim`).
- **정밀 쿨다운**: `429 RESOURCE_EXHAUSTED` 본문의 `quotaId`·`RetryInfo.retryDelay`·`PerDay`/`PerMinute`를 분석한다.
  - `PerDay`/`RPD` → 다음 **태평양 시간 자정(`America/Los_Angeles` 00:00)** 까지 쿨다운
  - `PerMinute`/`RPM`/`TPM` → `retryDelay`(없으면 60초) 동안 쿨다운
- **402 격리**: Prepay 크레딧 고갈 등 `402 Payment Required` 는 재시도해도 성공하지 않으므로(공식 오류 문서) 해당 프로바이더를 격리하고 즉시 `openrouter/free` 폴백으로 넘긴다.
- **상태 영속화**: `STATE_PATH` 에 쿨다운·격리·카운터를 원자적으로 저장해 재시작해도 RPD 소진을 기억한다.
- **비밀값 0건**: 이 폴더에는 실제 API 키·토큰 값이 없다. `/status`·`/llms.txt`·오류 응답·`state.json` 어디에도 키 평문을 내보내지 않고, 오류 메시지에서는 설정된 비밀값을 `[redacted]` 로 가린다.

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점: 흐름도, API 계약, 정책, 환경변수, 실행·검증 체크리스트 |
| [`01-free-tier-project-setup.md`](01-free-tier-project-setup.md) | 결제 미연결 Free Tier GCP 프로젝트 분리, API 키 발급, Prepay 402 함정과 공식 근거 |
| [`02-cf-ai-gateway-hybrid.md`](02-cf-ai-gateway-hybrid.md) | Cloudflare AI Gateway(무료) 앞단 연결: 인증 토큰, BYOK, 캐시, 로그, 경유 URL 조합 |
| `router.py` | OpenAI 호환 HTTP 서버·Gemini 변환·429 분석·폴백·상태 저장 본체(표준 라이브러리만) |
| `test_router.py` | 실제 TCP mock 업스트림과 라우터 서버를 띄우는 `unittest` 통합·단위 테스트 |
| `Dockerfile` | `python:3.12-slim`, 비루트 사용자(`uid 10001`), `HEALTHCHECK /health` |
| `docker-compose.yml` | `mem_limit: 128m`, `restart: unless-stopped`, `./state:/data` 볼륨, `127.0.0.1` 바인딩 |
| `.env.example` | 환경변수 플레이스홀더만(비밀값 0건) |
| `.gitignore` | `__pycache__/`, `state/`, `.env` 제외 |

## 전체 흐름

```mermaid
flowchart TD
    C[OpenAI 호환 클라이언트] -->|Authorization: Bearer<br/>POST /v1/chat/completions| R[Gemini Free Router<br/>Docker · 표준 라이브러리]
    R --> S{모델 체인 순회<br/>쿨다운·격리 확인}
    S -->|쿨다운 중| S
    S -->|Gemini 모델| G[Gemini generateContent<br/>직접 또는 CF AI Gateway<br/>/google-ai-studio 경유]
    G -->|200| OK[OpenAI 형식 변환<br/>X-Router-* 헤더]
    G -->|429 PerMinute| CD1[retryDelay/60초 쿨다운<br/>다음 모델로]
    G -->|429 PerDay| CD2[태평양 자정까지 쿨다운<br/>다음 모델로]
    G -->|402| Q[프로바이더 격리<br/>곧바로 폴백]
    G -->|400 / 401 / 403| RET[재시도·폴백 없이 즉시 반환]
    G -->|404 / 5xx / 네트워크| NEXT[다음 후보로]
    CD1 --> NEXT
    CD2 --> NEXT
    Q --> NEXT
    NEXT --> O[openrouter/free<br/>직접 또는 CF AI Gateway<br/>/openrouter 경유]
    O -->|200| OK2[응답 model 을 X-Upstream-Model 로 표기]
    O -->|429/5xx| ERR[429 + Retry-After 또는 5xx]
```

텍스트 요약:

```text
클라이언트
  -> POST /v1/chat/completions (Bearer 인증)
  -> model=auto|gemini-free 이면 MODELS_CHAIN 순회, 명시 모델이면 체인 포함을 확인한 뒤 그 모델을 먼저 시도
  -> 모델별 cooldown_until 확인 (활성 쿨다운이면 업스트림 호출 없이 건너뜀)
  -> Gemini 호출: {GEMINI_API_BASE 또는 CF gateway}/.../{model}:generateContent
       - 200: OpenAI Chat Completions 형식으로 변환해 반환
       - 429: PerDay/RPD -> 다음 America/Los_Angeles 자정까지, 그 외 -> retryDelay(기본 60s)
       - 402: 프로바이더 격리(기본 300s) 후 즉시 다음 후보/OpenRouter 로
       - 400/401/403: 즉시 반환(폴백 없음), 404: 다음 모델로 스킵
  -> Gemini 체인 소진 시 OpenRouter 가 설정되어 있으면 openrouter/free 호출
       - 응답의 실제 model 을 body.model 과 X-Upstream-Model 헤더로 그대로 노출
  -> 상태 변경 시 STATE_PATH 에 원자적 저장 (재시작 후에도 쿨다운 유지)
```

## API 계약

| 메서드·경로 | 인증 | 설명 |
| --- | --- | --- |
| `POST /v1/chat/completions` | Bearer | OpenAI 호환 채팅 완료. `model: "auto"`/`"gemini-free"` 또는 `MODELS_CHAIN` 안의 명시적 모델명(체인 밖은 `400`). 비스트리밍 텍스트 채팅만 지원(`stream: true`, `tools` 는 `400`) |
| `GET /v1/models` | Bearer | `auto`·`gemini-free` 별칭 + 활성 체인 모델 목록 + 현재 쿨다운·격리 여부 |
| `GET /health` | 없음 | 무인증 헬스체크 `200` (`{"status":"ok"}`) |
| `GET /status` | Bearer | 모델별 상태, 남은 쿨다운 초, 리셋 기준 시각, 성공/429 등 카운터, 게이트웨이 모드. 키 평문 미노출 |
| `GET /llms.txt` | 없음 | `200 text/plain; charset=utf-8` 에이전트 진입 안내 |

인증은 모든 보호 경로에서 `Authorization: Bearer <ROUTER_BEARER_TOKEN>` 이고, `hmac.compare_digest` 로 상수 시간 비교한다. 누락·형식 오류·불일치는 `401` + `WWW-Authenticate: Bearer` 다.

### 요청 처리 규칙

| 업스트림 응답 | 라우터 동작 |
| --- | --- |
| `200` | OpenAI 형식으로 변환해 반환(Gemini) 또는 그대로 반환(OpenRouter, `model` 은 실제 선택 모델) |
| `429` + `PerDay`/`RPD`/`quota_exceeded` | 다음 태평양 시간 자정(`America/Los_Angeles`)까지 해당 모델 쿨다운 |
| `429` + `PerMinute`/`RPM`/`TPM`/`rate_limit_exceeded` | `RetryInfo.retryDelay`(protobuf duration) 또는 메시지 `Please retry in Xs` 또는 `Retry-After` 초만큼 쿨다운, 없으면 60초. 다음 모델로 자동 전환 |
| `402` | 해당 프로바이더 격리(`PROVIDER_QUARANTINE_SECONDS`, 기본 300초) + 경고 로그 + 즉시 다음 폴백 |
| `400` | 클라이언트 오류로 보고 재시도·폴백 없이 즉시 반환 |
| `401` / `403` | 인증·권한 오류이므로 재시도·폴백 없이 즉시 반환 |
| `404` | 모델 미지원으로 보고 선택적 스킵 후 다음 모델 |
| `5xx` / 네트워크 오류 | 같은 모델을 재시도하지 않고 다음 후보로 |
| 모든 후보 소진 | 429 쿨다운이 남아 있으면 `429` + `Retry-After`, 402 격리뿐이면 `503` + `Retry-After`, 전부 404면 `404`, 그 외 `502` |

### 응답 투명성 헤더

| 헤더 | 값 |
| --- | --- |
| `X-Router-Provider` | `gemini` 또는 `openrouter` |
| `X-Router-Model` | 체인에서 사용한 모델 ID (OpenRouter 폴백이면 `openrouter/free`) |
| `X-Router-Fallbacks` | 이 응답 전에 건너뛰거나 실패한 업스트림 후보 수(정수) |
| `X-Router-Gateway` | `cf`(Cloudflare AI Gateway 경유) 또는 `direct` |
| `X-Router-Cache` | Cloudflare AI Gateway가 응답한 `cf-aig-cache-status` 값(`HIT`/`MISS`). 미경유·헤더 없음이면 생략 |
| `X-Upstream-Model` | 업스트림 응답이 보고한 실제 모델(Gemini `modelVersion`, OpenRouter `model`) |

### 모델 선택

- `model: "auto"` 또는 `"gemini-free"` → `MODELS_CHAIN` 순서대로 사용, 마지막에 `openrouter/free`(설정 시)
- `MODELS_CHAIN` 미설정 + Gemini 접근 가능(`GEMINI_API_KEY` 또는 `CF_AI_GATEWAY_BASE_URL`) → 기본 체인 `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `gemini-3.5-flash` 사용
- 명시적 Gemini 모델 ID(예: `gemini-3.5-flash-lite`) → `MODELS_CHAIN` 에 포함된 경우에만 그 모델을 먼저 시도하고, 실패 시 나머지 체인 → OpenRouter 폴백. 체인 밖 모델은 업스트림 호출 없이 `400`(`model is not in MODELS_CHAIN`)
- `model: "openrouter/free"` → OpenRouter만 직접 호출(설정된 경우)

## 환경변수

값은 저장소 밖(`.env`, `chmod 600`, 비밀 금고 등)에만 둔다. `.env.example` 에는 플레이스홀더만 있다.

| 변수명 | 기본값 | 민감도 | 설명 |
| --- | --- | --- | --- |
| `ROUTER_BEARER_TOKEN` | (필수) | 높음 | 클라이언트 인증 Bearer 토큰. 없으면 시작 거부 |
| `MODELS_CHAIN` | 기본 체인 (아래) | 낮음 | Gemini 모델 체인. 콤마 목록 또는 JSON 배열(문자열/`{"model": ...}`). 미설정 시 Gemini 접근이 가능하면 `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `gemini-3.5-flash` 기본 체인을 쓴다. `gemini-2.5-flash` 는 신규 사용자 404 이므로 넣지 않는다 |
| `GEMINI_API_KEY` | — | 높음 | Gemini API 키. 직접 호출 시 필수. CF AI Gateway BYOK 사용 시 비워 둔다 |
| `OPENROUTER_API_KEY` | — | 높음 | 설정 시 `openrouter/free` 최후 폴백 활성화. CF BYOK 로 보관하면 비우고 `OPENROUTER_BYOK=1` |
| `OPENROUTER_BYOK` | `0` | 낮음 | CF AI Gateway에 OpenRouter 키를 BYOK로 보관한 경우 `1`. `CF_AI_GATEWAY_BASE_URL` 필요 |
| `CF_AI_GATEWAY_BASE_URL` | — | 낮음 | `https://gateway.ai.cloudflare.com/v1/{account_id}/{gateway_id}` (뒤에 `/google-ai-studio`, `/openrouter` 를 붙인다) |
| `CF_AIG_TOKEN` | — | 높음 | Cloudflare 인증 Gateway 토큰. `cf-aig-authorization: Bearer <값>` 로 전송. 별칭 `CF_AI_GATEWAY_TOKEN`·`CF_AIG_AUTHORIZATION` 도 인식(우선순위 `CF_AIG_TOKEN` > 별칭, `Bearer ` 접두사 제거). 토큰 없으면 인증된 Gateway가 `401`(`internalCode: 2009`)을 반환 |
| `CF_AIG_CACHE_TTL` | — | 낮음 | 요청별 캐시 TTL(초, 최소 60). 보내면 `cf-aig-cache-ttl` 헤더 부착 |
| `STATE_PATH` | — | 낮음 | 상태 JSON 경로(예: `/data/state.json`). 비우면 메모리 전용 |
| `UPSTREAM_TIMEOUT` | `120` | 낮음 | 업스트림 요청 타임아웃(초) |
| `PROVIDER_QUARANTINE_SECONDS` | `300` | 낮음 | `402` 수신 시 프로바이더 격리 시간(초) |
| `MAX_BODY_BYTES` | `10485760` | 낮음 | 요청 본문 최대 크기(바이트) |
| `ROUTER_HOST` / `ROUTER_PORT` | `127.0.0.1` / `8080` | 낮음 | 바인딩 주소·포트(Docker 이미지 기본 `0.0.0.0`) |
| `ROUTER_LOG_LEVEL` | `INFO` | 낮음 | 로그 레벨 |
| `GEMINI_API_BASE` | `https://generativelanguage.googleapis.com` | 낮음 | 테스트용 업스트림 base 재정의 |
| `GEMINI_API_VERSION` | `v1beta` | 낮음 | Gemini REST 버전 |
| `OPENROUTER_API_BASE` | `https://openrouter.ai/api/v1` | 낮음 | OpenRouter base 재정의(테스트용) |

## 빠른 시작

### 로컬에서 직접 실행

```bash
cd ai/playbooks/gemini-free-router
cp .env.example .env
chmod 600 .env
# .env 에 ROUTER_BEARER_TOKEN, MODELS_CHAIN, GEMINI_API_KEY 등을 채운다 (값은 셸·금고에서만)

set -a; . ./.env; set +a
python3 router.py --host 127.0.0.1 --port 8080

# 다른 터미널에서
curl -sS http://127.0.0.1:8080/health
curl -sS http://127.0.0.1:8080/llms.txt | head -20
curl -sS http://127.0.0.1:8080/v1/models \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN"
curl -sS http://127.0.0.1:8080/v1/chat/completions \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"auto","messages":[{"role":"user","content":"안녕하세요"}]}'
curl -sS http://127.0.0.1:8080/status \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN"
```

### Docker Compose

```bash
cd ai/playbooks/gemini-free-router
cp .env.example .env
chmod 600 .env
# .env 편집 후. 컨테이너는 uid 10001 로 실행되므로 상태 디렉터리 소유자를 맞춘다(안 하면 state.json 저장이 Permission denied 로 조용히 실패).
mkdir -p state && sudo chown 10001:10001 state
docker compose up -d --build
curl -sf http://127.0.0.1:8080/health
docker compose logs -f gemini-free-router
```

`docker-compose.yml` 는 `mem_limit: 128m`, `restart: unless-stopped`, `./state:/data` 볼륨(`STATE_PATH=/data/state.json`), `127.0.0.1:8080:8080` 바인딩을 사용한다. 외부에 공개해야 하면 인증 리버스 프록시나 터널 뒤에 둔다.

## 테스트와 검증

```bash
cd ai/playbooks/gemini-free-router

# 단위·통합 테스트 (실제 TCP mock 업스트림 + 라우터 서버)
python3 test_router.py -v

# 문법 검사
python3 -m py_compile router.py test_router.py

# 비밀값 스캔 (0건이어야 한다)
grep -RInE 'sk-[A-Za-z0-9_-]{16,}|sk-or-v1-[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' . || echo "0 matches"

# 저장소 공통 검사
bash ai/scripts/check-allowed-paths.sh origin/main
bash ai/tests/run.sh
```

테스트가 검증하는 항목:

- 정상 `200` 응답 + `X-Router-*`·`X-Upstream-Model` 헤더 + OpenAI↔Gemini 요청·응답 변환
- `429 PerMinute` → `retryDelay`(7.5초)·기본 60초 쿨다운 후 다음 모델 자동 전환, 쿨다운 중 스킵, 경과 후 복귀
- `429 PerDay` → 다음 태평양 자정까지 쿨다운 + DST(3월/11월 전환일) 포함 `ZoneInfo("America/Los_Angeles")` 계산, `tzdata` 없는 환경용 순수 Python 폴백 동등성
- `state.json` 재시작 후 쿨다운 유지, 손상된 상태 파일 허용, 비밀값 미포함
- `402` 수신 시 프로바이더 즉시 격리 + `openrouter/free` 폴백 전환 + 경고 로그, 격리 중 스킵, 격리 만료 후 재시도
- `400` 즉시 반환(재시도·폴백 없음), 오류 메시지 비밀값 마스킹, `401`/`403` 즉시 반환, `404`·`5xx`·네트워크 오류 다음 후보 스킵
- 무인증 `401`, `/health` `200`, `/llms.txt` `200 text/plain; charset=utf-8`, `/v1/models`·`/status` 내용과 비밀값 비노출
- `CF_AI_GATEWAY_BASE_URL` 경유 URL 조합(`/google-ai-studio/...`, `/openrouter/chat/completions`), `cf-aig-authorization`·`cf-aig-cache-ttl` 헤더, BYOK(키 헤더 생략)와 키 전달 모드
- 업스트림 요청의 명시적 `User-Agent`(`gemini-free-router/1.0.0`, Cloudflare Error 1010 방지) — 직접 Gemini·OpenRouter·Gateway 경유 모두
- 토큰 별칭(`CF_AI_GATEWAY_TOKEN`·`CF_AIG_AUTHORIZATION`)·`Bearer ` 접두사 정규화, 토큰 미설정 시 `cf-aig-authorization` 생략
- 응답 캐시 헤더 `cf-aig-cache-status: MISS` → `HIT` 를 `X-Router-Cache` 로 전달하고 `cf-aig-cache-ttl: 300` 을 매번 보냄
- 기본 모델 체인이 `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` → `gemini-3.5-flash` 이고 퇴역 `gemini-2.5-flash` 를 포함하지 않음

## 2026-12-22 실측 확인 사항

- **기본 모델 체인**: `gemini-2.5-flash` 는 신규 사용자에게 `HTTP 404` 와 `no longer available to new users` 안내를 반환했다. `gemini-3.5-flash-lite` 와 `gemini-3.1-flash-lite` 는 직접 호출 `200 OK`(5토큰)를 확인했고, `gemini-3.5-flash` 는 실측 시 일시 `503 UNAVAILABLE`(high demand)이어서 보조 후순위로 두었다.
- **`User-Agent` 필수**: Cloudflare AI Gateway(`gateway.ai.cloudflare.com`)는 Python `urllib` 기본 `User-Agent` 요청을 `HTTP 403 error code: 1010` 으로 차단했다. 라우터는 모든 업스트림 요청에 `User-Agent: gemini-free-router/1.0.0` 을 보낸다.
- **인증된 Gateway**: 토큰 헤더 없이 호출하면 `HTTP 401`(`internalCode: 2009`, `Unauthorized`)가 반환됐다. `CF_AIG_TOKEN`(또는 별칭)이 있으면 `cf-aig-authorization: Bearer <token>` 을 보낸다. 응답 캐시 ON + `cf-aig-cache-ttl: 300` 에서 `cf-aig-cache-status: MISS` → `HIT`(둘 다 `200`, `GW_OK`)를 확인했다.
- **과금 방지 설정**: GCP 콘솔에서 새 프로젝트를 만들면 기본 결제 계정이 자동 연결될 수 있으므로 `결제 → 프로젝트 → 결제 사용 중지`로 해제한 뒤 AI Studio에 `Import projects` 하고 `Free tier`/`Set up billing` 표시를 확인한 후 키를 발급한다. Cloudflare AI Gateway의 Unified Billing(타사 제공자 통합 청구)은 OFF, 토큰은 `Individual AI Gateway Run` 최소 권한으로 발급한다. 자세한 절차는 [01](01-free-tier-project-setup.md)·[02](02-cf-ai-gateway-hybrid.md)에 있다.
- **미검증**: Docker CLI가 없는 작업 환경이라 `docker compose build`·`up` 은 실행하지 않았고, 라우터 프로세스에서 실제 자격 증명으로 종단 호출하는 테스트는 하지 않았다(위 실측은 직접 호출로 별도 확인).

## 보안·운영 메모

- **키 평문 미노출**: `/status` 는 키 설정 여부만 불리언으로 보여 준다. 응답 본문은 `redact()` 를 거쳐 설정된 토큰·키 문자열을 `[redacted]` 로 바꾼다. `state.json` 에는 모델 상태·쿨다운·카운터만 저장한다.
- **상수 시간 인증**: Bearer 비교는 `hmac.compare_digest` 를 사용한다.
- **프로바이더 격리**: `402` 는 Prepay 잔액 0 등으로 모든 키가 멈춘 상태다(공식 문서: "Don't retry"). 격리 시간 동안은 같은 프로바이더 모델을 호출하지 않아 불필요한 요청·로그를 만들지 않는다. 충전 후에는 격리 만료(기본 300초) 또는 상태 파일 초기화로 복구한다.
- **RPD 리셋**: Gemini 공식 문서는 RPD(일일 요청 수)가 태평양 시간 자정에 초기화된다고 명시한다. 라우터는 `PerDay` 응답을 받으면 `America/Los_Angeles` 기준 다음 자정까지 쿨다운을 저장한다. 시간대 데이터가 없는 slim 환경에서도 미국 DST 규칙 기반 순수 Python 계산으로 동작한다.
- **단일 인스턴스 가정**: 쿨다운·카운터는 프로세스 내부 잠금과 `state.json` 으로 관리한다. 여러 컨테이너를 동시에 띄워 같은 `state.json` 을 공유하는 구성은 지원하지 않는다.
- **한계**: 스트리밍(`stream: true`), 도구 호출(`tools`), 멀티모달 입력은 지원하지 않는다. 필요하면 별도 모듈로 확장한다.

## 공식 문서 근거

- Gemini API Rate limits(RPM/TPM/RPD, 프로젝트 단위, 태평양 자정 리셋): <https://ai.google.dev/gemini-api/docs/rate-limits>
- Gemini Developer API Pricing(Free Tier 제공 모델·무료 여부): <https://ai.google.dev/gemini-api/docs/pricing>
- Gemini API OpenAI compatibility(기본 `v1beta/openai` 경로·모델 예시): <https://ai.google.dev/gemini-api/docs/openai>
- Gemini API 키 관리(GCP 프로젝트, auth key, 제한): <https://ai.google.dev/gemini-api/docs/api-key>
- Gemini API Billing(Free/Prepay/Postpay, Prepay 잔액 0 시 `402`): <https://ai.google.dev/gemini-api/docs/billing>
- Gemini API Errors(`payment_required` 402 는 재시도 금지, 429 `rate_limit_exceeded`/`quota_exceeded`): <https://ai.google.dev/gemini-api/docs/api-errors>
- AI Studio Rate limits 대시보드(프로젝트별 실제 한도·사용량): <https://aistudio.google.com/rate-limit>
- Cloudflare AI Gateway Google AI Studio provider: <https://developers.cloudflare.com/ai-gateway/usage/providers/google-ai-studio/>
- Cloudflare AI Gateway OpenRouter provider: <https://developers.cloudflare.com/ai-gateway/usage/providers/openrouter/>
- Cloudflare AI Gateway Authenticated Gateway(`cf-aig-authorization`): <https://developers.cloudflare.com/ai-gateway/configuration/authentication/>
- Cloudflare AI Gateway BYOK(Provider Keys, 인증 헤더 제거): <https://developers.cloudflare.com/ai-gateway/configuration/bring-your-own-keys/>
- Cloudflare AI Gateway Caching(`cf-aig-cache-ttl`, 기본 비활성): <https://developers.cloudflare.com/ai-gateway/features/caching/>
- Cloudflare AI Gateway Logging(기본 활성, `cf-aig-collect-log`): <https://developers.cloudflare.com/ai-gateway/observability/logging/>
- Cloudflare AI Gateway Pricing·Limits(무료 플랜, 게이트웨이 10개, Legacy Logs 100,000): <https://developers.cloudflare.com/ai-gateway/reference/pricing/> · <https://developers.cloudflare.com/ai-gateway/reference/limits/>
- OpenRouter Free Models Router(`openrouter/free`, 응답 `model` 필드): <https://openrouter.ai/docs/guides/routing/routers/free-router>

## 재현 체크리스트

- [ ] `python3 test_router.py -v` → 36개 테스트 모두 통과
- [ ] `python3 -m py_compile router.py test_router.py` → 오류 없음
- [ ] 비밀값 스캔 → 0 matches
- [ ] `bash -n` 로 스크립트 대상 없음(이 플레이북은 Python·Docker·Markdown만 포함)
- [ ] `.env.example` 에 플레이스홀더만 있고 실제 키·토큰·계정 ID·호스트가 없음
- [ ] `docker compose config` → 문법 오류 없음(값 누락 경고만)
- [ ] `docker compose up -d --build` 후 `curl -sf http://127.0.0.1:8080/health` → `{"status":"ok",...}`
- [ ] `bash ai/scripts/check-allowed-paths.sh origin/main` → 모든 변경이 `ai/` 안
- [ ] `bash ai/tests/run.sh` → 기존 저장소 테스트 통과
