# 01. Stage 1 — Cloudflare Named Tunnel로 집 PC TTS 노출

[← 진입점 README](README.md) · [다음: 02-stage2-workers-canary.md →](02-stage2-workers-canary.md)

**목표:** 집 Windows PC의 Docker 컨테이너 `GPT-SoVITS-CU128`에서 도는 `api_v2.py`(기본 포트 `9880`)를 **전용 Cloudflare Named Tunnel**(예시 이름 `tts-local-home`)로 `tts.example.com`에 연결한다. 추가 비용 $0/월, 라우터 포트 포워딩 없음, 집 IP는 숨는다. 터널은 인증 경계가 아니므로 Access Service Token이나 Bearer 프록시로 **반드시 인증 게이트**를 둔다.

> 이 문서에는 실제 토큰·계정 ID·IP·도메인을 적지 않는다. `<CF_TUNNEL_TTS_LOCAL_TOKEN>`, `<CF_ACCESS_CLIENT_ID>`, `<CF_ACCESS_CLIENT_SECRET>`, `<TTS_BEARER_TOKEN>`, `tts.example.com` 같은 플레이스홀더만 쓴다. 실제 값은 로컬 vault와 `cloudflared`/프록시 환경변수에만 넣는다.

## 연결 구조

```text
인터넷 클라이언트
  │  HTTPS  https://tts.example.com/tts
  ▼
Cloudflare 엣지  ── 선택: Access 정책(Service Auth) 통과 후
  │                 (Cloudflare Tunnel, 아웃바운드 443/TCP 또는 7844/UDP — 인바운드 포트 개방 없음)
  ▼
cloudflared (집 Windows PC)
  │  Service URL:
  │    · http://127.0.0.1:9880              cloudflared를 Windows 호스트에서 직접 실행 (권장)
  │    · http://host.docker.internal:9880    cloudflared를 Windows Docker Desktop 컨테이너로 실행
  │    · http://GPT-SoVITS-CU128:9880        cloudflared를 같은 Docker 네트워크/compose에 둘 때
  ▼
[Bearer 프록시(:8080) 선택] ──▶ GPT-SoVITS api_v2.py (:9880, 자체 인증 없음)
```

- **아웃바운드만 쓴다.** `cloudflared`는 Cloudflare 엣지로 나가는 연결(`443/TCP` 또는 `7844/UDP`)만 열면 되므로 공유기 포트 포워딩·공인 IP 노출이 필요 없다. 집 PC IP는 mDNS/터널 토큰 없이는 알 수 없다.
- **터널은 인증이 아니다.** 공개 호스트명이 생겨도 `api_v2.py`에는 자체 인증이 없고, `/control`(`restart`/`exit`), `/set_gpt_weights`, `/set_sovits_weights`, `/set_refer_audio`까지 열려 있다(업스트림 소스 기준). 인증 없는 `api_v2.py`를 공개 호스트에 그대로 연결하지 않는다.

## 사전 조건

- Cloudflare Free 플랜 계정과 Cloudflare DNS에 활성화된 도메인(예시 `example.com`). Named Tunnel은 Free 플랜에서 터널 자체 추가 요금이 없다(2026-12-22 실측 기준).
- Windows 11 PC + Docker Desktop + `GPT-SoVITS-CU128` 컨테이너(`xxxxrt666/gpt-sovits:latest-cu128-lite`, 고정 태그 `cu128-lite-20260617-2d9193`), compose에 `9880:9880` 포트 매핑
  - full 이미지(`latest-cu128`)의 WebUI만 `starlette<1.0.0` 고정이 필요하고, lite 이미지와 단독 API/UI는 이 고정이 불필요하다.
- `cloudflared` 설치(Windows 호스트 직접 실행) 또는 `cloudflare/cloudflared:latest` 이미지(Docker 실행)
- 비밀값 보관: 로컬 vault(예: `CF_TUNNEL_TTS_LOCAL_TOKEN`, `CF_ACCESS_TTS_CLIENT_ID`, `CF_ACCESS_TTS_CLIENT_SECRET`, `TTS_BEARER_TOKEN` — Access 토큰은 vault 표준 항목명이고, 클라이언트 헤더·Worker env 이름 `CF_ACCESS_CLIENT_ID`/`CF_ACCESS_CLIENT_SECRET`과 구분해 적는다)
- OpenAI 호환 형태가 필요하면 얇은 파사드(아래 "API 계약" 참고)

## 1. GPT-SoVITS API 서버 준비 (Windows Docker)

`api_v2.py`의 기본 바인딩은 `127.0.0.1`이다. 호스트 포트 매핑이나 같은 Docker 네트워크의 다른 컨테이너에서 접근하려면 컨테이너 안에서 `0.0.0.0`으로 띄운다.

```powershell
docker exec -it GPT-SoVITS-CU128 python api_v2.py -a 0.0.0.0 -p 9880
```

- 호스트 공개는 `127.0.0.1:9880:9880`처럼 루프백에만 두거나, `9880:9880`으로 매핑했더라도 **Windows Defender Firewall에서 인바운드 9880을 차단**하고 공유기 포트 포워딩을 하지 않는다.
- GPU 확인(선택): `docker exec -it GPT-SoVITS-CU128 nvidia-smi`

로컬 호출 확인(PowerShell에서는 별칭 `curl` 대신 `curl.exe`를 쓴다):

```powershell
curl.exe -sS -o tts_local.wav -w "%{http_code} %{content_type}\n" `
  -X POST http://127.0.0.1:9880/tts `
  -H "Content-Type: application/json" `
  -d '{"text":"안녕하세요. 테스트입니다.","text_lang":"ko","ref_audio_path":"/workspace/GPT-SoVITS/<REF_AUDIO_REL_PATH>","prompt_text":"<REF_PROMPT_TEXT>","prompt_lang":"ko","text_split_method":"cut5","media_type":"wav"}'
```

- 기대 결과: `200 audio/wav`, 파일 크기 > 0. `ffprobe tts_local.wav`로 길이·샘플레이트를 확인한다.
- `ref_audio_path`는 **컨테이너 안 경로**다. 볼륨이 `.:/workspace/GPT-SoVITS`로 마운트돼 있으면 `/workspace/GPT-SoVITS/...` 아래 파일을 가리킨다.
- 실패하면 `400`과 JSON 오류가 돌아온다(필수 필드 누락·참조 오디오 경로 오류).

## 2. Cloudflare Named Tunnel 생성 (`tts-local-home`)

1. Cloudflare 대시보드 → **Networking > Tunnels** → **Create a tunnel**. 이름은 예시로 `tts-local-home`(이름 자체는 비밀값이 아니다).
2. 환경을 Windows 또는 Docker로 고르고 표시되는 설치 명령의 **토큰만** 분리해 vault의 `CF_TUNNEL_TTS_LOCAL_TOKEN`에 저장한다. 토큰은 `eyJ`로 시작하는 형태다.
   - 설치 명령을 클립보드/파일에 임시로 캡처했다면 토큰 분리 뒤 임시 사본을 지운다.
   - 토큰은 문서·스크립트·셸 히스토리·저장소에 남기지 않는다. 대시보드 Overview에서 회전(Rotate token)할 수 있다.
3. **Routes 탭 → Add route → Published application**에서 공개 호스트명 `tts.example.com`을 원본에 연결한다.

| 서브도메인 | 도메인 | 경로 | Service URL | 언제 쓰나 |
| --- | --- | --- | --- | --- |
| `tts` | `example.com` | (빈 값) | `http://127.0.0.1:9880` | `cloudflared`를 **Windows 호스트에서 직접** 실행할 때 (권장: 가장 단순) |
| `tts` | `example.com` | (빈 값) | `http://host.docker.internal:9880` | `cloudflared`를 **Windows Docker Desktop 컨테이너**로 따로 띄울 때. 호스트에 게시된 9880으로 접근한다 |
| `tts` | `example.com` | (빈 값) | `http://GPT-SoVITS-CU128:9880` | `cloudflared`를 `GPT-SoVITS-CU128`과 **같은 Docker 네트워크/compose**에 둘 때. 컨테이너/서비스 이름이 내부 DNS로 풀린다 |

주의:

- Docker Desktop 컨테이너에서 `host.docker.internal`을 쓸 때는 `--add-host=host.docker.internal:host-gateway`를 붙인다(Docker Desktop은 기본 제공, Linux Docker Engine은 이 옵션이 필요).
- 호스트 포트를 `127.0.0.1:9880:9880`으로만 게시했다면 Docker 컨테이너에서 `host.docker.internal:9880`이 닿지 않을 수 있다. 이 경우 호스트에서 `cloudflared`를 직접 실행하고 `http://127.0.0.1:9880`을 쓴다.
- `GPT-SoVITS-CU128`은 compose 서비스/컨테이너 이름이므로 같은 네트워크에 있어야 풀린다. 다른 compose 프로젝트의 컨테이너라면 `--network <GPT_SOVITS_NETWORK>`로 합류시킨다.
- 서브도메인에 기존 CNAME이 있으면 충돌하므로 먼저 정리한다.

## 3. `cloudflared` 실행 (정확한 명령과 플레이스홀더)

공식 run 파라미터: `cloudflared tunnel run --token` 또는 같은 의미의 `TUNNEL_TOKEN` 환경변수(<https://developers.cloudflare.com/tunnel/reference/run-parameters/>).

**A) Windows 호스트에서 직접 — 환경변수로 토큰 주입 (권장)**

```powershell
# PowerShell 7.1+: 입력값이 화면에 보이지 않는다. 5.1이면 Read-Host -AsSecureString을 쓰고
# .NET NetworkCredential로 값을 꺼내 환경변수에 넣는다.
$env:TUNNEL_TOKEN = Read-Host -MaskInput
cloudflared tunnel run --no-autoupdate
Remove-Item Env:TUNNEL_TOKEN
```

**B) 정확한 `--token` 인자 형태 (플레이스홀더)**

```powershell
cloudflared tunnel run --no-autoupdate --token <CF_TUNNEL_TTS_LOCAL_TOKEN>
```

> `--token` 인자는 프로세스 목록·셸 히스토리에 남기 쉬우므로 문서 예시를 그대로 붙여 넣지 말고, vault에서 실제 값으로 치환하거나 A의 환경변수 형태를 쓴다.

**C) Windows Docker Desktop 컨테이너**

```powershell
# $env:TUNNEL_TOKEN 에 vault에서 꺼낸 값을 넣은 뒤 실행 (토큰을 명령줄에 쓰지 않는다)
docker run -d --name cloudflared-tts-local-home --restart unless-stopped `
  --add-host=host.docker.internal:host-gateway `
  -e TUNNEL_TOKEN `
  cloudflare/cloudflared:latest tunnel --no-autoupdate run
docker logs --tail 30 cloudflared-tts-local-home
```

**D) 같은 compose 네트워크에 서비스로 추가** (Service URL `http://GPT-SoVITS-CU128:9880`과 짝)

```yaml
services:
  cloudflared-tts:
    image: cloudflare/cloudflared:latest
    restart: unless-stopped
    command: tunnel --no-autoupdate run
    environment:
      - TUNNEL_TOKEN   # 값은 .env/vault로 주입하고 compose 파일에 적지 않는다
```

- 대시보드 Tunnel Overview에서 커넥터가 Healthy로 보이는지 확인한다.
- 토큰이 새거나 회전했다면 대시보드에서 토큰을 회전하고 커넥터를 재시작/재생성한다.

## 4. 인증 강화 (필수, 둘 중 하나 이상)

### 4-A. Cloudflare Access Service Token

1. Zero Trust → **Access controls > Service credentials > Service Tokens > Create Service Token**. 이름·유효기간을 정하고 생성한다.
   - Client ID/Client Secret은 생성 시 **한 번만** 보인다. vault 표준 항목명 `CF_ACCESS_TTS_CLIENT_ID`/`CF_ACCESS_TTS_CLIENT_SECRET`에 저장하고, 클라이언트 헤더 값은 `<CF_ACCESS_CLIENT_ID>`/`<CF_ACCESS_CLIENT_SECRET>`으로 표기한다. 새 토큰 시크릿은 `cfast_` 접두 형식일 수 있고, 기존 토큰은 64자 hex일 수 있다.
2. **Access controls > Applications**에서 Self-hosted 애플리케이션을 추가한다: 도메인 `tts.example.com`.
3. 정책 동작을 **Service Auth**로 두고 Include 규칙에 방금 만든 Service Token을 넣는다. 정책 동작이 Allow면 Access가 IdP 로그인으로 보내므로 비대화형 클라이언트는 통과하지 못한다.
4. 클라이언트는 두 헤더를 보낸다(공식 문서: <https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/>):

```text
CF-Access-Client-Id: <CF_ACCESS_CLIENT_ID>
CF-Access-Client-Secret: <CF_ACCESS_CLIENT_SECRET>
```

- 헤더 이름은 HTTP에서 대소문자를 구분하지 않는다(API 문서 표기는 `CF-Access-Client-ID`).
- 2026-10-05 이후 생성된 Zero Trust 조직은 **Strict service token authentication**이 기본 켜짐이다: 인증 실패 시 로그인 페이지로 302 리다이렉트하지 않고 401/403을 돌려주며, Service Auth 정책만 허용한다. 기존 조직도 켜 두는 것을 권장한다.
- `Authorization` 헤더 하나만 보낼 수 있는 클라이언트는 Access 앱 설정 `read_service_tokens_from_header: "Authorization"`으로 단일 헤더 인증을 쓸 수 있다(값은 JSON `{"cf-access-client-id": "...", "cf-access-client-secret": "..."}`). 확인 안 함: 이 앱의 실제 응답 동작.
- **Free 플랜 주의**: Bot Fight Mode가 켜져 있으면 비브라우저 API 호출에 `403 Just a moment...` 챌린지를 돌려줄 수 있고, Free 플랜에서는 WAF custom rule로 이 모드를 건너뛸 수 없다. `tts.example.com`의 API 호출이 `403`이면 Security 설정에서 Bot Fight Mode를 끄거나 관련 설정을 점검한다(대시보드 절차는 [MCP 웹 Named Tunnel 플레이북의 02 모듈](../mcp-web-ui-and-cf-tunnel/02-cloudflare-free-named-tunnel.md#2-중요-트러블슈팅-403-just-a-moment) 참고).

### 4-B. Bearer 인증 프록시 (Access를 쓰지 않거나 Stage 3 전환 예정일 때)

`api_v2.py` 앞에 Bearer 토큰을 검증하는 얇은 리버스 프록시를 둔다. Caddy 예시(호스트 또는 같은 Docker 네트워크):

```caddy
:8080 {
	@unauthorized not header Authorization "Bearer {$TTS_BEARER_TOKEN}"
	handle @unauthorized {
		respond "401 Unauthorized" 401
	}
	handle {
		reverse_proxy 127.0.0.1:9880
	}
}
```

- 터널 Service URL을 이 프록시(`http://127.0.0.1:8080` 또는 컨테이너 이름 `:8080`)로 바꾼다.
- `TTS_BEARER_TOKEN`은 환경변수/vault에서 주입하고 파일·저장소에 쓰지 않는다. 401에 `WWW-Authenticate`를 보내지 않는 것은 의도적이다(정적 Bearer만 받고 OAuth 디스커버리를 구현하지 않는다).
- 같은 방식은 [mcp-web-stack의 04-tunnel-auth.md](../mcp-web-stack/04-tunnel-auth.md)에 더 자세히 있다.

### 절대 하지 말 것

- 인증 없는 `api_v2.py:9880`을 터널 공개 호스트에 그대로 연결하지 않는다.
- 공유기에서 9880/8080 포트 포워딩을 열지 않는다. Windows Defender Firewall 인바운드도 차단한다.
- 토큰을 문서·채팅·커밋·스크린샷에 남기지 않는다.

## 5. 외부 HTTPS 검증

```powershell
# (1) 무인증 요청은 오디오를 주면 안 된다 (401/403 또는 Access 리다이렉트 계열)
curl.exe -sS -o NUL -w "%{http_code} %{content_type}\n" https://tts.example.com/tts

# (2) Access Service Token을 넣은 정상 POST (오디오 저장)
$env:CF_ACCESS_CLIENT_ID = "<CF_ACCESS_CLIENT_ID>"      # 실제 값은 vault에서 주입
$env:CF_ACCESS_CLIENT_SECRET = "<CF_ACCESS_CLIENT_SECRET>"
$env:TTS_BEARER_TOKEN = "<TTS_BEARER_TOKEN>"            # (3)의 Bearer 프록시를 쓸 때만 vault에서 주입
curl.exe -sS -o tts_edge.wav -D edge_headers.txt -w "%{http_code} %{content_type}\n" `
  -X POST "https://tts.example.com/tts" `
  -H "CF-Access-Client-Id: $env:CF_ACCESS_CLIENT_ID" `
  -H "CF-Access-Client-Secret: $env:CF_ACCESS_CLIENT_SECRET" `
  -H "Content-Type: application/json" `
  -d '{"text":"안녕하세요. 터널 검증입니다.","text_lang":"ko","ref_audio_path":"/workspace/GPT-SoVITS/<REF_AUDIO_REL_PATH>","prompt_text":"<REF_PROMPT_TEXT>","prompt_lang":"ko","media_type":"wav"}'
Select-String -Path edge_headers.txt -Pattern 'HTTP/|content-type|cf-mitigated|server'
ffprobe tts_edge.wav

# (3) Bearer 프록시를 쓴 경우
curl.exe -sS -o tts_edge_bearer.wav -w "%{http_code} %{content_type}\n" `
  -X POST "https://tts.example.com/tts" `
  -H "Authorization: Bearer $env:TTS_BEARER_TOKEN" `
  -H "Content-Type: application/json" `
  -d '{"text":"안녕하세요. Bearer 검증입니다.","text_lang":"ko","ref_audio_path":"/workspace/GPT-SoVITS/<REF_AUDIO_REL_PATH>","prompt_text":"<REF_PROMPT_TEXT>","prompt_lang":"ko","media_type":"wav"}'
```

기대 기준:

| 검사 | 기대 |
| --- | --- |
| 무인증 `POST /tts` | `401`/`403`(또는 Access 302). `200 audio/wav`면 인증 게이트가 없는 것이므로 즉시 터널 라우트를 멈춘다 |
| 토큰 포함 `POST /tts` | `200`, `content-type: audio/wav`, 파일 크기 > 0, `ffprobe`로 길이 확인 |
| 응답 헤더 | `cf-mitigated: challenge`가 없어야 한다 |
| 로컬 vs 엣지 | 같은 입력으로 로컬 `127.0.0.1:9880`과 엣지 결과의 길이·형식이 맞는지 비교 |

## 6. API 계약: 오디오 반환과 비동기 작업

### 6-A. `api_v2.py`가 실제로 제공하는 것 (업스트림 소스 확인)

- `GET /tts`와 `POST /tts`: 성공 시 **WAV 오디오 스트림(HTTP 200)**, 실패 시 오류 JSON(HTTP 400).
- `POST /tts` JSON 필드(주요): `text`, `text_lang`, `ref_audio_path`, `prompt_text`, `prompt_lang`(필수 계열), `media_type`(`wav`), `streaming_mode`(`0`/`1`/`2`/`3` 또는 `true`/`false`), `text_split_method`, `speed_factor`, `seed` 등.
- 그 밖에 `/control`(`restart`/`exit`), `/set_gpt_weights`, `/set_sovits_weights`, `/set_refer_audio`가 **인증 없이** 열려 있다 → 반드시 인증 게이트 뒤에 둔다.
- 합성 파이프라인은 하나의 `asyncio.Lock`으로 직렬화된다. 동시 요청이 몰리면 뒤 요청은 앞 합성이 끝날 때까지 기다리므로 125초 타임아웃에 가까워질 수 있다.
- **확인 안 함**: `api_v2.py` 업스트림에는 OpenAI 방식 `POST /v1/audio/speech`가 없다(2026-12-23 `main` 소스의 라우트 정의 확인). OpenAI 호환 클라이언트가 필요하면 아래 파사드를 둔다.

### 6-B. OpenAI 호환 파사드 계약(필요할 때만)

| 항목 | 값 |
| --- | --- |
| 엔드포인트 | `POST /v1/audio/speech` |
| 요청 JSON | `{"model":"tts-local","input":"<TEXT>","voice":"<VOICE_ID>","response_format":"wav"}` |
| 성공 응답 | `200`, `Content-Type: audio/wav` (MP3로 변환하면 `audio/mpeg`) |
| 실패 응답 | `400`/`401`/`502` JSON 오류 |
| 내부 동작 | `input` → `text`, `text_lang="ko"`, `voice` → 미리 정한 `ref_audio_path`·`prompt_text`·`prompt_lang`으로 매핑해 `api_v2.py`의 `/tts`를 호출한다. 인증 게이트는 파사드 또는 Cloudflare Access가 담당한다 |

### 6-C. 장문 합성용 비동기 작업 패턴 (`POST /jobs` → `GET /jobs/{id}/audio`)

합성이 125초 프록시 읽기 한도에 가까워지면 한 요청에서 끝까지 기다리지 않는다.

| 단계 | 요청 | 응답 |
| --- | --- | --- |
| 제출 | `POST /jobs` JSON `{"text":"<TEXT>","voice":"<VOICE_ID>"}` | `202 Accepted` `{"job_id":"<JOB_ID>","status":"queued","status_url":"https://tts.example.com/jobs/<JOB_ID>"}` |
| 상태 | `GET /jobs/{id}` | `200` `{"job_id":"<JOB_ID>","status":"queued|running|done|failed"}` (모르는 ID는 `404`) |
| 오디오 | `GET /jobs/{id}/audio` | 대기 중 `202` + `Retry-After` / 완료 `200` `audio/wav`(또는 `audio/mpeg`) / 실패 `409` |

- 각 HTTP 요청은 짧게 끝나므로 125초 한도를 피한다. 큐·작업 상태는 원본(집 PC) 또는 Stage 2에서는 Durable Object에 둔다(KV는 전파가 최대 30–60초 늦을 수 있어 폴링 상태 저장에 부적합).
- 이 패턴은 선택 사항이며, 문장을 3–10초 조각으로 나눠 요청하는 것만으로도 대부분 충분하다.

## 7. 문제 해결

| 증상 | 점검 | 조치 |
| --- | --- | --- |
| `502`/`530` | 커넥터 로그(`docker logs` 또는 `cloudflared` 출력), Service URL의 호스트·포트 | 커넥터가 떠 있는지, `http://127.0.0.1:9880`/`http://host.docker.internal:9880`/`http://GPT-SoVITS-CU128:9880` 중 실제 경로와 맞는지 확인. `cloudflared`를 다른 compose 네트워크에 띄웠으면 `GPT-SoVITS-CU128` DNS가 안 풀린다 |
| `403 Just a moment...` | 응답 헤더 `cf-mitigated` | Bot Fight Mode/브라우저 무결성 검사가 비브라우저 호출을 막는지 확인. Free 플랜은 Bot Fight Mode를 WAF skip할 수 없다 |
| Access 로그인 HTML·302 | Access 앱 정책 동작, 헤더 이름·값, 토큰 만료 | 정책을 `Service Auth`로 바꾸고 `CF-Access-Client-Id`/`CF-Access-Client-Secret` 헤더가 실제 값인지 확인 |
| `401 Unauthorized` (Bearer 프록시) | `Authorization: Bearer <TTS_BEARER_TOKEN>` 헤더, 프록시 환경변수 | 클라이언트 헤더와 `TTS_BEARER_TOKEN`을 맞춘다. 401에 `WWW-Authenticate`가 없는 것은 정상 |
| `524` | 합성 시간, 대기열 | 문장 분할·`streaming_mode`·비동기 `POST /jobs` 검토. 근본 해결은 [Stage 3](03-stage3-gcp-caddy-dnsonly.md) |
| `400` JSON(로컬도 실패) | `api_v2.py` 로그, 필수 필드(`text`, `text_lang`, `ref_audio_path`, `prompt_lang`) | 누락 필드를 채우고 `ref_audio_path`가 **컨테이너 안 경로**인지 확인 |
| 로컬 연결 거부 | `api_v2.py` 바인딩 | 컨테이너 안에서 `-a 0.0.0.0 -p 9880`으로 실행했는지 확인(기본값 `127.0.0.1`) |
| `no such host GPT-SoVITS-CU128` | 커넥터가 같은 Docker 네트워크인지 | `--network`로 합류하거나 `host.docker.internal:9880`으로 바꾼다 |
| `invalid tunnel secret`/터널 연결 401 | 토큰 회전 여부, 복사 오류 | 대시보드에서 토큰을 회전하고 vault·커넥터를 갱신한다 |
| PowerShell에서 `curl`이 다르게 동작 | PowerShell 별칭 | `curl.exe`를 쓴다 |
| 터널은 Healthy인데 응답 없음 | `api_v2.py` 직렬 lock 대기, GPU 메모리 | 대기열을 확인하고 문장을 나누거나 비동기로 전환한다 |

## 변수명 표

| 변수/자리표시자 | 위치 | 설명 |
| --- | --- | --- |
| `<CF_TUNNEL_TTS_LOCAL_TOKEN>` | 로컬 vault → `TUNNEL_TOKEN` 환경변수/`--token` | Named Tunnel 토큰. `eyJ` 형태 |
| `<CF_TUNNEL_ID>` | Cloudflare 대시보드 | 터널 식별자(UUID). 문서에 적지 않는다 |
| `<CF_ACCESS_CLIENT_ID>`, `<CF_ACCESS_CLIENT_SECRET>` | 로컬 vault 항목 `CF_ACCESS_TTS_CLIENT_ID`/`CF_ACCESS_TTS_CLIENT_SECRET` → 클라이언트 헤더 `CF-Access-Client-Id`/`CF-Access-Client-Secret` | Access Service Token |
| `<TTS_BEARER_TOKEN>` | vault → 프록시 환경변수/클라이언트 헤더 | Bearer 프록시 토큰(Stage 3 Caddy와 같은 이름) |
| `<TTS_HOST>` / `tts.example.com` | Cloudflare DNS·터널 라우트 | 공개 호스트명 |
| `<REF_AUDIO_REL_PATH>`, `<REF_PROMPT_TEXT>` | 요청 JSON | 컨테이너 안 참조 오디오 경로와 대본 |
| `<JOB_ID>` | `POST /jobs` 응답 | 비동기 작업 ID |

## 로드맵

- Stage 1 실개통 뒤 실제 지연(p50/p95)을 측정해 125초 여유와 Stage 2 필요 여부를 판단한다.
- `api_v2.py` `/openapi.json` 헬스 엔드포인트는 Stage 3 Caddy health check에서 다시 확인한다.

## 관련 자료

- [진입점 README](README.md) · [다음: 02-stage2-workers-canary.md →](02-stage2-workers-canary.md)
- [Cloudflare Tunnel run parameters](https://developers.cloudflare.com/tunnel/reference/run-parameters/)
- [Cloudflare Access Service tokens](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/)
- [Cloudflare 연결 타임아웃](https://developers.cloudflare.com/fundamentals/reference/connection-limits/)
- [GPT-SoVITS api_v2.py](https://github.com/RVC-Boss/GPT-SoVITS/blob/6d51ffceafbf240145619af4c92408a6e54b7924/api_v2.py)
