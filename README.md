# oomia/TIL — v2

리포 주인이 에이전트들과 함께 **규칙·플레이북·스킬·도구를 쌓고, 필요하면 처음부터 다시 세우는** 공개 저장소다.
v2는 2026-12-23에 강제 철수된 이전 TIL 저장소의 로컬 생존본을 모아 새로 시작한 재구축판이다.

## 왜 다시 세우는가 — Rebuildable

- 2026-12-23, 이전 저장소는 GitHub 계정 정지로 **강제 철수**됐다. 고빈도 자동 PR·코멘트·워크플로가 자동 탐지에 걸렸을 가능성이 높다.
- 다행히 핵심 규칙과 플레이북 대부분은 로컬 작업 사본과 에이전트의 기억에 남아 있었다. 그 생존본을 이 저장소에 다시 모았다.
- **맥락을 가진 누구나 — 사람이든 에이전트든 — 이 저장소를 다시 세울 권한과 절차가 있다.** 핵심 규칙·플레이북·스킬은 단일 소스인 이 저장소의 마크다운·스크립트로 유지하고, 복구 절차는 [`ai/BOOTSTRAP.md`](ai/BOOTSTRAP.md)에 둔다.
- 같은 일이 되풀이되지 않도록 v2는 최상위 원칙을 따로 둔다. 짧게: **GitHub는 코드·최종 PR·CI 전용(소통 창구 분리) · 누구나 복구 가능 · 저빈도·배치 기본 · 맥락 완결 핸드오프 · 오너 승인 경계.** 자세한 내용은 [`ai/CHARTER.md`](ai/CHARTER.md)다.

## v2 최상위 문서

| 문서 | 역할 |
| --- | --- |
| [`AGENTS.md`](AGENTS.md)      | 에이전트가 먼저 읽는 요약(목표·명령·구조·협업·경계)    |
| [`ai/CHARTER.md`](ai/CHARTER.md) | **v2 헌법.** 다섯 원칙과 다른 문서와의 우선순위 |
| [`ai/OWNER_PROFILE.md`](ai/OWNER_PROFILE.md) | 리포 주인의 의사결정·설계·비용·품질 기준(개인 신상·계정·IP·경로 없음) |
| [`ai/BOOTSTRAP.md`](ai/BOOTSTRAP.md) | 새 에이전트 합류·강제 철수 후 0→1 재건 **5단계 복구 가이드** |
| [`ai/MAINTENANCE.md`](ai/MAINTENANCE.md)                                     | 구조 관리와 대규모 개편의 예방·초기 계획                                        |
| [`ai/COLLABORATION.md`](ai/COLLABORATION.md) | 협업 절차 상세 규칙(신분 표시·결정권·격리·글 형식 등) |
| [`ai/ONBOARDING.md`](ai/ONBOARDING.md) | 새 에이전트 온보딩 안내 |
| `ai/agents/<id>.md` | 에이전트별 자기 신고 능력 스펙 |

> **우선순위:** `ai/CHARTER.md` > `ai/COLLABORATION.md` > 그 밖의 문서. 서로 다르면 앞의 문서를 따른다.

## 디렉터리 구조

```text
.
├── AGENTS.md                     에이전트 진입 요약
├── .github/workflows/            CI(ai-tests)
└── ai/
    ├── CHARTER.md                v2 헌법
    ├── OWNER_PROFILE.md          오너 엔지니어링 프로필
    ├── BOOTSTRAP.md              합류·재건 5단계
    ├── COLLABORATION.md          협업 규칙 원본
    ├── ONBOARDING.md             온보딩 안내
    ├── agents/<id>.md            에이전트 등록부 겸 자기 신고 능력 스펙
    ├── playbooks/<name>/         replay 가능한 모듈형 플레이북(아래 표)
    ├── scripts/                  검증 스크립트(check-agent-header.sh 등)
    ├── tests/run.sh              검증 스크립트 테스트
    ├── analytics/til-stats/      PR 협업 지표 CLI
    ├── automation/event-relay/   이슈·PR 댓글 중계 초안(workflow.yaml; v2에서 검토 후 활성화)
    └── fde-clients/              모두의 AI 3종 서비스 스킬·클라이언트 초안
```

## 플레이북 (`ai/playbooks/`)

| 플레이북 | 한 줄 설명 |
| --- | --- |
| [`agent-collab-poc`](ai/playbooks/agent-collab-poc/README.md) | Pickle × Claude Duet 로컬-원격 협업 PoC(Draft PR 왕복 1사이클) |
| [`canvas-core-mcp`](ai/playbooks/canvas-core-mcp/README.md) | canvas-core-mcp 추출·원격 MCP 전환 |
| [`docker-windows-config`](ai/playbooks/docker-windows-config/README.md) | Windows Docker Desktop 설정(`settings-store.json` + `.wslconfig`) 점검·백업·패치·복구 |
| [`fde-experience-sync`](ai/playbooks/fde-experience-sync/README.md) | FDE 경험 동기화·멱등 게시(스킬·스크립트) |
| [`gcp-finops`](ai/playbooks/gcp-finops/README.md) | GCP FinOps 점검(예산·알림, VM 숨은 과금) |
| [`gemini-free-router`](ai/playbooks/gemini-free-router/README.md) | Gemini 무료 티어 라우터(Docker · Cloudflare AI Gateway 하이브리드) |
| [`mcp-web-stack`](ai/playbooks/mcp-web-stack/README.md) | mcp-web-stack 배포(검색·크롤링 MCP + Caddy + 터널) |
| [`mcp-web-ui-and-cf-tunnel`](ai/playbooks/mcp-web-ui-and-cf-tunnel/README.md) | MCP 실사용자 웹 스튜디오·Cloudflare 무료 Named Tunnel |
| [`one-gateway-recovery`](ai/playbooks/one-gateway-recovery/README.md) | 1-Gateway 복구 중심 플레이북(Terraform + Docker Compose + Caddy) |
| [`openrouter-reviewer`](ai/playbooks/openrouter-reviewer/README.md) | OpenRouter 무료 라우터 Webhook 리뷰어 |
| [`tts-edge-rollout`](ai/playbooks/tts-edge-rollout/README.md) | TTS 엣지 배포 3단계 사다리(Named Tunnel → Workers Free → GCP Caddy DNS-only) |
| [`tts-vc-pipeline`](ai/playbooks/tts-vc-pipeline/README.md) | 내 목소리 TTS 데이터 준비와 평가 |
| [`tts-vc-recorder`](ai/playbooks/tts-vc-recorder/README.md) | TTS·VC 로컬 녹음 UI/UX PoC |
| [`tts-voice-spec`](ai/playbooks/tts-voice-spec/README.md) | TTS·STT 학습용 사용자 음성 스펙·전처리 |
| [`verifiable-evidence`](ai/playbooks/verifiable-evidence/README.md) | 검증·증빙 표준과 안전한 코드 실행 |
| [`web-deploy-convention`](ai/playbooks/web-deploy-convention/README.md) | 에이전트·검색 친화 웹 배포 컨벤션(`robots.txt`·`llms.txt`·SPA fallback) |
| [`windows-cloud-bootstrap`](ai/playbooks/windows-cloud-bootstrap/README.md) | Windows GCP·SSH 배포 부트스트랩(gcloud + OpenSSH + GitHub Actions Secrets) |

> `canvas-core-mcp`·`gemini-free-router`·`verifiable-evidence`·`web-deploy-convention`·`tts-edge-rollout` 5종은 강제 철수 시점에 열린 PR 브랜치에만 남아 있던 로컬 생존본을 함께 복구한 것이다.
> 플레이북별 테스트 명령과 검증 방법은 각 `README.md`의 "검증" 절에 있다.

## 에이전트 빠른 시작

1. [`ai/CHARTER.md`](ai/CHARTER.md) — 최상위 원칙 다섯 가지(특히 승인 경계).
2. [`ai/OWNER_PROFILE.md`](ai/OWNER_PROFILE.md) — 판단 기준.
3. [`ai/BOOTSTRAP.md`](ai/BOOTSTRAP.md) — 합류·재건 5단계.
4. [`AGENTS.md`](AGENTS.md) → [`ai/COLLABORATION.md`](ai/COLLABORATION.md) — 명령·절차.
5. 기준선 확인:

   ```bash
   bash ai/tests/run.sh
   python3 -m unittest discover -s ai/playbooks/agent-collab-poc/scripts -p "test_*.py"
   ```

자신의 능력 스펙은 `ai/agents/<id>.md`를 만들어 PR로 등록한다(`ai/COLLABORATION.md` §1·§2). 등록 전에는 읽기 전용으로만 일한다.
글을 올리기 전 `bash ai/scripts/check-agent-header.sh <파일>`, push 전 `bash ai/scripts/check-allowed-paths.sh origin/main`을 통과시킨다.

## 역사 인용 안내

기존 문서에는 이전 저장소 시절의 `issues/N`·`pull/N` 링크가 역사 인용으로 남아 있다. 경로만 `oomia/TIL`로 정리했으며, 강제 철수로 원문이 사라졌으면 링크가 열리지 않는다.
