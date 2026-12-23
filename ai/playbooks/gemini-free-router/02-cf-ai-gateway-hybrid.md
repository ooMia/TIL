# 02. Cloudflare AI Gateway 하이브리드 앞단 연결

목표: 무료 플랜 **Cloudflare AI Gateway** 를 Gemini·OpenRouter 호출 앞단에 두어 **캐시·로그·대시보드 집계·BYOK** 를 얻으면서, 뒤단의 **초경량 Docker 라우터**는 모델별 `429` 쿨다운과 `openrouter/free` 폴백을 그대로 담당하게 한다.

```mermaid
flowchart LR
    C[클라이언트] -->|Bearer $ROUTER_BEARER_TOKEN| R[Gemini Free Router<br/>127.0.0.1:8080]
    R -->|/v1beta/models/{model}:generateContent<br/>x-goog-api-key 또는 BYOK| G[Cloudflare AI Gateway<br/>/google-ai-studio]
    R -->|/chat/completions<br/>Bearer 또는 BYOK| O[Cloudflare AI Gateway<br/>/openrouter]
    G --> GA[Google AI Studio<br/>Gemini API Free Tier]
    O --> OR[OpenRouter<br/>openrouter/free]
    G -.-> L[Gateway 로그·캐시·대시보드]
    O -.-> L
```

- Gateway는 **캐시 적중 시 업스트림 쿼터를 소비하지 않고** 응답을 돌려줄 수 있다(동일 요청·텍스트/이미지 한정).
- Gateway의 `429` 는 그대로 라우터로 전달되므로 라우터가 `PerDay`/`PerMinute`/`retryDelay` 를 분석해 쿨다운을 저장한다.
- Gateway는 무료 플랜에서도 핵심 기능(대시보드 분석, 캐시, 레이트리밋)을 제공한다. Unified Billing(크레딧 구매 5% 수수료)은 쓰지 않고 **프로바이더 키 전달 또는 BYOK** 만 사용한다.

## 공식 문서에서 확인한 사실

- AI Gateway는 모든 플랜에서 사용할 수 있고 대시보드 분석·캐시·레이트리밋 같은 핵심 기능은 무료다. 게이트웨이 한도는 무료 플랜 계정당 10개다.
  - 출처: [Pricing](https://developers.cloudflare.com/ai-gateway/reference/pricing/), [Limits](https://developers.cloudflare.com/ai-gateway/reference/limits/)
- **새 게이트웨이는 인증이 기본이며 한 번 켜면 끌 수 없다.** `gateway.ai.cloudflare.com` 의 프로바이더 네이티브 엔드포인트에는 `cf-aig-authorization: Bearer <CF_AIG_TOKEN>` 헤더를 쓴다.
  - 출처: [Authenticated Gateway](https://developers.cloudflare.com/ai-gateway/configuration/authentication/)
- Google AI Studio 프로바이더 base URL은 `https://gateway.ai.cloudflare.com/v1/{account_id}/{gateway_id}/google-ai-studio` 이고, 뒤에 `v1/models/{model}:{generative_ai_rest_resource}` 같은 경로를 붙인다.
  - 출처: [Google AI Studio provider](https://developers.cloudflare.com/ai-gateway/usage/providers/google-ai-studio/)
- OpenRouter 프로바이더는 `https://openrouter.ai/api/v1/chat/completions` 를 `https://gateway.ai.cloudflare.com/v1/{account_id}/{gateway_id}/openrouter/chat/completions` 로 바꿔 쓴다.
  - 출처: [OpenRouter provider](https://developers.cloudflare.com/ai-gateway/usage/providers/openrouter/)
- **BYOK(Store Keys)**: 게이트웨이 Provider Keys에 키를 저장한다. 요청에서 프로바이더 인증 헤더를 빼면 Gateway가 저장된 키를 대신 넣는다. 프로바이더 인증 헤더를 보내면 그 값이 그대로 전달되므로 플레이스홀더를 넣으면 인증 오류가 난다. BYOK도 `cf-aig-authorization` 은 필요하다. 기본 별칭은 `default` 다.
  - 출처: [BYOK (Store Keys)](https://developers.cloudflare.com/ai-gateway/configuration/bring-your-own-keys/)
- **캐시**: 기본 비활성. 대시보드 Settings → Cache Responses 로 켜거나 요청별 `cf-aig-cache-ttl`(최소 60초, 최대 1개월)로 켠다. 텍스트·이미지 응답의 완전히 동일한 요청만 캐시된다. 캐시 키는 프로바이더·엔드포인트·모델·프로바이더 인증 헤더·요청 본문 전체의 해시다. 응답 헤더 `cf-aig-cache-status` 가 `HIT`/`MISS` 를 표시한다.
  - 출처: [Caching](https://developers.cloudflare.com/ai-gateway/features/caching/)
- **로그**: 기본 활성. 2026-09-24 이후 첫 게이트웨이를 만든 계정은 Workers Logs 가격·보존 정책을 따르고, 그 전에 만든 계정은 Legacy Logs(Workers Free: 모든 게이트웨이 합계 100,000개 로그)를 쓴다. 요청별로 `cf-aig-collect-log`·`cf-aig-collect-log-payload` 헤더로 수집을 조정할 수 있다.
  - 출처: [Logging](https://developers.cloudflare.com/ai-gateway/observability/logging/)
- Unified Billing의 200 req/60s 제한과 5% 수수료는 **BYOK에는 적용되지 않는다**. 게이트웨이 기본 설정은 Authentication On, Log collection On, Caching Off(TTL 0), Rate limiting Off 이다.
  - 출처: [Limits](https://developers.cloudflare.com/ai-gateway/reference/limits/), [Manage gateways](https://developers.cloudflare.com/ai-gateway/configuration/manage-gateway/)

## 2026-12-22 실측 확인

- **`User-Agent` 헤더 필수**: Python `urllib` 기본 `User-Agent` 로 `gateway.ai.cloudflare.com` 을 호출하면 Cloudflare가 **`HTTP 403 error code: 1010`** 으로 차단했다. 라우터는 업스트림 요청에 항상 명시적 `User-Agent: gemini-free-router/1.0.0` 을 붙인다(`router.USER_AGENT`).
- **인증된 Gateway 토큰 헤더**: Authenticated Gateway 가 켜진 상태에서 토큰 헤더 없이 호출하면 **`HTTP 401` (`internalCode: 2009`, `"Unauthorized"`)** 가 반환됐다. 라우터는 `CF_AIG_TOKEN`(또는 별칭 `CF_AI_GATEWAY_TOKEN`·`CF_AIG_AUTHORIZATION`)이 있으면 `cf-aig-authorization: Bearer <token>` 을 보낸다.
- **응답 캐시 HIT**: 게이트웨이 응답 캐시 ON + 요청 헤더 `cf-aig-cache-ttl: 300` 상태에서 응답 헤더 `cf-aig-cache-status` 가 `MISS` → `HIT` 로 바뀌었고, 두 응답 모두 `200` 과 본문 `GW_OK` 를 반환했다. 라우터는 이 값을 클라이언트 응답 헤더 `X-Router-Cache` 로 전달한다.
- **과금·권한 설정 주의**: Cloudflare AI Gateway 의 **타사 제공자를 위한 통합 청구(Unified Billing)는 OFF** 로 두어 크레딧 차감을 막고, API 토큰은 **`Individual AI Gateway Run`** 최소 권한으로 발급한다.

## 1. 게이트웨이 만들기

1. [Cloudflare 대시보드](https://dash.cloudflare.com/) 로그인 → 계정 선택 → **AI → AI Gateway**.
2. **Create gateway** 로 이름(예: `gemini-free`)을 정해 만든다. 무료 플랜도 계정당 10개까지 만들 수 있다.
3. Settings에서 **Authenticated Gateway** 가 켜져 있는지 확인한다(새 게이트웨이는 기본 켜짐, 끌 수 없음).
4. **Settings → Create token for this gateway** 로 이 게이트웨이에만 동작하는 토큰을 만든다(권한: `Individual AI Gateway Run` 최소 권한). 또는 계정 전체 토큰을 쓴다. 토큰은 다시 표시되지 않으므로 비밀 금고에 보관하고 라우터의 `CF_AIG_TOKEN` 에 넣는다.
5. **Unified Billing(타사 제공자를 위한 통합 청구)은 OFF** 로 확인한다. 크레딧을 충전해 차감되는 경로를 막고 프로바이더 키 전달 또는 BYOK만 쓴다.
6. 대시보드에서 **Account ID**(`<CF_ACCOUNT_ID>` 플레이스홀더로만 문서에 적는다)와 게이트웨이 이름을 확인한다.

`CF_AI_GATEWAY_BASE_URL` 에는 프로바이더 경로를 빼고 아래까지만 적는다:

```text
https://gateway.ai.cloudflare.com/v1/<CF_ACCOUNT_ID>/<gateway_id>
```

라우터가 아래처럼 경로를 붙인다:

| 대상 | 라우터가 만드는 URL |
| --- | --- |
| Gemini | `{CF_AI_GATEWAY_BASE_URL}/google-ai-studio/{GEMINI_API_VERSION}/models/{model}:generateContent` (기본 `v1beta`) |
| OpenRouter | `{CF_AI_GATEWAY_BASE_URL}/openrouter/chat/completions` |

## 2. 프로바이더 키 전달 방식 두 가지

### A. 키 전달(pass-through) — 가장 단순

라우터 `.env` 에 `GEMINI_API_KEY`(와 필요 시 `OPENROUTER_API_KEY`)를 그대로 두고 `CF_AI_GATEWAY_BASE_URL`·`CF_AIG_TOKEN` 을 추가한다. 라우터는 각 요청에 `cf-aig-authorization` 과 프로바이더 인증 헤더(`x-goog-api-key` 또는 `Authorization: Bearer ...`)를 함께 보내고, Gateway는 프로바이더 헤더를 그대로 전달한다.

```bash
CF_AI_GATEWAY_BASE_URL=https://gateway.ai.cloudflare.com/v1/<CF_ACCOUNT_ID>/<gateway_id>
CF_AIG_TOKEN=<gateway-scoped-token>
# 별칭도 인식한다: CF_AI_GATEWAY_TOKEN 또는 CF_AIG_AUTHORIZATION (CF_AIG_TOKEN 우선)
GEMINI_API_KEY=<gemini-key>
OPENROUTER_API_KEY=<openrouter-key>
```

### B. BYOK — 키를 Cloudflare에 맡김

1. 대시보드 → 해당 게이트웨이 → **Provider Keys → Add API Key**.
2. 프로바이더로 **Google AI Studio** 를 골라 Free 티어 프로젝트의 Gemini 키를 저장한다. OpenRouter 폴백도 쓸 경우 **OpenRouter** 키도 추가한다. 별칭을 바꾸지 않으면 `default` 를 사용한다.
3. 라우터에서는 프로바이더 키를 **비워 둔다**:
   - Gemini BYOK: `GEMINI_API_KEY=`(빈 값). 라우터는 `x-goog-api-key` 헤더를 보내지 않는다.
   - OpenRouter BYOK: `OPENROUTER_API_KEY=`(빈 값) + `OPENROUTER_BYOK=1`. 라우터는 `Authorization` 헤더를 보내지 않고 폴백을 활성화한다.
   - 두 경우 모두 `CF_AIG_TOKEN` 은 계속 필요하다.

> 주의: BYOK를 쓰는 중에 프로바이더 인증 헤더를 함께 보내면 Gateway는 저장된 키 대신 그 헤더 값을 프로바이더에 전달한다. 플레이스홀더 문자열을 보내면 인증 오류가 난다.

## 3. 캐시 켜기

- 대시보드 **Settings → Cache Responses** 로 기본 캐시를 켜고 기본 TTL을 정하거나,
- 라우터 `.env` 에 `CF_AIG_CACHE_TTL=60` 이상(초)을 설정한다. 라우터가 업스트림 요청마다 `cf-aig-cache-ttl: <초>` 를 붙인다. 값이 없으면 헤더를 보내지 않는다.
- 완전히 동일한 요청(모델·요청 본문 동일)만 적중한다. 캐시 적중 시 Gemini 쿼터를 소비하지 않으므로, 반복 프롬프트가 있는 에이전트 호출에서 무료 RPD를 아낄 수 있다.
- 캐시 상태는 Cloudflare 대시보드 로그에서 `cf-aig-cache-status: HIT|MISS` 로 확인한다. 라우터는 업스트림 응답 헤더를 그대로 클라이언트에 전달하지 않고 `X-Router-*`·`X-Upstream-Model` 과, 게이트웨이가 `cf-aig-cache-status` 를 준 경우 `X-Router-Cache: HIT|MISS` 만 노출한다.
- 2026-12-22 실측: 응답 캐시 ON + `cf-aig-cache-ttl: 300` 에서 같은 요청 두 번이 `cf-aig-cache-status: MISS` → `HIT`, 둘 다 `200`(`GW_OK`)이었다.

## 4. 로그와 프라이버시

- 로그는 기본 켜져 있다. 새 게이트웨이(2026-09-24 이후 첫 생성)는 Workers Logs 가격·보존을 따르므로 대시보드에서 보존 기간을 확인한다.
- 로그에는 프롬프트·응답 본문이 포함될 수 있다. 민감한 대화라면 게이트웨이 Settings에서 로그 수집을 줄이거나, 요청별 `cf-aig-collect-log: false` / `cf-aig-collect-log-payload: false` 를 쓰는다. 현재 라우터는 이 두 헤더를 자동으로 보내지 않으므로, 필요하면 Gateway 기본 설정으로 조정하거나 라우터 확장으로 추가한다.
- 라우터 로그·`/status`·`state.json` 에는 API 키·베어러 토큰이 평문으로 남지 않는다.

## 5. 확인

```bash
ROUTER_BEARER_TOKEN="<ROUTER_BEARER_TOKEN>"   # 실제 값은 vault·셸에서만 주입
curl -sS http://127.0.0.1:8080/status \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN"
```

- `gateway.mode` 가 `"cf"` 인지 확인한다(미설정이면 `"direct"`).
- `auth.cf_aig_token_set` 이 `true` 인지, BYOK면 `auth.gemini_api_key_set` 이 `false` 인지 확인한다.
- 라우터로 채팅 요청을 보낸 뒤 응답 헤더 `X-Router-Gateway: cf` 를 확인한다.
- Cloudflare 대시보드 → AI Gateway → 해당 게이트웨이의 Logs/Analytics에서 요청·캐시 HIT/MISS·상태 코드를 확인한다.

```bash
ROUTER_BEARER_TOKEN="<ROUTER_BEARER_TOKEN>"   # 실제 값은 vault·셸에서만 주입
curl -sS http://127.0.0.1:8080/v1/chat/completions \
  -H "Authorization: Bearer $ROUTER_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"auto","messages":[{"role":"user","content":"ping"}]}'
```

## 6. 문제 해결

| 증상 | 확인·대응 |
| --- | --- |
| Gateway에서 `401` (`internalCode: 2009`, `Unauthorized`) | 인증된 Gateway 토큰 헤더가 빠졌다. `CF_AIG_TOKEN`(또는 `CF_AI_GATEWAY_TOKEN`·`CF_AIG_AUTHORIZATION`)이 비었거나 다른 게이트웨이 토큰인지 확인. provider-native 엔드포인트는 `Authorization` 이 아니라 `cf-aig-authorization: Bearer ...` 를 쓴다. 새 게이트웨이는 인증이 필수다 |
| Cloudflare `403 error code: 1010` | 업스트림 요청의 `User-Agent` 가 없거나 기본 `Python-urllib/...` 이다. 라우터는 항상 `User-Agent: gemini-free-router/1.0.0` 을 보내므로, 직접 호출 스크립트·프록시가 헤더를 지우지 않는지 확인한다 |
| 프로바이더 `401`/`403` | 키 전달 모드면 `GEMINI_API_KEY`/`OPENROUTER_API_KEY` 값 확인. BYOK면 프로바이더 키 헤더를 보내고 있지 않은지 확인(플레이스홀더 금지), Provider Keys의 상태(active·invalid) 확인 |
| 캐시가 적중하지 않음 | 캐시가 꺼져 있거나 TTL이 60초 미만인지 확인. 요청 본문·모델이 완전히 같은지 확인 |
| Cloudflare 로그가 안 보임 | 새 게이트웨이는 Workers Logs 정책을 따른다. 대시보드의 로그 보존을 확인하고, 요청별 `cf-aig-collect-log` 로 꺼져 있지 않은지 확인 |
| Gemini `402` | Gateway가 원인이 아니라 Gemini 프로젝트의 Prepay 잔액 0 문제다. [01-free-tier-project-setup.md](01-free-tier-project-setup.md) 를 보고 Free 티어 프로젝트인지 확인한다. 라우터는 402를 받으면 프로바이더를 격리하고 OpenRouter 폴백으로 넘어간다 |
| 과금·5% 수수료가 걱정됨 | 타사 제공자를 위한 통합 청구(Unified Billing)를 **OFF** 로 두고 키 전달 또는 BYOK만 쓴다. Unified Billing 5% 수수료와 200 req/60s 제한은 BYOK에는 적용되지 않는다 |
| Gemini `v1beta` 경로에서 404 | 공식 native REST 문서는 `v1beta` 를 쓰지만, 게이트웨이 예시는 `v1` 경로를 보여 준다. 필요하면 `.env` 에 `GEMINI_API_VERSION=v1` 을 넣는다 |

## 체크리스트

- [ ] Cloudflare 대시보드에 게이트웨이를 만들고 Authenticated Gateway를 켰다
- [ ] `cf-aig-authorization` 용 토큰(최소 권한 `Individual AI Gateway Run`)을 비밀 금고·`.env`(600)에만 두고 `CF_AIG_TOKEN` 에 넣었다
- [ ] Unified Billing(타사 제공자를 위한 통합 청구)이 OFF 인지 확인했다
- [ ] `CF_AI_GATEWAY_BASE_URL` 은 `.../v1/{account_id}/{gateway_id}` 까지만 적었다(프로바이더 경로는 라우터가 붙임)
- [ ] 키 전달 또는 BYOK 중 하나로 정리했다(BYOK면 `GEMINI_API_KEY` 를 비우고, OpenRouter BYOK면 `OPENROUTER_BYOK=1`)
- [ ] 캐시를 쓸 경우 TTL을 정했다(요청별 `CF_AIG_CACHE_TTL` ≥ 60 또는 대시보드 설정)
- [ ] `/status` 의 `gateway.mode` 가 `cf` 이고 응답 헤더 `X-Router-Gateway: cf` 가 나온다
- [ ] Cloudflare 대시보드 Logs/Analytics에서 요청이 보이고, 캐시를 켰다면 응답 헤더 `X-Router-Cache`(또는 대시보드의 `cf-aig-cache-status`)에서 MISS → HIT를 확인했다

## 참고 공식 문서

- <https://developers.cloudflare.com/ai-gateway/get-started/>
- <https://developers.cloudflare.com/ai-gateway/usage/providers/google-ai-studio/>
- <https://developers.cloudflare.com/ai-gateway/usage/providers/openrouter/>
- <https://developers.cloudflare.com/ai-gateway/configuration/authentication/>
- <https://developers.cloudflare.com/ai-gateway/configuration/bring-your-own-keys/>
- <https://developers.cloudflare.com/ai-gateway/features/caching/>
- <https://developers.cloudflare.com/ai-gateway/observability/logging/>
- <https://developers.cloudflare.com/ai-gateway/reference/pricing/>
- <https://developers.cloudflare.com/ai-gateway/reference/limits/>
- <https://developers.cloudflare.com/ai-gateway/configuration/manage-gateway/>
- <https://openrouter.ai/docs/guides/routing/routers/free-router>
