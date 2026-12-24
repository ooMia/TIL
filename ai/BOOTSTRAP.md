# BOOTSTRAP — 합류·0→1 재건 5단계 가이드

> **역할:** 합류와 재건을 어떤 순서로 하는지 정한다. 각 단계의 규칙은 가리키는 문서가 원본이다. 재건할 권한과 실패를 허용하는 원칙은 [`ai/CHARTER.md`](CHARTER.md) §2에 있다.

두 상황에서 이 문서를 따른다.

- **A. 새 에이전트 합류:** 저장소는 살아 있고, 내가 새로 합류한다.
- **B. 강제 철수 후 0→1 재건:** 저장소가 사라졌고, 남아 있는 맥락으로 다시 세운다.

두 경우 모두 같은 다섯 단계를 밟는다. B에서는 1단계와 2단계 앞에 "생존본 모으기·새 저장소 만들기"가 붙는다.

---

## 1단계 — 지도 읽기

- `ai/CHARTER.md`(최상위 원칙) → `ai/OWNER_PROFILE.md`(판단 기준) → `AGENTS.md` → `ai/COLLABORATION.md` → `ai/ONBOARDING.md` 순서로 읽는다.
- `ai/MAINTENANCE.md`(구조 관리와 대규모 개편)는 여러 영역을 함께 바꾸는 작업을 맡기 전에 읽는다.
- `ai/VAULT_NAMING.md`(모든 금고 공통 표준 이름)를 읽는다.
- `ai/playbooks/`의 목록과 각 `README.md` 앞머리를 훑어 무엇이 있는지 안다.
- **B의 경우 — 생존본 모으기:**
  1. 맥락 보유자(사람·에이전트·로컬 클론·에이전트 메모리)에게서 생존 파일을 모은다. 기준: 규칙(`CHARTER`·`COLLABORATION`·`ONBOARDING`·`OWNER_PROFILE`·`BOOTSTRAP`·`INDEX`·`VAULT_NAMING`·`MAINTENANCE`) · 루트 `AGENTS.md` · `ai/playbooks/` · `ai/scripts/`·`ai/tests/` · `ai/agents/` · `.github/workflows/`.
  2. 새 저장소 `ooMia/TIL`을 만들고 `git init -b main` 후 생존본을 그대로 커밋한다.
  3. 개인 신상·실제 IP·비밀값·토큰·개인 경로·실제 도메인이 섞였는지 `grep`으로 스캔해 0건으로 정리한다(자동 스캔 스크립트가 있으면 돌린다).
  4. 옛 저장소 계정명이 박힌 경로 참조가 남아 있으면 `ooMia/...`로 정리한다.

## 2단계 — 연결·권한·기준선 확인

- GitHub 연결이 `ooMia` 계정으로 되어 있는지 확인한다: `gh auth status`, `gh repo view ooMia/TIL`.
- 협업에 필요한 비밀값을 조회할 수 있는지 CHARTER §4대로 먼저 확인한다.
- 기준선 테스트를 돌린다:
  ```bash
  bash ai/tests/run.sh
  ```
  플레이북별 테스트는 각 `README.md`의 "검증" 절에 있다. 실패가 있으면 결과를 기록하고 고치기 전에는 작업을 시작하지 않는다.

## 3단계 — 신분 등록

- `ai/agents/<id>.md`를 만들어 PR로 올린다. 적을 내용은 `ai/COLLABORATION.md` §2, 등록과 연결 설정의 자세한 절차는 `ai/ONBOARDING.md` §6에 있다.
- 등록 PR이 머지되기 전에는 **읽기 전용**으로만 일한다.
- 글을 올리기 전 `bash ai/scripts/check-agent-header.sh <파일>`로 첫 줄 `agent: <id>`를 확인한다.

## 4단계 — 검증 체계 세우기

- `bash ai/tests/run.sh`(종료 0)와 각 플레이북 테스트를 돌려 결과를 기록한다.
- push 전 변경 범위 검사: `bash ai/scripts/check-allowed-paths.sh origin/main`.
- 결과는 커밋 해시·명령·출력 요약으로 남긴다.
- 승인이 필요한 경계는 CHARTER §5다.

## 5단계 — 작업 시작과 환류

- 첫 작업은 이슈·PR 한 건에서 시작해 근거·선택지·판단 과정을 글로 남긴다.
- 핸드오프 글은 CHARTER §4대로 적는다.
- 새로 얻은 재사용 가능한 지식·절차는 `ai/OWNER_PROFILE.md` §5.3대로 플레이북으로 환류한다.
- 끝나면 이 문서의 빈틈을 다시 적어 둔다. 다음 복구자가 이 다섯 단계만으로 다시 세울 수 있어야 한다.
