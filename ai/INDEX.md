# 🗺️ ai/INDEX — 작업 → 플레이북·규약 직링크 지도

> **역할:** 정책 문서마다 무엇을 맡는지 정하는 원본이자, 작업에서 필요한 문서로 바로 가는 지도다. 링크는 모두 이 파일(`ai/INDEX.md`) 기준 상대 경로다.
> **유지 규칙:** 1절은 "원본은 한 곳에만 둔다"는 원칙([MAINTENANCE §2](MAINTENANCE.md#2-평소에-지킬-것))을 정책 문서에 적용한 표다. 규칙을 더할 때는 그 내용을 맡은 문서에만 적는다. 사용자·에이전트에게 절차 안내 시 이 인덱스의 직링크를 함께 제시한다.

## 1. 핵심 헌장·규약

| 문서 | 맡는 것 (원본) | 맡지 않는 것 | 직링크 |
| --- | --- | --- | --- |
| [`CHARTER.md`](CHARTER.md) | 최상위 원칙, 문서 사이의 우선순위, 승인 경계, 핸드오프와 위임 원칙 | 구체적인 협업 절차 | [§1 Bus-First](CHARTER.md#1-소통-창구-분리-bus-first) · [§5 오너 승인 경계](CHARTER.md#5-오너-승인-경계) · [§6 위임 7계명](CHARTER.md#6-오케스트레이터실행-에이전트-위임-7계명) · [§6.1 직통 패턴](CHARTER.md#61-duet-전화-전달-게임-해소-planner--agent-bus--executor-직통-패턴) |
| [`COLLABORATION.md`](COLLABORATION.md) | 협업 절차 규칙: 신분, 결정권, 근거, 허용 경로, 이슈·PR, 글 형식, 종류별 위임 | 리포 주인의 취향과 판단 기준 | [§1 `agent: <id>`](COLLABORATION.md#1-신분-표시-에이전트-한정) · [§7 격리·허용 경로](COLLABORATION.md#7-격리와-교착-해소) · [§9 이슈·PR 글 형식](COLLABORATION.md#9-이슈pr-글-형식-리포-주인-결정-이슈-20) |
| [`OWNER_PROFILE.md`](OWNER_PROFILE.md) | 리포 주인의 판단 기준: 브리핑과 승인, 설계, 비용, 품질, 환류 | 협업 절차 | [§2 의사결정·권한](OWNER_PROFILE.md#2-의사결정--권한-원칙) · [§4 비용·효율](OWNER_PROFILE.md#4-비용--효율-finops) · [§7 체크리스트](OWNER_PROFILE.md#7-에이전트용-빠른-체크리스트) |
| [`MAINTENANCE.md`](MAINTENANCE.md) | 저장소 구조 관리: 평소 원칙, 개편 판단, 개편의 초기 계획 | 특정 구현과 개편별 수치 | [§2 평소에 지킬 것](MAINTENANCE.md#2-평소에-지킬-것) · [§3 개편 신호와 판단](MAINTENANCE.md#3-개편-신호와-판단) · [§4 초기 계획](MAINTENANCE.md#4-개편의-초기-계획) |
| [`VAULT_NAMING.md`](VAULT_NAMING.md) | 비밀값의 표준 이름과 이름을 바꾸는 절차 | 비밀값 자체 | [§1 이름 규칙](VAULT_NAMING.md#1-이름-규칙) · [§3 Windows DPAPI 스니펫](VAULT_NAMING.md#3-windows-powershell-dpapilocalvault-3줄-스니펫) · [§4 이름 변경·삭제](VAULT_NAMING.md#4-이름-변경삭제-안전-절차-4단계) |
| [`BOOTSTRAP.md`](BOOTSTRAP.md) | 합류와 0→1 재건의 순서, 문서를 읽는 순서 | 각 단계에서 지킬 규칙 | [1단계 지도 읽기](BOOTSTRAP.md#1단계--지도-읽기) · [4단계 검증 체계](BOOTSTRAP.md#4단계--검증-체계-세우기) |
| [`ONBOARDING.md`](ONBOARDING.md) | 새 에이전트의 연결 설정과 첫 작업 인수 안내 | 규칙 | [§1 먼저 읽을 것](ONBOARDING.md#1-먼저-읽을-것-공통) · [§6 설정 절차](ONBOARDING.md#6-설정-절차-공통) |
| [`AGENTS.md`](../AGENTS.md) | 에이전트가 먼저 읽는 요약, 공통 검사 명령 | 요약한 규칙의 원본 | [전문](../AGENTS.md) |
| [`playbooks/README.md`](playbooks/README.md) | 플레이북 목록과 테스트 명령, 플레이북 구조 | 플레이북별 상세 절차 | [전문](playbooks/README.md) |

## 2. 자주 찾는 작업 → 직링크

| 하고 싶은 일 | 직링크 |
| --- | --- |
| agent-bus 토큰 발급·해시 생성 | [§4 인증·권한](playbooks/agent-bus/README.md#4-인증권한) · [토큰 해시 생성 CLI](playbooks/agent-bus/README.md#토큰-해시-생성-cli) |
| agent-bus 스레드 만들기·읽기·쓰기 | [§5 API 요약](playbooks/agent-bus/README.md#5-api-요약) |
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
| 공통 검사 실행 | [AGENTS.md 명령](../AGENTS.md#명령) |

## 3. 플레이북 전체

목록, 대표 진입 절, 테스트 명령은 [`playbooks/README.md`](playbooks/README.md#목록과-테스트-명령)가 원본이다.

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
