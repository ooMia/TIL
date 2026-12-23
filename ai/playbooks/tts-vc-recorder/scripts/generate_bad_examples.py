#!/usr/bin/env python3
"""합성 비교 샘플 WAV 4종을 만든다 (Python 3 표준 라이브러리 전용).

생성 파일:
  - ok_reference.wav   : 정상 기준 신호 (통과 기대)
  - bad_clipping.wav   : 클리핑 왜곡 (불량 기대)
  - bad_too_quiet.wav  : 저볼륨 (불량 기대)
  - bad_noisy.wav      : 과도한 배경 노이즈 (SNR 부족 불량 기대)
  - bad_examples_meta.json : 위 파일들이 모두 "합성 신호"임을 명시하는 메타데이터

중요: 네 파일 모두 실제 사람 목소리가 아니라 코드로 합성한 참고 신호다.
음질 비교 시연·게이트 검증용이며 학습 데이터로 쓰지 않는다.

사용 예:
  python3 generate_bad_examples.py
  python3 generate_bad_examples.py --out-dir data/bad_examples --overwrite
"""

from __future__ import annotations

import argparse
import array
import datetime as _dt
import json
import math
import random
import sys
import wave
from pathlib import Path

SAMPLE_RATE = 48000
DEFAULT_DURATION = 5.0
TARGET_ACTIVE_RMS_DBFS = -18.0

EXAMPLES = (
    {
        "filename": "ok_reference.wav",
        "profile": "ok_reference",
        "label": "① 정상 기준 신호",
        "description": "3–10초 길이, 적정 볼륨(RMS 약 -18 dBFS), 클리핑 없음, 낮은 배경 잡음",
        "expected_status": "pass",
        "expected_failed_check": None,
    },
    {
        "filename": "bad_clipping.wav",
        "profile": "bad_clipping",
        "label": "② 클리핑 왜곡",
        "description": "과도한 게인으로 파형 상단이 ±1.0에 붙어 잘린 신호",
        "expected_status": "fail",
        "expected_failed_check": "clipping",
    },
    {
        "filename": "bad_too_quiet.wav",
        "profile": "bad_too_quiet",
        "label": "③ 저볼륨",
        "description": "마이크 게인이 너무 낮아 RMS가 -48 dBFS 근처인 신호",
        "expected_status": "fail",
        "expected_failed_check": "volume",
    },
    {
        "filename": "bad_noisy.wav",
        "profile": "bad_noisy",
        "label": "④ 과도한 배경 노이즈",
        "description": "목소리에 지속적인 백색 잡음이 섞여 SNR이 매우 낮은 신호",
        "expected_status": "fail",
        "expected_failed_check": "snr",
    },
)

SYNTHETIC_NOTICE = (
    "모든 파일은 실제 사람 목소리가 아닌 코드로 합성한 참고 신호입니다. "
    "음질 비교 시연과 품질 게이트 검증용이며 학습 데이터(TTS·VC)로 사용하지 마세요."
)


def ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def write_mono16_wav(path: Path, samples: list[float], sample_rate: int = SAMPLE_RATE) -> None:
    """[-1, 1] float 샘플을 Mono 16-bit PCM WAV 로 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = array.array("h")
    for s in samples:
        v = float(s)
        if v > 1.0:
            v = 1.0
        elif v < -1.0:
            v = -1.0
        if v < 0.0:
            n = int(round(v * 32768.0))
        else:
            n = int(round(v * 32767.0))
        pcm.append(max(-32768, min(32767, n)))
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(int(sample_rate))
        wav.writeframes(pcm.tobytes())


def synth_voice(
    sample_rate: int = SAMPLE_RATE,
    duration: float = DEFAULT_DURATION,
    seed: int = 7,
) -> list[float]:
    """사람 목소리를 흉내 낸 합성 기준 신호(활성 구간 RMS 약 -18 dBFS)를 만든다.

    실제 사람 목소리가 아니다. 0.3초 앞뒤 여백과 0.45초 발성 + 0.10초 간격의
    음절 리듬, 약 130 Hz 기본주파수와 배음·비브라토를 단순 합성한다.
    """
    n = int(round(sample_rate * duration))
    out = [0.0] * n
    lead = 0.30
    tail = 0.30
    syll = 0.45
    gap = 0.10
    cycle = syll + gap
    weights = (1.0, 0.55, 0.35, 0.22, 0.14, 0.09, 0.06)
    phase = 0.0
    for i in range(n):
        t = i / sample_rate
        if t < lead or t > duration - tail:
            continue
        local = t - lead
        pos = local % cycle
        if pos >= syll:
            continue
        syl_idx = int(local // cycle)
        u = pos / syll
        env = math.sin(math.pi * u) ** 0.6 if 0.0 < u < 1.0 else 0.0
        f0 = 132.0 + 10.0 * math.sin(2.0 * math.pi * 0.8 * t + syl_idx) + 3.0 * math.sin(2.0 * math.pi * 5.0 * t)
        phase += 2.0 * math.pi * f0 / sample_rate
        v = 0.0
        for h, w in enumerate(weights, 1):
            v += w * math.sin(h * phase)
        out[i] = v * env

    sum_sq = 0.0
    count = 0
    for v in out:
        if v != 0.0:
            sum_sq += v * v
            count += 1
    if count == 0:
        return out
    active_rms = math.sqrt(sum_sq / count)
    target = 10.0 ** (TARGET_ACTIVE_RMS_DBFS / 20.0)
    gain = target / active_rms if active_rms > 0 else 1.0
    return [v * gain for v in out]


def add_white_noise(samples: list[float], noise_rms_dbfs: float, seed: int = 99) -> list[float]:
    rng = random.Random(seed)
    sigma = 10.0 ** (noise_rms_dbfs / 20.0)
    return [v + rng.gauss(0.0, sigma) for v in samples]


def scale(samples: list[float], gain: float) -> list[float]:
    return [v * gain for v in samples]


def hard_clip(samples: list[float], limit: float = 0.9995) -> list[float]:
    """±limit 로 단단히 잘라 클리핑을 만든다. PCM 인코딩에서 ±0.999 이상 샘플이 생긴다."""
    return [max(-limit, min(limit, v)) for v in samples]


def build_example_samples(profile: str) -> tuple[list[float], int]:
    """프로필 이름으로 합성 샘플과 샘플레이트를 돌려준다."""
    voice = synth_voice()
    if profile == "ok_reference":
        samples = add_white_noise(voice, -68.0, seed=11)
    elif profile == "bad_clipping":
        blown = scale(voice, 5.0)
        # ±1.0 에 닿도록 자른 뒤 아주 작은 잡음을 더한다.
        clipped = hard_clip(blown, limit=1.0)
        samples = add_white_noise(clipped, -68.0, seed=13)
    elif profile == "bad_too_quiet":
        samples = add_white_noise(scale(voice, 10.0 ** (-30.0 / 20.0)), -85.0, seed=17)
    elif profile == "bad_noisy":
        samples = add_white_noise(voice, -24.0, seed=19)
    else:
        raise ValueError(f"알 수 없는 프로필: {profile}")
    return samples, SAMPLE_RATE


def make_examples(out_dir: Path, overwrite: bool = False) -> dict:
    """4종 WAV 와 합성 메타 JSON 을 out_dir 에 쓴다."""
    out_dir = Path(out_dir)
    targets = [out_dir / e["filename"] for e in EXAMPLES] + [out_dir / "bad_examples_meta.json"]
    if not overwrite:
        existing = [str(p) for p in targets if p.exists()]
        if existing:
            raise FileExistsError("이미 파일이 있다(덮어쓰려면 --overwrite): " + ", ".join(existing))
    out_dir.mkdir(parents=True, exist_ok=True)

    files_meta = []
    for entry in EXAMPLES:
        samples, rate = build_example_samples(entry["profile"])
        path = out_dir / entry["filename"]
        write_mono16_wav(path, samples, rate)
        files_meta.append(
            {
                "filename": entry["filename"],
                "label": entry["label"],
                "profile": entry["profile"],
                "synthetic": True,
                "description": entry["description"],
                "expected_status": entry["expected_status"],
                "expected_failed_check": entry["expected_failed_check"],
                "sample_rate": rate,
                "channels": 1,
                "bits_per_sample": 16,
                "duration_sec": round(len(samples) / rate, 3),
                "not_for_training": True,
            }
        )

    meta = {
        "synthetic": True,
        "notice": SYNTHETIC_NOTICE,
        "generator": "ai/playbooks/tts-vc-recorder/scripts/generate_bad_examples.py",
        "generated_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "format": {"container": "WAV", "encoding": "PCM", "channels": 1, "bits_per_sample": 16, "sample_rate": SAMPLE_RATE},
        "files": files_meta,
    }
    (out_dir / "bad_examples_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="합성 비교 샘플 WAV 4종과 합성 메타 JSON 을 생성한다.")
    parser.add_argument(
        "--out-dir",
        default=str(Path(__file__).resolve().parent.parent / "data" / "bad_examples"),
        help="출력 폴더 (기본: ai/playbooks/tts-vc-recorder/data/bad_examples)",
    )
    parser.add_argument("--overwrite", action="store_true", help="기존 파일을 덮어쓴다")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    try:
        meta = make_examples(out_dir, overwrite=args.overwrite)
    except (FileExistsError, OSError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    print(f"합성 비교 샘플 생성 완료: {out_dir}")
    print(f"주의: {meta['notice']}")
    for item in meta["files"]:
        print(f"- {item['filename']} ({item['label']}, 기대 판정: {item['expected_status']})")
    print(f"- bad_examples_meta.json (synthetic=true)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
