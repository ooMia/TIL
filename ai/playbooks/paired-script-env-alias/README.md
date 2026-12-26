# Paired Script · 크로스 셸 환경변수 Alias 플레이북 (paired-script-env-alias)

에이전트·스크립트가 **특정 로컬 경로를 하드코딩하지 않게** 하고, 같은 값을 GitHub Variables/Secrets·금고·로컬 OS 환경변수에서 **하나의 Alias 키**로 가리키며, 요청(`setup`)과 확인(`verify`) **한 쌍의 스크립트**로 모든 전제를 `PASS`/`WARN`/`FAIL`과 종료 코드로 판정하는 절차를 모은 모듈형 플레이북이다.

> **개인정보·실값 없음.** 이 폴더의 경로·프로젝트 ID·이름·값은 전부 플레이스홀더(`<workspace>/ops-infra`, `<data-root>`, `example-gcp-project`, `example-zone-a`)다. 실제 경로·프로젝트 ID·도메인·IP·계정·토큰은 비공개 저장소 Variables·금고·로컬 프로파일에만 두고 공개 저장소에 쓰지 않는다.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 목적·적용 조건·안티패턴 | 언제 쓰고, 무엇을 없애는가 | [§1](#purpose) |
| Alias 키 규칙과 저장소 매핑 | `<SCOPE>_<SERVICE>_<ROLE>`, 비비밀/비밀 저장 위치 | [§2](#alias-keys) |
| 크로스 셸 주입 | `pwsh`·`bash`·`zsh` 프로파일, 마커 블록 멱등성, `0600` 파일 | [§3](#cross-shell) |
| Paired Script 계약 | `setup` ↔ `verify`, 판정·종료 코드·`--json`·마스킹 | [§4](#paired-script-contract) |
| 에이전트 응답 체크리스트 | 실행 환경·`cwd`·사전 조건·성공 기준·쌍 제시 | [§5](#agent-checklist) |
| 공개/비공개 경계 | 실값을 공개 저장소에 두지 않는 표 | [§6](#public-private-boundary) |
| 빠른 시작 | 호출 형태와 성공 확인 기준 | [§7](#quick-start) |
| 예시 스키마 | [`schema-example.json`](schema-example.json) | [§8](#schema) |
| 공식 근거 | 확인한 공식 문서와 사실 | [§9](#sources) |
| 한계·확인 안 함 | 다루지 않는 것 | [§10](#limits) |

<a id="purpose"></a>
## 1. 목적·적용 조건·안티패턴

### 목적

- 경로·프로젝트 ID·영역(zone)·인스턴스 이름 같은 환경값을 **Alias 키 하나**로 가리킨다. 스크립트와 에이전트 답변에는 그 키의 **이름**만 나온다.
- 같은 키 이름을 GitHub Variables/Secrets · 금고(Vault·Secret Manager·`LocalVault`) · 로컬 OS 환경변수 · `.env`에서 1:1로 쓴다. 이름 규칙은 [`../../VAULT_NAMING.md`](../../VAULT_NAMING.md#1-이름-규칙)을 따른다.
- `pwsh` · `bash` · `zsh`의 프로파일 위치가 달라도 **마커 블록을 멱등하게 주입**해 같은 Alias를 읽게 한다 → [§3](#cross-shell).
- 요청은 `setup`, 확인은 `verify` **한 쌍**으로 제시한다. `verify`가 아무것도 모른다고 전제하고 모든 전제를 검사해 결과 표와 종료 코드를 내면, 사용자가 그 출력을 그대로 붙여넣어 다음 단계로 간다 → [§4](#paired-script-contract).

### 적용 조건 (이럴 때 쓴다)

- 스크립트·CLI 안내가 **특정 PC의 절대 경로**나 개인 프로젝트 ID를 전제할 때
- 같은 값(경로·프로젝트 ID·영역·인스턴스 이름)을 **CI와 로컬 PC, 여러 셸**이 함께 써야 할 때
- 사용자에게 여러 단계를 한 번에 요청하고, **`verify` 결과 붙여넣기 하나**로 전제 충족을 판정하고 싶을 때
- 새 저장소·서비스의 첫 셋업 절차를 플레이북으로 환류할 때

### 적용하지 않을 때

- 값이 한 번만 쓰이고 저장소 밖으로 나가지 않는 일회성 명령
- 비밀값 **자체**를 공유해야 하는 경우 — 이 패턴은 값이 아니라 **이름**만 공유한다(값은 금고·GitHub Secrets에 둔다)

### 안티패턴 (이 패턴이 없애려는 것)

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| 경로 하드코딩 (`C:\Users\<user>\...`, `/mnt/<drive>/...`) | 다른 PC·셸·에이전트에서 그대로 실패하고, 공개 저장소에 쓰면 개인 경로가 영구히 남는다 | Alias 키(`LOCAL_*`)를 [§2](#alias-keys) 레지스트리에 두고 프로파일로 주입한다 |
| 비밀값을 명령 인자·화면·로그에 출력 | 셸 히스토리·에이전트 대화·CI 로그에 남는다 | 상태만 `<set>`/`<missing>`으로 마스킹([§4](#paired-script-contract)) |
| 검증 없는 다단계 안내 | 사용자가 어느 단계에서 틀렸는지 알 수 없고, 에이전트는 추측으로 다음 단계로 간다 | `setup` ↔ `verify` 한 쌍, `PASS`/`WARN`/`FAIL` + 종료 코드 |
| 프로파일에 같은 줄을 매번 덧붙이기 | 재실행할수록 줄이 쌓여 중복·충돌한다 | 마커 블록 한 곳을 통째로 교체(멱등, [§3](#cross-shell)) |
| 공개 저장소에 실경로·프로젝트 ID·실도메인·IP | 공개 저장소는 검색·포크로 영구히 남고, Variables는 빌드 출력에 마스킹 없이 찍힌다 | 플레이스홀더만 쓰고 실값은 비공개 저장소 Variables·로컬에 둔다([§6](#public-private-boundary)) |
| `python`·`pwsh` 같은 도구 이름만 믿고 버전·경로를 확인하지 않음 | 다른 OS·셸에서 실패하고 원인을 찾기 어렵다 | `verify`가 도구·버전·경로 접근·권한을 한 번에 검사한다 |

<a id="alias-keys"></a>
## 2. Alias 키 규칙과 저장소 매핑

### 이름 규칙

- 형식은 [`../../VAULT_NAMING.md`](../../VAULT_NAMING.md#1-이름-규칙) §1과 같다: 공백 없는 영문 대문자 `UPPER_SNAKE_CASE`, **`<SCOPE>_<SERVICE>_<ROLE>` 3단 이상**.
- 정규식: `^[A-Z][A-Z0-9]*(_[A-Z0-9]+){2,}$`. 소문자·공백·하이픈(`-`)·점(`.`)·`/`는 금지한다.
- **이름은 하나, 값은 환경마다.** 같은 의미의 값은 GitHub Variables/Secrets·금고·로컬 OS 환경변수·`.env`에서 **같은 이름**을 쓴다(1:1 동일).
- **도구가 이미 정한 환경 변수 이름은 바꾸지 않는다.** 예를 들어 컨테이너 도구가 `TUNNEL_TOKEN`을 읽는다면, 스크립트가 표준 이름의 값을 그 이름에 주입한다(`VAULT_NAMING.md` §1).
- 비밀값 이름의 정본은 [`../../VAULT_NAMING.md`](../../VAULT_NAMING.md#2-이름-매핑-예시) §2다. 이 플레이북은 비밀값 이름 목록을 다시 적지 않는다.
- 각 키는 `kind`로 나눈다: `var`(비비밀: 경로·ID·이름) / `secret`(비밀: 토큰·키·비밀번호).

### 비비밀과 비밀 — 어디에 무엇을 두는가

| 저장소 | 비비밀 `var` | 비밀 `secret` | 읽는 주체 | 주의 |
| --- | :---: | :---: | --- | --- |
| GitHub Actions Variables | ✅ 정본(실값은 비공개 저장소에만) | ❌ | GitHub Actions 워크플로 | **Variables는 비밀이 아니다.** 빌드 출력에 마스킹 없이 찍히고 민감한 값에는 Secrets를 쓰라고 안내한다. 공개 저장소 Variables에 실값을 두지 않는다 |
| GitHub Actions Secrets | ❌ | ✅ CI용 | GitHub Actions 워크플로 | 로그 자동 마스킹은 보장되지 않으니 애초에 출력하지 않는다. 포크 PR이 트리거한 워크플로에는 전달되지 않는다 |
| 금고(Vault · Secret Manager · `LocalVault`) | ❌ | ✅ 정본(로컬·운영) | 에이전트·서버·사람 | 값은 조회 도구로 **프로세스 환경변수에만** 주입하고 셸 변수·파일에 상주시키지 않는다(`VAULT_NAMING.md` §3) |
| 로컬 OS 환경변수(`User` 스코프) | ✅ `pwsh`·앱 공용 | ❌ 상주 금지(필요하면 금고에서 해당 프로세스 env로만) | 로컬 스크립트·셸·앱 | Windows는 `[Environment]::SetEnvironmentVariable(name, value, 'User')`. 새 프로세스부터 적용된다 |
| 로컬 Alias 파일(`0600`) | ✅ `bash`·`zsh`·`pwsh` 세션용 | ❌ 상주 금지(필요하면 금고에서 해당 프로세스 env로만) | 셸 프로파일이 source·로드 | `~/.config/<scope>/aliases.env`, 권한 `600`, git에 커밋하지 않는다 |
| `.env`(로컬 전용) | 로컬 도구가 요구할 때만 | 도구가 요구할 때만 | 로컬 도구 | 커밋 금지. 가능하면 금고에서 프로세스 환경변수로 주입한다 |

### 키 레지스트리 예시

값은 전부 플레이스홀더다. 전체 모양은 [`schema-example.json`](schema-example.json)에 있다.

| Alias 키 | `kind` | 의미 | 플레이스홀더 예 | 저장소 |
| --- | --- | --- | --- | --- |
| `LOCAL_OPS_INFRA_DIR` | `var` | 운영 저장소 로컬 경로 | `<workspace>/ops-infra` | GitHub Variables · 로컬 OS 환경변수 |
| `LOCAL_TIL_DIR` | `var` | TIL 저장소 로컬 경로 | `<workspace>/TIL` | GitHub Variables · 로컬 OS 환경변수 |
| `LOCAL_DATA_ROOT` | `var` | 로컬 데이터 루트 | `<data-root>` | GitHub Variables · 로컬 OS 환경변수 |
| `LOCAL_TTS_ROOT` | `var`(선택) | TTS 데이터 루트 | `<data-root>/tts` | GitHub Variables · 로컬 OS 환경변수 |
| `GCP_PROJECT_ID` | `var` | 대상 GCP 프로젝트 ID | `example-gcp-project` | GitHub Variables · 로컬 OS 환경변수 |
| `GCP_PRIMARY_ZONE` | `var` | 기본 영역(zone) | `example-zone-a` | GitHub Variables · 로컬 OS 환경변수 |
| `GCP_B_ZONE` | `var`(선택) | 보조 영역(zone) | `example-zone-b` | GitHub Variables · 로컬 OS 환경변수 |
| `GCP_PRIMARY_INSTANCE` | `var`(선택) | 대표 인스턴스 이름 | `example-gateway` | GitHub Variables · 로컬 OS 환경변수 |
| `GCP_V3_INSTANCE` | `var`(선택) | 보조 인스턴스 이름 | `example-gateway-v3` | GitHub Variables · 로컬 OS 환경변수 |
| `CF_TUNNEL_GW_EDGE_NAME` | `var`(선택) | Cloudflare Named Tunnel 이름 | `example-tunnel` | GitHub Variables · 로컬 OS 환경변수 |
| `CF_TUNNEL_GW_LOCAL_HOST` | `var`(선택) | 터널이 가리키는 로컬 호스트 | `<local-host>` | GitHub Variables · 로컬 OS 환경변수 |
| `AGENT_BUS_CODE_TOKEN` | `secret` | 예시 비밀 키(이름만, `VAULT_NAMING.md` §2) | 값 없음 — `<set>`/`<missing>`/`<empty>`만 | GitHub Secrets · 금고 |
| `TIL_GITHUB_WEBHOOK_SECRET` | `secret` | 예시 비밀 키(이름만, `VAULT_NAMING.md` §2) | 값 없음 — `<set>`/`<missing>`/`<empty>`만 | GitHub Secrets · 금고 |

- 키 레지스트리의 정본 위치는 저장소마다 하나만 정한다(예: 비공개 `ooMia/ops-infra`의 `env/aliases.schema.json`). 문서에 키 표를 복사해 두지 말고 정본을 가리킨다.
- `required: true`인 키가 없으면 `verify`는 `FAIL`이고, `required: false`인 키가 없으면 `WARN`이다.

<a id="cross-shell"></a>
## 3. 크로스 셸 주입 규칙 (`pwsh` · `bash` · `zsh`)

### 셸별 프로파일과 값의 자리

| 셸 | 프로파일 | 마커 블록 | 값의 자리 |
| --- | --- | --- | --- |
| `pwsh` 7 | `$PROFILE` (Current User, Current Host) | `# >>> <scope> aliases >>>` … `# <<< <scope> aliases <<<` | `User` 환경변수 + 세션용 `~/.config/<scope>/aliases.env` |
| `bash` | `~/.bashrc` | 같은 마커 | `~/.config/<scope>/aliases.env` (`0600`) |
| `zsh` | `~/.zshrc` (`$ZDOTDIR`가 있으면 그 아래) | 같은 마커 | `~/.config/<scope>/aliases.env` (`0600`) |

- 프로파일 기본 위치는 공식 문서 기준이다([§9](#sources), 2026-12-26 확인).
  - PowerShell은 사용자·호스트별 프로파일이 여러 개 있고, `$PROFILE`은 그중 **Current User, Current Host** 파일이다. PowerShell은 프로파일 파일을 자동으로 만들어 주지 않는다.
  - Bash 대화형 비로그인 셸은 `~/.bashrc`를 읽는다. 로그인 셸은 `~/.bash_profile`·`~/.bash_login`·`~/.profile` 중 처음 읽히는 하나만 읽으므로, 그 파일이 `~/.bashrc`를 source하는지 확인한다.
  - Zsh는 `$ZDOTDIR`(미설정이면 `$HOME`) 아래의 `.zshenv` → (로그인) `.zprofile` → (대화형) `.zshrc` → (로그인) `.zlogin` 순으로 읽는다.
- `pwsh` 5.1(Windows PowerShell)은 `$PROFILE` 경로와 문법이 달라 이 규칙의 대상이 아니다.

### 규칙

1. **마커 블록 하나만 소유한다.** 시작·끝 마커 두 줄로 감싼 블록을 프로파일 끝에 둔다. 재실행하면 기존 블록을 찾아 **통째로 교체**하고, 내용이 같으면 아무것도 쓰지 않는다(멱등). 마커가 없을 때만 파일 끝에 추가한다. 시작만 있고 끝이 없는 등 마커가 손상됐으면 고치지 말고 멈춘다(종료 코드 `2`).
2. **기본은 dry-run.** `setup`은 기본으로 바꿀 내용(계획·diff)만 출력하고 파일·환경변수를 바꾸지 않는다. `--apply`(`bash`·`zsh`) / `-Apply`(`pwsh`)일 때만 반영한다.
3. **값은 프로파일 밖 `0600` 파일에 둔다(POSIX).** 프로파일 블록은 파일을 읽기만 한다. 값이 바뀌면 파일만 고치면 세 셸에 함께 반영된다.
4. **`aliases.env` 형식.** `KEY=value` 한 줄에 하나, 빈 줄과 `#` 주석 허용. 셸 확장(`$`, 백틱, 명령 치환)을 쓰지 않는다. 공백이 있는 값은 큰따옴표로 감싼다. **비밀값은 넣지 않는다.**
5. **권한.** POSIX 디렉터리 `700`, 파일 `600`(`umask 077` 후 생성). `verify`는 파일 권한이 `600`이 아니면 `FAIL`로 판정한다.
6. **없는 프로파일은 만들지 않는다.** 그 셸을 쓰지 않는다면 불필요한 파일을 만들지 않고, 어느 파일이 없는지만 알린다.
7. **다른 줄은 건드리지 않는다.** 마커 블록 밖의 프로파일 내용은 읽기만 하고 수정하지 않는다. 쓰기 전 원본을 `<파일>.bak.<타임스탬프>`로 백업하는 것을 권장한다.

### 프로파일 블록 예시

`bash` · `zsh` (`~/.bashrc`, `~/.zshrc`):

```sh
# >>> <scope> aliases >>>
if [ -r "${XDG_CONFIG_HOME:-$HOME/.config}/<scope>/aliases.env" ]; then
  set -a
  . "${XDG_CONFIG_HOME:-$HOME/.config}/<scope>/aliases.env"
  set +a
fi
# <<< <scope> aliases <<<
```

`pwsh` (`$PROFILE`):

```powershell
# >>> <scope> aliases >>>
$aliasFile = Join-Path $HOME '.config/<scope>/aliases.env'
if (Test-Path -LiteralPath $aliasFile) {
  foreach ($line in Get-Content -LiteralPath $aliasFile) {
    if ($line -match '^\s*([A-Z][A-Z0-9_]*)=(.*)$') {
      [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
    }
  }
}
Remove-Variable aliasFile -ErrorAction SilentlyContinue
# <<< <scope> aliases <<<
```

- 위 블록은 같은 `aliases.env`를 세 셸이 함께 읽게 하는 예시다. 값을 `User` 환경변수에 이미 넣었다면 `pwsh` 블록은 세션만 맞추는 용도로 쓴다.
- `pwsh` 예시의 정규식은 `KEY=value` 형식만 다룬다. 값에 큰따옴표가 있으면 읽는 쪽에서 벗긴다.

<a id="paired-script-contract"></a>
## 4. Paired Script 계약 (`setup` ↔ `verify`)

### 두 스크립트의 역할

| | `setup` (요청) | `verify` (확인) |
| --- | --- | --- |
| 하는 일 | 전제를 갖추기 위한 변경을 계획하고, 명시할 때만 실행한다 | 아무것도 바꾸지 않고 모든 전제를 다시 검사한다(**읽기 전용**) |
| 기본 동작 | **dry-run** — 바꿀 내용만 출력, 변경 0건 | 항상 읽기 전용 |
| 실행 옵션 | `--apply`(`bash`·`zsh`) / `-Apply`(`pwsh`) | `--json` / `-Json` |
| 사람용 출력 | 계획·diff·`applied`/`planned` 목록 | `PASS`/`WARN`/`FAIL` 표 |
| 종료 코드 | `0` 계획·적용 성공, `1` 적용 실패, `2` 사용법·입력 오류(마커 손상 등), `3` 비지원 OS·셸 | `0` 필수 항목 전부 `PASS`(`WARN` 허용), `1` `FAIL` 1건 이상, `2` 사용법·입력 오류·검사 불능, `3` 비지원 OS·셸 |

- **아무것도 모른다고 전제한다.** `verify`는 "이미 설정했을 것"이라고 가정하지 않고 도구·경로·변수·권한·프로파일·동기화를 매번 처음부터 검사한다.
- **사용자 흐름:** 에이전트가 `setup` → `verify`를 한 쌍으로 제시 → 사용자가 실행해 `verify` 출력(표 + 종료 코드)을 그대로 붙여넣음 → 에이전트는 결과 표와 종료 코드로 다음 단계를 판정한다.

### `verify` 판정과 검사 항목

| 등급 | 뜻 | 종료 코드 영향 |
| --- | --- | --- |
| `PASS` | 전제 충족 | — |
| `WARN` | 선택 항목만 미충족. 진행을 막지 않는다 | `0`을 막지 않는다 |
| `FAIL` | 필수 전제 미충족 | 하나라도 있으면 `1` |

검사 범위(최소):

1. **도구·버전** — 필수 도구 부재는 `FAIL`, 선택 도구 부재는 `WARN` (예: `git`·`gh`·`python3`·`docker`·`gcloud`·`terraform`·`pwsh`). 버전 조건이 있으면 버전 불일치도 판정한다.
2. **Alias 키** — 필수 `var` 미설정은 `FAIL`, 선택 키 미설정은 `WARN`. 비밀 `secret`은 값 없이 `<set>`/`<missing>`/`<empty>`만 판정한다.
3. **경로 접근** — 경로형 `var`의 실제 존재와 읽기·쓰기 가능 여부.
4. **프로파일 마커** — 셸별 마커 블록 존재. 한쪽 마커만 있으면 `FAIL`.
5. **권한** — `aliases.env`가 `600`인지. Windows 파일 ACL을 검사한다면 현재 사용자만 읽을 수 있는지.
6. **로그인·동기화(읽기만)** — `gh auth status` 같은 로그인 상태. GitHub Variables와 로컬 값의 일치는 읽기 권한이 있을 때만 검사하고, **읽을 권한이 없으면 `FAIL`이 아니라 `WARN`**으로 두고 그 사실(`permission denied` 등)을 `detail`에 적는다. 토큰 종류(GitHub App·PAT·`gh auth`)에 따라 Variables 읽기·쓰기 권한이 다르므로 작업 전에 `gh variable list`로 실측한다.

### `--json` 계약

- `verify --json`(`-Json`)은 표 대신 JSON 하나를 표준 출력에 낸다. 모양은 [`schema-example.json`](schema-example.json)의 `verify_result_example`이 기준이다.
- 최상위 키: `schema_version`(문자열), `generated_at`(UTC ISO 8601), `ok`(bool, `FAIL` 0건), `exit_code`(정수), `summary`(`pass`·`warn`·`fail` 개수), `checks`(`id`·`label`·`status`·`detail` 목록).
- `status`는 `PASS`·`WARN`·`FAIL`만 쓴다. `detail`에는 값이 아니라 상태(`<set>`/`<missing>`), 경로, 버전만 적는다.
- JSON의 `exit_code`는 실제 프로세스 종료 코드와 같아야 한다.
- `setup --json`도 지원하면 `planned`/`applied` 목록을 같은 형식으로 낸다(선택).

### 비밀값 마스킹

- 비밀값의 값·일부·길이·해시를 표·JSON·로그·오류 메시지 어디에도 출력하지 않는다.
- 상태는 `<set>`(비어 있지 않은 값 있음) / `<missing>`(변수 없음) / `<empty>`(변수는 있는데 빈 값) 세 가지로만 표현한다.
- 스크립트 테스트에는 **canary 비밀값**을 넣어 표준 출력·표준 오류·생성 파일 어디에도 0회 등장하는지 검사한다.

### 구현이 자체 검증으로 증명할 것

- [ ] `setup` 기본 실행(dry-run) 뒤 파일 스냅샷이 그대로다(부작용 0)
- [ ] `setup --apply`를 두 번 실행한 결과가 한 번 실행한 결과와 같다(멱등)
- [ ] 마커가 손상됐을 때 고치지 않고 종료 코드 `2`로 멈춘다
- [ ] `verify` 실행 전후 파일·설정 스냅샷이 같다(읽기 전용)
- [ ] 필수 전제 하나를 빼면 `verify`가 `FAIL` + 종료 코드 `1`, 다 채우면 `WARN` 허용 + 종료 코드 `0`
- [ ] `--json` 결과가 파싱되고 `exit_code`가 프로세스 종료 코드와 같다
- [ ] 비밀값 canary가 출력·파일 어디에도 없다

<a id="agent-checklist"></a>
## 5. 에이전트 응답 체크리스트

에이전트가 사용자에게 스크립트·CLI 명령을 안내할 때는 아래 5가지를 **빠짐없이** 붙인다. 하나라도 빠지면 사용자는 어느 환경에서 어떻게 실행할지 알 수 없다.

1. **실행 환경** — `pwsh` 7 · `bash` · `zsh` 중 무엇인지. 버전 조건이 있으면 버전까지 적는다.
2. **`cwd`** — 어느 폴더에서 실행하는지. 스크립트가 자기 위치로 저장소 루트를 찾아 어디서든 동작한다면 "어느 `cwd`에서도 실행 가능"이라고 명시한다.
3. **사전 조건** — 미리 있어야 하는 도구·로그인·권한·파일. 없으면 `verify`의 어느 항목이 `FAIL`하는지까지 적는다.
4. **단계별 역할과 성공 확인 기준** — 각 명령이 무엇을 바꾸는지, 성공하면 무엇이 보이는지(출력·종료 코드).
5. **`setup` → `verify` 한 쌍** — 요청은 `setup`, 확인은 `verify`로 제시한다. 사용자가 `verify` 출력(표 + 종료 코드)을 붙여넣으면 그 결과로 다음 단계를 판정한다. 검증 없이 "됐을 겁니다"로 넘어가지 않는다.

### 안내 템플릿

```text
- 실행 환경: <pwsh 7 | bash | zsh>
- cwd: <폴더 | 어느 cwd에서도 가능>
- 사전 조건: <도구·로그인·권한·파일>
- 1) setup (dry-run) : <명령>  → 바꿀 내용만 출력, 파일 변경 없음
- 2) setup --apply   : <명령>  → 성공 기준: <출력> + 종료 코드 0
- 3) verify          : <명령>  → 성공 기준: FAIL 0 + 종료 코드 0. 전체 출력을 붙여넣기
```

### 결과를 받았을 때

- 종료 코드 `0`(`FAIL` 0) → 다음 단계로 진행한다. `WARN`은 진행을 막지 않는다.
- 종료 코드 `1` → `FAIL` 항목의 `id`·`detail`만 근거로 다음 `setup`을 제안한다. 추측으로 다른 단계를 시도하지 않는다.
- 종료 코드 `2` → 명령·인자·환경 문제다. 오류 메시지를 보고 사용법을 고친다.
- 종료 코드 `3` → 비지원 OS·셸이다. 다른 환경이나 다른 방법을 제안한다.

<a id="public-private-boundary"></a>
## 6. 공개/비공개 경계

| 무엇 | 공개 저장소 | 비공개 저장소 Variables | 로컬 PC(OS 환경변수·프로파일·`0600` 파일) |
| --- | :---: | :---: | :---: |
| 키 이름과 명명 규칙 | ✅ | ✅ | ✅ |
| 키 레지스트리의 **실값**(경로·프로젝트 ID·영역·인스턴스 이름) | ❌ 플레이스홀더만 | ✅ | ✅ |
| 도메인·IP·계정·이메일 | ❌ | ✅ 필요한 것만 | ✅ |
| 비밀값 **값** | ❌ | ❌ (비공개 저장소의 GitHub Secrets·금고에만) | ❌ 상주 금지 — 금고에서 프로세스 환경변수로만 |
| 비밀값 **이름** | ✅ (`VAULT_NAMING.md`) | ✅ (키 레지스트리) | ✅ |

- 공개 저장소는 검색·포크·캐시로 영구히 남는다. 커밋에서 지워도 히스토리에 남는다.
- 공개 저장소의 GitHub Actions Variables는 민감한 값의 보관처가 아니다. 빌드 출력에 마스킹 없이 찍힐 수 있으므로 실값은 반드시 **비공개 저장소** Variables에 둔다.
- 공개 문서에 쓰는 예시는 항상 플레이스홀더다: `<workspace>/ops-infra`, `<workspace>/TIL`, `<data-root>`, `example-gcp-project`, `example-zone-a`, `example-gateway`, `example-tunnel`.

<a id="quick-start"></a>
## 7. 빠른 시작 (예시)

> 실제 스크립트 구현과 테스트는 실행 저장소의 `scripts/`(예: 비공개 `ooMia/ops-infra`)에 둔다. 아래는 호출 형태와 성공 확인 기준이다.

### `bash` · `zsh`

- 실행 환경: `bash`(WSL·Linux) 또는 `zsh`(macOS)
- `cwd`: 저장소 루트(스크립트가 자기 위치로 저장소 루트를 찾으면 어느 `cwd`에서도 가능)
- 사전 조건: `git` · `gh` 로그인(`gh auth status`), `~/.config/<scope>/`에 쓸 수 있는 홈 디렉터리

```bash
./scripts/setup-aliases.sh --shell both            # 1) dry-run(기본) — 바꿀 내용만 출력, 변경 없음
./scripts/setup-aliases.sh --shell both --apply    # 2) 반영 — 성공 기준: `applied` 줄 + 종료 코드 0
./scripts/verify-aliases.sh                        # 3) 사람용 표 — 성공 기준: FAIL 0 + 종료 코드 0
./scripts/verify-aliases.sh --json                 # 3') 기계용 JSON
```

### `pwsh` 7

- 실행 환경: PowerShell 7(`pwsh`)
- `cwd`: 저장소 루트(스크립트가 `$PSScriptRoot` 기준으로 저장소 루트를 찾으면 어느 `cwd`에서도 가능)
- 사전 조건: `git` · `gh` 로그인(`gh auth status`)

```powershell
./scripts/setup-aliases.ps1            # 1) dry-run(기본)
./scripts/setup-aliases.ps1 -Apply     # 2) 반영 — 성공 기준: `applied` 줄 + 종료 코드 0
./scripts/verify-aliases.ps1           # 3) 사람용 표 — 성공 기준: FAIL 0 + 종료 코드 0
./scripts/verify-aliases.ps1 -Json     # 3') 기계용 JSON
```

- `setup --apply` 뒤에는 새 셸을 열어 프로파일을 다시 읽거나, 현재 셸에서 해당 프로파일을 source한다(`bash`·`zsh`: `. ~/.bashrc`·`. ~/.zshrc`; `pwsh`: `. $PROFILE`).
- `verify`의 종료 코드와 출력을 그대로 붙여넣으면 어느 항목이 남았는지 판정할 수 있다([§4](#paired-script-contract)).

<a id="schema"></a>
## 8. `schema-example.json`

- [`schema-example.json`](schema-example.json)은 이 플레이북이 정한 **키 레지스트리 모양**과 **`verify --json` 결과의 모양**을 보여 주는 추상 예시다. 값은 전부 플레이스홀더이고 개인 정보·실제 프로젝트 ID는 없다.
- 그대로 복사해 쓰지 말고, 각 저장소에서 키 레지스트리의 정본 위치(예: `env/aliases.schema.json`)를 하나 정해 그쪽을 고친다.

<a id="sources"></a>
## 9. 공식 근거 (2026-12-26 확인)

| 사실 | 공식 출처 | 확인한 것 |
| --- | --- | --- |
| PowerShell 프로파일 종류와 `$PROFILE` | [about_Profiles](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_profiles) | 사용자·호스트별 프로파일이 여러 개 있고 `$PROFILE`은 Current User, Current Host 파일이다. 프로파일 파일은 자동으로 만들어지지 않는다 |
| PowerShell 프로파일 만들기 | [Customizing your shell environment](https://learn.microsoft.com/en-us/powershell/scripting/learn/shell/creating-profiles) | 프로파일 파일과 폴더는 처음에 없다. `if (!(Test-Path -Path $PROFILE)) { New-Item -ItemType File -Path $PROFILE -Force }`로 Current User, Current Host 프로파일을 만든다 |
| Bash 시작 파일 | [Bash Startup Files](https://www.gnu.org/software/bash/manual/html_node/Bash-Startup-Files.html) | 대화형 비로그인 셸은 `~/.bashrc`를 읽는다. 로그인 셸은 `~/.bash_profile`·`~/.bash_login`·`~/.profile` 중 처음 읽히는 하나만 읽는다 |
| Zsh 시작 파일 | [Zsh Files §5.1 Startup/Shutdown Files](https://zsh.sourceforge.io/Doc/Release/Files.html) | `$ZDOTDIR`(미설정이면 `$HOME`) 아래 `.zshenv` → `.zprofile` → `.zshrc` → `.zlogin` 순으로 읽는다 |
| GitHub Actions Variables | [Variables](https://docs.github.com/en/actions/concepts/workflows-and-actions/variables) | 민감하지 않은 설정 정보용이다. 기본적으로 빌드 출력에 마스킹 없이 찍히며, 민감한 정보에는 Secrets를 쓴다고 안내한다 |
| GitHub Actions Secrets | [Secrets](https://docs.github.com/en/actions/concepts/security/secrets) | 암호화해 저장하고 로그 자동 마스킹은 보장되지 않는다. 포크 PR로 트리거된 워크플로에는 Secrets가 전달되지 않는다 |
| GitHub CLI로 Variables·Secrets 관리 | [gh variable set](https://cli.github.com/manual/gh_variable_set) · [gh variable list](https://cli.github.com/manual/gh_variable_list) · [gh secret set](https://cli.github.com/manual/gh_secret_set) · [gh secret list](https://cli.github.com/manual/gh_secret_list) | `gh variable set`·`gh secret set`은 이름과 값을 등록한다. `gh secret list`는 값 없이 이름만 보여 준다 |
| 이름 규칙 | [`../../VAULT_NAMING.md`](../../VAULT_NAMING.md#1-이름-규칙) | `<SCOPE>_<SERVICE>_<ROLE>`, 정규식 `^[A-Z][A-Z0-9]*(_[A-Z0-9]+){2,}$` |

<a id="limits"></a>
## 10. 한계·확인 안 함

- 이 플레이북 폴더에는 **계약과 예시 스키마만** 있고 실행 스크립트는 없다. `setup`·`verify` 구현과 그 테스트의 정본은 실행 저장소(예: `ooMia/ops-infra`의 `scripts/`)에 둔다.
- `pwsh` 7(Windows·Linux·macOS) 기준이다. Windows PowerShell 5.1은 `$PROFILE` 경로와 문법이 달라 검증하지 않았다.
- `fish`·NuShell(`nu`) 등 다른 셸은 프로파일·마커 규칙이 이 플레이북의 대상이 아니다(같은 원칙은 적용할 수 있다).
- `verify --json`의 검사 항목 `id` 이름은 예시다. 저장소 구현마다 다를 수 있고, 계약에 정한 최상위 키와 `PASS`/`WARN`/`FAIL` 값만 같으면 된다.
- `확인 안 함:` GitHub Variables·Secrets 읽기·쓰기 권한이 토큰 종류(GitHub App·PAT·`gh auth`)마다 어떻게 다른지는 사용자 환경에서 실측해야 한다. 작업 전에 `gh variable list -R <owner>/<repo>`로 확인한다(이 저장소의 CI는 `permissions: contents: read`만 쓴다).
- `확인 안 함:` macOS 기본 셸이 `zsh`인 경우 `~/.zshrc` 외에 `.zprofile`·`.zlogin`이 존재할 수 있다. `verify`는 `~/.zshrc` 마커 존재만 확인한다.
