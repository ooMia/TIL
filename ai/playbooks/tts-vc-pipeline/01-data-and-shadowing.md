# 01. 오픈 한국어 음성 데이터와 낭독·섀도잉 수집

이 모듈은 **상업/공개 가능 기준(Apache-2.0 · MIT · CC BY 4.0 · CC0-1.0만 사용)**에 맞는 오픈 한국어 음성 데이터의 출처·구조·고지 의무와, 그 대본을 사용자가 직접 낭독·섀도잉(shadowing)해 자기 학습 데이터를 만드는 절차를 정리한다. **발음은 사전학습 모델이 이미 배운 것을 쓰고, 화자 음색(timbre)은 사용자 녹음에서 얻는다.** 오픈 데이터셋은 읽을 대본과 섀도잉할 때 들을 음성을 준다. `faster-whisper` 전사는 학습 대본으로 쓰지 않고 채점에만 쓴다.

> 기준일: 2026-12-22(KST). 아래 라이선스·규모는 각 공식 배포 페이지에서 확인한 값이며, 배포자가 나중에 약관을 바꿀 수 있으므로 다운로드 시점에 다시 확인한다.

## 1. 공식 출처와 라이선스

### 1.1 Zeroth-Korean (OpenSLR 40) — 핵심 대본·발음 레버리지

| 항목 | 내용 |
| --- | --- |
| 공식 배포 | OpenSLR 40 <https://www.openslr.org/40/> |
| 프로젝트 저장소 | <https://github.com/goodatlas/zeroth> (Apache-2.0, 아카이브됨) |
| 라이선스 | **CC BY 4.0** (OpenSLR 페이지·저장소 모두 명시) |
| 공개 규모 | 학습 51.6시간(22,263발화, 105명, 3,000문장) + 평가 1.2시간(457발화, 10명). 저장소 README에는 2018-07-16 기준 95.7시간(46,347발화, 181명, 27,330문장)까지 확장 기록 |
| 다운로드 | `zeroth_korean.tar.gz` 약 10GB (미러 3개 + Google Storage 원본) |
| 구성 | 16kHz 음성, 전사문, 발음사전(lexicon), 언어모델, 형태소 분절기 |
| 제작 | Lucas Jo(Atlas Guide Inc.), Wonkyum Lee(Gridspace Inc.) 협업 |

**구조**: 압축을 풀면 `train_data_01/003/<화자>/`·`test_data_01/003/<화자>/` 아래에 발화별 `<화자>_003_<번호>.flac` 와 화자별 전사문 `<화자>_003.trans.txt` 하나가 있다. 전사문 한 줄은 `utt_id 문장` 형식이다. `prepare_prompts.py` 에 `train_data_01` 폴더를 넘기면 그 아래 전사문을 모두 읽는다.

**대본으로 쓸 때의 한계**: 전사문에서 중복을 뺀 3,003문장에는 문장부호·숫자·영문이 하나도 없다. 87%가 "-다"로 끝나고 "-까"로 끝나는 문장은 50개다. 이 대본만 읽으면 묻는 억양, 숫자, 영어가 섞인 문장이 거의 빠진다. 필요한 문장은 직접 써서 `prompt_id`·`text`·`license`·`source` 열이 있는 TSV로 만들고 `--input` 을 한 번 더 써서 함께 넣는다.

**직접 쓰는 대본은 읽는 대로 한글로 적는다**(`3시` → `세 시`, `Python` → `파이썬`). 학습기는 대본의 글자를 스스로 발음으로 바꾸는데, GPT-SoVITS는 `12만` 을 `일이만` 으로, `Python` 을 `피와이티에이치오엔` 으로 바꾼다([02 모듈 3절](02-evaluation.md#3-글자를-잘못-바꿔-생긴-오류는-학습으로-고칠-수-없다)). 녹음한 소리와 발음 표기가 어긋난 채 학습하게 되므로 `prepare_prompts.py` 는 숫자나 로마자가 든 문장을 건너뛰고 알려 준다.

**고지 의무(CC BY 4.0)**: 데이터를 쓰거나 변형해 배포·공개할 때는 ① 창작자(저자)와 출처(OpenSLR 40 URL)를 밝히고, ② 라이선스 링크(CC BY 4.0)를 함께 표시하고, ③ 변경이 있으면 변경 사실을 적는다. 학습 데이터·모델 카드·README·생성 결과를 공개할 때 아래 인용을 그대로 쓰거나 동등한 고지를 남긴다.

```text
Zeroth-Korean (OpenSLR 40), CC BY 4.0 — https://www.openslr.org/40/
Authors: Lucas Jo (Atlas Guide Inc.), Wonkyum Lee (Gridspace Inc.)
Changes: 대본 문장을 발췌·정규화해 낭독 프롬프트로 사용함.
```

> 대본 문장을 사용자 낭독 프롬프트로 쓰는 것은 저작권상 CC BY 4.0의 허용 범위 안이며, 고지 의무만 지키면 된다. 녹음 파일 자체(화자의 음성)는 사용자 본인 소유이므로 저장소에 넣지 않는다(`.gitignore` 의 `data/`, `*.wav`, `*.flac`).

### 1.2 Common Voice 한국어 (ko) — CC0 보조 데이터

| 항목 | 내용 |
| --- | --- |
| 공식 안내 | <https://commonvoice.mozilla.org/> · 약관 <https://commonvoice.mozilla.org/terms/en.html> |
| 배포처 | Mozilla Data Collective(MDC). Common Voice 23.0부터 모든 말뭉치가 MDC 전용으로 배포됨 |
| 라이선스 | **CC0-1.0** (언어 데이터셋) |
| 한국어 28.0 데이터시트(2026-12-14 공개) | 7,245클립, 10.49시간, 검증분 2.27시간, 화자 218명, 문장 10,038개(검증 7,717개) |
| 구조 | `clips/*.mp3`, `validated.tsv`·`train.tsv` 등 TSV(`client_id`, `path`, `sentence` 등), `validated_sentences.tsv` |

**꼭 지킬 제약**: Common Voice는 라이선스가 CC0이지만, 데이터시트의 `Restrictions/Special Constraints` 와 `Forbidden Usage` 에 다음이 명시돼 있다.

- **이 데이터셋으로 어떤 화자의 목소리도 복제(clone)·모방(imitate)하지 않는다.**
- 화자 신원을 알아내려고 시도하지 않는다.
- 데이터셋을 다시 호스팅·재공유하지 않는다(접근은 MDC를 통해서만).

`validated.tsv` 를 `prepare_prompts.py` 에 그대로 넘기면 `sentence` 열을 대본으로 읽는다. TSV에 출처와 라이선스가 없으므로 `--license CC0-1.0 --source common-voice-ko` 를 함께 준다. 빼먹으면 빈칸으로 남아 빌드 단계의 라이선스 게이트가 거부한다. Zeroth-Korean 폴더와 한 번에 넣어도 Zeroth 문장은 `CC-BY-4.0` 으로 남는다.

따라서 이 파이프라인에서는 Common Voice ko를 **문장·발음·내용(content) 보강용 텍스트/음성 쌍으로만** 쓰고, **화자 음색 모델의 학습 대상으로 쓰지 않는다**. 데이터 파일은 로컬 `data/` 에만 두고 저장소·외부에 재배포하지 않는다.

### 1.3 허용 목록 밖 데이터셋 (쓰지 않음)

| 데이터셋 | 라이선스 | 제외 이유 |
| --- | --- | --- |
| KSS (Korean Single Speaker Speech) | CC BY-NC-SA 4.0 | 비상업(NC) + 동일조건변경허락(SA) |
| Seoul Corpus (OpenSLR 113) | CC BY-NC 2.0 | 비상업(NC) |
| KsponSpeech·AI Hub 자유대화/방송 등 | AI Hub 이용약관(내국인 직접 승인, 제3자 재배포 제한) | 재배포 제한·약관 확인 필요. Hugging Face 재업로드본도 약관상 재배포 주의 |
| Pansori-TEDxKR, ETRI KMSAV, MagicHub ASR-KCSC 등 | CC BY-NC-ND / NC-SA | NC·ND·SA 조건 |

`build_dataset_manifest.py` 는 `Apache-2.0`, `MIT`, `CC-BY-4.0`, `CC0-1.0` 외의 라이선스(또는 미확인)를 만나면 **종료 코드 1로 거부**하고 출력 파일을 쓰지 않는다. 위 데이터셋을 섞으면 빌드 단계에서 막힌다.

## 2. 대본 샘플링 전략 (발음 커버리지 우선)

`prepare_prompts.py` 는 다음 순서로 낭독용 대본을 고른다. 길이 기준은 Zeroth-Korean 낭독 1,000개(화자 12명)를 재서 정했다. 공백을 뺀 글자 수로 초당 5.0자(가운데 90%는 4.0–6.0자)였다. 12–60자 문장은 16.1%가 10초를 넘었고 12–45자는 2.9%였다. 사람마다 속도가 다르므로 실제 길이는 녹음 후 `--verify-manifest` 의 3.0–10.0초 검사로 확인한다.

1. **정규화**: Unicode NFC, 곱은따옴표→직선따옴표, 제어문자·연속 공백 정리, 문장부호 앞 공백 제거. Zeroth 원문에 있는 `대화명` 같은 라벨 문장은 필요하면 `--min-chars`·사전 필터로 걸러낸다.
2. **중복 제거**: 정규화 후 문장이 같은 행은 한 번만 남긴다.
3. **길이 필터**: 공백을 뺀 글자 수 기준 `--min-chars`(기본 12) – `--max-chars`(기본 45). 3초 미만·10초 초과를 줄이는 출발선이다.
4. **층화(stratification)**: `길이 3구간(짧음/중간/긺)` × `받침 종류 수 3구간(없음/1–2종/3종 이상)` = 최대 9개 층.
5. **음소·받침 다양성 탐욕 선택**: 완성형 한글을 초성(19)·중성(21)·종성(28)으로 분해해 특징 집합을 만들고, 받침 뒤에 초성 `ㅇ` 음절이 오는 **연음(liaison)** 여부도 특징으로 넣는다. 층별 라운드로빈으로 돌면서 **새 특징을 가장 많이 더하는 문장**을 고르고, 동점일 때만 `--seed` 기반 SHA-256 해시로 순서를 정한다. 같은 seed·같은 입력이면 결과가 바이트 단위로 같다.

```text
층(stratum) 예: len1_fin2  ← 길이 중간 구간, 받침 3종 이상
prompt_id      char_len  stratum   text
utt_004        23        len0_fin2 한국어 발음 연습을 위해 받침이 있는 문장을 읽습니다.
```

- `--target-count` 는 목표 문장 수다. 50문장이면 약 5분 낭독 분량이고(위에서 잰 속도로 계산), [GPT-SoVITS README](https://huggingface.co/kevinwang676/GPT-SoVITS-v3-api/blob/80b2033dccc8d5049c5bd652f602fdb9bcefc31f/docs/ko/README.md)의 "1분 데이터로도 미세조정 가능"·"5초 참조로 제로샷" 기준을 넉넉히 넘는 양이다. 처음에는 30–50문장으로 시작해 `--verify-manifest` 를 통과한 뒤 늘리는 것을 권장한다.
- Zeroth-Korean 음성은 섀도잉할 때 듣는 용도로만 쓰고 학습 목록에는 넣지 않는다. GPT-SoVITS와 CosyVoice 학습은 녹음 하나에 문장 하나를 받으며, "같은 문장, 다른 화자" 쌍을 입력으로 받지 않는다.

## 3. 사용자 낭독·섀도잉 녹음 프로토콜

### 3.1 녹음 전 준비

- **마이크**: 유선 USB 콘덴서/다이내믹 마이크, 또는 스마트폰 기본 녹음 앱(무손실 WAV 지원 시). 무선 이어폰 마이크는 지연·잡음이 있어 피한다.
- **위치**: 입에서 15–20cm, 살짝 비스듬히(공기 분사음·팝 노이즈 감소). 방의 반사음이 적은 곳(커튼·침대·옷장 근처).
- **형식**: 마스터는 무압축 PCM WAV. 변환·분할·검증 규격은 [tts-voice-spec 플레이북](../tts-voice-spec/README.md)의 `ai/playbooks/tts-voice-spec/`을 따른다(무압축 PCM WAV, 3.0–10.0초, `metadata.csv`). 이 플레이북은 그 규격을 전제로 대본 매핑만 담당한다.
- **노이즈 제거 필터 금지**: `tts-voice-spec` 규격과 같이 마스터에는 노이즈 제거를 적용하지 않는다. 대신 조용한 환경에서 녹음한다.

### 3.2 낭독과 섀도잉

- **낭독(read)**: `prompts.tsv` 의 문장을 화면에 띄우고 자연스러운 속도·억양으로 한 문장씩 읽는다. 문장마다 앞뒤 여백 0.3–0.5초를 둔다.
- **섀도잉(shadowing)**: 선택한 문장은 오픈 데이터셋 화자(또는 본인 참조 음성)의 발음을 듣고 바로 따라 읽는다. 사용자가 빌리는 것은 **발음·리듬**이고, 음색은 본인 것을 유지한다.
- 한 문장을 1회만 녹음하지 말고, 첫 테이크에서 발음 실수·들림·끊김을 체크해 필요하면 즉시 재녹음한다.
- 녹음을 다 하면 대본을 다시 보며 **녹음 파일 ↔ `prompt_id`** 를 맞춘다. 파일 이름에 `prompt_id` 와 take 번호를 넣으면(`read_utt_004_take01.wav`) 실수가 줄어든다. **폴더가 달라도 파일 이름이 겹치면 안 된다.** GPT-SoVITS 전처리가 폴더를 빼고 파일 이름만 쓰기 때문에 서로 덮어쓴다.

### 3.3 녹음 매니페스트(`recordings.jsonl`)

한 줄에 한 녹음이다. UTF-8, 필드는 다음과 같다.

```json
{"prompt_id": "utt_004", "audio": "clips\\utt_004.wav", "speaker": "speaker_01", "text": "한국어 발음 연습을 위해 받침이 있는 문장을 읽습니다.", "duration_sec": 4.21, "license": "CC-BY-4.0"}
```

| 필드 | 필수 | 설명 |
| --- | --- | --- |
| `prompt_id` | 예 | `prompts.jsonl` 의 `prompt_id` 와 같아야 한다. 한 문장을 낭독과 섀도잉으로 두 번 녹음했으면 같은 값을 두 줄에 쓴다 |
| `audio` | 예 | 녹음 파일 경로. Windows의 `\` 와 `/` 를 모두 받고 매니페스트 기준 상대/절대 경로 모두 된다 |
| `speaker` | 예 | 화자 ID(영문·숫자·`_`·`-` 권장, 예: `speaker_01`) |
| `text` | 학습 목록에 필수 | `--verify-manifest` 에서는 생략할 수 있고, 넣으면 프롬프트 원문과 정규화 비교한다. `build_dataset_manifest.py` 는 없으면 종료 코드 2로 멈춘다 |
| `duration_sec` | 아니오 | 파일이 있으면 적힌 값을 믿지 않고 WAV를 직접 재서 0.1초 넘게 다르면 알린다 |
| `license` | 학습 목록에 필수 | `--verify-manifest` 에서는 없으면 프롬프트의 라이선스(기본 `CC-BY-4.0`)를 상속한다. `build_dataset_manifest.py` 는 상속하지 않고 미확인으로 보아 종료 코드 1로 거부한다. **대본 문장의 라이선스**이며 내 목소리를 공개한다는 뜻이 아니다. 직접 쓴 문장은 `CC0-1.0` 으로 적는다 |
| `accepted` / `status` | 아니오 | `accepted: false` 또는 `status: rejected` 인 줄은 검증과 빌드에서 뺀다 |
| `language` | 아니오 | 기본 `ko` |

### 3.4 녹음 검증과 재녹음 판정

명령은 플레이북 폴더(`ai/playbooks/tts-vc-pipeline`)에서 실행한다. 다른 곳에서 실행하면 `data/` 가 `.gitignore` 밖에 생긴다.

```powershell
python scripts/prepare_prompts.py --verify-manifest data/recordings/recordings.jsonl --prompts data/prompts/prompts.jsonl --check-files --report-json data/reports/verify.json --report-md data/reports/verify.md
```

| 코드 | 의미 | 조치 |
| --- | --- | --- |
| `missing_recording` | 프롬프트에 대응하는 녹음 매핑이 없음 | 누락 문장을 녹음하거나 이번 실험에서 제외한다 |
| `unknown_prompt` / `duplicate_recording` | 프롬프트 목록에 없는 ID / 녹음 파일 이름이 겹침 | `prompt_id` 오타를 고치거나 파일 이름을 바꾼다 |
| `missing_audio` / `missing_file` | 경로 누락 / `--check-files` 로 확인한 파일 없음 | 파일 경로를 고치거나 다시 내보낸다 |
| `duration_out_of_range` | 길이가 허용 범위(기본 3.0–10.0초) 밖 | 재녹음하거나 문장을 나눠 끊고 다시 읽는다 |
| `duration_mismatch` | 매니페스트에 적힌 길이와 실제 WAV 길이가 다름 | 다른 파일을 가리키는지 확인한다 |
| `sample_rate_low` | 샘플레이트가 24,000Hz 미만 | 마스터 녹음에서 다시 내보낸다. 낮은 파일을 올려도 잃은 고음은 돌아오지 않는다 |
| `audio_unreadable` | PCM WAV로 읽을 수 없음 | PCM WAV로 다시 내보낸다 |
| `duration_missing` | 길이 필드도 없고 WAV 로 읽을 수도 없음 | `duration_sec` 를 채우거나 PCM WAV 로 다시 내보낸다 |
| `text_mismatch` | 매니페스트의 `text` 가 프롬프트 원문과 다름 | 오타·임의 수정 문장을 원문으로 되돌린다 |
| `license_not_allowed` | 프롬프트 또는 녹음 라이선스가 허용 목록 밖(또는 미확인) | NC/ND/SA 데이터는 빼고 라이선스 표기를 고친다 |

**사람 청취 재녹음 기준(권장값, 미실측)**: 아래는 파이프라인이 자동 판정하지 않는 항목이므로 녹음자가 직접 듣고 표시한다. 수치는 일반적인 실내 녹음 기준으로 제시하는 권장값이다.

- 클리핑 발생 또는 피크가 0 dBFS 에 닿음 → 재녹음.
- 배경 소음(냉장고·에어컨·교통·키보드·반려동물)이 문장보다 눈에 띔 또는 말빠짐 없이 들어옴 → 재녹음.
- 문장 첫·끝이 잘렸거나 호흡·기침·웃음이 섞임 → 재녹음.
- 잘못 읽은 글자·받침·연음·숫자 읽기 → 재녹음.
- 목소리가 갈라지거나 너무 작음(파형이 거의 안 보임) → 재녹음.

## 4. 다음 단계

검증을 통과한 `recordings.jsonl` 로 학습 목록을 만들고([README 3.4절](README.md#34-학습-목록-만들기)), 미세조정한 뒤 기준선과 같은 문장으로 다시 잰다([README 3.5절](README.md#35-학습하고-다시-재기)).
