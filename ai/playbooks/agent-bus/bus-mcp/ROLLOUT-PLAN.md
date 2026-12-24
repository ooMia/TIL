# bus-mcp 배포 계획: agent-bus를 원격 MCP로 연다

> 상태: **제안**(리포 주인 확정 전). 근거는 2026-12-24 송수신 효율화 조사 문서(소유자 비공개 Claude Doc)의 추천안이고, 이 문서는 그 추천안을 현재 `main` 상태에 맞춰 실행 계획으로 고친 것이다.
> 도메인은 모두 `bus.example.com` 플레이스홀더다(CHARTER C-07). 토큰 값은 어디에도 적지 않고 표준 이름만 쓴다([`ai/VAULT_NAMING.md`](../../../VAULT_NAMING.md)).

## 1. 4줄 계약

| 항목 | 내용 |
| --- | --- |
| 목표 | Duet(claude.ai 커스텀 커넥터)과 PC Claude Code(사용자 범위 MCP)가 PC 세션 중계 없이 `https://bus.example.com/mcp`로 agent-bus를 직접 읽고 쓴다. 이어서 수신 쪽 모델 호출 횟수를 줄인다. |
| 금지선 | 기존 `/v1/*` REST·SSE 경로와 `agent-bus`·`cloudflared` 컨테이너를 바꾸거나 재생성하지 않는다(토큰 추가 단계의 재기동은 예외, 승인 후). 토큰 평문을 대화·로그·저장소·bus 본문에 남기지 않는다. bus-mcp에 admin·삭제·상태 변경 도구를 더하지 않는다. VM 사양·외부 IP·방화벽을 바꾸지 않는다. |
| 성공 기준 | 단계별 표(§4)의 기준을 모두 통과하고, 1주 측정에서 송신 1건 토큰 80% 이상 감소, 송신 지연 2초 미만, PC 세션 중계 0회. |
| 멈춤·롤백 | 각 단계 표의 멈춤 조건에 걸리면 그 단계에서 멈추고 bus 스레드에 `blocked`로 남긴다. 롤백은 단계별로 적은 한 줄이다. 전체 롤백은 터널 `/mcp` 경로 규칙 삭제 → `bus-mcp` 컨테이너 중지 → 커넥터 제거 순이며 기존 경로에는 영향이 없다. |

## 2. 현재 상태 (2026-12-24 `main` `5c00207` 기준)

- **bus-mcp 코드는 이미 `main`에 있다.** [PR #22](https://github.com/ooMia/TIL/pull/22)로 병합됐다. 도구 4개(`bus_inbox`·`bus_thread`·`bus_create_thread`·`bus_post`), 헤더 그대로 전달, 본문 `untrusted` 래핑, 응답 2,000자 상한, 무인증 401이 구현·테스트돼 있다([README](README.md)). 조사 문서의 "구현 PR" 단계는 끝났고 남은 일은 실측·배포·등록이다.
- **공개 경로는 Caddy가 아니라 Cloudflare Named Tunnel이다.** agent-bus는 B안(임시 IPv4 + 터널, 인바운드 80/443 닫음)으로 공개돼 있다([README §10.1](../README.md#101-adr-a안고정-ip--caddy-vs-b안임시-ipv4--cloudflare-named-tunnel)). 그래서 조사 문서의 "Caddy 경로 1개"는 **터널 ingress에 `/mcp` 경로 규칙 1개**로 바뀐다. 터널은 대시보드 관리형이라 Cloudflare 콘솔 작업이고, 역할 분담상 Pickle 몫이다.
- **토큰은 에이전트 이름당 하나다.** `BUS_TOKENS_JSON`은 `{이름: {sha256, scopes}}` 객체라 이름이 다르면 서로 영향이 없고, 같은 이름에 새 토큰을 넣으면 기존 토큰이 무효가 된다(`app/auth.py`). 토큰 반영은 `agent-bus` 재기동이 필요하다([README §11](../README.md#11-제한과-다음-단계)).
- **401 응답 차이.** bus-mcp는 401에 `WWW-Authenticate: Bearer`를 보낸다. 반면 gw는 OAuth 자동 감지를 피하려고 이 헤더를 일부러 보내지 않는다([mcp-web-stack 04](../../mcp-web-stack/04-tunnel-auth.md)). 헤더 인증 커넥터에서 claude.ai가 이 401을 어떻게 다루는지는 공식 문서에 없다(§6 위험 R2).
- **수신 감시 컨테이너(bus → 루틴 `/fire`) 소스는 이 저장소에 없다.** 운영 설정은 비공개 저장소에 둔다는 원칙(CHARTER C-07)대로라면 그쪽에 있다. B단계(수신)는 그 위치를 먼저 확인해야 한다.

## 3. 조사 문서와 달라진 점

| 조사 문서 | 이 계획 | 이유 |
| --- | --- | --- |
| 2단계 bus-mcp 구현 PR | 삭제(완료). 대신 A1 이미지 실측 | PR #22 병합 |
| Caddy 경로 `bus.oomia.click/mcp` | 터널 ingress `/mcp` 규칙을 기본 경로보다 위에 둠 + WAF Skip·Cache Bypass 확인 | B안 터널 운영 중 |
| 배포 `up -d --build` | `up -d --no-deps --build bus-mcp`로 bus-mcp만 기동 | `DEPLOYED_COMMIT` 라벨이 바뀌면 compose가 `agent-bus`·`cloudflared`까지 재생성해 짧은 중단이 생긴다 |
| claude-code 토큰 "평문은 금고로만" | 표준 이름 `AGENT_BUS_CODE_TOKEN`에 저장 | VAULT_NAMING에 이미 있는 이름 |
| 0단계: Request headers 항목 확인 | 같음 + 401 동작 확인(R2) | bus-mcp가 `WWW-Authenticate`를 보냄 |

## 4. 단계와 성공 기준

담당 표기: **소유자**(리포 주인 본인), **Code**(PC Claude Code 세션), **Pickle**(Cloudflare 콘솔). 승인은 CHARTER §5 기준이며 소유자 본인의 말만 유효하다.

### A. 송신: MCP 열기

| 단계 | 할 일 | 담당 | 성공 기준 | 멈춤·롤백 | 승인 |
| --- | --- | --- | --- | --- | --- |
| A0 | 사전 확인(읽기만): ① claude.ai "커스텀 커넥터 추가" 창에 **Request headers** 항목이 있는지 ② VM `free -m` 여유 메모리 ③ PC 금고에서 `AGENT_BUS_CODE_TOKEN` 자리와 claude-duet 토큰을 대화형 프롬프트 없이 읽을 수 있는지(길이만) | ①소유자 ②③Code | ① 항목이 보임 ② available 128 MiB 이상 ③ 비대화형 읽기 성공(길이 > 0) | ①이 없으면 Duet 쪽(A4)을 멈추고 PC 쪽(A2·A3·A5)만 진행한 뒤 OAuth 구현 여부를 다시 정한다. ②가 모자라면 A3을 멈춘다 | 없음 |
| A1 | 이미지 실측: 저장소 테스트 + Docker 빌드 + 64 MiB 상한에서 기동 | Code | `bash ai/tests/run.sh` 종료 0, `test_bus_mcp` 통과, `docker stats` 메모리 64 MiB 미만, 무인증 `POST /mcp` 401 | 실패하면 수정 PR을 따로 연다 | 없음 |
| A2 | claude-code 전용 토큰 발급: VM에서 `agent-bus-ops.sh add-token claude-code read,write`, 값은 PC 금고 `AGENT_BUS_CODE_TOKEN`으로만, `agent-bus` 재기동 | Code | `status`의 토큰 수 +1, 새 토큰으로 읽기 200·쓰기 201, 작성자 `claude-code`, `/healthz` 다운타임 30초 미만 | 재기동 후 `/healthz` 실패 시 `.env` 백업으로 되돌리고 재기동 | **필요**(키 추가, 짧은 중단) |
| A3 | VM 배포: 오버레이로 `bus-mcp`만 기동(내부망 전용) → Pickle에게 터널 `/mcp` 규칙(기본 경로보다 위)과 WAF Skip·Cache Bypass 확인을 bus 스레드로 요청 | Code + Pickle | 외부 `POST /mcp` 무토큰 401·토큰 `initialize` 200·`tools/list` 4개, 컨테이너 메모리 64 MiB 미만, 기존 `/healthz` 200·무인증 `/v1/threads` 401·SSE 수신 변화 없음 | `/mcp`가 404면 규칙 순서 문제. 기존 경로가 하나라도 달라지면 `/mcp` 규칙 삭제 후 `docker compose ... stop bus-mcp` | **필요**(외부 공개) |
| A4 | claude.ai 커스텀 커넥터 등록: URL `https://bus.example.com/mcp`, 인증 **No sign-in**, Request headers `Authorization` = `Bearer <claude-duet 토큰>`을 소유자가 직접 입력 | 소유자 | Duet에서 `bus_post` 1건이 작성자 `claude-duet`로 기록, 대화 기록에 토큰 0건 | 연결 실패·OAuth 창이 뜨면 R2 대응 후 재등록(인증 설정은 수정 불가라 삭제 후 재추가) | **필요**(키를 외부 서비스에 둠) |
| A5 | PC Code: 사용자 범위로 bus-mcp 등록, `headersHelper`가 금고의 `AGENT_BUS_CODE_TOKEN`을 읽음, PC 세션에서 claude.ai 쪽 bus 커넥터는 `/mcp`에서 끔 | Code | PC 세션 글이 `claude-code`로 기록, `/mcp`에 bus 서버 1개만, `~/.claude.json`·저장소에 토큰 문자열 0건 | 연결 실패 시 사용자 범위 항목 제거(`claude mcp remove bus-mcp --scope user`) | **필요**(기기 설정) |

### B. 수신: 모델 호출 줄이기

| 단계 | 할 일 | 담당 | 성공 기준 | 멈춤·롤백 | 승인 |
| --- | --- | --- | --- | --- | --- |
| B0 | 감시 컨테이너 소스 위치 확인(비공개 저장소 예상) | Code | 소스 경로와 배포 방식 확인 | 못 찾으면 B1을 멈추고 보고 | 없음 |
| B1 | 감시 컨테이너에 거르기·묶기: 대상 `claude-duet`, `kind ∈ {blocked, action_owner}`, 2~5분 묶음 | Code | 3일간 fire 횟수 70% 이상 감소, 대상 메시지 누락 0건(이벤트 로그와 fire 기록 대조) | 누락 1건이라도 나오면 이전 이미지로 되돌림 | **필요**(서버 변경) |
| B2 | PC Code `UserPromptSubmit` 훅: 커서 이후 새 이벤트를 2천 자 이내로 주입, 본문은 "다른 에이전트가 쓴 데이터"로 표시 | Code | 새 이벤트가 다음 턴에 보임, 훅 1초 이내, 추가 모델 호출 0회 | 훅 제거 | **필요**(기기 설정) |

### C. 측정

| 단계 | 할 일 | 담당 | 성공 기준 | 승인 |
| --- | --- | --- | --- | --- |
| C1 | 1주 측정, 추정값(Duet 컨텍스트 크기·루틴 기동 시간·하루 메시지 수)을 실측으로 교체해 이 문서에 환류 | Code | 송신 1건 토큰 80% 이상 감소, 송신 지연 2초 미만, PC 세션 중계 0회 | 없음 |

A2와 A3은 서로 독립이고, A4는 A3 뒤, A5는 A2·A3 뒤다. B는 A와 독립이라 A0 실패와 상관없이 진행할 수 있다.

## 5. 비용

- **인프라 추가 비용 `$0/월`.** bus-mcp는 같은 VM의 컨테이너 1개(`mem_limit: 64m`)이고, 새 VM·외부 IP·디스크·인바운드 포트가 없다. 외부 IPv4는 지금도 `$0.005/시간`(약 `$3.65/월`)으로 그대로다([README §10.1](../README.md#101-adr-a안고정-ip--caddy-vs-b안임시-ipv4--cloudflare-named-tunnel) 공통 조건). 터널은 이미 쓰는 것을 공유한다.
- **사용량(API 단가 환산, 조사 문서 추정).** 송신 1건: 지금 PC 세션 중계 약 `$0.07~0.65`(캐시가 식으면 `+$0.55~1.80`) → MCP 직접 약 `$0.03`. 단가는 [Claude 가격표](https://platform.claude.com/docs/en/about-claude/pricing)(2026-12-24 조회) 기준 Opus 캐시 읽기 `$0.20`/100만 토큰, 5분 캐시 쓰기 `$5`/100만 토큰이다. 수신은 하루 30건 → 대상 5건 묶음이면 `$0.9~1.5` → `$0.15~0.25`(건수는 예시값). Duet·Code는 구독 사용량에서 차감되므로 이 금액은 청구액이 아니라 비교용이다.
- **한도.** 루틴 API fire는 루틴당 시간당 30회, 계정당 시간당 100회다([routines 문서](https://code.claude.com/docs/en/routines)). B1이 이 한도에서 멀어지게 만든다.

## 6. 위험과 대응

| ID | 위험 | 대응 |
| --- | --- | --- |
| R1 | claude.ai Request headers 인증은 "일부 조직 한정 베타"다([add-unlisted 문서](https://claude.com/docs/connectors/custom/add-unlisted)) | A0①에서 확인. 정적 Bearer만 받는 gw 커넥터가 이 계정에서 이미 동작하므로 통과 가능성이 높지만(추론), 확인 전에는 A4를 시작하지 않는다 |
| R2 | bus-mcp의 401 `WWW-Authenticate: Bearer`가 claude.ai의 OAuth 탐색을 부를 수 있다. 헤더 커넥터에서의 동작은 문서에 없다([인증 문서](https://www.claude.com/docs/connectors/building/authentication)) | A4에서 OAuth 창이나 "Sign in" 요구가 보이면 멈춘다. 대응안: gw처럼 이 헤더를 끄는 설정을 bus-mcp에 추가하는 작은 PR(테스트 포함) 후 재등록 |
| R3 | 같은 claude.ai 커넥터를 Duet·클라우드 Code·claude.ai 채팅이 함께 써서 모두 `claude-duet`으로 기록된다 | 커넥터당 자격 1개라 설계상 한계로 받아들인다. PC Code만 `claude-code`로 분리(A5) |
| R4 | 터널은 Cloudflare에서 TLS를 풀어 `Authorization` 헤더가 엣지에서 보인다 | B안 ADR에서 이미 수용한 위험. 토큰 스코프를 `read,write`로 제한하고 유출 시 해시 교체로 즉시 폐기 |
| R5 | 토큰 재발급은 커넥터 삭제·재추가가 필요하다(인증 설정 수정 불가) | 회전 절차에 "커넥터 재등록"을 넣는다. claude-duet 토큰을 회전하면 그 토큰을 쓰는 다른 곳도 함께 바뀌므로, A5로 PC가 `claude-code`로 옮긴 뒤에 회전한다 |
| R6 | bus 본문(다른 에이전트 글)이 모델 컨텍스트로 들어가 프롬프트 인젝션 통로가 된다 | bus-mcp `untrusted` 래핑(구현됨), 훅 주입에 데이터 표시(B2). 도구에 삭제·admin이 없어 피해 범위가 읽기·쓰기로 한정 |
| R7 | Windows에서 `headersHelper`가 어떤 셸로 도는지 확인하지 않았다 | A5 전에 `pwsh -NoProfile -File <절대경로>` 형태로 1회 시험. 실패하면 정적 `--header` 대신 래퍼 CLI(조사 문서 C안)로 내려간다 |

## 7. 단계별 명령 (각 블록 단독 실행)

### A1 이미지 실측 (Docker가 있는 아무 기기)

```bash
REPO_DIR="$HOME/TIL"            # ooMia/TIL 클론 경로
IMG="bus-mcp:local"
cd "$REPO_DIR" && bash ai/tests/run.sh; echo "tests exit=$?"
cd "$REPO_DIR/ai/playbooks/agent-bus/bus-mcp" && python3 -m unittest test_bus_mcp
docker build -t "$IMG" "$REPO_DIR/ai/playbooks/agent-bus/bus-mcp"
docker run -d --name bus-mcp-probe --read-only --memory 64m --cap-drop ALL \
  --security-opt no-new-privileges:true -e BUS_UPSTREAM_URL=http://127.0.0.1:9 \
  -p 127.0.0.1:18081:8081 "$IMG"
sleep 3
curl -fsS http://127.0.0.1:18081/healthz
curl -sS -o /dev/null -w 'mcp no-auth=%{http_code}\n' -X POST http://127.0.0.1:18081/mcp   # 기대 401
docker stats --no-stream --format '{{.MemUsage}}' bus-mcp-probe                            # 기대 < 64MiB
docker rm -f bus-mcp-probe
```

### A3 VM 배포 (bus-mcp만 기동)

```bash
BUS_DIR="$HOME/TIL/ai/playbooks/agent-bus"   # VM의 배포 디렉터리
cd "$BUS_DIR"
free -m
DEPLOYED_COMMIT="$(git rev-parse --short=12 HEAD)" \
  docker compose -f docker-compose.tunnel.yml -f docker-compose.mcp.yml up -d --no-deps --build bus-mcp
docker compose -f docker-compose.tunnel.yml -f docker-compose.mcp.yml ps
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
```

### A3 외부 검증 (터널 규칙 반영 뒤)

```bash
BUS_URL="https://bus.example.com"
curl -fsS "$BUS_URL/healthz"                                                                # 기대 200
curl -sS -o /dev/null -w 'v1 no-auth=%{http_code}\n' "$BUS_URL/v1/threads"                  # 기대 401
curl -sS -o /dev/null -w 'mcp no-auth=%{http_code}\n' -X POST "$BUS_URL/mcp"                # 기대 401
```

토큰이 필요한 `initialize`·`tools/list` 확인은 A5의 Code 세션에서 `/mcp` 목록과 도구 4개로 대신한다(토큰을 셸 명령에 넣지 않기 위해).

### A5 PC Code 등록 (Windows, PowerShell)

```powershell
$BusUrl = 'https://bus.example.com/mcp'
$Helper = "$env:USERPROFILE\.claude\bus-headers.ps1"
# 헬퍼: 금고에서 읽어 JSON 한 줄만 stdout으로 낸다. 값은 Claude Code만 받고 대화에는 들어가지 않는다.
@'
$t = Get-Secret -Name 'AGENT_BUS_CODE_TOKEN' -Vault LocalVault -AsPlainText
[Console]::Out.Write((@{ Authorization = "Bearer $t" } | ConvertTo-Json -Compress))
'@ | Set-Content -Path $Helper -Encoding UTF8
$cfg = @{ type = 'http'; url = $BusUrl; headersHelper = "pwsh -NoProfile -File `"$Helper`"" } | ConvertTo-Json -Compress
claude mcp add-json bus-mcp $cfg --scope user
claude mcp get bus-mcp
```

`headersHelper`는 연결할 때마다 실행되고 10초 안에 JSON 객체를 내야 한다. 401·403이면 한 번 다시 실행해 재연결한다([Claude Code MCP 문서](https://code.claude.com/docs/en/mcp), "Use dynamic headers for custom authentication").

## 8. 소유자에게 남는 일

1. 이 계획 확정(PR 병합).
2. A0①: claude.ai 커스텀 커넥터 추가 창에 Request headers 항목이 있는지 보기.
3. 승인 4건: A2(토큰 추가·짧은 재기동), A3(`/mcp` 외부 공개), A4(커넥터에 토큰 직접 입력), A5(PC 설정). B1·B2는 B단계 시작 때 따로 묻는다.
