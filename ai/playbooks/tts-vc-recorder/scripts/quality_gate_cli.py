#!/usr/bin/env python3
"""TTS·VC 녹음 파일용 "최악 불량 게이트" CLI (Python 3 표준 라이브러리 전용, Issue #8 v2).

브라우저 녹음기(`recorder/index.html`)의 품질 게이트와 같은 항목을 같은 임계값·같은 계산으로
다시 계산해, 녹음된 `.wav` 파일이나 폴더를 일괄 재검증한다.

v1 기본 5항목(절대 기준):
  1. 클리핑 — |s| >= 0.999 인 샘플이 하나라도 있으면 불량
  2. 무음/저볼륨 — 전체 RMS dBFS 기준 (경고 < -30, 불량 < -40)
  3. 길이 이탈 — 기본 3.0–10.0초 밖이면 불량
  4. 앞뒤 과도한 침묵 — 800ms 초과 경고, 1500ms 초과 불량
  5. 추정 SNR 부족 — 방 체크 noise floor(없으면 파일의 조용한 프레임으로 추정) 대비
     25dB 미만 경고, 15dB 미만 불량

v2 추가 6항목(Issue #8 — 먹먹한 참조 음성이 통과하던 사각지대 보완):
  6. 최대 음량(Peak) — -3.0 dBFS 초과 경고, -1.0 dBFS 초과 불량 (클리핑은 그대로 유지)
  7. 선명도(Clarity) — 활성 프레임의 2~5kHz 에너지 − 100~500Hz 에너지(dB).
     본인 기준 중앙값(baseline)보다 4dB 넘게 낮으면 경고, 6dB 넘게 낮으면 불량.
     통과 녹음이 10개 미만이면 기준 불량은 경고로만 알린다(기준 없으면 값만 표시).
  8. 말소리 음량 일관성(Active RMS) — 본인 기준 중앙값 대비 ±4dB 초과 경고, ±6dB 초과 불량.
     기준이 없으면 권장 범위 -27~-17 dBFS 안내만 한다.
  9. 대역폭(Bandwidth) — 활성 구간의 3.4kHz 이상 에너지 대(對) 3.4kHz 이하 에너지 비(dB).
     3.4kHz 저역통과 컷처럼 고역이 비면 경고(-35dB 미만)/불량(-42dB 미만)으로 잡는다.
     (선명도만으로는 3.4kHz 위만 깎은 녹음을 놓친다.)
 10. DC 오프셋 — 평균 샘플 ±0.01 초과 경고
 11. 과도한 내부 침묵 — 활성 프레임 사이의 가장 긴 빈 구간 800ms 초과 경고

본인 기준(baseline)은 통과한 학습 녹음(불량이 아닌 것)들의 선명도·말소리 음량 중앙값이다.
`compute_baseline()` 으로 계산하고 JSON `{"samples", "clarity_db", "active_rms_dbfs"}` 로 주고받으며,
`--baseline FILE` 로 넣고 `--baseline-out FILE` 로 저장한다.

종료 코드: 0 모두 통과/경고, 1 불량 있음, 2 사용법·입출력 오류.

사용 예:
  python3 quality_gate_cli.py data/recordings/read_p0001_take01.wav
  python3 quality_gate_cli.py data/recordings --noise-floor-dbfs -62 --format json
  python3 quality_gate_cli.py data/recordings --baseline data/studio/voice_baseline.json
  python3 quality_gate_cli.py data/recordings/good --baseline-out data/studio/voice_baseline.json
  python3 quality_gate_cli.py data/recordings --json-out report.json --md-out report.md
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
import wave
from collections.abc import Iterable
from pathlib import Path

# --- 브라우저 `recorder/index.html`의 CORE와 맞춘 임계값 ---------------------
CLIP_ABS = 0.999
RMS_FAIL_DBFS = -40.0
RMS_WARN_DBFS = -30.0
DEFAULT_MIN_SEC = 3.0
DEFAULT_MAX_SEC = 10.0
PAD_FAIL_MS = 1500.0
PAD_WARN_MS = 800.0
SNR_FAIL_DB = 15.0
SNR_WARN_DB = 25.0
FRAME_MS = 20.0
ACTIVITY_MARGIN_DB = 6.0
PAD_FLOOR_DBFS = -50.0
PAD_CAP_DBFS = -30.0
DB_FLOOR = -120.0

# --- Issue #8 v2 추가 기준 ----------------------------------------------------
PEAK_WARN_DBFS = -3.0
PEAK_FAIL_DBFS = -1.0
CLARITY_LOW_BAND = (100.0, 500.0)     # 저역(울림) 에너지 대역
CLARITY_HIGH_BAND = (2000.0, 5000.0)  # 선명한 성분(2~5kHz) 대역
CLARITY_WARN_DB = 4.0
CLARITY_FAIL_DB = 6.0
ACTIVE_RMS_WARN_DB = 4.0
ACTIVE_RMS_FAIL_DB = 6.0
ACTIVE_RMS_RECOMMEND_LOW_DBFS = -27.0
ACTIVE_RMS_RECOMMEND_HIGH_DBFS = -17.0
BASELINE_MIN_SAMPLES = 10   # 이만큼 모이기 전에는 상대 기준 불량을 경고로만 알린다
BAND_CUTOFF_HZ = 3400.0
BAND_WARN_DB = -35.0        # 고역(3.4kHz+) 비율이 이보다 낮으면 경고
BAND_FAIL_DB = -42.0        # 이보다 낮으면 불량 (3.4kHz 저역통과 컷)
DC_OFFSET_WARN = 0.01
INTERNAL_SILENCE_WARN_MS = 800.0
SPECTRAL_FFT_SIZE_HIGH_SR = 2048  # sr >= 32000
SPECTRAL_FFT_SIZE_LOW_SR = 1024   # 16000 <= sr < 32000
SPECTRAL_FFT_SIZE_TINY_SR = 512
SPECTRAL_MAX_FRAMES = 32          # 활성 스펙트럼 프레임을 고르게 뽑는 최대 개수

VERDICTS = {
    "pass": "통과",
    "warn": "경고",
    "fail": "불량 - 재녹음 권장",
}

CHECK_ICONS = {"pass": "✓", "warn": "!", "fail": "✕"}


def ensure_utf8_stdio() -> None:
    """Windows 콘솔/파이프에서도 한글 출력이 깨지지 않게 UTF-8 로 재설정한다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def dbfs(value: float) -> float:
    """선형 진폭을 dBFS 로. 0 이하(디지털 무음)는 DB_FLOOR(-120)로 고정한다."""
    if value <= 0.0 or not math.isfinite(value):
        return DB_FLOOR
    return max(DB_FLOOR, 20.0 * math.log10(value))


def read_wav(path: Path) -> tuple[list[float], int, int]:
    """16-bit PCM WAV 를 읽어 ([-1,1] float 샘플 목록, sample_rate, channels) 를 돌려준다.

    채널이 2개 이상이면 모노로 평균 다운믹스한다. 단, 한 채널이라도 클리핑된 순간은 그 값을 남긴다.
    16-bit PCM 이 아니면 ValueError.
    """
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            sampwidth = wav.getsampwidth()
            rate = wav.getframerate()
            nframes = wav.getnframes()
            if sampwidth != 2:
                raise ValueError(f"16-bit PCM WAV만 지원한다 (sampwidth={sampwidth * 8}bit): {path}")
            if channels < 1 or rate <= 0:
                raise ValueError(f"WAV 헤더가 올바르지 않다: {path}")
            raw = wav.readframes(nframes)
    except (wave.Error, OSError, EOFError) as exc:  # EOFError: 내용이 없거나 헤더보다 짧은 파일
        raise ValueError(f"WAV 를 읽지 못했다: {path} ({exc})") from exc

    total = len(raw) // 2
    if total == 0:
        return [], rate, channels
    # little-endian signed 16-bit
    values = [
        int.from_bytes(raw[i : i + 2], "little", signed=True) / 32768.0
        for i in range(0, total * 2, 2)
    ]
    if channels > 1:
        frames = total // channels
        mono = []
        for f in range(frames):
            frame = values[f * channels : (f + 1) * channels]
            loudest = max(frame, key=abs)
            mono.append(loudest if abs(loudest) >= CLIP_ABS else sum(frame) / channels)
        return mono, rate, channels
    return values, rate, channels


def _frame_db_list(samples: list[float], sample_rate: int, frame_ms: float = FRAME_MS) -> list[float]:
    n = len(samples)
    frame_len = max(1, int(round(sample_rate * frame_ms / 1000.0)))
    dbs: list[float] = []
    for start in range(0, n - frame_len + 1, frame_len):
        ss = 0.0
        for i in range(start, start + frame_len):
            s = samples[i]
            ss += s * s
        dbs.append(dbfs(math.sqrt(ss / frame_len)))
    if not dbs and n > 0:
        ss = sum(s * s for s in samples)
        dbs.append(dbfs(math.sqrt(ss / n)))
    return dbs


def estimate_noise_floor_dbfs(samples: list[float], sample_rate: int) -> float:
    """파일의 조용한 프레임(하위 10 백분위) RMS 로 배경 잡음을 추정한다."""
    dbs = _frame_db_list(samples, sample_rate)
    if not dbs:
        return DB_FLOOR
    ordered = sorted(dbs)
    idx = int(math.floor(0.1 * (len(ordered) - 1)))
    return ordered[idx]


# --- 스펙트럼(선명도·대역폭) -------------------------------------------------

_FFT_CACHE: dict[int, tuple[list[int], list[float], list[float], list[float]]] = {}


def _fft_tables(size: int) -> tuple[list[int], list[float], list[float], list[float]]:
    """(비트 반전 순서, cos/sin 회전인자, 4항 Blackman-Harris 창)."""
    cached = _FFT_CACHE.get(size)
    if cached is not None:
        return cached
    bits = size.bit_length() - 1
    rev = [0] * size
    for i in range(size):
        r = 0
        for b in range(bits):
            if (i >> b) & 1:
                r |= 1 << (bits - 1 - b)
        rev[i] = r
    cos_t = [0.0] * (size // 2)
    sin_t = [0.0] * (size // 2)
    for k in range(size // 2):
        ang = -2.0 * math.pi * k / size
        cos_t[k] = math.cos(ang)
        sin_t[k] = math.sin(ang)
    # 4항 Blackman-Harris: 곁날개 -92dB. 3.4kHz 를 컷한 신호의 고역 누출을 줄인다.
    window = [
        0.35875
        - 0.48829 * math.cos(2.0 * math.pi * i / (size - 1))
        + 0.14128 * math.cos(4.0 * math.pi * i / (size - 1))
        - 0.01168 * math.cos(6.0 * math.pi * i / (size - 1))
        for i in range(size)
    ]
    _FFT_CACHE[size] = (rev, cos_t, sin_t, window)
    return _FFT_CACHE[size]


def _fft_in_place(re: list[float], im: list[float], cos_t: list[float], sin_t: list[float]) -> None:
    """기수-2 DIT FFT. re·im 은 이미 비트 반전 순서로 채워져 있어야 하고, 결과는 자연 순서다."""
    size = len(re)
    span = 2
    while span <= size:
        half = span >> 1
        step = size // span
        for start in range(0, size, span):
            k = 0
            for j in range(start, start + half):
                tr = re[j + half] * cos_t[k] - im[j + half] * sin_t[k]
                ti = re[j + half] * sin_t[k] + im[j + half] * cos_t[k]
                re[j + half] = re[j] - tr
                im[j + half] = im[j] - ti
                re[j] += tr
                im[j] += ti
                k += step
        span <<= 1


def _ratio_db(numerator: float, denominator: float) -> float:
    """에너지 비(dB). 한쪽이 0 이면 DB_FLOOR."""
    if numerator <= 0.0 or denominator <= 0.0:
        return DB_FLOOR
    return max(DB_FLOOR, min(-DB_FLOOR, 10.0 * math.log10(numerator / denominator)))


def spectral_bands(samples: list[float], sample_rate: int, floor_db: float) -> dict:
    """활성 프레임의 스펙트럼에서 선명도·고역 비율을 잰다.

    · 활성 프레임: FFT 창 에너지 RMS 가 floor_db + 6dB 를 넘는 창 (고르게 최대 32개)
    · 선명도(dB) = 10log10(2~5kHz 에너지 / 100~500Hz 에너지)
    · 고역 비율(dB) = 10log10(3.4kHz 이상 에너지 / 3.4kHz 미만 에너지)
    브라우저 `spectralBands()` 와 같은 창·같은 빈 경계를 쓴다.
    """
    n = len(samples)
    if sample_rate >= 32000:
        size = SPECTRAL_FFT_SIZE_HIGH_SR
    elif sample_rate >= 16000:
        size = SPECTRAL_FFT_SIZE_LOW_SR
    else:
        size = SPECTRAL_FFT_SIZE_TINY_SR
    if n < size or sample_rate <= 0:
        return {"frames": 0, "fft_size": size, "clarity_db": None, "high_ratio_db": None}

    rev, cos_t, sin_t, window = _fft_tables(size)
    active_threshold = floor_db + ACTIVITY_MARGIN_DB
    starts: list[int] = []
    for start in range(0, n - size + 1, size):
        ss = 0.0
        for i in range(start, start + size):
            s = samples[i]
            ss += s * s
        if dbfs(math.sqrt(ss / size)) > active_threshold:
            starts.append(start)
    if len(starts) > SPECTRAL_MAX_FRAMES:
        last = len(starts) - 1
        picked = [starts[round(k * last / (SPECTRAL_MAX_FRAMES - 1))] for k in range(SPECTRAL_MAX_FRAMES)]
        starts = []
        for start in picked:
            if not starts or starts[-1] != start:
                starts.append(start)
    if not starts:
        return {"frames": 0, "fft_size": size, "clarity_db": None, "high_ratio_db": None}

    low_lo, low_hi = CLARITY_LOW_BAND
    clar_lo, clar_hi = CLARITY_HIGH_BAND
    bin_width = sample_rate / size
    e_low = e_clarity = e_high = e_total = 0.0
    half = size // 2
    for start in starts:
        re = [0.0] * size
        im = [0.0] * size
        for i in range(size):
            re[rev[i]] = samples[start + i] * window[i]
        _fft_in_place(re, im, cos_t, sin_t)
        for k in range(1, half + 1):
            f = k * bin_width
            p = re[k] * re[k] + im[k] * im[k]
            e_total += p
            if low_lo <= f < low_hi:
                e_low += p
            if clar_lo <= f < clar_hi:
                e_clarity += p
            if f >= BAND_CUTOFF_HZ:
                e_high += p
    return {
        "frames": len(starts),
        "fft_size": size,
        "clarity_db": _ratio_db(e_clarity, e_low),
        "high_ratio_db": _ratio_db(e_high, e_total - e_high),
    }


# --- 본인 기준(baseline) -----------------------------------------------------

def normalize_baseline(baseline: dict | None) -> dict | None:
    """기준값 dict 에서 쓸 수 있는 숫자만 꺼낸다. 비교할 값이 하나도 없으면 None."""
    if not isinstance(baseline, dict):
        return None

    def number(key: str) -> float | None:
        try:
            value = float(baseline.get(key))
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    clarity = number("clarity_db")
    active = number("active_rms_dbfs")
    if clarity is None and active is None:
        return None
    try:
        count = int(baseline.get("samples") or 0)
    except (TypeError, ValueError):
        count = 0
    count = max(0, count)
    return {"samples": count, "clarity_db": clarity, "active_rms_dbfs": active}


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0


def compute_baseline(reports: Iterable[dict]) -> dict:
    """불량이 아닌 통과 녹음들의 선명도·말소리 음량 중앙값으로 본인 기준을 만든다."""
    clarities: list[float] = []
    actives: list[float] = []
    for report in reports:
        if report.get("status") == "fail":
            continue
        clarity = report.get("clarity_db")
        active = report.get("active_rms_dbfs")
        if isinstance(clarity, (int, float)) and isinstance(active, (int, float)):
            if math.isfinite(clarity) and math.isfinite(active):
                clarities.append(float(clarity))
                actives.append(float(active))
    count = len(clarities)
    clarity_med = _median(clarities)
    active_med = _median(actives)
    return {
        "samples": count,
        "clarity_db": round(clarity_med, 3) if clarity_med is not None else None,
        "active_rms_dbfs": round(active_med, 3) if active_med is not None else None,
        "min_samples": BASELINE_MIN_SAMPLES,
        "ready": count >= BASELINE_MIN_SAMPLES,
    }


def load_baseline(path: Path) -> dict:
    """`--baseline FILE`. JSON 객체여야 하며 쓸 수 있는 값이 없으면 ValueError."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"기준값 파일을 읽지 못했다: {path} ({exc})") from exc
    normalized = normalize_baseline(data)
    if normalized is None:
        raise ValueError(f"기준값 파일에 clarity_db / active_rms_dbfs 가 없다: {path}")
    return {**(data if isinstance(data, dict) else {}), **normalized, "min_samples": BASELINE_MIN_SAMPLES,
            "ready": normalized["samples"] >= BASELINE_MIN_SAMPLES}


def _status_rank(status: str) -> int:
    return {"pass": 0, "warn": 1, "fail": 2}[status]


def analyze_samples(
    samples: list[float],
    sample_rate: int,
    noise_floor_dbfs: float | None = None,
    min_sec: float = DEFAULT_MIN_SEC,
    max_sec: float = DEFAULT_MAX_SEC,
    baseline: dict | None = None,
) -> dict:
    """샘플 배열을 11항목 최악 불량 게이트로 분석해 JSON 직렬화 가능한 리포트를 돌려준다.

    브라우저 `analyzePcmSamples()` 와 같은 필드 이름·같은 판정 기준을 쓴다.
    baseline: {"samples", "clarity_db", "active_rms_dbfs"} — 없으면 상대 기준 검사는 값만 표시한다.
    """
    sr = int(sample_rate)
    if sr <= 0:
        raise ValueError("sample_rate 는 양수여야 한다")
    n = len(samples)
    duration_sec = n / sr if sr > 0 else 0.0
    base = normalize_baseline(baseline)
    base_count = base["samples"] if base else 0
    base_ready = base_count >= BASELINE_MIN_SAMPLES

    peak = 0.0
    sum_sq = 0.0
    clip_count = 0
    total = 0.0
    for s in samples:
        value = float(s)
        a = abs(value)
        if a > peak:
            peak = a
        if a >= CLIP_ABS:
            clip_count += 1
        sum_sq += value * value
        total += value
    rms = math.sqrt(sum_sq / n) if n > 0 else 0.0
    mean = total / n if n > 0 else 0.0
    peak_db = dbfs(peak)
    rms_db = dbfs(rms)
    dc_db = dbfs(abs(mean))

    checks: list[dict] = []

    # 1) 클리핑
    clip_ratio = clip_count / n if n > 0 else 0.0
    if clip_count > 0:
        clip_status = "fail"
        clip_detail = f"클리핑 {clip_count}개 ({clip_ratio * 100:.3f}%) — 파형이 ±{CLIP_ABS} 이상에 닿았다"
    else:
        clip_status = "pass"
        clip_detail = "클리핑 없음 (0개, 0%)"
    checks.append(
        {
            "id": "clipping",
            "label": "클리핑",
            "status": clip_status,
            "detail": clip_detail,
            "metrics": {"count": clip_count, "ratio": round(clip_ratio, 6)},
        }
    )

    # 2) 무음/저볼륨
    if rms_db < RMS_FAIL_DBFS:
        vol_status = "fail"
        vol_detail = f"RMS {rms_db:.2f} dBFS — 저볼륨/무음 (불량 기준 {RMS_FAIL_DBFS:g} dBFS 미만)"
    elif rms_db < RMS_WARN_DBFS:
        vol_status = "warn"
        vol_detail = f"RMS {rms_db:.2f} dBFS — 다소 작음 (권장 {RMS_WARN_DBFS:g} dBFS 이상)"
    else:
        vol_status = "pass"
        vol_detail = f"RMS {rms_db:.2f} dBFS (정상 범위)"
    checks.append(
        {
            "id": "volume",
            "label": "무음/저볼륨",
            "status": vol_status,
            "detail": vol_detail,
            "metrics": {"rms_dbfs": round(rms_db, 2), "peak_dbfs": round(peak_db, 2)},
        }
    )

    # 3) 길이
    if duration_sec < min_sec or duration_sec > max_sec:
        dur_status = "fail"
        dur_detail = f"{duration_sec:.2f}초 — 허용 범위 {min_sec:g}–{max_sec:g}초 밖"
    else:
        dur_status = "pass"
        dur_detail = f"{duration_sec:.2f}초 (허용 {min_sec:g}–{max_sec:g}초)"
    checks.append(
        {
            "id": "duration",
            "label": "길이",
            "status": dur_status,
            "detail": dur_detail,
            "metrics": {"duration_sec": round(duration_sec, 3), "min_sec": min_sec, "max_sec": max_sec},
        }
    )

    # 5에 쓸 배경 잡음 기준을 먼저 정한다.
    if noise_floor_dbfs is not None and math.isfinite(float(noise_floor_dbfs)):
        floor_db = max(DB_FLOOR, min(0.0, float(noise_floor_dbfs)))
        floor_source = "room_check"
    else:
        floor_db = estimate_noise_floor_dbfs(samples, sr)
        floor_source = "file_estimate"

    # 4) 앞뒤 과도한 침묵
    pad_threshold_db = min(PAD_CAP_DBFS, max(PAD_FLOOR_DBFS, floor_db + 10.0))
    pad_threshold_lin = 10.0 ** (pad_threshold_db / 20.0)
    first_idx = -1
    last_idx = -1
    for i, s in enumerate(samples):
        if abs(float(s)) >= pad_threshold_lin:
            if first_idx < 0:
                first_idx = i
            last_idx = i
    if first_idx < 0 or n == 0:
        leading_ms = duration_sec * 1000.0
        trailing_ms = 0.0
        pad_status = "fail"
        pad_detail = "활성 구간을 찾지 못했다 (전체가 임계값 이하)"
    else:
        leading_ms = first_idx / sr * 1000.0
        trailing_ms = (n - 1 - last_idx) / sr * 1000.0
        worst = max(leading_ms, trailing_ms)
        if worst > PAD_FAIL_MS:
            pad_status = "fail"
            pad_detail = f"앞 {leading_ms:.0f}ms / 뒤 {trailing_ms:.0f}ms — 기준 {PAD_FAIL_MS:g}ms 초과"
        elif worst > PAD_WARN_MS:
            pad_status = "warn"
            pad_detail = f"앞 {leading_ms:.0f}ms / 뒤 {trailing_ms:.0f}ms — 기준 {PAD_WARN_MS:g}ms 초과"
        else:
            pad_status = "pass"
            pad_detail = f"앞 {leading_ms:.0f}ms / 뒤 {trailing_ms:.0f}ms (기준 {PAD_WARN_MS:g}ms 이하)"
    checks.append(
        {
            "id": "padding",
            "label": "앞뒤 과도한 침묵",
            "status": pad_status,
            "detail": pad_detail,
            "metrics": {
                "leading_ms": round(leading_ms, 1),
                "trailing_ms": round(trailing_ms, 1),
                "threshold_dbfs": round(pad_threshold_db, 2),
            },
        }
    )

    # 5) 추정 SNR: 배경 잡음보다 6dB 이상 큰 프레임을 활성 구간으로 본다.
    frame_dbs = _frame_db_list(samples, sr)
    active_threshold = floor_db + ACTIVITY_MARGIN_DB
    active_dbs = [db for db in frame_dbs if db > active_threshold]
    if active_dbs:
        avg_power = sum(10.0 ** (db / 10.0) for db in active_dbs) / len(active_dbs)
        active_rms_db = max(DB_FLOOR, 10.0 * math.log10(max(avg_power, 1e-12)))
    else:
        active_rms_db = rms_db
    snr_db = active_rms_db - floor_db
    if snr_db < SNR_FAIL_DB:
        snr_status = "fail"
        snr_detail = f"추정 SNR {snr_db:.2f} dB — 부족 (불량 기준 {SNR_FAIL_DB:g} dB 미만, 잡음 {floor_db:.2f} dBFS)"
    elif snr_db < SNR_WARN_DB:
        snr_status = "warn"
        snr_detail = f"추정 SNR {snr_db:.2f} dB — 다소 낮음 (권장 {SNR_WARN_DB:g} dB 이상, 잡음 {floor_db:.2f} dBFS)"
    else:
        snr_status = "pass"
        snr_detail = f"추정 SNR {snr_db:.2f} dB (잡음 {floor_db:.2f} dBFS, {floor_source})"
    checks.append(
        {
            "id": "snr",
            "label": "추정 SNR",
            "status": snr_status,
            "detail": snr_detail,
            "metrics": {
                "snr_db": round(snr_db, 2),
                "noise_floor_dbfs": round(floor_db, 2),
                "noise_floor_source": floor_source,
                "active_rms_dbfs": round(active_rms_db, 2),
            },
        }
    )

    # 6) 최대 음량(피크) — 클리핑(-0.999)보다 먼저 미리 막는다
    if peak_db > PEAK_FAIL_DBFS:
        peak_status = "fail"
        peak_detail = f"피크 {peak_db:.2f} dBFS — 너무 큼 (불량 기준 {PEAK_FAIL_DBFS:g} dBFS 초과, 경고 {PEAK_WARN_DBFS:g} dBFS 초과)"
    elif peak_db > PEAK_WARN_DBFS:
        peak_status = "warn"
        peak_detail = f"피크 {peak_db:.2f} dBFS — 다소 큼 (권장 {PEAK_WARN_DBFS:g} dBFS 이하, 목표 -12 ~ -6 dBFS)"
    else:
        peak_status = "pass"
        peak_detail = f"피크 {peak_db:.2f} dBFS (기준 {PEAK_WARN_DBFS:g} dBFS 이하)"
    checks.append(
        {
            "id": "peak",
            "label": "최대 음량",
            "status": peak_status,
            "detail": peak_detail,
            "metrics": {
                "peak_dbfs": round(peak_db, 2),
                "warn_above_dbfs": PEAK_WARN_DBFS,
                "fail_above_dbfs": PEAK_FAIL_DBFS,
            },
        }
    )

    # 7) 선명도(2~5kHz − 100~500Hz) — 본인 기준 중앙값과 비교
    spectral = spectral_bands(samples, sr, floor_db)
    clarity_db = spectral["clarity_db"]
    if clarity_db is None:
        clarity_status = "pass"
        clarity_detail = "활성 구간이 없어 선명도를 재지 못했다"
        clarity_delta = None
        clarity_base = None
    else:
        clarity_base = base["clarity_db"] if base else None
        if clarity_base is None:
            clarity_status = "pass"
            clarity_delta = None
            clarity_detail = (
                f"선명도 {clarity_db:.2f} dB — 본인 기준 없음. 통과 녹음 {base_count}/{BASELINE_MIN_SAMPLES}개가 모이면 "
                f"-{CLARITY_WARN_DB:g}/-{CLARITY_FAIL_DB:g} dB 비교를 켠다"
            )
        else:
            clarity_delta = clarity_db - clarity_base
            if clarity_delta < -CLARITY_FAIL_DB:
                clarity_status = "fail" if base_ready else "warn"
                clarity_detail = (
                    f"선명도 {clarity_db:.2f} dB — 본인 기준 {clarity_base:.2f} dB 보다 {abs(clarity_delta):.2f} dB 낮음 "
                    f"(불량 기준 -{CLARITY_FAIL_DB:g} dB 초과)"
                )
            elif clarity_delta < -CLARITY_WARN_DB:
                clarity_status = "warn"
                clarity_detail = (
                    f"선명도 {clarity_db:.2f} dB — 본인 기준 {clarity_base:.2f} dB 보다 {abs(clarity_delta):.2f} dB 낮음 "
                    f"(경고 기준 -{CLARITY_WARN_DB:g} dB 초과)"
                )
            else:
                clarity_status = "pass"
                clarity_detail = f"선명도 {clarity_db:.2f} dB (본인 기준 {clarity_base:.2f} dB 대비 {clarity_delta:+.2f} dB)"
            if not base_ready and clarity_status == "warn" and clarity_delta < -CLARITY_FAIL_DB:
                clarity_detail += f" — 기준 표본 {base_count}개({BASELINE_MIN_SAMPLES}개 미만)라 경고로만 알린다"
    checks.append(
        {
            "id": "clarity",
            "label": "선명도",
            "status": clarity_status,
            "detail": clarity_detail,
            "metrics": {
                "clarity_db": round(clarity_db, 2) if clarity_db is not None else None,
                "baseline_db": round(clarity_base, 2) if clarity_base is not None else None,
                "delta_db": round(clarity_delta, 2) if clarity_delta is not None else None,
                "baseline_samples": base_count,
                "baseline_ready": base_ready,
            },
        }
    )

    # 8) 말소리 음량 일관성(활성 구간 평균 RMS) — 본인 기준 중앙값과 비교
    active_base = base["active_rms_dbfs"] if base else None
    if active_base is None:
        in_range = ACTIVE_RMS_RECOMMEND_LOW_DBFS <= active_rms_db <= ACTIVE_RMS_RECOMMEND_HIGH_DBFS
        active_status = "pass"
        active_delta = None
        active_detail = (
            f"말소리 음량 {active_rms_db:.2f} dBFS — 본인 기준 없음. 권장 범위 "
            f"{ACTIVE_RMS_RECOMMEND_LOW_DBFS:g}~{ACTIVE_RMS_RECOMMEND_HIGH_DBFS:g} dBFS "
            f"(지금 {'범위 안' if in_range else '범위 밖'})"
        )
    else:
        active_delta = active_rms_db - active_base
        if abs(active_delta) > ACTIVE_RMS_FAIL_DB:
            active_status = "fail" if base_ready else "warn"
            active_detail = (
                f"말소리 음량 {active_rms_db:.2f} dBFS — 본인 기준 {active_base:.2f} dBFS 대비 {active_delta:+.2f} dB "
                f"(불량 기준 ±{ACTIVE_RMS_FAIL_DB:g} dB 초과)"
            )
        elif abs(active_delta) > ACTIVE_RMS_WARN_DB:
            active_status = "warn"
            active_detail = (
                f"말소리 음량 {active_rms_db:.2f} dBFS — 본인 기준 {active_base:.2f} dBFS 대비 {active_delta:+.2f} dB "
                f"(경고 기준 ±{ACTIVE_RMS_WARN_DB:g} dB 초과)"
            )
        else:
            active_status = "pass"
            active_detail = f"말소리 음량 {active_rms_db:.2f} dBFS (본인 기준 {active_base:.2f} dBFS 대비 {active_delta:+.2f} dB)"
        if not base_ready and active_status == "warn" and abs(active_delta) > ACTIVE_RMS_FAIL_DB:
            active_detail += f" — 기준 표본 {base_count}개({BASELINE_MIN_SAMPLES}개 미만)라 경고로만 알린다"
    checks.append(
        {
            "id": "active_rms",
            "label": "말소리 음량 일관성",
            "status": active_status,
            "detail": active_detail,
            "metrics": {
                "active_rms_dbfs": round(active_rms_db, 2),
                "baseline_db": round(active_base, 2) if active_base is not None else None,
                "delta_db": round(active_delta, 2) if active_delta is not None else None,
                "baseline_samples": base_count,
                "baseline_ready": base_ready,
                "recommend_low_dbfs": ACTIVE_RMS_RECOMMEND_LOW_DBFS,
                "recommend_high_dbfs": ACTIVE_RMS_RECOMMEND_HIGH_DBFS,
            },
        }
    )

    # 9) 대역폭 — 3.4kHz 이상 고역 비율. 3.4kHz 저역통과 컷 감지.
    high_ratio = spectral["high_ratio_db"]
    if high_ratio is None:
        band_status = "pass"
        band_detail = "활성 구간이 없어 대역폭을 재지 못했다"
    elif high_ratio < BAND_FAIL_DB:
        band_status = "fail"
        band_detail = (
            f"고역(3.4kHz 이상) 비율 {high_ratio:.2f} dB — 먹먹함 (불량 기준 {BAND_FAIL_DB:g} dB 미만). "
            "3.4kHz 저역통과 필터가 걸렸는지 확인한다"
        )
    elif high_ratio < BAND_WARN_DB:
        band_status = "warn"
        band_detail = f"고역(3.4kHz 이상) 비율 {high_ratio:.2f} dB — 다소 먹먹함 (권장 {BAND_WARN_DB:g} dB 이상)"
    else:
        band_status = "pass"
        band_detail = f"고역(3.4kHz 이상) 비율 {high_ratio:.2f} dB (기준 {BAND_WARN_DB:g} dB 이상)"
    checks.append(
        {
            "id": "bandwidth",
            "label": "녹음 대역폭",
            "status": band_status,
            "detail": band_detail,
            "metrics": {
                "high_ratio_db": round(high_ratio, 2) if high_ratio is not None else None,
                "warn_below_db": BAND_WARN_DB,
                "fail_below_db": BAND_FAIL_DB,
                "frames": spectral["frames"],
                "fft_size": spectral["fft_size"],
            },
        }
    )

    # 10) DC 오프셋 (보조, 경고까지만)
    if abs(mean) > DC_OFFSET_WARN:
        dc_status = "warn"
        dc_detail = f"DC 오프셋 {mean:+.5f} ({dc_db:.2f} dBFS) — 기준 ±{DC_OFFSET_WARN:g} 초과"
    else:
        dc_status = "pass"
        dc_detail = f"DC 오프셋 {mean:+.5f} ({dc_db:.2f} dBFS, 기준 ±{DC_OFFSET_WARN:g} 이내)"
    checks.append(
        {
            "id": "dc_offset",
            "label": "DC 오프셋",
            "status": dc_status,
            "detail": dc_detail,
            "metrics": {"dc_offset": round(mean, 6), "dc_dbfs": round(dc_db, 2), "warn_above": DC_OFFSET_WARN},
        }
    )

    # 11) 과도한 내부 침묵 (보조, 경고까지만): 활성 프레임 사이 가장 긴 빈 구간
    active_idx = [i for i, db in enumerate(frame_dbs) if db > active_threshold]
    longest_gap_ms = 0.0
    if len(active_idx) >= 2:
        longest_gap_ms = max((active_idx[i + 1] - active_idx[i] - 1) * FRAME_MS for i in range(len(active_idx) - 1))
    if longest_gap_ms > INTERNAL_SILENCE_WARN_MS:
        gap_status = "warn"
        gap_detail = f"가장 긴 내부 침묵 {longest_gap_ms:.0f}ms — 기준 {INTERNAL_SILENCE_WARN_MS:g}ms 초과"
    else:
        gap_status = "pass"
        gap_detail = f"가장 긴 내부 침묵 {longest_gap_ms:.0f}ms (기준 {INTERNAL_SILENCE_WARN_MS:g}ms 이하)"
    checks.append(
        {
            "id": "internal_silence",
            "label": "과도한 내부 침묵",
            "status": gap_status,
            "detail": gap_detail,
            "metrics": {"longest_gap_ms": round(longest_gap_ms, 1), "warn_above_ms": INTERNAL_SILENCE_WARN_MS},
        }
    )

    worst_status = "pass"
    for check in checks:
        if _status_rank(check["status"]) > _status_rank(worst_status):
            worst_status = check["status"]

    reasons = [
        {"id": c["id"], "label": c["label"], "status": c["status"], "detail": c["detail"]}
        for c in checks
        if c["status"] != "pass"
    ]

    by_id = {c["id"]: c for c in checks}
    return {
        "status": worst_status,
        "verdict": VERDICTS[worst_status],
        "duration_sec": round(duration_sec, 3),
        "sample_rate": sr,
        "sample_count": n,
        "peak_dbfs": round(peak_db, 2),
        "rms_dbfs": round(rms_db, 2),
        "clarity_db": round(clarity_db, 2) if clarity_db is not None else None,
        "active_rms_dbfs": round(active_rms_db, 2),
        "high_ratio_db": round(high_ratio, 2) if high_ratio is not None else None,
        "clipping": {"status": by_id["clipping"]["status"], "count": clip_count, "ratio": round(clip_ratio, 6)},
        "volume": {"status": by_id["volume"]["status"], "rms_dbfs": round(rms_db, 2), "peak_dbfs": round(peak_db, 2)},
        "duration": {"status": by_id["duration"]["status"], "duration_sec": round(duration_sec, 3), "min_sec": min_sec, "max_sec": max_sec},
        "padding": dict(by_id["padding"]["metrics"], status=by_id["padding"]["status"]),
        "snr": dict(by_id["snr"]["metrics"], status=by_id["snr"]["status"], snr_db=round(snr_db, 2)),
        "peak": dict(by_id["peak"]["metrics"], status=by_id["peak"]["status"]),
        "clarity": dict(by_id["clarity"]["metrics"], status=by_id["clarity"]["status"]),
        "active_rms": dict(by_id["active_rms"]["metrics"], status=by_id["active_rms"]["status"]),
        "bandwidth": dict(by_id["bandwidth"]["metrics"], status=by_id["bandwidth"]["status"]),
        "dc_offset": dict(by_id["dc_offset"]["metrics"], status=by_id["dc_offset"]["status"]),
        "internal_silence": dict(by_id["internal_silence"]["metrics"], status=by_id["internal_silence"]["status"]),
        "baseline": {
            "applied": base is not None,
            "samples": base_count,
            "ready": base_ready,
            "clarity_db": round(base["clarity_db"], 2) if base and base["clarity_db"] is not None else None,
            "active_rms_dbfs": round(base["active_rms_dbfs"], 2) if base and base["active_rms_dbfs"] is not None else None,
        },
        "checks": checks,
        "reasons": reasons,
        "limits": {
            "clip_abs": CLIP_ABS,
            "rms_fail_dbfs": RMS_FAIL_DBFS,
            "rms_warn_dbfs": RMS_WARN_DBFS,
            "min_sec": min_sec,
            "max_sec": max_sec,
            "pad_fail_ms": PAD_FAIL_MS,
            "pad_warn_ms": PAD_WARN_MS,
            "snr_fail_db": SNR_FAIL_DB,
            "snr_warn_db": SNR_WARN_DB,
            "peak_warn_dbfs": PEAK_WARN_DBFS,
            "peak_fail_dbfs": PEAK_FAIL_DBFS,
            "clarity_warn_db": CLARITY_WARN_DB,
            "clarity_fail_db": CLARITY_FAIL_DB,
            "active_rms_warn_db": ACTIVE_RMS_WARN_DB,
            "active_rms_fail_db": ACTIVE_RMS_FAIL_DB,
            "active_rms_recommend_low_dbfs": ACTIVE_RMS_RECOMMEND_LOW_DBFS,
            "active_rms_recommend_high_dbfs": ACTIVE_RMS_RECOMMEND_HIGH_DBFS,
            "baseline_min_samples": BASELINE_MIN_SAMPLES,
            "band_cutoff_hz": BAND_CUTOFF_HZ,
            "band_warn_db": BAND_WARN_DB,
            "band_fail_db": BAND_FAIL_DB,
            "dc_offset_warn": DC_OFFSET_WARN,
            "internal_silence_warn_ms": INTERNAL_SILENCE_WARN_MS,
        },
    }


def analyze_wav(
    path: Path,
    noise_floor_dbfs: float | None = None,
    min_sec: float = DEFAULT_MIN_SEC,
    max_sec: float = DEFAULT_MAX_SEC,
    baseline: dict | None = None,
) -> dict:
    samples, rate, channels = read_wav(path)
    result = analyze_samples(
        samples,
        rate,
        noise_floor_dbfs=noise_floor_dbfs,
        min_sec=min_sec,
        max_sec=max_sec,
        baseline=baseline,
    )
    result["channels"] = channels
    return result


def collect_wav_paths(inputs: list[str]) -> tuple[list[Path], list[str]]:
    paths: list[Path] = []
    errors: list[str] = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            found = sorted(q for q in p.rglob("*.wav") if q.is_file())
            if not found:
                errors.append(f"폴더에 .wav 파일이 없다: {p}")
            paths.extend(found)
        elif p.is_file():
            paths.append(p)
        else:
            errors.append(f"파일/폴더를 찾을 수 없다: {p}")
    return paths, errors


def build_report(items: list[dict], params: dict) -> dict:
    summary = {"total": len(items), "pass": 0, "warn": 0, "fail": 0}
    for item in items:
        summary[item["status"]] += 1
    return {
        "tool": "tts-vc-recorder/quality_gate_cli.py",
        "generated_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parameters": params,
        "summary": summary,
        "items": items,
    }


def _md_escape(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def render_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# TTS·VC 녹음 최악 불량 게이트 리포트",
        "",
        f"- 생성 시각(UTC): `{report['generated_at']}`",
        f"- 파일 수: **{s['total']}** (통과 {s['pass']} / 경고 {s['warn']} / 불량 {s['fail']})",
    ]
    p = report["parameters"]
    floor = "파일별 추정" if p.get("noise_floor_dbfs") is None else f"{p['noise_floor_dbfs']} dBFS"
    baseline = p.get("baseline")
    base_text = (
        f"표본 {baseline.get('samples')}개 · 선명도 {baseline.get('clarity_db')} dB · 말소리 음량 {baseline.get('active_rms_dbfs')} dBFS"
        if isinstance(baseline, dict)
        else "없음"
    )
    lines += [
        f"- 방 체크 noise floor: {floor}",
        f"- 길이 허용 범위: {p.get('min_sec', DEFAULT_MIN_SEC):g}–{p.get('max_sec', DEFAULT_MAX_SEC):g}초",
        f"- 본인 기준(baseline): {base_text}",
        "",
        "| 판정 | 파일 | 길이(s) | RMS(dBFS) | 피크(dBFS) | 클리핑 | 앞뒤 침묵(ms) | 추정 SNR(dB) | 선명도(dB) | 고역비(dB) | 사유 |",
        "| --- | --- | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for item in report["items"]:
        reasons = "; ".join(r["detail"] for r in item["reasons"]) or "-"
        clip = f"{item['clipping']['count']}개" if item["clipping"]["count"] else "없음"
        pad = f"{item['padding']['leading_ms']:.0f}/{item['padding']['trailing_ms']:.0f}"
        clarity = "-" if item.get("clarity_db") is None else f"{item['clarity_db']:.2f}"
        high = "-" if item.get("high_ratio_db") is None else f"{item['high_ratio_db']:.2f}"
        lines.append(
            "| {verdict} | {file} | {dur:.2f} | {rms:.2f} | {peak:.2f} | {clip} | {pad} | {snr:.2f} | {clarity} | {high} | {reasons} |".format(
                verdict=_md_escape(item["verdict"]),
                file=_md_escape(item.get("filename", "")),
                dur=item["duration_sec"],
                rms=item["rms_dbfs"],
                peak=item["peak_dbfs"],
                clip=_md_escape(clip),
                pad=pad,
                snr=item["snr"]["snr_db"],
                clarity=clarity,
                high=high,
                reasons=_md_escape(reasons),
            )
        )
    lines += ["", "## 항목별 상세", ""]
    for item in report["items"]:
        lines.append(f"### {_md_escape(item.get('filename', ''))} — {_md_escape(item['verdict'])}")
        lines.append("")
        lines.append(f"- 경로: `{_md_escape(item.get('path', ''))}`")
        lines.append(
            f"- 채널: {item.get('channels', 1)} / 샘플레이트: {item['sample_rate']} Hz / 길이: {item['duration_sec']:.3f}s"
        )
        for check in item["checks"]:
            icon = CHECK_ICONS.get(check["status"], "?")
            lines.append(f"- {icon} **{_md_escape(check['label'])}**: {_md_escape(check['detail'])}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="TTS·VC 녹음 WAV/폴더를 11항목 최악 불량 게이트로 일괄 재검증한다.",
        epilog="종료 코드: 0 모두 통과/경고, 1 불량 있음, 2 사용법·입출력 오류",
    )
    parser.add_argument("paths", nargs="+", help="검사할 .wav 파일 또는 폴더(하위 *.wav 재귀)")
    parser.add_argument("--noise-floor-dbfs", type=float, default=None, help="방 체크에서 측정한 배경 소음 dBFS (없으면 파일별 추정)")
    parser.add_argument("--min-sec", type=float, default=DEFAULT_MIN_SEC, help="허용 최소 길이(초), 기본 3.0")
    parser.add_argument("--max-sec", type=float, default=DEFAULT_MAX_SEC, help="허용 최대 길이(초), 기본 10.0")
    parser.add_argument("--baseline", help="본인 기준 JSON 파일 (samples · clarity_db · active_rms_dbfs)")
    parser.add_argument("--baseline-out", help="이번에 검사한 불량 아닌 파일들로 계산한 본인 기준을 이 경로에 저장한다")
    parser.add_argument("--format", choices=["md", "json"], default="md", help="표준 출력 형식 (기본 md)")
    parser.add_argument("--json-out", help="JSON 리포트를 저장할 경로")
    parser.add_argument("--md-out", help="마크다운 리포트를 저장할 경로")
    args = parser.parse_args(argv)

    if args.min_sec < 0 or args.max_sec <= args.min_sec:
        print("오류: 길이 범위가 올바르지 않다 (0 <= min < max).", file=sys.stderr)
        return 2

    baseline = None
    if args.baseline:
        try:
            baseline = load_baseline(Path(args.baseline))
        except ValueError as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 2

    paths, path_errors = collect_wav_paths(args.paths)
    if path_errors:
        for err in path_errors:
            print(f"오류: {err}", file=sys.stderr)
        return 2
    if not paths:
        print("오류: 검사할 .wav 파일이 없다.", file=sys.stderr)
        return 2

    items: list[dict] = []
    for path in paths:
        try:
            result = analyze_wav(
                path,
                noise_floor_dbfs=args.noise_floor_dbfs,
                min_sec=args.min_sec,
                max_sec=args.max_sec,
                baseline=baseline,
            )
        except ValueError as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 2
        result["path"] = str(path)
        result["filename"] = path.name
        items.append(result)

    if args.baseline_out:
        computed = compute_baseline(items)
        write_text_atomic(Path(args.baseline_out), json.dumps(computed, ensure_ascii=False, indent=2) + "\n")

    report = build_report(
        items,
        {
            "noise_floor_dbfs": args.noise_floor_dbfs,
            "min_sec": args.min_sec,
            "max_sec": args.max_sec,
            "baseline": normalize_baseline(baseline) if baseline else None,
        },
    )

    md_text = render_markdown(report)
    json_text = render_json(report)
    if args.json_out:
        write_text_atomic(Path(args.json_out), json_text)
    if args.md_out:
        write_text_atomic(Path(args.md_out), md_text)
    sys.stdout.write(json_text if args.format == "json" else md_text)

    return 1 if report["summary"]["fail"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
