# 01 · GitHub Actions 증빙: `commit SHA + Run URL`로 검증 근거 제출하기

**목표**: 이슈·PR에서 "로컬에서 통과했다"는 주장 대신, 누구나 열어 보고 다시 실행할 수 있는 **`commit SHA + GitHub Actions Run URL`**(필요하면 Evidence Envelope 영수증까지)을 검증 근거로 제출한다.

이 모듈은 현재 저장소의 `.github/workflows/til-verify.yaml` 패턴을 그대로 재사용하는 방법을 다룬다.

---

## 1. 왜 Actions인가

- GitHub-hosted 러너는 1-CPU 러너를 제외하면 **작업(job)마다 새 가상 머신**에서 시작한다. 공개 저장소에서 표준 GitHub-hosted 러너 사용은 **무료·무제한**이다([GitHub Docs: GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners), [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).
- 실행한 커밋, 종료 코드, 전체 로그, 아티팩트가 `https://github.com/<owner>/<repo>/actions/runs/<run_id>` URL로 남는다.
- 검증자는 "말"이 아니라 그 URL의 `head_sha`·이벤트·로그를 본다.
- 공용 MCP VM(예: 현재 `one-gateway` 같은 서비스 VM)에는 테스트를 돌리지 않는다. 그 VM의 시크릿·서비스와 실행 코드를 섞지 않는다는 원칙은 [README](README.md)·[02 모듈](02-safe-sandbox-execution.md)과 같다.

---

## 2. 현재 `til-verify` 워크플로 패턴 (재사용 대상)

`.github/workflows/til-verify.yaml`이 v2 `ooMia/TIL`의 검증 근거 원형이다. 주요 패턴:

| 패턴 | 내용 | 왜 필요한가 |
| --- | --- | --- |
| 트리거 | `push`(`main`), `pull_request`(`opened`, `ready_for_review`, `labeled`, `reopened`) | PR 생성·Draft→Ready·reopen·`ci:run` 라벨 때 한 번 실행한다(`synchronize` 제외로 커밋마다 Actions를 돌리지 않아 사용량을 아낀다) |
| 수동 재검증 | `ci:run` 라벨을 붙이면 `labeled` 이벤트로 실행하고, 뒤 `cleanup-label` job이 라벨을 제거한다 | 워크플로 파일을 바꾸지 않고 최신 커밋을 한 번 다시 검증한다 |
| 초안 제외 | `if` 조건이 `!draft`이며 `opened`/`ready_for_review`/`reopened`/`labeled(ci:run)`일 때만 job을 실행한다 | Draft 상태에서는 실행하지 않는다 |
| 최소 권한 | `permissions: contents: read` | 러너가 저장소를 읽기만 하고 토큰으로 쓰지 못하게 한다 |
| 동시성 | `concurrency.group: til-verify-<PR번호\|ref>-run`(Draft·무관 라벨 이벤트는 `ignored`), 비-Draft PR 이벤트는 `cancel-in-progress` | 무관한 라벨·Draft 이벤트가 실행 중인 유효한 CI를 취소하지 않게 한다 |
| 시간 제한 | `timeout-minutes: 10` | 멈춘 실행이 러너를 오래 붙잡지 않게 한다 |
| OS 매트릭스 | `ubuntu-latest`, `windows-latest`(`fail-fast: false`) | 줄바꿈(CRLF)·셸 차이까지 본다 |
| 체크아웃 최소화 | `actions/checkout@v6`, `sparse-checkout: ai`, `persist-credentials: false` | 필요한 경로만 받고, 자격 증명을 작업 뒤에 남기지 않는다 |
| 결과 보고 | `bash ai/tests/run.sh 2>&1 \| tee "$RUNNER_TEMP/run.log"`, `rc=${PIPESTATUS[0]}`로 종료 코드를 보존하고 `$GITHUB_STEP_SUMMARY`에 결과·종료 코드를 적는다 | 파이프(`tee`) 때문에 종료 코드가 0으로 덮이지 않게 원래 종료 코드를 `exit`한다 |

- **v1 기록:** v1 `ai-tests.yaml`은 `workflow_dispatch`(`ref`·`sha` 입력)로 승인 커밋을 고정하고 push 3-OS(macOS 포함) 매트릭스·`concurrency.group: ai-tests-…`·Windows `core.autocrlf false` 설정을 썼다. v2 `til-verify.yaml`은 이 구조를 쓰지 않는다.

### ⚠ `pull_request`의 `GITHUB_SHA`는 PR 머리 커밋이 아니다

공식 문서 기준으로 `pull_request` 이벤트에서 `GITHUB_SHA`와 체크아웃 기본값은 **PR 병합 브랜치의 마지막 병합 커밋**(`refs/pull/<번호>/merge`)이다. PR 머리 커밋은 `github.event.pull_request.head.sha`다([GitHub Docs · Events that trigger workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows), [Variables](https://docs.github.com/en/actions/reference/workflows-and-actions/variables)).

그래서 Evidence Envelope의 `commit_sha`를 인용할 때는:

- PR 코멘트에서 "검증한 커밋"은 **PR head SHA**(`gh pr view <번호> --json headRefOid`)를 적는다.
- 그 실행의 Run URL을 함께 붙이고, 검증자는 Run 페이지의 `head_sha`·체크아웃 결과와 PR head SHA의 관계를 확인한다.
- 수동 재검증은 v2 `til-verify`에서 `ci:run` 라벨을 붙여 해당 PR의 최신 커밋에서 1회 실행한다(`ref`·`sha` 입력 없음). 커밋 SHA는 `git rev-parse HEAD`로 확인한 40자 SHA-1이 기준이며, `evidence.py`는 40자와 64자 SHA를 모두 허용한다(v1 `ai-tests.yaml`의 `workflow_dispatch` `ref`·`sha` 입력은 v1 기록이다).

---

## 3. 로컬 주장 → CI 증빙으로 바꾸는 절차

1. **커밋을 먼저 고정한다.** 작업 트리 변경을 커밋하고 PR 브랜치에 push한다. 검증 근거는 커밋된 내용 기준이어야 한다(커밋 안 된 로컬 수정 결과는 증빙이 아니다).
2. **워크플로가 그 커밋에서 돌았는지 확인한다.**
   ```bash
   gh run list -R ooMia/TIL --commit "$(git rev-parse HEAD)" \
     --json databaseId,name,status,conclusion,url,headSha
   gh run view <run_id> -R ooMia/TIL --json url,headSha,event,conclusion
   ```
3. **Run URL을 근거로 적는다.** PR/이슈에는 `commit_sha` + `run_url` (+ `exit_code`, `command`, `til-verify` 매트릭스 결과)을 적는다.
4. **Evidence Envelope 영수증을 함께 남긴다(선택이지만 권장).** 워크플로 단계 안에서 `evidence.py record`로 영수증을 만들고 아티팩트로 올린다. Actions 안에서는 `GITHUB_ACTIONS`, `GITHUB_SERVER_URL`, `GITHUB_REPOSITORY`, `GITHUB_RUN_ID`, `GITHUB_SHA`로 `run_url`·`commit_sha`가 자동으로 채워져 `verified_tier: "ci-run"`이 된다.
5. **종료 코드 0을 확인한다.** 실패·취소·대기 중인 실행은 성공 근거가 아니다. `exit_code != 0`이면 실패를 그대로 적고 원인을 적는다.
6. **로컬에서만 확인한 것은 "미검증 로컬"이라고 적는다.** 예: "미검증 로컬 실행(unverified-local) — `python3 -m unittest` 종료 코드 0, 공개 Run URL 없음". 공개 Run URL이 없으면 검증 근거로 제출하지 않는다.

---

## 4. 재사용법: 워크플로에 테스트 단계 붙이기

> ⚠ `.github/workflows/`는 `ai/` 밖이라 에이전트 수정 허용 경로(§7)가 아니다. 아래는 **리포 주인 결정이 필요한 제안**이다. 이 플레이북 PR은 워크플로 파일을 바꾸지 않았다.

현재 `til-verify`는 `ai/tests/run.sh`만 실행하므로, 새 Python 테스트(예: `ai/playbooks/verifiable-evidence/scripts/test_evidence.py`)는 CI가 자동으로 돌리지 않는다. 붙이려면 다음 중 하나를 리포 주인이 정한다.

### 안 A — `til-verify`에 단계 추가 (최소 변경)

기존 `til-verify.yaml`의 `ai/tests/run.sh` 단계 뒤에 OS 매트릭스 공통으로 한 단계를 더한다.

```yaml
      - name: verifiable-evidence 테스트
        run: |
          {
            echo "### verifiable-evidence (${{ matrix.os }})"
          } >> "$GITHUB_STEP_SUMMARY"
          set +e
          python3 ai/playbooks/verifiable-evidence/scripts/test_evidence.py 2>&1 | tee evidence-test.log
          rc=${PIPESTATUS[0]}
          echo "- 결과: $(tail -1 evidence-test.log), 종료 코드 $rc" >> "$GITHUB_STEP_SUMMARY"
          exit "$rc"
```

- `windows-latest`에서 `python3` 명령이 있는지는 러너 이미지에 따라 다를 수 있다. 확실하게 하려면 `python`을 쓰거나 `actions/setup-python`(전체 커밋 SHA 고정) 단계를 둔다. `til-verify`처럼 `shell: bash` 기본값이라 `PIPESTATUS`가 동작한다.
- `python3`이 확실한 환경에서만 `python3`, 아니면 `python`으로 맞춘다.

### 안 B — 별도 워크플로 `verifiable-evidence.yaml` (독립 실행)

`til-verify`와 같은 보안 기본값(`permissions: contents: read`, `persist-credentials: false`, `timeout-minutes`, `concurrency`)을 복사해 별도 파일로 둔다. 플레이북별 테스트를 따로 돌리고 싶을 때 쓴다.

### 안 C — 현재 유지(문서만)

워크플로를 바꾸지 않고, PR 작성자가 로컬 실행 결과를 "미검증 로컬"로 적고 `til-verify`의 `run.sh` 통과만 CI 근거로 쓴다. 이 플레이북 PR이 취한 방식이다.

---

## 5. Actions 안에서 영수증 만들기 (예시)

```yaml
      - name: Evidence Envelope 기록
        run: |
          python3 ai/playbooks/verifiable-evidence/scripts/evidence.py record \
            --out evidence.json --echo \
            -- python3 ai/playbooks/verifiable-evidence/scripts/test_evidence.py \
            > evidence-stdout.log 2> evidence-stderr.log

      - name: 영수증 검증
        run: |
          python3 ai/playbooks/verifiable-evidence/scripts/evidence.py validate evidence.json \
            --stdout-log evidence-stdout.log --stderr-log evidence-stderr.log --require-verified
```

- `--echo`로 실행한 명령의 원본 출력을 남기고 파일로 리디렉션해야 §6의 해시 대조(`--stdout-log`·`--stderr-log`)가 된다. 아티팩트로 올릴 때는 `evidence.json`과 두 로그 파일을 함께 올린다.
- Actions 환경에서는 `evidence.py`가 `GITHUB_ACTIONS=true` 등 표준 환경변수로 `run_url`을 자동으로 채운다. `commit_sha`는 실제 체크아웃된 `git rev-parse HEAD`를 먼저 쓰고, git이 없을 때만 `GITHUB_SHA`를 쓴다. `run_url`은 `https://github.com/<GITHUB_REPOSITORY>/actions/runs/<GITHUB_RUN_ID>` 형태다.
- `pull_request` 이벤트에서 `GITHUB_SHA`는 병합 커밋 SHA이므로, PR head SHA 기준으로 남기고 싶으면 `--commit-sha "${{ github.event.pull_request.head.sha }}"`처럼 명시한다.
- 영수증과 로그 파일을 오래 보관하려면 아티팩트 업로드 단계를 둔다(`actions/upload-artifact`는 전체 커밋 SHA 고정 권장 — [GitHub Docs · Secure use reference](https://docs.github.com/en/actions/reference/security/secure-use)).

---

## 6. 검증자가 재확인하는 절차

1. **Run URL을 연다.** `https://github.com/ooMia/TIL/actions/runs/<run_id>` — 페이지의 이벤트·브랜치·커밋 SHA(`head_sha`)를 확인한다.
2. **커밋을 대조한다.** PR 코멘트의 `commit_sha`가 PR head SHA(`gh pr view <번호> --json headRefOid`)와 맞는지, `pull_request` 이벤트라면 병합 커밋과의 관계가 설명돼 있는지 본다.
3. **로그·요약을 본다.** 해당 job의 테스트 단계와 `$GITHUB_STEP_SUMMARY`의 결과(통과·실패 수, 종료 코드)를 확인한다. 실패·취소·대기·결과 없음은 성공이 아니다.
4. **같은 커밋에서 최소 한 번은 다시 돌려본다(선택).**
   ```bash
   git switch --detach <commit_sha>
   python3 ai/playbooks/verifiable-evidence/scripts/test_evidence.py
   ```
   `evidence.py validate <영수증> --stdout-log <보관한 원본 stdout 로그> --stderr-log <보관한 원본 stderr 로그> --require-verified`로 등급(`ci-run`)과 해시 일치를 확인한다.
5. **영수증이 없으면** PR 코멘트의 `command`·`exit_code`·Run URL만으로 판단하고, 로컬 주장만 있는 부분은 근거가 아닌 참고로 취급한다.

---

## 7. 흔한 함정

| 함정 | 결과 | 대신 |
| --- | --- | --- |
| 로컬에서만 돌리고 "검증 완료"라고 씀 | 재현 불가한 자기 주장 | Run URL을 붙이거나 "미검증 로컬(unverified-local)"로 표시 |
| `run_url`을 지어내거나 다른 커밋의 Run을 붙임 | 검증자가 `head_sha`·로그 불일치를 발견 | PR head SHA에서 실제로 돈 Run만 인용 |
| `pull_request`의 `GITHUB_SHA`를 PR head SHA로 착각 | 엉뚱한 커밋을 검증 근거로 인용 | `github.event.pull_request.head.sha`와 Run 페이지 `head_sha`를 구분 |
| `permissions: write-all` 또는 `persist-credentials: true` | 러너·뒷단계에 쓰기 토큰이 노출 | `permissions: contents: read`, `persist-credentials: false` |
| `pull_request_target`에서 PR 코드 체크아웃·실행 | 포크 PR 코드에 저장소 시크릿 권한이 붙음 | `pull_request` 사용, 신뢰 경계 확인([Secure use reference](https://docs.github.com/en/actions/reference/security/secure-use)) |
| 태그된 서드파티 액션을 그대로 사용 | 태그 이동 시 공급망 침해 | 전체 커밋 SHA로 고정 |
| `bash script \| tee log` 뒤 종료 코드를 잃음 | 실패가 통과로 보임 | `rc=${PIPESTATUS[0]}` 후 `exit "$rc"` (`til-verify` 패턴) |

---

## 8. 이 문서의 확인 범위

- `til-verify.yaml` 패턴과 명령은 이 저장소의 현재 파일을 읽어 정리했다.
- GitHub-hosted 러너의 일회성 VM·공개 저장소 무료, `pull_request`의 `GITHUB_SHA` 의미는 GitHub 공식 문서에서 확인했다.
- 새 워크플로 YAML 예시는 **실제로 이 저장소 CI에 추가해 실행해 보지 않았다**(허용 경로 밖). 문법은 공식 `workflow-syntax` 문서 기준이며, 붙일 때는 PR에서 실제 Run URL로 검증한다.
