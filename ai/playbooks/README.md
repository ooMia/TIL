# ai/playbooks — 모듈형 플레이북 진입점

`ai/playbooks/<name>/`은 **replay 가능한 모듈형 플레이북** 모음이다. 각 폴더는 독립적이며, `README.md`가 그 플레이북의 진입점이다.
규칙·원칙은 [`../CHARTER.md`](../CHARTER.md), 판단 기준은 [`../OWNER_PROFILE.md`](../OWNER_PROFILE.md)를 따른다.
플레이북에는 **개인 신상·비밀값·토큰·실제 IP·실제 도메인·개인 경로를 넣지 않는다**(플레이스홀더만).

## 목록과 테스트 명령

이 표가 플레이북 목록의 원본이다. 플레이북을 더하거나 빼면 이 표를 같은 PR에서 고친다.
테스트는 저장소 루트에서 실행하는 명령이다(별도 표기가 없으면 루트 기준). 각 플레이북의 상세 검증 방법은 해당 `README.md`를 본다.

| 플레이북 | 내용 | 대표 진입 절 | 테스트 |
| --- | --- | --- | --- |
| [`agent-bus`](agent-bus/README.md) | 에이전트 소통 허브(REST+SSE+SQLite WAL, JSON Schema, CLI·대시보드) | [§1 아키텍처](agent-bus/README.md#1-아키텍처) · [§5 API 요약](agent-bus/README.md#5-api-요약) | `python3 -m unittest discover -s ai/playbooks/agent-bus/tests -p "test_*.py"` |
| [`agent-collab-poc`](agent-collab-poc/README.md) | Pickle × Claude Duet 로컬-원격 협업 PoC(Draft PR 왕복 1사이클) | [검증 방법](agent-collab-poc/README.md#검증-방법) · [실패 우선 체크리스트](agent-collab-poc/FAILURE_FIRST_CHECKLIST.md) | `python3 -m unittest discover -s ai/playbooks/agent-collab-poc/scripts -p "test_*.py"` |
| [`canvas-core-mcp`](canvas-core-mcp/README.md) | canvas-core-mcp 추출·원격 MCP 전환 | [한눈에 보기](canvas-core-mcp/README.md#한눈에-보기--에이전틱-파이프라인) | — (신규 스킬·문서) |
| [`docker-windows-config`](docker-windows-config/README.md) | Windows Docker Desktop 설정(`settings-store.json` + `.wslconfig`) 점검·백업·패치·복구 | [모듈 지도](docker-windows-config/README.md#모듈-지도) | `python3 -m unittest discover -s ai/playbooks/docker-windows-config/scripts -p "test_*.py"` |
| [`fde-experience-sync`](fde-experience-sync/README.md) | FDE 경험 동기화·멱등 게시 | [사용법](fde-experience-sync/README.md#사용법) · [워크플로·복구](fde-experience-sync/docs/workflow-and-recovery.md) | `python3 -m unittest discover -s ai/playbooks/fde-experience-sync/scripts/tests` |
| [`gcp-finops`](gcp-finops/README.md) | GCP FinOps 점검(예산·알림, VM 숨은 과금) | [단위 모듈](gcp-finops/README.md#단위-모듈) | `bash ai/playbooks/gcp-finops/scripts/test-audit-vm-finops.sh` |
| [`gemini-free-router`](gemini-free-router/README.md) | Gemini 무료 티어 라우터(Docker · Cloudflare AI Gateway 하이브리드) | [빠른 시작](gemini-free-router/README.md#빠른-시작) | `(cd ai/playbooks/gemini-free-router && python3 test_router.py)` |
| [`mcp-web-stack`](mcp-web-stack/README.md) | mcp-web-stack 배포(검색·크롤링 MCP + Caddy + 터널) | [단위 모듈](mcp-web-stack/README.md#단위-모듈) · [07 verify](mcp-web-stack/07-verify.md) · [08 scripts](mcp-web-stack/08-scripts.md) | — (배포 절차서·스캐폴드) |
| [`mcp-web-ui-and-cf-tunnel`](mcp-web-ui-and-cf-tunnel/README.md) | MCP 실사용자 웹 스튜디오·Cloudflare 무료 Named Tunnel | [단위 모듈](mcp-web-ui-and-cf-tunnel/README.md#단위-모듈) | — (배포 절차서) |
| [`one-gateway-recovery`](one-gateway-recovery/README.md) | 1-Gateway 복구 중심 플레이북(Terraform + Docker Compose + Caddy) | [RUNBOOK](one-gateway-recovery/RUNBOOK.md) · [Tier 0 / Tier 1 정책](one-gateway-recovery/README.md#tier-0--tier-1-2계층-정책) | `python3 -m unittest discover -s ai/playbooks/one-gateway-recovery/scripts -p "test_*.py"` · `bash ai/playbooks/one-gateway-recovery/scripts/test-grow-root-disk.sh` |
| [`openrouter-reviewer`](openrouter-reviewer/README.md) | OpenRouter 무료 라우터 Webhook 리뷰어 | [단위 모듈](openrouter-reviewer/README.md#단위-모듈) | `(cd ai/playbooks/openrouter-reviewer && python3 test_reviewer.py)` |
| [`tts-edge-rollout`](tts-edge-rollout/README.md) | TTS 엣지 배포 3단계 사다리(Named Tunnel → Workers Free → GCP Caddy DNS-only) | [의사결정 사다리](tts-edge-rollout/README.md#의사결정-사다리) | `(cd ai/playbooks/tts-edge-rollout/scripts && python3 test_validate.py)` |
| [`tts-vc-pipeline`](tts-vc-pipeline/README.md) | 내 목소리 TTS 데이터 준비와 평가 | [3. 빠른 시작](tts-vc-pipeline/README.md#3-빠른-시작) | `(cd ai/playbooks/tts-vc-pipeline && python3 -m unittest discover -s scripts -p "test_*.py")` |
| [`tts-vc-recorder`](tts-vc-recorder/README.md) | TTS·VC 로컬 녹음 UI/UX PoC | [1. 실행 방법](tts-vc-recorder/README.md#1-실행-방법) | `(cd ai/playbooks/tts-vc-recorder && python3 -m unittest discover -s scripts -p "test_*.py")` |
| [`tts-voice-spec`](tts-voice-spec/README.md) | TTS·STT 학습용 사용자 음성 스펙·전처리 | [전체 실행 순서](tts-voice-spec/README.md#전체-실행-순서) | `(cd ai/playbooks/tts-voice-spec && python3 scripts/test_tts_voice_spec.py)` |
| [`verifiable-evidence`](verifiable-evidence/README.md) | 검증·증빙 표준과 안전한 코드 실행 | [빠른 시작](verifiable-evidence/README.md#빠른-시작) | `python3 -m unittest discover -s ai/playbooks/verifiable-evidence/scripts -p "test_*.py"` |
| [`web-deploy-convention`](web-deploy-convention/README.md) | 에이전트·검색 친화 웹 배포 컨벤션(`robots.txt`·`llms.txt`·SPA fallback) | [빠른 시작](web-deploy-convention/README.md#빠른-시작) | `python3 ai/playbooks/web-deploy-convention/scripts/test_check_deploy_convention.py` |
| [`windows-cloud-bootstrap`](windows-cloud-bootstrap/README.md) | Windows GCP·SSH 배포 부트스트랩(gcloud + OpenSSH + GitHub Actions Secrets) | [모듈 지도](windows-cloud-bootstrap/README.md#모듈-지도) | `python3 -m unittest discover -s ai/playbooks/windows-cloud-bootstrap/scripts -p "test_*.py"` |

> `canvas-core-mcp`·`gemini-free-router`·`verifiable-evidence`·`web-deploy-convention`·`tts-edge-rollout` 5종은 강제 철수 시점에 열린 PR 브랜치에만 남아 있던 로컬 생존본을 함께 복구한 것이다.

## 새 플레이북 환류 규칙

- 재사용 가능한 지식·절차가 생기면 묻지 않고 `ai/playbooks/<name>/`으로 **환류 PR**을 올린다(`OWNER_PROFILE.md` §5.3).
- 구조: `README.md`(모듈 지도·빠른 시작·검증·한계) + `scripts/`(도구) + 테스트 + 필요하면 scaffolding script.
