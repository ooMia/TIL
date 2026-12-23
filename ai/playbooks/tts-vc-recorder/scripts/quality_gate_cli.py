#!/usr/bin/env python3
"""TTS·VC 녹음 파일용 "최악 불량 게이트" CLI (Python 3 표준 라이브러리 전용).

브라우저 녹음기(`recorder/index.html`)의 품질 게이트와 같은 5항목을 같은 임계값으로
다시 계산해, 녹음된 `.wav` 파일이나 폴더를 일괄 재검증한다.

자동 검사 5항목:
  1. 클리핑 — |s| >= 0.999 인 샘플이 하나라도 있으면 불량
  2. 무음/저볼륨 — 전체 RMS dBFS 기준 (경고 < -30, 불량 < -40)
  3. 길이 이탈 — 기본 3.0–10.0초 밖이면 불량
  4. 앞뒤 과도한 침묵 — 800ms 초과 경고, 1500ms 초과 불량
  5. 추정 SNR 부족 — 방 체크 noise floor(없으면 파일의 조용한 프레임으로 추정) 대비
     25dB 미만 경고, 15dB 미만 불량

종료 코드: 0 모두 통과/경고, 1 불량 있음, 2 사용법·입출력 오류.

사용 예:
  python3 quality_gate_cli.py data/recordings/read_p0001_take01.wav
  python3 quality_gate_cli.py data/recordings --noise-floor-dbfs -62 --format json
  python3 quality_gate_cli.py data/recordings --json-out report.json --md-out report.md
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
import wave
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
    except (wave.Error, OSError) as exc:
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


def _status_rank(status: str) -> int:
    return {"pass": 0, "warn": 1, "fail": 2}[status]


def analyze_samples(
    samples: list[float],
    sample_rate: int,
    noise_floor_dbfs: float | None = None,
    min_sec: float = DEFAULT_MIN_SEC,
    max_sec: float = DEFAULT_MAX_SEC,
) -> dict:
    """샘플 배열을 5항목 최악 불량 게이트로 분석해 JSON 직렬화 가능한 리포트를 돌려준다.

    브라우저 `analyzePcmSamples()` 와 같은 필드 이름·같은 판정 기준을 쓴다.
    """
    sr = int(sample_rate)
    if sr <= 0:
        raise ValueError("sample_rate 는 양수여야 한다")
    n = len(samples)
    duration_sec = n / sr if sr > 0 else 0.0

    peak = 0.0
    sum_sq = 0.0
    clip_count = 0
    for s in samples:
        a = abs(float(s))
        if a > peak:
            peak = a
        if a >= CLIP_ABS:
            clip_count += 1
        sum_sq += float(s) * float(s)
    rms = math.sqrt(sum_sq / n) if n > 0 else 0.0
    peak_db = dbfs(peak)
    rms_db = dbfs(rms)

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
    active_dbs = [db for db in frame_dbs if db > floor_db + ACTIVITY_MARGIN_DB]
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
        "clipping": {"status": by_id["clipping"]["status"], "count": clip_count, "ratio": round(clip_ratio, 6)},
        "volume": {"status": by_id["volume"]["status"], "rms_dbfs": round(rms_db, 2), "peak_dbfs": round(peak_db, 2)},
        "duration": {"status": by_id["duration"]["status"], "duration_sec": round(duration_sec, 3), "min_sec": min_sec, "max_sec": max_sec},
        "padding": dict(by_id["padding"]["metrics"], status=by_id["padding"]["status"]),
        "snr": dict(by_id["snr"]["metrics"], status=by_id["snr"]["status"], snr_db=round(snr_db, 2)),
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
        },
    }


def analyze_wav(
    path: Path,
    noise_floor_dbfs: float | None = None,
    min_sec: float = DEFAULT_MIN_SEC,
    max_sec: float = DEFAULT_MAX_SEC,
) -> dict:
    samples, rate, channels = read_wav(path)
    result = analyze_samples(samples, rate, noise_floor_dbfs=noise_floor_dbfs, min_sec=min_sec, max_sec=max_sec)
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
    lines += [
        f"- 방 체크 noise floor: {floor}",
        f"- 길이 허용 범위: {p.get('min_sec', DEFAULT_MIN_SEC):g}–{p.get('max_sec', DEFAULT_MAX_SEC):g}초",
        "",
        "| 판정 | 파일 | 길이(s) | RMS(dBFS) | 피크(dBFS) | 클리핑 | 앞뒤 침묵(ms) | 추정 SNR(dB) | 사유 |",
        "| --- | --- | ---: | ---: | ---: | --- | --- | ---: | --- |",
    ]
    for item in report["items"]:
        reasons = "; ".join(r["detail"] for r in item["reasons"]) or "-"
        clip = f"{item['clipping']['count']}개" if item["clipping"]["count"] else "없음"
        pad = f"{item['padding']['leading_ms']:.0f}/{item['padding']['trailing_ms']:.0f}"
        lines.append(
            "| {verdict} | {file} | {dur:.2f} | {rms:.2f} | {peak:.2f} | {clip} | {pad} | {snr:.2f} | {reasons} |".format(
                verdict=_md_escape(item["verdict"]),
                file=_md_escape(item.get("filename", "")),
                dur=item["duration_sec"],
                rms=item["rms_dbfs"],
                peak=item["peak_dbfs"],
                clip=_md_escape(clip),
                pad=pad,
                snr=item["snr"]["snr_db"],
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
        description="TTS·VC 녹음 WAV/폴더를 5항목 최악 불량 게이트로 일괄 재검증한다.",
        epilog="종료 코드: 0 모두 통과/경고, 1 불량 있음, 2 사용법·입출력 오류",
    )
    parser.add_argument("paths", nargs="+", help="검사할 .wav 파일 또는 폴더(하위 *.wav 재귀)")
    parser.add_argument("--noise-floor-dbfs", type=float, default=None, help="방 체크에서 측정한 배경 소음 dBFS (없으면 파일별 추정)")
    parser.add_argument("--min-sec", type=float, default=DEFAULT_MIN_SEC, help="허용 최소 길이(초), 기본 3.0")
    parser.add_argument("--max-sec", type=float, default=DEFAULT_MAX_SEC, help="허용 최대 길이(초), 기본 10.0")
    parser.add_argument("--format", choices=["md", "json"], default="md", help="표준 출력 형식 (기본 md)")
    parser.add_argument("--json-out", help="JSON 리포트를 저장할 경로")
    parser.add_argument("--md-out", help="마크다운 리포트를 저장할 경로")
    args = parser.parse_args(argv)

    if args.min_sec < 0 or args.max_sec <= args.min_sec:
        print("오류: 길이 범위가 올바르지 않다 (0 <= min < max).", file=sys.stderr)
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
            )
        except ValueError as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 2
        result["path"] = str(path)
        result["filename"] = path.name
        items.append(result)

    report = build_report(
        items,
        {
            "noise_floor_dbfs": args.noise_floor_dbfs,
            "min_sec": args.min_sec,
            "max_sec": args.max_sec,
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
