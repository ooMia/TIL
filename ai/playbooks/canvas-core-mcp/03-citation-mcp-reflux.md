# 03. 1단계 `citation-mcp` 환류 기록 — `ooMia/mcp-ai-search` → `mcp-web-stack`

[← 이전: 02-remote-mcp-deploy.md](02-remote-mcp-deploy.md) · [진입점 README](README.md)

**목표:** 에이전틱 파이프라인 1단계로 합류한 인용 검증 MCP 서버 `citation-mcp`를 `ooMia/mcp-ai-search`에서 `ooMia/mcp-web-stack`으로 이식·배포·검증한 과정을 재현 가능한 형태로 남긴다. 2026-12-22(KST) 완료 기준이다.

> 이 기록에는 실제 터널 호스트명·외부 IP·토큰·키 값을 적지 않는다. 검증 대상 주소는 `MCP_BASE_URL` 환경변수로만 안내한다.

## 요약

| 항목 | 내용 |
| --- | --- |
| 원본 | `ooMia/mcp-ai-search`의 인용 검증 코어(`links.ts`, `markdown.ts`, `result.ts` 등)와 단위 테스트 |
| 대상 | `ooMia/mcp-web-stack` `citation-mcp/` + `docs/ADR-citation-mcp.md` + compose·Caddy·README·CLIENT_SETUP |
| 커밋(`main`) | `d42e5a5` — `feat: add citation-mcp citation verification MCP server`<br>`7197cd7` — `fix: rewrite /cite/health to citation-mcp /health` |
| 런타임 | Node 22 Alpine + TypeScript 타입 스트리핑, stateless Streamable HTTP(`enableJsonResponse`, SSE 미사용) |
| 엔드포인트 | `GET /cite/health`(무인증 상태) · `POST /cite/mcp`(Caddy Bearer 검증 후 `/cite` 접두사 제거 → `citation-mcp:8090/mcp`) |
| 도구 | `verify_citations`, `search_and_cite` |
| 로컬 검증 | `tsc --noEmit` 통과, 단위·통합 테스트 **64/64 통과**(`links` 22 · `markdown` 13 · `inline` 22 · `mcp` 7) |
| 배포 | GCP `mcp-web-canary` 컨테이너 **6/6 healthy**, `citation-mcp` 메모리 **41.24MiB / 256MiB** (2026-12-22 `mcp-web-canary` 시점 기록) |
| 라이브 호출 | `/health`·`/cite/health` 200, 무인증·오류 토큰 401, Bearer `initialize`·`tools/list` 200, `verify_citations` 2/1/1, `search_and_cite` 5/5 verified, 기존 `/mcp`·`/crawl4ai/md` 회귀 200 |

## ADR: 유지·이식·제거한 것

| 원본 요소 | 처리 | 결과·근거 |
| --- | --- | --- |
| 인용 검증 코어(`links.ts`, `markdown.ts`, `result.ts`)와 단위 테스트(`links.test.ts`, `markdown.test.ts`, `inline.test.ts`) | **유지·이식** | headless Node 22 + TypeScript로 `citation-mcp/`에 옮김. CommonMark AST(`mdast-util-from-markdown`)로 인라인/베어/깨진 링크 인용을 **UTF-16 오프셋 그대로** 추출 |
| 목적지 판정 | **유지** | `http`/`https`만 허용. Google `/goto?url=`·`/url?q=` 래퍼는 로컬에서 해석하고, 불투명 토큰은 호출자가 넘긴 `redirects` 매핑으로만 푼다. 판정은 `verified`·`unsafe`·`unresolved`·`not_checked` |
| 결과 형식 | **유지** | 원문 + `## 출처` 목록, 구조화 결과 `citations`, `candidates`, `verification`, `summary`(상태별 개수) |
| `search_and_cite` | **재설계** | Google AI Mode UI 스크래핑 대신 내부 SearXNG JSON API(`/search?q=...&format=json`)를 호출하고, 만든 인용 Markdown을 같은 검증 엔진에 통과시켜 `verifiedUrls`를 돌려준다 |
| `htmlLinks`(직렬화 HTML 파서) | **유지** | 순수 정규식 파서라 그대로 이식 |
| Windows 클립보드(`clip.ps1`) | **제거** | Linux 서버 컨테이너에서 돌 수 없는 데스크톱 종속 |
| 명명된 파이프 잠금(`browser.ts`), BrowserSkill(`bsk.ts`, `bsk-daemon.ts`) | **제거** | 대화형 브라우저 데몬 없이 HTTP MCP로 동작 |
| Google AI Mode UI 셀렉터 스크래핑·DOM 앵커 스크래퍼(`anchors`) | **제거** | UI 변경과 차단에 취약. 앵커는 호출자 `redirects` 또는 `search_and_cite`의 내부 인용으로 대체 |
| `doctor`/`register`, `.cmd`/`.sh` 실행 스크립트 | **제거** | 서버 서비스에는 불필요 |
| MCP 서버·컨테이너 구성 | **신설** | `@modelcontextprotocol/sdk` 1.32.2 Streamable HTTP, `zod` 3.25.76, `mdast-util-from-markdown` 2.1.0, `node:22-alpine`, `USER node`, 메모리 limit 256M |

## 도구 계약

| 도구 | 입력 | 출력 |
| --- | --- | --- |
| `verify_citations` | `{ text: string, redirects?: Record<string, string> }` — `redirects`는 불투명 Google 리다이렉트 토큰(`via URL` → 목적지 URL) 매핑 | `markdown`(원문 + `## 출처`), `citations`, `candidates`, `verification`, `summary`(`verified`·`unsafe`·`unresolved`·`not_checked`) |
| `search_and_cite` | `{ query: string, max_results?: number }` — 기본 5, 최대 10 | 인용이 붙은 `markdown`, `verifiedUrls`, 같은 구조화 결과. `SEARXNG_URL`(기본 내부 SearXNG JSON API) 호출 |

### HTTP 표면과 오류

| 메서드·경로 | 인증(Caddy) | 앱 동작 |
| --- | --- | --- |
| `GET /health` → 외부 `/cite/health` | 없음 | `200` `{"status":"ok","service":"citation-mcp"}` (HEAD도 200) |
| `POST /mcp` → 외부 `/cite/mcp` | `Authorization: Bearer $MCP_BEARER_TOKEN` | 무인증·오류 토큰 `401`(WWW-Authenticate 없음). 정상 토큰은 `/cite` 접두사를 벗겨 앱 `/mcp`로 전달 |
| `/mcp`의 `GET`·`DELETE` 등 | — | `405`, `Allow: POST` |
| 본문 파싱 실패 | — | `400` JSON-RPC parse error |
| 본문 2MiB 초과 | — | `413` |

## Caddy 라우팅 스니펫

```caddy
	# citation-mcp health mirrors the unauthenticated /health policy (status only).
	@cite_health path /cite/health
	handle @cite_health {
		rewrite * /health
		reverse_proxy citation-mcp:8090
	}

	# citation-mcp MCP endpoint: same Bearer boundary as /mcp; /cite prefix is stripped
	# so /cite/mcp reaches citation-mcp:8090/mcp.
	handle_path /cite/* {
		@unauthorized not header Authorization "Bearer {$MCP_BEARER_TOKEN}"
		respond @unauthorized "401 Unauthorized" 401
		reverse_proxy citation-mcp:8090
	}
```

- 기존 `/health`·`/mcp*`·`/crawl4ai/*` 라우팅은 바꾸지 않았고, `citation-mcp`도 `mcp_net` 안에만 두어 호스트 포트를 공개하지 않는다.
- 새 비밀값·`.env` 항목은 없다. 기존 `MCP_BEARER_TOKEN` 경계를 그대로 재사용한다.
- compose 서비스는 `PORT=8090`, `SEARXNG_URL=http://searxng:8080`, `memory: 256M`, healthcheck `GET /health`다.

## 재현 방법

```bash
# 1) 로컬 검증 (저장소 루트, citation-mcp가 있는 사본에서)
cd citation-mcp
npm ci
npm run check        # tsc --noEmit
npm test             # node --test --test-concurrency=1 "test/*.test.ts" -> 64/64

# 2) 대상 VM에서 컨테이너 상태 확인 (호스트·계정 값은 환경변수/SSH 설정로만)
docker compose ps
docker stats --no-stream

# 3) 외부 HTTPS 라이브 검증 (검증 환경에서, 값은 vault 등에서 환경변수로만 주입)
export MCP_BASE_URL="<스택 공개 HTTPS 기준 주소>"
export MCP_BEARER_TOKEN="<vault에서 주입한 값>"

curl -sS -o /dev/null -w 'health=%{http_code}\n'      "$MCP_BASE_URL/health"
curl -sS -o /dev/null -w 'cite_health=%{http_code}\n' "$MCP_BASE_URL/cite/health"
curl -sS -o /dev/null -w 'noauth=%{http_code}\n' -X POST "$MCP_BASE_URL/cite/mcp" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'
```

- 토큰은 명령줄 인자·`set -x`·로그에 남기지 않는다. 결과 보고에는 상태 코드·개수만 적는다.
- 라이브 검증의 전체 기준과 스택 공통 검증 항목은 [mcp-web-stack 07-verify.md](../mcp-web-stack/07-verify.md)를 본다.

## 라이브 검증 결과 (2026-12-22, GCP canary)

> 2026-12-22 `mcp-web-canary` 시점의 역사 기록이다. 이 VM은 2026-12-23 삭제되고 서울 `one-gateway`로 재생성됐다.

| # | 검사 | 결과 |
| --- | --- | --- |
| 1 | `GET /health` · `GET /cite/health` | **200** |
| 2 | `POST /cite/mcp` 무인증 / 잘못된 토큰 | **401** |
| 3 | Bearer `POST /cite/mcp` `initialize` · `tools/list` | **200**, 도구 `verify_citations`, `search_and_cite` |
| 4 | `verify_citations` — 정상 URL + Google `/goto` 래퍼 + 빈 주소 + 깨진 인용 혼합 입력 | **200**, `verified: 2`, `unsafe: 1`, `unresolved: 1` |
| 5 | `search_and_cite` — `"Model Context Protocol specification"` | **200**, `completed`, **5/5 verified** |
| 6 | 기존 `/mcp`(`searxncrawl`) · `/crawl4ai/md` 회귀 | **200** |
| 7 | GCP `mcp-web-canary` 컨테이너 상태 (2026-12-22 시점 기록) | **6/6 healthy**, `citation-mcp` 메모리 **41.24MiB / 256MiB** |

## 한계와 후속

- **확인 안 함:** Google AI Mode UI에서 직접 앵커를 긁어오는 기능은 의도적으로 빠졌고, 이 경로의 재현·검증은 하지 않았다. 불투명 `/goto?url=` 토큰은 호출자가 준 `redirects` 매핑으로만 해석된다.
- **확인 안 함:** `search_and_cite`는 이번 라이브 검증에서 SearXNG 내부 호출이 정상 동작했지만, 검색 품질·결과 변화는 시간·엔진 상태에 따라 달라진다. `mcp` 테스트의 SearXNG 경로는 스텁으로 검증했다.
- **확인 안 함:** 고정 도메인 Named Tunnel에서는 검증하지 않았다. Quick Tunnel 임시 호스트명은 `cloudflared` 재시작마다 바뀌므로 클라이언트는 `/cite/mcp` 경로만 고정하고 호스트는 `bootstrap.sh --print-guide` 등으로 확인해 갱신한다.
- `bootstrap.sh`의 `.runtime/connection-info.txt`에는 기존 `/mcp`·`/crawl4ai`만 기록된다. citation 엔드포인트는 `README.md`·`docs/CLIENT_SETUP.md` 안내를 따른다.
- 검증 범위는 위 표에 적은 상태 코드·건수까지다. 인용 판정의 내용 정확도(어떤 링크가 실제로 안전한지)는 검증 엔진의 규칙을 따르며 이 기록에서 별도로 평가하지 않았다.
