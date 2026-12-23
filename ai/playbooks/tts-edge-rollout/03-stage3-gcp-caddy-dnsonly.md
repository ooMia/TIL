# 03. Stage 3 — GCP e2-small Caddy DNS-only 프록시

[← 이전: 02-stage2-workers-canary.md](02-stage2-workers-canary.md) · [진입점 README](README.md)

**목표:** Stage 1/2의 Cloudflare 한도(Proxy Read 125초·Proxy Write 30초, KV 전파 30–60초)가 실제로 발목을 잡을 때만 기존 상시 GCP `e2-small` VM을 **Caddy 리버스 프록시 전용**으로 쓴다. 추론은 집 Windows PC의 RTX 4060 `GPT-SoVITS-CU128`에 그대로 둔다. `tts.example.com`의 A 레코드를 **DNS-only** (회색 구름)로 `<VM_PUBLIC_IP>`에 연결하면 Cloudflare 프록시 타임아웃을 우회하고, Caddy 로컬 reload로 1초 이내 롤백 목표와 active health check 서킷브레이커를 얻는다.

> 이 문서에는 실제 토큰·프로젝트 ID·IP·도메인·이메일을 적지 않는다. `<VM_PUBLIC_IP>`, `<HOME_MESH_IP>`, `<TTS_BEARER_TOKEN>`, `<ACME_EMAIL>` 같은 플레이스홀더만 쓴다. 실제 값은 GCP 콘솔·로컬 vault·VM의 `EnvironmentFile`(chmod 600)에만 둔다.

## 언제 올리나 (Stage 3 진입 조건)

- 합성 p95가 125초에 근접해 `524`가 잦고, 문장 분할·비동기 `POST /jobs`로도 해결되지 않거나 **단일 응답이 125초를 넘어야** 한다.
- **전역 롤백을 10초 안에** 보장해야 한다(KV는 기본 60초·최소 30초 전파).
- Workers Free 일 100,000요청(`Error 1027`)·요청당 CPU 10 ms(`Error 1102`)를 지속적으로 넘는다.
- 헬스체크 기반 자동 우회(서킷브레이커)가 필요하다.

## 연결 구조 — 중요한 전제: Caddy→집 PC 구간이 Cloudflare를 다시 지나면 안 된다

```text
클라이언트
  │  HTTPS https://tts.example.com
  ▼
Cloudflare DNS (A 레코드, Proxy status = DNS only 회색 구름)
  │  DNS 응답 = <VM_PUBLIC_IP>  (Cloudflare 프록시를 거치지 않음 → 125초/30초 한도 없음)
  ▼
GCP e2-small VM: Caddy :443 (자동 HTTPS)
  · Bearer 인증 게이트 (401)
  · active health check + passive failover (lb_policy first)
  · reverse_proxy 127.0.0.1:9880  (reverse SSH) 또는 <HOME_MESH_IP>:9880 (WireGuard/Tailscale)
  │
  ▼
집 Windows PC: GPT-SoVITS api_v2.py :9880 (추론)
```

**DNS-only만으로는 125초가 사라지지 않는다.** Caddy가 집 PC 원본으로 프록시할 때 그 트래픽이 다시 Cloudflare 프록시(예: `https://tts-origin.example.com` 같은 터널 호스트명)를 지나면, 그 구간에 Cloudflare Proxy Read 125초·Write 30초가 다시 적용된다(공식 연결 타임아웃 문서: Cloudflare Tunnel published application에는 CDN 한도와 터널 원본 파라미터가 함께 적용되고 짧은 쪽이 이긴다). 그래서 장시간 합성을 위한 Stage 3은 **`upstream_path: direct_mesh_or_ssh`**가 필요하다. 검증기는 `cloudflare_proxy` 업스트림에 100초 초과 합성을 붙이면 오류로 거부한다.

집 PC로 가는 직접 경로 두 가지(하나를 고른다):

1. **reverse SSH 터널 (가장 단순)**: 집 PC에서 VM으로 아웃바운드 SSH 연결을 유지하고 VM 루프백에 원본을 게시한다.

```powershell
# 집 Windows PC에서 실행. VM sshd 기본 GatewayPorts no라 VM 127.0.0.1에만 바인딩된다.
ssh -N -R 127.0.0.1:9880:127.0.0.1:9880 <VM_USER>@<VM_PUBLIC_IP> `
  -i <SSH_KEY_PATH> -o ServerAliveInterval=30 -o ServerAliveCountMax=3
```

   - VM의 Caddy 업스트림은 `127.0.0.1:9880`이 된다.
   - Windows 서비스(작업 스케줄러/NSSM 등)로 자동 재시작시킨다. SSH 키·설정은 저장소에 넣지 않는다.

2. **WireGuard/Tailscale 같은 사설 메시**: 집 PC와 VM을 같은 메시에 넣고 VM에서 `http://<HOME_MESH_IP>:9880`으로 접근한다.

   - Caddy `reverse_proxy <HOME_MESH_IP>:9880`.
   - 메시는 아웃바운드/WireGuard UDP 통신이므로 공유기 포트 포워딩이 필요 없다.

둘 다 내려가면 Caddy의 health check가 원본을 unhealthy로 표시하고, 설정해 둔 보조 업스트림이 있으면 그쪽으로 우회한다.

## 사전 조건

- 기존 상시 GCP `e2-small` VM(2 공유 vCPU, 약 2GB RAM)과 임시/고정 외부 IP. VM은 TTS 추론을 돌리지 않는다. Caddy만 올린다
- Cloudflare DNS에 `example.com` 존, GCP VPC 방화벽 규칙 편집 권한
- VM에 Caddy 2, systemd(또는 동등 서비스 관리자)
- VM에서 집 PC로 `direct_mesh_or_ssh` 경로가 연결돼 있음
- 비밀값: VM의 `/etc/caddy/tts-edge.env`(chmod 600)에 `TTS_BEARER_TOKEN=<...>`, 소유자 root(또는 caddy), 저장소 밖

## 1. DNS-only A 레코드

Cloudflare DNS → **Add record**:

| Type | Name | IPv4 address | Proxy status | TTL |
| --- | --- | --- | --- | --- |
| A | `tts` | `<VM_PUBLIC_IP>` | **DNS only (회색 구름)** | Auto |

- DNS-only 레코드는 질의자에게 실제 원본 IP `<VM_PUBLIC_IP>`를 그대로 응답한다([Cloudflare DNS 프록시 상태 문서](https://developers.cloudflare.com/dns/proxy-status/)). Cloudflare의 DDoS·WAF·캐시·HTTP 분석은 이 트래픽에 적용되지 않는다.
- `nslookup tts.example.com`이 `<VM_PUBLIC_IP>`를 보여 주는 것은 Stage 3에서는 **의도된 동작**이다. 집 PC IP는 메시/역터널 아웃바운드라 계속 숨는다.
- 레코드를 프록시(주황 구름)로 바꾸면 125초/30초 한도가 돌아오고 VM IP는 숨는다. Stage 3의 목적과 바꿔 쓰지 않는다.

## 2. Caddy 리버스 프록시 설정 템플릿

`/etc/caddy/tts-edge.env`(chmod 600, systemd `EnvironmentFile`):

```dotenv
TTS_BEARER_TOKEN=<TTS_BEARER_TOKEN>
```

`/etc/caddy/Caddyfile`:

```caddy
{
	email <ACME_EMAIL>
}

tts.example.com {
	encode zstd gzip

	@unauthorized not header Authorization "Bearer {$TTS_BEARER_TOKEN}"
	handle @unauthorized {
		respond "401 Unauthorized" 401
	}

	handle {
		# primary: reverse SSH(127.0.0.1:9880) 또는 메시(<HOME_MESH_IP>:9880).
		# 두 번째 업스트림(예: 카나리 reverse SSH 127.0.0.1:9881)이 있으면 lb_policy first로 우회한다.
		reverse_proxy 127.0.0.1:9880 <CANARY_UPSTREAM> {
			lb_policy first
			lb_retries 1
			lb_try_duration 5s

			# active health check: api_v2.py는 FastAPI 기본 앱이라 /openapi.json(200)을 제공한다(소스 확인, 실측 확인 필요).
			health_uri /openapi.json
			health_interval 5s
			health_timeout 2s
			health_passes 1
			health_fails 2
			health_status 200

			# passive health check(보조)
			fail_duration 30s
			max_fails 3
			unhealthy_status 5xx

			# 업스트림 응답 대기(Cloudflare 프록시를 안 거치므로 125초 제한이 없다)
			transport http {
				response_header_timeout 600s
				read_timeout 600s
				write_timeout 600s
			}
			flush_interval -1
			header_up X-Real-IP {remote_host}
		}
	}
}
```

- **단일 업스트림만 쓸 때**: `<CANARY_UPSTREAM>`을 지우고 `lb_policy first`·`lb_retries`·`lb_try_duration`도 지운다. active health check가 실패하면 해당 업스트림을 unhealthy로 표시해 요청을 보내지 않는다(보조가 없으면 503).
- **health check 대상**: `api_v2.py`는 `APP = FastAPI()` 기본값으로 `/docs`·`/openapi.json`을 제공한다(업스트림 소스 기준). 만약 막아 두었거나 응답이 느리면, `health_port 9880`(TCP 확인) 또는 루프백에 작은 `/healthz` 사이드카를 두고 `health_upstream 127.0.0.1:<PORT>`로 바꾼다. **확인 안 함**: `/openapi.json` health_uri의 라이브 응답.
- **감지 시간**: active health check는 대략 `health_interval × health_fails`(여기서는 약 10초) 뒤 unhealthy로 바뀐다. 더 빠르게 하려면 interval을 줄인다(CPU·로그 증가와 맞바꾼다).
- **인증**: 정적 Bearer만 받고 `WWW-Authenticate`는 보내지 않는다(의도적). 401은 `WWW-Authenticate`가 없는 것을 확인한다.
- **타임아웃**: Caddy `http` transport의 `response_header_timeout`·`read_timeout`·`write_timeout` 기본값은 "No timeout"이다([Caddy reverse_proxy 문서](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)). 위 600초는 예시이며 합성 p95보다 크게, 1–3,600초 범위에서 정한다.
- **TLS**: 도메인 이름이 있고 80/443이 열려 있으면 Caddy가 자동 HTTPS(ACME)를 처리한다. `email <ACME_EMAIL>`은 알림용 자리표시자다.
- 적용 전 검증과 reload:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy      # 또는: caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
```

### 1초 이내 로컬 롤백

- Caddy 설정 파일에서 업스트림 순서·주소를 바꾸고 `caddy reload`(또는 Caddy admin API `POST http://127.0.0.1:2019/load`, 기본 리스너는 localhost)로 **프로세스 재시작 없이** 새 설정을 적용한다. 목표 시간은 1초 이내다(검증기 `rollback_seconds <= 1`).
- **확인 안 함**: 실제 VM에서 reload 지연을 ms 단위로 측정하지 않았다. "로컬 파일 + graceful reload"라 네트워크 전파(30–60초)보다 훨씬 빠르다는 설계 근거만 둔다.
- 원복 절차: ① 업스트림 순서/주소 원복 → `caddy reload` 또는 `systemctl reload caddy` ② 문제가 지속되면 DNS 레코드를 프록시로 바꾸거나 삭제 ③ 방화벽 규칙 비활성화 ④ 예약 static IP를 해제.

## 3. IP 노출의 의미와 방화벽 강화

DNS-only로 바꾸는 순간 누구나 `nslookup tts.example.com`으로 **VM의 공개 IP를 볼 수 있다**. Cloudflare의 DDoS·WAF·캐시·HTTP 분석은 적용되지 않으므로 VM에서 직접 막아야 한다.

| 항목 | 권장 설정 | 이유 |
| --- | --- | --- |
| 인바운드 80/TCP, 443/TCP | 인터넷에서 VM(대상 태그 예: `tts-edge`)으로 허용 | Caddy 자동 HTTPS(ACME HTTP-01)와 공개 HTTPS. 80은 ACME 리다이렉트용 |
| 인바운드 22/TCP(SSH) | 관리 IP 또는 IAP 터널 범위로만 허용 | 기본 VPC의 `default-allow-ssh`처럼 `0.0.0.0/0`에서 22를 여는 규칙이 있으면 삭제·축소한다 |
| 그 밖의 모든 인바운드 | 거부 | 기본 거부가 유지돼야 한다. 9880·8080·2019·8765 등을 공개하지 않는다 |
| Caddy admin API | 기본 `localhost:2019`만 | 원격에서 Caddy 설정을 바꾸지 못하게 한다 |
| `api_v2.py` 업스트림 | VM `127.0.0.1:9880`(reverse SSH) 또는 사설 메시 IP만 | 원본 API가 인터넷에 직접 노출되지 않는다 |
| TLS | Caddy 자동 HTTPS, TLS 1.2+ | DNS-only에서는 Cloudflare가 TLS를 종료해 주지 않는다 |
| Bearer 인증 | `TTS_BEARER_TOKEN` 필수, 401에 `WWW-Authenticate` 없음 | Access Service Token은 Cloudflare 엣지를 거쳐야 하므로 DNS-only에서는 동작하지 않는다 |
| 패치·로그 | OS·Caddy 정기 업데이트, Caddy 접근 로그 점검 | 노출 IP 대상 스캔·침입 시도를 관측한다 |
| 레이트 리밋 | 표준 Caddy에는 내장 L7 레이트 리밋이 없다. 필요하면 경량 제한/방화벽/fail2ban 등 별도 수단 검토 | Cloudflare L7 기능을 쓸 수 없다 |

- `e2-small`은 2 공유 vCPU·약 2GB RAM이다. Caddy 리버스 프록시만 얹는 용도이며(기존 GCP FinOps 기준선에서 컨테이너 8개 합이 1.9GiB 중 약 900MiB), **TTS 추론은 절대 이 VM에서 돌리지 않는다**.
- Stage 3을 거두면 DNS 레코드를 프록시로 되돌리거나 삭제하고, 방화벽 규칙·reverse SSH 서비스·고정 IP를 정리한다.

## 4. 고정 외부 IP FinOps 메모 (공식 가격 기준, 2026-12-23)

출처: <https://cloud.google.com/vpc/pricing>

| 상태 | 요율(표준 VM 기준) | 30일 환산 예시 |
| --- | --- | --- |
| VM에 연결되어 **사용 중**(in use)인 static·ephemeral 외부 IPv4 | **$0.005/시간** | 약 $3.65/월 |
| 예약만 되고 VM에 연결되지 않은 static IP(**RESERVED**) | **$0.010/시간** | 약 $7.30/월 |
| forwarding rule·Cloud VPN 공개 IP 등 | 무료 | — |
| 무료 티어 | 계정당 월 1시간(대부분 리전) | — |

- Google Cloud는 **VM에 연결돼 있으면 VM이 running인지 stopped인지와 무관하게 "in use"로 본다**. 즉:
  - **고정 IP를 VM에 붙여 둔 동안 VM을 정지해도 $0.005/시간이 계속 과금된다.**
  - VM을 삭제하거나 IP를 떼어 내면 상태가 `RESERVED`가 되어 더 비싼 **$0.010/시간**이 과금된다. 쓰지 않으면 `gcloud compute addresses delete <ADDRESS_NAME> --region <REGION>`으로 즉시 **해제**(release)한다.
- 기존 VM이 이미 임시(ephemeral) 외부 IP를 쓰고 있다면 그 IP도 in use로 **같은 $0.005/시간**이다. DNS-only가 깨지지 않게 고정 IP로 승격해도 사용 중 요율은 그대로이고, VM 정지·재시작 때 IP가 바뀌지 않는 이점만 더해진다. "붙어 있으면 무료"가 아니다.
- `e2-small` 상시 VM·디스크 비용은 별도다(기존 GCP FinOps 플레이북의 `e2-small` 약 US$15.23/월 기준선은 VM 견적이며, 외부 IP 과금은 별개). 예산 알림·스크립트로 상시 점검한다: [GCP FinOps 점검 플레이북](../gcp-finops/README.md).
- 검증기가 `static_ip_reserved=true` + `static_ip_attached=false`를 오류로, `vm_state=stopped` + 연결된 static IP를 경고로 표시한다.

## 5. Cloud Run(`*.run.app`) 비교

GCP Compute Engine VM에는 `*.run.app` 같은 공개 별명 도메인이 없다. 내부 DNS는 **같은 VPC·프로젝트 안에서만** 풀리는 `.internal` 도메인(`<INSTANCE_NAME>.<ZONE>.c.<PROJECT_ID>.internal`, 또는 프로젝트 전역 DNS면 `<INSTANCE_NAME>.c.<PROJECT_ID>.internal`)만 자동으로 제공한다([Compute Engine 내부 DNS](https://cloud.google.com/compute/docs/internal-dns)). VM을 공개하려면 커스텀 도메인의 DNS-only A 레코드(또는 외부 로드밸런서)가 필요하다. 반면 Cloud Run을 쓰면 `https://<service>-<hash>.<region>.run.app` 형태의 Google 관리 HTTPS 주소가 기본으로 생긴다.

| 비교 항목 | GCP `e2-small` Caddy + DNS-only A 레코드 | Cloud Run(`*.run.app`) |
| --- | --- | --- |
| 공개 주소 | `https://tts.example.com` (DNS-only A → `<VM_PUBLIC_IP>`) | `https://<service>-<hash>.<region>.run.app` (커스텀 도메인 매핑도 가능) |
| IP 노출 | VM 공개 IP 노출 | Google 관리 주소(원본 VM IP를 숨김) |
| 요청 타임아웃 | Caddy `response_header_timeout`·`read_timeout` 설정(예: 600초, 1–3,600초 범위) | 기본 **300초**(5분), 최대 **3,600초**(60분). 초과 시 `504`. 15분 초과는 재시도·재개 가능한 핸들러 권장([Cloud Run 요청 타임아웃](https://cloud.google.com/run/docs/configuring/request-timeout)) |
| 집 PC GPU 추론 연결 | reverse SSH/메시로 직접 접근(125초 한도 없음) | 컨테이너에서도 집 PC NAT로 직접 못 들어가므로 같은 outbound 메시/역터널이 필요. 요청 중 아웃바운드 연결 유지 설계가 필요하다 |
| 롤백 | Caddy 로컬 reload 1초 이내 목표 | 새 리비전 배포, 트래픽 분할(리비전 %) |
| 콜드 스타트 | 상시 VM이라 없음 | scale-to-zero 시 콜드 스타트. min instances는 비용 |
| 비용 | 기존 VM 비용 + 외부 IPv4 $0.005/시간(사용 중) | 호출·CPU·메모리·min instances 과금, 결제 계정 필요(무료 티어 한도 별도) |
| 인증 | Caddy Bearer 필수 | Cloud Run IAM 또는 앱 인증 |

- **이 플레이북의 Stage 3 기본값은 VM Caddy + DNS-only**다. Cloud Run은 "VM IP 노출 없이 Google 관리 HTTPS 주소와 긴 타임아웃(최대 3,600초)이 필요할 때"의 대안이며, 검증기의 `gcp.target: "cloud_run"` + `cloud_run_timeout_seconds`(기본 300초, 최대 3,600초)로 설정을 점검할 수 있다.
- **확인 안 함**: 이 프로젝트의 Cloud Run 배포·비용 실측·Cloud Run에서 집 PC로의 메시 연결. Cloud Run GPU에서 추론까지 돌리는 비용·가용성은 이 플레이북 범위 밖이다.

## 6. 검증

```bash
TTS_BEARER_TOKEN="<TTS_BEARER_TOKEN>"   # 실제 값은 /etc/caddy/tts-edge.env·vault에서 주입
# 1) DNS-only 확인: 실제 VM IP가 보이는 것이 정상 (프록시(주황 구름)면 Cloudflare IP가 보인다)
dig +short tts.example.com

# 2) 무인증 → 401 (오디오가 나오면 인증 게이트가 없는 것)
curl -sS -o /dev/null -w '%{http_code}\n' https://tts.example.com/tts

# 3) Bearer 포함 → 200 audio/wav
curl -sS -o tts_stage3.wav -D - -w '%{http_code} %{content_type}\n' \
  -X POST 'https://tts.example.com/tts' \
  -H "Authorization: Bearer $TTS_BEARER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"text":"안녕하세요. Stage 3 검증입니다.","text_lang":"ko","ref_audio_path":"/workspace/GPT-SoVITS/<REF_AUDIO_REL_PATH>","prompt_text":"<REF_PROMPT_TEXT>","prompt_lang":"ko","media_type":"wav"}'

# 4) TLS 인증서 발급 경로 확인 (Caddy 자동 HTTPS)
curl -sSI https://tts.example.com/ | head -n 5

# 5) VM에서 Caddy 설정 검증·reload
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
```

- **서킷브레이커 확인**: 집 PC `api_v2.py`를 잠시 멈추거나 reverse SSH를 끊고 `health_interval × health_fails`(예: 약 10초) 뒤 요청이 보조 업스트림 또는 `503`으로 가는지, 복구 후 `health_passes`(1) 뒤 원본으로 돌아오는지 본다.
- **장문 확인**: 125초 이상 걸리는 합성으로 `524` 없이 `200 audio/wav`가 오는지 본다.

## 7. 변수명 표

| 변수/자리표시자 | 위치 | 설명 |
| --- | --- | --- |
| `<VM_PUBLIC_IP>` | Cloudflare DNS A 레코드 | VM 외부 IP(DNS-only라 공개적으로 조회 가능). 문서에 적지 않는다 |
| `<VM_USER>`, `<SSH_KEY_PATH>` | reverse SSH 실행 PC | VM SSH 사용자·개인키 경로 |
| `<HOME_MESH_IP>` | Caddy 업스트림 | 사설 메시의 집 PC IP |
| `<CANARY_UPSTREAM>` | Caddyfile | 선택 보조 업스트림(예: `127.0.0.1:9881`) |
| `<TTS_BEARER_TOKEN>` | `/etc/caddy/tts-edge.env`, 클라이언트 | Caddy Bearer 토큰(Stage 1과 같은 이름) |
| `<ACME_EMAIL>` | Caddyfile 전역 옵션 | ACME 알림 이메일 |
| `<GCP_PROJECT_ID>`, `<REGION>`, `<VM_NAME>`, `<ADDRESS_NAME>` | `gcloud`/콘솔 | 프로젝트·리전·VM·static IP 이름 |
| `rollback_seconds` | 검증기 설정 | 1 이하(초). Caddy 로컬 reload 목표 |
| `upstream_path` | 검증기 설정 | `direct_mesh_or_ssh`(권장) 또는 `cloudflare_proxy`(125초 한도 잔존) |

## 8. 실패/복구 체크리스트

| 증상 | 원인 | 복구 |
| --- | --- | --- |
| `502`/`503` | 업스트림(reverse SSH/메시) 끊김, api_v2.py 미기동, health check unhealthy | reverse SSH 프로세스·`api_v2.py`·방화벽·`lb_policy first` 보조 업스트림 확인 |
| `504` | Caddy 타임아웃이 합성보다 짧음 | `response_header_timeout`/`read_timeout`을 합성 p95보다 크게(최대 3,600초), 또는 문장 분할·비동기 |
| `401` | Bearer 헤더 누락·`TTS_BEARER_TOKEN` 불일치 | 클라이언트 헤더와 `/etc/caddy/tts-edge.env` 비교 후 `systemctl reload caddy` |
| ACME 인증서 실패 | 80/443 미개방, DNS A 레코드 미전파 | 방화벽 80/443 확인, `dig +short tts.example.com`이 `<VM_PUBLIC_IP>`인지 확인, Caddy 로그 |
| `nslookup`에 Cloudflare IP가 보임 | 레코드가 프록시(주황 구름) | DNS-only(회색 구름)로 변경. 프록시면 125초/30초 한도가 돌아온다 |
| VM 정지 후 DNS가 깨짐 | 고정 IP가 아니라 임시 IP | static IP로 승격해 VM에 연결하거나 DNS 값 갱신. 미사용 static IP는 `$0.010/시간`이므로 즉시 release |
| health check가 계속 unhealthy | `/openapi.json`이 막혀 있음·느림 | `health_port 9880` 또는 작은 `/healthz` 사이드카 + `health_upstream`으로 변경 |
| SSH 22가 인터넷에 열려 있음 | 기본 `default-allow-ssh` 방치 | 소스 범위를 관리 IP/IAP로 축소하거나 규칙 삭제 |
| 원본 로그에 Cloudflare IP가 보임 | Caddy→집 PC가 Cloudflare 프록시 경유 | `upstream_path`를 `direct_mesh_or_ssh`로 바꾼다. 그 경로에는 125초 한도가 다시 걸린다 |

## 관련 자료

- [이전: 02-stage2-workers-canary.md](02-stage2-workers-canary.md) · [진입점 README](README.md)
- [Cloudflare DNS 프록시 상태(DNS-only)](https://developers.cloudflare.com/dns/proxy-status/)
- [Cloudflare 연결 타임아웃(Proxy Read 125초·Proxy Write 30초)](https://developers.cloudflare.com/fundamentals/reference/connection-limits/)
- [Cloud Run 요청 타임아웃(기본 300초, 최대 3,600초)](https://cloud.google.com/run/docs/configuring/request-timeout)
- [GCP VPC 가격(외부 IP $0.005/시간 사용 중, $0.010/시간 미연결)](https://cloud.google.com/vpc/pricing)
- [Compute Engine 내부 DNS(`.internal`)](https://cloud.google.com/compute/docs/internal-dns)
- [Caddy reverse_proxy(health check·transport timeout)](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)
- [Caddy CLI(reload·validate)](https://caddyserver.com/docs/command-line)
- [GCP FinOps 점검 플레이북](../gcp-finops/README.md)
