# 01. 확정 오디오 스펙과 통과·재작업 판정 기준

[진입점 README](README.md) · 실행 스크립트: [`scripts/prepare_and_split.py`](scripts/prepare_and_split.py), [`scripts/validate_dataset.py`](scripts/validate_dataset.py)

**목표:** 마스터 보관본과 최종 학습용 규격을 확정하고, 무료 오픈 소스 도구만으로 적용·검사하는 기준과 7개 항목의 통과(PASS)/재작업(REWORK) 판정 기준을 정한다.

## 1. 확정 스펙 표 (마스터 보관본 vs 최종 학습용 규격)

| 항목 | 마스터 보관본 (`master/`) | 최종 학습용 규격 (`train/`) |
| --- | --- | --- |
| 컨테이너·코덱 | 무압축 PCM WAV (`pcm_s24le`) | 무압축 PCM WAV (`pcm_s16le`) |
| 용량 절감 보관 | 필요 시 무손실 **FLAC**(`compression_level 8`)만 허용, 학습 직전 WAV 로 일괄 복원 | 손실 압축(MP3·M4A·OGG 등) 재인코딩 금지 |
| 샘플레이트 | **44,100Hz** (원본이 48,000Hz 면 48,000Hz 유지) | 대상 모델 기준 **24,000Hz** 또는 **44,100Hz** 중 하나로 통일 (`--target-sr`) |
| 비트 뎁스 | **24-bit** (다이나믹 레인지 보존) | **16-bit** (모델 호환성) |
| 채널 | 원본 유지 (기본 Mono 권장, 스테레오 원본은 분리·판단 후 보관) | **Mono (1채널)** 통일 |
| 음질·노이즈 | 과도한 노이즈 제거 금지(발음 뭉개짐 방지). 손실 원본은 메타에 플래그 기록 | 마스터 기준 리샘플링·비트 변환만 수행 |
| 분할 길이 | 원본 연속 녹음 그대로 보존 | 무음 기준 **3.0초–10.0초** (범위 밖은 `review/` 로 격리) |
| 파일명 | `[화자ID]_master.wav` (예: `speaker_01_master.wav`) | `[화자ID]_[일련번호 4자리].wav` (예: `speaker_01_0001.wav`). 확장자를 뺀 이름이 `^[a-zA-Z0-9_-]+_[0-9]{4}$` |
| 메타데이터 | 원본 코덱·샘플레이트·손실 압축 여부 기록 | 단일 **CSV** (`metadata.csv`, UTF-8): `id,speaker_id,lang,text,source_lossy,duration_sec,split` (`lang` 기본 `ko`, 검증기 `--expected-lang` 과 일치) |

- 식별자 규칙: 각 세그먼트는 고유 ID `[화자ID]_[일련번호 4자리]` 를 가지며, 일련번호는 `train/`·`review/` 를 합친 분할 순서대로 1부터 매긴다.
- 대본 매칭: 오디오 세그먼트마다 `id`, `speaker_id`, `lang`(기본 `ko`), 정확한 전사 텍스트(`text`)를 1:1로 대응시킨다. 형식은 CSV 하나로 통일한다(`.txt`·`.list` 를 섞지 않는다).
- `review/` 로 간 구간의 메타 행은 `split=review` 로 남고 `text` 는 비워 둘 수 있다. 검증은 `train/*.wav` 만 판정한다.

### FLAC 장기 보관 옵션

마스터를 FLAC 으로 줄여 보관했다가 학습 직전에 WAV 로 복원할 때만 쓴다. 손실 압축이 아니다.

```bash
# 보관: 24-bit 마스터 WAV → FLAC (무손실, 최대 압축)
ffmpeg -y -i master/speaker_01_master.wav -compression_level 8 master/speaker_01_master.flac

# 복원: FLAC → 24-bit PCM WAV
ffmpeg -y -i master/speaker_01_master.flac -c:a pcm_s24le master/speaker_01_master.wav
```

## 2. 무료 오픈 소스 도구 스택

유료 API·상용 클라우드 스토리지·유료 편집·전사 소프트웨어는 쓰지 않는다. 변환·분할·검증은 아래 도구만으로 끝난다(추가 pip 의존성 0개).

| 도구 | 역할 | 쓰는 방법 | 비용 |
| --- | --- | --- | --- |
| `ffmpeg` · `ffprobe` | 변환·무음 분할(`silencedetect`)·포맷 검사(JSON) | 패키지 관리자 또는 공식 빌드로 설치, `ffmpeg -version` 으로 확인 | 무료 오픈 소스 |
| Python 3 표준 라이브러리 (`csv`, `json`, `pathlib`, `re`, `subprocess`, `unittest`) | `prepare_and_split.py`, `validate_dataset.py`, 테스트 실행 | pip 설치 없음 | 무료 |
| `silero-vad` (선택) | 무음 대신 발화 검출(VAD) 기준 정밀 분할이 필요할 때 | 로컬 CPU 에서 실행 | 무료 오픈 소스 |
| `whisper.cpp` 또는 `faster-whisper` (선택) | 로컬 초안 전사. 결과는 사람이 검수 | 로컬 실행 | 무료 오픈 소스 |
| `Audacity` (선택) | 파형·숨소리·노이즈 육안 검수 | 데스크톱 GUI | 무료 오픈 소스 |

- 선택 도구의 정확한 설치 명령과 라이선스 조건은 각 도구의 공식 문서를 따른다. 이 플레이북의 스크립트와 테스트는 선택 도구 없이 `ffmpeg`·`ffprobe`·Python 표준 라이브러리만으로 동작한다.
- `test_tts_voice_spec.py` 는 `ffmpeg` 에 `libmp3lame`(손실 원본 테스트용 MP3 생성)이 포함된 빌드를 가정한다.

### 외부 무료 티어와 과금 요소

외부 서비스는 꼭 필요할 때만 쓰고, 아래 과금 요소를 먼저 확인한다. 무료 한도와 정책은 서비스가 바꿀 수 있으므로 사용 직전에 공식 문서를 확인한다.

| 서비스 예 | 무료 범위 예 (2026-12-22 기준으로 정리) | 예상 과금 요소 |
| --- | --- | --- |
| Google Drive | 계정당 무료 저장 용량 15GB | 15GB 초과 시 유료 구독 전환 |
| Google Colab 무료 GPU | 무료 세션 시간·사용량 한도 | 장시간 세션·한도 초과 시 유료 컴퓨팅 단위 소모 가능 |

- 원칙적으로 **로컬 디스크 + 로컬 CPU/GPU** 를 우선한다. 음성 데이터는 생체 정보에 가까우므로 외부로 올리는 경우 노출 범위도 함께 판단한다.

## 3. 7개 항목 통과(PASS) / 재작업(REWORK) 판정 기준

`validate_dataset.py` 가 `train/*.wav` 와 `metadata.csv` 를 전수 검사해 아래 항목으로 PASS/REWORK 를 판정한다. `REWORK` 가 하나라도 있으면 `--strict` 실행은 종료 코드 1 로 끝난다.

| 점검 항목 | 통과 (PASS) | 재작업 / 재검토 (REWORK) | 조치 방법 | 판정 출력 토큰 |
| --- | --- | --- | --- | --- |
| 확장자·코덱 | `.wav`, `pcm_s16le` | `.mp3`·`.m4a`·`.ogg`·`.aac` 등 손실 코덱 또는 다른 PCM 포맷 | 마스터(무손실 보관본)에서 `pcm_s16le` WAV 로 다시 변환 | `확장자:<ext>`, `코덱:<codec>` |
| 샘플레이트 | `--target-sr` 과 같음 (`24,000` 또는 `44,100Hz`) | 파일별 혼재 또는 목표값 불일치 | 목표 샘플레이트로 일괄 리샘플링 | `샘플레이트:<Hz>` |
| 비트 뎁스 | `16-bit` | `24/32-bit` 등 혼재 | 마스터 기준으로 16-bit 로 통일 변환 | `비트:<n>` |
| 채널 수 | `1채널 (Mono)` | `2채널 (Stereo)` 이상 | `-ac 1` 로 변환(좌우 위상 문제가 있으면 채널 분리 먼저 확인) | `채널:<n>` |
| 재생 시간 | `3.0초 ≤ 길이 ≤ 10.0초` | `3.0초 미만` 또는 `10.0초 초과` | `review/` 격리 후 무음 기준 재분할·병합·폐기 판단 | `길이:<sec>s` |
| 식별자·대본 | `[화자ID]_[4자리].wav` + CSV `id,speaker_id,lang=--expected-lang,text` 1:1 매칭, `text` 공란 없음, 중복 ID 없음 | 파일명 불일치, 메타 행 없음, 전사 공란, `lang≠--expected-lang`(기본 `ko`), 중복 ID, `split=train` 인데 파일 없음, `train/` 파일인데 `split≠train` | ID 재부여, `text` 1:1 검수·기입, 메타 행 정리 | `파일명규칙`, `메타누락`, `대본누락`, `언어:<lang>`, `중복ID`, `파일없음`, `분할:<split>` |
| 손실 압축 원본 여부 | 무손실 원본(WAV·FLAC)에서 생성 (`source_lossy=NO`) | 원본이 MP3·M4A·OGG 등 (`source_lossy=YES`) | 고주파 대역 손실 가능성 표기, 가능하면 무손실 재녹음 권장(재녹음 불가 시 별도 태그로 분리 보관) | `손실원본(source_lossy=YES)` |

참고:
- `train/` 이 비어 있으면 `데이터없음` REWORK 로 판정한다.
- 마스터 보관본(`master/`)도 "확장자·코덱(`pcm_s24le`), 샘플레이트(`44,100` 또는 `48,000Hz`), 비트 뎁스(24), 채널(원본 유지)" 기준의 대상이지만, `validate_dataset.py` 는 최종 학습용 `train/` 만 자동 판정한다. 마스터는 아래 `ffprobe` 명령으로 직접 확인한다.

```bash
ffprobe -v error -print_format json -show_streams -show_format \
  dataset/master/speaker_01_master.wav \
  | python3 -c "import sys,json; d=json.load(sys.stdin); s=[x for x in d['streams'] if x.get('codec_type')=='audio'][0]; print(s.get('codec_name'), s.get('sample_rate'), s.get('bits_per_sample') or s.get('bits_per_raw_sample'), s.get('channels'), d['format'].get('duration'))"
```

## 4. 변환·분할 파라미터

`prepare_and_split.py` 는 아래 기본값으로 동작하고, 필요하면 인자로 바꾼다.

| 인자 | 기본값 | 의미 |
| --- | --- | --- |
| `--input` | (필수) | 원본 오디오 파일 경로 |
| `--speaker` | (필수) | 화자 ID. 영문·숫자·`_`·`-` 만 허용 |
| `--target-sr` | `24000` | `train/` 샘플레이트 (`24000` 또는 `44100`) |
| `--out-dir` | `.` | 출력 폴더(`master/`, `train/`, `review/`, `metadata.csv` 를 그 안에 만든다) |
| `--lang` | `ko` | `metadata.csv` 의 `lang` 값 |
| `--noise-db` | `-35` | `silencedetect` noise 임계값(dB) |
| `--min-silence` | `0.45` | 이 길이(초) 이상 침묵을 무음으로 본다 |
| `--min-dur` / `--max-dur` | `3.0` / `10.0` | `train/` 에 넣을 구간 길이 범위(초) |
| `--pad-sec` | `0.1` | 분할 경계 앞뒤 여유(초). 약한 첫 자음·끝음이 무음 경계에서 잘리지 않게 넓힌다. 파일 범위 `[0, 길이]` 와 인접 구간 경계에서 멈추고, 무음이 `2×--pad-sec` 보다 짧으면 무음 중간점에서 만난다. `0` 이면 무음 경계에서 바로 자른다 |
| `--overwrite` | 꺼짐 | 기존 CSV와 같은 이름의 WAV만 덮어쓴다. 이전 실행보다 구간이 줄면 남은 WAV를 지우지 않으므로, 재분할한 데이터셋은 새 `--out-dir`에 만든다. 기본 실행은 기존 출력에서 쓰기 전에 중단한다(기존 검수 `text` 보호) |

동작 순서:
0. 출력 폴더(`--out-dir`)에 기존 데이터셋(`metadata.csv` 또는 `master/`·`train/`·`review/` 안의 파일)이 있으면 `--overwrite` 없이는 아무 파일도 쓰지 않고 종료 코드 2 로 멈춘다. 기존 검수 전사문(`text`)을 보존하려면 새 `--out-dir` 을 쓴다. 분할점이 바뀌면 같은 일련번호가 다른 음성 구간을 가리킬 수 있어 기존 `metadata.csv` 의 `text` 를 ID 만으로 이어 붙이지 않는다.
1. `ffprobe` 로 원본 샘플레이트를 읽어 마스터 샘플레이트를 정한다(48,000Hz 원본이면 48,000Hz, 그 외 44,100Hz).
2. 마스터를 24-bit PCM WAV(`pcm_s24le`)로 만든다. 노이즈 제거 필터는 넣지 않고 채널 수는 원본을 유지한다.
3. 마스터의 길이를 다시 잰다(`.aac` 와 헤더 없는 VBR `.mp3` 의 원본 길이는 추정값이다). 마스터에 `silencedetect=noise=<noise-db>dB:d=<min-silence>` 를 걸어 무음을 찾고, 무음이 아닌 구간(사이 간격 0.05초 초과)을 컷으로 잡는다. 무음 시각은 `6.80272e-05` 같은 지수 표기까지 읽는다.
4. 각 컷의 앞뒤를 `--pad-sec` 만큼 넓히되 파일 범위 `[0, 길이]` 와 인접 구간 경계로 제한한다. 각 컷을 `-ss`/`-to` 로 잘라 `-ar <target-sr> -ac 1 -c:a pcm_s16le` 로 저장한다. 길이가 `--min-dur`–`--max-dur` 이면 `train/`, 아니면 `review/`.
5. `metadata.csv` 에 `id,speaker_id,lang,text,source_lossy,duration_sec,split` 행을 쓴다. 손실 확장자(`.mp3`, `.m4a`, `.aac`, `.ogg`, `.opus`, `.wma`) 원본이거나 `ffprobe` 가 읽은 코덱이 무손실(`flac`·`alac`·PCM, 단 `pcm_alaw`·`pcm_mulaw` 제외)이 아니면 `source_lossy=YES`.

검증 스크립트 인자:

| 인자 | 기본값 | 의미 |
| --- | --- | --- |
| `--data-dir` | `.` | `prepare_and_split.py` 의 `--out-dir` 폴더 |
| `--target-sr` | `24000` | 기대하는 `train/` 샘플레이트 (`24000` 또는 `44100`) |
| `--min-dur` / `--max-dur` | `3.0` / `10.0` | 기대하는 구간 길이 범위(초) |
| `--expected-lang` | `ko` | `metadata.csv` 의 `lang` 이 이 값과 같아야 PASS. 다른 언어 데이터셋은 `prepare_and_split.py --lang` 과 같은 값을 준다 |
| `--strict` | 꺼짐 | REWORK 가 하나라도 있으면 종료 코드 1 |

종료 코드: `validate_dataset.py` 는 `0` 통과(기본은 REWORK 가 있어도 요약만 출력), `1` `--strict` 이고 REWORK 있음, `2` 준비 오류(`train/`·`metadata.csv` 없음, `metadata.csv` 필수 열 누락, `ffprobe` 실패). `prepare_and_split.py` 는 `0` 성공, `2` 입력·도구 오류 또는 기존 데이터셋 보호(`--overwrite` 없이 기존 출력이 있음).

## 5. 재작업 처리 순서

1. `validate_dataset.py` 를 `--strict` 없이 돌려 REWORK 목록을 확인한다.
2. 파일 형식 계열(`코덱`·`샘플레이트`·`비트`·`채널`)은 마스터에서 다시 변환하거나 `prepare_and_split.py` 를 `--target-sr` 을 맞춰 **새 `--out-dir`** 으로 다시 돌린다. 같은 `--out-dir` 에서 재실행하면 기존 검수 전사문 보호를 위해 스크립트가 파일 쓰기 전에 거부한다. `--overwrite` 는 기존 `metadata.csv` 의 `text` 가 지워지므로 검수 전에는 쓰지 않는다.
3. 길이(`길이`)는 `review/` 로 옮기거나 무음 기준(`--noise-db`·`--min-silence`)을 바꿔 새 `--out-dir` 에서 재분할한다. 분할점이 바뀌면 같은 일련번호가 다른 음성 구간을 가리킬 수 있으므로 기존 `text` 를 ID 만으로 옮겨 붙이지 말고 다시 대응시킨다.
4. 대본(`메타누락`·`대본누락`·`언어`)은 사람이 `metadata.csv` 를 고친다.
5. 손실 원본(`손실원본(source_lossy=YES)`)은 재녹음 가능 여부를 먼저 판단한다. 재녹음이 불가능하면 그대로 두고 `source_lossy=YES` 태그를 유지한 채 별도 데이터셋으로 분리할지 결정한다.
6. `--strict` 로 다시 검증해 종료 코드 0 을 확인한다.
