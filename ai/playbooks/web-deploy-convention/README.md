# 에이전트·검색 친화 웹 배포 컨벤션 플레이북

개발 저장소에 `AGENTS.md`가 에이전트의 표준 진입 문서가 된 것처럼, **배포된 웹 서비스**에도 에이전트와 검색 엔진이 기계적으로 읽을 수 있는 최소 계약을 모듈형으로 정리한다. 2026-12-22(KST) 실측에서 확인한 Cloudflare 관리형 `robots.txt`의 AI 봇 차단과 SPA HTML fallback 함정을 반영했다.

> 이 문서에는 실제 서비스의 도메인·계정·토큰·IP 를 적지 않는다. 예시는 모두 `example.com` 처럼 문서용 도메인과 일반 원칙만 쓴다.

## 필수 / 권장 / 선택 파일 한눈에 보기

| 구분 | 경로 | MIME 타입 | 역할 | 검사기 판정 |
| --- | --- | --- | --- | --- |
| **필수** | `/robots.txt` | `text/plain` | 크롤러 접근 규칙과 `Sitemap:` 위치 안내 | 실패 |
| **필수** | `/llms.txt` | `text/plain; charset=utf-8` | 에이전트용 사이트 안내 인덱스(Markdown) | 실패 |
| **필수** | SPA 404 예외 라우팅 | — | 없는 `.txt`·`.xml`·`/.well-known/*` 는 HTML fallback 대신 진짜 `404` | 프로브 2개로 실패 판정 |
| **권장** | `/sitemap.xml` | `application/xml` | 검색 엔진용 URL 목록 | 경고 |
| **권장** | `/.well-known/security.txt` | `text/plain` | 취약점 신고 연락처(RFC 9116) | 경고 |
| **선택** | `/llms-full.txt` | `text/plain; charset=utf-8` | 긴 문서 전체를 한 파일로 묶은 판(생태계 관례) | — |
| **선택** | `/feed.xml`·`/rss.xml` | `application/rss+xml` 또는 `application/atom+xml` | 글·변경 이력이 쌓이는 사이트의 구독 피드 | — |
| **선택** | `/.well-known/ai-plugin.json` | `application/json` | 플랫폼이 요구할 때만 두는 레거시 성격 파일 | — |

SPA 404 예외 라우팅은 파일 하나가 아니라 **라우팅 규칙**이다. 없는 `.txt`/`.xml`/`/.well-known/*` 경로가 `200 text/html`(`index.html`)로 돌아가면 에이전트·검색 엔진이 404 대신 HTML 을 받는다. 이 플레이북에서는 이를 **필수**로 본다.

## 폴더 구성

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점: 필수·권장·선택 표, 빠른 시작, 검사기 판정 기준, 실측 교훈, 체크리스트 |
| [`01-agent-discovery-files.md`](01-agent-discovery-files.md) | `robots.txt`·`llms.txt`·`sitemap.xml`·`security.txt`·`feed.xml` 의 목적, MIME, 예시(`example.com`), 벤더별 MCP 연결 안내 링크 방법 |
| [`02-spa-fallback-and-edge-checks.md`](02-spa-fallback-and-edge-checks.md) | SPA HTML fallback 함정, Caddy·Nginx·Express 예외 라우팅 예시, Cloudflare 엣지 확인 체크리스트 |
| `scripts/check_deploy_convention.py` | Python 3 표준 라이브러리만 쓰는 자동 점검 스크립트 |
| `scripts/test_check_deploy_convention.py` | 로컬 mock HTTP 서버(`http.server`) 기반 단위 테스트 32개 |
| `.gitignore` | `__pycache__/`, `*.pyc` 제외 |

## 빠른 시작

```bash
# 1) 배포된 사이트 점검 (마크다운 요약, 기본)
python3 ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py \
  --base-url https://example.com

# 2) 기계가 읽을 JSON 출력
python3 ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py \
  --base-url https://example.com --format json

# 3) User-Agent·타임아웃 바꾸기
python3 ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py \
  --base-url https://example.com --timeout 5 \
  --user-agent "my-checker/1.0 (+https://example.com/bot)"

# 4) 검사기 자체 테스트
python3 ai/playbooks/web-deploy-convention/scripts/test_check_deploy_convention.py -v
```

점검 경로는 다음 6개다. 모두 인증 없는 읽기 전용 `GET` 이다.

| 점검 id | 경로 | 구분 | 기대 결과 |
| --- | --- | --- | --- |
| `robots_txt` | `/robots.txt` | 필수 | `200`, `text/plain`, 주요 AI 봇 전체 차단 규칙 없음 |
| `llms_txt` | `/llms.txt` | 필수 | `200`, `text/plain; charset=utf-8`, 본문 존재 |
| `probe_well_known` | `/.well-known/nonexistent-check.txt` | 필수 | `404` 또는 `410` (HTML 은 물론 어떤 2xx 도 아님) |
| `probe_sitemap` | `/nonexistent-sitemap-check.xml` | 필수 | `404` 또는 `410` |
| `sitemap_xml` | `/sitemap.xml` | 권장 | `200`, `application/xml`, `<urlset>` 또는 `<sitemapindex>` |
| `security_txt` | `/.well-known/security.txt` | 권장 | `200`, `text/plain`, `Contact`·`Expires` |

### 종료 코드와 판정

| 종료 코드 | 의미 |
| ---: | --- |
| `0` | 필수 점검이 모두 통과했다. 경고는 있을 수 있다 |
| `1` | 필수 실패가 하나 이상 있다 |
| `2` | 사용법 오류(`--base-url` 형식 오류, 필수 인자 누락 등) |

**실패로 처리하는 것**

- 필수 파일이 없거나(`404`/`410`) `200` 이 아닌 응답, 연결 오류·타임아웃
- `Content-Type` 불일치. `/llms.txt` 는 `text/plain` 과 `charset=utf-8`(대소문자 무관) 둘 다 확인하고, 본문 바이트가 실제 UTF-8 로 디코딩되는지도 확인한다
- `200` 응답이 HTML 이거나, `Content-Type` 이 `text/plain` 이어도 본문이 HTML(`<!DOCTYPE html>`/`<html>`)인 경우
- 없는 프로브 경로가 `404` 가 아닌 `2xx`(soft 200) 또는 그 밖의 상태
- Cloudflare 챌린지·차단 페이지로 보이는 `403`/`429`/`503`(응답 헤더 `cf-mitigated: challenge` 또는 Cloudflare 표식·차단 페이지 본문)

**경고로 처리하는 것**(종료 코드 유지)

- `robots.txt` 가 주요 AI 봇 또는 `User-agent: *` 를 `Disallow: /` 로 차단
- `robots.txt` 에 Cloudflare 관리형 블록(`# BEGIN Cloudflare Managed content`)이 포함
- 권장 파일 누락, 권장 파일의 `Content-Type`·본문 형식 문제, `security.txt` 의 `Contact`/`Expires` 누락
- `llms.txt` 첫 제목(H1) 누락, 빈 `robots.txt`
- 리디렉션 발생(최종 URL 을 함께 표시)

### User-Agent 를 명시하는 이유

Cloudflare 의 **Browser Integrity Check** 는 기본적으로 켜져 있고, User-Agent 가 없거나 비표준인 클라이언트를 챌린지·차단한다. Python `urllib` 기본 UA 는 `*.pages.dev`·`*.workers.dev` 와 Pages 프로젝트 커스텀 도메인에서 `403 error code: 1010` 으로 차단될 수 있다. 그래서 검사기는 항상 다음 UA 를 보낸다(브라우저인 척하지 않고 자기 앱을 밝히는 용도).

```text
web-deploy-convention-check/1.0 (+https://github.com/oomia/TIL)
```

`--user-agent` 로 바꿀 수 있다. 자세한 엣지 차단 요인은 [02 모듈](02-spa-fallback-and-edge-checks.md)에 정리했다.

## 2026-12-22 실측 교훈

1. **Cloudflare 관리형 `robots.txt` 가 오리진 파일을 덮어 앞에 붙는다.** Cloudflare **AI Crawl Control / Bot Preference Sync** 로 정책을 Block/Disallow 로 두면, Cloudflare 가 `# BEGIN Cloudflare Managed content` 블록을 응답 앞에 붙여 `ClaudeBot`, `GPTBot`, `Google-Extended`, `CCBot`, `Amazonbot`, `Bytespider` 등에 `Disallow: /` 를 넣을 수 있다. 오리진의 `robots.txt` 만 보면 정상인데 엣지 응답은 다르므로 **둘 다** 확인한다. (검사기는 `ai_bot_disallowed`·`cloudflare_managed_robots` 경고로 잡는다.)
2. **SPA history fallback 이 디스커버리 파일까지 삼킨다.** `try_files ... /index.html` 같은 설정은 없는 `/robots.txt`·`/llms.txt`·`/sitemap.xml`·`/.well-known/*` 에도 `200 text/html` 을 돌려준다. 라우터 예외를 두어 진짜 `404` 를 반환한다. ([02 모듈](02-spa-fallback-and-edge-checks.md))
3. **기본 HTTP 클라이언트 UA 가 Cloudflare 에서 막힐 수 있다.** Python `urllib` 같은 라이브러리의 기본 UA 를 그대로 쓰지 말고 앱을 식별하는 UA 를 보낸다. 검사기는 UA 를 명시한다.

## 적용 체크리스트

- [ ] `/robots.txt` 를 배포 루트에서 `200 text/plain` 으로 제공하고, 주요 AI 봇을 막고 있지 않다
- [ ] `/llms.txt` 를 `200 text/plain; charset=utf-8` 로 제공하고 첫 줄이 `# 제목` H1 이다
- [ ] `/.well-known/nonexistent-check.txt` 와 `/nonexistent-sitemap-check.xml` 가 진짜 `404` 를 반환한다
- [ ] `/sitemap.xml`(권장)과 `/.well-known/security.txt`(권장)를 제공한다
- [ ] Cloudflare 를 쓴다면 대시보드에서 AI Crawl Control·Managed `robots.txt`·Bot Fight Mode·Browser Integrity Check 를 확인했다
- [ ] `python3 ai/playbooks/web-deploy-convention/scripts/check_deploy_convention.py --base-url https://<실제 도메인>` 가 종료 코드 `0` 이고 의도한 경고만 남는다
- [ ] `python3 ai/playbooks/web-deploy-convention/scripts/test_check_deploy_convention.py -v` 가 모두 통과한다(32개)
- [ ] `bash ai/tests/run.sh`, `bash ai/scripts/check-allowed-paths.sh origin/main`, `bash ai/scripts/check-agent-header.sh` 가 저장소 공통 검사를 통과한다

## 모듈

| # | 문서 | 내용 |
| --- | --- | --- |
| 1 | [01-agent-discovery-files.md](01-agent-discovery-files.md) | `robots.txt`, `llms.txt`, `sitemap.xml`, `security.txt`, `feed.xml` 의 목적·MIME·예시와 벤더별 MCP 연결 안내 연결법 |
| 2 | [02-spa-fallback-and-edge-checks.md](02-spa-fallback-and-edge-checks.md) | SPA 404 예외 라우팅(Caddy·Nginx·Express), Cloudflare 엣지 확인 체크리스트, 검사기 결과 코드 해설 |

## 공식 문서 근거

- llms.txt 제안(현재 v2.1): <https://llmstxt.org/> · 변경 이력: <https://llmstxt.org/changes.html>
- RFC 9309 Robots Exclusion Protocol: <https://www.rfc-editor.org/info/rfc9309/>
- Sitemaps XML 형식: <https://www.sitemaps.org/protocol.html>
- RFC 9116 security.txt: <https://www.rfc-editor.org/rfc/rfc9116.pdf> · <https://securitytxt.org/>
- Cloudflare robots.txt setting(관리형 robots.txt·Bot Preference Sync): <https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/>
- Cloudflare AI Crawler and Agent access policies: <https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots/>
- Cloudflare AI Crawl Control Directives: <https://developers.cloudflare.com/ai-crawl-control/features/track-robots-txt/>
- Cloudflare Browser Integrity Check: <https://developers.cloudflare.com/waf/tools/browser-integrity-check/>
- Cloudflare Error 1010: <https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/>
- Cloudflare Bot Fight Mode: <https://developers.cloudflare.com/bots/get-started/bot-fight-mode/>
