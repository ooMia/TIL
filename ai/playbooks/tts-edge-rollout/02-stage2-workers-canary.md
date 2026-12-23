# 02. Stage 2 — Cloudflare Workers Free 카나리 라우터

[← 이전: 01-stage1-cf-named-tunnel.md](01-stage1-cf-named-tunnel.md) · [진입점 README](README.md) · [다음: 03-stage3-gcp-caddy-dnsonly.md →](03-stage3-gcp-caddy-dnsonly.md)

**목표:** 한 공개 호스트명(`tts.example.com`) 뒤에서 두 개의 보호된 원본(primary 카나리·폴백)에 가중치를 나눠 보내거나 자동 폴백이 필요할 때만 **Cloudflare Workers Free** 라우터를 앞에 둔다. A/B 분할·폴백이 필요 없으면 Stage 2를 켜지 않는다.

> 이 문서에는 실제 토큰·계정 ID·KV 네임스페이스 ID·IP·도메인을 적지 않는다. 값은 `<CF_KV_NAMESPACE_ID>`, `<TTS_CLIENT_TOKEN>`, `<CF_ACCESS_CLIENT_ID>` 같은 플레이스홀더와 `wrangler secret`으로만 안내한다.

## 언제 올리나 (Stage 2 진입 조건)

- primary(집 PC Named Tunnel)와 canary(예: 임시 클라우드 GPU·두 번째 PC)에 비율을 나눠 보내고 싶다.
- 장애 시 클라이언트 URL·DNS를 바꾸지 않고 자동으로 다른 원본에 폴백하고 싶다.
- 두 조건이 모두 아니면 [Stage 1](01-stage1-cf-named-tunnel.md)에 머문다. Worker는 홉·장애 지점·관측 지점을 하나 더한다.

## Workers Free 공식 한도 (2026-12-23)

출처: <https://developers.cloudflare.com/workers/platform/limits/>

| 항목 | Workers Free | Workers Paid |
| --- | --- | --- |
| 요청 | **일 100,000요청**(UTC 자정 초기화) | 요청 한도 없음(요청 수·CPU 시간 과금) |
| HTTP 요청당 CPU 시간 | **10 ms** | 최대 5분(기본 30초) |
| 메모리 | 128 MB / isolate | 128 MB / isolate |
| subrequest | 요청당 **50**개(리다이렉트 홉 포함) | 요청당 10,000개 |
| 동시 아웃바운드 연결 | 요청당 **6**개 | 요청당 6개 |
| 환경변수 | Worker당 64개(각 5 KB) | Worker당 128개 |
| Worker 크기 / 시작 시간 | 64 MiB / 1초 | 64 MiB / 1초 |
| Cron Trigger | 계정당 5개 | 계정당 1,000개 |
| 버전 보존 | 30일 | 30일 |

### 꼭 구분할 세 가지

1. **CPU 시간에는 네트워크 대기가 포함되지 않는다.** 공식 문서: "Waiting on network requests (such as `fetch()` calls, KV reads, or database queries) does not count toward CPU time." 즉 TTS 추론을 기다리는 시간은 CPU 10 ms에 잡히지 않는다. 라우팅·인증 비교·해시 계산 같은 JS 실행만 10 ms 안에 들어가면 된다(평균 Worker 약 2.2 ms). CPU를 초과하면 `Error 1102 Worker exceeded resource limits`다.
2. **HTTP 트리거 Workers의 wall-clock duration은 클라이언트가 연결된 동안 제한이 없다.** Cron Trigger는 15분, `ctx.waitUntil()`은 응답 뒤 최대 30초다. 그러나 공개 호스트명이 Cloudflare 프록시를 지나는 한 CDN 계층의 **Proxy Read Timeout 125초**·**Proxy Write Timeout 30초**(Error 524)가 그대로 적용된다(<https://developers.cloudflare.com/fundamentals/reference/connection-limits/>). Cloudflare Tunnel published application은 CDN 한도와 터널 원본 파라미터가 함께 적용되고 짧은 쪽이 이긴다. 그래서 "Workers duration 무제한"이 125초를 없애 주지는 않는다.
3. **일 100,000요청을 넘으면 `Error 1027`**이다. 라우트 설정에 따라 fail open(Worker를 거치지 않고 통과) 또는 fail closed(`1027` 오류 페이지)로 동작한다. 카나리·폴백이 장애 대비라면 fail closed가 안전할 수 있다.

## KV 전파 주의 — 10초 이내 전역 롤백은 KV로 보장할 수 없다

출처: <https://developers.cloudflare.com/kv/api/read-key-value-pairs/>

- KV는 **eventually consistent**다. `get()`/`getWithMetadata()`는 오래된 값을 돌려줄 수 있고, 다른 위치에서 쓴 값이 보이기까지 기본 **60초** 또는 지정한 `cacheTtl`만큼 걸린다.
- `cacheTtl`은 기본 **60초**, 최소 **30초**이며 캐싱을 끌 수 없다.
- 따라서 **KV만으로는 전 지구적 10초 이내 롤백을 보장할 수 없다**(검증기는 `routing_state_backend: "kv"` + `require_sub_10s_global_rollback: true` 조합을 오류로 거부한다).
  - 가중치를 천천히 조정하는 용도: KV로 충분(변경 후 30–60초 지연 감수).
  - 10초 이내 보장이 요구사항: **Durable Objects**로 라우팅 상태를 두거나, [Stage 3](03-stage3-gcp-caddy-dnsonly.md)의 Caddy 로컬 reload(1초 이내 목표)로 간다.
- 작업 상태(비동기 job status)도 같은 이유로 KV에 두면 폴링 값이 30–60초 늦을 수 있다. job 상태는 원본 또는 Durable Object에 둔다.

## 카나리 가중 라우팅 패턴

### 호스트명 분리 (루프 방지)

| 역할 | 예시 호스트명 | 경로 |
| --- | --- | --- |
| 공개(클라이언트) | `tts.example.com` | Cloudflare Workers Custom Domain → Worker |
| 원본 primary | `tts-primary.example.com` | Stage 1 Named Tunnel(집 PC) → Access Service Token 또는 Bearer 프록시 |
| 원본 canary | `tts-canary.example.com` | 두 번째 Named Tunnel(카나리 장비) → 같은 인증 |

- `workers.public_hostname`과 `origin_hostnames`가 같으면 Worker가 자기 자신을 가리켜 루프가 된다. 검증기가 오류로 막는다.
- Worker는 클라이언트 인증을 자기 비밀(`TTS_CLIENT_TOKEN`)로 확인하고, 원본으로 갈 때는 원본용 Access 헤더(`CF_ACCESS_CLIENT_ID`/`CF_ACCESS_CLIENT_SECRET`)를 새로 붙인다. 클라이언트 토큰을 원본으로 전달하지 않는다.

### 라우팅 정책 (KV `policy` 키)

```json
{
  "canary_percent": 10,
  "primary": "https://tts-primary.example.com",
  "canary": "https://tts-canary.example.com",
  "failover_enabled": true
}
```

```bash
# 가중치 변경 (예: 10% → 50%). 반영까지 cacheTtl(30–60초) 지연을 감수한다.
wrangler kv key put --namespace-id "<CF_KV_NAMESPACE_ID>" policy \
  '{"canary_percent":50,"primary":"https://tts-primary.example.com","canary":"https://tts-canary.example.com","failover_enabled":true}'
```

### Worker 코드 (Workers 모듈 문법)

```javascript
// 원본 대기는 Cloudflare Proxy Read Timeout 125초보다 짧게 끊는다.
const ORIGIN_TIMEOUT_MS = 110000;

export default {
  async fetch(request, env) {
    // 1) 클라이언트 인증: Worker 비밀에만 두고, 원본 토큰을 클라이언트에 노출하지 않는다.
    const auth = request.headers.get("Authorization") || "";
    if (auth !== "Bearer " + env.TTS_CLIENT_TOKEN) {
      return new Response("401 Unauthorized", { status: 401 });
    }

    // 2) 라우팅 정책 (KV: cacheTtl 기본 60초, 최소 30초 — 30–60초 지연 감수)
    const policy = (await env.ROUTING.get("policy", { type: "json", cacheTtl: 30 })) || {
      canary_percent: 0,
      primary: "https://tts-primary.example.com",
      canary: "https://tts-canary.example.com",
      failover_enabled: true,
    };

    const url = new URL(request.url);
    const target =
      Math.floor(Math.random() * 100) < (policy.canary_percent || 0)
        ? policy.canary
        : policy.primary;
    const other = target === policy.primary ? policy.canary : policy.primary;

    // 요청 본문은 작은 JSON이라 한 번만 읽어 두고 재시도에 재사용한다.
    const body =
      request.method === "GET" || request.method === "HEAD" ? undefined : await request.text();

    const call = async (originBase) => {
      const upstream = new URL(url.pathname + url.search, originBase);
      const headers = new Headers(request.headers);
      headers.delete("Authorization"); // 클라이언트 토큰을 원본으로 넘기지 않는다
      headers.set("CF-Access-Client-Id", env.CF_ACCESS_CLIENT_ID);
      headers.set("CF-Access-Client-Secret", env.CF_ACCESS_CLIENT_SECRET);
      return fetch(upstream.toString(), {
        method: request.method,
        headers,
        body,
        signal: AbortSignal.timeout(ORIGIN_TIMEOUT_MS),
      });
    };

    try {
      let res = await call(target);
      if (!res.ok && policy.failover_enabled) {
        res = await call(other);
      }
      // 오디오 응답은 버퍼링하지 않고 그대로 스트리밍한다(128 MB 메모리 제한).
      const outHeaders = new Headers(res.headers);
      outHeaders.set("X-TTS-Origin", target === policy.primary ? "primary" : "canary");
      return new Response(res.body, { status: res.status, headers: outHeaders });
    } catch (err) {
      return new Response("502 Upstream timeout", { status: 502 });
    }
  },
};
```

- **관측**: 응답 헤더 `X-TTS-Origin`으로 어느 원본이 처리했는지 확인한다.
- **고정 배분(선택)**: 요청마다 무작위 대신 클라이언트 IP나 요청 ID를 해시해 같은 클라이언트를 같은 원본에 고정할 수 있다. `crypto.subtle` 해시는 CPU를 조금 쓰므로 10 ms 안에 들어오는지 확인한다.
- **post 요청 실패 시 재시도**: `/tts`는 POST이므로 본문을 미리 읽어 재사용한다. 오디오 응답은 절대 통째로 버퍼링하지 않는다.
- **인증헤더**: Access Service Token을 쓸 때 원본 호스트명이 Access 앱으로 보호돼 있어야 한다(Stage 1의 4-A). Bearer 프록시 원본이면 `Authorization` 헤더를 원본용으로 다시 설정한다(클라이언트 토큰과 원본 토큰을 분리).

### `wrangler.jsonc` 예시

```jsonc
{
  "name": "tts-edge-router",
  "main": "src/index.js",
  "compatibility_date": "2026-12-23",
  "routes": [{ "pattern": "tts.example.com", "custom_domain": true }],
  "kv_namespaces": [{ "binding": "ROUTING", "id": "<CF_KV_NAMESPACE_ID>" }]
}
```

```bash
wrangler kv namespace create tts-routing-policy
wrangler secret put TTS_CLIENT_TOKEN
wrangler secret put CF_ACCESS_CLIENT_ID
wrangler secret put CF_ACCESS_CLIENT_SECRET
wrangler deploy
```

## 장문 합성용 비동기 작업 폴백 (`POST /jobs` → `GET /jobs/{id}/audio`)

합성이 125초 프록시 읽기 한도에 가까워지거나, 단일 TTS 파이프라인 직렬 lock 때문에 대기열이 길어질 때 쓴다. 각 HTTP 요청은 제출·조회만 하므로 짧게 끝난다.

| 단계 | 요청 | 성공 응답 | 대기·실패 |
| --- | --- | --- | --- |
| 제출 | `POST /jobs` JSON `{"text":"<TEXT>","voice":"<VOICE_ID>"}` | `202 Accepted` `{"job_id":"<JOB_ID>","status":"queued","status_url":"https://tts.example.com/jobs/<JOB_ID>"}` | `400` 잘못된 JSON, `401` 인증 실패 |
| 상태 조회 | `GET /jobs/{id}` | `200` `{"job_id":"<JOB_ID>","status":"queued|running|done|failed"}` | `404` 모르는 ID |
| 오디오 받기 | `GET /jobs/{id}/audio` | `200`, `Content-Type: audio/wav`(또는 `audio/mpeg`) | 대기 중 `202` + `Retry-After`, 실패 `409` |

- Worker는 제출 요청을 원본의 작업 큐로 넘기고 즉시 `202`를 돌려준다. 합성은 원본 프로세스가 백그라운드에서 진행한다.
- **작업 상태 저장 위치**: KV에 두면 폴링 값이 30–60초 늦게 보일 수 있으므로 원본(집 PC) 또는 Durable Object에 둔다(위 "KV 전파 주의").
- Worker CPU 관점에서 제출은 `fetch()` 한 번이라 CPU 시간은 몇 ms 안쪽이고, 추론 대기 시간은 CPU에 계산되지 않는다.
- `GET /jobs/{id}/audio`가 완료 후 `200`으로 오디오를 스트리밍할 때도 응답 크기를 메모리에 버퍼링하지 않는다.
- 비동기를 켰다는 이유로 검증기가 125초 문제를 모두 봐주지는 않는다: `synthesis.expected_seconds`가 125초 이상이면 각 폴링·제출 요청 자체가 125초 안에 끝나는지 확인하라는 경고가 남는다.

## 검증 절차

```bash
TTS_CLIENT_TOKEN="<TTS_CLIENT_TOKEN>"   # 실제 값은 vault/Workers secret에서 주입
# 1) 무인증은 401
curl -sS -o /dev/null -w '%{http_code}\n' https://tts.example.com/tts     # 401

# 2) 클라이언트 토큰으로 요청 → 200 audio/wav + X-TTS-Origin
curl -sS -o tts_stage2.wav -D - -w '%{http_code} %{content_type}\n' \
  -X POST https://tts.example.com/tts \
  -H "Authorization: Bearer $TTS_CLIENT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"text":"안녕하세요. 카나리 검증입니다.","text_lang":"ko","ref_audio_path":"/workspace/GPT-SoVITS/<REF_AUDIO_REL_PATH>","prompt_text":"<REF_PROMPT_TEXT>","prompt_lang":"ko","media_type":"wav"}'

# 3) KV 가중치를 잠시 100%로 바꿔 X-TTS-Origin: canary 확인 (전파 30–60초 대기)
# 4) 비동기 경로: 제출 → 상태 → 오디오
curl -sS -X POST https://tts.example.com/jobs -H "Authorization: Bearer $TTS_CLIENT_TOKEN" \
  -H 'Content-Type: application/json' -d '{"text":"긴 문장 테스트","voice":"<VOICE_ID>"}'
```

## Stage 2 한도가 걸릴 때 (Stage 3로)

| 신호 | 의미 | 다음 |
| --- | --- | --- |
| `524`가 잦다 | 125초 CDN 읽기 한도 초과(비동기로도 해결이 안 되거나 단일 응답이 필요) | [03 Stage 3](03-stage3-gcp-caddy-dnsonly.md) |
| 전역 롤백 10초 이내가 필요 | KV는 30–60초 전파 | Durable Objects 또는 Stage 3 Caddy 로컬 reload |
| `Error 1027` | 일 100,000요청 소진 | 트래픽 분산·요청 줄이기 또는 Paid/Stage 3 |
| `Error 1102` | 요청당 CPU 10 ms 초과 | 라우팅 코드 경량화 또는 Paid/Stage 3 |
| `502`/`503` | 원본 장애·장시간 lock 대기 | 원본 상태 확인, 비동기 큐, Stage 3 헬스체크 서킷브레이커 |

## 문제 해결

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| `Error 1027` | Workers Free 일 100,000요청 초과 | 요청을 줄이거나 UTC 자정 초기화를 기다린다. 장기 해결은 유료 플랜 또는 Stage 3 |
| `Error 1102` | CPU 10 ms 초과 | 큰 JSON 파싱·해시 반복을 줄인다. 로그에서 CPU 시간 확인 |
| `524` | 원본이 125초 안에 첫 응답을 못 보냄 | `AbortSignal.timeout(110000)`로 조기 중단·폴백, 비동기 작업, Stage 3 |
| KV 가중치 변경이 안 보임 | eventual consistency(기본 60초, 최소 30초) | 30–60초 기다린다. 즉시 반영이 필요하면 Durable Object/Stage 3 |
| `401` | 클라이언트 토큰 불일치 | Worker 비밀 `TTS_CLIENT_TOKEN`과 요청 헤더 비교 |
| 원본에서 `403`/`401` | Worker가 원본용 인증 헤더를 안 붙였거나 토큰 불일치 | `CF_ACCESS_CLIENT_ID`/`CF_ACCESS_CLIENT_SECRET` 시크릿과 원본 Access 정책 확인 |
| 무한 리다이렉트·루프 | 공개 호스트명과 원본 호스트명이 같음 | 원본을 `tts-primary.example.com` 등 별도 호스트명으로 분리 |
| 원본에 `X-TTS-Origin`이 없음 | 응답 헤더를 복사하지 않음 | `new Headers(res.headers)`에 `set` 후 반환 |

## 변수명 표

| 변수/자리표시자 | 위치 | 설명 |
| --- | --- | --- |
| `<CF_KV_NAMESPACE_ID>` | `wrangler.jsonc`, `wrangler kv` | `ROUTING` KV 네임스페이스 ID |
| `<TTS_CLIENT_TOKEN>` | Workers 시크릿(`wrangler secret put`) | 클라이언트가 Worker 입구에 보내는 Bearer 토큰 |
| `<CF_ACCESS_CLIENT_ID>`, `<CF_ACCESS_CLIENT_SECRET>` | Workers 시크릿 | Worker가 원본으로 보내는 Access Service Token |
| `policy` | KV 키 | `canary_percent`, `primary`, `canary`, `failover_enabled` JSON |
| `<JOB_ID>` | `POST /jobs` 응답 | 비동기 작업 ID |
| `X-TTS-Origin` | 응답 헤더 | `primary`/`canary` 관측용(비밀 아님) |

## 관련 자료

- [이전: 01-stage1-cf-named-tunnel.md](01-stage1-cf-named-tunnel.md) · [진입점 README](README.md) · [다음: 03-stage3-gcp-caddy-dnsonly.md →](03-stage3-gcp-caddy-dnsonly.md)
- [Cloudflare Workers 한도](https://developers.cloudflare.com/workers/platform/limits/)
- [Cloudflare Workers KV 읽기·eventual consistency·cacheTtl](https://developers.cloudflare.com/kv/api/read-key-value-pairs/)
- [Cloudflare 연결 타임아웃(Proxy Read 125초·Proxy Write 30초)](https://developers.cloudflare.com/fundamentals/reference/connection-limits/)
- [Cloudflare Durable Objects](https://developers.cloudflare.com/durable-objects/)
