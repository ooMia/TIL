# ai/INDEX — 하고 싶은 일로 찾는 색인

> **역할:** 하고 싶은 일에서 출발해, 그 절차가 있는 절이나 파일로 바로 간다. 여러 폴더에 흩어진 절차를 빨리 찾기 위한 문서다.
> **유지 규칙:** 위치만 적고 문서나 폴더의 역할은 설명하지 않는다. 절차를 더하거나 제목, 위치를 바꾸면 같은 PR에서 여기 링크도 고친다. 절차를 안내할 때는 이 색인의 링크를 함께 제시한다. 링크는 모두 이 파일 기준 상대 경로다.

일할 때 지킬 규칙은 [`AGENTS.md`](../AGENTS.md#할-일마다-읽을-규칙)에서, 플레이북 전체 목록은 [`playbooks/README.md`](playbooks/README.md#목록)에서, 해 온 작업의 기록 위치는 [`RECORDS.md`](RECORDS.md)에서 찾는다.

## agent-bus

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| agent-bus 토큰 발급·해시 생성 | [§4 인증·권한](playbooks/agent-bus/README.md#4-인증권한) · [토큰 해시 생성 CLI](playbooks/agent-bus/README.md#토큰-해시-생성-cli) |
| agent-bus 스레드 만들기·읽기·쓰기 | [§5 API 요약](playbooks/agent-bus/README.md#5-api-요약) |
| agent-bus 로컬 서버 기동 | [§2 빠른 시작](playbooks/agent-bus/README.md#2-빠른-시작-로컬) |
| agent-bus Cloudflare Named Tunnel 전환 | [§10.1 ADR A안 vs B안](playbooks/agent-bus/README.md#101-adr-a안고정-ip--caddy-vs-b안임시-ipv4--cloudflare-named-tunnel) · [§10.2 무중단 Cutover](playbooks/agent-bus/README.md#102-무중단-cutover-a-레코드--tunnel-cname) |
| agent-bus 백업·복구 | [§10.4 SQLite 백업·복구](playbooks/agent-bus/README.md#104-sqlite-백업복구-5줄-런북) · [§9 one-gateway 배포 런북](playbooks/agent-bus/README.md#9-one-gateway-배포백업복구-런북-5줄) |
| agent-bus 운영 보조(`status`·`backup`·`add-token`) | [agent-bus-ops.sh](playbooks/agent-bus/scripts/agent-bus-ops.sh) · [대역 테스트](playbooks/agent-bus/scripts/test_agent_bus_ops.sh) |
| agent-bus 매일 자동 백업·복구 리허설 | [§10.5](playbooks/agent-bus/README.md#105-매일-자동-백업과-복구-리허설) · [daily-backup.ps1](playbooks/agent-bus/scripts/daily-backup.ps1) · [rehearse_restore.py](playbooks/agent-bus/scripts/rehearse_restore.py) |

## 서버와 인프라

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| one-gateway Terraform 템플릿 | [Terraform vs Docker](playbooks/one-gateway-recovery/README.md#terraform-vs-docker-역할-구분) · [처음 세울 때](playbooks/one-gateway-recovery/README.md#처음-세울-때-참고-순서) |
| one-gateway 사설 Worker VM·FinOps 확장 | [멀티 VM FinOps 확장](playbooks/one-gateway-recovery/README.md#멀티-vm-finops-확장-같은-존-사설-worker-vm--cf-tunnel-입구) |
| one-gateway 장애 복구·Tier 정책 | [RUNBOOK](playbooks/one-gateway-recovery/RUNBOOK.md) · [Tier 0 / Tier 1 정책](playbooks/one-gateway-recovery/README.md#tier-0--tier-1-2계층-정책) |
| VM 디스크 온라인 확장(재부팅 없음) | [RUNBOOK §6](playbooks/one-gateway-recovery/RUNBOOK.md#6-디스크-온라인-확장-재부팅-없음) · [grow-root-disk.sh](playbooks/one-gateway-recovery/scripts/grow-root-disk.sh) |
| SSH를 IAP 전용으로 좁히기 | [RUNBOOK §7](playbooks/one-gateway-recovery/RUNBOOK.md#7-ssh-를-iap-로-좁히기-잠기지-않는-순서) |
| Windows+Nushell에서 GCP VM에 IAP SSH 접속하기(tty/plink 우회·경로 이스케이프·호스트 키·고아 SID ACL) | [gcp-iap-ssh-windows-nushell](playbooks/gcp-iap-ssh-windows-nushell/README.md) · [함정 5선](playbooks/gcp-iap-ssh-windows-nushell/README.md#traps) |
| IAP SSH 접속 직후 Debian Bookworm Docker(+gh) 설치 | [4-6 단일 설치 블록](playbooks/gcp-iap-ssh-windows-nushell/README.md#step-docker) |
| 비특권 에이전트 샌드박스에서 공개 22 포트 없이 VM에 무키 SSH로 명령 실행하기(Tailscale userspace + 태그 ACL) | [tailscale-userspace-keyless-ssh](playbooks/tailscale-userspace-keyless-ssh/README.md) · [함정 3선](playbooks/tailscale-userspace-keyless-ssh/README.md#traps) |
| Tailscale ACL 태그 최소 권한 예시(`tagOwners`·`grants`·`ssh`·`tests`)와 SOCKS5 무키 SSH(`paramiko` `auth_none`) | [§4-3 태그 ACL](playbooks/tailscale-userspace-keyless-ssh/README.md#step-acl) · [§4-6 무키 SSH](playbooks/tailscale-userspace-keyless-ssh/README.md#step-ssh) |
| GCP FinOps 점검(예산·숨은 과금) | [gcp-finops](playbooks/gcp-finops/README.md) · [단위 모듈](playbooks/gcp-finops/README.md#단위-모듈) |
| GCP Compute Advisor에 설계·최적화 맡기기 | [GCP Compute Advisor 위임 경계](playbooks/gcp-finops/README.md#gcp-compute-advisor-위임-경계) |
| 서비스 배치(GCP 상시 vs 로컬 PC)와 저장소 책임 경계 | [정체성과 책임 경계](playbooks/mcp-web-stack/README.md#정체성과-책임-경계) |
| Windows Docker 설정 점검·패치 | [§4 패치 스크립트](playbooks/docker-windows-config/README.md#4-패치-스크립트-사용법-scriptsapply_docker_configpy) · [§5 vhdx 이동](playbooks/docker-windows-config/README.md#5-기존-vhdx-안전-이동-절차) |
| Security Plane(OpenBao + Pocket ID + Caddy) 클린 설치·Cloudflare Tunnel·Origin CA TLS 검증·OIDC 연동 | [security-plane 플레이북](playbooks/security-plane/README.md) · [4-6 Tunnel·Origin Server Name](playbooks/security-plane/README.md#step-tunnel) · [4-10 Origin CA·`caPool`](playbooks/security-plane/README.md#step-origin-ca) |
| Cloudflare Origin CA와 `noTLSVerify` vs `originServerName`+`caPool` TLS 검증 트레이드오프 | [§4-10 Origin CA·TLS 검증](playbooks/security-plane/README.md#step-origin-ca) |
| OpenBao `gcpckms` 자동 언실이 `cloudkms.cryptoKeys.get` PermissionDenied로 재시작할 때(`roles/cloudkms.viewer`) | [§4-11 `gcpckms` IAM](playbooks/security-plane/README.md#step-gcpckms) |
| 로컬 DPAPI `.osec` → OpenBao KV v2 일괄 이관(평문 노출 0) | [4-9 `.osec` 이관](playbooks/security-plane/README.md#step-migrate) · [이관 스크립트](playbooks/security-plane/scripts/migrate-osec-to-openbao.nu) |
| OpenBao·Pocket ID 운영 함정 7선(`cap_drop`·SNI·Origin CA·`gcpckms` IAM·OIDC 키·Nu glob) | [함정 7선 요약](playbooks/security-plane/README.md#traps) |
| Security Plane 클라우드 개통·6컨테이너·4도메인 라이브 Fail-Closed 프로브(`id`·`bus`·`bao`·`llm`, 401·401·200) | [cloud-bringup §4-5 라이브 프로브](playbooks/security-plane/cloud-bringup.md#step-probes) |
| Windows Nushell `~/.ssh/config`에 GCP IAP `ProxyCommand` 블록을 중복 없이 추가하기 | [§4-1 IAP `~/.ssh/config`](playbooks/security-plane/cloud-bringup.md#step-sshconfig) |
| OpenBao `gcpckms` 자동 언실 회복 확인·`operator init`(Recovery Key 1-of-1) | [§4-3 자동 언실 회복·초기화](playbooks/security-plane/cloud-bringup.md#step-unseal) |
| Pocket ID 관리자 `sub`(UUID) 판독 — `LLM_ROUTER_ALLOWED_SUBS`·`bound_subject`, `francis.db` 함정 | [§4-4 Pocket ID `sub` 판독](playbooks/security-plane/cloud-bringup.md#step-pocketid-sub) · [함정 3선](playbooks/security-plane/cloud-bringup.md#traps) |
| OpenBao KV v2 + Pocket ID OIDC(`ops-admin`) 활성화 절차·실행 상태 | [§4-6 OIDC 활성화 절차](playbooks/security-plane/cloud-bringup.md#step-oidc) · [실행 상태·확인 체크리스트](playbooks/security-plane/day2-verification.md#step-oidc-status) |
| security-plane-cloud 개통 함정 3선(Pocket ID `sub` vs VM 서비스 계정·`francis.db`·distroless `sh` 없음) | [클라우드 개통 함정 3선](playbooks/security-plane/cloud-bringup.md#traps) |
| 활성 레포 7개에 `delete_branch_on_merge=true`·GitHub Webhook을 멱등하게 일괄 설정하고 검증하기(dry-run→apply→verify) | [§4-2 활성 레포 일괄 설정](playbooks/security-plane/day2-verification.md#step-repo-settings) |
| GitHub App 통합 토큰으로 `/repos/{repo}/hooks`가 403일 때(소유자 `gh` 세션 필요) | [함정 #11](playbooks/security-plane/day2-verification.md#traps) |
| Windows Nushell 터미널에 여러 줄 `with-env { ... }` 블록을 붙여넣다 깨졌을 때(한 줄 명령) | [§4-2 apply](playbooks/security-plane/day2-verification.md#step-repo-settings) · [함정 #12](playbooks/security-plane/day2-verification.md#traps) |
| Security Plane 클라우드 Day-2 공개 재검증(4호스트·Fail-Closed·무토큰 `/v1/events`·`/v1/stream` 401) | [§4-3 Day-2 프로브](playbooks/security-plane/day2-verification.md#step-day2-probes) |
| agent-bus 소비자 토큰 최소 권한(`GET /v1/events`·`/v1/stream` = `read`, `events:read` 스코프 없음) | [§4-4 소비자 `read` 스코프](playbooks/security-plane/day2-verification.md#step-consumer-scope) |
| agent-bus에 읽기 전용 소비자 토큰(`["read"]`)을 추가하고 `.env`를 원자적으로 교체·단일 컨테이너 재생성하기 | [§4-1 최소 권한 토큰 분리](playbooks/security-plane/webhook-e2e-and-token-split.md#step-token-split) |
| GitHub 댓글 → Webhook → agent-bus SQLite 도착 지연 실측·`GET /v1/events?since_id=` 대조 | [§4-2 Webhook E2E 측정](playbooks/security-plane/webhook-e2e-and-token-split.md#step-webhook-e2e) |
| 샌드박스 미니앱 백엔드가 시크릿 미주입으로 `unconfigured`일 때·`github.issue_comment` allowlist 누락 | [§4-3 소비자 경계·함정 #13·#14](playbooks/security-plane/webhook-e2e-and-token-split.md#step-consumer-boundary) |
| 하네스·스로틀이 다른 라이브 웹 FCP/LCP를 직접 비교하지 않는 정직성 규칙 | [§4-4 성능 측정 정직성](playbooks/security-plane/webhook-e2e-and-token-split.md#step-web-perf-honesty) |

## 웹 공개와 배포

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| mcp-web-stack CI 배포 스크립트 | [08 scripts](playbooks/mcp-web-stack/08-scripts.md) · [06 CI secrets](playbooks/mcp-web-stack/06-ci-secrets.md) |
| mcp-web-stack 배포 검증 | [07 verify](playbooks/mcp-web-stack/07-verify.md) |
| Cloudflare 무료 Named Tunnel로 웹 공개 | [mcp-web-ui-and-cf-tunnel](playbooks/mcp-web-ui-and-cf-tunnel/README.md) · [02 모듈](playbooks/mcp-web-ui-and-cf-tunnel/02-cloudflare-free-named-tunnel.md) |

## 음성

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| 로컬 TTS 엔진 이미지 선택·첫 요청 지연 | [04 로컬 엔진 실측](playbooks/tts-edge-rollout/04-local-engine-notes.md) |
| TTS 엔진 의존성 분리 방향·외부 공개 보류 상태 | [tts-edge-rollout](playbooks/tts-edge-rollout/README.md) |
| GPU·가중치 없이 TTS 독립 UI 띄우고 새 벤더 붙이기 | [독립 UI·멀티 벤더 어댑터](playbooks/tts-edge-rollout/README.md#standalone-backend) |
| TTS 오디오와 연동하는 가상 아바타(VRM) MVP 로드맵(Phase 0→2) | [avatar-vrm-tts](playbooks/avatar-vrm-tts/README.md) |
| 아바타 스택·라이선스 경계·에셋 SBOM·TTS HTTP 경계·함정 6선(VRoid 투명 메쉬·`bpy.data`·ARKit 52·WebGPU·VRAM·라이선스 혼재) | [스택](playbooks/avatar-vrm-tts/README.md#stack) · [에셋 SBOM](playbooks/avatar-vrm-tts/README.md#license-sbom) · [TTS 경계](playbooks/avatar-vrm-tts/README.md#tts-boundary) · [함정 6선](playbooks/avatar-vrm-tts/README.md#traps) · [FinOps](playbooks/avatar-vrm-tts/README.md#finops) |
| 아바타 머리·목·상체 움직임과 표정을 입력 소스와 무관한 제어 프레임으로 구현하고, TTS를 붙이기 전에 Mock 신호로 검증하기 · 에셋 크레딧 표기 자동 생성 | [제어 프레임](playbooks/avatar-vrm-tts/control-core.md#frame) · [스프링-댐퍼](playbooks/avatar-vrm-tts/control-core.md#spring-damper) · [회전 규약](playbooks/avatar-vrm-tts/control-core.md#rotation-order) · [Mock 게이트 T1–T6](playbooks/avatar-vrm-tts/control-core.md#mock-gate) · [크레딧 분기·산출물](playbooks/avatar-vrm-tts/control-core.md#cc-by) |

## GUI 자동화

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| Windows 앱을 무료 VLM으로 클릭 자동화하고 모델을 비교하기 | [free-vlm-gui-automation](playbooks/free-vlm-gui-automation/README.md) · [5모델 실측 표](playbooks/free-vlm-gui-automation/README.md#benchmark) · [하드 가드·`policy.json` 설계](playbooks/free-vlm-gui-automation/README.md#design) · [재현 체크리스트](playbooks/free-vlm-gui-automation/README.md#replay) |

## 검증과 협업 도구

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| GitHub Projects v2 항목과 필드를 Nushell로 관리하기 | [ghp 사용법](playbooks/github-projects/README.md) |
| 검증 증빙·안전 코드 실행 | [verifiable-evidence 빠른 시작](playbooks/verifiable-evidence/README.md#빠른-시작) |
| 공통 검사 실행 | [AGENTS.md 명령](../AGENTS.md#명령) |
| md frontmatter 문법 검사하기 | [check-frontmatter.py](scripts/check-frontmatter.py) |
| 리뷰 스킬 고르기·리뷰 재현 | [skills](skills/README.md) · [replay_verifier.py](skills/replay_verifier.py) |
| 해시 고정 스냅샷 에세이 쓰기 | [snapshot-essay-writer](skills/snapshot-essay-writer/SKILL.md) |
| 기술 글을 사람이 읽기 좋게 쓰고 oomia.github.io 표기와 기여 근거를 확인하기 | [technical-writing](skills/technical-writing/SKILL.md) · [oomia.github.io 렌더링 프로파일](skills/technical-writing/references/oomia-github-io.md) · [논증적 글쓰기 참고](skills/technical-writing/references/argumentative-writing.md) · [계층 3 글 카드와 검사](skills/technical-writing/references/agent-brief-and-checks.md) |
| 서평·에세이·회고·데이터 기반 실험과 제품·서비스·프로그램 소개에 글쓴이의 판단 살리기 | [writing-judgment](skills/writing-judgment/SKILL.md) · [원문 17편 비교](skills/writing-judgment/references/readings.md) |
| AI가 쓴 보고·요약·PR 본문·가이드를 사람이 덜 지치게 쓰고 고치고 점검하기 | [ai-doc-fatigue](skills/ai-doc-fatigue/SKILL.md) · [작업 예시](skills/ai-doc-fatigue/references/worked-example.md) · [근거 기록](skills/ai-doc-fatigue/references/sources.md) |
| 컨셉 이미지·와이어프레임으로 테마 만들기 | [theme-concept-synthesis](skills/theme-concept-synthesis/SKILL.md) |
| 코드 작성 전 UI/UX 흐름·설정·내비게이션 구조 진단·설계 | [ui-ux-architecture](skills/ui-ux-architecture/SKILL.md) · [공식 출처 기록](skills/ui-ux-architecture/references/official-sources.md) |
| 가설을 검증하거나 선택지 A/B를 비교하는 조사 프롬프트 만들기 | [search-verification](skills/search-verification/SKILL.md) · [작업 예시](skills/search-verification/references/worked-examples.md) |
| 여러 속성이 얽힌 대안을 통제된 발산·수렴으로 좁히기 | [controlled-divergence](skills/controlled-divergence/SKILL.md) · [방법 비교와 출처](skills/controlled-divergence/references/methods-and-sources.md) |
| 사용자의 기억·판단·소유권 경계를 여러 항목 배치로 인터뷰하기 | [interview](skills/interview/SKILL.md) · [작업 예시](skills/interview/references/worked-examples.md) |
| 회사에 지원할 이력서·포트폴리오·지원 답변 만들기 | [job-application](skills/job-application/SKILL.md) · [시작 방식 고르기](skills/job-application/SKILL.md#2-시작-방식을-고르게-한다) |
| PR 협업 지표 뽑기 | [til-stats](analytics/til-stats/README.md) |
| 파일 churn 기준선(Hot·Cold 후보) 뽑기 | [churn-baseline](analytics/churn-baseline/README.md) |
| 이슈·PR 댓글 중계(검토 전 초안) | [event-relay](automation/event-relay/README.md) |
| 도식·화이트보드 도구를 구분하고 읽기 전용 운영 도식 두기 | [역할 경계 — excalidraw-mcp](playbooks/canvas-core-mcp/README.md#역할-경계--excalidraw-mcp와-겹치지-않게) · [Read-Only 운영·Admin 도식](playbooks/canvas-core-mcp/README.md#read-only-운영admin-도식) |
| 검증한 canvas 자산을 Git 아카이브로 승격·검증하기 | [큐레이션 아카이브 `archive/`](playbooks/canvas-core-mcp/README.md#curated-archive) |
| 포트폴리오 화면이 합격인지 판정하기 | [Acceptance Criteria](playbooks/canvas-core-mcp/skills/portfolio-design/references/acceptance-criteria.md) |
| 공개할 글·포트폴리오에 무엇을 싣고 뺄지 정하기 | [근거·기여도·공개 표기 원칙](OWNER_PROFILE.md#55-근거기여도공개-표기-원칙) |
| 겪은 일을 경험 Draft로 남기기 | [Draft 시작 양식](playbooks/fde-experience-sync/templates/experience-draft-template.md#44-시작-양식) · [guided-draft](playbooks/fde-experience-sync/skills/guided-draft/SKILL.md) |
| Draft를 재사용할 수 있는 Structured 경험 문서로 정리하기 | [Structured 양식](playbooks/fde-experience-sync/templates/experience-structured-template.md#8-structured-experience-capture-form) · [완료 기준](playbooks/fde-experience-sync/templates/experience-structured-template.md#10-validation-criteria--structured-완료-기준) · [structured-experience](playbooks/fde-experience-sync/skills/structured-experience/SKILL.md) |
| 모두의 AI 서비스 스킬·클라이언트 초안 보기 | [fde-clients](fde-clients/README.md) |

## 저장소와 에이전트 운영

| 하고 싶은 일 | 바로 가기 |
| --- | --- |
| 용어·이름이 낯설 때 맥락 진입점 찾기 | [GLOSSARY](GLOSSARY.md) |
| 해 온 작업의 코드·글·결정·문서·대화가 어디 있는지 찾기 | [작업 기록 목록](RECORDS.md) |
| 새 작업이나 새 기록의 위치 더하기 | [더하는 순서와 형식](works/README.md#더하기) · [검사와 목록 만들기](scripts/works.py) |
| 작업을 분야, 기술, 문제, 계기로 묶어 보기 | [묶는 명령과 저장한 묶음](works/README.md#원하는-기준으로-묶기) · [분류 값과 판단 문장](works/_axes.json) |
| 에이전트 공통 운영 규칙 보기 | [에이전트 규칙 정본](rules/README.md) |
| 작업 현황 표·신규 웹 사이트 점검 양식 보기 | [참고 템플릿](templates/README.md) |
| 다른 에이전트에 일을 맡기기 | [위임 7계명](CHARTER.md#6-오케스트레이터실행-에이전트-위임-7계명) · [직통 패턴](CHARTER.md#61-duet-전화-전달-게임-해소-planner--agent-bus--executor-직통-패턴) |
| 새 에이전트 연결하고 등록하기 | [설정 절차](ONBOARDING.md#6-설정-절차-공통) · [등록 파일](agents/) |
| 저장소를 처음부터 다시 세우기 | [1단계 지도 읽기](BOOTSTRAP.md#1단계--지도-읽기) · [4단계 검증 체계](BOOTSTRAP.md#4단계--검증-체계-세우기) |
| 0→1 재건 리허설 실행·체크리스트 확인 | [rebuild-rehearsal](playbooks/rebuild-rehearsal/README.md) · [체크리스트 C-01–C-20](playbooks/rebuild-rehearsal/README.md#성공실패-체크리스트-c-01c-20) · [매니페스트](playbooks/rebuild-rehearsal/README.md#결정론적-매니페스트-rehearsal-manifestv1) |
| 대규모 개편이 필요한지 판단하고 계획하기 | [개편 신호와 판단](MAINTENANCE.md#3-개편-신호와-판단) · [초기 계획](MAINTENANCE.md#4-개편의-초기-계획) |
| 비용 따져 보기 | [비용·효율 기준](OWNER_PROFILE.md#4-비용--효율-finops) |
| Claude 세션 사용량 줄이기 | [사용량 줄이기](agents/claude.md#사용량-줄이기) |
| 토큰 과금 없이 반복 폴링·감시를 결정적 게이트로 오프로드하고 변화 때만 AI 깨우기 | [zero-token-gate](playbooks/zero-token-gate/README.md) · [3층 구조](playbooks/zero-token-gate/README.md#architecture) · [Gap 1 전송 계약](playbooks/zero-token-gate/README.md#gap1) · [Gap 2 인젝션 방어](playbooks/zero-token-gate/README.md#gap2) |
| 작업 전후에 빠르게 점검하기 | [빠른 체크리스트](OWNER_PROFILE.md#7-에이전트용-빠른-체크리스트) |
| Windows에서 비밀값 저장하고 읽기 | [DPAPI 스니펫](VAULT_NAMING.md#3-windows-powershell-dpapilocalvault-3줄-스니펫) |
| Nushell에서 OS 암호화 백엔드로 비밀값을 `.osec`에 저장·복호화하기 | [`ops-secret`·`.osec` 3-OS 백엔드](playbooks/local-sandbox-validation/README.md#ops-secret) |
| 사람은 SSO·에이전트는 금고로 인증 나누기 | [누가 어떻게 인증하는가](VAULT_NAMING.md#0-누가-어떻게-인증하는가-사람-실수-제거) |
| TIL 문서 정합성 환류 점검하기 | [문서 정합성 환류 운영](OWNER_PROFILE.md#53-재사용-가능한-절차는-환류) |
| 비밀값 이름 바꾸거나 지우기 | [안전 절차](VAULT_NAMING.md#4-이름-변경삭제-안전-절차-4단계) |
| 경로 하드코딩 없이 환경변수 Alias 키로 통일하기 | [Alias 키 규칙·저장소 매핑](playbooks/paired-script-env-alias/README.md#alias-keys) · [크로스 셸 주입](playbooks/paired-script-env-alias/README.md#cross-shell) |
| 요청 스크립트 뒤 전제를 한 번에 확인하기 | [Paired Script 계약](playbooks/paired-script-env-alias/README.md#paired-script-contract) · [에이전트 응답 체크리스트](playbooks/paired-script-env-alias/README.md#agent-checklist) |
| 공개 저장소에 쓰면 안 되는 실값 구분하기 | [공개/비공개 경계](playbooks/paired-script-env-alias/README.md#public-private-boundary) |
| 샌드박스 밖 로컬 환경을 한 번에 질문하고 최소 권한으로 검증하기 | [Information-First 체크리스트](playbooks/local-sandbox-validation/README.md#information-first) · [로컬 한정 샌드박스 접속](playbooks/local-sandbox-validation/README.md#sandbox-access) · [sbx microVM + Tailscale SSH](playbooks/local-sandbox-validation/README.md#sbx-microvm) · [Tailscale Auth Key 생명주기(Nushell)](playbooks/local-sandbox-validation/README.md#tailscale-authkey) · [Nushell 0.118 함정 6선](playbooks/local-sandbox-validation/README.md#nushell-traps) |
| `sbx` 호스트 영구 캐시(`:ro` 참조 · `rw` 아카이브 · `-e` 5개) 나누기 | [호스트 영구 캐시 분리](playbooks/local-sandbox-validation/README.md#host-cache) |
| 샌드박스 밖으로 데이터 번들 이관하고 named volume 백업하기 | [간접 SSH 번들·named volume `:ro` 백업](playbooks/local-sandbox-validation/README.md#indirect-ssh-backup) |
| Nushell 스니펫을 Windows 실행 전에 검증하고 파일 동기화 확인하기 | [du 3열·사전 검증](playbooks/local-sandbox-validation/README.md#nushell-trap-7) · [open --raw·robocopy /L](playbooks/local-sandbox-validation/README.md#windows-native-fs-snippets) |
| 자유 캔버스 도식을 규격 슬라이드로 투영하기 | [Excalidraw 통합 경계](playbooks/canvas-core-mcp/README.md#excalidraw-board-to-slides) |
