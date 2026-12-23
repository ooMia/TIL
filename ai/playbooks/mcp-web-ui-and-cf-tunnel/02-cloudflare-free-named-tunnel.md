# 02. Cloudflare 무료 Named Tunnel 전환과 라우팅

[← 이전: 01-web-studio-and-auth-gate.md](01-web-studio-and-auth-gate.md) · [진입점 README](README.md) · [다음: 03-ci-activation-checklist.md →](03-ci-activation-checklist.md)

**목표:** Quick Tunnel(`trycloudflare.com`)의 한계를 넘어 **Cloudflare Free Named Tunnel($0/월 추가 비용)**로 고정 HTTPS 호스트명을 만들고, Docker 내부 네트워크의 `caddy:8080`과 `canvas-core-mcp:8090`에 서브도메인별로 직접 라우팅한다. 이어서 Free 플랜에서 API·MCP 클라이언트를 막는 `403 Just a moment...`의 원인과 Playwright 이미지 디스크 관리까지 다룬다.

> 이 문서에는 실제 도메인·서브도메인·터널 ID·터널 토큰·IP를 적지 않는다. `mcp.example.com`, `canvas.example.com`은 플레이스홀더다.

## Quick Tunnel 한계 → Cloudflare Tunnel

[Cloudflare Quick Tunnels 공식 문서](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)의 제한 목록과 이 스택의 실측이다.

| 한계 (Quick Tunnel) | 내용 | 이 스택에서의 영향 |
| --- | --- | --- |
| 가동률 | 가동률 보장이 없다. 테스트·개발용이다 | 운영·실사용자용으로 부적합 |
| 호스트명 변경 | Quick Tunnel을 만들 때마다 `https://<random>.trycloudflare.com`이 바뀐다 | 재시작 시 하네스·클라이언트 설정을 다시 고쳐야 했다 |
| 동시 요청 | 최대 200건 in-flight, 초과 시 `429` | 단일 운영자 전제 |
| SSE 미지원 | Server-Sent Events를 지원하지 않는다 | `searxncrawl`은 `FASTMCP_JSON_RESPONSE=true`(JSON 응답), Crawl4AI는 MCP SSE·WebSocket 대신 REST(`/crawl4ai/*`)만 사용 |
| 이메일 인증 | `--allowed-mail`은 대화형 브라우저 세션이 필요하다 | 비대화형 MCP 클라이언트는 못 쓴다. 인증은 Caddy의 정적 Bearer가 담당 |

공식 문서는 "안정된 호스트명과 프로덕션 트래픽에는 Cloudflare Tunnel(원격 관리형 Named Tunnel)을 만들라"고 안내한다. Named Tunnel은 Cloudflare 계정과 Cloudflare가 DNS를 관리하는 도메인이 있으면 쓸 수 있고, Free 플랜에서도 터널 자체에 추가 요금이 없었다(2026-12-22 기준).

- **터널은 인증 경계가 아니다.** 공개 호스트명이 고정돼도 `/mcp`·`/cite/*`·`/crawl4ai/*`는 `caddy`의 `Authorization: Bearer $MCP_BEARER_TOKEN`, `/mcp`·`/output/*`은 `canvas-core-mcp`의 `Authorization: Bearer $CANVAS_MCP_TOKEN`이 계속 막는다.
- **아웃바운드만 쓴다.** `cloudflared`는 Cloudflare 엣지로 `443/TCP`(HTTP/2) 또는 `7844/UDP`(QUIC) 아웃바운드 연결만 하므로 VM 인바운드 포트를 열지 않는다.

## 사전 조건

- Cloudflare 계정(Free 플랜)과 Cloudflare DNS에 활성화된 도메인(예시: `example.com`)
- `sudo` 또는 `docker` 그룹 권한이 있는 Linux VM과 SSH 접근
- `oomia/mcp-web-stack`(또는 같은 네트워크의 `caddy:8080`)이 VM에서 정상 기동 중
- 선택: `oomia/canvas-core-mcp`가 `mcp-web-stack_mcp_net` 네트워크에 `8090` 포트로 기동 중
- 토큰 보관 도구(로컬 vault 등). 터널 토큰은 절대 저장소·문서·셸 히스토리에 남기지 않는다

## 1. Cloudflare 대시보드 설정 (Free 플랜)

### SSL/TLS

1. 도메인 선택 → **SSL/TLS → Overview → Configure**
2. Encryption mode는 이 터널 경로와 무관하다. 터널 연결은 존 SSL/TLS 모드와 별개로 암호화되고 Service URL도 바뀌지 않는다([HTTPS origins 문서](https://developers.cloudflare.com/tunnel/troubleshooting/https-origins/)). 같은 존의 다른 프록시 레코드 때문에 `Full (Strict)`로 올릴 때만 아래 526 주의를 따른다.
3. **SSL/TLS → Edge Certificates**
   - **Minimum TLS Version: `TLS 1.2`** ([Minimum TLS 문서](https://developers.cloudflare.com/ssl/edge-certificates/additional-options/minimum-tls/))
   - 아래 항목은 켜 둔 상태를 유지한다(2026-12-22 실측으로 모두 활성화 확인): `Always Use HTTPS`, `TLS 1.3`, `Automatic HTTPS Rewrites`, `HTTP/2`, `HTTP/3 (QUIC)`, `0-RTT`, `Early Hints`, `Speed Brain`

> 주의: SSL/TLS 모드는 **존 전체**에 적용된다. 같은 도메인의 다른 호스트가 유효한 HTTPS 오리진(유효 인증서)을 쓰지 않으면 `Full (Strict)`에서 오류가 날 수 있으므로 다른 레코드의 오리진 상태를 먼저 확인한다(공식 문서: 오리진이 HTTPS 443과 유효한 인증서를 제공하지 않으면 `526` 오류).

### Tunnel 생성과 토큰 보관

1. Cloudflare 대시보드 → **Networking > Tunnels**(Cloudflare One 메뉴) → **Create a tunnel** ([Create a tunnel 문서](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/))
2. 터널 이름을 정한다(예시: `mcp-web-tunnel`). 이름은 비밀값이 아니다.
3. 환경을 Docker로 고르면 설치 명령이 나온다. 이 명령에는 긴 터널 토큰이 들어 있다.
   - 토큰만 분리해 vault(예: `CF_TUNNEL_TOKEN`)에 저장한다.
   - 설치 명령 전체를 임시로 캡처했다면, 토큰 분리 확인 뒤 임시 항목은 지운다.
   - 토큰은 `eyJ...` 형태의 문자열이다([Tunnel tokens 문서](https://developers.cloudflare.com/tunnel/reference/tunnel-tokens/)). 대시보드 Overview의 Tunnel token 카드에서 복사·회전할 수 있다.
4. 연결 유지: 터널은 원격 관리형이므로 토큰만 있으면 된다. 대시보드에서 커넥터가 `Healthy`/정상으로 보이는지 확인한다(2026-12-22 실측: 커넥터 복제본 1개가 엣지 4개 연결, connector 버전 `2026.12.2`).

### VM에 `cloudflared-named` 컨테이너 띄우기

기존 mcp-web-stack compose가 만든 브리지 네트워크(`mcp-web-stack_mcp_net`)에 합류시켜야 컨테이너 이름 `caddy`·`canvas-core-mcp`가 내부 DNS로 풀린다. 호스트 포트는 발행하지 않는다.

```bash
# 터널 토큰은 대화형 입력으로만 받고 셸 히스토리에 남기지 않는다
read -rs TUNNEL_TOKEN && export TUNNEL_TOKEN

docker run -d --name cloudflared-named \
  --network mcp-web-stack_mcp_net \
  --memory 128m \
  --restart unless-stopped \
  -e TUNNEL_TOKEN \
  cloudflare/cloudflared:latest tunnel --no-autoupdate run

unset TUNNEL_TOKEN

docker ps --filter name=cloudflared-named
docker logs --tail 30 cloudflared-named
```

- `TUNNEL_TOKEN` 환경변수는 `cloudflared tunnel run --token`과 같은 토큰 지정 방법이다([Run parameters 문서](https://developers.cloudflare.com/tunnel/reference/run-parameters/)).
- 컨테이너 환경은 `docker inspect`로 볼 수 있으므로 머신 접근 권한을 제한하고, 토큰이 새면 대시보드에서 **Rotate token** 후 컨테이너를 다시 만든다.
- 대안: `cloudflared` 2025.4.0 이상은 `TUNNEL_TOKEN_FILE` 환경변수로 토큰 파일 경로를 받을 수 있다([Run parameters 문서](https://developers.cloudflare.com/tunnel/reference/run-parameters/)). 토큰 파일은 컨테이너의 비루트 사용자(uid `65532`)가 읽을 수 있게 소유·권한을 맞춰 read-only로 마운트한다.
- `--memory 128m`은 커넥터가 소형 VM에서 다른 컨테이너를 밀어내지 않게 한다.

### 서브도메인별 직접 라우팅 (Public hostname)

대시보드에서 터널을 선택 → **Routes 탭 → Add route → Published application**에서 경로를 추가한다([Create a tunnel 문서](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/)).

| Subdomain | Domain | Path | Service URL | 비고 |
| --- | --- | --- | --- | --- |
| `mcp` | `example.com` | (빈 값) | `http://caddy:8080` | **내부 포트 `8080`**. Caddyfile이 `:8080`에서 듣는다. `http://caddy:80`으로 두면 `502` |
| `canvas` | `example.com` | (빈 값) | `http://canvas-core-mcp:8090` | canvas-core-mcp가 같은 `mcp-web-stack_mcp_net`에 `8090`으로 떠 있으면 **Caddyfile 수정 없이** 분리 매핑 |

- 경로(path)는 서비스로 그대로 전달되며 strip·rewrite되지 않는다. SPA fallback은 각 앱이 처리한다.
- Cloudflare가 만든 DNS 레코드(프록시 켜짐)가 함께 생긴다. 같은 서브도메인에 기존 CNAME이 있으면 충돌하므로 먼저 정리한다.
- 터널 상태가 `Inactive`/`Down`/`Degraded`면 커넥터(`docker logs cloudflared-named`)와 토큰을 확인한다.

## 2. 중요 트러블슈팅: `403 Just a moment...`

라우트를 연결하고 `curl`로 호출했을 때 Cloudflare의 HTML 챌린지 페이지(`403 Just a moment...`)가 돌아왔다면 **봇 차단 설정**이 원인이다.

- **Bot Fight 모드**: Security Settings에서 끈다(Security → Settings → Bot traffic 필터 → Bot fight mode off). 공식 문서상 Bot Fight 모드는 Free 플랜에서 쓸 수 있지만 **WAF custom rule·Page Rules로 skip할 수 없다**([Bot Fight Mode 문서](https://developers.cloudflare.com/bots/get-started/bot-fight-mode/), [기능 상호운용성 문서](https://developers.cloudflare.com/waf/feature-interoperability/)). 비브라우저 API·모바일 트래픽에 챌린지를 내는 경우가 있다고 문서에 적혀 있다.
- **브라우저 무결성 검사**: 기본값이 켜짐이다. 전역 스위치는 Security → Settings에 있다([Browser Integrity Check 문서](https://developers.cloudflare.com/waf/tools/browser-integrity-check/)). 존 전체에서 끄는 대신 custom rule의 Skip 동작으로 두 호스트명만 건너뛰는 쪽을 먼저 쓴다. 조건식은 `http.host in {"mcp.example.com" "canvas.example.com"}`, 건너뛸 항목은 Browser Integrity Check다([Skip 옵션 문서](https://developers.cloudflare.com/waf/custom-rules/skip/options/)). 2026-12-22 실측은 두 항목을 모두 전역 해제한 상태였다. 확인 안 함: 호스트명별 skip의 라이브 동작.
- 두 항목을 끄자 `403`이 사라졌고, 다음에는 `502`가 나왔다. 그 `502`는 포트 오류(아래)였다.

> Free 플랜에서 챌린지를 유지하면서 특정 API 경로만 예외로 두고 싶다면 Bot Fight 모드는 skip이 불가능하므로, 플랜을 올리거나(Super Bot Fight Mode) 별도 서브도메인·계정 분리를 검토한다. 확인 안 함: Super Bot Fight Mode의 구체 가격·동작은 이번에 검증하지 않았다.

## 3. 502 오류: 내부 포트

| 서비스 URL | 결과 |
| --- | --- |
| `http://caddy:80` | `502` — caddy 컨테이너는 호스트 포트를 발행하지 않고 `:8080`에서만 듣는다 |
| `http://caddy:8080` | 정상 — `mcp-web-stack` `caddy/Caddyfile`의 `:8080` |
| `http://canvas-core-mcp:8090` | 정상 — `canvas-core-mcp` `PORT=8090` |

VM에서 실제 포트를 확인하려면 다음을 본다.

```bash
docker exec mcp-web-stack-caddy-1 sh -c 'grep -n "^:8080" /etc/caddy/Caddyfile'
docker inspect --format '{{range $p, $c := .NetworkSettings.Ports}}{{$p}} -> {{$c}}{{"\n"}}{{end}}' canvas-core-mcp
docker ps --format '{{.Names}}\t{{.Status}}'
```

## 4. 라이브 HTTPS 검증

`BASE`와 `CBASE`를 각각의 고정 호스트명으로 두고 실행한다. 토큰 값은 변수로만 주입한다.

```bash
BASE="https://mcp.example.com"
CBASE="https://canvas.example.com"

# mcp-web-stack: 무인증 경로
curl -sS -o /dev/null -w 'GET /health          -> %{http_code}\n' "$BASE/health"       # 200
curl -sS -o /dev/null -w 'GET /cite/health     -> %{http_code}\n' "$BASE/cite/health"  # 200
curl -sS -o /dev/null -w 'GET /                -> %{http_code}\n' "$BASE/"             # 200 (SPA HTML)

# mcp-web-stack: 인증이 필요한 경로는 무인증 시 401
curl -sS -o /dev/null -w 'POST /mcp            -> %{http_code}\n' -X POST \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' "$BASE/mcp"           # 401
curl -sS -o /dev/null -w 'POST /cite/mcp       -> %{http_code}\n' -X POST \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' "$BASE/cite/mcp"      # 401
curl -sS -o /dev/null -w 'POST /crawl4ai/md    -> %{http_code}\n' -X POST \
  -H 'Content-Type: application/json' -d '{"url":"https://example.com"}' "$BASE/crawl4ai/md"  # 401

# canvas-core-mcp
curl -sS -w '\nGET /health         -> %{http_code}\n' "$CBASE/health"                   # 200 (maxConcurrency: 1)
curl -sS -o /dev/null -w 'GET /                -> %{http_code}\n' "$CBASE/"             # 200 (SPA HTML)
curl -sS -o /dev/null -w 'POST /mcp (no auth)  -> %{http_code}\n' -X POST \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{}' "$CBASE/mcp"                                                                  # 401
curl -sS -o /dev/null -w 'GET /output (no auth)-> %{http_code}\n' \
  "$CBASE/output/00000000-0000-0000-0000-000000000000/project.pdf"                      # 401
```

- canvas-core-mcp는 `GET /mcp`가 `405`다. 무인증 여부는 반드시 `POST /mcp`로 확인한다.
- Bearer를 넣은 정상 호출(`initialize` 200, `tools/list`)은 [03 모듈](03-ci-activation-checklist.md)의 Bearer 스모크와 기존 [`../mcp-web-stack/07-verify.md`](../mcp-web-stack/07-verify.md) 절차를 그대로 호스트만 바꿔 쓴다.
- 2026-12-22 실측 결과: 위 무인증 검증에서 모두 기대 상태 코드(200/401)와 정상 응답(SPA HTML, health JSON, `401 Unauthorized`/`{"error":"Unauthorized"}`)이 나왔다.
- 고정 호스트명 경로에서 토큰을 넣은 Bearer `initialize` 호출은 이 라이브 스모크에 포함하지 않았다. Bearer 정상 호출은 앱 계층(컨테이너·Quick Tunnel) 스모크에서 확인했고, 고정 호스트로 옮긴 뒤 [03 모듈](03-ci-activation-checklist.md)의 Bearer 스모크로 다시 확인한다.

## 5. 고정 호스트 전환 뒤 손볼 설정 (아직 적용하지 않은 것)

Quick Tunnel 시절에는 공개 호스트명이 매번 바뀌어 `searxncrawl`의 Host/Origin 보호를 끄고(`FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=false`) JSON 응답을 강제(`FASTMCP_JSON_RESPONSE=true`)했다. 고정 호스트명이 생기면 아래를 다시 검토할 수 있다.

| 항목 | 현재(작성 시점) | 고정 호스트 전환 후 후보 |
| --- | --- | --- |
| `searxncrawl` Host/Origin 보호 | `FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=false` | `true` + `FASTMCP_HTTP_ALLOWED_HOSTS='["mcp.example.com"]'` |
| `searxncrawl` 응답 형식 | `FASTMCP_JSON_RESPONSE=true` | SSE가 필요하면 끄기 검토. 확인 안 함: Named Tunnel에서의 SSE 라이브 검증은 하지 않았다 |
| Caddy 401 헤더 | `WWW-Authenticate` 없음 | 유지(정적 Bearer만 받고 OAuth 2.1 디스커버리를 구현하지 않는다) |
| CI `deploy-web.yml` 라이브 스모크 | `docker logs mcp-web-stack-cloudflared-1`에서 `trycloudflare.com` URL 파싱 | 고정 호스트 변수(`MCP_BASE_URL`) 사용으로 교체([03](03-ci-activation-checklist.md)) |
| Quick Tunnel `cloudflared` 컨테이너 | 병행 실행 중 | fallback으로 남기거나 정지. 공개 입구가 둘이면 공격 표면·혼선이 늘어남을 고려 |

## 6. 디스크 관리 — Playwright 이미지와 빌드 캐시

`canvas-core-mcp`는 `mcr.microsoft.com/playwright:v1.61.1-noble` 기반 이미지(약 3.45 GB)를 빌드한다. 반복 빌드로 빌드 캐시(약 5.8 GB)가 쌓여 소형 VM의 `/` 디스크가 **95%(여유 1.6 GB)**까지 차오른 사례가 있었다.

```bash
df -h /
docker system df

# 사용하지 않는 빌드 캐시 정리 (이미지·컨테이너는 지우지 않는다)
docker builder prune -af

# 필요하면 댕글링 이미지만 추가 정리
docker image prune -f

df -h /
```

- 정리 결과: `/` 사용률 **95%(여유 1.6 GB) → 81%(여유 5.6 GB)**.
- `docker builder prune -af`는 모든 빌드 캐시를 지우므로 다음 이미지 빌드는 느려진다. 캐시를 남기려면 `docker builder prune --keep-storage 2gb`처럼 보존량을 정하거나, Playwright 이미지처럼 큰 레이어는 불변으로 보고 빌드 빈도를 줄인다([Docker builder prune 문서](https://docs.docker.com/reference/cli/docker/builder/prune/)).
- `docker system prune -a`는 사용 중이 아닌 이미지까지 지우므로, 같은 VM의 다른 스택 이미지를 다시 받게 될 수 있어 이 플레이북에서는 쓰지 않는다.
- 81%일 때도 8개 컨테이너(`canvas-core-mcp`, `cloudflared-named`, `mcp-web-stack-*` 6개)가 모두 정상 기동했다.

## 변수명 표

| 변수 | 위치 | 설명 |
| --- | --- | --- |
| `CF_TUNNEL_TOKEN` | 로컬 vault | Named Tunnel 토큰. VM에서는 `TUNNEL_TOKEN` 환경변수로 전달 |
| `TUNNEL_NAME` | 대시보드 표시명 | 예시 `mcp-web-tunnel` |
| `MCP_BASE_URL` | 검증 스크립트 환경변수 | `https://mcp.example.com` |
| `CANVAS_BASE_URL` | 검증 스크립트 환경변수 | `https://canvas.example.com` |
| `MCP_BEARER_TOKEN`, `CANVAS_MCP_TOKEN` | VM `.env` · 로컬 vault | 앱 계층 Bearer 토큰(터널과 별개) |

## 문제 해결 표

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| `403 Just a moment...` | Bot Fight 모드·브라우저 무결성 검사 | Bot Fight 모드는 끄고, 브라우저 무결성 검사는 두 호스트명만 skip(위 2절) |
| `403` 해제 후 `502` | 서비스 URL 포트 오류 | `http://caddy:8080`, `http://canvas-core-mcp:8090` 확인 |
| 브라우저는 되는데 `curl`만 `403` | 봇 챌린지 또는 `User-Agent` 정책 | Security Settings 확인. 브라우저 무결성 검사는 `User-Agent` 없는 요청을 챌린지한다 |
| 대시보드 터널 `Inactive`/`Down` | 토큰 불일치, 네트워크 밖에서 컨테이너 실행, outbound 차단 | `docker logs cloudflared-named`, `--network mcp-web-stack_mcp_net`, outbound 443/7844 확인 |
| `502`가 계속되고 `docker ps`에 대상 컨테이너가 없음 | canvas·caddy가 내려감 | `docker ps -a`, 해당 스택 `docker compose up -d` |
| 다른 도메인 레코드만 `526` | 존 전체 `Full (Strict)` + HTTPS 오리진 인증서 문제 | 그 레코드의 오리진 인증서 정상화 또는 SSL/TLS 모드 정책 재검토 |

## 확인 안 함

- Cloudflare 플랜·요금·한도 정책의 장기 고정 여부는 확인하지 않았다(사용 전 대시보드·공식 문서로 확인).
- Named Tunnel에서 SSE를 켠 라이브 검증, 동시 200건 초과 부하 시험은 하지 않았다.
- 고정 호스트명 경로에서 Bearer 토큰을 넣은 `initialize` 호출은 실측하지 않았다(위 4절 참고).
- `searxncrawl` Host/Origin 보호(`FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=true`)로 되돌린 상태는 검증하지 않았다. 5절은 전환 후 후보 설정이다.

## 공식 문서

- [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
- [Create a tunnel (dashboard)](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/)
- [Tunnel tokens](https://developers.cloudflare.com/tunnel/reference/tunnel-tokens/)
- [Run parameters (`TUNNEL_TOKEN`, `TUNNEL_TOKEN_FILE`)](https://developers.cloudflare.com/tunnel/reference/run-parameters/)
- [Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/)
- [Minimum TLS version](https://developers.cloudflare.com/ssl/edge-certificates/additional-options/minimum-tls/)
- [Bot Fight Mode](https://developers.cloudflare.com/bots/get-started/bot-fight-mode/)
- [Browser Integrity Check](https://developers.cloudflare.com/waf/tools/browser-integrity-check/)
- [Security features interoperability](https://developers.cloudflare.com/waf/feature-interoperability/)
- [Docker builder prune](https://docs.docker.com/reference/cli/docker/builder/prune/)

[← 이전: 01-web-studio-and-auth-gate.md](01-web-studio-and-auth-gate.md) · [진입점 README](README.md) · [다음: 03-ci-activation-checklist.md →](03-ci-activation-checklist.md)
