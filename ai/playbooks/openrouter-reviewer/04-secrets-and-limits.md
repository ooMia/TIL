# 04. 비밀값 3종 금고 · 한도 보호

## 비밀값 목록과 최소 권한

| 변수명 | 꼭 필요한가 | 최소 범위 | 절대 하지 말 것 |
| --- | --- | --- | --- |
| `OPENROUTER_API_KEY` | 모델 호출 시 필수 | OpenRouter API 키 1개 | 저장소·PR·로그·이미지에 값 기록 |
| `GITHUB_WEBHOOK_SECRET` | `--serve` 필수 | 저장소 Webhook 1개와 같은 임의 문자열 | GitHub Webhook 화면 외에 평문 공유 |
| `GITHUB_TOKEN` | 게시 시 필수(`--dry-run`은 불필요) | fine-grained PAT, 대상 저장소 한정, **Issues: Read and write** 또는 **Pull requests: Read and write** 중 하나 | `repo` 전체 권한 classic 토큰 |
| `REVIEWER_BOT_LOGIN` | 선택 | 자기 봇 계정 login(비밀 아님) | — |

- GitHub "Create an issue comment" 문서 기준으로 이 엔드포인트는 fine-grained PAT에서 **Issues 저장소 권한(write)** 또는 **Pull requests 저장소 권한(write)** 중 하나가 있으면 된다: <https://docs.github.com/en/rest/issues/comments>
- PR 대화 댓글도 이슈 댓글 API(`POST /repos/{owner}/{repo}/issues/{number}/comments`)로 게시하므로 위 두 권한 중 하나로 충분하다. 저장소 범위는 리뷰할 저장소 하나로 좁힌다.
- 이 플레이북 폴더에는 실제 값이 0건이다. 값은 아래 3종 금고 중 하나에만 보관한다.

## 3종 금고 분리 가이드

### 1) GitHub Actions Secrets (무료)

- 용도: GitHub Actions 워크플로가 실행 중에만 값을 참조할 때(`${{ secrets.NAME }}`). 공개 저장소 포함 비밀값 저장 자체에 별도 요금은 없다.
- 장점: 저장소 권한·감사 기록과 묶이고, 로그 마스킹이 기본 제공되며, 값을 다시 읽어 낼 수 없다.
- 한계: 워크플로 밖(로컬 서버·Docker Compose)은 직접 읽지 못한다. `--serve`를 Actions에서 돌리지 않는 이상 런타임 주입에는 별도 전달이 필요하다.
- 권장: 이번 수신기처럼 상시 서버로 돌릴 때는 저장 용도로만 쓰고, 배포 스크립트·CI 테스트용으로만 참조한다. 워크플로에는 키를 그대로 넘기지 말고 필요한 잡에서만 쓴다.

### 2) GCP Secret Manager (Always Free 한도 안에서)

- 용도: GCP VM 등 클라우드 호스트에서 서비스 계정으로 비밀값을 읽어 환경변수로 주입할 때.
- Always Free 한도(공식 문서):
  - **활성 시크릿 버전 6개/월** (청구 계정 단위, 프로젝트 합산, 매월 초기화)
  - 접근 작업 10,000회/월
  - 회전 알림 3회/월
  - 출처: <https://cloud.google.com/secret-manager/pricing>, <https://docs.cloud.google.com/free/docs/free-cloud-features>
- **활성 버전의 의미**: 문서에 따르면 시크릿 버전은 상태가 `Enabled` 또는 `Disabled`이면 활성으로 계산된다. 새 버전을 만들고 이전 버전을 Disable만 하면 두 버전 모두 활성으로 잡혀 한도가 줄지 않는다. **이전 버전은 Destroy**해야 활성 개수가 줄어든다. Destroyed 상태는 과금·한도에서 빠진다.
- **최소화 원칙**: 비밀값 3개(`OPENROUTER_API_KEY`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_TOKEN`)를 각각 시크릿 1개·활성 버전 1개로 유지하면 3/6이다. 회전은 "새 버전 추가 → 서비스 재시작·검증 → 이전 버전 Destroy" 순서로 해 중간 활성 버전을 2개까지만 잠시 허용한다(3개 시크릿 기준 회전 중 최대 6개).
- 만료·삭제 일정(예: 90일)을 걸면 회전 누락을 줄일 수 있다.
- 접근 작업은 10,000회/월이므로 요청마다 Secret Manager를 호출하지 말고, 프로세스 시작 시 1회 읽어 메모리 환경변수로 유지한다(`reviewer.py`는 시작 시 `os.environ`을 읽는다).

### 3) 피클 금고 (로컬)

- 용도: 사용자 PC에서 로컬·반복 실행할 때 비밀값을 저장하고 실행 시 주입한다. 값은 저장소 밖에 있고 `reviewer.py`는 환경변수로만 받는다.
- 규칙: 이 플레이북과 PR에는 변수명만 적는다. 값이 출력·파일·스크린샷·명령 기록에 남지 않게 한다.
- 로컬 서버에 붙일 때는 셸 프로필에 값을 하드코딩하지 말고, 실행할 때만 환경변수로 주입한다.

### 금고 선택 요약

| 실행 위치 | 권장 금고 | 이유 |
| --- | --- | --- |
| 로컬 PC(재현·디버깅) | 피클 금고 + 셸 환경변수 | 값이 저장소 밖에 있고 일회성 주입이 쉽다 |
| GCP VM/Docker Compose | GCP Secret Manager(활성 버전 1개/시크릿) + GCP VM 메타데이터의 서비스 계정 | 클라우드 호스트에서 접근 제어·감사 가능, Always Free 6버전 안에서 유지 |
| GitHub Actions에서 호출 | GitHub Actions Secrets | 워크플로 밖으로 값이 새지 않고 로그 마스킹이 기본 |

## `GET /api/v1/key`로 한도 점검

```bash
# OPENROUTER_API_KEY 환경변수가 있는 셸에서
python3 reviewer.py --check-limits
```

`fetch_key_limits()`는 아래 필드만 출력한다(키·라벨·조직 ID 등은 출력하지 않음).

```json
{
  "is_free_tier": true,
  "free_model_daily_requests": {"used": 0, "limit": 50, "remaining": 50},
  "usage_daily": 0,
  "limit": null,
  "limit_remaining": null
}
```

- `free_model_daily_requests.remaining`이 0이면 그 UTC 날짜에는 무료 모델 호출이 거절된다(429). 다음 UTC 날짜까지 기다린다.
- 누적 구매 크레딧이 10 미만이면 `limit`이 50, 10 이상이면 1,000이다(임계값 9크레딧부터 상위 한도 적용). 자세한 표는 [`01-openrouter-api.md`](01-openrouter-api.md).
- 분당 20회 한도는 `/api/v1/key`에 나오지 않는다. 연타 호출은 30초 디바운스로 줄인다.
- 실패한 시도도 일일 한도에 포함된다. 그래서 `--dry-run` 검증도 한도를 소모한다.

## 한도 보호 장치(코드가 지키는 것)

| 장치 | 구현 | 효과 |
| --- | --- | --- |
| 서명 검증 | `verify_signature` + `hmac.compare_digest` | 위조 요청이 모델 호출까지 가지 못함 |
| 전달 ID 멱등 | `deliveries` 테이블 | 같은 전달 재전송은 200 ignored, 호출 0회 |
| 30초 디바운스 | `pending` 키 `repo#number:head_oid` | 연타 푸시·편집 N건 → 호출 1회 |
| 자기 루프 차단 | 첫 줄 `agent: openrouter` 또는 자기 봇 login | 봇 코멘트의 후속 웹훅이 다시 호출하지 않음 |
| 이벤트 필터 | `SUPPORTED_ACTIONS` | ping·push 등 무관 이벤트 호출 0회 |
| 429 백오프 | `Retry-After`·지수 백오프(최대 60초, `max_retries=3`) | 한도 초과 중 무의미한 연타 방지 |
| 4xx 무재시도 | 429·5xx만 재시도 | 실패 시도 = 일일 한도 소모를 줄임 |
| Dry-run | `--dry-run` | GitHub 게시 없이 1회 호출로 출력·포맷 검증 |

## 키 회전 절차

### OpenRouter API 키

1. OpenRouter 설정에서 새 키를 만든다(기존 키는 유지).
2. 금고(GitHub Secrets / GCP Secret Manager 새 버전 / 피클 금고)에 새 값을 넣는다.
3. 수신기를 재시작하고 `python3 reviewer.py --check-limits`로 새 키가 동작하는지 확인한다.
4. 기존 키를 폐기한다. GCP Secret Manager에서는 이전 버전을 **Destroy**해 활성 버전을 1개로 되돌린다.

### GitHub Webhook Secret

1. 새 임의 문자열을 만든다.
2. `.env`의 `GITHUB_WEBHOOK_SECRET`을 바꾸고 수신기를 재시작한다. 이 사이 들어오는 웹훅은 401이 될 수 있다.
3. 같은 시각 GitHub Webhook 설정의 Secret도 새 값으로 바꾼다.
4. Recent Deliveries에서 다음 이벤트가 `202 queued` 또는 `200 ignored`인지 확인한다.

### GitHub fine-grained PAT

1. 새 토큰을 만든다(대상 저장소, Issues write 또는 Pull requests write만).
2. `.env`를 갱신하고 재시작한다.
3. 이전 토큰을 폐기한다.

## 비밀값 노출 방지(코드 보장)

- `Authorization: Bearer …` 헤더와 환경변수 값은 어떤 로그에도 찍지 않는다.
- 업스트림 오류 본문·GitHub 오류 본문은 300자만 남기고, `redact_secrets()`가 `OPENROUTER_API_KEY`·`GITHUB_WEBHOOK_SECRET`·`GITHUB_TOKEN` 문자열을 `[REDACTED]`로 바꾼다.
- `--replay`, `--dry-run`, `--check-limits` 출력에도 키가 포함되지 않는다(test_reviewer.py의 `test_error_body_redacts_api_key`, `test_replay_dry_run_issue_comment`, `test_fetch_key_limits`가 확인).
- `/healthz`는 환경변수·상태·버전을 노출하지 않고 `{"status":"ok"}`만 돌려준다.

스캔 예시(커밋 전 실행):

```bash
cd ai/playbooks/openrouter-reviewer
grep -RInE 'sk-or-v1-[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' . || echo "0 matches"
grep -RInE 'https://[a-z0-9-]+\.trycloudflare\.com' . || echo "0 matches"
```
