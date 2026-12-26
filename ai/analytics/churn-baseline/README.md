# churn-baseline — 정돈 작업의 커밋 빈도 기준선 (Hot / Cold / append-only)

`ai/analytics/churn-baseline/churn_baseline.py`는 저장소 전체에 `git log` 를 **한 번만** 실행해 파일별 수정 이력을 집계하고, 정돈(분리·슬림화) 작업의 시작점이 되는 인사이트를 Markdown 또는 JSON 으로 출력한다. CI 에서 수정의 valid/invalid 를 판정하는 검증기가 아니라, 지금처럼 정돈 작업을 할 때 참조해서 시작할 **기준선**이다(리포 주인 지침, 2026-12-26).

## 구성

| 파일 | 하는 일 |
| --- | --- |
| `churn_baseline.py` | CLI. `git log` 1회(`--numstat`) + `git ls-tree` 1회로 파일별 통계와 Hot / Cold / append-only 분류, 트리거 경로 일치 수를 낸다 |
| `tests/test_churn_baseline.py` | 단위 시험. 임시 git 저장소를 만들어 네트워크 없이 돈다 |

## 사용법

```bash
# 도움말
python3 ai/analytics/churn-baseline/churn_baseline.py --help

# 기본: HEAD, --scope ai, --hot-min 4, --top 10, Markdown
python3 ai/analytics/churn-baseline/churn_baseline.py

# 기준 브랜치·임계값·표 행 수 지정
python3 ai/analytics/churn-baseline/churn_baseline.py --rev origin/main --hot-min 4 --top 15

# JSON 으로 받기(다른 스크립트·비교용)
python3 ai/analytics/churn-baseline/churn_baseline.py --json > baseline.json

# 트리거 대상 경로 표만 보기
python3 ai/analytics/churn-baseline/churn_baseline.py --trigger-paths

# 단위 시험
python3 -m unittest discover -s ai/analytics/churn-baseline/tests -v
```

| 옵션 | 기본값 | 뜻 |
| --- | --- | --- |
| `--rev` | `HEAD` | 분석할 커밋·범위 |
| `--scope PATHSPEC` | `ai` | 분석 경로 pathspec(여러 번 지정 가능). `ai` 밖은 보지 않는다 |
| `--since YYYY-MM-DD` | 없음 | git `--since` 로 최근 창만 본다 |
| `--hot-min N` | `4` | Hot 후보 최소 수정 커밋 수(2 이상) |
| `--top N` | `10` | 표에 나열할 최대 행 수 |
| `--json` | 꺼짐 | Markdown 대신 JSON 출력 |
| `--trigger-paths` | 꺼짐 | 트리거 대상 경로 표만 출력 |

종료 코드: `0` 성공, `2` 사용법 오류, `3` git 조회 실패(대상 커밋 없음·git 저장소 아님 등).

## 지표 정의

- **commits** — 그 파일이 등장한 (머지 제외) 커밋 수. `created`/`last_modified` 는 등장 커밋의 작성일(`--date=short`) 최소·최대.
- **+/−**, **rewrite 커밋** — `--numstat` 합계와 삭제 줄이 1줄 이상인 커밋 수. `del 비율 = deletions / (additions + deletions)`.
- **Hot 후보** — `commits >= --hot-min` 이고 `append-only` 예외가 아닌 파일(HEAD 에 존재).
- **`append-only` 예외** — `commits >= 2` 이고 `deletions == 0` 인 "단순 추가형" 파일. Hot 분리 대상에서 뺀다.
- **Cold 후보** — 생성 뒤 한 번도 수정되지 않은 파일(`commits == 1`, HEAD 에 존재).
- **트리거 대상 경로** — 아래 표의 패턴에 맞는 파일이 바뀌면 정돈 작업에서 이 기준선을 다시 본다.

## 트리거 대상 경로

"어떤 수정을 보고 이 기준선을 다시 보는가"를 경로로 못 박는다(`churn_baseline.py` 의 `TRIGGER_PATHS`). 리포트의 "트리거 대상 경로" 절과 `--trigger-paths` 가 같은 표를 출력한다.

| 경로 패턴 | 트리거 이유 |
| --- | --- |
| `ai/*.md` | 운영 규칙·판단 기준 문서 — 규칙 본문과 날짜 박힌 상태가 섞이면 Hot 이 된다 |
| `ai/playbooks/*/README.md` | 플레이북 진입점 — 실측·상태 표가 본문에 섞이는지 본다 |
| `ai/playbooks/*/MEASUREMENTS.md` | 실측 기준선 — 날짜가 박힌 수치만 갱신되어야 한다 |
| `ai/agents/*.md` | 에이전트 등록부 — 헤더·동작 규칙이 자주 바뀌는지 본다 |
| `ai/skills/*/SKILL.md` | 스킬 후보 — 지혜 추출 대상 |
| `ai/analytics/**` | 분석 도구 |
| `ai/automation/**` | 자동화·가드레일 |
| `ai/tests/**` | 계약·회귀 테스트 |

- **언제 돌리나:** 정돈·분리 PR 을 열기 전에 `--rev origin/main`으로 1회 돌려 수치를 PR 본문에 붙인다. 위 경로를 고치는 PR 이 `--hot-min` 이상의 Hot 후보를 남기거나 실측/상태 표를 다시 섞으면 그 PR 에서 분리를 검토한다.
- **CI 연결은 하지 않는다:** 판정기(통과/실패)가 아니라 인사이트가 목적이다(이슈 #44). 필요하면 `til-verify` 나 주기 실행에 붙이는 안을 별도로 정한다.

## 기준선 (2026-12-26 07:0x KST, `origin/main` `d52c992`, `--scope ai`)

| 항목 | 결과 |
| --- | ---: |
| 커밋(머지 제외) | 32 |
| 분석 파일 | 249 (HEAD 존재 247, 삭제 2) |
| Hot 후보 (`commits >= 4`) | 14 |
| `append-only` 예외 | 15 |
| Cold 후보 (`commits == 1`) | 144 |
| Hot 상위 7 | `ai/playbooks/agent-bus/README.md` 9 · `ai/INDEX.md` 7 · `ai/CHARTER.md` 6 · `ai/COLLABORATION.md` 5 · `ai/playbooks/README.md` 5 · `ai/playbooks/one-gateway-recovery/README.md` 5 · `ai/playbooks/tts-edge-rollout/README.md` 5 |

## `legacy` 보관 재검토 — 2027-01-09 이후

- 저장소 수명이 짧아 지금의 Cold 후보를 `legacy` 로 판정하지 않는다. 지우지도, 옮기지도, 태그하지도 않는다.
- **2027-01-09 이후** `--rev origin/main`으로 이 기준선을 다시 실행해 수치가 바뀐 뒤 Cold 후보의 `legacy` 보관(이동·태그) 여부를 판단한다(리포 주인 결정, 2026-12-27 · [이슈 #44](https://github.com/ooMia/TIL/issues/44)).

## 해석과 한계

- **관측 창이 짧으면 Cold 가 많다.** 2026-12-23 시드 이후 4일이라 "생성 뒤 0회 수정"은 조직적 legacy 와 "아직 손이 안 간 파일"을 구분하지 못한다. Cold 는 지우거나 `legacy` 로 옮기는 판정이 아니다.
- **참조는 보지 않는다.** 링크·테스트 참조 여부(활성 여부)는 이 스크립트의 범위 밖이다. 0회 수정 파일도 계약 테스트(`ai/tests/contracts/`)나 재건 리허설 `BUNDLES` 가 참조하면 활성이다.
- **append-only 예외는 줄 수 기준이다.** 삭제가 0줄이면 내용이 바뀌었어도 예외로 본다.
- 경로는 `-c core.quotepath=false` 와 탭 구분 `--numstat` 로 읽어 한글·공백 경로도 그대로 나온다. rename 은 `--no-renames` 로 삭제+추가로 센다.
