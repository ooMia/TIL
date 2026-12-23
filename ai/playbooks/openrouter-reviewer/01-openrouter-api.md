# 01. OpenRouter Free Models Router(`openrouter/free`) API

이 모듈은 리뷰어가 호출하는 OpenRouter API의 계약을 정리한다. 구현은 [`reviewer.py`](reviewer.py)의 `OpenRouterClient`, `format_comment`, `fetch_key_limits`다.

## 공식 문서

- Free Models Router: <https://openrouter.ai/docs/guides/routing/routers/free-router>
- 모델 페이지: <https://openrouter.ai/openrouter/free>
- Chat Completions API: <https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion>
- Limits(Credit & Rate Limits, 402·429): <https://openrouter.ai/docs/api_reference/limits>
- FAQ(무료 한도): <https://openrouter.ai/docs/faq>
- 무료 모델 목록 FAQ: <https://openrouter.ai/collections/free-models>
- Free Variant(`:free`)와 유료 폴백 주의: <https://openrouter.ai/docs/guides/routing/model-variants/free>

## 엔드포인트와 요청

```text
POST https://openrouter.ai/api/v1/chat/completions
Authorization: Bearer $OPENROUTER_API_KEY
Content-Type: application/json
```

```json
{
  "model": "openrouter/free",
  "messages": [
    {"role": "system", "content": "..."},
    {"role": "user", "content": "event_type: issue_comment\naction: created\n..."}
  ]
}
```

- `model`은 항상 `openrouter/free`다.
- `temperature`·`max_tokens` 등 선택 필드는 넣지 않는다. 무료 라우터는 요청 능력에 맞춰 무료 모델을 무작위로 고르므로, 최소 필드(`model`, `messages`)만 보내 호환성 문제를 줄인다.
- 리뷰 대상 정보는 이벤트 페이로드에서 필요한 필드만 뽑아 `build_messages()`가 텍스트로 만든다(제목·본문·코멘트·PR head SHA·변경 파일 수 등, 본문은 4,000자에서 자른다). 페이로드 전체를 그대로 보내지 않는다.

## 라우터 동작과 응답 `model`

공식 문서(Free Models Router)에 따르면:

- `openrouter/free`는 사용 가능한 무료 모델 중 요청에 필요한 기능(이미지 이해, 도구 호출, 구조화된 출력 등)을 지원하는 모델을 걸러 **무작위로 하나 선택** 한다.
- 응답에는 실제로 사용된 모델이 `model` 필드에 담긴다.
- `openrouter/free` 단독으로 쓰면 다른 무료 모델로만 폴백한다. `models` 배열에 유료 모델을 섞으면 그 유료 모델로 폴백되어 과금될 수 있으므로, 무료만 원하면 `openrouter/free` 단독 또는 `:free` 모델만 나열한다(Free Variant 문서).

응답 예시(필드 구조):

```json
{
  "id": "gen-...",
  "model": "nvidia/nemotron-3.5-super-vl:free",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "검토 의견 본문"
      }
    }
  ],
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
}
```

`reviewer.py`의 파싱 규칙(`OpenRouterClient._parse`):

| 응답 필드 | 처리 |
| --- | --- |
| `data.model` | 실제 선택된 무료 모델 ID. 없으면 `unknown`으로 대체 |
| `data.choices[0].message.content` | 문자열. 파츠 배열이면 `text`를 이어 붙임. 비었으면 `OpenRouterError` |
| `data.error` | 오류로 처리하고 메시지에서 API 키를 가린다 |
| `data.usage` | `ReviewResult.usage`에 보관(로그 출력 없음) |

라우터가 무작위로 고르므로 **호출할 때마다 `model` 값이 달라질 수 있다**. 그래서 코멘트 하단에 실제 모델 ID를 함께 남긴다(`format_comment`):

```markdown
agent: openrouter

<모델이 작성한 리뷰 본문>

---
<sub>model: `nvidia/nemotron-3.5-super-vl:free` · OpenRouter Free Models Router (`openrouter/free`)</sub>
```

- 첫 줄은 항상 `agent: openrouter`다(`ai/COLLABORATION.md` §1 신분 표기 형식).
- 모델이 실수로 본문을 `agent: openrouter`로 시작하면 중복되지 않게 떼어 낸다(`format_comment`).
- 위 예시의 `nvidia/nemotron-3.5-super-vl:free`는 실호출 dry-run에서 실제로 선택된 모델이다. 같은 요청이라도 다음 호출에서는 다른 무료 모델이 선택될 수 있다.

## 무료 모델 한도

공식 Limits 문서의 무료 모델 한도는 **누적 구매 크레딧**으로 결정된다.

| 누적 구매 크레딧(전체 기간) | 분당 요청 | 일일 요청 |
| --- | --- | --- |
| 10 미만 | 20 | 50 |
| 10 이상 | 20 | 1,000 |

- 문서의 보충 설명: 반올림·충전 수수료를 흡수하기 위해 상위 일일 한도는 임계값보다 1크레딧 낮은 시점(현재 9크레딧)부터 적용된다. 9크레딧 이상 구매했지만 10 미만이면 `is_free_tier: false`와 함께 낮은 일일 한도(50)가 적용될 수 있다.
- 무료 모델 목록 FAQ에 따르면 **실패한 시도도 일일 한도에 포함**된다. 그래서 429·오류·중복 호출을 줄이는 것이 중요하다.
- `GET /api/v1/key` 응답의 `data.free_model_daily_requests`에 현재 UTC 날짜의 `used`, `limit`, `remaining`이 들어 있다. 분당 한도(20)는 이 응답에 없다.

```bash
# 한도 점검(키 평문은 출력하지 않는다)
python3 reviewer.py --check-limits
```

출력 예시(값은 계정마다 다름):

```json
{
  "is_free_tier": true,
  "free_model_daily_requests": {"used": 0, "limit": 50, "remaining": 50},
  "usage_daily": 0,
  "limit": null,
  "limit_remaining": null
}
```

## 429와 `Retry-After` 백오프

공식 Limits 문서에 따르면 429는 두 곳에서 온다.

1. OpenRouter 플랫폼 한도(무료 모델 분당·일일 한도, 키 관리 한도, IP별 버스트 제한, 신규 계정 제한, DDoS 보호)
2. 업스트림 제공자 한도·용량 초과(`error.metadata.provider_code`에 제공자 코드가 올 수 있음)

- OpenRouter 자체 무료 모델·키 관리 한도 429에는 `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` 헤더가 붙는다.
- IP별 버스트 제한은 `Retry-After`를 보내고, 시도한 제공자가 모두 재시도 힌트를 보낸 경우에도 `Retry-After`가 붙는다.
- 성공한 추론 응답에는 `X-RateLimit-*` 헤더가 없다.

`OpenRouterClient.review()`의 처리:

| 상황 | 동작 |
| --- | --- |
| `200` | 응답 파싱 후 반환 |
| `429` + `Retry-After`(초) | 그 초만큼 대기(최대 60초) 후 재시도 |
| `429` + `Retry-After`(HTTP-date) | 현재 시각과의 차이를 계산해 대기 |
| `429` + 헤더 없음 | 지수 백오프 `base_backoff × 2^attempt` + 0~0.25초 지터, 최대 60초 |
| `500/502/503/504` | 지수 백오프 후 재시도 |
| 그 밖의 4xx | 재시도 없이 `OpenRouterError`(본문 300자만, API 키는 `[REDACTED]`) |
| 네트워크 오류 | 지수 백오프 후 재시도 |

기본 설정은 `max_retries=3`이다(최초 요청 + 최대 3회 재시도). 429가 계속되면 마지막 오류를 `OpenRouterError`로 올리고, 워커는 그 이벤트를 게시하지 않고 오류만 로그에 남긴다(로그에서도 키는 가려진다).

## `GET /api/v1/key`로 한도 점검

```text
GET https://openrouter.ai/api/v1/key
Authorization: Bearer $OPENROUTER_API_KEY
```

`reviewer.py`의 `fetch_key_limits()`는 응답에서 무료 한도와 관련된 필드만 골라 돌려준다: `is_free_tier`, `free_model_daily_requests{used,limit,remaining}`, `usage_daily`, `limit`, `limit_remaining`. `label`·조직 ID 등 다른 필드는 출력하지 않는다.

## 설계상 주의

- 라우터가 고르는 모델은 매 호출 달라지므로 응답 품질 편차가 있다. 프롬프트는 짧고 근거 중심으로 쓰고, 확인하지 못한 사실은 본문에서 `확인할 수 없는 사항`으로 드러내도록 유도한다.
- 무과금 일 50회 한도(누적 크레딧 10 미만)에서는 리뷰 50건이 하루 상한이다. 연타 푸시·편집을 30초 디바운스로 합치고, 봇 자기 루프를 차단해 호출 수를 지킨다([`02-webhook-receiver.md`](02-webhook-receiver.md), [`04-secrets-and-limits.md`](04-secrets-and-limits.md)).
- 실패한 시도도 일일 한도에 포함된다. 4xx를 재시도하지 않고, 429만 백오프로 재시도하는 이유다.
