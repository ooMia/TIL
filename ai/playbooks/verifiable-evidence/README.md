# 검증·증빙 표준과 안전 코드 실행 플레이북 (verifiable-evidence)

에이전트가 이슈·PR에 "검증했다"고 적을 때, 그 말이 **공개적으로 다시 확인 가능한 실행 근거**가 되게 하는 표준과, 코드 실행을 안전하게 격리하는 절차를 모은 모듈형 플레이북이다.

- **핵심 원칙 1**: 검증 근거는 자기 로컬 주장이 아니라 **`commit SHA + GitHub Actions Run URL`**이다.
- **핵심 원칙 2**: CI 밖에서 어쩔 수 없이 코드를 실행할 때는 **강제 격리 체크리스트**를 모두 만족한 일회성 샌드박스에서만 실행한다. 공용 MCP VM에서는 임의 코드를 실행하지 않는다.
- **핵심 원칙 3**: 어떤 실행 결과든 **Evidence Envelope 영수증**으로 남기고, 공개 Run URL이 없는 결과는 `verified_tier: "unverified-local"`(미검증 로컬 주장)로 명확히 구분한다.
- **비밀값 0건**: 이 폴더의 예시·테스트는 가상 저장소 `example-org/example-repo`와 가상 SHA·Run ID만 쓴다. 실제 토큰·키·IP·계정은 적지 않는다.

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 진입점(이 문서): 위험 분석, 3계층 전략, Evidence Envelope 필드·판정 규칙, 빠른 시작, 모듈 링크 |
| [`01-github-actions-evidence.md`](01-github-actions-evidence.md) | CI 밖에서 **로컬 주장 대신 `commit SHA + Run URL`로 검증 근거를 제출**하는 절차, 현재 `til-verify` 워크플로 패턴 재사용법, 검증자 재확인 절차 |
| [`02-safe-sandbox-execution.md`](02-safe-sandbox-execution.md) | CI 밖 단발 검증용 **강제 격리 샌드박스 체크리스트**와 공용 MCP VM과의 물리·논리 분리 |
| [`scripts/evidence.py`](scripts/evidence.py) | Evidence Envelope 영수증 `record`/`validate` CLI (Python 3 표준 라이브러리만 사용) |
| [`scripts/test_evidence.py`](scripts/test_evidence.py) | `evidence.py` 단위·CLI 테스트(`unittest`, 24개 테스트 + 하위 사례) |
| [`.gitignore`](.gitignore) | `__pycache__/`, `*.pyc` 무시 |

## 왜 공용 MCP VM에서 임의 코드 실행을 피해야 하는가

현재 운영 중인 MCP(`mcp.example.com` = `mcp-web-stack`: 검색·크롤링·인용 검증, `canvas.example.com` = `canvas-core-mcp`: 문서 편집·검수·내보내기)에는 **임의 코드를 실행해 돌려주는 기능이 없다**. 코드 실행 MCP를 곧바로 기존 MCP VM(예: GCP `e2-small`, 2 vCPU·2 GB 메모리, 실측 가용 메모리 약 1.9 GiB)에 올리면 그 VM에 함께 떠 있는 것들이 한 번에 위험해진다.

| 같은 VM에 함께 있는 것 | 임의 코드 실행 시 위험 | 줄이는 계층 |
| --- | --- | --- |
| 서비스 토큰·Bearer 인증 값, `.env`, `cloudflared` 터널 자격, Caddy 설정 | 환경변수·파일 읽기로 **시크릿 유출** → 외부에서 MCP 엔드포인트 접근 | ① CI 러너로 옮김, ② 샌드박스에 시크릿 env 0개 |
| Docker 데몬(root), 호스트 커널·파일시스템 | 컨테이너 탈출·권한 상승 시 **호스트 침해**, 같은 호스트의 다른 컨테이너 장악 | ① 일회성 VM, ② 비루트·`--cap-drop ALL`·`no-new-privileges`·`--read-only` |
| 클라우드 메타데이터(`169.254.169.254` 등)·내부 서비스 포트 | **내부망 SSRF·메타데이터 토큰 탈취** | ① 격리 러너, ② `--network none` |
| 2 GB뿐인 메모리와 디스크 | 메모리 폭식·디스크 채우기·크립토 마이닝으로 **서비스 OOM 중단** | ① 일회성 VM, ② `--memory`·`--cpus`·`--pids-limit`·타임아웃 |
| 직접 만든 이미지·패키지 설치 | 악성 패키지·변조 이미지로 **공급망 침해**, 재현성 상실 | ① 커밋 SHA 고정, ② 이미지 digest 고정 |

> 결론: 공용 MCP VM은 **서비스가 돌아가는 곳**이지 **신뢰할 수 없는 코드를 실행하는 곳**이 아니다. 검증 실행은 ① CI 러너로, 부득이하면 ② 분리된 격리 샌드박스에서만 하고, 그 결과는 ③ Evidence Envelope로 남긴다.

## 3계층 전략

```mermaid
flowchart TD
    Q{"코드를 실행해<br/>검증 근거가 필요한가?"} -->|예| L1{"공개 재검증이<br/>필요한가?"}
    L1 -->|예 · 1순위| A["① GitHub Actions 일회성 러너<br/>commit SHA + Run URL · $0(공개 저장소)"]
    L1 -->|아니오 · CI 밖 단발 검증| B["② 격리 샌드박스 컨테이너/Wasm<br/>--network none · --read-only · 비루트 · 자원 제한 · 시크릿 0"]
    A --> C["③ Evidence Envelope 영수증<br/>verified_tier: ci-run"]
    B --> D["③ Evidence Envelope 영수증<br/>verified_tier: unverified-local"]
    Q -->|아니오| E["실행 근거를 주장하지 않는다<br/>또는 '확인 안 함'으로 표시"]
```

```text
① GitHub Actions 일회성 러너 (최우선)
   └─ 커밋 SHA 고정 → 러너 VM에서 테스트 → 공개 Run URL + 로그 영구 보관
      └─ ③ Evidence Envelope: verified_tier = "ci-run"

② 격리 샌드박스 컨테이너/Wasm (CI 밖 단발 검증만)
   └─ 공용 MCP VM과 분리 · 네트워크/쓰기/권한/자원/시크릿 차단
      └─ ③ Evidence Envelope: verified_tier = "unverified-local" (공개 Run URL 없음)

③ Evidence Envelope 영수증 표준
   └─ 모든 검증 주장을 같은 10필드 JSON으로 남기고, Run URL 유무로 신뢰 등급을 구분
```

1. **① GitHub Actions 일회성 러너 (1순위, 가장 권장)**
   - GitHub-hosted 러너는 1-CPU 러너를 빼면 **작업마다 새 가상 머신**에서 실행되고, 공개 저장소의 표준 러너 사용은 **무료·무제한**이다([GitHub Docs: GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners), [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).
   - 실행 환경·종료 코드·전체 로그가 `https://github.com/<owner>/<repo>/actions/runs/<run_id>` 공개 URL로 남아 누구나 다시 볼 수 있다. 이 저장소의 `til-verify` 워크플로가 이미 이 구조다 → [01 모듈](01-github-actions-evidence.md).
2. **② 격리 샌드박스 컨테이너/Wasm (CI 밖 단발·동적 검증만)**
   - CI에서 하기 어려운 일회성 실행은 기존 MCP VM과 분리된 환경에서 `--network none`, `--read-only`, 비루트, `--memory`/`--cpus`/`--pids-limit`, 타임아웃, 시크릿 env 0개를 **모두** 강제한다 → [02 모듈](02-safe-sandbox-execution.md).
3. **③ Evidence Envelope 영수증 표준**
   - 아래 10필드 JSON으로 결과를 남기고, 공개 Run URL이 없으면 `verified_tier: "unverified-local"`로 표시해 **검증된 근거로 제출하지 않는다**.

## Evidence Envelope 필드

| 필드 | 타입 | 필수 | 설명 |
| --- | --- | --- | --- |
| `schema_version` | string | 예 | `"evidence-envelope/v1"` |
| `commit_sha` | string | 예 | 검증 대상 커밋의 소문자 hex SHA(40자 SHA-1 또는 64자 SHA-256 모두 허용 — 이 저장소 TIL은 40자 SHA-1, v1은 64자 SHA-256) |
| `command` | string | 예 | 실행한 명령(또는 외부 로그가 속한 명령 표기) |
| `runtime` | object | 예 | `{"python","implementation","platform","machine"}` — 호스트명·사용자명·경로는 넣지 않는다 |
| `exit_code` | integer | 예 | 명령 종료 코드. 타임아웃은 `124`, POSIX 신호 종료는 `128+signal` |
| `stdout_sha256` | string | 예 | 표준 출력 원본 바이트의 SHA-256(소문자 hex 64자) |
| `stderr_sha256` | string | 예 | 표준 오류 원본 바이트의 SHA-256(소문자 hex 64자) |
| `timestamp` | string | 예 | UTC ISO 8601, 예 `2026-12-22T08:00:00Z` |
| `run_url` | string \| null | 예 | GitHub Actions Run URL(`https://github.com/<owner>/<repo>/actions/runs/<id>`, `/attempts/<n>` 선택). 없으면 `null` |
| `verified_tier` | string | 예 | `"ci-run"` \| `"unverified-local"` |

### 판정 등급 (`verified_tier`)

| 등급 | 조건 | 의미 |
| --- | --- | --- |
| `ci-run` | `run_url`이 유효한 GitHub Actions Run URL | 공개 Run URL이 있는 실행. 검증 근거로 제출 가능(단, 검증자가 Run URL의 커밋 일치를 확인) |
| `unverified-local` | `run_url`이 `null` | 로컬·샌드박스 실행, 즉 **미검증 로컬 주장**. 이슈·PR에서는 근거가 아니라 참고로만 쓰고 "미검증 로컬"이라고 표시한다 |

`validate`는 저장된 `verified_tier`를 믿지 않고 `run_url`에서 다시 파생한다. `run_url`이 `null`인데 `ci-run`으로 적혀 있으면 실패한다. `--require-verified`를 주면 `ci-run`만 통과시킨다. `ci-run`으로 통과해도 형식만 확인했다는 주의를 stderr에 함께 출력한다.

> **한계(과장하지 않는다)**: 영수증은 서명이 아니다. `validate`는 필드·형식과(로그를 함께 주면) 해시 일치만 검사하며, 그 Run URL이 실제로 존재하고 이 `commit_sha`를 검사했는지는 네트워크 조회 없이 확인하지 않는다. 그 확인은 검증자가 Run 페이지에서 `head_sha`와 로그를 보는 절차다([01 모듈](01-github-actions-evidence.md)).

## 빠른 시작

`scripts/evidence.py`는 Python 3 표준 라이브러리만 쓴다(pip 설치 없음).

### 1) 로컬 실행 기록 (미검증 로컬 주장)

```bash
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py record \
  --commit-sha "$(git rev-parse HEAD)" \
  --out evidence.json --echo -- \
  python3 -m unittest discover -s ai/playbooks/verifiable-evidence/scripts -p "test_*.py"
```

- 종료 코드는 실행한 명령의 종료 코드를 그대로 돌려준다(실패하면 0이 아니다). 영수증은 종료 코드와 무관하게 기록된다.
- `run_url`이 없으므로 `verified_tier`는 `"unverified-local"`이다.

### 2) CI 실행 기록 (`ci-run`)

GitHub Actions 안에서는 `GITHUB_ACTIONS=true`·`GITHUB_REPOSITORY`·`GITHUB_RUN_ID`로 `run_url`을 자동으로 채운다. `commit_sha`는 실제 체크아웃된 `git rev-parse HEAD`를 먼저 쓰고, git이 없을 때만 `GITHUB_SHA`를 쓴다. 직접 지정할 수도 있다.

```bash
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py record \
  --commit-sha "$GITHUB_SHA" \
  --run-url "https://github.com/example-org/example-repo/actions/runs/123456789" \
  --out evidence.json -- python3 -m unittest
```

> `--run-url`은 **실제로 그 Run에서 실행했을 때만** 정직하게 넣는다. 로컬에서 지어낸 URL을 넣으면 형식 검사는 통과할 수 있지만 검증자가 Run 페이지에서 커밋·로그 불일치를 바로 찾는다.

### 3) 기존 로그 파일로 기록

```bash
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py record --from-logs \
  --commit-sha 0123456789abcdef0123456789abcdef01234567 \
  --stdout-log out.log --stderr-log err.log --exit-code 0 \
  --command "python3 -m unittest" --out evidence.json
```

### 4) 검증

```bash
# 형식·등급 검사 (unverified-local 이면 통과하되 등급을 출력)
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py validate evidence.json

# 보관한 로그와 해시 대조 (영수증·로그 중 한쪽이 바뀌면 실패)
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py validate evidence.json \
  --stdout-log out.log --stderr-log err.log

# 검증 근거로 제출할 때: ci-run 만 통과
python3 ai/playbooks/verifiable-evidence/scripts/evidence.py validate evidence.json --require-verified
```

### 영수증 예시

로컬 실행(`unverified-local`):

```json
{
  "schema_version": "evidence-envelope/v1",
  "commit_sha": "0123456789abcdef0123456789abcdef01234567",
  "command": "python3 -m unittest",
  "runtime": {
    "implementation": "CPython",
    "machine": "x86_64",
    "platform": "Linux",
    "python": "3.12.16"
  },
  "exit_code": 0,
  "stdout_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "stderr_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "timestamp": "2026-12-22T08:00:00Z",
  "run_url": null,
  "verified_tier": "unverified-local"
}
```

CI 실행(`ci-run`, `run_url`이 유효):

```json
{
  "schema_version": "evidence-envelope/v1",
  "commit_sha": "0123456789abcdef0123456789abcdef01234567",
  "command": "python3 -m unittest",
  "runtime": {
    "implementation": "CPython",
    "machine": "x86_64",
    "platform": "Linux",
    "python": "3.12.16"
  },
  "exit_code": 0,
  "stdout_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "stderr_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "timestamp": "2026-12-22T08:00:00Z",
  "run_url": "https://github.com/example-org/example-repo/actions/runs/123456789",
  "verified_tier": "ci-run"
}
```

### 테스트 실행

```bash
python3 ai/playbooks/verifiable-evidence/scripts/test_evidence.py
```

정상 `record`/`validate`, 실패 종료 코드(`exit_code != 0`), 필수 필드 누락 거부, `run_url` 없음 → `unverified-local` 판정 및 `--require-verified` 거부, 등급 위조 거부, 해시 변조 검출(영수증·로그 양쪽), 형식·타입 검증, `--from-logs` 모드, 타임아웃(124), 덮어쓰기 보호, 커밋 SHA 결정과 Actions 환경 자동 감지를 확인한다.

## 이슈·PR에 근거 적는 형식

```text
검증 근거 (Evidence Envelope)
- verified_tier: ci-run
- commit_sha: <40자 또는 64자 SHA>
- run_url: https://github.com/<owner>/<repo>/actions/runs/<run_id>
- command: `python3 ...`
- exit_code: 0
```

- `ci-run`이 아니면 "검증됨" 대신 **"미검증 로컬 실행(unverified-local) — 종료 코드 N, 공개 Run URL 없음"**으로 적는다.
- `ai/COLLABORATION.md` §5의 기존 "사실 주장에는 출처 링크나 실행한 명령과 결과를 붙인다"를 이 형식으로 채운다.

## 확인 안 함 · 한계

- GitHub Actions에서 실제로 이 저장소의 새 테스트를 실행하는 워크플로 변경은 이 PR에 넣지 않았다. `.github/workflows/`는 `ai/` 밖이라 에이전트 수정 허용 경로가 아니고, 현재 `til-verify` 워크플로는 `ai/tests/run.sh`만 실행한다. 연결 방법은 [01 모듈](01-github-actions-evidence.md)에 제안으로 적었고, 리포 주인 결정이 필요하다.
- `scripts/test_evidence.py`는 CI가 자동 실행하지 않는다. 이 저장소에서 로컬로 실행해 통과를 확인했다(pr 본문의 검증 결과 참고).
- `evidence.py`는 `run_url`의 형식만 검사한다. 실제 Run 존재·`head_sha` 일치 여부는 네트워크 조회를 하지 않으므로 검증자가 Run 페이지에서 확인해야 한다. CLI도 `ci-run` 통과 시 이 한계를 stderr에 출력한다.
- Docker/Podman/gVisor 명령은 이 작업 환경에 컨테이너 런타임이 없어 실제 실행으로 확인하지 못했고, 공식 문서(`docker run` 레퍼런스 등)를 기준으로 정리했다.
- 영수증은 암호학적 서명이 아니다. 신뢰의 뿌리는 공개 GitHub Actions Run URL과 커밋 SHA이며, 해시는 함께 보관한 로그와의 일치성 검증용이다.

## 공식 문서

- [GitHub Docs · GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
- [GitHub Docs · Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)
- [GitHub Docs · Variables (`GITHUB_SHA` 등)](https://docs.github.com/en/actions/reference/workflows-and-actions/variables)
- [GitHub Docs · Events that trigger workflows (`pull_request`의 `GITHUB_SHA` 병합 커밋)](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [GitHub Docs · Secure use reference](https://docs.github.com/en/actions/reference/security/secure-use)
- [GitHub Docs · Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
- [Docker Docs · `docker container run`](https://docs.docker.com/reference/cli/docker/container/run/)
- [Docker Docs · Engine security](https://docs.docker.com/engine/security/)
- [Docker Docs · Rootless mode](https://docs.docker.com/engine/security/rootless/)
- [Podman Docs · `podman-run(1)`](https://docs.podman.io/en/latest/markdown/podman-run.1.html)
- [gVisor Docs · Docker quick start](https://gvisor.dev/docs/user_guide/quick_start/docker/)
- [Pyodide Docs · Quickstart](https://pyodide.org/en/stable/usage/quickstart.html)
