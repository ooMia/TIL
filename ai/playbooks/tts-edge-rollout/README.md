# TTS 엣지 배포 플레이북 — 3단계 사다리 (Named Tunnel → Workers Free → GCP Caddy DNS-only)

집 Windows PC의 Docker 컨테이너 `GPT-SoVITS-CU128`에서 도는 TTS 추론 API(`api_v2.py`, 기본 포트 `9880`)를 외부 HTTPS 엔드포인트로 공개하는 **3단계 사다리**를 모듈형으로 정리한 플레이북이다.

## 현재 상태

| 상태 | 확인 날짜 | 내용 |
| --- | --- | --- |
| **보류(pending)** | 2026-12-26 | `ooMia/korean-tts-kit` 방향이 **`GPT-SoVITS`·`gsv-v5-pretrained` 의존성을 분리하고 모델을 골라 끼우는 독립 백엔드를 구현하는 로드맵**으로 정정됐다. `tts.example.com` 외부 터널 공개는 그 구현이 완료된 뒤로 미룬다. 이 문서는 그때까지 Cloudflare·GCP 한도 비교와 터널 구조의 참고 자료로 유지한다. |

<a id="standalone-backend"></a>
## 독립 UI·멀티 벤더 어댑터 (`TTS_BACKEND`) — 2026-12-27 전환

`ooMia/korean-tts-kit`은 외부 모델 레포(`GPT-SoVITS`·`gsv-v5-pretrained`) 내부에 배치하던 가정을 버리고, **`git clone` 직후 GPU·가중치·형제 폴더 0개로 독립 실행**하는 UI를 기준으로 전환했다(Phase 1, `ooMia/korean-tts-kit` PR #22 머지).

- **백엔드 선택:** 환경변수 `TTS_BACKEND` = `mock` · `http-vendor` · `gpt-sovits` · `all`(미설정 시 기존 동작 호환). `mock`·`http-vendor` 모드에서는 `engines/gpt_sovits/` 모듈을 **임포트조차 하지 않는다**(`sys.modules`에 없는 것을 subprocess 테스트로 강제).
- **독립 기동:** `python3 scripts/serve_standalone.py` 1줄로 `127.0.0.1:9880` 독립 콘솔이 뜬다(기본 `TTS_BACKEND=mock`). `compose.standalone.yaml`·`Dockerfile.standalone`은 CPU-on 모드다.
- **범용 HTTP 벤더 계약:** `GET /health` · `GET /capabilities`(없으면 안전한 기본값) · `POST /synthesize`(`{text, style, options}` → **16-bit PCM WAV** 바이트). 새 벤더는 이 어댑터나 같은 `TtsEngine` 구현체 1개로 붙인다.
- **오류 매핑:** 입력 검증 실패·벤더 `400/413/422` → `400 invalid_request`; `401/403/404/429/5xx/3xx`·타임아웃·연결 실패·잘못된 WAV·무음 → `502 engine_error`.
- **토큰 마스킹:** 벤더 토큰은 헤더·환경변수 이름으로만 전달하고, 오류 본문·`/health`·`/capabilities`·로그에서 `***`로 마스킹한다(평문 노출 0건).
- **검증 범위:** `engines` 110/110 OK(`test_boundaries.py` 80 · `test_http_vendor.py` 30), `scripts` 342/342 OK, `serve_standalone.py` mock·http-vendor 실기동 스모크 200 OK. 실제 외부 벤더 서버·Docker 빌드·Windows PowerShell 실기동·브라우저 UI는 확인 안 함.

## 3단계 요약

- **Stage 1 (기본값)**: Cloudflare Named Tunnel로 `tts.example.com`을 집 PC `:9880`에 연결한다. 추가 비용 $0/월, 라우터 포트 포워딩 없음, 집 IP는 숨는다.
- **Stage 2 (필요할 때만)**: Cloudflare Workers Free 라우터를 앞에 둬 A/B 카나리 분배·자동 폴백을 한다.
- **Stage 3 (1·2단계 한도가 실제로 발목을 잡을 때만)**: 기존 상시 GCP `e2-small` VM에서 **Caddy 리버스 프록시만** 돌리고 DNS-only(회색 구름) A 레코드로 공개한다. 추론은 집 RTX 4060에 그대로 둔다.

> **비밀값 0건 규칙**: 이 문서에는 실제 토큰·계정 ID·프로젝트 ID·VM IP·실제 도메인을 적지 않는다. `tts.example.com`, `<CF_TUNNEL_TTS_LOCAL_TOKEN>`, `<VM_PUBLIC_IP>` 같은 플레이스홀더와 변수명만 쓴다. 실제 값은 로컬 vault · Cloudflare/GCP 콘솔 · 서버의 `.env`(chmod 600)에만 둔다.

## 한눈에 보기

```mermaid
flowchart TD
    S1["Stage 1 · Cloudflare Named Tunnel (기본, $0/월)"] -->|"A/B 카나리 분할·자동 폴백이 필요"| S2["Stage 2 · Cloudflare Workers Free 라우터"]
    S2 -->|"125초 초과·1초 이내 롤백·Free 한도 초과"| S3["Stage 3 · GCP e2-small Caddy DNS-only"]
    S1 -.->|"짧은 문장 동기 합성은 여기서 끝"| OK["tts.example.com/tts → audio/wav"]
    S2 -.-> OK
    S3 -.-> OK
```

```text
Stage 1  Cloudflare Named Tunnel (아웃바운드)      $0/월, 집 IP 숨김, Cloudflare 125초/30초 한도
   │
   ├─ 필요 없으면 여기서 멈춘다.
   ▼  (A/B 카나리·폴백이 필요할 때만)
Stage 2  + Cloudflare Workers Free 라우터         일 100,000요청, CPU 10 ms, KV 전파 30–60초
   │
   ▼  (125초 초과·1초 이내 롤백·Free 한도가 매일 걸릴 때만)
Stage 3  GCP e2-small Caddy + DNS-only A 레코드   VM 공개 IP 노출, Caddy 1–3,600초 타임아웃, 로컬 reload 롤백
```

## 의사결정 사다리

| 단계 | 구성 | 언제 쓰나 | 추가 비용 | IP 노출 | 동기 HTTP 요청 한도 |
| --- | --- | --- | --- | --- | --- |
| **Stage 1** | Cloudflare Named Tunnel(예시 이름 `tts-local-home`) → 집 PC `api_v2.py:9880` | 기본값. 문장이 짧아 합성이 한 요청 안에 끝날 때 | Cloudflare Free 플랜 기준 터널 추가 요금 $0/월 | 숨김(아웃바운드 터널, 포트 포워딩 없음) | Cloudflare Proxy Read Timeout **125초**, Proxy Write Timeout **30초**(Error 524). Enterprise 존에서만 조정 가능 |
| **Stage 2** | Stage 1 원본들 앞에 Cloudflare Workers Free 라우터 | 한 공개 호스트명으로 primary/canary 분배나 자동 폴백이 필요할 때. 그 외에는 추가하지 않는다 | Workers Free $0 (일 **100,000**요청, 요청당 CPU **10 ms**) | 숨김(공개는 Cloudflare, 원본은 별도 터널 호스트명) | CDN 125초/30초 한도 유지. Worker HTTP duration 자체는 연결이 유지되는 동안 제한 없음. 장문은 `POST /jobs` 비동기로 우회 |
| **Stage 3** | 기존 GCP `e2-small` VM의 Caddy(DNS-only 회색 구름 A 레코드) → 집 PC | 125초/30초 초과, KV 전파 30–60초가 문제, 1초 이내 로컬 롤백·헬스체크 서킷브레이커가 필요할 때 | 기존 VM 비용 + 연결된 외부 IPv4 **$0.005/시간**(약 $3.65/월, 월 1시간 무료 티어) | VM 공개 IP 노출. 집 PC IP는 메시/역터널 아웃바운드라 계속 숨김 | Caddy `response_header_timeout`·`read_timeout` 기본 제한 없음 → 1–**3,600초** 범위로 설정(예: 600초) |

## 승격 기준(에스컬레이션) 표

| 전이 | 올리는 신호(측정 가능한 값) | 그대로 두면 생기는 일 | 올린 뒤 얻는 것 |
| --- | --- | --- | --- |
| **1 → 2** | ① 두 원본(primary·canary)에 비율을 나눠 보내거나 장애 시 자동 폴백이 필요하다 ② 한 공개 URL 뒤에서 원본 호스트명을 바꾸지 않고 가중치를 조정하고 싶다 | 클라이언트 URL·DNS를 직접 바꿔야 하고 폴백이 수동이다 | Workers KV의 `canary_percent`로 분배·폴백, `X-TTS-Origin` 응답 헤더로 관측 |
| **2 → 3** | ① 합성 p95가 125초에 근접하거나 `524`가 난다(비동기 `POST /jobs`로도 해결이 안 되거나 단일 응답이 필요하다) ② 전역 롤백을 10초 안에 보장해야 한다(KV는 기본 60초·최소 30초 전파) ③ Workers Free 일 100,000요청(`Error 1027`)·CPU 10 ms(`Error 1102`)를 지속적으로 넘는다 ④ 헬스체크 기반 자동 우회가 필요하다 | 524·1027·1102 오류, 롤백 중 구버전 정책이 최대 30–60초 잔류 | Cloudflare 프록시 타임아웃 우회(Caddy 1–3,600초), Caddy 로컬 reload 1초 이내 목표 롤백, active/passive health check 서킷브레이커 |
| **내리기(롤백)** | Stage 3/2가 필요 없어졌거나 비용·노출을 줄이고 싶다 | — | 한 번에 한 칸씩 내린다(3→2→1). 고정 IP를 해제하고 방화벽 규칙·DNS 레코드를 원복한다 |

- 사다리는 **한 번에 한 칸씩**만 오르내린다(1→2, 2→3, 2→1, 3→2, 같은 단계). 1→3 건너뛰기는 검증기가 거부한다.
- Stage 2는 A/B·폴백이 필요 없으면 **켜지 않는다**. 단계가 하나 늘면 장애 지점과 지연이 하나 늘어난다.
- Stage 3은 DNS-only만으로 끝나지 않는다. **Caddy→집 PC 구간이 Cloudflare 프록시를 다시 지나면 125초/30초 한도가 그대로 남는다**(`upstream_path: direct_mesh_or_ssh` 필요). [03 모듈](03-stage3-gcp-caddy-dnsonly.md) 참고.

## 공식 한도 비교

확인 날짜: 2026-12-23(공식 문서를 직접 열어 확인, 링크는 [공식 문서](#공식-문서)).

| 항목 | Cloudflare 프록시(Free) | Workers Free | GCP `e2-small` Caddy DNS-only | Cloud Run |
| --- | --- | --- | --- | --- |
| 일 요청 한도 | 해당 없음 | **100,000**요청/일(UTC 자정 초기화, 초과 시 Error 1027; 라우트 fail open/fail closed 선택) | Cloudflare 한도 없음(VM·Caddy 자체 한도) | Cloud Run 쿼터·과금 별도 |
| 요청당 CPU 시간 | 해당 없음 | **10 ms**(`fetch()`·KV 읽기·TTS 대기 같은 네트워크 대기는 CPU 시간에 **포함되지 않음**. 평균 Worker 약 2.2 ms) | VM vCPU(프록시만, 추론 안 함) | 컨테이너 CPU(과금) |
| 요청 대기(wall-clock) | Proxy Read **125초**·Proxy Write **30초**(Error 524) | HTTP 트리거 Workers는 클라이언트가 연결된 동안 duration 제한 없음. 단 프록시 경유 호스트명에는 CDN 125초/30초 한도가 그대로 적용된다 | Caddy `response_header_timeout`·`read_timeout`·`write_timeout` 기본 제한 없음 → 1–**3,600초** 설정 | 기본 **300초**, 최대 **3,600초**(초과 시 504) |
| subrequest | — | 요청당 50개(리다이렉트 홉 포함) | — | — |
| 동시 아웃바운드 연결 | — | 요청당 6개 | — | — |
| 정책/설정 롤백 전파 | Cloudflare 설정 반영 | KV는 **eventually consistent**: cacheTtl 기본 **60초**, 최소 **30초**(캐싱 끄기 불가). 10초 이내 전역 롤백 보장 불가 → Durable Objects 필요 | Caddy 로컬 reload로 1초 이내 목표(<10초 요구를 로컬 파일로 해결) | 리비전 재배포 |
| 공개 IP | Cloudflare 엣지(원본 숨김) | Cloudflare 엣지(원본은 원본 호스트명) | DNS-only 회색 구름이 **실제 VM IP를 응답** | `*.run.app` Google 관리 주소 |
| 인증 | Access Service Token(`CF-Access-Client-Id`/`CF-Access-Client-Secret`) 또는 Bearer 프록시 | Worker 비밀 + 원본 인증 | Caddy **Bearer 프록시 필수**(Access는 DNS-only에서 동작 안 함) | Cloud Run IAM 또는 앱 인증 |

## 단위 모듈

| # | 문서 | 하는 일 |
| --- | --- | --- |
| 1 | [01-stage1-cf-named-tunnel.md](01-stage1-cf-named-tunnel.md) | Windows Docker `GPT-SoVITS-CU128` + `api_v2.py` 실행, Named Tunnel `tts-local-home` 생성·`cloudflared` 명령(`<CF_TUNNEL_TTS_LOCAL_TOKEN>`), `127.0.0.1`·`host.docker.internal`·공유 Docker 네트워크 서비스 이름 중 선택, Access Service Token/Bearer 프록시, 외부 `curl` 검증, API 계약(`/tts`·`/v1/audio/speech`·`POST /jobs`), 문제 해결 |
| 2 | [02-stage2-workers-canary.md](02-stage2-workers-canary.md) | Workers Free 한도 표, KV 전파 주의와 Durable Objects, Worker 카나리 가중 라우팅 코드, 원본 호스트명 분리, 장문용 비동기 작업 계약(`POST /jobs` → `GET /jobs/{id}/audio`), Stage 3 승격 조건 |
| 3 | [03-stage3-gcp-caddy-dnsonly.md](03-stage3-gcp-caddy-dnsonly.md) | DNS-only A 레코드, Caddyfile 템플릿(Bearer·active/passive health check·타임아웃·`lb_policy first` 폴백), IP 노출 의미와 GCP 방화벽 강화, 고정 IP 공식 가격 FinOps 메모, Cloud Run(`*.run.app`) 비교, 검증·복구 |
| 4 | [04-local-engine-notes.md](04-local-engine-notes.md) | 로컬 엔진 실측: Lite 이미지 + `api_v2.py` 선택 이유, `starlette` 충돌, 쉬었다가 받는 첫 요청 지연과 제한 시간 |
| — | [`scripts/validate_rollout_config.py`](scripts/validate_rollout_config.py) | 표준 라이브러리 검증기: 누출 스캔(토큰·IP·계정 ID·이메일·실제 도메인), 단계 전이, 3단계 설정 규칙(인증·타임아웃·Workers Free 한도·KV TTL·GCP DNS-only·고정 IP 과금) |
| — | [`scripts/test_validate.py`](scripts/test_validate.py) | `unittest` 테스트: 누출 패턴, 전이표, 단계별 설정 위반/경고, 실제 플레이북 문서 스캔, 공식 URL·수치 문서화, CLI 종료 코드 |

각 모듈은 독립적으로 다시 실행할 수 있고, 머리·꼬리에 이전/다음 모듈 링크가 있다.

## 빠른 시작 (Stage 1)

1. 컨테이너 안에서 `api_v2.py`를 `0.0.0.0:9880`으로 띄우고 로컬 `POST http://127.0.0.1:9880/tts`가 `200 audio/wav`를 주는지 확인한다.
2. Cloudflare 대시보드에서 Named Tunnel(예: `tts-local-home`)을 만들고 토큰을 vault의 `CF_TUNNEL_TTS_LOCAL_TOKEN`에 넣는다. Published application 라우트는 `tts.example.com` → `http://127.0.0.1:9880`(호스트에서 직접 실행), `http://host.docker.internal:9880`(Docker Desktop 컨테이너), `http://GPT-SoVITS-CU128:9880`(같은 Docker 네트워크) 중 하나로 연결한다.
3. `cloudflared tunnel run --no-autoupdate`를 `TUNNEL_TOKEN` 환경변수(또는 `--token <CF_TUNNEL_TTS_LOCAL_TOKEN>`)로 실행한다.
4. **반드시 인증 게이트를 둔다**: Cloudflare Access Service Token(정책 동작 `Service Auth`) 또는 `api_v2.py` 앞의 Bearer 프록시. 인증 없는 `api_v2.py`를 공개 호스트에 그대로 연결하지 않는다.
5. 외부에서 무인증 요청이 401/403인지, 토큰을 넣은 `POST https://tts.example.com/tts`가 `200`과 `audio/wav`를 주는지 확인한다.

정확한 명령·검증·문제 해결은 [01 모듈](01-stage1-cf-named-tunnel.md)에 있다.

## 변수·자리표시자 (값은 저장소 밖)

| 변수/자리표시자 | 의미 | 실제 값 두는 곳 |
| --- | --- | --- |
| `<CF_TUNNEL_TTS_LOCAL_TOKEN>` | Named Tunnel 터널 토큰(`eyJ`로 시작하는 형태) | 로컬 vault → `cloudflared`의 `TUNNEL_TOKEN` 환경변수 또는 `--token` 인자 |
| `<CF_ACCESS_CLIENT_ID>`, `<CF_ACCESS_CLIENT_SECRET>` | Cloudflare Access Service Token 헤더 값 (vault 표준 항목명 `CF_ACCESS_TTS_CLIENT_ID`/`CF_ACCESS_TTS_CLIENT_SECRET`) | 로컬 vault → 클라이언트의 `CF-Access-Client-Id` / `CF-Access-Client-Secret` 헤더 |
| `<TTS_BEARER_TOKEN>` | Bearer 프록시(Caddy 등) 외부 토큰 | vault → 서버의 `EnvironmentFile`(chmod 600) 또는 클라이언트 헤더 `Authorization: Bearer ...` |
| `<VM_PUBLIC_IP>` | Stage 3 GCP VM 외부 IP | DNS-only A 레코드 값. 문서·저장소에 적지 않는다 |
| `<TTS_HOST>` / 예시 `tts.example.com` | 공개 호스트명 | Cloudflare DNS·터널 라우트·클라이언트 설정 |
| `<HOME_MESH_IP>` | Stage 3에서 VM이 집 PC에 접근하는 사설 메시 IP(WireGuard/Tailscale) | VM·집 PC의 메시 설정(문서에 적지 않음) |
| `<HOST_PORT_9880>`, `<CONTAINER_NAME>` | 집 PC 호스트 포트·컨테이너 이름(예: `GPT-SoVITS-CU128`) | 로컬 Docker 설정. 컨테이너 이름은 비밀 아님 |
| `<JOB_ID>` | 비동기 합성 작업 식별자 | `POST /jobs` 응답 |
| `<CF_ACCOUNT_ID>`, `<CF_TUNNEL_ID>`, `<CF_KV_NAMESPACE_ID>` | Cloudflare 계정·터널·KV 식별자 | Cloudflare 대시보드 / `wrangler` 설정(값은 저장소에 넣지 않음) |
| `<GCP_PROJECT_ID>`, `<GCP_ZONE>`, `<VM_NAME>`, `<REGION>` | GCP 프로젝트·존·VM·리전 | GCP 콘솔 / `gcloud` |
| `<ACME_EMAIL>` | Caddy 자동 HTTPS(ACME) 알림용 이메일 | VM `/etc/caddy/Caddyfile`(공개 저장소에 실제 값 금지) |

**비밀값을 두는 곳 정리**

| 위치 | 두는 것 | 저장소에 넣나 |
| --- | --- | --- |
| 로컬 vault | `CF_TUNNEL_TTS_LOCAL_TOKEN`, `CF_ACCESS_TTS_CLIENT_ID`, `CF_ACCESS_TTS_CLIENT_SECRET`(헤더 `CF-Access-Client-Id`/`CF-Access-Client-Secret` 값), `<TTS_BEARER_TOKEN>`, SSH 키 | 아니오 |
| Cloudflare 대시보드 / Workers 시크릿 | Service Token, `TTS_CLIENT_TOKEN`, `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET` | 아니오 (`wrangler secret put` 또는 대시보드) |
| GCP VM `/etc/caddy/tts-edge.env` (chmod 600) | `TTS_BEARER_TOKEN` | 아니오 (`.gitignore` 대상, 저장소 밖 서버) |
| Cloudflare DNS / 대시보드 | A 레코드 값(`<VM_PUBLIC_IP>`), 터널 토큰(회전 가능) | 아니오 |

## 검증기와 테스트

검증기는 Python 3 표준 라이브러리만 쓰며, 플레이북 문서와 설정 예시를 같은 규칙으로 검사한다.

```bash
# 1) 이 플레이북 폴더의 문서·스크립트에서 실제 토큰·IP·계정 ID·도메인 누출이 0건인지
python3 ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py \
  --scan ai/playbooks/tts-edge-rollout

# 2) 단계 전이(허용: 같은 단계·±1 한 칸 / 거부: 1→3, 3→1)
python3 ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py --check-transition 1 2

# 3) 유효한 예시 설정 JSON 출력 (stage1, stage2, stage3, stage3_cloud_run)
python3 ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py --example stage1

# 4) 내 설정 JSON 검증 (종료 코드 0 통과, 1 위반, 2 사용법·입출력 오류)
python3 ai/playbooks/tts-edge-rollout/scripts/validate_rollout_config.py rollout.json

# 5) 단위·재현 테스트 전체
cd ai/playbooks/tts-edge-rollout/scripts
python3 test_validate.py -v
```

검증기가 설정에서 보는 규칙 요약:

| 단계 | 검사 항목(오류) | 경고(권고) |
| --- | --- | --- |
| 공통 | `stage` 1–3, `previous_stage` 전이(건너뛰기 금지), DNS 호스트명·플레이스홀더, `origin.auth_enabled=true`, `auth_mode`, `expose_raw_api=false`, `synthesis.expected_seconds>0`, Cloudflare 읽기 ≤125초·쓰기 ≤30초 | 공식 기본값보다 짧은 쓰기/읽기 타임아웃 |
| 1 | Stage 2/3 기능을 켜 둔 채 `stage=1`이면 오류. 합성 ≥125초인데 비동기 작업 없음 → 오류(`524`) | 100초 초과–125초 미만 여유 부족 경고 |
| 2 | `workers.enabled=true`, Free CPU ≤10 ms·일 100,000요청·subrequest ≤50, `expected_cpu_ms ≤ cpu_ms_limit`, KV cacheTtl ≥30초, KV인데 10초 이내 전역 롤백 요구 → 오류, `public_hostname ≠ origin_hostnames`(루프 방지) | 125초 이상이면 비동기 경로 각 요청이 125초 안에 끝나는지 확인 경고 |
| 3 | `vm_caddy`: `dns_proxy_status=dns_only`, TLS·방화벽 80/443만·active health check, Caddy 타임아웃 1–3,600초 > 합성 시간, 롤백 ≤1초, RESERVED 미연결 static IP 오류, `access_service_token` 금지(→`bearer_proxy`), `upstream_path=cloudflare_proxy` + 장문 합성 오류. `cloud_run`: 타임아웃 1–3,600초(기본 300초) > 합성 시간 | stopped VM에 붙은 static IP는 $0.005/시간 과금, 임시 외부 IP는 재시작 시 변경, `cloudflare_proxy` 업스트림은 125초 한도 잔존 |

## 검증 범위와 한계 (확인 안 함)

- **공식 문서 확인**: 2026-12-23에 Cloudflare Workers 한도·KV 읽기/전파·연결 타임아웃·DNS 프록시 상태·Access Service Token·터널 run 파라미터, Cloud Run 요청 타임아웃, GCP 외부 IP 가격·내부 DNS, Caddy `reverse_proxy` 문서를 직접 열어 확인했다. 링크는 아래에 있다.
- **GPT-SoVITS `api_v2.py` 계약**: 업스트림 `main` 소스(`api_v2.py` docstring·라우트 정의)에서 `GET`/`POST /tts`(성공 200 WAV 스트림, 실패 400 JSON), `/control`·`/set_gpt_weights`·`/set_sovits_weights`·`/set_refer_audio`를 확인했다. `/v1/audio/speech`는 `api_v2.py`에 없으므로 OpenAI 호환 클라이언트를 쓰려면 얇은 파사드가 필요하다.
- **라이브 검증하지 않은 것**: Stage 2 Workers 라우터와 Stage 3 GCP Caddy·DNS-only 레코드·방화벽·health check·1초 reload는 이 플레이북 작성 시점에 실제로 배포·실측하지 않았다. Caddy `/openapi.json` 헬스체크와 Cloud Run 대안도 라이브 확인 전이다. Stage 1 실개통 상태는 PR 본문과 운영 기록을 따른다.
- **비용 수치**: 외부 IPv4 가격은 공식 VPC 가격의 표준 VM 사용 중 $0.005/시간·미연결 예약 $0.010/시간(계정당 월 1시간 무료 티어) 기준이며, 환율·세금·VM 기종 비용은 별도다.

## 관련 플레이북

- [MCP 웹 스튜디오·Cloudflare 무료 Named Tunnel 플레이북](../mcp-web-ui-and-cf-tunnel/README.md) — Named Tunnel 대시보드 절차, `403 Just a moment...`(Bot Fight Mode), 502(내부 포트) 실측
- [mcp-web-stack 배포 플레이북](../mcp-web-stack/README.md) — Caddy Bearer 인증 프록시 패턴과 Quick Tunnel 한계
- [GCP FinOps 점검 플레이북](../gcp-finops/README.md) — 예산 알림·디스크·VM 점검, `e2-small` 상시 비용 기준선
- [TTS·STT 음성 스펙 플레이북](../tts-voice-spec/README.md) — 음성 데이터 스펙·스토리지 정책
- [TTS·VC 파이프라인 플레이북](../tts-vc-pipeline/README.md) — 데이터 준비·평가 파이프라인
- [TTS·VC 로컬 녹음 UI PoC](../tts-vc-recorder/README.md) — 로컬 녹음 도구

## 공식 문서

- Workers 한도: <https://developers.cloudflare.com/workers/platform/limits/>
- Workers KV 읽기·전파(`cacheTtl` 기본 60초, 최소 30초): <https://developers.cloudflare.com/kv/api/read-key-value-pairs/>
- Cloudflare 연결 타임아웃(Proxy Read 125초·Proxy Write 30초, Error 524): <https://developers.cloudflare.com/fundamentals/reference/connection-limits/>
- Cloudflare DNS 프록시 상태(DNS-only가 원본 IP를 응답): <https://developers.cloudflare.com/dns/proxy-status/>
- Cloudflare Access Service Token(`CF-Access-Client-Id`/`CF-Access-Client-Secret`): <https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/>
- Cloudflare Tunnel run 파라미터(`--token`, `TUNNEL_TOKEN`): <https://developers.cloudflare.com/tunnel/reference/run-parameters/>
- GPT-SoVITS `api_v2.py`: <https://github.com/RVC-Boss/GPT-SoVITS/blob/6d51ffceafbf240145619af4c92408a6e54b7924/api_v2.py>
- Caddy `reverse_proxy`(active/passive health check, transport timeouts): <https://caddyserver.com/docs/caddyfile/directives/reverse_proxy>
- Caddy CLI(`reload`, `validate`): <https://caddyserver.com/docs/command-line>
- Cloud Run 요청 타임아웃(기본 300초, 최대 3,600초): <https://cloud.google.com/run/docs/configuring/request-timeout>
- GCP 외부 IP 가격(in use $0.005/시간, unused $0.010/시간, 월 1시간 무료): <https://cloud.google.com/vpc/pricing>
- Compute Engine 내부 DNS(`.internal`, 같은 VPC·프로젝트 전용): <https://cloud.google.com/compute/docs/internal-dns>
