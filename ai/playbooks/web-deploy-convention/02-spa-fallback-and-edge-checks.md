# 02 SPA fallback 과 엣지 점검

싱글 페이지 애플리케이션(SPA)의 history fallback 이 디스커버리 파일까지 가로채는 함정과, Cloudflare 엣지에서 에이전트·점검 요청이 막히는 요인을 점검하는 방법을 정리한다.

`prev`: [01 에이전트·검색 디스커버리 파일](01-agent-discovery-files.md) · [README](README.md)

## 1. 함정: 없는 `.txt`·`.xml`·`/.well-known/*` 가 `200 text/html` 로 돌아온다

SPA 는 `/about` 같은 클라이언트 라우트를 서버에서 알 수 없으므로, 보통 모든 GET 요청을 `index.html` 로 넘긴다. 이 설정이 **없는 디스커버리 경로**에도 적용되면 다음과 같은 응답이 나온다.

```text
# 나쁜 예: 없는 경로인데 200 + text/html
$ curl -sS -o /dev/null -D - https://example.com/.well-known/nonexistent-check.txt
HTTP/2 200
content-type: text/html; charset=utf-8

$ curl -sS https://example.com/robots.txt | head -1
<!DOCTYPE html>
```

기대하는 응답은 **진짜 `404`** 다.

```text
# 좋은 예: 없는 경로는 404
$ curl -sS -o /dev/null -D - https://example.com/.well-known/nonexistent-check.txt
HTTP/2 404
content-type: text/plain; charset=utf-8
```

### 왜 문제인가

- `robots.txt`·`llms.txt`·`sitemap.xml`·`security.txt` 를 요청한 크롤러·에이전트가 HTML 을 받는다. 파일이 없는 것과 실제로 HTML 이 있는 것은 다르게 해석되며, 파서는 형식 오류를 낸다.
- 검색 엔진과 에이전트 입장에서는 `200` 응답이므로 "이 URL 에 콘텐츠가 있다"고 오인하고 캐시·색인할 수 있다.
- 상태 코드만 보면 정상으로 보여서 배포 후 놓치기 쉽다. `Content-Type` 과 없는 경로 프로브를 함께 확인해야 잡힌다.

### 예외로 둘 경로

최소한 다음 세 부류는 HTML fallback 대상에서 빼고, 파일이 없으면 `404`(또는 `410`)를 반환한다.

- `*.txt` (`/robots.txt`, `/llms.txt`, `/llms-full.txt`, `/.well-known/security.txt` 등)
- `*.xml` (`/sitemap.xml`, `/feed.xml`, `/rss.xml`, `/.well-known/*.xml` 등)
- `/.well-known/*` (경로 전체)

여기에 더해 `*.json`, `*.md`, `*.webmanifest` 같은 기계 판독 파일도 함께 예외로 두는 것이 안전하다.

## 2. 설정 예시

### Caddy

`handle` 블록은 위에서부터 먼저 맞는 것 하나만 실행한다. 확장자·`/.well-known/` 예외를 먼저 두고, 나머지에만 `try_files` fallback 을 적용한다. `file_server` 는 파일이 없으면 `404` 를 반환한다.

```caddyfile
example.com {
    root * /srv/site
    encode gzip

    # 디스커버리·기계 판독 파일: fallback 없이 파일이 있을 때만 제공, 없으면 404
    @discovery path *.txt *.xml /.well-known/*
    handle @discovery {
        file_server
    }

    # 그 밖의 경로만 SPA history fallback
    handle {
        try_files {path} /index.html
        file_server
    }
}
```

파일이 정말 있는 `/robots.txt` 는 첫 `handle` 에서 그대로 제공되고, 없는 `/.well-known/nonexistent-check.txt` 는 `file_server` 가 `404` 를 반환한다. 두 번째 `handle` 로 넘어가지 않는다.

### Nginx

정규식 location 은 일반 prefix location 보다 우선하고, `^~` prefix location 은 정규식 location 보다 우선한다. `try_files $uri =404;` 로 파일이 없으면 즉시 `404` 를 낸다.

```nginx
server {
    listen 443 ssl;
    server_name example.com;
    root /srv/site;
    index index.html;

    # SPA history fallback
    location / {
        try_files $uri $uri/ /index.html;
    }

    # .txt / .xml 확장자는 index.html 로 넘기지 않는다
    location ~* \.(txt|xml)$ {
        try_files $uri =404;
    }

    # /.well-known/* 는 ^~ 로 위 정규식보다 먼저 고정한다
    location ^~ /.well-known/ {
        try_files $uri =404;
    }
}
```

| 요청 | 처리 |
| --- | --- |
| `/about` | `location /` → `index.html` |
| `/robots.txt` (파일 있음) | `location ~* \.(txt\|xml)$` → 파일 제공 |
| `/robots.txt` (파일 없음) | `location ~* \.(txt\|xml)$` → `404` |
| `/.well-known/security.txt` | `location ^~ /.well-known/` → 파일 제공 또는 `404` |

### Express (Node.js)

정적 파일 제공 → 디스커버리 경로 `404` → 나머지 SPA fallback 순서가 핵심이다.

```js
const express = require("express");
const path = require("node:path");

const app = express();
const dist = path.join(__dirname, "dist");

// 1) 실제 정적 파일(robots.txt, llms.txt, sitemap.xml, .well-known/*)을 먼저 제공한다.
//    dotfiles: "allow" 여야 .well-known/* 안의 파일을 static 이 무시하지 않는다.
app.use(express.static(dist, { index: false, dotfiles: "allow" }));

// 2) 없는 디스커버리 경로는 index.html 로 넘기지 않고 진짜 404 를 반환한다.
const discoveryPath = [/\.(txt|xml)$/i, /^\/\.well-known\//];
app.use((req, res, next) => {
  if (discoveryPath.some((pattern) => pattern.test(req.path))) {
    return res.status(404).type("text/plain").send("Not Found");
  }
  next();
});

// 3) 그 밖의 GET 요청만 SPA history fallback (정규식 경로는 Express 4·5 모두 동작)
app.get(/.*/, (req, res) => {
  res.sendFile(path.join(dist, "index.html"));
});

app.listen(3000);
```

- `express.static` 기본값은 `dotfiles: "ignore"` 라서 `/.well-known/` 안 파일을 그냥 지나치기 쉽다. `dotfiles: "allow"` 로 바꾸지 않으면 `security.txt` 같은 파일이 fallback 으로 가거나 404 가 된다.
- `res.sendFile` 대신 `res.send` 로 HTML 을 보내도 되지만, `404` 예외를 지나치지 않게 미들웨어 순서를 유지한다.

### 정적 호스팅·CDN 의 catch-all 설정도 같은 함정을 만든다

Netlify `_redirects` 의 `/* /index.html 200` 같은 catch-all rewrite, Vercel 의 catch-all rewrite, CloudFront 의 Custom Error Response(`404` → `/index.html` + `200`) 등도 없는 디스커버리 경로에 HTML 을 돌려줄 수 있다. 파일이 실제로 있으면 그 파일이 먼저 제공되는지, 없는 경로는 상태 코드가 `404` 인지 배포 후에 확인한다.

## 3. Cloudflare 엣지 확인 체크리스트

오리진 라우팅이 맞아도 Cloudflare 엣지가 요청을 막거나 `robots.txt` 를 바꿔 낄 수 있다. 아래를 순서대로 확인한다.

| 항목 | 대시보드 위치 | 흔한 증상 | 확인·대응 |
| --- | --- | --- | --- |
| **AI Crawl Control / Managed `robots.txt`** (Bot Preference Sync) | Settings → Bot traffic → AI Crawler and Agent access policies · AI Crawl Control → Directives | `robots.txt` 앞에 `# BEGIN Cloudflare Managed content` 가 붙고 `ClaudeBot`·`GPTBot`·`Google-Extended`·`CCBot` 등에 `Disallow: /` 가 생김 | 오리진 파일과 엣지 응답을 함께 본다. Search·Agent·Training 정책을 검토하고, 허용할 봇은 정책을 Allow 로 바꾸거나 Bot Preference Sync 를 끈다 |
| **Bot Fight Mode** (무료) | Security → Settings → Bot traffic → Bot Fight Mode | 정상 크롤러·API·점검 요청에 `403` 또는 JS 챌린지(`cf-mitigated: challenge`) | 무료 Bot Fight Mode 는 WAF custom rule 의 Skip 으로 우회할 수 없다. 끄거나, 세밀한 예외가 필요하면 Super Bot Fight Mode(Pro 이상)로 올린다 |
| **Browser Integrity Check** (BIC) | Security → Settings → DDoS 공격 필터 → Browser integrity check | 비표준·빈 User-Agent 에 `403 error code: 1010` | 앱을 식별하는 설명적 `User-Agent` 를 보낸다(브라우저인 척할 필요 없음). `*.pages.dev`·`*.workers.dev` 와 Pages 프로젝트 커스텀 도메인은 BIC 가 항상 켜져 있어 우회 설정이 통하지 않는다 |
| **Super Bot Fight Mode** (Pro 이상) | Security → Settings → Bot traffic | Verified bots·자동화 도구 챌린지 | WAF custom rule 의 Skip 으로 승인한 봇·경로를 예외 처리한다 |
| **WAF custom rules·rate limiting·Managed Challenge·Under Attack Mode** | Security → WAF / Security Events | `403`/`429`/`503`, 챌린지 HTML, `cf-mitigated: challenge` | Security Events 에서 막힌 규칙을 확인하고, 점검 클라이언트 UA·경로용 예외를 둔다 |
| **User-Agent 누락** | (클라이언트) | `403`, `error code: 1010`, 챌린지 | 항상 명시적 User-Agent 를 보낸다. 검사기 기본값은 `web-deploy-convention-check/1.0 (+https://github.com/oomia/TIL)` |

Cloudflare 공식 문서:

- [robots.txt setting (managed robots.txt·Bot Preference Sync)](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/)
- [AI Crawler and Agent access policies](https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots/)
- [AI Crawl Control Directives](https://developers.cloudflare.com/ai-crawl-control/features/track-robots-txt/)
- [Browser Integrity Check](https://developers.cloudflare.com/waf/tools/browser-integrity-check/) — 기본 활성화, 설명적 `User-Agent` 를 보내면 된다는 안내 포함
- [Error 1010](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/) — Python `urllib` 기본 UA 가 Pages/Workers 에서 막히는 사례
- [Bot Fight Mode](https://developers.cloudflare.com/bots/get-started/bot-fight-mode/) — API·모바일 트래픽을 챌린지할 수 있고 WAF Skip 으로 우회 불가

### 엣지와 오리진을 나눠 보는 명령

```bash
# 엣지 응답 헤더와 상태 (명시적 UA)
curl -sS -D - -o /dev/null -A "web-deploy-convention-check/1.0" \
  https://example.com/robots.txt
curl -sS -D - -o /dev/null -A "web-deploy-convention-check/1.0" \
  https://example.com/.well-known/nonexistent-check.txt

# robots.txt 본문 앞부분(관리형 블록 확인)
curl -sS -A "web-deploy-convention-check/1.0" https://example.com/robots.txt | head -40

# 오리진을 직접 가리키는 경로(예: 터널·내부 호스트)로 같은 파일을 받아 비교한다.
# 실제 호스트·IP·터널 주소는 문서·저장소에 적지 않는다.

# 자동 점검(마크다운 / JSON)
python3 ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py \
  --base-url https://example.com
python3 ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py \
  --base-url https://example.com --format json
```

## 4. 검사기 결과 코드 해설

`check_deploy_convention.py` 가 내는 주요 `code` 와 대응은 다음과 같다.

| code | 심각도 | 의미 | 대응 |
| --- | --- | --- | --- |
| `spa_html_fallback` | 실패 | `200` 응답이 HTML 이거나 본문이 HTML(SPA index.html fallback) | 이 문서의 Caddy·Nginx·Express 예외 라우팅 적용 |
| `soft_200` | 실패 | 없는 프로브 경로가 `404` 가 아닌 `2xx`(예: `200 text/plain`, `204`) | 없는 경로는 `404`/`410` 반환 |
| `missing_required` | 실패 | 필수 파일이 `404`/`410` | `robots.txt`·`llms.txt` 배포 |
| `unexpected_status` | 실패·경고 | 기대 상태(200 또는 404)와 다른 응답, 연결 오류 | 서버 로그·라우팅 확인 |
| `content_type_mismatch` | 실패·경고 | MIME 타입 불일치 | 정적 파일 MIME 설정 수정 |
| `charset_missing` / `charset_mismatch` | 실패 | `/llms.txt` 에 `charset=utf-8` 이 없거나 다른 charset | `text/plain; charset=utf-8` 로 응답 |
| `invalid_utf8_body` | 실패 | `/llms.txt` 의 `Content-Type` 은 UTF-8 이지만 본문 바이트가 UTF-8 로 디코딩되지 않음 | 파일을 UTF-8 로 저장해 배포 |
| `body_prefix_only` | 경고 | 응답이 `256 KiB` 제한에 닿아 앞부분만 확인함 | 정상 파일이 크다면 앞부분만 검사한 결과임을 감안 |
| `empty_body` | 실패·경고 | 필수 본문이 비었거나 `robots.txt` 가 빔 | 내용 채우기 |
| `edge_blocked` | 실패·경고 | Cloudflare 챌린지·차단 페이지로 보이는 `403`/`429`/`503` | 위 엣지 체크리스트 확인 |
| `ai_bot_disallowed` | 경고 | 주요 AI 봇이 `Disallow: /` 로 차단 | 의도인지 확인. Cloudflare 관리형 블록이면 정책 점검 |
| `all_bots_disallowed` | 경고 | `User-agent: *` 가 `Disallow: /` | 전체 차단이 의도인지 확인 |
| `cloudflare_managed_robots` | 경고 | `# BEGIN Cloudflare Managed content` 포함 | AI Crawl Control·Bot Preference Sync 설정 확인 |
| `missing_recommended` | 경고 | 권장 파일(`sitemap.xml`·`security.txt`) 없음 | 여유가 되면 추가 |
| `missing_title` | 경고 | `llms.txt` 첫 제목(H1) 없음 | 첫 줄을 `# 제목` 으로 |
| `invalid_sitemap_body` | 경고 | 사이트맵에 `<urlset>`/`<sitemapindex>` 없음 | 사이트맵 형식 확인 |
| `missing_contact` / `missing_expires` | 경고 | `security.txt` 의 RFC 9116 필수 필드 누락 | `Contact`·`Expires` 추가 |
| `redirected` | 경고 | 요청 경로가 다른 URL 로 리디렉션 | 최종 URL 이 fallback·로그인 페이지가 아닌지 확인 |

`prev`: [01 에이전트·검색 디스커버리 파일](01-agent-discovery-files.md) · [README](README.md)
