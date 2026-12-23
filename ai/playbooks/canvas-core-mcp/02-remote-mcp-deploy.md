# 02. 원격 MCP 배포 — 3계층 구조·보안 경계·OOM 방지

[← 이전: 01-core-extraction.md](01-core-extraction.md) · [진입점 README](README.md) · [다음: 03-citation-mcp-reflux.md →](03-citation-mcp-reflux.md)

**목표:** 핵심 코어 5개를 `core`·`render`·`transport` 3계층으로 나눠 원격 Streamable HTTP MCP(`/canvas/mcp`)로 띄우고, Caddy Bearer 경계 뒤에서 소형 VM(4GB swap)에 안전하게 올리는 방법을 정리한다. 이 문서의 스니펫에는 **변수명만** 있고 실제 토큰·키·호스트 값은 없다.

## 3계층 구조

```mermaid
flowchart TB
    subgraph T["src/transport — 원격 Streamable HTTP MCP"]
        H["GET /health<br/>200 {status, service, maxConcurrency}"]
        M["POST /mcp<br/>Bearer CANVAS_MCP_TOKEN (timingSafeEqual)<br/>Origin 검사: CANVAS_ALLOWED_ORIGINS"]
    end
    subgraph R["src/render — Playwright Chromium"]
        S["동시성 세마포어<br/>CANVAS_MAX_CONCURRENCY (기본 1)"]
        P["preview: inline PNG 자가검수"]
        Q["quality.json<br/>300ppi · 서체 대체"]
        O["PDF · PNG · HTML · ZIP · 복원 JSON"]
    end
    subgraph C["src/core — 브라우저 의존 0%"]
        D["도메인 스키마 · 투영<br/>model · composition · geometry"]
        E["원자적 편집 · 버전 저장<br/>baseRevision · 배치 패치 롤백 · SQLite"]
        V["프리셋<br/>editorial · swiss · display"]
    end
    M --> D
    M --> E
    D --> P
    E --> P
    P --> S
    S --> Q
    Q --> O
    O --> M
```

| 계층 | 경로 | 지켜야 할 경계 |
| --- | --- | --- |
| 도메인·저장 | `src/core/` | 브라우저 의존 **0%**. DOM·Playwright·`fs`의 렌더 경로를 import하지 않는다. 순수 함수와 저장소만 둔다 |
| 렌더 | `src/render/` | Playwright Chromium을 직접 다루는 **유일한 계층**. 모든 렌더 호출은 동시성 세마포어를 통과한다. 렌더 타임아웃(원본 120초)과 `RENDER_LIMIT` 예산을 먼저 검사한다 |
| 전송 | `src/transport/` | HTTP·인증·Origin·MCP 도구 등록만 담당한다. 도구는 `core`/`render` 함수를 호출하고 응답 모양을 맞춘다 |
| 프리셋 | `src/presets/` | `editorial`·`swiss`·`display` 기본값. `core`가 참조하므로 브라우저 의존이 없어야 한다 |

### MCP 도구 5개

| 도구 | 입력(핵심) | 출력(핵심) |
| --- | --- | --- |
| `canvas_catalog` | 선택 `query`, `limit` | 프로젝트 목록·프리셋 목록·버전 요약 |
| `canvas_read` | `projectId`, 선택 `revision` | 프로젝트 요약·페이지/레이어 구조·현재 `revision`(다음 `baseRevision`으로 사용) |
| `canvas_apply` | `projectId?`, `baseRevision?`, `requestId?`, `operations[]`, `preview?`(기본 true) | 새 `revision`·`changed[]`·진단·(preview면) inline PNG 미리보기. `preview: false`는 이미지 없이 빠르게 커밋만 한다 |
| `canvas_validate` | `projectId`, 선택 `revision`, `paper?`, `submit?` | `quality.json` 요약(서체 대체·`sourcePpi`/`pdfPpi`·300ppi 경고·진단) |
| `canvas_export` | `projectId`, `formats[]`, `paper?`, 선택 `revision`(검수한 판을 출력할 때는 명시), `pageId`/`pageIds`, `inline?` | 출력에 실제 사용한 `revision`, 출력 파일 목록과 `manifest.json`(같은 `revision`을 기록) 경로·다운로드 참조 |

- `canvas_apply`는 한 번의 호출 안에서 `operations[]`를 원자적으로 적용한다. 하나라도 실패하면 아무 버전도 저장하지 않고 오류를 돌려준다.
- `baseRevision`이 다르면 `REVISION_CONFLICT`와 현재 `head`를 돌려준다. 호출자는 `canvas_read`로 다시 읽고 재시도한다.
- 같은 `requestId`로 같은 호출을 재전송하면 저장된 결과를 그대로 돌려준다(재시도 안전).

### HTTP 표면

| 메서드·경로 | 인증 | 응답 |
| --- | --- | --- |
| `GET /health` | 없음 | `200` `{"status":"ok","service":"canvas-core-mcp","maxConcurrency":<N>}` — 상태 값만 노출 |
| `POST /mcp` | `Authorization: Bearer <CANVAS_MCP_TOKEN>` | Streamable HTTP MCP(JSON 응답). 무인증·오류 토큰은 `401`, Origin 거부는 `403` |
| 그 외 | — | `404` |

- 토큰 비교는 `crypto.timingSafeEqual`로 한다. `CANVAS_MCP_TOKEN`이 비어 있으면 **모든 `/mcp` 요청을 거부**한다. 개발 우회가 필요하면 별도 명시 플래그(예: `CANVAS_ALLOW_INSECURE_DEV=1`)로만 열고, 기본값은 꺼 둔다.
- `401`에 `WWW-Authenticate` 헤더를 보내지 않는다. 정적 Bearer만 받고 OAuth 2.1 디스커버리를 구현하지 않기 때문에, 하네스가 OAuth 자동 감지를 시도하지 않게 한다.
- Origin 검사: `CANVAS_ALLOWED_ORIGINS`가 쉼표로 구분한 목록에 있을 때만 통과한다. **비어 있으면 Origin 헤더가 없는 서버 간 호출만 허용**하고, Origin이 있는 요청은 거부한다. Quick Tunnel처럼 공개 호스트명이 바뀌는 환경을 고려해 `localhost` 하드코딩이나 Host 헤더 고정은 두지 않는다.
- 요청 본문 크기 상한을 둔다(원본 저장소의 프로젝트 48MiB 상한과 별개로 HTTP 본문 상한 예: 4MiB). 초과는 `413`.

## 컨테이너 이미지 (`Dockerfile` 스니펫)

Playwright 공식 이미지에는 Chromium과 OS 의존성이 들어 있다. 버전은 패키지의 Playwright 버전과 맞춘다(원본 실측은 Playwright 1.61.1·Chromium 149).

```dockerfile
# canvas-core-mcp - 원격 Streamable HTTP MCP (Playwright Chromium 포함)
FROM mcr.microsoft.com/playwright:v1.61.1-noble

WORKDIR /app
ENV NODE_ENV=production \
    PORT=8095 \
    CANVAS_HOME=/data \
    CANVAS_MAX_CONCURRENCY=1

COPY package.json package-lock.json ./
RUN npm ci --omit=dev && npm cache clean --force

COPY src ./src

# 비루트 사용자. /data 볼륨의 소유자도 이 사용자와 맞춘다.
RUN mkdir -p /data && chown -R pwuser:pwuser /data
USER pwuser

EXPOSE 8095
CMD ["node", "src/transport/server.ts"]
```

- 컨테이너 안에는 `8095`만 열고 **호스트 포트는 공개하지 않는다**. 공개 진입점은 Caddy 하나다.
- `CANVAS_HOME=/data`는 익명 볼륨이 아니라 이름 있는 볼륨(`canvas_data`)에 붙인다. 컨테이너를 다시 만들어도 프로젝트·버전이 남는다.
- 이미지 안에 실제 토큰·키·`.env`를 넣지 않는다. `COPY . .` 대신 필요한 디렉터리만 복사한다.

## Docker Compose 스니펫 (기존 `mcp-web-stack`에 합류할 때)

아래 조각을 기존 `docker-compose.yml`의 `services:` 아래, 같은 `mcp_net`에 추가한다.

```yaml
  canvas-core-mcp:
    build:
      context: ./canvas-core-mcp
    image: mcp-web-stack/canvas-core-mcp:local
    restart: unless-stopped
    environment:
      PORT: "8095"
      CANVAS_HOME: /data
      CANVAS_MAX_CONCURRENCY: "1"
      CANVAS_MCP_TOKEN: ${CANVAS_MCP_TOKEN:?set CANVAS_MCP_TOKEN in .env}
      CANVAS_ALLOWED_ORIGINS: ${CANVAS_ALLOWED_ORIGINS:-}
    volumes:
      - canvas_data:/data
    # Chromium의 공유 메모리 부족(OOM) 방지
    shm_size: "1gb"
    deploy:
      resources:
        limits:
          # 소형 VM(4GB swap) 기준 1.5g–2g 사이에서 조정한다.
          memory: 2g
    networks:
      - mcp_net
    logging: *default-logging  # 기존 docker-compose.yml 최상단에 x-logging: &default-logging 정의가 있어야 한다
    healthcheck:
      test: ["CMD", "node", "-e", "fetch('http://127.0.0.1:8095/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 30s

volumes:
  canvas_data:
```

- `CANVAS_MCP_TOKEN`은 VM의 `.env`(chmod 600, gitignore)에 둔다. 스택의 `MCP_BEARER_TOKEN`과 같은 값을 쓰도록 `CANVAS_MCP_TOKEN=${MCP_BEARER_TOKEN}`로 연결할 수 있다.
- `mem_limit` 스타일을 쓰는 compose 하위 버전이면 `deploy.resources.limits.memory` 대신 `mem_limit: 2g`을 쓴다.
- `canvas_data` 볼륨은 `docker compose down`으로 지우지 않는다(`down -v` 금지).
- 기존 스택의 `caddy` 서비스 `depends_on:`에 `canvas-core-mcp: { condition: service_healthy }`를 추가하면 준비 전 프록시 오류를 줄인다.

## Caddyfile 스니펫 (기존 `Caddyfile`에 추가)

`mcp-web-stack`의 Caddy는 `mcp_net`의 `:8080`에서 단일 공개 진입점 역할을 한다. `/cite/*`와 같은 패턴으로 `/canvas/*`를 추가한다.

```caddy
	# canvas-core-mcp health: 무인증 상태 JSON (기존 /health·/cite/health와 같은 정책)
	@canvas_health path /canvas/health
	handle @canvas_health {
		rewrite * /health
		reverse_proxy canvas-core-mcp:8095
	}

	# canvas-core-mcp MCP 엔드포인트: 기존 Bearer 경계를 재사용하고 /canvas 접두사를 벗긴다.
	# /canvas/mcp -> canvas-core-mcp:8095/mcp
	handle_path /canvas/* {
		@unauthorized not header Authorization "Bearer {$MCP_BEARER_TOKEN}"
		respond @unauthorized "401 Unauthorized" 401
		reverse_proxy canvas-core-mcp:8095
	}
```

- Caddy가 1차 인증 경계이고, 앱의 `CANVAS_MCP_TOKEN` 검증이 2차 경계다(방어 심층). 두 값이 같아야 통과한다.
- `rewrite`는 `/canvas/health`를 앱의 `/health`로 바꾼다. 앱이 `/canvas/health`를 직접 처리하게 했다면 이 줄을 지운다.
- `/canvas/health`는 무인증이므로 **상태·`maxConcurrency` 외에 프로젝트 정보를 내보내지 않는다**.
- 기존 `/health`·`/mcp`·`/cite/*`·`/crawl4ai/*` 라우팅은 바꾸지 않는다.

## 보안·공개 경계

| 경계 | 통제 | 비고 |
| --- | --- | --- |
| 네트워크 | 호스트 포트 미공개, `mcp_net` 내부 통신, 외부는 `cloudflared` → `caddy:8080` 하나 | 컨테이너는 `mcp_net` 밖으로 노출하지 않는다 |
| 인증 | Caddy Bearer(`MCP_BEARER_TOKEN`) + 앱 Bearer(`CANVAS_MCP_TOKEN`, `timingSafeEqual`) | 토큰 미설정 시 거부. 401에 `WWW-Authenticate` 없음 |
| Origin | `CANVAS_ALLOWED_ORIGINS` 허용 목록. 비어 있으면 비브라우저 호출만 | `localhost`·Host 고정 없음. 고정 도메인 Named Tunnel로 옮기면 Host 제한을 다시 검토 |
| 실행 격리 | `canvas_apply`가 만드는 HTML 자산은 `scripts:false`로 고정, 템플릿·이미지는 `data:` URL·프로젝트 파일만 | 외부 스크립트·`file://` 경로·임의 서버 파일 읽기를 허용하지 않는다. `sources[].url`은 https만 |
| 출력 | 서버 `CANVAS_HOME/output`에만 쓰고 파일 목록·해시를 `manifest.json`에 기록 | 다운로드는 도구 응답의 파일 참조로 한정한다 |
| 비밀값 | GitHub Actions Secrets/Variables · GCP Secret Manager · 로컬 vault · VM `.env`(chmod 600) | 저장소·이미지·로그·문서에 값 0건. 토큰은 명령줄 인자로 넘기지 않는다 |
| 공개 문서 | 이 플레이북과 `ooMia/canvas-core-mcp` 공개 문서에는 변수명만 | Quick Tunnel 임시 호스트명·외부 IP·토큰·키·개인 홈 절대경로 기재 금지 |

## OOM 방지 운영 체크리스트 (소형 VM·4GB swap)

| # | 항목 | 확인 방법 | 기대 |
| --- | --- | --- | --- |
| 1 | 4GB swap + `vm.swappiness` 10–20 | `free -h`, `swapon --show` | Swap 4.0GiB, swappiness 20 이하. 절차는 [mcp-web-stack 01-swap](../mcp-web-stack/01-swap.md) |
| 2 | 렌더 동시성 1 | `MCP_BASE_URL="<스택 공개 HTTPS 기준 주소>"` 후 `curl -sS "$MCP_BASE_URL/canvas/health"` (무인증, 상태만) | `"maxConcurrency":1`. 환경변수가 컨테이너에 들어갔는지 확인 |
| 3 | 컨테이너 메모리 상한 | `docker inspect --format '{{.HostConfig.Memory}}' <container>` | 1.5g–2g 사이. VM RAM이 1.9GiB면 1.5g부터 시도 |
| 4 | `/dev/shm` 크기 | `docker inspect --format '{{.HostConfig.ShmSize}}' <container>` | `1gb`(1073741824). Chromium 탭 충돌·OOM 방지 |
| 5 | 컨테이너 상태 | `docker compose ps`, `docker stats --no-stream` | `canvas-core-mcp` healthy, RSS가 상한 아래 |
| 6 | OOM 킬 여부 | `docker inspect --format '{{.State.OOMKilled}}' <container>`, `dmesg \| tail` | `false`. `true`면 동시 호출·페이지 크기·swap부터 확인 |
| 7 | 렌더 예산 초과 거부 | 큰 문서로 `canvas_apply`/`canvas_export` 호출 | 128M 픽셀·8192px·인스턴스 500개 초과 시 `RENDER_LIMIT`으로 즉시 실패(Chromium 할당 전) |
| 8 | 타임아웃 | 렌더 로그 | 호출당 120초 타임아웃. 세마포어 대기열이 길면 호출자에서 순차 실행 |
| 9 | 출력 디스크 정리 | `df -h /`, `du -sh <CANVAS_HOME>/output` | 오래된 `output/*`·`.partial-*` 정리. 볼륨은 작게 지정하지 않는다 |
| 10 | 중복 실행 금지 | `docker compose ps` | 소형 VM에서는 `canvas-core-mcp`를 1개만 띄운다. 미리보기와 내보내기를 병렬로 호출하지 않는다 |

## 배포 후 검증 체크리스트

| # | 요청 | 인증 | 기대 |
| --- | --- | --- | --- |
| 1 | `GET /canvas/health` | 없음 | `200`, `{"status":"ok","service":"canvas-core-mcp","maxConcurrency":1}` |
| 2 | `POST /canvas/mcp` (`initialize`) | 없음 | `401` (본문 `401 Unauthorized`, `WWW-Authenticate` 없음) |
| 3 | `POST /canvas/mcp` (`initialize`) | 잘못된 Bearer | `401` |
| 4 | `POST /canvas/mcp` (`initialize`) | 정상 Bearer | `200`, 서버 정보 반환 |
| 5 | `POST /canvas/mcp` (`tools/list`) | 정상 Bearer | `200`, 도구 5개(`canvas_catalog`, `canvas_read`, `canvas_apply`, `canvas_validate`, `canvas_export`) |
| 6 | `canvas_apply` (`preview: true`) | 정상 Bearer | `200`, `revision` 증가, inline PNG 반환 |
| 7 | `canvas_read` | 정상 Bearer | `200`, 현재 `revision` 일치 |
| 8 | `canvas_validate`·`canvas_export` | 정상 Bearer | `200`, `quality.json` 요약과 `manifest.json` 파일 목록 |
| 9 | `POST /canvas/mcp` with `Origin` 허용 목록 밖 | 정상 Bearer | `403` |
| 10 | 기존 `/health`·`/mcp`·`/cite/health`·`/crawl4ai/md` 회귀 | 각 정책대로 | 기존 응답 유지(200/401) |

- Streamable HTTP 호출의 공통 헤더는 `Accept: application/json, text/event-stream`과 `Content-Type: application/json`이다. JSON 응답 모드(SSE 미사용)를 쓰면 Quick Tunnel 제약과 호환된다.
- 토큰은 환경변수로만 넘기고 결과 보고에는 상태 코드·건수·`maxConcurrency`처럼 비밀이 아닌 값만 적는다.
