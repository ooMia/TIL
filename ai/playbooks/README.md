# ai/playbooks — 모듈형 플레이북 진입점

`ai/playbooks/<name>/`은 **replay 가능한 모듈형 플레이북** 모음이다. 각 폴더는 독립적이며, `README.md`가 그 플레이북의 진입점이다.
규칙·원칙은 [`../CHARTER.md`](../CHARTER.md), 판단 기준은 [`../OWNER_PROFILE.md`](../OWNER_PROFILE.md)를 따른다.
플레이북에는 **개인 신상·비밀값·토큰·실제 IP·실제 도메인·개인 경로를 넣지 않는다**(플레이스홀더만).

## 목록

하는 일만 한 줄로 적는다. 시작 방법과 테스트 명령은 각 폴더의 `README.md`에 있다. 플레이북을 더하거나 빼면 이 표를 같은 PR에서 고친다.

| 플레이북 | 내용 |
| --- | --- |
| [`agent-bus`](agent-bus/README.md) | 에이전트 소통 허브(REST+SSE+SQLite WAL, JSON Schema, CLI·대시보드) |
| [`agent-collab-poc`](agent-collab-poc/README.md) | Pickle × Claude Duet 로컬-원격 협업 PoC(Draft PR 왕복 1사이클) |
| [`avatar-vrm-tts`](avatar-vrm-tts/README.md) | 가상 아바타(VRM) 코드 중심 빌드 파이프라인·에셋 라이선스 SBOM·TTS 5모음 립싱크 로드맵 |
| [`canvas-core-mcp`](canvas-core-mcp/README.md) | canvas-core-mcp 추출·원격 MCP 전환 |
| [`docker-windows-config`](docker-windows-config/README.md) | Windows Docker Desktop 설정(`settings-store.json` + `.wslconfig`) 점검·백업·패치·복구 |
| [`fde-experience-sync`](fde-experience-sync/README.md) | FDE 경험 동기화·멱등 게시 |
| [`free-vlm-gui-automation`](free-vlm-gui-automation/README.md) | 무료 VLM GUI 자동화 실측 벤치마크(5모델) — 창 크롭·`0..1000` 정규화·경계/diff 가드·`policy.json` v2 캐시·`core`/`llm_vendor`/`run` 분리 |
| [`gcp-finops`](gcp-finops/README.md) | GCP FinOps 점검(예산·알림, VM 숨은 과금) |
| [`gcp-iap-ssh-windows-nushell`](gcp-iap-ssh-windows-nushell/README.md) | Windows+Nushell 0.118 GCP IAP SSH 2-터미널 접속·함정 5선(경로 이스케이프·호스트 키 충돌·고아 SID ACL·Debian Bookworm Docker) |
| [`gemini-free-router`](gemini-free-router/README.md) | Gemini 무료 티어 라우터(Docker · Cloudflare AI Gateway 하이브리드) |
| [`github-projects`](github-projects/README.md) | Nushell과 gh로 Projects v2 필드 준비·Issue 추가·Draft 갱신·삭제 미리보기 |
| [`local-sandbox-validation`](local-sandbox-validation/README.md) | 샌드박스 밖 환경(Windows Native·DPAPI)의 Information-First 질문·sbx microVM+Tailscale SSH 최소 권한 검증·Tailscale OAuth Auth Key 생명주기(Nushell)·Nushell 0.118 실측 함정 |
| [`mcp-web-stack`](mcp-web-stack/README.md) | mcp-web-stack 배포(검색·크롤링 MCP + Caddy + 터널) |
| [`mcp-web-ui-and-cf-tunnel`](mcp-web-ui-and-cf-tunnel/README.md) | MCP 실사용자 웹 스튜디오·Cloudflare 무료 Named Tunnel |
| [`one-gateway-recovery`](one-gateway-recovery/README.md) | 1-Gateway 복구 중심 플레이북(Terraform + Docker Compose + Caddy) |
| [`openrouter-reviewer`](openrouter-reviewer/README.md) | OpenRouter 무료 라우터 Webhook 리뷰어 |
| [`paired-script-env-alias`](paired-script-env-alias/README.md) | Paired Script(`setup` ↔ `verify`)·크로스 셸 환경변수 Alias(`pwsh`·`bash`·`zsh`) |
| [`rebuild-rehearsal`](rebuild-rehearsal/README.md) | 0→1 재건 리허설(사본 기반 드라이런·체크리스트·결정론 매니페스트) |
| [`security-plane`](security-plane/README.md) | OpenBao + Pocket ID + Caddy 보안 평면 클린 설치·Cloudflare Tunnel·Origin CA TLS 검증·OIDC 연동·`.osec` 일괄 이관·`gcpckms` IAM(Nushell 0.118 실측 명령·함정 7선) · [클라우드 개통·검증(6컨테이너·4도메인 Fail-Closed·Pocket ID `sub` 판독·함정 3선)](security-plane/cloud-bringup.md) · [후속 개통·Day-2 검증(활성 레포 7개 Webhook·`delete_branch_on_merge`·OIDC 실행 상태·함정 2선)](security-plane/day2-verification.md) · [Webhook E2E·토큰 분리(최소 권한 `read` 토큰·댓글→Webhook 종단 지연·소비자 경계 함정 #13~#15)](security-plane/webhook-e2e-and-token-split.md) |
| [`tailscale-userspace-keyless-ssh`](tailscale-userspace-keyless-ssh/README.md) | 비특권 에이전트 샌드박스에서 Tailscale userspace + SOCKS5 · 태그 기반 최소 권한 ACL · 무키(Identity) Tailscale SSH(`paramiko` over SOCKS5) · 함정 3선 |
| [`tts-edge-rollout`](tts-edge-rollout/README.md) | TTS 엣지 배포 3단계 사다리(Named Tunnel → Workers Free → GCP Caddy DNS-only) |
| [`tts-vc-pipeline`](tts-vc-pipeline/README.md) | 내 목소리 TTS 데이터 준비와 평가 |
| [`tts-vc-recorder`](tts-vc-recorder/README.md) | TTS·VC 로컬 녹음 UI/UX PoC |
| [`tts-voice-spec`](tts-voice-spec/README.md) | TTS·STT 학습용 사용자 음성 스펙·전처리 |
| [`verifiable-evidence`](verifiable-evidence/README.md) | 검증·증빙 표준과 안전한 코드 실행 |
| [`web-deploy-convention`](web-deploy-convention/README.md) | 에이전트·검색 친화 웹 배포 컨벤션(`robots.txt`·`llms.txt`·SPA fallback) |
| [`windows-cloud-bootstrap`](windows-cloud-bootstrap/README.md) | Windows GCP·SSH 배포 부트스트랩(gcloud + OpenSSH + GitHub Actions Secrets) |
| [`zero-token-gate`](zero-token-gate/README.md) | 결정적 엣지 사전 필터링(Zero-Token Gate) — 유휴 AI 호출 0을 위한 3층 구조(수집기 → 불변 스냅샷·게이트 → 온디맨드 판단)·교차 호스트 전송 계약·비신뢰 데이터 정제기(부정 테스트 14개) |

> `canvas-core-mcp`·`gemini-free-router`·`verifiable-evidence`·`web-deploy-convention`·`tts-edge-rollout` 5종은 강제 철수 시점에 열린 PR 브랜치에만 남아 있던 로컬 생존본을 함께 복구한 것이다.

## 새 플레이북 환류 규칙

- 재사용 가능한 지식·절차가 생기면 묻지 않고 `ai/playbooks/<name>/`으로 **환류 PR**을 올린다(`OWNER_PROFILE.md` §5.3).
- 구조: `README.md`(모듈 지도·빠른 시작·검증·한계) + `scripts/`(도구) + 테스트 + 필요하면 scaffolding script.
