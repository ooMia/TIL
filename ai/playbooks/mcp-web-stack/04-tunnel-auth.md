# 04. Quick Tunnel + Caddy Bearer 인증 프록시

[← 이전: 03-deploy-stack.md](03-deploy-stack.md) · [진입점 README](README.md) · [다음: 05-gcp-canary.md →](05-gcp-canary.md)

**목표:** `cloudflared` Quick Tunnel로 VM 안의 `caddy:8080`만 외부에 노출하고, `Caddy`가 `/mcp*`·`/crawl4ai*`에 대해 `Authorization: Bearer` 토큰을 검증하는 구조를 이해하고 필요할 때 수정한다.

## 연결 구조

```
인터넷
  │  https://<random>.trycloudflare.com   (Quick Tunnel, 인바운드 포트 개방 없음)
  ▼
cloudflared (outbound 443/TCP 또는 7844/UDP)
  │  --url http://caddy:8080   (docker network mcp_net)
  ▼
caddy :8080  ──┬─ GET /health          → 200 OK (무인증)
               ├─ /mcp, /mcp/*         → Bearer 검증 → searxncrawl:9555 (MCP Streamable HTTP)
               ├─ /crawl4ai/*          → Bearer 검증 → crawl4ai:11235 (내부 토큰 주입)
               ├─ /crawl4ai            → 308 → /crawl4ai/
               └─ 그 외                → 404
```

- 호스트에는 어떤 포트도 공개하지 않는다(`ports:` 없음). 모든 서비스는 `mcp_net` 브리지 네트워크 안에서만 통신한다.
- 컨테이너 `command`: `tunnel --no-autoupdate --url http://caddy:8080`.
- `cloudflared`는 `caddy`가 healthy가 된 뒤에 뜨고, `caddy`는 `searxncrawl`이 healthy가 된 뒤에 뜬다.

## Caddyfile 라우팅 규칙

`caddy/Caddyfile` 핵심:

```caddy
:8080 {
	@health path /health
	handle @health { respond "ok" 200 }

	@mcp path /mcp /mcp/*
	handle @mcp {
		@unauthorized not header Authorization "Bearer {$MCP_BEARER_TOKEN}"
		respond @unauthorized "401 Unauthorized" 401
		reverse_proxy searxncrawl:9555
	}

	redir /crawl4ai /crawl4ai/ 308

	handle_path /crawl4ai/* {
		@unauthorized not header Authorization "Bearer {$MCP_BEARER_TOKEN}"
		respond @unauthorized "401 Unauthorized" 401
		reverse_proxy crawl4ai:11235 {
			header_up Authorization "Bearer {$CRAWL4AI_API_TOKEN}"
		}
	}

	handle { respond "404 Not Found" 404 }
}
```

- `MCP_BEARER_TOKEN`(외부 클라이언트가 보내는 값) 하나만 인증 경계다. `/crawl4ai/*`에서는 caddy가 `CRAWL4AI_API_TOKEN`으로 헤더를 덮어써서 내부 토큰을 외부에 숨긴다.
- **401에 `WWW-Authenticate`를 의도적으로 보내지 않는다.** 정적 Bearer만 받고 OAuth 2.1 디스커버리를 구현하지 않기 때문이다. 하네스는 OAuth 자동 감지를 끄고 헤더를 직접 넣어야 한다.
- `searxNcrawl`은 자체 호출자 인증이 없다. 공식 문서도 "공유 HTTP 접근은 인증된 TLS 프록시 뒤에 두라"고 안내한다([searxNcrawl MCP server docs](https://github.com/DasDigitaleMomentum/searxNcrawl/blob/e955cb0cadc05df8889ece4e2442af8ee58baa2b/docs/usage/mcp-server.md)). 그래서 `FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=false`로 두고 인증 경계를 caddy에 맡긴다(Host/Origin 가드는 DNS 리바인딩 검사일 뿐 인증이 아니고, 공개 호스트명이 매번 바뀐다). 고정 호스트의 Named Tunnel로 옮기면 `true`와 `FASTMCP_HTTP_ALLOWED_HOSTS='["mcp.example.com"]'`로 되돌릴 수 있다.

## Quick Tunnel 한계 (공식 문서 기준)

[Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) 문서와 실측을 합치면:

| 한계 | 내용 | 이 스택의 대응 |
| --- | --- | --- |
| 가동률 | 테스트·개발용, SLA·가동률 보장 없음 | canary/fallback으로 함께 운영(05, 06) |
| 호스트명 변경 | 새 터널을 만들 때마다 `https://<random>.trycloudflare.com`이 바뀜(cloudflared 재시작 시) | VM에서 `bash scripts/bootstrap.sh --print-guide`로 새 URL 확인, 하네스 URL만 갱신 |
| 동시 요청 | 최대 200건 in-flight, 초과 시 `429` | 개인용·단일 운영자 전제 |
| **SSE 미지원** | Server-Sent Events를 지원하지 않음 | `searxncrawl`: `FASTMCP_JSON_RESPONSE=true`로 일반 JSON 응답. Crawl4AI: MCP 엔드포인트(`/mcp/sse`, `/mcp/ws`) 대신 REST(`/crawl4ai/*`)만 사용 |
| 이메일 인증 | `--allowed-mail`은 대화형 브라우저 필요 | 비대화형 MCP 클라이언트는 못 씀. caddy 정적 Bearer로 인증 |

- 실측에서 Rocky 배포 후 `cloudflared`가 재시작되지 않으면 URL이 같았고, 새 VM(GCP canary)은 새 URL을 발급했다. 두 호스트의 URL은 서로 다르다.
- 고정 URL·SSE·안정 운영이 필요하면 Cloudflare 계정+도메인으로 Named Tunnel 전환이 다음 선택지다. 이때 `FASTMCP_HTTP_HOST_ORIGIN_PROTECTION`과 `FASTMCP_JSON_RESPONSE`를 다시 검토한다.

## Crawl4AI를 REST로 쓰는 이유

- Crawl4AI 0.9+의 MCP 엔드포인트는 SSE(`/mcp/sse`)와 WebSocket(`/mcp/ws`)뿐이라 SSE 없는 Quick Tunnel로 도달할 수 없다.
- 대신 같은 Bearer 토큰으로 `POST https://<host>/crawl4ai/md`(및 `/html`, `/crawl`, `/screenshot`, `/pdf`, `/execute_js`)를 쓴다. caddy가 내부 `CRAWL4AI_API_TOKEN`을 주입한다.
- `CRAWL4AI_API_TOKEN`이 없으면 Crawl4AI 컨테이너가 루프백에만 바인딩된다. compose가 명시 값으로 넘기는지 확인한다.

## 토큰 회전

```bash
cd "$HOME/mcp-web-stack"
sed -i "s/^MCP_BEARER_TOKEN=.*/MCP_BEARER_TOKEN=$(openssl rand -hex 32)/" .env
docker compose up -d caddy
bash scripts/bootstrap.sh --print-guide   # 새 토큰·URL 확인 후 하네스·vault 갱신
```

- 내부 토큰(`CRAWL4AI_API_TOKEN`, `SEARXNG_SECRET`)을 바꾸면 각각 `crawl4ai`·`searxng` 컨테이너를 재생성해야 한다.
- 토큰을 바꾼 뒤에는 07 검증을 다시 돌린다.

## `scaffold.sh` 안내 모듈

```bash
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules tunnel
```

이 모듈은 설치를 하지 않고 위 구조·한계·확인 명령을 출력만 한다.

## 바꿔 쓰는 곳

| 값 | 위치 | 설명 |
| --- | --- | --- |
| `MCP_BEARER_TOKEN` | VM `.env` → caddy 환경변수 | 외부 Bearer 토큰. vault의 같은 이름 변수와 동기화 |
| `CRAWL4AI_API_TOKEN` | VM `.env` → compose | Crawl4AI 내부 토큰 |
| `SEARXNG_SECRET` | VM `.env` → `searxng/settings.yml` | SearXNG 비밀 키 |
| 경로 | `caddy/Caddyfile` | `/mcp*`, `/crawl4ai/*` 외 경로는 404 |

[← 이전: 03-deploy-stack.md](03-deploy-stack.md) · [진입점 README](README.md) · [다음: 05-gcp-canary.md →](05-gcp-canary.md)
