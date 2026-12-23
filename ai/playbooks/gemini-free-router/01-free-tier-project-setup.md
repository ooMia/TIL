# 01. Gemini 무료 티어 전용 GCP 프로젝트 분리

목표: **결제(청구) 계정을 연결하지 않은 Gemini API Free Tier 프로젝트**를 따로 만들어, 라우터가 `429` 무료 한도 안에서만 동작하게 한다. 유료 프로젝트와 섞으면 Prepay 크레딧이 0이 되는 순간 `429` 대신 `402 Payment Required` 가 떠서 폴백이 막히므로 반드시 분리한다.

## 공식 문서에서 확인한 사실

1. **한도는 프로젝트 단위이며 RPD는 태평양 자정에 리셋된다.**
   - 한도는 요청/분(RPM), 입력 토큰/분(TPM), 요청/일(RPD)로 측정되고, API 키가 아니라 **프로젝트**에 적용된다.
   - "Requests per day (RPD) quotas reset at midnight Pacific time."
   - 출처: [Gemini API Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)
2. **모델별 한도는 프로젝트·계정 상태에 따라 달라지고 보장되지 않는다.**
   - 공개 문서의 모델별 표 외에, 실제 프로젝트의 RPM/TPM/RPD와 사용량은 Google AI Studio의 Rate limits·Usage 화면에서 확인한다.
   - 출처: [Rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [AI Studio Rate limits](https://aistudio.google.com/rate-limit), [AI Studio Usage](https://aistudio.google.com/usage)
3. **Free 티어는 무료지만 일부 모델만 제공한다.**
   - Pricing 문서의 Free Tier 열에 `Free of charge` 로 표시된 모델만 무료다. 예: `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.5-flash`.
   - **2026-12-22 직접 호출 실측**: `gemini-2.5-flash` 는 신규 사용자에게 `HTTP 404` 와 함께 `"This model models/gemini-2.5-flash is no longer available to new users. Please update your code to use models/gemini-3.5-flash-lite for the latest features and improvements."` 안내를 반환하므로 기본 체인에서 제외했다. `gemini-3.5-flash-lite` 와 `gemini-3.1-flash-lite` 는 `200 OK`(5토큰 응답)를 확인했고, `gemini-3.5-flash` 는 실측 시 일시 `503 UNAVAILABLE`(high demand)이어서 보조 후순위로 두었다.
   - 모델 ID·무료 제공 여부·폐기 일정은 바뀔 수 있으므로 [Pricing](https://ai.google.dev/gemini-api/docs/pricing)와 [Deprecations](https://ai.google.dev/gemini-api/docs/deprecations)에서 주기적으로 확인한다. 라우터 코드에는 모델명을 하드코딩하지 않고 `MODELS_CHAIN` 설정으로 분리했다.
4. **사용 등급은 청구 계정 단위로 결정된다.**
   - Free: 활성 프로젝트 또는 무료 체험(일부 프로젝트는 검증 필요), 청구 계정 연결 없음
   - Tier 1: 청구 설정 + 최소 Prepay 구매(보통 $5) 또는 Postpay 청구 계정 연결
   - 출처: [Rate limits — Usage tiers](https://ai.google.dev/gemini-api/docs/rate-limits#usage-tiers), [Billing](https://ai.google.dev/gemini-api/docs/billing)
5. **Prepay 잔액이 0이면 연결된 모든 프로젝트의 모든 키가 동시에 멈춘다(402).**
   - "When your Prepay credit balance on the billing account hits $0, all API keys in all projects linked to that billing account will stop working simultaneously. Requests then fail with an HTTP 402 Payment Required error until you add credits."
   - 공식 오류 표에도 `payment_required`(402): "Your Prepay credit balance is depleted. Add credits to your billing account, or turn on auto-reload. Don't retry: the request won't succeed until credits are added." 라고 적혀 있다.
   - 출처: [Gemini API Billing — Prepay](https://ai.google.dev/gemini-api/docs/billing#prepay), [API errors](https://ai.google.dev/gemini-api/docs/api-errors)
   - **왜 Tier 1에서 429 전환이 안 되는가**: 유료 Tier 1 프로젝트는 Prepay 잔액이 0이 되면 무료 한도로 자동 전환되는 것이 아니라 `402` 로 거부된다. 반대로 청구 계정을 연결하지 않은 프로젝트는 Free 티어로 남아 한도를 넘으면 `429` 를 반환하고 자동 과금하지 않는다. 그래서 라우터용 프로젝트는 절대 "Set up billing" 을 누르지 않고, 유료 프로젝트와 다른 프로젝트로 둔다.
6. **API 키는 프로젝트에 속하고, 2026-05-28부터 AI Studio 신규 키는 auth key로 생성된다.**
   - 표준 키는 프로젝트에 연결되지만 호출자를 식별하지 못한다. 제한 없는(unrestricted) 표준 키는 Gemini API가 거부한다.
   - auth key는 서비스 계정에 묶여 권한이 좁고 유출 시 빠르게 차단된다. 새 auth key는 활성화까지 최대 1분이 걸릴 수 있고, 그 전 호출은 `401 UNAUTHENTICATED` 가 날 수 있다.
   - 출처: [Using Gemini API keys](https://ai.google.dev/gemini-api/docs/api-key)

## 절차

### 1. Free 티어 프로젝트 준비

1. [Google AI Studio](https://aistudio.google.com/)에 로그인한다.
2. 왼쪽 패널 **Dashboard → Projects** 에서 프로젝트 목록과 **Billing Tier** 열을 확인한다.
   - 신규 사용자는 약관 동의 후 기본 프로젝트와 API 키가 자동 생성된다. 이 프로젝트를 그대로 써도 된다.
   - 기존 Google Cloud 계정이 있으면 자동 생성되지 않으므로 **Import projects** 로 원하는 프로젝트를 가져오거나, AI Studio에서 새 프로젝트를 만든다(AI Studio 생성 한도: 프로젝트 10개 생성 / 50개 가져오기).
   - Google Cloud 콘솔에서 만든 프로젝트나 가져온 프로젝트는 Free 티어 사용 전에 **프로젝트 검증**이 필요할 수 있다.
   - **GCP 콘솔 새 프로젝트의 결제 자동 연결 주의(2026-12-22 실측)**: GCP 콘솔에서 새 프로젝트(예: `gemini-free-router`, 프로젝트 번호 `<GCP_PROJECT_NUMBER>`)를 만들면 기본 결제 계정이 자동으로 연결될 수 있다. 이 상태로 API 키를 발급하면 유료 과금 위험이 생긴다. **결제 → 프로젝트 → 결제 사용 중지**를 눌러 결제 미연결로 전환한 뒤,
     1. Google AI Studio에서 그 프로젝트를 **Import projects** 로 가져온다.
     2. Projects 화면에서 **`Free tier`** 또는 **`Set up billing`** 표시를 확인한다(결제가 연결된 프로젝트에는 유료 티어가 표시된다).
     3. 그 확인 후 API 키를 발급한다.
3. 이 프로젝트의 Billing Tier가 **Free** 인지 확인한다. **Set up billing** 이 보이더라도 누르지 않는다. 라우터용 프로젝트에는 청구 계정을 연결하지 않는다.

### 2. API 키 발급·보관

1. [AI Studio API Keys](https://aistudio.google.com/apikey) 에서 **Create API key** 로 위 Free 프로젝트를 선택해 키를 만든다.
2. 키가 `Unrestricted` 로 표시되면 **Add restrictions → Restrict to Gemini API only** 로 제한한다. 표준 키를 계속 쓸 경우 Gemini API 전용 제한이 필요하다.
3. 키 값은 저장소에 커밋하지 않고 `.env`(권한 `600`)나 비밀 금고에만 둔다. `.env.example` 은 플레이스홀더만 유지한다.
4. 키 유출이 의심되면 새 키를 먼저 만들어 배포하고, 정상 동작을 확인한 뒤 기존 키를 비활성화·삭제한다.

### 3. 라우터 설정

`.env` 예시(값은 셸·금고에서만 주입):

```bash
ROUTER_BEARER_TOKEN=<임의의 긴 라우터 토큰>
GEMINI_API_KEY=<Free 티어 프로젝트 API 키>
# 2026-12-22 실측 기준 기본 체인. gemini-2.5-flash 는 신규 사용자에게 404 이므로 넣지 않는다.
# MODELS_CHAIN 을 비우면 router.py 가 같은 순서의 DEFAULT_MODELS_CHAIN 을 쓴다.
MODELS_CHAIN=gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.5-flash
STATE_PATH=/data/state.json        # 볼륨과 함께 쓰면 재시작 후에도 쿨다운 유지
```

- 체인은 "빠르고 저렴한 Lite 모델을 앞에, 더 성능 높은 모델을 뒤에" 두는 식으로 프로젝트 한도와 용도에 맞게 정한다.
- Cloudflare AI Gateway를 앞단에 둘 경우 [02-cf-ai-gateway-hybrid.md](02-cf-ai-gateway-hybrid.md) 의 `CF_AI_GATEWAY_BASE_URL`·BYOK 설정을 함께 본다.

### 4. 직접 호출로 Free 프로젝트 확인

```bash
# 셸 환경변수로만 키를 넘긴다 (명령 기록·파일에 키를 남기지 않는다)
MODEL="gemini-3.5-flash-lite"                                # §3에서 정한 Free 티어 모델 ID
GEMINI_API_KEY="<Free 티어 프로젝트 API 키>"               # 실제 값은 vault·셸에서만 주입
curl -sS "https://generativelanguage.googleapis.com/v1beta/models/${MODEL}:generateContent" \
  -H "x-goog-api-key: ${GEMINI_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"contents":[{"role":"user","parts":[{"text":"ping"}]}]}'
```

정상이면 `candidates` 가 온다. 키를 방금 만든 auth key라면 최대 1분 뒤 다시 시도한다.

### 5. 라우터 경유 확인

```bash
ROUTER_BEARER_TOKEN="<ROUTER_BEARER_TOKEN>"   # 실제 값은 vault·셸에서만 주입
curl -sS http://127.0.0.1:8080/v1/chat/completions \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"auto","messages":[{"role":"user","content":"ping"}]}'

curl -sS http://127.0.0.1:8080/status \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN"
```

응답 헤더 `X-Router-Provider: gemini`, `X-Router-Model`, `X-Router-Fallbacks`, `X-Router-Gateway` 를 확인하고, `/status` 의 `models` 에서 모델별 쿨다운·카운터를 본다.

## 문제 해결

| 증상 | 원인·확인 | 대응 |
| --- | --- | --- |
| `429` + `quotaId` 에 `PerDay` | 해당 프로젝트·모델의 RPD 소진 | 라우터는 다음 태평양 자정까지 쿨다운. 다른 모델/OpenRouter 폴백 사용. 한도는 [AI Studio Rate limits](https://aistudio.google.com/rate-limit)에서 확인 |
| `429` + `PerMinute` 또는 TPM | 분당 요청·입력 토큰 한도 | 라우터가 `retryDelay`(기본 60초) 만큼 쿨다운 후 다음 요청에서 재시도 |
| `402 Payment Required` | 유료 프로젝트 키가 섞였거나 Prepay 잔액 0 | 라우터가 프로바이더를 격리하고 폴백. 이 프로젝트가 Free 티어가 맞는지 **Billing Tier** 확인. 라우터용 프로젝트에 청구 계정을 연결하지 않는다 |
| `403 PERMISSION_DENIED` | 프로젝트 검증 필요·제한·키 권한 | 프로젝트 상태·검증·키 제한 확인. 401/403은 라우터가 재시도·폴백 없이 반환한다 |
| `404` 모델 없음 | 모델 ID 오타·폐기·Free 미제공. 예: `gemini-2.5-flash` 는 신규 사용자에게 `no longer available to new users` 안내와 함께 404를 반환한다 | [Pricing](https://ai.google.dev/gemini-api/docs/pricing)·[Deprecations](https://ai.google.dev/gemini-api/docs/deprecations) 확인 후 `MODELS_CHAIN` 수정. 라우터는 404를 받으면 해당 모델을 건너뛰고 다음 후보로 넘어간다 |
| `401 UNAUTHENTICATED` (직후) | 새 auth key 활성화 지연(최대 1분) | 잠시 뒤 재시도 |
| 한도 표시가 이상함 | 대시보드 지표는 지연될 수 있음 | Usage·Rate limits 화면에서 프로젝트로 필터해 확인 |

## 체크리스트

- [ ] 라우터 전용 프로젝트의 Billing Tier가 **Free** 이고 청구 계정이 연결되지 않았다(GCP 콘솔 생성 후 자동 연결된 결제는 `결제 → 프로젝트 → 결제 사용 중지`로 해제했다)
- [ ] 유료 프로젝트·유료 키와 분리되어 있다(다른 프로젝트 ID, 다른 키)
- [ ] API 키가 Gemini API 전용으로 제한되었고 저장소에 평문이 없다
- [ ] `MODELS_CHAIN` 이 실측으로 동작한 Free Tier 모델 ID(`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`)로 채워졌고, AI Studio Rate limits에서 프로젝트별 한도를 확인했다
- [ ] 직접 호출과 라우터 경유 호출이 모두 `200` 이고 `/status` 에 누수 없이 상태가 표시된다
- [ ] 첫 `429` 발생 시 `/status` 에 `cooldown.kind` 와 태평양 자정 리셋 기준이 기록된다

## 참고 공식 문서

- <https://ai.google.dev/gemini-api/docs/rate-limits>
- <https://ai.google.dev/gemini-api/docs/pricing>
- <https://ai.google.dev/gemini-api/docs/api-key>
- <https://ai.google.dev/gemini-api/docs/billing>
- <https://ai.google.dev/gemini-api/docs/api-errors>
- <https://ai.google.dev/gemini-api/docs/openai>
- <https://ai.google.dev/gemini-api/docs/deprecations>
- <https://aistudio.google.com/rate-limit>
- <https://aistudio.google.com/usage>
