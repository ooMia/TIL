# 🗺️ ai/INDEX — 작업 → 플레이북·규약 직링크 지도

> "이 작업, 어디부터?"를 3초 안에 찾는 단일 매핑 인덱스. 링크는 모두 이 파일(`ai/INDEX.md`) 기준 상대 경로다.
> **유지 규칙:** 새 플레이북 PR은 `ai/INDEX.md`에 1행 추가. 사용자·에이전트에게 절차 안내 시 이 인덱스의 직링크를 함께 제시한다.

## 1. 핵심 헌장·규약

| 문서 | 언제 보나 | 직링크 |
| --- | --- | --- |
| [`CHARTER.md`](CHARTER.md) | 최상위 헌법 — 문서끼리 충돌하면 여기 우선 | [§1 Bus-First](CHARTER.md#1-소통-창구-분리-bus-first) · [§5 오너 승인 경계](CHARTER.md#5-오너-승인-경계) · [§6 위임 7계명](CHARTER.md#6-오케스트레이터실행-에이전트-위임-7계명) · [§6.1 직통 패턴](CHARTER.md#61-duet-전화-전달-게임-해소-planner--agent-bus--executor-직통-패턴) |
| [`VAULT_NAMING.md`](VAULT_NAMING.md) | 비밀값 표준 이름(모든 금고 공통)·DPAPI | [§1 이름 규칙](VAULT_NAMING.md#1-이름-규칙) · [§3 Windows DPAPI 스니펫](VAULT_NAMING.md#3-windows-powershell-dpapilocalvault-3줄-스니펫) · [§4 이름 변경·삭제](VAULT_NAMING.md#4-이름-변경삭제-안전-절차-4단계) |
| [`COLLABORATION.md`](COLLABORATION.md) | 신분 표시·결정권·격리·글 형식 | [§1 `agent: <id>`](COLLABORATION.md#1-신분-표시-에이전트-한정) · [§7 격리·허용 경로](COLLABORATION.md#7-격리와-교착-해소) · [§9 이슈·PR 글 형식](COLLABORATION.md#9-이슈pr-글-형식-리포-주인-결정-이슈-20) |
| [`OWNER_PROFILE.md`](OWNER_PROFILE.md) | 오너의 판단 기준(브리핑-승인·FinOps·품질) | [§2 의사결정·권한](OWNER_PROFILE.md#2-의사결정--권한-원칙) · [§4 비용·효율](OWNER_PROFILE.md#4-비용--효율-finops) · [§7 체크리스트](OWNER_PROFILE.md#7-에이전트용-빠른-체크리스트) |
| [`BOOTSTRAP.md`](BOOTSTRAP.md) | 새 합류·0→1 재건 5단계 | [1단계 지도 읽기](BOOTSTRAP.md#1단계--지도-읽기) · [4단계 검증 체계](BOOTSTRAP.md#4단계--검증-체계-세우기) |
| [`MAINTENANCE.md`](MAINTENANCE.md) | 구조 변경 검토, 대규모 개편 판단과 초기 계획 | [§2 평소에 지킬 것](MAINTENANCE.md#2-평소에-지킬-것) · [§3 개편 신호와 판단](MAINTENANCE.md#3-개편-신호와-판단) · [§4 초기 계획](MAINTENANCE.md#4-개편의-초기-계획) |
| [`ONBOARDING.md`](ONBOARDING.md) | 새 에이전트 온보딩 | [§1 먼저 읽을 것](ONBOARDING.md#1-먼저-읽을-것-공통) · [§6 설정 절차](ONBOARDING.md#6-설정-절차-공통) |
| [`AGENTS.md`](../AGENTS.md) | 리포 루트 요약·공통 명령 | [전문](../AGENTS.md) |
| [`playbooks/README.md`](playbooks/README.md) | 플레이북 목록·테스트 명령 | [전문](playbooks/README.md) |

## 2. 자주 찾는 작업 → 직링크

| 하고 싶은 일 | 직링크 |
| --- | --- |
| agent-bus 토큰 발급·해시 생성 | [§4 인증·권한](playbooks/agent-bus/README.md#4-인증권한) · [토큰 해시 생성 CLI](playbooks/agent-bus/README.md#토큰-해시-생성-cli) |
| agent-bus 로컬 서버 기동 | [§2 빠른 시작](playbooks/agent-bus/README.md#2-빠른-시작-로컬) |
| agent-bus Cloudflare Named Tunnel 전환 | [§10.1 ADR A안 vs B안](playbooks/agent-bus/README.md#101-adr-a안고정-ip--caddy-vs-b안임시-ipv4--cloudflare-named-tunnel) · [§10.2 무중단 Cutover](playbooks/agent-bus/README.md#102-무중단-cutover-a-레코드--tunnel-cname) |
| agent-bus 백업·복구 | [§10.4 SQLite 백업·복구](playbooks/agent-bus/README.md#104-sqlite-백업복구-5줄-런북) · [§9 one-gateway 배포 런북](playbooks/agent-bus/README.md#9-one-gateway-배포백업복구-런북-5줄) |
| agent-bus 운영 보조(`status`·`backup`·`add-token`) | [agent-bus-ops.sh](playbooks/agent-bus/scripts/agent-bus-ops.sh) · [대역 테스트](playbooks/agent-bus/scripts/test_agent_bus_ops.sh) |
| agent-bus 매일 자동 백업·복구 리허설 | [§10.5](playbooks/agent-bus/README.md#105-매일-자동-백업과-복구-리허설) · [daily-backup.ps1](playbooks/agent-bus/scripts/daily-backup.ps1) · [rehearse_restore.py](playbooks/agent-bus/scripts/rehearse_restore.py) |
| one-gateway Terraform 템플릿 | [Terraform vs Docker](playbooks/one-gateway-recovery/README.md#terraform-vs-docker-역할-구분) · [처음 세울 때](playbooks/one-gateway-recovery/README.md#처음-세울-때-참고-순서) |
| one-gateway 사설 Worker VM·FinOps 확장 | [멀티 VM FinOps 확장](playbooks/one-gateway-recovery/README.md#멀티-vm-finops-확장-같은-존-사설-worker-vm--cf-tunnel-입구) |
| one-gateway 장애 복구·Tier 정책 | [RUNBOOK](playbooks/one-gateway-recovery/RUNBOOK.md) · [Tier 0 / Tier 1 정책](playbooks/one-gateway-recovery/README.md#tier-0--tier-1-2계층-정책) |
| VM 디스크 온라인 확장(재부팅 없음) | [RUNBOOK §6](playbooks/one-gateway-recovery/RUNBOOK.md#6-디스크-온라인-확장-재부팅-없음) · [grow-root-disk.sh](playbooks/one-gateway-recovery/scripts/grow-root-disk.sh) |
| SSH를 IAP 전용으로 좁히기 | [RUNBOOK §7](playbooks/one-gateway-recovery/RUNBOOK.md#7-ssh-를-iap-로-좁히기-잠기지-않는-순서) |
| GCP FinOps 점검(예산·숨은 과금) | [gcp-finops](playbooks/gcp-finops/README.md) · [단위 모듈](playbooks/gcp-finops/README.md#단위-모듈) |
| mcp-web-stack CI 배포 스크립트 | [08 scripts](playbooks/mcp-web-stack/08-scripts.md) · [06 CI secrets](playbooks/mcp-web-stack/06-ci-secrets.md) |
| mcp-web-stack 배포 검증 | [07 verify](playbooks/mcp-web-stack/07-verify.md) |
| Cloudflare 무료 Named Tunnel로 웹 공개 | [mcp-web-ui-and-cf-tunnel](playbooks/mcp-web-ui-and-cf-tunnel/README.md) · [02 모듈](playbooks/mcp-web-ui-and-cf-tunnel/02-cloudflare-free-named-tunnel.md) |
| 로컬 TTS 엔진 이미지 선택·첫 요청 지연 | [04 로컬 엔진 실측](playbooks/tts-edge-rollout/04-local-engine-notes.md) |
| Windows Docker 설정 점검·패치 | [§4 패치 스크립트](playbooks/docker-windows-config/README.md#4-패치-스크립트-사용법-scriptsapply_docker_configpy) · [§5 vhdx 이동](playbooks/docker-windows-config/README.md#5-기존-vhdx-안전-이동-절차) |
| 검증 증빙·안전 코드 실행 | [verifiable-evidence 빠른 시작](playbooks/verifiable-evidence/README.md#빠른-시작) |
| 공통 검사 실행 | `bash ai/tests/run.sh` · `bash ai/scripts/check-allowed-paths.sh origin/main` · `bash ai/scripts/check-agent-header.sh <파일>` |

## 3. 플레이북 전체 (18종)

| 플레이북 | 한 줄 요약 | 대표 진입 절 |
| --- | --- | --- |
| [`agent-bus`](playbooks/agent-bus/README.md) | 에이전트 소통 허브(REST+SSE+SQLite WAL, JSON Schema, CLI·대시보드) | [§1 아키텍처](playbooks/agent-bus/README.md#1-아키텍처) · [§5 API 요약](playbooks/agent-bus/README.md#5-api-요약) |
| [`agent-collab-poc`](playbooks/agent-collab-poc/README.md) | Pickle × Claude Duet 로컬-원격 협업 PoC(Draft PR 왕복 1사이클) | [검증 방법](playbooks/agent-collab-poc/README.md#검증-방법) · [실패 우선 체크리스트](playbooks/agent-collab-poc/FAILURE_FIRST_CHECKLIST.md) |
| [`canvas-core-mcp`](playbooks/canvas-core-mcp/README.md) | canvas-core-mcp 추출·원격 MCP 전환 | [한눈에 보기](playbooks/canvas-core-mcp/README.md#한눈에-보기--에이전틱-파이프라인) |
| [`docker-windows-config`](playbooks/docker-windows-config/README.md) | Windows Docker Desktop 설정(`settings-store.json` + `.wslconfig`) 점검·백업·패치·복구 | [모듈 지도](playbooks/docker-windows-config/README.md#모듈-지도) |
| [`fde-experience-sync`](playbooks/fde-experience-sync/README.md) | FDE 경험 동기화·멱등 게시(스킬·스크립트) | [사용법](playbooks/fde-experience-sync/README.md#사용법) · [워크플로·복구](playbooks/fde-experience-sync/docs/workflow-and-recovery.md) |
| [`gcp-finops`](playbooks/gcp-finops/README.md) | GCP FinOps 점검(예산·알림, VM 숨은 과금) | [단위 모듈](playbooks/gcp-finops/README.md#단위-모듈) |
| [`gemini-free-router`](playbooks/gemini-free-router/README.md) | Gemini 무료 티어 라우터(Docker · Cloudflare AI Gateway 하이브리드) | [빠른 시작](playbooks/gemini-free-router/README.md#빠른-시작) |
| [`mcp-web-stack`](playbooks/mcp-web-stack/README.md) | mcp-web-stack 배포(검색·크롤링 MCP + Caddy + 터널) | [단위 모듈](playbooks/mcp-web-stack/README.md#단위-모듈) · [07 verify](playbooks/mcp-web-stack/07-verify.md) · [08 scripts](playbooks/mcp-web-stack/08-scripts.md) |
| [`mcp-web-ui-and-cf-tunnel`](playbooks/mcp-web-ui-and-cf-tunnel/README.md) | MCP 실사용자 웹 스튜디오·Cloudflare 무료 Named Tunnel | [단위 모듈](playbooks/mcp-web-ui-and-cf-tunnel/README.md#단위-모듈) |
| [`one-gateway-recovery`](playbooks/one-gateway-recovery/README.md) | 1-Gateway 복구 중심 플레이북(Terraform + Docker Compose + Caddy) | [RUNBOOK](playbooks/one-gateway-recovery/RUNBOOK.md) · [Tier 0 / Tier 1 정책](playbooks/one-gateway-recovery/README.md#tier-0--tier-1-2계층-정책) |
| [`openrouter-reviewer`](playbooks/openrouter-reviewer/README.md) | OpenRouter 무료 라우터 Webhook 리뷰어 | [단위 모듈](playbooks/openrouter-reviewer/README.md#단위-모듈) |
| [`tts-edge-rollout`](playbooks/tts-edge-rollout/README.md) | TTS 엣지 배포 3단계 사다리(Named Tunnel → Workers Free → GCP Caddy DNS-only) | [의사결정 사다리](playbooks/tts-edge-rollout/README.md#의사결정-사다리) |
| [`tts-vc-pipeline`](playbooks/tts-vc-pipeline/README.md) | 내 목소리 TTS 데이터 준비와 평가 | [3. 빠른 시작](playbooks/tts-vc-pipeline/README.md#3-빠른-시작) |
| [`tts-vc-recorder`](playbooks/tts-vc-recorder/README.md) | TTS·VC 로컬 녹음 UI/UX PoC | [1. 실행 방법](playbooks/tts-vc-recorder/README.md#1-실행-방법) |
| [`tts-voice-spec`](playbooks/tts-voice-spec/README.md) | TTS·STT 학습용 사용자 음성 스펙·전처리 | [전체 실행 순서](playbooks/tts-voice-spec/README.md#전체-실행-순서) |
| [`verifiable-evidence`](playbooks/verifiable-evidence/README.md) | 검증·증빙 표준과 안전한 코드 실행 | [빠른 시작](playbooks/verifiable-evidence/README.md#빠른-시작) |
| [`web-deploy-convention`](playbooks/web-deploy-convention/README.md) | 에이전트·검색 친화 웹 배포 컨벤션(`robots.txt`·`llms.txt`·SPA fallback) | [빠른 시작](playbooks/web-deploy-convention/README.md#빠른-시작) |
| [`windows-cloud-bootstrap`](playbooks/windows-cloud-bootstrap/README.md) | Windows GCP·SSH 배포 부트스트랩(gcloud + OpenSSH + GitHub Actions Secrets) | [모듈 지도](playbooks/windows-cloud-bootstrap/README.md#모듈-지도) |

## 4. 그 밖의 진입점

| 경로 | 내용 |
| --- | --- |
| [`agents/`](agents/) | 에이전트 등록부 겸 자기 신고 스펙(`<id>.md`) |
| [`skills/README.md`](skills/README.md) | 리뷰 스킬·`replay_verifier.py` |
| [`analytics/til-stats/README.md`](analytics/til-stats/README.md) | PR 협업 지표 CLI |
| [`automation/event-relay/README.md`](automation/event-relay/README.md) | 이슈·PR 댓글 중계 초안(v2 검토 후 활성화) |
| [`fde-clients/README.md`](fde-clients/README.md) | 모두의 AI 3종 서비스 스킬·클라이언트 초안 |
| [`macos-dispatch/README.md`](macos-dispatch/README.md) | macOS 수동 검증 승인 SHA 후보 이전 |
| [`scripts/`](scripts/) · [`tests/run.sh`](tests/run.sh) | 검증 스크립트와 그 테스트 |
