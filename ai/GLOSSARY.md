# ai/GLOSSARY — 낯선 이름을 맥락 진입점으로 보내는 색인

> **역할:** 대화·문서에 자주 보이는데 처음 보면 어디서부터 읽어야 할지 모르는 **이름**을, 그 이름이 사는 맥락 문서·저장소로 바로 보낸다. 뜻풀이 사전이 아니다.
> **유지 규칙:** 소스 수준 심볼(함수·환경변수·CLI 옵션)은 여기서 다시 설명하지 않는다 — 소스가 많은 저장소에서는 검색 결과만 늘어 오히려 의미가 퇴색된다(리포 주인 지침, 2026-12-26). 이름이 두 맥락 이상에서 겹치거나(동음이의) 낯선 이름이 문서에 처음 등장할 때만 1행 더한다. 정본 위치가 바뀌면 같은 PR에서 고친다. `ooMia/TIL`은 개인용 저장소라 리포 주인의 비공개 레포(`ooMia/*`)로 바로 링크한다(리포 주인 결정, 2026-12-26). 링크가 열리지 않는 사람도 찾을 수 있게 저장소 이름을 함께 적는다.
> **INDEX와의 차이:** [`INDEX.md`](INDEX.md)는 "하고 싶은 일 → 절차", 이 문서는 "낯선 이름 → 맥락 진입점", [`RECORDS.md`](RECORDS.md)는 "작업 이름 → 기록이 있는 모든 곳"이다.

## 저장소·협업 (TIL)

| 이름 | 맥락 진입점 | 한 줄 구분 |
| --- | --- | --- |
| TIL v2 | [`CHARTER.md`](CHARTER.md) | 2026-12-23 계정 정지 뒤 로컬 생존본으로 다시 세운 공개 지식·플레이북 저장소 |
| Bus-First | [`CHARTER.md` §1](CHARTER.md#1-소통-창구-분리-bus-first) | GitHub는 코드·PR·CI 전용, 에이전트 간 협업 원문은 `agent-bus`가 먼저 |
| Rebuildable | [`CHARTER.md` §2](CHARTER.md#2-누구나-복구-가능-rebuildable) · [`BOOTSTRAP.md`](BOOTSTRAP.md) | 맥락만 있으면 누구나 0→1로 다시 세울 수 있어야 한다 |
| 배치(Batch) | [`CHARTER.md` §3](CHARTER.md#3-저빈도배치batch-기본) | 5·15분 상시 폴링 대신 Phase·Batch 주기에 모아 1회 |
| 위임 7계명 · Duet 직통 패턴 | [`CHARTER.md` §6](CHARTER.md#6-오케스트레이터실행-에이전트-위임-7계명) · [§6.1](CHARTER.md#61-duet-전화-전달-게임-해소-planner--agent-bus--executor-직통-패턴) | 오케스트레이터→실행 에이전트 위임 규칙, `Planner ↔ agent-bus ↔ Executor` |
| 옵션 B OS 가드 | [`rebuild-rehearsal`](playbooks/rebuild-rehearsal/README.md) · [`ai/tests/contracts`](tests/contracts/README.md) | OS 의존을 드러내고 비지원 환경은 이유를 알리고 멈춘다(종료 코드 3) |
| K 계약 | [`ai/tests/contracts`](tests/contracts/README.md) | T4 오프라인 계약 테스트가 검사하는 6계약 × 18묶음 |
| C-01–C-20 | [`rebuild-rehearsal` 체크리스트](playbooks/rebuild-rehearsal/README.md#성공실패-체크리스트-c-01c-20) | 0→1 재건 리허설의 성공/실패 체크리스트 20항목 |
| `til-stats` | [`analytics/til-stats`](analytics/til-stats/README.md) | PR 협업 지표 수집기 |
| `event-relay` | [`automation/event-relay`](automation/event-relay/README.md) | 이슈·PR 댓글 중계(검토 전 초안) 배치 가드레일 |
| Paired Script (`setup` ↔ `verify`) | [`paired-script-env-alias`](playbooks/paired-script-env-alias/README.md) | 요청 스크립트(`setup`)와 읽기 전용 확인 스크립트(`verify`)를 한 쌍으로 실행해 `PASS`/`WARN`/`FAIL`과 종료 코드로 전제를 판정하는 패턴 |
| 멘토 모드 · 컨설턴트 모드 · 기여도 분리(Attribution) · Surface-First Evidence | [`OWNER_PROFILE.md` §5.5](OWNER_PROFILE.md#55-근거기여도공개-표기-원칙) | 글·포트폴리오를 준비할 때는 빈틈과 근거를 모두 기록하고, 결과물에는 확인된 일과 맥락 없이 이해되는 근거만 싣는다 |
| 공개 미디어 경로 규약 · AI/i 배지 | [`OWNER_PROFILE.md` §5.5](OWNER_PROFILE.md#55-근거기여도공개-표기-원칙) · [`ooMia/media`](https://github.com/ooMia/media) | `audio/<platform>/<author>/<license-id>/` 경로에 출처를 드러내고 원형 SVG `AI`·`i` 배지로 표시 |
| FDE | [`fde-clients`](fde-clients/README.md) | Forward Deployed Engineer — 고객 문제를 함께 푸는 역할. TIL에서는 클라이언트 시뮬레이션 |
| **MODUAI (모두의 AI 3종)** | [`fde-clients/README.md`](fde-clients/README.md) | 에이닷올(`adot`)·이음큐브(`eeumcube`)·톡톡박사(`ttokttok`) 3종 웹 AI 서비스의 묶음 이름 |
| **모두의AI실험실** | [`mcp-web-stack` 정체성과 책임 경계](playbooks/mcp-web-stack/README.md#정체성과-책임-경계) | 1차 원격 VM(Rocky Linux 8.10). 환경변수 접두사 `MODUAI_*`의 기원으로, 위 **MODUAI(모두의 AI 3종)**와 이름만 겹친 다른 맥락이다 |

## 인프라·배치·비용

| 이름 | 맥락 진입점 | 한 줄 구분 |
| --- | --- | --- |
| `one-gateway` (1-Gateway) | [`one-gateway-recovery`](playbooks/one-gateway-recovery/README.md) | 서울 GCP `e2-small` VM 1대 — 상시 엣지(`agent-bus`·Caddy·관측·코어 MCP) |
| `agent-bus` | [`agent-bus`](playbooks/agent-bus/README.md) | 에이전트 간 핸드오프·결정 요청 버스(REST+SSE+SQLite WAL) |
| `bus-mcp` | [`agent-bus/bus-mcp`](playbooks/agent-bus/bus-mcp/README.md) | `agent-bus`를 원격 MCP(Streamable HTTP)로 노출 |
| `mcp-web-stack` | [`mcp-web-stack` 플레이북](playbooks/mcp-web-stack/README.md) · [코드 `ooMia/mcp-web-stack`(비공개)](https://github.com/ooMia/mcp-web-stack) | `one-gateway`에서 상시 도는 경량 코어 MCP(검색·크롤) + Caddy 정본 |
| `canvas-core-mcp` | [`canvas-core-mcp` 플레이북](playbooks/canvas-core-mcp/README.md) · [코드 `ooMia/canvas-core-mcp`(비공개)](https://github.com/ooMia/canvas-core-mcp) | 정밀 조판·A4/PDF·`canvas_validate`·서명 내보내기 캔버스 MCP |
| `excalidraw-mcp` | [역할 경계 — `canvas-core-mcp`](playbooks/canvas-core-mcp/README.md#역할-경계--excalidraw-mcp와-겹치지-않게) | 일반 화이트보드·스트리밍 스케치·대화형 편집(겹치지 않게 역할 분리한 상대) |
| Excalidraw 통합 (`board` → `Frame` 슬라이드) | [`canvas-core-mcp` — Excalidraw 통합 경계](playbooks/canvas-core-mcp/README.md#excalidraw-board-to-slides) | 자유 캔버스(`board`)가 편집 SSOT, `Frame` 1개를 슬라이드 1장으로 단방향 투영. 수동·고아(`ORPHAN_FRAME_PAGE`) 페이지 보존 |
| Cloudflare Named Tunnel | [`mcp-web-ui-and-cf-tunnel`](playbooks/mcp-web-ui-and-cf-tunnel/README.md) · [`agent-bus` §10](playbooks/agent-bus/README.md#10-cloudflare-named-tunnel-운영-finops--무중단-cutover) | 아웃바운드 전용 공개 입구(포트 포워딩·집 IP 노출 없음). 인증 경계는 아니다 |
| IAP | [`RUNBOOK` §7](playbooks/one-gateway-recovery/RUNBOOK.md#7-ssh-를-iap-로-좁히기-잠기지-않는-순서) | GCP SSH 인바운드를 IAP 대역만 허용하는 경로 |
| FinOps | [`OWNER_PROFILE.md` §4](OWNER_PROFILE.md#4-비용--효율-finops) | 프리티어 우선·고정 과금 경계·요구사항 충족 최소 비용·역할 경계 |
| GCP Compute Advisor | [`OWNER_PROFILE.md` §3.5](OWNER_PROFILE.md#35-도메인별-위임-gcp-내부는-compute-advisor-설계는-에이전트) | GCP 내부 튜닝·최적화 위임 대상(설계는 에이전트) |
| 배치 2분류 | [`OWNER_PROFILE.md` §3.6](OWNER_PROFILE.md#36-배치-2분류-gcp-상시-vs-로컬-pc--터널) · [`mcp-web-stack` 배치 2분류](playbooks/mcp-web-stack/README.md#배치-2분류) | 경량·상시는 GCP `one-gateway`, 실험·무거움은 로컬 PC Docker + `cloudflared` |
| 배치 순서 (선백업 → 이미지화 → 로컬 기동) | [`OWNER_PROFILE.md` §3.6](OWNER_PROFILE.md#36-배치-2분류-gcp-상시-vs-로컬-pc--터널) | ① 클라우드 작업물 선백업·로컬 반입 → ② 변경 없는 MCP는 Docker 이미지화·개인 Registry → ③ 필요할 때만 로컬 기동 + `cloudflared` |
| Cattle Node · Zero-SSH · `service.yaml` | [`ooMia/ops-infra`(비공개)](https://github.com/ooMia/ops-infra) | 서버를 하나의 노드로 다루는 실행·운영 3기둥. 정본은 TIL이 아니라 ops-infra에 있다 |
| `<SCOPE>_<SERVICE>_<ROLE>` | [`VAULT_NAMING.md`](VAULT_NAMING.md) | 비밀값 표준 이름(`UPPER_SNAKE_CASE`, vault·로컬·`.env` 1:1 동일) |
| DPAPI `LocalVault` | [`VAULT_NAMING.md` §3](VAULT_NAMING.md#3-windows-powershell-dpapilocalvault-3줄-스니펫) | Windows PowerShell DPAPI로 비밀값을 로컬에 저장하는 3줄 스니펫 |
| `nu_plugin_ops_secret` · `ops-secret` · `.osec` | [`local-sandbox-validation` §3.6](playbooks/local-sandbox-validation/README.md#ops-secret) · [`ooMia/ops-infra`(비공개)](https://github.com/ooMia/ops-infra) | Nushell 0.118용 3-OS Rust 시크릿 플러그인(Windows DPAPI · Linux/macOS 각각 별도 백엔드). 비밀값은 파이프로만 흘러 `.osec` 암호문 파일로 저장된다 |
| `sbx` 호스트 영구 캐시 | [`local-sandbox-validation` §3.7](playbooks/local-sandbox-validation/README.md#host-cache) | Windows 패키지는 `:ro` 참조 전용, Linux 영구 캐시는 `rw` 압축 아카이브 · `-e` 캐시 env 5개를 `sbx create` 시점에 고정 |
| `DEPLOYED_COMMIT` | [`agent-bus` §10.3](playbooks/agent-bus/README.md#103-실배포-기준선과-deployed_commit) | 배포 커밋을 컨테이너 라벨 `deployed_commit`에 남기는 값 |

## 도구·음성·사이트 계열

| 이름 | 맥락 진입점 | 한 줄 구분 |
| --- | --- | --- |
| Readray (LilysAI) | [`ooMia/oomia.github.io.engine`(비공개)](https://github.com/ooMia/oomia.github.io.engine) | 요약·URL 본문 읽기 MCP(`mcp.readray.ai`). 사이트 계열 저장소가 정본 |
| `korean-tts-kit` | [`ooMia/korean-tts-kit`(비공개)](https://github.com/ooMia/korean-tts-kit) · [`tts-edge-rollout`](playbooks/tts-edge-rollout/README.md) | 한국어 TTS·보이스 클로닝 프로젝트. 외부 공개는 보류(pending) |
| `TTS_BACKEND` · 독립 UI | [`tts-edge-rollout` — 독립 UI·멀티 벤더 어댑터](playbooks/tts-edge-rollout/README.md#standalone-backend) | `git clone` 직후 GPU·가중치 없이 독립 실행하는 TTS UI. `mock` · `http-vendor` · `gpt-sovits` · `all` 백엔드와 범용 HTTP 벤더 계약(`/health`·`/capabilities`·`/synthesize`) |
| `tts-edge-rollout` | [`tts-edge-rollout`](playbooks/tts-edge-rollout/README.md) | TTS 엣지 공개 3단계 사다리(Named Tunnel → Workers → GCP Caddy DNS-only) |
| `tts-voice-spec` · `tts-vc-pipeline` · `tts-vc-recorder` | [playbooks 목록](playbooks/README.md#목록) | 음성 스펙·데이터 파이프라인·로컬 녹음 UI |
| `gemini-free-router` · `openrouter-reviewer` | [playbooks 목록](playbooks/README.md#목록) | 무료 티어 LLM 라우터·리뷰어 |
| `web-deploy-convention` · `docker-windows-config` · `windows-cloud-bootstrap` | [playbooks 목록](playbooks/README.md#목록) | 에이전트 친화 웹 배포 컨벤션·Windows Docker 설정·Windows 클라우드 부트스트랩 |

## 개발 환경 경계

| 이름 | 맥락 진입점 | 한 줄 구분 |
| --- | --- | --- |
| WSL 기본 / Windows Native 경계 | [`OWNER_PROFILE.md`](OWNER_PROFILE.md) 3절 | 모든 레포 관리는 WSL 내부에서 시작. `pwsh`·DPAPI 같은 셸 의존성은 Windows 전용 기능만 모은 폴더를 WSL 외부(`/mnt/f/scripts` 같은 경로)에 두거나 NuShell·별도 스크립트로 격리하고, infra 등 시스템 관련 내용은 OS Native 접근이 가능한 위치에 둔다 |
| NuShell(`nu`) | [`rebuild-rehearsal`](playbooks/rebuild-rehearsal/README.md) | 셸 의존 스크립트를 격리하는 선택지. TIL 리허설은 `nu`를 호출하지 않고 일부 묶음만 `NuShell`로 분류한다 |

## 공개 TIL에 두지 않는 이름

`W-*`·`P*`·`A-*`·`B-*` 같은 **개인 작업 ID**는 공개 TIL의 용어가 아니다. 정의와 상태는 비공개 운영 기록·에이전트 메모리에만 둔다.
