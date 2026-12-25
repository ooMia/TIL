# agent-bus 실측 기준선 (MEASUREMENTS)

> **역할:** [`README.md`](README.md)의 계약·절차 본문에서 분리한, **날짜와 측정 조건이 박힌 실측 기준선**이다. 계약(§1~§7, §10.1 ADR)은 README가 정본이고, 수치를 다시 재면 이 파일만 고친다.
> **기준선 날짜:** Caddy TLS 경로는 전환 전 1차 실배포 실측(날짜 미기록), Cloudflare Named Tunnel 경로는 **2026-12-24**.

## Caddy TLS 경로 (one-gateway 1대 실배포)

one-gateway 1대 Caddy TLS 경로 실배포 실측 기준선:

| 항목 | 실측 |
| --- | --- |
| `agent-bus` 메모리 | `19.86 MiB` (`mem_limit: 128m`) |
| Caddy 메모리 | `21.24 MiB` |
| 합계 | `41.10 MiB` |
| SSE 전달 지연(중앙값) | `180 ms` |
| SSE 30초 유휴 | 연결 유지 (`: ping` heartbeat) |

## Cloudflare Named Tunnel 경로 (2026-12-24)

Cloudflare Named Tunnel 경로로 전환한 뒤의 실측(2026-12-24):

| 항목 | 실측 |
| --- | --- |
| `agent-bus` 메모리 | `15.2 MiB` (`mem_limit: 128m`) |
| `cloudflared` 메모리 | `29.47 MiB` (`mem_limit: 64m`) |
| SSE 전달 지연(3회) | `417 · 430 · 505 ms` |
| SSE 145초 유휴 | 연결 유지, 이후 이벤트를 `352 ms`에 수신 |
| heartbeat 간격 | `25.0초` |
| DNS 전환 중 `/healthz` | 226회 확인, 실패 0회 |

- 두 표의 지연은 같은 조건에서 쟀는지 확인하지 않았으므로 경로 차이로 단정하지 않습니다.
- `cloudflared`가 이 서비스와 다른 스택을 함께 연결하면 메모리도 함께 쓴 값입니다.

## 관련

- 배포 방법과 `DEPLOYED_COMMIT` 라벨: [`README.md` §10.3](README.md#103-실배포-기준선과-deployed_commit)
- 경로 선택 근거(ADR): [`README.md` §10.1](README.md#101-adr-a안고정-ip--caddy-vs-b안임시-ipv4--cloudflare-named-tunnel)
