# TTS·VC 로컬 녹음 UI/UX PoC (`tts-vc-recorder`)

한국어 TTS·VC 학습 데이터를 모을 때 사람이 반복해서 하는 실수를 줄이도록 만든 **브라우저 단일 파일 녹음 도구**와 **같은 기준의 Python 검증 스크립트**다. 외부 CDN·빌드·백엔드 서버·npm 설치가 **0개**이며, `recorder/index.html` 파일 하나를 Windows/macOS 브라우저로 열면 바로 동작한다. 녹음·분석·저장은 모두 브라우저 안에서 처리하고 서버로 보내지 않는다.

> 기준일: 2026-12-22(KST) · **2026-12-28(KST) 품질 게이트 11항목 동기화**. 스크립트는 Python 3 표준 라이브러리만 쓴다. 실제 개인 음성은 저장소에 넣지 않는다(`.gitignore`의 `*.wav`, `data/`).
>
> 11항목 게이트·실제 마이크 설정 표시·본인 기준(baseline)은 비공개 [`ooMia/korean-tts-kit`](https://github.com/ooMia/korean-tts-kit) `recorder/` 구현을 이 플레이북 경로에 맞춰 동기화한 것이다 — [PR #10](https://github.com/ooMia/korean-tts-kit/pull/10)(`7ea0dc4`, 5 → 11항목·`ref_<sha12>.wav` 캐시 버스팅) · [PR #12](https://github.com/ooMia/korean-tts-kit/pull/12)(`f8ac377`, P0 `base_muffled` 분기가 3.4kHz 고역 비율 임계값 `BAND_FAIL_DB` 재사용).

## 0. 구성 파일

| 파일 | 역할 |
| --- | --- |
| [`recorder/index.html`](recorder/index.html) | 단일 HTML/CSS/Vanilla JS 녹음 UI. 방 체크·대본/자동 파일명·녹음/게이트·합성 비교 청취·take 기록/매니페스트. 순수 함수는 `/* CORE_START */` … `/* CORE_END */` 구획에 있다. |
| [`scripts/quality_gate_cli.py`](scripts/quality_gate_cli.py) | 녹음 `.wav` 파일/폴더를 브라우저와 **같은 11항목 최악 불량 게이트**로 일괄 재검증하고 JSON/마크다운 리포트를 출력한다. |
| [`scripts/generate_bad_examples.py`](scripts/generate_bad_examples.py) | 합성 비교 샘플 WAV 4종(`ok_reference.wav`, `bad_clipping.wav`, `bad_too_quiet.wav`, `bad_noisy.wav`)과 합성 메타 JSON을 생성한다. |
| [`scripts/test_recorder.py`](scripts/test_recorder.py) | `unittest` 테스트. 합성 WAV 생성·게이트 판정·CLI 리포트/종료 코드·HTML 정적 검사·Node.js(있으면) CORE 단위 검증. |
| [`.gitignore`](.gitignore) | `__pycache__/`, `*.pyc`, `*.wav`, `data/` |

## 1. 실행 방법

> ⚠️ **녹음은 이 폴더의 `data/` 아래에 두고, 모든 명령은 이 폴더(`ai/playbooks/tts-vc-recorder`)에서 실행한다.** [`.gitignore`](.gitignore) 는 이 폴더만 막는다. 저장소 루트에 `data/` 를 만들면 내 목소리 녹음이 공개 저장소에 올라갈 수 있다.

### 1.1 파일 더블클릭 (`file://`)

1. `recorder/index.html`을 Chrome 또는 Edge(권장)로 연다.
2. 첫 마이크 사용 시 주소창 또는 브라우저가 권한을 물으면 **허용**을 누른다.
3. 1번 카드의 **① 3초 침묵 녹음**부터 진행한다.

> **`file://` 마이크 권한 주의사항**: 브라우저·OS 조합에 따라 `file://` 페이지에서 마이크 권한이 차단될 수 있다. 페이지 상단에도 안내가 뜨고, 마이크 시작이 실패하면 오류 메시지로 로컬 서버 사용을 안내한다. 이때는 아래 1.2를 쓴다.

### 1.2 로컬 HTTP 서버 (마이크 권한이 막히면)

이 폴더에서 정적 서버를 띄우고 `http://localhost`(보안 컨텍스트)로 접속한다. Python만 있으면 된다.

```bash
cd ai/playbooks/tts-vc-recorder
python3 -m http.server 8000
# Windows PowerShell: py -m http.server 8000   (또는 python -m http.server 8000)
```

브라우저에서 <http://localhost:8000/recorder/> 를 연다. 마이크를 다 쓴 뒤 서버는 `Ctrl+C`로 끈다.

### 1.3 저장에 관한 주의

take 기록과 매니페스트는 **페이지 메모리에만** 있다. 새로고침하거나 탭을 닫으면 사라지므로, 녹음이 끝나면 각 take의 **원클릭 WAV 저장**과 4번 카드의 **`recordings.jsonl` 다운로드**를 먼저 끝내고 같은 폴더에 보관한다.

## 2. 핵심 기능 4가지

### 2.1 녹음 전 방 체크 (Pre-flight Room Check)

- **① 3초 침묵 녹음**: 아무 말 없이 3초 동안 입력을 받아 배경 소음(noise floor)의 RMS dBFS를 잰다.
- **② 3초 테스트 발성**: 평소 목소리로 3초 동안 발성해 피크·RMS를 재고, 추정 SNR(테스트 발성 RMS − 배경 소음 dBFS)을 계산한다.
- **신호등 판정**: `좋음` / `주의` / `재조정 필요`와 위치별 힌트를 보여 준다.

| 판정 | 배경 소음(RMS) | 추정 SNR | 테스트 발성 |
| --- | --- | --- | --- |
| 좋음 | -55 dBFS 이하 | 30 dB 이상 | 피크 < -0.1 dBFS, RMS ≥ -28 dBFS |
| 주의 | -45 dBFS 이하(-55 초과) | 20 dB 이상(30 미만) | RMS ≥ -35 dBFS(경고 구간 포함) |
| 재조정 필요 | -45 dBFS 초과 | 20 dB 미만 | 피크 ≥ -0.1 dBFS(클리핑) 또는 RMS < -35 dBFS |

힌트에는 마이크 거리(입에서 15–30cm), 선풍기·에어컨·환풍기·냉장고 같은 지속 소음원, 입력 게인(클리핑이면 3~6 dB 낮추기, 저볼륨이면 올리기), PC 팬·생활 소음 회피가 상황별로 나온다. 방 체크를 건너뛰어도 녹음은 가능하며, 그때는 품질 게이트가 각 파일의 조용한 구간으로 배경 잡음을 추정한다.

### 2.2 대본 관리 & 자동 파일명 표준화 (Human Error 0건)

- **대본 불러오기**: `prompts.jsonl`(각 줄 `{"prompt_id"|"id"|"utt_id", "text"|"transcript", "license"}`)과 `prompts.tsv`(헤더 있음/없음 모두)를 읽는다. `tts-vc-pipeline`의 `prompt_id  char_len  stratum  text` 헤더도 그대로 읽고, 바로 시험할 수 있는 **내장 샘플 대본 5문장**도 있다.
- **목적 선택**: `read`(낭독) 또는 `shadow`(섀도잉).
- **파일명 자동 생성**: `{purpose}_{prompt_id}_take{NN}.wav` (예: `read_p0001_take01.wav`). 사용자가 파일명을 직접 입력하지 않는다. `prompt_id`는 파일명에 안전한 문자만 남기고(한글·공백·특수문자는 `_`로 치환, 비면 `prompt`) 정규화한다.
- **take 자동 증가·덮어쓰기 방지**: 파일명이 같아지는 녹음끼리 세어 기존 최대 take + 1이 다음 take가 된다(`가1`과 `나1`은 둘 다 `read_1_take01.wav` 가 되므로 번호를 이어서 쓴다). 재녹음 버튼을 누르면 `takeNN`이 자동 증가하고, 기존 take는 `accepted`(게이트 통과·경고) 또는 `rejected`(게이트 불량) 상태로 목록에 남는다. 같은 이름이 이미 있으면 저장을 중단하는 충돌 검사도 있다.
- **`recordings.jsonl` 다운로드**: 4번 카드 버튼으로 모든 take의 매니페스트를 한 번에 받는다. 행에는 UTC ISO 타임스탬프와 아래 필드가 들어가며, 대본에 라이선스가 없을 때 고르는 선택지는 `tts-vc-pipeline` 허용 목록(`CC-BY-4.0`, `CC0-1.0`, `MIT`, `Apache-2.0`)이다.

| 필드 | 설명 |
| --- | --- |
| `created_at` | 녹음 시작 시각(UTC ISO 8601, `...Z`) |
| `prompt_id`, `purpose`, `take` | 대본 번호, `read`/`shadow`, 자동 증가 take 번호 |
| `filename`, `audio` | 표준 파일명. `audio`는 `tts-vc-pipeline`의 `audio` 필드와 맞춘 같은 값 |
| `text`, `speaker`, `language` | 대본 원문, 화자 표기(기본 `speaker1`), `ko` |
| `duration_sec`, `sample_rate`, `channels` | 실제 녹음 길이(초), 샘플레이트(보통 48000), 1(모노) |
| `license` | 대본에 적힌 라이선스. 대본에 없으면 화면에서 고른 값 |
| `status`, `accepted` | `accepted`/`rejected`와 불리언 |
| `quality_gate` | 게이트 11항목 결과 전체(판정·수치·사유·임계값 JSON) |

### 2.3 녹음 직후 "최악의 경우" 자동 품질 게이트 (Hard-Fail Gate)

브라우저 `MediaRecorder`의 Opus/WebM 압축을 피하고, Web Audio API로 받은 Float32 PCM을 **직접 비압축 Mono 16-bit PCM WAV**로 인코딩한다. 우선 **인라인 Blob `AudioWorkletNode`**를 쓰고, `file://`(opaque origin)처럼 Blob URL 모듈 로딩이 막히는 환경에서는 같은 인라인 소스를 data URL로 한 번 더 시도하며, `AudioWorklet`을 쓸 수 없는 브라우저에서는 **`ScriptProcessorNode`**로 자동 대체한다. 마이크는 `echoCancellation: false`, `noiseSuppression: false`, `autoGainControl: false`로 요청해 실제 레벨을 보존한다.

녹음을 중지하면 즉시 11항목을 검사해 `통과` / `경고` / `불량 - 재녹음 권장` 배지, 실패·경고 사유, 항목별 측정값을 보여 주고, `<audio controls>`로 바로 들어보기, **원클릭 WAV 저장**, **다음 문장**, **재녹음(take+1)** 버튼을 제공한다. 녹음 전에는 `track.getSettings()`로 **실제 적용된 마이크 설정**(장치명·샘플레이트·`echoCancellation`·`noiseSuppression`·`autoGainControl`)을 보여 주고, 보정이 하나라도 ON이면 경고 배너를 띄운다.

| 항목 | 통과 | 경고 | 불량 | 비고 |
| --- | --- | --- | --- | --- |
| 클리핑 | `abs(s) >= 0.999` 샘플 0개 | — | 1개 이상 | 샘플 수·비율 표시 |
| 무음/저볼륨 | RMS ≥ -30 dBFS | -40 ≤ RMS < -30 | RMS < -40 | 전체 RMS dBFS |
| 길이 | 3.0–10.0초 | — | 3.0초 미만 또는 10.0초 초과 | 기본 범위 |
| 앞뒤 과도한 침묵 | 앞·뒤 모두 ≤ 800ms | 800ms 초과 | 1500ms 초과 | 활성 임계값 = `min(-30, max(-50, noise_floor+10))` dBFS |
| 추정 SNR | ≥ 25 dB | 15 ≤ SNR < 25 | < 15 dB | 방 체크 noise floor 사용, 없으면 20ms 프레임 하위 10%로 파일 추정 |
| 최대 음량(Peak) | ≤ -3.0 dBFS | -3.0 초과 | -1.0 dBFS 초과 | 목표 -12 ~ -6 dBFS |
| 선명도 | 본인 기준 대비 -4 dB 이내 | -4 dB 초과 낮음 | -6 dB 초과 낮음 (기준 표본 10개부터) | 활성 프레임 2~5kHz − 100~500Hz (dB) |
| 말소리 음량 일관성 | 본인 기준 대비 ±4 dB 이내 | ±4 dB 초과 | ±6 dB 초과 (기준 표본 10개부터) | 활성 구간 평균 RMS. 기준 없으면 권장 -27~-17 dBFS 안내만 |
| 녹음 대역폭 | 3.4kHz 이상 고역 비율 ≥ -35 dB | < -35 dB | < -42 dB | 3.4kHz 저역통과 컷(먹먹함) 감지 |
| DC 오프셋 | 평균 샘플 ±0.01 이내 | ±0.01 초과 | — | 보조 검사 |
| 과도한 내부 침묵 | 활성 구간 사이 빈 구간 ≤ 800ms | 800ms 초과 | — | 보조 검사 |

SNR의 활성 구간은 배경 잡음보다 6 dB 이상 큰 20ms 프레임으로 본다. 선명도·대역폭은 활성 프레임(4항 Blackman-Harris 창, 최대 32개)의 FFT 대역 에너지 비로 잰다. 본인 기준(baseline)은 통과한 학습 녹음(불량이 아닌 것)의 중앙값이며 `{"samples", "clarity_db", "active_rms_dbfs"}` JSON으로 주고받는다. 디지털 무음은 -120 dBFS로 표시한다. 같은 로직의 순수 함수(`buildStandardFilename`, `parsePromptsText`, `analyzePcmSamples`, `encodeMono16Wav`, `buildManifestRow`, `measureLevel`, `evaluateRoomCheck`, `evaluateMicSettings`)는 `index.html` 안 `/* CORE_START */` … `/* CORE_END */`에 있으며 테스트 스크립트가 추출해 검증한다.

### 2.4 나쁜 사례 비교 청취 패널

외부 음원 없이 브라우저에서 즉석 합성한 4종을 버튼으로 재생한다: ① 정상 기준 신호 ② 클리핑 왜곡 ③ 저볼륨 ④ 과도한 배경 노이즈. 각 버튼 옆에는 게이트 판정도 함께 표시한다.

> ⚠️ **네 신호는 실제 사람 목소리가 아니라 코드로 합성한 참고 신호다.** 음질 비교 시연용이며 학습 데이터로 쓰지 않는다. 화면에도 같은 경고를 표시한다. 같은 4종을 오프라인 파일로 만들려면 `scripts/generate_bad_examples.py`를 쓴다(출력 폴더의 `bad_examples_meta.json`에 `synthetic: true`, `not_for_training: true` 명시).

## 3. Python 스크립트

### 3.1 `quality_gate_cli.py` — 같은 게이트를 CLI로 일괄 재검증

```bash
# 파일 하나
python3 scripts/quality_gate_cli.py data/recordings/read_p0001_take01.wav

# 폴더 전체(하위 *.wav 재귀) + 방 체크 noise floor 적용 + JSON 리포트
python3 scripts/quality_gate_cli.py data/recordings \
  --noise-floor-dbfs -62.0 --format json --json-out data/reports/gate.json --md-out data/reports/gate.md
```

- 옵션: `--noise-floor-dbfs`(없으면 파일별 추정), `--min-sec`/`--max-sec`(기본 3.0/10.0), `--baseline FILE`(본인 기준 JSON), `--baseline-out FILE`(이번에 검사한 불량 아닌 파일로 기준을 계산해 저장), `--format md|json`, `--json-out`, `--md-out`.
- 11항목과 임계값은 `recorder/index.html`의 CORE와 같다. **단일 HTML 요구사항 때문에 공유 모듈로 묶지 않았으므로, 한쪽 임계값을 바꾸면 다른 쪽도 함께 바꿔야 한다.**
- 대역폭·선명도 임계값은 합성 신호로 맞춘 초안이다(3.4kHz 저역통과 컷 -78 dB → 불량, 정상 합성 -26 dB → 통과). 실제 녹음으로 다시 맞춘다.
- 16-bit PCM WAV를 읽는다. 채널이 2개 이상이면 모노로 평균 다운믹스하되, 한 채널만 클리핑돼도 불량으로 잡는다. 16-bit가 아니거나 헤더가 깨진 파일은 사용법·입출력 오류(종료 코드 2)다.
- 종료 코드: `0` 모두 통과/경고, `1` 불량 1개 이상, `2` 사용법·입출력 오류.

### 3.2 `generate_bad_examples.py` — 합성 비교 샘플 4종 생성

```bash
python3 scripts/generate_bad_examples.py --out-dir data/bad_examples
# 기존 파일을 덮어쓰려면 --overwrite
```

48kHz·Mono·16-bit·5초 WAV 4개와 `bad_examples_meta.json`을 만든다. 모두 코드로 합성한 참고 신호이며(실제 사람 목소리 아님, 학습 데이터 사용 금지) 메타 JSON의 각 파일 항목에 `synthetic: true`, `not_for_training: true`가 들어간다. v2에서 합성 신호는 배음 40개를 가진 넓은 대역의 파형으로 바뀌어 3.4kHz 저역통과 컷·고역 감쇠·저역 강조·피크 초과를 재현한다.

### 3.3 `test_recorder.py` — 자동 검증

```bash
python3 -m unittest discover -s scripts -p 'test_*.py' -v
python3 -m py_compile scripts/*.py
```

- 합성 WAV 4종 생성 → `ok_reference` 정상 통과, `bad_clipping` 클리핑 검출, `bad_too_quiet` 저볼륨 검출, `bad_noisy` SNR 부족 검출, 1.5초/11초 길이 이탈 검출, 2초 앞 침묵 검출, `--noise-floor-dbfs` 반영, CLI JSON/마크다운/종료 코드 검증.
- v2 검증: 정상 합성음은 11항목 모두 통과(오탐 0), 저역 강조·고역 감쇠는 선명도로, 3.4kHz 저역통과(−78 dB)는 대역폭으로, −0.8 dBFS 피크는 클리핑 0인데 최대 음량 불량으로 검출, 본인 기준 유무에 따른 선명도·말소리 음량 일관성 경고/불량, DC 오프셋·과도한 내부 침묵은 보조 경고, CLI `--baseline`/`--baseline-out` 동작.
- `recorder/index.html` 정적 검사: `CORE_START`/`CORE_END` 구획, 필수 함수 선언, CORE의 DOM 비의존, 외부 `http(s)` 자산·`<script src>`·`new MediaRecorder` 없음, 4개 기능 섹션 존재.
- **Node.js가 있으면** `CORE` 구획을 꺼내 `node --check`로 구문을 검사하고, `buildStandardFilename`·`nextTakeNumber`·`parsePromptsText`·`analyzePcmSamples`·`encodeMono16Wav`·`buildManifestRow`·`measureLevel`·`evaluateRoomCheck` 단위 검증과 브라우저(JS CORE)↔CLI 판정 일치 검증을 한다. Node가 없으면 이 검사들만 건너뛰고 나머지는 그대로 통과한다. JS가 인코딩한 WAV를 Python `wave` 모듈로 다시 열어 헤더·샘플 값까지 확인한다.

## 4. `tts-vc-pipeline` 연계

[`tts-vc-pipeline` 플레이북](../tts-vc-pipeline/README.md)의 `ai/playbooks/tts-vc-pipeline/` 이 대본을 고르고 학습 목록을 만든다.

1. `prepare_prompts.py` 로 만든 `prompts.jsonl`·`prompts.tsv` 나 평가 문장 `eval_sentences_ko.tsv` 를 이 녹음기의 **대본 파일 불러오기**로 읽는다. 문장마다 라이선스가 다르면 `prompts.jsonl` 을 쓴다. 나머지 둘에는 라이선스 열이 없다.
2. 녹음한 WAV와 `recordings.jsonl` 을 1절의 위치 대신 그 플레이북 폴더의 `data/recordings/` 에 함께 저장한다. 그 폴더의 `.gitignore` 가 막는 위치다.
3. 그 플레이북 README 3.3절(녹음 검사)과 3.4절(학습 목록 만들기)의 명령을 그대로 실행한다. 모든 take가 담긴 `recordings.jsonl` 을 고르지 않고 넘긴다.
   - 녹음기가 `rejected` 로 기록한 take는 검사와 학습 목록에서 빠진다.
   - 게이트는 통과했지만 잘못 읽은 take는 `recordings.jsonl` 에서 그 줄의 `accepted` 를 `false` 로 바꾸면 빠진다.
   - 남은 take는 모두 학습 목록에 들어간다. 같은 문장의 낭독(`read`)과 섀도잉(`shadow`)은 파일 이름으로 구분한다.

> 녹음기의 CORE 함수로 만든 take 13개(클리핑으로 `rejected` 1개, 손으로 뺀 1개, 섀도잉 1개 포함)를 `tts-vc-pipeline`의 두 스크립트에 넣어 `VERIFY: PASS prompts=10 mapped=10 issues=0`, `BUILD: OK samples=11 … skipped_takes=2` 를 확인했다. 학습 목록의 경로 11개가 모두 실제 파일을 가리켰다. 저장소 자동 테스트에는 `tts-vc-pipeline` 스크립트 실행을 포함하지 않았다.

## 5. 한계: 측정 가능한 최악 불량 vs 사람이 들어야 하는 주관적 음질

이 도구의 게이트는 **자동으로 측정 가능한 최악의 기술적 불량**만 잡는다. 그 통과가 곧 "좋은 학습용 음성"을 뜻하지 않는다.

| 자동 게이트가 잡는 것 | 사람이 직접 들어야 하는 것 |
| --- | --- |
| 클리핑(`abs(s) >= 0.999` 샘플 수·비율) | 발음 정확도, 대본과 실제로 읽은 내용의 일치(브라우저에는 ASR이 없다) |
| 전체 RMS 저볼륨/무음(-40 dBFS 미만) | 억양·운율·감정의 자연스러움, 부자연스러운 끊어 읽기 |
| 3–10초 길이 이탈 | 방 울림(reverb)·메아리, 마이크 특유의 음색 왜곡 |
| 앞뒤 과도한 침묵(800/1500ms) | 파열음(pop)·숨소리·입 소리·키보드 클릭처럼 순간적인 잡음 |
| 방 체크 noise floor 대비 추정 SNR(25/15 dB) | 배경 소음의 종류(저주파 웅웅거림, 냉장고 소리, 알림음)와 거슬림 정도 |
| 최대 음량(≤ -3/-1 dBFS)·DC 오프셋(±0.01)·내부 침묵(> 800ms) | — (기술적 보조 지표) |
| 선명도·말소리 음량 일관성(본인 기준 ±4/±6 dB)·대역폭(3.4kHz+ 고역 비율 -35/-42 dB) | 녹음별 음색 차이의 원인 판단(마이크 거리·방·설정)과 최종 채택 |
| — | 화자가 맞는지, 녹음 동의·라이선스가 실제로 유효한지 |

추정 SNR은 주파수 가중 없는 단일 스칼라 근사값이고, 게이트는 사람의 청취를 대체하지 못한다. 선명도·대역폭 임계값은 합성 신호로 맞춘 초안이라 실제 녹음에서 오탐·미탐을 다시 맞춘다. 합성 비교 샘플 4종도 실제 사람 목소리가 아닌 참고 신호다. 최종 채택 전에는 반드시 **사람이 직접 들어보고**(필요하면 `tts-vc-pipeline`의 `eval_tts.py`/별도 ASR로 전사 일치도 확인) 판단한다.

## 6. 확인 안 함

- **실제 마이크·실제 사람 목소리 녹음**은 하지 않았다. Windows/macOS의 Chrome·Edge·Safari·Firefox에서 마이크 권한 흐름과 음질을 직접 확인하지 않았다.
- `file://`에서의 마이크 권한 동작은 브라우저·OS마다 다르며 이 환경에서 확인하지 않았다. `http://localhost` 서버 대안만 문서로 안내한다.
- 실제 브라우저 UI 스모크는 이 작업 환경의 **headless Chromium에서 가짜 마이크 장치(fake media stream)**로만 실행했다(데스크톱 1360px·모바일 390px 렌더, 콘솔·페이지 오류 0건, 방 체크·녹음·게이트·WAV/매니페스트 다운로드·합성 패널 확인). 이때 가짜 장치 입력이 클리핑되어 `rejected` 경로는 실제로 확인했고, `accepted` 저장 경로는 CORE 단위 테스트와 Python 합성 샘플 테스트로만 확인했다.
- `AudioWorklet` 우선 경로(HTTP는 Blob URL 1회, `file://`는 Blob 실패 후 data URL 재시도)와 `ScriptProcessorNode` 대체 경로 모두 headless Chromium에서 동작을 확인했지만, 다른 브라우저·실제 오디오 하드웨어의 동작·지연은 측정하지 않았다. 이 환경의 `file://` headless Chromium은 Blob URL `addModule`이 `AbortError`로 실패해 data URL 재시도를 거쳤다.
- 합성 비교 샘플 4종을 **사람 귀로 청취 평가**하지 않았다. 합성 신호이므로 음질 비교의 기준으로만 쓰고, 실제 사람 목소리의 좋고 나쁨을 대표하지 않는다.
- `quality_gate_cli.py`는 합성한 48kHz·16-bit WAV(모노, 한 채널만 클리핑된 스테레오)로만 테스트했다. 8/24/32-bit WAV, 손상된 WAV, 실제 스테레오 녹음은 테스트하지 않았다.
- **11항목 임계값은 합성 신호 기준 초안이다.** 선명도·대역폭·말소리 음량 일관성 기준을 실제 녹음으로 재조정하지 않았다.
- 11항목 게이트·`track.getSettings()` 마이크 설정 표시의 브라우저(JS CORE)↔CLI 일치 검증은 비공개 `ooMia/korean-tts-kit` PR #10에서 Node v22로 8종 × 16조합 + 기준 5조합을 확인했다. 이 플레이북 동기화 뒤 이 환경에는 Node.js가 없어 Python 테스트 29개 중 26개 통과·3개(Node 필요: CORE 구문·CORE 단위·브라우저↔CLI 일치) 건너뜀으로 확인했다.
- 통합 스튜디오가 `/api/prompts/train` 응답의 `baseline`을 넘기거나 `recording-row` 스키마로 매니페스트 행을 검증하는 부분은 `korean-tts-kit` 본체 전용이라 이 공개 플레이북에는 포함하지 않았다.
- JS CORE와 Python CLI의 임계값은 같은 값을 손으로 맞춰 두었다. 자동 테스트가 양쪽의 시나리오 판정을 각각 검증하지만, 한쪽 임계값만 바꾸면 어긋날 수 있다.
- `tts-vc-pipeline` 연계는 합성 신호로 만든 take로 Linux에서만 확인했다. 실제 녹음과 Windows 경로에서는 확인하지 않았다.
