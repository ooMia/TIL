# 07. 외부 HTTPS 검증

[← 이전: 06-ci-secrets.md](06-ci-secrets.md) · [진입점 README](README.md) · [다음: 08-scripts.md →](08-scripts.md)

**목표:** VM 밖에서 Quick Tunnel HTTPS 엔드포인트에 붙어 `/health`·무인증 401·Bearer MCP(`initialize` → `tools/list` → `search`)·`/crawl4ai/md`가 기대대로 동작하는지 확인한다. 토큰은 환경변수로만 받고 화면·로그에 출력하지 않는다.

## 검증 항목과 기대값 (2026-12-22 실측)

| # | 요청 | 인증 | 기대 | 두 호스트 실측 |
| --- | --- | --- | --- | --- |
| 1 | `GET /health` | 없음 | **200**, 본문 `ok` | 200 |
| 2 | `POST /mcp` (`initialize`) | 없음 | **401** | 401 `401 Unauthorized` |
| 3 | `POST /crawl4ai/md` `{"url":"https://example.com"}` | 없음 | **401** | 401 |
| 4 | `POST /mcp` `initialize` (`protocolVersion: 2025-06-18`) | Bearer | **200**, `Mcp-Session-Id` 헤더, `serverInfo: {"name":"Web Crawler & Search","version":"4.2.10"}`, `protocolVersion: 2025-06-18` | 200 |
| 5 | `POST /mcp` `notifications/initialized` | Bearer + 세션 | **2xx**(실측 **202**) | 202 |
| 6 | `POST /mcp` `tools/list` | Bearer + 세션 | **200**, 도구 `crawl`, `crawl_site`, `search` | 200 |
| 7 | `POST /mcp` `tools/call` `search` `{"query":"OpenAI official website"}` | Bearer + 세션 | **200**, `isError: false`, 결과 10건 | 200, 10건(1위 `https://openai.com/`) |
| 8 | `POST /crawl4ai/md` `{"url":"https://example.com"}` | Bearer | **200**, `success: true`, `markdown` 본문 | 200 (markdown 약 950–1,060자) |
| 9 | `GET /` | 없음 | **404** | 404 |

- 공통 헤더: `Accept: application/json, text/event-stream`(POST 본문이 있으면 `Content-Type: application/json`). Quick Tunnel이 SSE를 지원하지 않으므로 서버는 `FASTMCP_JSON_RESPONSE=true`로 일반 JSON을 돌려준다.
- 세션: `initialize` 응답 헤더의 `Mcp-Session-Id`를 `notifications/initialized`·`tools/list`·`tools/call`에 `Mcp-Session-Id` 헤더로 붙인다.
- `notifications/initialized`는 JSON-RPC 알림(id 없음)이라 본문 응답이 없다. 상태 코드 202를 성공으로 본다.
- Crawl4AI `example.com`은 현재 다국어 문서 예시 문구가 내려올 수 있어 "Example Domain"이라는 제목 문자열이 없을 수 있다. `success: true`와 `markdown` 길이로 판단한다.

## 환경변수

```bash
# VM 밖(검증 환경)에서, vault 등에서 주입된 값만 환경변수로 둔다
export MCP_BASE_URL="https://<random>.trycloudflare.com"
export MCP_BEARER_TOKEN="<MCP Bearer 토큰>"
```

- 토큰을 명령줄 인자로 넘기면 셸 히스토리·프로세스 목록에 남는다. 환경변수로만 넘기고, `set -x`를 쓰지 않는다.
- 테스트 결과 보고에는 상태 코드·건수처럼 비밀이 아닌 값만 적는다.

## 방법 1 — `scaffold.sh`의 `verify` 모듈

```bash
MCP_BASE_URL="https://<random>.trycloudflare.com"
MCP_BEARER_TOKEN="<MCP Bearer 토큰>"

MCP_BASE_URL="$MCP_BASE_URL" MCP_BEARER_TOKEN="$MCP_BEARER_TOKEN" \
  bash ai/playbooks/mcp-web-stack/scaffold.sh --modules verify
```

- 요청 1~9(무인증 `/crawl4ai/md` 401 포함)를 순서대로 보내고 `PASS/FAIL`과 마지막 `verify: OK (N/N)` 또는 종료 코드 1을 출력한다. 토큰은 출력하지 않는다.
- 계획만 보려면 `--dry-run`(환경변수 없이도 동작).
- 다른 호스트를 검증할 때도 `MCP_BASE_URL`과 단일 `MCP_BEARER_TOKEN`만 그 호스트 값으로 바꿔 실행한다.

## 방법 2 — 수동 curl로 한 번에 확인

```bash
MCP_BASE_URL="https://<random>.trycloudflare.com"
MCP_BEARER_TOKEN="<MCP Bearer 토큰>"
B="$MCP_BASE_URL"
AUTH=(-H "Authorization: Bearer ${MCP_BEARER_TOKEN}" -H "Accept: application/json, text/event-stream" -H "Content-Type: application/json")

# 1) /health 200
curl -sS -o /dev/null -w 'health=%{http_code}\n' "$B/health"

# 2) 무인증 /mcp 401
curl -sS -o /dev/null -w 'mcp_noauth=%{http_code}\n' -X POST "$B/mcp" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'

# 3) 무인증 /crawl4ai/md 401
curl -sS -o /dev/null -w 'crawl4ai_noauth=%{http_code}\n' -X POST "$B/crawl4ai/md" \
  -H 'Content-Type: application/json' --data '{"url":"https://example.com"}'

# 4) Bearer initialize 200 + 세션 ID
curl -sS -D /tmp/mcp.hdr -o /tmp/mcp.init -w 'initialize=%{http_code}\n' -X POST "$B/mcp" "${AUTH[@]}" \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"0.1"}}}'
SESSION="$(sed -n 's/^[Mm][Cc][Pp]-[Ss][Ee][Ss][Ss][Ii][Oo][Nn]-[Ii][Dd]:[[:space:]]*//p' /tmp/mcp.hdr | tr -d '\r' | tail -n 1)"

# 5) notifications/initialized (202)
curl -sS -o /dev/null -w 'initialized=%{http_code}\n' -X POST "$B/mcp" "${AUTH[@]}" -H "Mcp-Session-Id: ${SESSION}" \
  --data '{"jsonrpc":"2.0","method":"notifications/initialized"}'

# 6) tools/list 200
curl -sS -o /tmp/mcp.tools -w 'tools_list=%{http_code}\n' -X POST "$B/mcp" "${AUTH[@]}" -H "Mcp-Session-Id: ${SESSION}" \
  --data '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'

# 7) search 200
curl -sS -o /tmp/mcp.search -w 'search=%{http_code}\n' -X POST "$B/mcp" "${AUTH[@]}" -H "Mcp-Session-Id: ${SESSION}" \
  --data '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"search","arguments":{"query":"OpenAI official website"}}}'

# 8) Bearer /crawl4ai/md 200
curl -sS -o /tmp/c4.md -w 'crawl4ai_md=%{http_code}\n' -X POST "$B/crawl4ai/md" \
  -H "Authorization: Bearer ${MCP_BEARER_TOKEN}" -H 'Content-Type: application/json' --data '{"url":"https://example.com"}'

# 확인: 비밀이 아닌 요약만 출력
python3 - <<'PY'
import json
init=json.load(open('/tmp/mcp.init')); res=init.get('result',{})
print('serverInfo:', res.get('serverInfo'), 'protocol:', res.get('protocolVersion'))
tools=json.load(open('/tmp/mcp.tools')).get('result',{}).get('tools',[])
print('tools:', [t.get('name') for t in tools])
s=json.load(open('/tmp/mcp.search')); r=s.get('result',{})
print('search isError:', r.get('isError'), 'text_len:', len((r.get('content') or [{}])[0].get('text','')))
c=json.load(open('/tmp/c4.md')); print('crawl4ai success:', c.get('success'), 'markdown_len:', len(c.get('markdown') or ''))
PY
rm -f /tmp/mcp.hdr /tmp/mcp.init /tmp/mcp.tools /tmp/mcp.search /tmp/c4.md
```

## 방법 3 — 보조 Python 스크립트 (08 모듈)

- 1차 VM(모두의AI실험실): `.scratch/verify_crawl4ai.py` — SSH로 VM `.env`를 읽어 토큰을 메모리에만 두고 위 검증을 한 번에 수행한다. 환경변수 `MCP_BASE_URL`.
- GCP 1-Gateway VM: `.scratch/gcp_verify_mcp.py` — 환경변수 `MCP_BASE_URL`, `MCP_BEARER_TOKEN`(선택 `CRAWL4AI_TEST_URL`).
- 두 스크립트의 비밀값 제거 코드 원문은 [08-scripts.md](08-scripts.md)에 있다.

## 실패 시 점검

| 증상 | 원인 후보 | 확인 |
| --- | --- | --- |
| 모든 요청이 401 | 토큰이 틀리거나 다른 호스트 토큰 | `--print-guide`로 그 VM의 토큰 비교(화면 공유 주의) |
| 404 | 경로 오타 또는 Quick Tunnel URL이 바뀜 | 현재 URL 재확인(04) |
| `initialize`가 200인데 SSE만 옴 | `FASTMCP_JSON_RESPONSE=true` 누락 | compose 환경변수 확인 |
| `search`가 오류 | SearXNG 미기동·설정 오류 | VM에서 `docker compose ps`, `docker compose logs searxng` |
| `/crawl4ai/md`가 401인데 Bearer가 맞음 | `CRAWL4AI_API_TOKEN` 미설정·caddy 재시작 필요 | compose에 `CRAWL4AI_API_TOKEN` 전달 여부, `docker compose up -d caddy crawl4ai` |
| Cloudflare `429` | Quick Tunnel 동시 요청 200건 초과 | 개인용 사용 범위 확인 |

## `scaffold.sh`로 실행

```bash
bash ai/playbooks/mcp-web-stack/scaffold.sh --modules verify --dry-run
```

[← 이전: 06-ci-secrets.md](06-ci-secrets.md) · [진입점 README](README.md) · [다음: 08-scripts.md →](08-scripts.md)
