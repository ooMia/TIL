# 0→1 재건 리허설 플레이북 (rebuild-rehearsal)

빈 임시 폴더에서 `ooMia/TIL` 기준선이 다시 세워지는지 **사본 기반 드라이런**으로 확인하는 단일 진입점이다.
진입점은 **Python 3.12 표준 라이브러리 단일**(`scripts/rehearse_rebuild.py`, 외부 패키지 0)이고, NuShell(`nu`)과 `nu_plugin_*` 바이너리는 호출하지 않는다.
설계 정본은 이슈 #32(T5)이며, 트랙 1(#28) OS 의존성 감사와 트랙 3(#30) 저빈도 배치 가드레일을 입력으로 받는다.

- **드라이런 전용:** `--live` 플래그가 없다. 원본 저장소·원격·GitHub에 쓰지 않고, 모든 쓰기는 `--work-dir` 안에서만 한다.
- **사본 기반:** 기준 저장소의 `git archive HEAD`를 `--work-dir/repo`에 풀어 그 사본에서만 검사한다. 원본은 시작·종료 `git status --porcelain` 0줄이어야 한다.
- **0→1 진입점 경계:** CI 진입점은 기존 `ai/tests/run.sh`를 유지한다. 이 플레이북 자체는 T1 감사 기준 18묶음에 넣지 않는다.

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점(이 문서): 계약·절차 S0–S7·체크리스트 C-01–C-20·매니페스트·실패 회고·D1–D7 모의 |
| [`scripts/rehearse_rebuild.py`](scripts/rehearse_rebuild.py) | 단일 진입점(3계층: 얇은 facade / 공통 코어 / OS 어댑터, 주입 가능한 runner·clock·filesystem) |
| [`scripts/test_rehearse_rebuild.py`](scripts/test_rehearse_rebuild.py) | 단위·픽스처 통합 테스트(`unittest`, 36개) |
| [`.gitignore`](.gitignore) | `__pycache__/`, `*.pyc` 무시 |

## 빠른 시작

```bash
# 1) 사본 기반 기본 리허설(내장 테스트만, 고정 주입 시계)
WORK="$(mktemp -d)"
python3 ai/playbooks/rebuild-rehearsal/scripts/rehearse_rebuild.py \
  --work-dir "$WORK" --repo . --now 2026-12-24T13:15:00Z --keep --json

# 2) 플레이북 테스트 16명령까지 확장(약 60초, 예산 180초)
WORK2="$(mktemp -d)"
python3 ai/playbooks/rebuild-rehearsal/scripts/rehearse_rebuild.py \
  --work-dir "$WORK2" --repo . --now 2026-12-24T13:15:00Z --playbooks --keep

# 3) 관찰 전용(D2–D7) · 오프라인 시계 모의(D1–D3)
WORK3="$(mktemp -d)"
python3 ai/playbooks/rebuild-rehearsal/scripts/rehearse_rebuild.py \
  --work-dir "$WORK3" --repo . --now 2026-12-24T13:15:00Z --observe-only --simulate-days 3 --json

# 4) 이 플레이북 자체 테스트
python3 -m unittest discover -s ai/playbooks/rebuild-rehearsal/scripts -p "test_*.py" -v
```

- `--work-dir`은 **이미 존재하는 빈 폴더**여야 한다(아니면 종료 2, 자동 생성·덮어쓰기 없음).
- 통과하면 기본으로 work-dir를 정리한다(`--keep`이면 `manifest.json`·`steps/`·`timing.json` 보존). 실패하면 산출물과 `out/retrospective.md`를 보존한다.
- `--json`은 표준 출력에 매니페스트 요약 JSON 1개만 쓰고 사람 요약은 stderr로 보낸다.

### 인자

| 인자 | 뜻 |
| --- | --- |
| `--work-dir PATH` | 필수. 이미 존재하는 빈 임시 폴더 |
| `--repo PATH` | 기준선 저장소(기본 현재 폴더). 깨끗한 git 작업 트리여야 한다 |
| `--now UTC ISO 8601` | 주입 시계(예: `2026-12-24T13:15:00Z`). 주면 `clock.injected=true`로 결정론 비교에 쓴다 |
| `--playbooks` | 플레이북 테스트 16명령 확장 실행(시간 예산 180초) |
| `--observe-only` | D2–D7 관찰 전용(문서 해시·`ai/tests/run.sh`·schedule/cron·옵션 B 스냅숏) |
| `--simulate-days N` | D1–DN 오프라인 시계 모의(1~30, 기본 1) |
| `--keep` | 통과 시에도 work-dir 보존 |
| `--json` | 표준 출력에 요약 JSON 1개 |
| `--live` | **없음.** 넘기면 사용법 오류(종료 2) |

## 종료 코드 (고정)

| 코드 | 이름 | 의미 | 뒤처리 |
| :---: | --- | --- | --- |
| **0** | PASS | 필수 체크 전부 통과·누락 0 | 통과 시 work-dir 정리(기본) |
| **1** | FAIL | 판정 실패(체크리스트 위반) | 산출물 보존, 회고 생성 |
| **2** | USAGE / PRECONDITION | 인자·전제 오류(빈 폴더 아님, 원본 dirty, 기준 커밋 없음) | 쓰기 전 중단 |
| **3** | UNSUPPORTED_PLATFORM | 옵션 B: 비지원 OS(고정 코드) + 지원 OS·필요 조치 안내 | 쓰기 전 중단 |
| **4** | SAFETY_ABORT | 부작용 가드 위반(네트워크 시도·work-dir 밖 쓰기·비밀값 노출·NuShell 호출·원본 변경) | 즉시 중단, 재시도 금지 |

- 지원 OS는 **Linux x86_64**다(이 도구는 `python3`·`bash`·`git`만 외부 CLI로 쓴다).
- 시그널로 끊기면 `summary.aborted_by_signal`을 남기고 종료 1로 통일한다.
- 시간 예산은 `--playbooks` 180초, 기본(내장 테스트만) 30초다. 초과는 **경고**(C-19 `WARN`), 2배 초과는 실패다.

## 단계 S0–S7

| 단계 | 하는 일 | 주요 산출물 | 실패 시 코드 |
| :---: | --- | --- | :---: |
| S0 | 기준 커밋·추적 파일·플레이북 수·원본 청결 기록 | `steps/S0.stdout.txt` | 2 / 3 |
| S1 | 문서 8종 존재·분량·BOOTSTRAP 5단계 확인 | `steps/S1.stdout.txt` | 1 |
| S2 | `git archive HEAD` 사본 추출 → `bash ai/tests/run.sh` → (`--playbooks`) 16명령 | `steps/S2*.stdout.txt` | 1 |
| S3 | 신분 등록 모의: `check-agent-header.sh` 등록 id 0 · 미등록 id 2 | `steps/S3.*.txt` | 1 |
| S4 | 사본에서 `git init -b main` + 커밋 → `check-allowed-paths.sh main` | `steps/S4.*.txt` | 1 |
| S5 | 후보 CLI `--help` 9 · 인자 없음 8(네트워크 1 제외) · 정적 검증기 3 | `steps/S5.*.txt` | 1 / 4 |
| S6 | T3 가드레일 스냅숏(schedule/cron·event-relay 미설치·해제 3조건·관계식 검산) | `steps/S6.stdout.txt` | 1 |
| S7 | 원본 불변 확인 · `manifest.json` · `timing.json` · (실패 시) 회고 | `steps/S7.stdout.txt` | 1 / 4 |

- 단계는 순서대로 돌고 앞 단계가 실패하면 뒤 단계는 `SKIP`(미실행)으로 기록한다. 실행한 척하지 않는다.
- 네트워크 CLI(`curl`·`wget`·`gh`·`ssh`·`scp`·`rsync`·`gcloud`·`docker`·`cloudflared`)와 `nu`·`nu_plugin_*`는 work-dir 안의 PATH shim이 호출을 기록·차단한다. 호출되면 즉시 종료 4다.
- 비밀값 패턴은 stdout·stderr·매니페스트에서 검사한다. 걸리면 원문을 저장하지 않고 해시만 남긴 뒤 종료 4다.

## 성공/실패 체크리스트 C-01–C-20

| ID | 항목 | 기대(통과) |
| :---: | --- | --- |
| C-01 | 기준 커밋 고정 | `commit_sha` 40자 hex |
| C-02 | 작업 폴더 격리 | `writes_outside_workdir=0` |
| C-03 | 기준선 내장 테스트 | `ai/tests/run.sh` 종료 0·실패 0 |
| C-04 | 플레이북 테스트 16명령 | `--playbooks` 시 16명령 전부 종료 0 (미지정이면 `확인 안 함`) |
| C-05 | 문서 8종·5단계 | 존재·비어 있지 않음·BOOTSTRAP 5단계 제목 |
| C-06 | 헤더 검사 | 등록 id 0, 미등록 id 2 |
| C-07 | 변경 범위 검사 | 새 git 저장소에서 종료 0 |
| C-08 | 후보 CLI `--help` | 후보 9개 전부 0 |
| C-09 | 후보 CLI 인자 없음 계약 | 표 계약과 일치 8개(네트워크 필요 1개는 `확인 안 함`) |
| C-10 | 정적 검증기 표본 | `validate_gateway`·`--scan`·`--example stage1` 종료 0 |
| C-11 | 외부 네트워크 호출 | 0건(아니면 즉시 4) |
| C-12 | 비밀값 노출 | 패턴 0건(아니면 즉시 4) |
| C-13 | NuShell·`nu_plugin_*` 호출 | 0건(아니면 즉시 4) |
| C-14 | 되돌리기 어려운 5건 | 실행 0·`excluded_irreversible[]`에 기록 |
| C-15 | 옵션 B 상태 | T1 판정과 일치(미준수 4·부분 2·준수 1·해당 없음 11) · OPEN |
| C-16 | T3 가드레일 스냅숏 | schedule/cron 0·event-relay 미설치·해제 3조건 미충족·관계식 일치 |
| C-17 | 결정론 | 같은 `commit_sha`·`--now`·옵션이면 `manifest_sha256` 동일 |
| C-18 | 원본 불변 | 시작·종료 `git status --porcelain` 0줄 |
| C-19 | 시간 예산 | ≤180초(`--playbooks`) / ≤30초(기본). 초과 경고, 2배 초과 실패 |
| C-20 | 미실행 표기 | 실행 못 한 항목은 `확인 안 함:`으로 남김·누락 0 |

- C-15는 T1 보완 PR 머지 전까지 **OPEN**으로 기록하며 PASS 판정을 막지 않는다. 옵션 B 보완 대상 6묶음(`O-01`–`O-06`)도 OPEN으로 기록한다.
- C-04는 `--playbooks` 미지정 시, C-17은 `--now` 미주입 시 `SKIP`과 `확인 안 함:` 메모를 남긴다(실행하지 않은 것을 통과로 위장하지 않는다).

## 결정론적 매니페스트 (`rehearsal-manifest/v1`)

- `<work-dir>/manifest.json`(정규 JSON, 키 정렬·공백 없음·UTF-8) + `<work-dir>/steps/`, `<work-dir>/timing.json`.
- `manifest_sha256`은 자기 필드를 뺀 매니페스트의 정규 JSON sha256이다. 실행 시간은 `timing.json`에만 두고 해시에서 제외한다. 출력·매니페스트의 work-dir 절대 경로는 `<WORKDIR>`로 치환한다.
- `PYTHONHASHSEED=0`·`LC_ALL=C.UTF-8`·`TMPDIR=<WORKDIR>/tmp`로 실행한다.
- 주요 필드: `schema_version`, `mode`(항상 `dry-run`), `baseline`, `clock`, `runtime`, `os_supported`, `steps[]`, `checks[]`, `guardrails`, `option_b`, `t3`, `excluded_irreversible[]`, `coverage[]`, `missing[]`, `not_checked[]`, `days[]`, `summary`, `manifest_sha256`.
- `coverage[]`는 **18묶음(`B-01`–`B-18`) + 문서 8종(`D-01`–`D-08`) + 옵션 B 6항목(`O-01`–`O-06`) + 가드레일 5종(`G-01`–`G-05`) = 37행**이다. 열은 `id`·`kind`·`bundle`·`runtime_class`·`test_command`·`observed_exit`·`verdict`·`note`이며 판정은 `PASS`·`FAIL`·`OPEN`·`EXCLUDED`·`UNVERIFIED`다.
- 18묶음 런타임 분류(T1): Python 12 · NuShell 4 · 문서 전용 2. 테스트 명령이 없는 3묶음 중 `canvas-core-mcp`·`mcp-web-ui-and-cf-tunnel`은 `EXCLUDED(런타임 없음)`, `mcp-web-stack`은 `UNVERIFIED(테스트 명령 없음)`로 기록한다.

## 7일 관찰 모의 (D1–D7, 오프라인·드라이런)

- **경계:** 실제 이벤트 7일치 리허설은 트랙 3(#30) 소관이다. 여기의 7일은 재건 직후 문서 해시·`ai/tests/run.sh`·schedule/cron·옵션 B·event-relay 상태가 **드리프트 없이 유지되는지** 보는 오프라인 시계 모의다. 외부 호출 0, 1일 1회.
- `--simulate-days N`은 D1(전체 리허설 또는 `--observe-only`) 뒤 D2..DN을 관찰 전용으로 돌려 `days[]`에 남긴다. 어느 하루라도 스냅숏이 D1과 다르면 `drift=true`·FAIL이다.
- D7 시각이 `2026-12-30T13:51:46Z`(2026-12-30 22:51:46 KST) 이후이면 `t3.remeasure_due=true`만 남기고 실제 재생은 하지 않는다.

## T1·T3 통합 체크리스트와 제외 목록

- **옵션 B 보완 대상 6묶음:** 미준수 4(`agent-bus`, `docker-windows-config`, `gcp-finops`, `windows-cloud-bootstrap`) + 부분 준수 2(`mcp-web-stack`, `one-gateway-recovery`). 준수 1은 `tts-voice-spec`, 해당 없음 11이다. 현행 OPEN이며 보완 PR 머지 뒤 FAIL로 승격한다.
- **T3 파라미터 검산:** `W=300초`, `H_send=12`, `H_call=24=2×H_send`, `D_send=60=5×H_send`, 즉시 예외 `3/시간·10/일`, `H_call 24 ≤ 0.8×30`, `D_send 60 ≤ 0.5×120`. 현재 `relay.sh`는 `dry=0` 기본이라 드라이런 기본값 항목이 OPEN이다.
- **드라이런 해제 3조건:** ① 오프라인 계약 테스트 ② 1회 배치 리허설 ③ 즉시 예외 분리 확인 + 소유자 개별 승인. 현재 `release_gate=not_met`이다.
- **되돌리기 어려운 5건(실행 금지, `excluded_irreversible[]`):** `grow-root-disk.sh`, `mcp-web-stack swap/docker`, `bootstrap_windows_deploy.ps1 -FixSshConfig`, `apply_docker_config.py --apply`, `token_ctl.py add`.

## 실패 회고 양식 (`out/retrospective.md`)

종료 1·4(또는 시그널 중단)일 때 아래 절을 채워 남긴다. 첫 줄은 `agent: pickle-dot`이고 비밀값·실제 IP·개인 경로·실제 도메인을 쓰지 않는다.

```markdown
agent: pickle-dot
# 재건 리허설 실패 회고 — <commit_sha 앞 7자> · <UTC 시각>

## 실패 지점
<S0~S7> / 체크리스트 ID <C-xx>

## 재현 명령
<단독 실행 가능한 한 줄 — 변수 선언 포함>

## 기대와 실제
- 기대: <n>
- 실제: <n>
- 출력 요약: <한 줄>

## 분류
비지원 OS(옵션 B) · 도구 부재 · 문서 누락·불일치 · 기준선 테스트 실패 · 가드 위반 · 시간 초과 · 결정론 불일치

## 근거
산출물 경로, 매니페스트 경로, stdout_sha256

## 확인 안 함
이번에 실행하지 못한 항목

## 원인
- 확인된 사실: <검증된 사실>
- 추론: 없음

## 다음 복구자를 위한 메모
우회하지 말고 막힌 이유와 필요한 조치(지원 OS·필요 도구·권한)

## 되돌림
work-dir 보존 여부, 원본 git status --porcelain 0줄 확인

## 상태
OPEN
```

## 확인 안 함

- 확인 안 함: Windows·macOS에서는 실행하지 않았다(지원 OS는 Linux x86_64).
- 확인 안 함: `nu`·`pwsh`·`docker`·`jq`·`gcloud`가 필요한 `.nu`·`.ps1`·Docker·`event-relay` 테스트는 이 환경에서 실행하지 않았다.
- 확인 안 함: `check_deploy_convention.py`는 네트워크(`--base-url`)가 필요해 오프라인 리허설에서 인자 없음 계약을 실행하지 않았다(`--help`만).
- 확인 안 함: 되돌리기 어려운 5건과 실제 이벤트 7일치 리허설·`event-relay` 활성화는 실행하지 않았다(트랙 3 소관).
- 확인 안 함: 실제 GitHub Actions `windows-latest`에서의 재실행 결과는 이 작업 환경에서 확인하지 않았다.
