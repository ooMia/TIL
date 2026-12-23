# 내 목소리 TTS 데이터 준비와 평가 플레이북

한국어 문장을 내 목소리로 읽는 TTS(음성 합성)를 만들 때, **어느 엔진을 골라도 똑같이 필요한 부분**만 모았다. 대본 고르기, 녹음 검사, 라이선스 확인, 학습 목록 만들기, 같은 문장으로 품질 재기를 다룬다. 엔진 설치와 학습 설정은 엔진마다 다르고 자주 바뀌므로 각 엔진의 공식 문서를 따른다.

> 기준일: 2026-12-22(KST). 스크립트는 Python 3 표준 라이브러리만 쓴다(`eval_tts.py transcribe` 만 `faster-whisper` 가 필요하다). 실제 음성과 전사문은 저장소에 넣지 않는다.

## 1. 순서: 먼저 재고, 부족한 것만 채운다

요즘 TTS 모델은 학습하지 않아도 몇 초짜리 참조 음성 하나로 목소리를 흉내 낸다([GPT-SoVITS 소개](https://huggingface.co/kevinwang676/GPT-SoVITS-v3-api/blob/80b2033dccc8d5049c5bd652f602fdb9bcefc31f/docs/ko/README.md)는 5초라고 적는다). 녹음부터 모으면 학습이 꼭 필요했는지, 학습해서 나아졌는지 알 수 없다. 그래서 지금 수준을 먼저 잰다.

1. **기준선** — 고정 문장 30개([`eval_sentences_ko.tsv`](scripts/eval_sentences_ko.tsv))를 학습하지 않은 모델로 합성하고, 같은 문장을 내가 직접 읽는다. `eval_tts.py` 로 둘을 받아 적어 비교한다.
2. **판단** — 표와 직접 들은 결과로 부족한 것이 숫자 읽기인지, 발음인지, 음색인지 가린다. 기준은 [02 모듈](02-evaluation.md)에 있다. 충분하면 여기서 끝낸다.
3. **녹음** — 음색이 부족할 때 한다. 대본을 골라 읽고 파일을 검사한다. 방법은 [01 모듈](01-data-and-shadowing.md)에 있다.
4. **학습하고 다시 재기** — 검사를 통과한 녹음으로 학습 목록을 만들어 미세조정하고, 1번의 문장으로 다시 잰다.

## 2. 구성 파일

| 파일 | 역할 |
| --- | --- |
| [`01-data-and-shadowing.md`](01-data-and-shadowing.md) | 대본으로 쓸 공개 데이터의 출처와 라이선스, 대본 고르는 법, 녹음 방법, 녹음 목록 형식과 검사 항목 |
| [`02-evaluation.md`](02-evaluation.md) | 무엇과 무엇을 비교하는지, 표를 읽을 때 주의할 점, 다음 행동 고르기 |
| [`scripts/prepare_prompts.py`](scripts/prepare_prompts.py) | 읽을 대본을 고르고(`prompts.jsonl`, `prompts.tsv`), 녹음한 뒤에는 `--verify-manifest` 로 녹음을 검사한다 |
| [`scripts/build_dataset_manifest.py`](scripts/build_dataset_manifest.py) | 라이선스와 파일을 확인하고 학습 목록을 만든다. 같은 문장이 학습과 검증에 함께 들어가지 않게 나눈다 |
| [`scripts/eval_tts.py`](scripts/eval_tts.py) | 폴더의 음성을 받아 적고(`transcribe`), 문장 종류별 오류율을 비교한다(`report`) |
| [`scripts/eval_sentences_ko.tsv`](scripts/eval_sentences_ko.tsv) | 평가 문장 30개(평서·의문·숫자·영어·발음·긴문장)와 들을 때 확인할 점. 직접 쓴 문장이다 |
| [`scripts/test_pipeline.py`](scripts/test_pipeline.py), [`scripts/test_eval_tts.py`](scripts/test_eval_tts.py) | 합성 신호와 가짜 전사 모듈로 돌리는 단위 테스트 |

## 3. 빠른 시작

> ⚠️ **모든 명령은 이 폴더에서 실행한다.** `.gitignore` 는 이 폴더 아래의 `data/` 만 막는다. 저장소 루트에서 실행하면 루트에 `data/` 가 생기고, 내 목소리 녹음이 공개 저장소에 올라갈 수 있다.

```bash
cd ai/playbooks/tts-vc-pipeline
```

명령은 PowerShell과 bash에서 똑같이 동작하도록 한 줄로 적었다. Linux·macOS·WSL2에서는 `python` 대신 `python3` 를 쓴다. Windows에서는 PowerShell에서 `$env:PYTHONUTF8 = "1"` 을 먼저 실행한다.

### 3.1 기준선 재기

1. 고른 엔진으로 `scripts/eval_sentences_ko.tsv` 의 30문장을 합성해 `data/eval/base/` 에 문장 번호로 저장한다(`s01.wav`). 참조 음성은 **본인 목소리나 동의받은 목소리만** 쓴다. 모델 이름, 참조 음성, 시드를 함께 적어 둔다.
2. 같은 30문장을 직접 읽어 `data/eval/me/` 에 저장한다(약 2분 분량). 파일 이름에 문장 번호가 들어 있으면 된다(`read_s01_take01.wav`).
3. 받아 적고 비교한다. 전사는 `pip install faster-whisper` 가 필요하고 기본으로 CPU에서 돈다(4코어 CPU에서 문장당 약 5초).

   ```bash
   python scripts/eval_tts.py transcribe --wav-dir data/eval/me
   python scripts/eval_tts.py transcribe --wav-dir data/eval/base
   python scripts/eval_tts.py report --system me=data/eval/me --system base=data/eval/base
   ```

### 3.2 읽을 대본 고르기

[Zeroth-Korean](https://www.openslr.org/40/)을 받아 `data/zeroth/` 에 풀었을 때의 예다.

```bash
python scripts/prepare_prompts.py --input data/zeroth/train_data_01 --out-dir data/prompts --target-count 50 --seed 42
```

- `data/prompts/` 에 `prompts.jsonl` 과 `prompts.tsv` 가 생긴다. 기존 파일이 있으면 `--overwrite` 없이는 쓰지 않는다.
- 다른 파일을 더하려면 `--input` 을 한 번 더 쓴다. Zeroth-Korean에 없는 질문·숫자·영어 문장은 직접 써서 더한다([01 모듈 1.1절](01-data-and-shadowing.md#11-zeroth-korean-openslr-40--핵심-대본발음-레버리지)).

### 3.3 녹음 검사

고른 문장을 읽은 WAV와 녹음 목록 `recordings.jsonl` 을 `data/recordings/` 에 둔다. 목록은 한 줄에 녹음 하나이고 형식은 [01 모듈 3.3절](01-data-and-shadowing.md#33-녹음-매니페스트recordingsjsonl)에 있다. 직접 적어도 되고, [tts-vc-recorder 플레이북](../tts-vc-recorder/README.md)의 브라우저 녹음기로 녹음하면 함께 만들어진다.

```bash
python scripts/prepare_prompts.py --verify-manifest data/recordings/recordings.jsonl --prompts data/prompts/prompts.jsonl --check-files --report-json data/reports/verify.json --report-md data/reports/verify.md
```

이 검사는 파일의 길이와 형식만 본다. 대본과 다르게 읽은 녹음은 받아쓰기로 찾는다. 오류율이 높은 문장부터 나오므로 위에서부터 들어 보고 다시 녹음한다.

```bash
python scripts/eval_tts.py transcribe --wav-dir data/recordings --sentences data/prompts/prompts.tsv
python scripts/eval_tts.py report --system rec=data/recordings --sentences data/prompts/prompts.tsv --worst 10
```

한 문장을 여러 번 읽었으면 이름순으로 마지막 녹음만 받아 적고, 빠진 파일 이름을 끝에 알려 준다. 그 파일도 학습에 쓰려면 직접 들어 확인한다.

### 3.4 학습 목록 만들기

```bash
python scripts/build_dataset_manifest.py --input data/recordings/recordings.jsonl --gpt-sovits-list data/manifests/gpt_sovits_all.list --cosyvoice-jsonl data/manifests/cosyvoice_all.jsonl --split-dir data/manifests/splits --val-ratio 0.1 --seed 42 --report data/manifests/build_report.json
```

- 두 가지 형식을 만든다. GPT-SoVITS 목록은 한 줄이 `wav|speaker|ko|text` 이고 wav는 절대 경로다. 녹음 폴더를 옮기면 다시 만든다. JSONL은 `audio`·`text`·`speaker`·`split` 등이 든 범용 형식이라 다른 엔진의 형식으로 바꿀 때 쓴다.
- `Apache-2.0`·`MIT`·`CC-BY-4.0`·`CC0-1.0` 이 아닌 라이선스나 빈칸이 하나라도 있으면 종료 코드 1로 멈추고 파일을 쓰지 않는다.
- 같은 문장은 학습과 검증 가운데 한쪽에만 넣는다. 문장이나 화자가 겹쳐 검증 세트를 만들 수 없으면 종료 코드 2로 멈춘다. 검증 세트가 필요 없으면 `--val-ratio 0` 을 적는다.

### 3.5 학습하고 다시 재기

고른 엔진의 문서대로 학습한 뒤, **참조 음성과 시드는 그대로 두고** 같은 30문장을 합성해 `data/eval/tuned/` 에 저장한다.

```bash
python scripts/eval_tts.py transcribe --wav-dir data/eval/tuned
python scripts/eval_tts.py report --system me=data/eval/me --system base=data/eval/base --system tuned=data/eval/tuned
```

### 3.6 테스트

```bash
python -m unittest discover -s scripts -p 'test_*.py' -v
```

## 4. 엔진을 고를 때: 코드와 가중치의 라이선스를 따로 본다

코드가 MIT여도 가중치는 비상업용일 수 있다. 아래는 2026-12-22에 확인한 가중치 라이선스다.

| 가중치 | 라이선스 | 상업·공개 이용 |
| --- | --- | --- |
| [GPT-SoVITS](https://huggingface.co/lj1995/GPT-SoVITS/blob/8f8857563c040d542de108a2c18b0425abd6c9c5/README.md) | MIT | 가능 |
| [Qwen3-TTS 0.6B Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base/blob/5d83992436eae1d760afd27aff78a71d676296fc/README.md) | Apache-2.0 | 가능 |
| [Fun-CosyVoice3-0.5B](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512/blob/29e01c4e8d000f4bcd70751be16fa94bf3d85a18/README.md) | Apache-2.0 | 같은 문서 끝에 "academic purposes only" 문구가 있어 배포 전에 확인해야 한다 |
| [F5-TTS](https://huggingface.co/SWivid/F5-TTS/blob/84e5a410d9cead4de2f847e7c9369a6440bdfaca/README.md) | CC-BY-NC-4.0 | 불가(비상업) |
| [Fish Speech 1.5](https://huggingface.co/fishaudio/fish-speech-1.5/blob/275a984d33c33659e39eed41ff5bcd6e67517f4c/README.md) | CC-BY-NC-SA-4.0 | 불가(비상업) |

## 5. 체크리스트

- [ ] 학습하기 전에 `me` 와 `base` 를 같은 문장으로 비교한 표를 남겼는가
- [ ] 평가 문장을 학습에 넣지 않았고, 참조 음성과 시드를 바꾸지 않고 비교했는가
- [ ] 학습한 결과가 `base` 보다 나은가(95% 구간이 0을 포함하지 않고, 직접 들어도 나은가)
- [ ] 본인 목소리나 동의받은 목소리만 썼는가
- [ ] 대본과 가중치의 라이선스를 확인하고 출처를 남겼는가
- [ ] `git status` 에 음성 파일과 전사문이 없는가

## 6. 확인 안 함

- 실제 TTS 모델로 합성한 음성은 이 도구로 재 보지 않았다. `transcribe` 와 `report` 는 사람이 읽은 공개 녹음 45개로, 나머지는 합성 신호로 시험했다.
- 3절의 명령은 Linux에서 bash와 PowerShell 7.4로 실행했다. Windows PC에서는 실행하지 않았다.
- 4절은 가중치 라이선스만 확인했다. 각 엔진 코드의 라이선스와 함께 내려받는 부품의 라이선스는 확인하지 않았다.
