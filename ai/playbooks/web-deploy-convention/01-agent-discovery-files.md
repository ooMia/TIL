# 01 에이전트·검색 디스커버리 파일

배포된 웹 서비스가 에이전트와 검색 엔진에 자신을 알리는 최소 파일 5종(`robots.txt`, `llms.txt`, `sitemap.xml`, `security.txt`, `feed.xml`)의 목적, MIME 타입, 예시를 정리한다. 예시는 모두 문서용 도메인 `example.com` 을 쓴다.

## 한눈에 보기

| 파일 | URL | MIME·인코딩 | 근거 | 구분 |
| --- | --- | --- | --- | --- |
| `robots.txt` | `/robots.txt` | `text/plain`, UTF-8 | RFC 9309 | 필수 |
| `llms.txt` | `/llms.txt` | `text/plain; charset=utf-8` | llmstxt.org 제안(v2.1) | 필수 |
| `sitemap.xml` | `/sitemap.xml` | `application/xml`, UTF-8 | sitemaps.org | 권장 |
| `security.txt` | `/.well-known/security.txt` | `text/plain`, 기본 charset UTF-8 | RFC 9116 | 권장 |
| `feed.xml`·`rss.xml` | `/feed.xml` 또는 `/rss.xml` | `application/rss+xml` / `application/atom+xml` | RSS 2.0 / Atom | 선택 |

`next`: [02 SPA fallback 과 엣지 점검](02-spa-fallback-and-edge-checks.md) · [README](README.md)

## 1. `robots.txt` (필수)

### 목적과 규칙

- 크롤러에게 접근해도 되는 경로를 알려 주는 파일이다. RFC 9309(2022-09, Proposed Standard)가 형식을 정의한다.
- 경로는 서비스 최상위의 `/robots.txt` 하나뿐이다(하위 경로의 `robots.txt` 는 효력이 없다). UTF-8 인코딩, 미디어 타입 `text/plain` 이어야 한다.
- `robots.txt` 는 **접근 권한 통제가 아니다**(RFC 9309 §1). 차단은 WAF·인증 등 애플리케이션 계층에서 한다.
- 공통 문법: `#` 뒤는 주석이고 빈 줄은 그룹 안에서도 허용된다. 그룹은 `User-agent:` 한 줄 이상과 `Allow:`/`Disallow:` 규칙으로 이루어지며, 규칙 뒤에 다시 `User-agent:` 가 나오면 새 그룹이다(RFC 9309 §2.2).
- 같은 경로에 여러 규칙이 맞으면 **가장 긴 규칙**이 이기고, 길이가 같으면 `Allow` 가 `Disallow` 보다 우선한다(RFC 9309 §2.2.2).
- 특정 크롤러 토큰에 해당하는 그룹이 있으면 `User-agent: *` 그룹보다 그 그룹이 적용된다. 그래서 특정 봇을 막거나 허용할 때는 그 봇 그룹에 필요한 규칙을 함께 적는다.
- `Sitemap:` 은 robots.txt 그룹 문법이 아닌 다른 레코드로, 그룹을 끝내지 않으며 어디에 두든 유효하다.
- 규칙을 전혀 두지 않거나 파일이 없으면 일반적으로 모든 크롤러가 허용된다. 반대로 `Disallow: /` 는 해당 그룹의 모든 경로를 막는다.

### 예시 (`https://example.com/robots.txt`)

```text
# Example Service robots.txt
User-agent: *
Allow: /
Disallow: /admin
Disallow: /private

# 주요 AI 크롤러도 검색·안내 목적은 허용하되, 비공개 경로는 같이 막는다.
# (특정 User-agent 그룹은 * 그룹보다 우선하므로 규칙을 그룹 안에 모두 적는다.)
User-agent: GPTBot
Allow: /
Disallow: /admin
Disallow: /private

User-agent: ClaudeBot
Allow: /
Disallow: /admin
Disallow: /private

Sitemap: https://example.com/sitemap.xml
```

### 2026-12-22 실측 교훈: Cloudflare 관리형 `robots.txt`

Cloudflare 에서 **AI Crawl Control(AI Crawler and Agent access policies)** / **Bot Preference Sync** 를 켜고 정책을 Block·Disallow 로 두면, Cloudflare 가 오리진의 `robots.txt` 앞에 관리형 블록을 붙여 응답한다. 관리형 블록은 `# BEGIN Cloudflare Managed content` 로 시작하고, `Content-Signal` 줄과 함께 `ClaudeBot`, `GPTBot`, `Google-Extended`, `CCBot`, `Amazonbot`, `Bytespider` 같은 크롤러에 `Disallow: /` 를 넣는다.

- **증상**: 오리진 서버의 `robots.txt` 는 정상인데 `https://example.com/robots.txt` 응답에 `# BEGIN Cloudflare Managed content` 와 AI 봇 `Disallow: /` 가 보인다. `robots.txt` 가 오리진에 아예 없으면 Cloudflare 가 관리형 파일을 새로 만들어 제공하기도 한다.
- **확인 방법**:
  1. 엣지를 거친 응답을 본다: `curl -sS https://example.com/robots.txt | head -40`
  2. 오리진을 직접 가리켜 오리진 파일과 비교한다.
  3. Cloudflare 대시보드 **Settings → Bot traffic → AI Crawler and Agent access policies**(Search·Agent·Training 정책)와 **AI Crawl Control → Directives** 탭의 관리형 `robots.txt` 상태를 확인한다.
- **대응**: 에이전트·AI 검색을 허용하려면 Search·Agent 정책을 Allow(차단 안 함)로 두고, 학습만 막고 싶다면 Training 만 Disallow 로 둔다. 관리형 규칙을 끄려면 Bot Preference Sync 를 끄고 오리진 `robots.txt` 를 단일 기준으로 삼는다.
- `robots.txt` 의 `Disallow` 는 의사 표시일 뿐이고, AI Crawl Control 의 Block 은 엣지에서 기술적으로 차단한다는 점이 다르다. 검사기(`check_deploy_convention.py`)는 관리형 블록과 AI 봇 전체 차단 규칙을 `ai_bot_disallowed`·`cloudflare_managed_robots` 경고로 알린다.

공식 문서: [Cloudflare robots.txt setting](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/) · [AI Crawler and Agent access policies](https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots/) · [AI Crawl Control Directives](https://developers.cloudflare.com/ai-crawl-control/features/track-robots-txt/)

## 2. `llms.txt` (필수)

### 목적과 규칙

- 에이전트가 사이트를 이해하고 필요한 문서로 이동하도록 돕는 **Markdown 인덱스**다. [llmstxt.org 제안](https://llmstxt.org/)이 형식을 정의한다(현재 v2.1, 2026-11).
- 위치는 사이트 루트 `/llms.txt` 또는 하위 경로 `/docs/llms.txt`(그 경로 아래 페이지를 안내)다. 여러 개가 해당하면 가장 구체적인 파일이 우선한다.
- MIME 타입은 `text/plain; charset=utf-8` 이다. UTF-8 BOM 은 선택 사항이다.
- 형식(v2.1):
  - **H1 제목이 유일한 필수 섹션**이다. 첫 줄을 `# 사이트 이름` 으로 둔다.
  - 선택: 요약 blockquote(`> ...`), 단독 `Base URL: https://example.com/` 줄(상대 링크 기준), H3 이하의 상세 설명.
  - H2 섹션마다 선택적 요약문과 파일 목록을 둔다. 파일 목록은 `- [이름](링크): 설명` 형식의 Markdown 목록이다.
- 파일 자체는 컨텍스트에 들어갈 만큼 작게 유지하고, 자세한 내용은 링크 뒤에 둔다. 비밀값·내부 전용 URL·개인정보를 적지 않는다.
- 페이지별 Markdown 사본이 있으면 `.md` 를 붙이거나 확장자를 바꾼 URL(`/docs/page.html.md` 또는 `/docs/page.md`)을 제공하고, HTML `<link>` 나 HTTP `Link` 헤더로 연결한다.
  - `rel="alternate" type="text/markdown"`: 그 페이지의 Markdown 사본
  - `rel="describedby"`: 그 페이지를 설명하는 `llms.txt`
  - 예: `Link: </docs/api.md>; rel="alternate"; type="text/markdown", </llms.txt>; rel="describedby"`
- 긴 문서 전체를 한 파일로 묶은 `/llms-full.txt` 는 llmstxt.org 제안에 정의된 파일이 아니라 **생태계 관례**다. 필요하면 선택 파일로 두고 `llms.txt` 에서 링크한다.

### 예시 (`https://example.com/llms.txt`)

```markdown
# Example Service

> Example Service 의 공개 API 와 운영 문서를 에이전트가 빠르게 찾도록 정리한 인덱스다.

Base URL: https://example.com/

이 서비스는 공개 REST API 와 상태 페이지를 운영한다.

## Documentation

- [Quick start](docs/quick-start.md): 설치, API 키 발급, 첫 요청
- [API reference](docs/api.md): 엔드포인트, 인증, 오류 코드
- [Full documentation](llms-full.txt): 모든 문서를 한 파일로 묶은 판

## Policies

- [Security policy](security.md): 취약점 신고 절차와 연락처
```

## 3. `sitemap.xml` (권장)

### 목적과 규칙

- 검색 엔진에 사이트의 URL 목록을 알려 주는 XML 파일이다. [sitemaps.org 프로토콜](https://www.sitemaps.org/protocol.html)이 형식을 정의한다.
- UTF-8 인코딩 XML 이며 MIME 타입은 `application/xml`(또는 `text/xml`)이다.
- 루트에 `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">` 를 두고, 각 URL 을 `<url><loc>...</loc></url>` 로 적는다. 변경 시각은 `<lastmod>`(W3C datetime)에 적는다.
- URL 이 많으면 `<sitemapindex>` 로 여러 사이트맵을 묶는다. 한 사이트맵의 모든 URL 은 같은 호스트여야 한다.
- `robots.txt` 에 `Sitemap: https://example.com/sitemap.xml` 줄을 두면 크롤러가 위치를 찾기 쉽다.
- 정적 호스팅의 catch-all fallback 이 `/sitemap.xml` 에 HTML 을 돌려주지 않도록 한다([02 모듈](02-spa-fallback-and-edge-checks.md)).

### 예시 (`https://example.com/sitemap.xml`)

```xml
<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://example.com/</loc>
    <lastmod>2026-12-22</lastmod>
  </url>
  <url>
    <loc>https://example.com/docs/</loc>
    <lastmod>2026-12-22</lastmod>
  </url>
  <url>
    <loc>https://example.com/changelog</loc>
    <lastmod>2026-12-22</lastmod>
  </url>
</urlset>
```

## 4. `security.txt` (권장)

### 목적과 규칙

- 보안 연구자가 취약점을 신고할 연락처와 절차를 기계가 읽을 수 있게 적는 파일이다. [RFC 9116](https://www.rfc-editor.org/rfc/rfc9116.pdf)(Informational, 2022-04)가 형식을 정의한다.
- 권장 위치는 `/.well-known/security.txt` 다. HTTPS 로 접근해야 하고 MIME 타입은 `text/plain`, 기본 charset 은 UTF-8 이다. 레거시 호환을 위해 루트 `/security.txt` 를 둘 수 있지만 `/.well-known/` 쪽이 우선한다.
- 필수 필드는 `Contact` 와 `Expires` 다.
  - `Contact`: `mailto:` 또는 `https://` URL. 여러 개 가능.
  - `Expires`: ISO 8601 UTC 시각. 지나면 크롤러가 오래된 파일로 본다. 주기적으로 갱신한다.
- 자주 쓰는 선택 필드: `Preferred-Languages`, `Canonical`, `Policy`, `Acknowledgments`, `Hiring`.
- `#` 주석과 빈 줄을 허용한다. 비밀값이나 내부 전화번호 대신 공개용 연락처만 적는다.

### 예시 (`https://example.com/.well-known/security.txt`)

```text
# Example Service vulnerability disclosure policy
Contact: mailto:security@example.com
Expires: 2027-12-31T00:00:00Z
Preferred-Languages: ko, en
Canonical: https://example.com/.well-known/security.txt
Policy: https://example.com/security-policy
```

## 5. `feed.xml`·`rss.xml` (선택: 글·변경 이력이 쌓이는 사이트)

### 목적과 규칙

- 블로그·변경 이력·공지처럼 새 항목이 쌓이는 사이트는 RSS 2.0(`application/rss+xml`) 또는 Atom(`application/atom+xml`) 피드를 하나의 형식으로 제공한다.
- 피드 위치는 HTML `<head>` 의 자동 발견 링크로 알린다.
  - `<link rel="alternate" type="application/rss+xml" title="Example Service Changelog" href="https://example.com/feed.xml">`
- 응답의 `Content-Type` 이 피드 형식과 맞아야 한다. `text/html` 이나 XML 오류 페이지가 돌아오지 않게 한다.

### 예시 (`https://example.com/feed.xml`, RSS 2.0)

```xml
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Example Service Changelog</title>
    <link>https://example.com/changelog</link>
    <description>Example Service 변경 이력</description>
    <language>ko</language>
    <item>
      <title>2026-12-22: 에이전트용 llms.txt 공개</title>
      <link>https://example.com/changelog/2026-12-22</link>
      <guid isPermaLink="true">https://example.com/changelog/2026-12-22</guid>
      <pubDate>Tue, 22 Dec 2026 09:00:00 +0900</pubDate>
      <description>llms.txt 와 sitemap.xml, SPA 404 예외 라우팅을 적용했다.</description>
    </item>
  </channel>
</rss>
```

## 6. 그 밖의 선택 파일

| 파일 | 쓰는 경우 | 비고 |
| --- | --- | --- |
| `/llms-full.txt` | 문서가 길어 `llms.txt` 인덱스만으로 부족할 때 | `text/plain; charset=utf-8`. 제안서 표준이 아닌 관례이므로 `llms.txt` 에서 링크하고, 본문에 비밀값을 넣지 않는다 |
| `/.well-known/ai-plugin.json` | 사용하는 플랫폼이 이 경로의 매니페스트를 요구할 때만 | `application/json`. 초기 ChatGPT 플러그인 매니페스트 형식으로 쓰였고 현재는 플랫폼별 MCP·앱 등록이 일반적이다. 요구가 없으면 두지 않는다 |

## 7. 벤더별 MCP 연결 안내 연결법

서비스가 **MCP(Model Context Protocol) 서버**를 운영하면, 디스커버리 파일에서 MCP 엔드포인트 문서와 각 벤더의 연결 안내로 연결한다.

1. `llms.txt` 에 `## MCP` 섹션을 둔다. 엔드포인트·전송 방식(Streamable HTTP 등)·인증 방법을 설명하는 자체 문서 페이지로 링크하고, 필요하면 벤더 공식 연결 문서도 함께 링크한다.
2. `llms.txt` 에는 **토큰·클라이언트 시크릿·내부 주소를 적지 않는다.** MCP 엔드포인트 인증은 OAuth·API 키 등으로 문서화된 링크에서 처리한다.
3. MCP 서버는 사람이 클라이언트에 등록하는 API 엔드포인트이므로, `robots.txt` 로 크롤링을 허용하는 대상과 구분해 문서화한다. 공개 HTTPS(443)로 닿아야 하는 경우가 많다.

```markdown
## MCP

- [MCP server guide](mcp.md): Streamable HTTP 엔드포인트 `https://example.com/mcp` 와 인증 방법
- [Claude 커스텀 커넥터 안내](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp.md)
- [ChatGPT 커스텀 MCP 서버 연결](https://developers.openai.com/api/docs/guides/custom-mcp-server)
- [Google Cloud MCP 클라이언트 설정](https://docs.cloud.google.com/mcp/configure-mcp-ai-application)
```

2026-12-22 공식 문서 기준으로 벤더별 연결 방식과 문서 위치는 다음과 같다.

| 벤더 | 공식 문서 | 연결 요약 |
| --- | --- | --- |
| Anthropic Claude | [Get started with custom connectors using remote MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp.md) · [Add an unlisted connector](https://claude.com/docs/connectors/custom/add-unlisted) | Settings → Connectors → Add custom connector 에 원격 MCP 서버 URL 입력. 인증은 OAuth·API 키·No sign-in 중 선택. 서버는 공개 HTTPS 443 으로 닿아야 하고, 자체 OAuth 클라이언트를 쓰면 redirect URL 에 `https://claude.ai/api/mcp/auth_callback` 을 등록한다 |
| OpenAI ChatGPT | [Add custom MCP server](https://developers.openai.com/api/docs/guides/custom-mcp-server) · [Connecting custom MCP servers in ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) | ChatGPT 웹의 Plugins → Add custom MCP server 에서 서버 URL(SSE·streaming HTTP)과 인증을 설정한다. 워크스페이스 권한과 플랜 제한은 공식 문서를 따른다 |
| Google (Claude.ai·ChatGPT·Gemini CLI) | [Configure MCP in an AI application](https://docs.cloud.google.com/mcp/configure-mcp-ai-application) | 원격 MCP 엔드포인트 URL 을 클라이언트에 등록한다. Claude.ai 는 커스텀 커넥터(OAuth 클라이언트), Gemini CLI 는 `~/.gemini/extensions/<이름>/gemini-extension.json` 의 `mcpServers` 에 `httpUrl` 을 적는다 |
| MCP 공통 | [Model Context Protocol 문서](https://modelcontextprotocol.io/) | MCP 서버·클라이언트 구현과 전송 방식(stdio·Streamable HTTP)의 기준 문서 |

`next`: [02 SPA fallback 과 엣지 점검](02-spa-fallback-and-edge-checks.md) · [README](README.md)
