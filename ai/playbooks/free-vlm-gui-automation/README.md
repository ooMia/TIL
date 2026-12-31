# 무료 VLM GUI 자동화 — 5모델 실측 벤치마크와 재사용 설계 (free-vlm-gui-automation)

> **한 줄 결론 (2027-01-01 실측):** Windows 11에서 Notepad 2단계(`+` 새 탭 → 톱니 Settings)를 무료 VLM 5개 경로로 비교했다. **주 경로는 비공개 무료 티어 라우터의 `gemini-3.5-flash-lite`(PKCE OIDC)** — 2/2 좌표 성공·오류 0회. **무료 폴백은 OpenRouter `particle-ai/particle-1:free`** — 2/2 성공·오류 0회. `google/gemma-4-*:free`는 공용 Google AI Studio 풀 `429`로 불안정하고, NVIDIA NIM 직접 호출은 이미지 안전 심사 `503`으로 차단됐다.

> **공개 저장소 위생:** 이 문서와 `scripts/`에는 비공개 라우터 주소·계정 ID·토큰·개인 경로가 없다. 환경 값은 `<PRIVATE_ROUTER_BASE_URL>`·`<OPENROUTER_API_KEY>`·`<LLM_API_KEY>` 플레이스홀더다. 라우터 자체 설치·OpenRouter 무료 키 운용은 [gemini-free-router](../gemini-free-router/README.md)·[openrouter-reviewer](../openrouter-reviewer/README.md)를 본다.

## 모듈 지도

| 모듈 | 내용 | 바로가기 |
| --- | --- | --- |
| 구성 파일 | 이 플레이북의 문서·스크립트 | [파일](#files) |
| 언제 쓰나 · 안티패턴 | 적용 조건과 피해야 할 패턴 | [§1](#when) |
| 실측 벤치마크 | 5개 모델·경로 비교 표와 측정 조건 | [§2](#benchmark) |
| 처음 실패한 원인 | 전체 화면 좌표 이탈·`max_tokens=128`·`openrouter/free` | [§3](#first-fail) |
| 적용한 수정 설계 | `core`/`llm_vendor`/`run` 분리·하드 가드·`policy.json` v2 | [§4](#design) |
| 재현·데모 체크리스트 | 오프라인 `--demo`와 실기 실행 예시 | [§5](#replay) |
| 추가 실측 | `stream=True` 한계·OpenRouter 모델 스냅샷·웹 검색 과금 | [§6](#extra) |
| UIA InvokePattern 3조건 실측 | 가려짐·최소화·Cloaked 실측, Search 예측 반전, `--label` 통제 함정 | [§7](#uia) |
| 공식 문서 | 근거 URL | [§8](#sources) |
| 확인 안 함 · 한계 | 실측하지 않은 항목 | [§9](#unverified) |

<a id="files"></a>
## 구성 파일

| 파일 | 역할 |
| --- | --- |
| `README.md` | 이 문서: 벤치마크 실측, 실패 원인, 설계, 재현 절차, 근거·한계 |
| [`scripts/core.py`](scripts/core.py) | **LLM 의존성 0.** Win32 작업 표시줄 창 판별식, 멀티모니터 가상 화면(`SM_XVIRTUALSCREEN`/`SM_YVIRTUALSCREEN`), diff 크롭·오프셋 복원, `TokenBucket`, `policy.json` v2 실행기, 창 밖 클릭·무변화 저장 차단 |
| [`scripts/llm_vendor.py`](scripts/llm_vendor.py) | 교체 가능한 OpenAI 호환 어댑터(`nim`·`router`·`openrouter`). **표준 라이브러리 `urllib`만 사용**(SDK 없음), `429`/`503` 백오프, `max_tokens=1024`, `finish_reason`·`reasoning_tokens` 로깅 |
| [`scripts/run.py`](scripts/run.py) | CLI 진입점과 오프라인 `--demo`(음수 원점 모의 데스크톱으로 가드·캐시·부분 재학습 검증) |

> `scripts/`는 측정에 쓴 3파일과 같은 로직의 공개 정리본이다(비공개 라우터 주소·로그인 헬퍼 경로 제거). 오프라인 `--demo`는 이 저장소에서 다시 실행해 통과를 확인했다. 정리본을 Windows 실기에서 다시 돌린 것은 [확인 안 함](#unverified)이다.

<a id="when"></a>
## 1. 언제 쓰나 · 안티패턴

**쓴다:** Windows 데스크톱 앱을 반복 클릭으로 조작하는데, 유료 API 없이 무료 티어 VLM으로 좌표를 얻고 싶을 때. 같은 작업을 반복 실행해 LLM 호출을 캐시로 줄이고 싶을 때.

**쓰지 않는다:** DOM·접근성 트리(UI Automation)로 버튼을 찾을 수 있는 작업. 이 플레이북은 그 경우를 우선하지 않는다(비용·정확도 모두 트리가 유리). Windows 11 메모장 `+` 버튼은 UIA `InvokePattern`으로 `0.047s`·LLM 토큰 0으로 눌렀다([§7](#uia)).

| 안티패턴 | 왜 나쁜가 | 대신 |
| --- | --- | --- |
| 전체 가상 데스크톱을 모델에 보내기 | 멀티모니터 음수 원점·다른 창·배경이 섞여 모델이 창 밖을 클릭한다(실측 `rx=-1.26`) | **대상 창만 크롭** + `0..1000` 정규화 |
| `max_tokens=128` | reasoning 토큰이 예산을 다 쓰면 `finish_reason=length`, `content=""` | `max_tokens=1024` 이상 + `finish_reason`·`reasoning_tokens` 로깅 |
| `openrouter/free` 쓰기 | 실패·빈 백엔드로 랜덤 라우팅된다(`503` 후 빈 `content`) | **고정 모델 ID** (`particle-ai/particle-1:free` 등) |
| 클릭 후 변화가 없어도 저장 | 잘못된 좌표가 `policy.json`에 굳는다 | `window diff == False`면 **저장 중단** |
| `rx`/`ry` 검증 없이 클릭 | 창 밖 좌표를 그대로 클릭한다 | `0.0 <= rx, ry <= 1.0` 하드 가드 |
| `stream=True`로 1회 호출 지속 조작 | SSE는 단방향이라 다음 화면을 넣을 수 없다 | 턴마다 요청 + 성공한 스텝은 `policy.json` 캐시 |

<a id="benchmark"></a>
## 2. 실측 벤치마크 (2027-01-01, Windows 11 / Notepad 2단계)

**측정 조건**

- 대상: Windows 11 데스크톱(멀티모니터, 왼쪽 모니터 원점이 음수). 대상 창: Notepad(메모장).
- 2단계 목표: `Click the plus (+) button to open a new tab` → `Click the gear icon to open Settings`.
- 요청: 크롭한 대상 창 JPEG(quality 85) 1장, `temperature: 0.0`, `max_tokens: 1024`, `stream: false`, `0..1000` 정규화 좌표 JSON. 모델·경로마다 **새 `policy.json`**으로 처음부터 탐색.
- 코드: Python 3.12, `core`/`llm_vendor`/`run` 분리, HTTP는 표준 라이브러리 `urllib`만 사용.

| 모델 / 경로 | step 0 (`+`) | step 1 (Settings) | `reasoning_tokens` | 오류 | 판정 |
| --- | --- | --- | --- | --- | --- |
| `gemini-3.5-flash-lite` (비공개 무료 티어 라우터, PKCE OIDC) | `(-462, 253)` · `diff=True` | `(-290, 292)` · `diff=True` | `?` | 0 | **주 경로(Primary)** |
| `particle-ai/particle-1:free` (OpenRouter) | `(-570, 264)` · `diff=True` (기준선보다 약 108px 왼쪽) | `(-290, 297)` · `diff=True` (기준선과 5px 차이) | `289` / `171` | 0 | **최적 무료 폴백** |
| `google/gemma-4-26b-a4b-it:free` (OpenRouter) | `(-468, 265)` · `diff=True` (기준선과 13px 차이) | 실패 | `0` | `429` ×4 (공용 Google AI Studio 풀) | 공용 `429`로 불안정 |
| `google/gemma-4-31b-it:free` (OpenRouter) | 실패 | — | — | `429` ×4 | 공용 `429`로 차단 |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` (NIM 직접) | 실패 | — | — | `503` ×4 (`content safety screening is temporarily unavailable`) | 공용 이미지 안전 심사 장애 지속 동안 기각 |

**상대 좌표(`policy-*.json` 실측, 창 기준 `0..1`)**

| 정책/모델 | step 0 `(rx, ry, diff)` | step 1 `(rx, ry, diff)` | 기준선(`router-v2`) 대비 Δ |
| --- | --- | --- | --- |
| `router-v2` — `gemini-3.5-flash-lite` | `(0.75, 0.04, true)` | `(0.96, 0.13, true)` | 기준 |
| `particle` — `particle-ai/particle-1:free` | `(0.62, 0.07, true)` | `(0.96, 0.15, true)` | step 0: `Δrx=-0.13`, `Δry=+0.03` · step 1: `Δrx=0.00`, `Δry=+0.01` |
| `gemma26b` — `google/gemma-4-26b-a4b-it:free` | `(0.74, 0.07, true)` | HTTP `429`로 차단(스텝 없음) | step 0: `Δrx=-0.01`, `Δry=+0.03` |

- 기준선(baseline)은 `gemini-3.5-flash-lite`의 좌표다. `diff=True`는 **대상 창 안의 일부 픽셀이 바뀌었다**는 뜻일 뿐, 의도한 `+` 버튼을 정확히 눌렀다는 뜻은 아니다. 예를 들어 `particle`의 step 0은 기준선보다 `Δrx=-0.13` 왼쪽이라 다른 탭/영역을 눌렀을 가능성이 있다. 의미적 확인(semantic confirmation)이나 VLM 좌표의 UIA 대조는 하지 않았다([확인 안 함](#unverified)). 교차 모델 근접도(5px·13px)만 측정했다. UIA `InvokePattern` 자체의 3조건 실측은 [§7](#uia)에서 따로 다룬다.
- `gemini-3.5-flash-lite`의 정확한 `reasoning_tokens`는 응답 필드에 오지 않아 `?`로 둔다.

<a id="first-fail"></a>
## 3. 처음 실행이 실패한 원인

| 원인 | 관찰된 증상 | 수정 |
| --- | --- | --- |
| 전체 가상 데스크톱 스크린샷(음수 왼쪽 원점 포함) | 모델이 창 밖을 클릭: `(-1215, 308)`, `rx = -1.26`. step 1은 `expect_diff=False`였는데도 `policy.json`에 저장됨 | 대상 창만 크롭 + `0..1000` 정규화 + `rx`/`ry` 경계 가드 + `diff=False` 저장 차단 |
| `max_tokens=128` | reasoning 가능 모델(OpenRouter 경유)에서 `content=""` 빈 응답 | `max_tokens=1024`, `finish_reason`·`reasoning_tokens` 로깅 |
| `openrouter/free` 랜덤 라우팅 | `503` 후 빈 `content`로 실패하는 백엔드에 배정 | 모델 ID를 명시적으로 고정(`LLM_MODEL`), 비교 시 모델·경로별 새 `policy` 파일 |

<a id="design"></a>
## 4. 적용한 수정 설계 — `core` / `llm_vendor` / `run` 분리

| 계층 | LLM 의존성 | 핵심 내용 |
| --- | --- | --- |
| `core.py` | 없음 | Win32 작업 표시줄 표준 창 판별식(`GW_OWNER`·`DWM cloaked`·`WS_EX_TOOLWINDOW`/`WS_EX_APPWINDOW`), 멀티모니터 가상 화면 좌표(`SM_XVIRTUALSCREEN`/`SM_YVIRTUALSCREEN`), diff 크롭과 데스크톱 오프셋 `(x0, y0)` 복원, 스레드 안전 `TokenBucket`(기본 38 rpm / capacity 4), `policy.json` v2 실행기 |
| `llm_vendor.py` | 어댑터만 | `nim`·`router`·`openrouter` 교체 가능. **표준 라이브러리 `urllib`만 사용**. `429`/`503` 지수 백오프(`Retry-After` 우선), `temperature=0.0`, `max_tokens=1024`, 크롭 창만 전송, `0..1000` 정규화 프롬프트, 응답의 `finish_reason`·`reasoning_tokens` 1줄 로깅 |
| `run.py` | 진입점 | `--vendor` 선택, `--demo` 오프라인 자가 검증(음수 원점 모의 데스크톱·캐시 히트·부분 재학습) |

- **`policy.json` v2 부분 재학습:** 캐시가 있는 스텝은 LLM 호출 0회로 클릭·diff 검증한다. 스텝이 stale이면 **그 스텝만** `enable_thinking=True`로 재학습한다(초기 탐색은 `False`). 각 스텝은 `goal`·`rx`·`ry`(창 기준 0..1)·`wait_sec`·`expect_diff`를 저장하며, **`window diff == False`인 스텝은 저장하지 않는다.**
- **경계 하드 가드(실제 코드와 같은 형태):**

```python
def guard_click_window(abs_x, abs_y, left, top, w, h):
    """창 밖 좌표면 클릭 전에 중단한다."""
    rx = round((abs_x - left) / w, 4)
    ry = round((abs_y - top) / h, 4)
    if not (0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0):
        raise RuntimeError(
            f"predicted click ({abs_x}, {abs_y}) is outside window "
            f"(rx={rx}, ry={ry}) — aborted click"
        )
    return rx, ry
```

```python
def map_crop_xy_to_virtual_screen(crop_xy, offset, crop_size, normalized_1000=True):
    """0..1000 또는 크롭 픽셀 좌표를 음수 포함 Win32 가상 화면 좌표로 되돌린다."""
    x0, y0 = offset
    cw, ch = crop_size
    cx, cy = crop_xy
    if normalized_1000:
        cx = round(cx * cw / 1000)
        cy = round(cy * ch / 1000)
    return int(x0) + int(cx), int(y0) + int(cy)
```

```python
def assert_window_changed(changed, step_idx, abs_x, abs_y):
    """변화 없는 클릭은 정책에 저장하지 않고 중단한다."""
    if not changed:
        raise RuntimeError(
            f"step {step_idx}: click ({abs_x}, {abs_y}) produced no window diff "
            "— not saved to policy"
        )
```

```python
def click_prompt(goal, cw, ch):
    """모델이 이미지 기준 0..1000 정규화 좌표만 돌려주게 고정한다."""
    return (
        f"Goal: {goal}\n"
        f"This image is the cropped target window ({cw}x{ch}).\n"
        'Return ONLY JSON: {"xy": [x, y], "normalized": true} '
        "with x, y in 0..1000 relative to this cropped window image "
        "(0,0 = top-left of this image, 1000,1000 = bottom-right of this image)."
    )
```

- `TokenBucket`은 코드에서 `router` 30 rpm / capacity 4, `openrouter` 20 rpm / capacity 3, `nim` 38 rpm / capacity 4로 둔다(무료 한도 안전 마진).

<a id="replay"></a>
## 5. 재현·데모 체크리스트

### 오프라인 자가 검증(네트워크·API 키 없음)

```bash
cd ai/playbooks/free-vlm-gui-automation
python3 -B scripts/run.py --demo
```

기대 출력의 마지막 줄:

```text
[demo] PASS: TokenBucket, negative-origin diff+offset, cache-hit(0 LLM), partial stale retry(thinking=True)
```

- 이 `--demo`는 ① `TokenBucket` ② 음수 원점 diff+오프셋 복원 ③ 1회차 학습 → 2회차 캐시 히트(`llm_calls: 0`) ④ stale 스텝만 `thinking=True`로 재학습하다가 `diff=False`면 저장 없이 중단을 검증한다.
- `run.py`는 `uv` PEP 723 인라인 메타데이터(`pillow>=10`)를 포함하므로 `uv run scripts/run.py --demo`도 가능하다(Pillow가 이미 있으면 `python3 -B`로 충분).

### 실기 실행 예시 — 주 경로(`router`, PKCE OIDC)

```bash
cd ai/playbooks/free-vlm-gui-automation/scripts
export LLM_BASE_URL="<PRIVATE_ROUTER_BASE_URL>"
export LLM_API_KEY="<LLM_API_KEY>"   # 비밀값은 셸·금고에서만, 로그·파일에 남기지 않는다
python3 -B run.py --vendor router --policy policy-router-v2.json --task-id bench \
  --window "메모장" \
  --step "Click the plus (+) button to open a new tab" \
  --step "Click the gear icon to open Settings"
```

### 실기 실행 예시 — 무료 폴백(`openrouter`, 고정 모델 ID)

```bash
cd ai/playbooks/free-vlm-gui-automation/scripts
export OPENROUTER_API_KEY="<OPENROUTER_API_KEY>"
export LLM_MODEL="particle-ai/particle-1:free"
python3 -B run.py --vendor openrouter --policy policy-particle.json --task-id bench \
  --window "메모장" \
  --step "Click the plus (+) button to open a new tab" \
  --step "Click the gear icon to open Settings"
```

실측 당시 `particle-ai/particle-1:free` 로그:

```text
[llm] model=particle-ai/particle-1:free finish=stop reasoning_tokens=289
[LEARNED] step 0 -> (-570, 264) thinking=False expect_diff=True
[llm] model=particle-ai/particle-1:free finish=stop reasoning_tokens=171
[LEARNED] step 1 -> (-290, 297) thinking=False expect_diff=True
[done] stats={'cache_hits': 0, 'llm_calls': 2, 'stale_retries': 0} policy=policy-particle.json
```

### 체크리스트

- [ ] `python3 -B ai/playbooks/free-vlm-gui-automation/scripts/run.py --demo` → `[demo] PASS ...`
- [ ] 비교할 때 모델·경로마다 **새 `policy-*.json`**을 쓴다(이전 모델 캐시 재사용 금지)
- [ ] 같은 창 크기·위치, 같은 두 `--step` 문장으로 비교한다
- [ ] 각 요청 로그의 `finish=stop`·`reasoning_tokens`와 `[LEARNED] ... expect_diff=True`를 확인한다
- [ ] `429`/`503`이면 백오프 재시도 횟수와 최종 실패를 기록한다(성공한 스텝만 `policy`에 남는다)
- [ ] `bash ai/tests/run.sh`, `python3 -B ai/scripts/check-frontmatter.py`, `bash ai/scripts/check-allowed-paths.sh origin/main`, `git diff --check` 통과

<a id="extra"></a>
## 6. 추가 실측 (2027-01-01)

- **`stream=True`는 단방향 SSE다.** 응답 조각을 빨리 받을 뿐, 클릭 → 화면 변경 → 다음 스크린샷 확인 같은 폐루프 OS UI 조작을 1회 HTTP 호출로 이어 갈 수 없다. 턴마다 새 요청이 필요하며, 진짜 절감은 `policy.json` 캐싱(2회차 LLM 0회)에서 나온다(2회차 `llm_calls=0`은 오프라인 `--demo`에서만 확인).
- **OpenRouter `/api/v1/models` 라이브 스냅샷(2027-01-01):** 총 `489`개 중 `:free` `14`개, 그중 이미지 입력(VL)은 `5`개 — `google/gemma-4-26b-a4b-it:free`, `google/gemma-4-31b-it:free`, `particle-ai/particle-1:free`, `nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`.
- **OpenRouter 웹 검색은 `:free` 모델에서도 별도 과금이다.** `openrouter:web_search` 서버 툴(구 `:online`은 deprecated)은 `Parallel` `$0.001–$0.005`, `Perplexity` `$0.005`, `Exa` `$0.007–$0.015`, `Firecrawl` `$0.005 + $0.0125/result`다. 그래서 내장 무료 웹 검색 모델은 OpenRouter에 `0`개다.
- **조사 순서 교훈:** 이 벤치마크는 외부 Search로 baseline·반증을 먼저 받고([search-verification](../../skills/search-verification/SKILL.md) 템플릿 C), 로컬 Windows에서 실측 교차검증하는 순서로 진행했다.

<a id="uia"></a>
## 7. UIA InvokePattern 3조건 실측 (2027-01-01, Windows 11 한국어 메모장)

> **결론:** Windows 11 메모장(WinUI 3/XAML Islands) `+` 버튼(`AutomationId='AddButton'`, `Name='새 탭 추가'`)은 **가려짐·최소화 상태에서는 `InvokePattern.Invoke()`로 새 탭을 만들 수 있고**(`0.047s`, LLM 토큰 0, 마우스 이동 0px), **다른 가상 데스크톱(`DWMWA_CLOAKED=2`)에서는 UIA 트리가 접혀 찾을 수 없다.** 외부 Search baseline은 `Cloaked` 조건부 채택·`Minimized` 보류를 예측했지만 실측은 **정반대**였다. 단, `Invoke()`는 포그라운드 포커스를 탈취한다.

**방법:** Python 3.12 + `comtypes`로 `UIAutomationCore.dll`(`IUIAutomation`)을 불러 최상위 HWND 기준 `TreeScope.Descendants`를 탐색하고, `AutomationId='AddButton'`·`Name='새 탭 추가'`(한국어 Windows 11 메모장) 버튼에 `IUIAutomationInvokePattern.Invoke()`를 호출했다. 스크립트는 `SetCursorPos`·`SetForegroundWindow`를 호출하지 않는다. 판정 기준은 3조건: ① 전후 `GetForegroundWindow()` HWND와 `GetCursorPos()`가 불변 ② `Invoke()`가 오류 없이 `2.0s` 안에 반환 ③ 같은 HWND 안 `ControlType.TabItem` 수가 `+1`.

| 창 상태 | 실제 `state` | `buttons` | `AddButton` | `Invoke()` | 탭 증감 | 마우스 이동 | 포그라운드 (`gate1`) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 가려짐 (Occluded) | `minimized: False, cloaked: 0` | 21 | 노출 (`offscreen=False`) | 성공 (`0.047s`) | `3 → 4` (사용자 확인) | 0px | 탈취 (`461278 → 66378`) |
| 최소화 (Minimized) | `minimized: True, rect: [-32000, -32000, -31801, -31966]` | 21 | 노출 (`offscreen=False`) | 성공 (`0.047s`) | `3 → 4` (사용자 확인) | 0px | 탈취 (`461278 → 66382`) |
| 가상 데스크톱 (Cloaked) | `minimized: False, cloaked: 2` | 3 | 미 노출 | 실행 불가 | `tabs_before=0` (실패) | - | - |

- 탭 증감의 `(사용자 확인)`은 `Invoke()` 뒤 새 탭이 생긴 것을 사용자가 화면으로도 확인했다는 뜻이다. `gate1`은 포그라운드 불변 조건이며 마우스 이동은 두 상태 모두 `0px`였다.
- **외부 Search baseline 예측과 실측 반전:** baseline은 `Occluded`·`Cloaked`를 조건부 채택, `Minimized`는 창이 `-32000` 오프스크린으로 이동하고 가시성 검사에서 걸릴 수 있어 실측 통과 전 보류로 봤다. 실측에서는 `Minimized`(`rect` 원점 `-32000`)여도 버튼 `21`개가 그대로 살아 있었고 `AddButton`이 `offscreen=False`로 노출돼 `0.047s` 만에 새 탭이 생겼다. 반대로 `cloaked: 2`(다른 가상 데스크톱)는 트리가 `buttons=3`·`tabs=0`으로 접혀 `AddButton`을 찾지 못했다.
- **포커스 탈취 주의:** 마우스 커서는 `0px` 이동했지만 `AddButton.Invoke()` 호출 자체가 메모장으로 포그라운드를 가져갔다. 최소화 상태에서는 최상위 HWND `66378`이 아니라 다른 HWND `66382`가 포그라운드가 됐다.

**초기 통제 실행(`--label` 함정) — 창 상태를 만들지 않은 라벨**

처음 실행은 `--label occluded`/`minimized`/`cloaked` 이름표만 바꾸고 **창 상태를 실제로 바꾸지 않았다.** 세 번 모두 `minimized: False, cloaked: 0`(그냥 열린 메모장)으로 측정돼 `tabs 6→7→8→9`(`0.047~0.125s`, 커서 `0px`, 메모장이 처음부터 포그라운드가 아니었던 실행은 포그라운드 탈취)만 남았다. 이 통제 실행으로 확인된 것은 `AutomationId='AddButton'`·`Name='새 탭 추가'`와 포커스 탈취뿐이다.

**규칙: 로그 라벨은 창 상태를 만들지 않는다 — 측정 전에 `IsIconic()`과 `DWMWA_CLOAKED`를 기록하고 기대 상태인지 assert한다.**

**파이프라인 적용 순서**

1. 대상 HWND의 `DWMWA_CLOAKED == 0`인지 먼저 확인한다(`cloaked != 0`이면 UIA 단계를 건너뛴다).
2. UIA에서 목표 컨트롤의 `InvokePattern`을 찾으면 `Invoke()`를 우선한다 — `0.047s`, LLM 토큰 0, 가려짐·최소화에서 동작한다.
3. UIA가 컨트롤을 노출하지 못할 때만 VLM 스크린샷/클릭(§2~§5)으로 폴백한다.

<a id="sources"></a>
## 8. 공식 문서

- OpenRouter Free Models Router(`openrouter/free`·응답 `model`): <https://openrouter.ai/docs/guides/routing/routers/free-router>
- OpenRouter Reasoning Tokens(`max_tokens`가 reasoning과 가시 출력을 합산, `finish_reason=length` 시 빈 `content`): <https://openrouter.ai/docs/guides/best-practices/reasoning-tokens>
- OpenRouter Errors and Debugging: <https://openrouter.ai/docs/api_reference/errors-and-debugging>
- OpenRouter API Parameters(`max_tokens`·`temperature` 등): <https://openrouter.ai/docs/api_reference/parameters>
- OpenRouter Pricing(무료 모델 한도 20 RPM / 일 50회, `$10` 이상 크레딧 계정 1,000회): <https://openrouter.ai/pricing>
- OpenRouter FAQ: <https://openrouter.ai/docs/faq>
- OpenRouter Web Search 플러그인(별도 과금): <https://openrouter.ai/docs/guides/features/plugins/web-search>
- OpenRouter Online Variant(`:online` deprecated, `openrouter:web_search` 권장): <https://openrouter.ai/docs/guides/routing/model-variants/online>
- NVIDIA NIM Nemotron 3.5 Super VL API Reference(`nvidia/nemotron-3.5-super-vl-120b-a12b`, Base URL `https://integrate.api.nvidia.com/v1`): <https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/apireference>
- Win32 `GetSystemMetrics`(`SM_XVIRTUALSCREEN`·`SM_YVIRTUALSCREEN`): <https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getsystemmetrics>
- Win32 `DWMWA_CLOAKED`(DWM cloaked 창 제외): <https://learn.microsoft.com/en-us/windows/win32/api/dwmapi/ne-dwmapi-dwmwindowattribute>
- UIA Invoke 컨트롤 패턴(`Invoke()`는 즉시 반환해야 하며, 호출 뒤 결과는 별도 재조회로 판정): <https://learn.microsoft.com/en-us/dotnet/framework/ui-automation/implementing-the-ui-automation-invoke-control-pattern>
- Microsoft `winapp` CLI UI Automation(`TreeScope.Descendants` 탐색·`invoke` 흐름): <https://learn.microsoft.com/en-us/windows/apps/dev-tools/winapp-cli/ui-automation>
- 이 저장소의 관련 플레이북: [gemini-free-router](../gemini-free-router/README.md) · [openrouter-reviewer](../openrouter-reviewer/README.md)

<a id="unverified"></a>
## 9. 확인 안 함 · 한계

- **정답 픽셀·의미적 정확도(사람의 스크린샷 대조, VLM 좌표의 UIA 검증):** 확인하지 않았다. `diff=True`는 대상 창 안의 일부 픽셀이 바뀌었다는 것만 증명한다. 의도한 `+` 버튼을 눌렀는지는 별개이며, 예를 들어 `particle`의 step 0은 `Δrx=-0.13`으로 다른 탭/영역을 눌렀을 가능성이 남는다. 측정한 것은 `diff=True`와 모델 간 상대 좌표 차이(`5px`·`13px`, `Δrx`/`Δry`)뿐이다. UIA `InvokePattern` 자체의 3조건 실측은 [§7](#uia)에서 별도로 했다.
- **`Invoke()` 뒤 포그라운드 복구:** `SetForegroundWindow(fg_before)`로 원래 포그라운드 창을 되돌리는 동작은 확인하지 않았다(실측 스크립트는 `SetForegroundWindow`를 호출하지 않았다).
- **`cloaked=2`에 남은 버튼 3개의 정체·클래스와 HWND `66382`의 정체·클래스:** 확인하지 않았다. 관찰한 것은 개수(`buttons=3`, `tabs_before=0`)와 포그라운드 HWND 값이 `66378`이 아니라 `66382`였다는 점뿐이다.
- **다른 Windows 11 빌드·영어 로케일의 `AutomationId`:** 확인하지 않았다. 실측은 한국어 Windows 11 메모장의 `AddButton`·`새 탭 추가` 1건이다.
- **메모장 외 앱(WinUI 3·Electron·브라우저):** 확인하지 않았다. UIA `InvokePattern` 동작은 메모장 1개 앱에서만 측정했다.
- **`gemini-3.5-flash-lite`의 정확한 `reasoning_tokens`:** 응답 필드에 오지 않아 확인하지 못했다(`?`).
- **실 Windows에서 `policy.json` 2회차 `llm_calls=0`:** 확인하지 않았다. 오프라인 `--demo`에서만 확인했다.
- **NVIDIA NIM 일일 한도·데이터 정책:** 확인하지 않았다. `503`은 이미지 안전 심사 게이트 장애로 관찰됐고, 한도·보존 정책은 공식 문서로 확정하지 않았다.
- **공개 정리본 `scripts/`의 Windows 실기 재실행:** Linux 샌드박스에서 오프라인 `--demo`만 다시 확인했다. Windows 11에서 이 정리본을 그대로 다시 돌려 같은 좌표를 재현하는 것은 확인하지 않았다.
- **후보 VL 모델의 공식 좌표계 스펙:** 각 모델이 기본으로 어떤 좌표계(절대 픽셀 vs `0..1000`)를 내는지는 공식 문서로 확인하지 않았다. 이 플레이북은 프롬프트로 `0..1000` 정규화를 강제하고 경계 검증으로 막는다.
