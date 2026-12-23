# TTS·STT 학습용 사용자 음성 스펙·전처리 플레이북 (무료·저비용 기준)

TTS(음성 합성)·보이스 클로닝과 STT 모델 준비에 쓸 사용자 음성 데이터의 저장·변환·분할·검증 절차를 **무료 오픈 소스만으로 다시 실행(replay)할 수 있게** 모듈로 정리한 플레이북이다. 원본 음성을 마스터 보관본과 최종 학습용으로 나누고, 무음 기준으로 3.0–10.0초 구간을 분할해 `metadata.csv` 와 함께 검사하는 흐름을 다룬다.

> 2026-12-22(KST)에 정리한 스펙이고, 스크립트 동작은 이 저장소의 `ai/playbooks/tts-voice-spec/scripts/test_tts_voice_spec.py` 로 합성 오디오에서 재현 검증한다. 실제 개인 음성 파일과 전사문은 저장소에 넣지 않는다.

## 무료·저비용 원칙

- 유료 API, 상용 클라우드 스토리지, 유료 오디오 편집·전사 소프트웨어를 쓰지 않는다.
- 변환·분할·검증·전사는 모두 로컬에서 실행 가능한 무료 오픈 소스 도구(`ffmpeg`, `ffprobe`, Python 3 표준 라이브러리 등) 기준으로만 구성한다. 이 플레이북의 스크립트는 추가 pip 의존성이 0개다.
- 외부 서비스가 꼭 필요할 때만 무료 티어·준무료 한도 안의 대안을 쓰고, 예상 과금 요소를 먼저 확인한다. [01 모듈의 외부 무료 티어 표](01-audio-spec-and-criteria.md#외부-무료-티어와-과금-요소)와 [02 모듈의 벤더별 무료 한도·위험 비교](02-storage-and-infra-limits.md#2-벤더별-공식-정책한도위험-비교)에 정리했다.

## TTS·보이스 클로닝과 STT 준비의 겸용 관계

- 이 플레이북의 규격(무압축 PCM WAV + 1:1 전사 CSV)은 **TTS·보이스 클로닝 학습**과 **STT 모델 준비**에 같은 데이터로 쓸 수 있다. TTS 에서는 학습용 음성과 대본이 짝을 이루고, STT 에서는 음성과 정답 라벨(전사)이 짝을 이룬다.
- 마스터 보관본을 24-bit, 44,100Hz(원본이 48,000Hz 면 48,000Hz 유지)로 보존하므로, 나중에 16kHz STT 모델이나 24kHz/44.1kHz TTS 모델로 재인코딩 손실 없이 내려쓸 수 있다. 손실 압축(MP3·M4A·OGG 등) 재인코딩은 하지 않는다.
- 대본(전사문)은 두 용도 모두에서 핵심이다. STT·TTS 는 자동 전사(`whisper.cpp`·`faster-whisper`)를 초안으로만 쓰고 사람이 숫자·고유명사·띄어쓰기를 직접 검수해 `metadata.csv` 의 `text` 를 확정한다.

## 한눈에 보기

```text
원본(raw) ──► prepare_and_split.py ──► master/  (24-bit PCM WAV, 44.1/48kHz 보관본)
                                            │
                                            ├─ 무음 기준 분할 (-35dB, 0.45초)
                                            ├─ train/   (16-bit Mono 24/44.1kHz, 3.0–10.0초)
                                            ├─ review/  (3.0초 미만·10.0초 초과, 재검토 격리)
                                            └─ metadata.csv (id,speaker_id,lang,text,source_lossy,duration_sec,split)
                                                        │
                       전사(사람 검수: text 채움) ◄──────┘
                                                        │
                              validate_dataset.py ◄─────┘  train/*.wav + metadata.csv 전수 검사
                                  └─ PASS / REWORK, --strict 면 REWORK 시 종료 코드 1
```

핵심 스펙 요약(전체 표는 [01 모듈](01-audio-spec-and-criteria.md#1-확정-스펙-표-마스터-보관본-vs-최종-학습용-규격)):

| 구분 | 마스터 보관본 (`master/`) | 최종 학습용 (`train/`) |
| --- | --- | --- |
| 코덱 | 무압축 PCM WAV `pcm_s24le` (24-bit) | 무압축 PCM WAV `pcm_s16le` (16-bit) |
| 샘플레이트 | 44,100Hz (48,000Hz 원본은 48,000Hz 유지) | `--target-sr` 하나로 통일 (24,000Hz 또는 44,100Hz) |
| 채널 | 원본 유지 | Mono (1채널) |
| 길이 | 원본 연속 녹음 보존 | 무음 기준 분할 3.0–10.0초 |
| 파일명 | `[화자ID]_master.wav` | `[화자ID]_[일련번호 4자리].wav` |

## 구성 파일

| 파일 | 역할 |
| --- | --- |
| [`README.md`](README.md) | 진입점(이 문서): 무료·저비용 원칙, TTS/STT 겸용 관계, 모듈 링크, 전체 실행 순서 |
| [`01-audio-spec-and-criteria.md`](01-audio-spec-and-criteria.md) | 확정 스펙 표(마스터 vs 학습용), 무료 오픈 소스 도구 스택과 외부 무료 티어 과금 요소, 7개 항목 PASS/REWORK 판정 기준, FLAC 장기 보관 옵션 |
| [`02-storage-and-infra-limits.md`](02-storage-and-infra-limits.md) | 무손실 음성 용량 기준(Mono 1채널), 벤더별 공식 무료 한도·위험 비교표(로컬·R2·GCP·Drive·OneDrive·GitHub LFS·YouTube), 과금 0원 하이브리드 운영 절차, SHA-256·FLAC·rclone 점검 명령 |
| [`scripts/prepare_and_split.py`](scripts/prepare_and_split.py) | 원본에서 `master/`·`train/`·`review/`·`metadata.csv` 를 만든다. `--input`, `--speaker`, `--target-sr`, `--out-dir`, `--pad-sec`(분할 여유, 기본 0.1초). 기존 데이터셋이 있으면 `--overwrite` 없이는 파일 쓰기 전에 중단 |
| [`scripts/validate_dataset.py`](scripts/validate_dataset.py) | `train/*.wav` + `metadata.csv` 전수 검사(`ffprobe` JSON 기반), PASS/REWORK 판정, `--strict` 종료 코드, `--expected-lang`(기본 `ko`) |
| [`scripts/test_tts_voice_spec.py`](scripts/test_tts_voice_spec.py) | `ffmpeg` 합성 오디오(44.1kHz/48kHz)로 `prepare_and_split.py` → `validate_dataset.py` 전체 흐름을 `/tmp` 에서 재현하는 단위 테스트 |
| [`.gitignore`](.gitignore) | 이 폴더에 둔 원본·데이터셋·전사문이 커밋되지 않게 막는다 |

## 전체 실행 순서

> ⚠️ **모든 명령은 이 폴더에서 실행한다.** [`.gitignore`](.gitignore) 는 이 폴더 아래의 `raw/`·`dataset/` 과 음성 파일만 막는다. 저장소 루트에서 실행하면 목소리와 전사문이 공개 저장소에 올라갈 수 있다.

### 0. 준비

```bash
cd ai/playbooks/tts-voice-spec
which ffmpeg ffprobe python3
ffmpeg -version | head -n 1
python3 --version
```

`ffmpeg`·`ffprobe` 와 Python 3 표준 라이브러리만 있으면 된다. 선택 도구(`silero-vad`, `whisper.cpp`, `faster-whisper`, `Audacity`)는 [01 모듈](01-audio-spec-and-criteria.md#2-무료-오픈-소스-도구-스택)에 정리했다.

### 1. 마스터 보관본 생성과 무음 기준 분할

```bash
python3 scripts/prepare_and_split.py \
  --input raw/voice.wav \
  --speaker speaker_01 \
  --target-sr 24000 \
  --out-dir dataset/
```

- 출력: `dataset/master/speaker_01_master.wav`, `dataset/train/`, `dataset/review/`, `dataset/metadata.csv`.
- 같은 `--out-dir` 에 기존 데이터셋(`metadata.csv` 또는 `master/`·`train/`·`review/` 안의 파일)이 있으면 파일을 쓰기 전에 종료 코드 2 로 멈춘다. 검수한 전사문을 보존하려면 새 `--out-dir` 을 쓰고, 정말 덮어쓸 때만 `--overwrite` 를 명시한다. `--overwrite` 는 줄어든 구간의 이전 WAV를 지우지 않으므로 다시 나눌 때는 새 폴더가 안전하다.
- 원본이 48,000Hz 면 마스터를 48,000Hz 로 유지하고, 그 외에는 44,100Hz 로 만든다.
- `silencedetect=noise=-35dB:d=0.45` 로 무음을 찾아 발화 구간을 나누고, 각 경계를 `--pad-sec`(기본 0.1초)만큼 앞뒤로 넓혀 약한 첫 자음·끝음을 보존한다(파일 범위 `[0, 길이]` 와 인접 구간 경계에서 멈춤, `--pad-sec 0` 이면 무음 경계에서 바로 자름). 3.0–10.0초 구간은 `train/`, 범위 밖은 `review/` 로 둔다.
- `.mp3`·`.m4a`·`.aac`·`.ogg`·`.opus`·`.wma` 이거나 코덱이 손실 압축(`.webm`·`.mp4`·mu-law `.wav` 포함)인 원본이면 `metadata.csv` 의 `source_lossy` 가 `YES` 로 기록된다. 마스터는 손실 원본이라도 무압축 PCM WAV 로 보관하며, 노이즈 제거 필터는 적용하지 않는다.
- `review/` 로 간 구간은 자동으로 버리지 않는다. 무음 기준을 바꿔 다시 자르거나 병합·폐기할지 사람이 판단한다.

### 2. 전사(text) 채우기

1. 선택 도구로 초안 전사를 만든다: `whisper.cpp` 또는 `faster-whisper` (로컬 실행).
2. 사람이 초안을 검수해 `dataset/metadata.csv` 의 `text` 열을 채운다. 행 키는 `id`(예: `speaker_01_0001`)이고 `lang` 은 기본 `ko` 다. 다른 언어 데이터셋은 `prepare_and_split.py --lang` 으로 만들고 검증할 때 `validate_dataset.py --expected-lang` 을 같은 값으로 맞춘다.
3. `train/` 에 있는 모든 행의 `text` 가 공란이 아니어야 한다. 전사 전에는 검증에서 `대본누락` 으로 REWORK 판정된다.

`metadata.csv` 열 구성(UTF-8):

| 열 | 예 | 설명 |
| --- | --- | --- |
| `id` | `speaker_01_0001` | 파일명(확장자 제외)과 같아야 한다 |
| `speaker_id` | `speaker_01` | 화자 ID. 파일명 접두와 같다 |
| `lang` | `ko` | 언어 코드 (`--lang` 으로 기록, 검증은 `--expected-lang` 과 일치해야 PASS) |
| `text` | (사람이 채움) | 정확한 전사문. 공란은 REWORK |
| `source_lossy` | `NO` / `YES` | 손실 압축 원본 여부 |
| `duration_sec` | `4.000` | 분할 구간 길이(초) |
| `split` | `train` / `review` | 저장된 폴더 |

### 3. 전수 검증과 판정

```bash
# 요약 확인 (REWORK 가 있어도 종료 코드 0)
python3 scripts/validate_dataset.py \
  --data-dir dataset/ --target-sr 24000

# 자동 게이트: REWORK 가 하나라도 있으면 종료 코드 1
python3 scripts/validate_dataset.py \
  --data-dir dataset/ --target-sr 24000 --strict
```

- `lang` 검사는 `--expected-lang`(기본 `ko`)과 비교한다. `--lang en` 처럼 다른 언어로 만든 데이터셋은 `--expected-lang en` 을 함께 준다.

출력 예:

```text
[PASS] speaker_01_0001.wav | 4.00s | OK
[REWORK] speaker_01_0002.wav | 1.52s | 길이:1.52s,대본누락
SUMMARY: total=2, pass=1, rework=1
```

### 4. 재작업 루프

`REWORK` 항목은 [01 모듈의 판정 기준 표](01-audio-spec-and-criteria.md#3-7개-항목-통과pass--재작업rework-판정-기준)의 조치 방법으로 고친 뒤 3번 검증을 다시 돌린다. 재분할이 필요하면 새 `--out-dir` 에서 실행해 기존 검수 전사문을 지킨다(분할점이 바뀌면 같은 일련번호가 다른 구간을 가리킬 수 있어 기존 `text` 를 ID 만으로 옮기지 않는다). 손실 원본(`source_lossy=YES`)은 스펙 위반이 아니라 품질 경고 성격의 REWORK 이므로, 재녹음이 불가능하면 별도 태그로 분리해 보관할지 결정한다.

### 5. 손실 되짚기 테스트

```bash
python3 scripts/test_tts_voice_spec.py -v
```

합성 44.1kHz/48kHz 오디오를 `/tmp` 아래에 만들고 다음을 확인한다: 무손실 정상 통과, 48kHz 원본의 마스터 48kHz 유지, 3초 미만·10초 초과 구간 `review/` 격리, 대본 누락·손실 원본·형식/파일명/길이 위반 REWORK 판정, 기존 검수 전사문이 든 데이터셋의 재실행 거부와 기존 바이트 보존, 지수 표기 무음 시각(`6.80272e-05`) 파싱과 맨 앞 3샘플 클릭 입력의 4초 구간 분할, `--pad-sec` 기본값·0 끄기·경계 클램핑, `--lang` 과 `--expected-lang` 일치 검증, 길이가 추정값인 `.aac`·VBR `.mp3` 의 마지막 발화 보존, 확장자와 무관한 손실 코덱 판정, UTF-8이 아닌 태그가 든 원본, `--overwrite` 뒤 남은 이전 음성 거부.

### 6. 마스터 보관과 오프사이트 백업

[02 모듈](02-storage-and-infra-limits.md)의 절차로 1차 마스터를 로컬 1TB 외장하드에 무손실 FLAC으로 두고, 선별 FLAC·`metadata.csv`·SHA-256 매니페스트만 Cloudflare R2 무료 10GB 또는 Google Drive 여유분에 증분 백업한다. GitHub에는 오디오 바이너리와 실제 전사문을 넣지 않는다.

```bash
# 예: 마스터 무결성 검사와 git 제외 확인
cd master/ && sha256sum -c ../master.sha256
cd .. && git ls-files | grep -E '\.(wav|flac)$' || echo "오디오 바이너리 0건"
```

## 주의

- 검증 대상은 `train/*.wav` 와 `metadata.csv` 다. `review/` 는 사람이 재분할·폐기할 격리 구간이라 판정하지 않는다.
- 파일명 규칙은 확장자를 뺀 이름이 `^[a-zA-Z0-9_-]+_[0-9]{4}$` 이어야 한다. 화자 ID 에 한글·공백을 쓰지 않는다.
- 이 원칙과 스펙은 2026-12-22 에 정리한 무료·저비용 기준 TTS 음성 스펙에서 출발했다. 자세한 항목별 근거는 [01 모듈](01-audio-spec-and-criteria.md)과 [02 모듈](02-storage-and-infra-limits.md)에 있다.
