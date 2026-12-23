#!/usr/bin/env python3
"""TTS·STT 학습용 음성 원본을 master/ · train/ · review/ 와 metadata.csv 로 정리한다.

무료 오픈 소스인 ffmpeg · ffprobe 와 Python 표준 라이브러리만 사용한다.
유료 API, 상용 클라우드, 유료 편집 SW 를 쓰지 않고 과도한 노이즈 제거도 적용하지 않는다.

동작
  1. master/ : 원본 보관본. 24-bit PCM WAV(pcm_s24le). 원본이 48,000Hz 면 48,000Hz 유지, 그 외 44,100Hz.
               채널 수는 원본 유지(기본 Mono 권장). 노이즈 제거 필터를 넣지 않는다.
  2. train/  : 최종 학습용. 16-bit PCM WAV(pcm_s16le), Mono(1채널), --target-sr(24,000 또는 44,100Hz),
               무음 기준 분할 결과가 --min-dur–--max-dur(기본 3.0–10.0초)인 구간.
               분할 경계는 --pad-sec(기본 0.1초)만큼 앞뒤로 넓혀 약한 첫 자음·끝음을 보존하고,
               파일 범위 [0, 길이] 와 인접 구간 경계에서 멈춘다. 0 이면 무음 경계에서 바로 자른다.
               파일명은 [화자ID]_[일련번호 4자리].wav (예: speaker_01_0001.wav).
  3. review/ : 무음 기준 분할 결과가 범위 밖인 구간(3.0초 미만 또는 10.0초 초과). 재검토 대상으로 격리한다.
  4. metadata.csv : UTF-8. 열은 id,speaker_id,lang,text,source_lossy,duration_sec,split.
               text 는 사람이 전사해 채운다. 손실 확장자(.mp3·.m4a·.aac·.ogg·.opus·.wma)이거나
               코덱이 무손실(FLAC·ALAC·PCM)이 아니면 source_lossy=YES 로 기록한다.
  5. 기존 출력 보호 : --out-dir 에 기존 데이터셋(metadata.csv 또는 master/·train/·review/ 안의 파일)이 있으면
               --overwrite 없이는 아무 파일도 쓰지 않고 종료 코드 2 로 멈춘다. 검수한 전사문(text)을
               보존하려면 새 --out-dir 을 쓴다. 분할점이 바뀌면 같은 일련번호가 다른 음성 구간을 가리킬 수
               있으므로 기존 metadata.csv 의 text 를 ID 만으로 이어 붙이지 않는다.

사용 예
  python3 prepare_and_split.py --input raw/voice.wav --speaker speaker_01 \\
      --target-sr 24000 --out-dir dataset/

종료 코드: 0 성공, 2 입력·도구 오류 또는 기존 데이터셋 보호로 중단
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import subprocess
import sys

LOSSY_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
LOSSLESS_CODECS = {"flac", "alac"}
LOSSY_PCM = {"pcm_alaw", "pcm_mulaw"}
MASTER_CODEC = "pcm_s24le"
TRAIN_CODEC = "pcm_s16le"
META_FIELDS = ["id", "speaker_id", "lang", "text", "source_lossy", "duration_sec", "split"]
SPEAKER_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
MIN_GAP_SEC = 0.05
# ffmpeg 6.1.1 은 3샘플 같은 짧은 오프셋을 6.80272e-05 처럼 지수 표기로 출력한다.
SILENCE_EVENT_RE = re.compile(
    r"silence_(start|end):\s*(-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
)


class ToolError(RuntimeError):
    """ffprobe·ffmpeg 실행 실패."""


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    try:
        # ffmpeg 는 원본 태그를 그대로 내보내므로 UTF-8 이 아닌 글자가 섞일 수 있다
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ToolError(f"명령을 실행하지 못했다: {cmd[0]}: {exc}") from exc


def probe(path: pathlib.Path) -> tuple[dict, float]:
    """ffprobe JSON 에서 첫 오디오 스트림과 전체 길이(초)를 읽는다."""
    proc = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ])
    if proc.returncode != 0:
        raise ToolError(f"ffprobe 실패: {path}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise ToolError(f"오디오 스트림이 없다: {path}")
    stream = streams[0]
    raw_dur = (data.get("format") or {}).get("duration") or stream.get("duration")
    if raw_dur is None:
        raise ToolError(f"길이를 읽지 못했다: {path}")
    return stream, float(raw_dur)


def detect_silences(path: pathlib.Path, noise_db: float, min_silence: float,
                    duration: float) -> list[tuple[float, float]]:
    """silencedetect 로 무음 구간 (start, end) 목록을 만든다."""
    proc = run([
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", f"silencedetect=noise={noise_db:g}dB:d={min_silence:g}",
        "-f", "null", "-",
    ])
    if proc.returncode != 0:
        raise ToolError(f"silencedetect 실패: {path}: {proc.stderr.strip()[-400:]}")
    return parse_silences(proc.stderr, duration)


def parse_silences(stderr: str, duration: float) -> list[tuple[float, float]]:
    """silencedetect 로그에서 무음 구간 (start, end) 목록을 만든다.

    지수 표기(6.80272e-05)까지 읽어야 한다. 지수부를 잘라 6.80초로 읽으면
    분할 경계가 오류 없이 틀어진다.
    """
    events = [
        (m.group(1), float(m.group(2)))
        for m in SILENCE_EVENT_RE.finditer(stderr)
    ]
    silences: list[tuple[float, float]] = []
    start = None
    for kind, t in events:
        if kind == "start":
            start = max(0.0, min(t, duration))
        elif start is not None:
            silences.append((start, max(start, min(t, duration))))
            start = None
    if start is not None:
        # 파일 끝까지 무음이 이어져 silence_end 가 없는 경우
        silences.append((start, duration))
    return silences


def plan_cuts(silences: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    """무음 구간을 빼고 발화 구간 컷 목록을 만든다."""
    cuts: list[tuple[float, float]] = []
    cur = 0.0
    for start, end in silences:
        if end <= cur:
            continue
        if start > cur + MIN_GAP_SEC:
            cuts.append((cur, start))
        cur = max(cur, end)
    if duration > cur + MIN_GAP_SEC:
        cuts.append((cur, duration))
    return cuts


def apply_padding(cuts: list[tuple[float, float]], duration: float,
                  pad_sec: float) -> list[tuple[float, float]]:
    """각 발화 구간의 앞뒤를 pad_sec 만큼 넓힌다.

    약한 첫 자음·끝음이 무음 경계에 붙어 잘리지 않게 하기 위해서다.
    파일 범위 [0, duration] 안으로 자르고, 무음이 2*pad_sec 보다 짧아 인접 구간과
    겹치게 되면 두 구간이 무음의 중간점에서 만나도록 나눈다.
    pad_sec 가 0 이하면 그대로 돌려준다.
    """
    if pad_sec <= 0 or not cuts:
        return list(cuts)
    padded = [
        [max(0.0, start - pad_sec), min(duration, end + pad_sec)]
        for start, end in cuts
    ]
    for i in range(len(cuts) - 1):
        if padded[i][1] > padded[i + 1][0]:
            mid = (cuts[i][1] + cuts[i + 1][0]) / 2
            padded[i][1] = mid
            padded[i + 1][0] = mid
    return [(start, end) for start, end in padded]


def make_master(src: pathlib.Path, master: pathlib.Path, sr_master: int) -> None:
    """마스터 보관본: 24-bit PCM WAV, 노이즈 제거 필터 없음, 채널 수는 원본 유지."""
    proc = run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
        "-ar", str(sr_master), "-c:a", MASTER_CODEC, str(master),
    ])
    if proc.returncode != 0:
        raise ToolError(f"마스터 변환 실패: {proc.stderr.strip()[-400:]}")


def write_segment(master: pathlib.Path, out: pathlib.Path, start: float, end: float,
                  target_sr: int) -> None:
    """마스터에서 [start, end] 구간을 잘라 16-bit Mono 학습용 WAV 로 저장한다."""
    proc = run([
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(master),
        "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
        "-ar", str(target_sr), "-ac", "1", "-c:a", TRAIN_CODEC, str(out),
    ])
    if proc.returncode != 0:
        raise ToolError(f"분할 실패: {out}: {proc.stderr.strip()[-400:]}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="음성 원본을 master/ · train/ · review/ 와 metadata.csv 로 정리한다.")
    parser.add_argument("--input", required=True, help="원본 오디오 파일 경로")
    parser.add_argument("--speaker", required=True,
                        help="화자 ID. 영문·숫자·_·- 만 허용 (예: speaker_01)")
    parser.add_argument("--target-sr", type=int, default=24000, choices=(24000, 44100),
                        help="train/ 샘플레이트 (기본 24000)")
    parser.add_argument("--out-dir", default=".",
                        help="출력 폴더. 그 안에 master/ · train/ · review/ · metadata.csv 를 만든다")
    parser.add_argument("--lang", default="ko", help="metadata.csv 의 lang 값 (기본 ko)")
    parser.add_argument("--noise-db", type=float, default=-35.0,
                        help="silencedetect noise 임계값 dB (기본 -35)")
    parser.add_argument("--min-silence", type=float, default=0.45,
                        help="이 길이(초) 이상 침묵을 무음으로 본다 (기본 0.45)")
    parser.add_argument("--min-dur", type=float, default=3.0, help="train 최소 길이(초, 기본 3.0)")
    parser.add_argument("--max-dur", type=float, default=10.0, help="train 최대 길이(초, 기본 10.0)")
    parser.add_argument("--pad-sec", type=float, default=0.1,
                        help="분할 경계 앞뒤 여유(초, 기본 0.1). 무음 경계에서 바로 자르려면 0")
    parser.add_argument("--overwrite", action="store_true",
                        help="기존 데이터셋(metadata.csv·master/·train/·review/)이 있어도 덮어쓴다. "
                             "기본은 기존 검수 전사문 보호를 위해 파일을 쓰지 않고 중단한다")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    src = pathlib.Path(args.input)
    if not src.is_file():
        print(f"오류: 입력 파일이 없다: {src}", file=sys.stderr)
        return 2
    if not SPEAKER_RE.match(args.speaker):
        print(f"오류: --speaker 는 영문·숫자·_·- 만 쓸 수 있다: {args.speaker}", file=sys.stderr)
        return 2
    if args.min_dur <= 0 or args.max_dur <= args.min_dur:
        print("오류: --min-dur < --max-dur 이어야 하고 0보다 커야 한다", file=sys.stderr)
        return 2
    if args.pad_sec < 0:
        print("오류: --pad-sec 은 0 이상이어야 한다", file=sys.stderr)
        return 2

    out_dir = pathlib.Path(args.out_dir)
    master_dir = out_dir / "master"
    train_dir = out_dir / "train"
    review_dir = out_dir / "review"
    meta_path = out_dir / "metadata.csv"

    # 기존 데이터셋이 있으면 파일을 쓰기 전에 멈춘다. 같은 폴더에서 재실행하면
    # 사람이 검수한 metadata.csv 의 text 가 사라지고, 분할점이 바뀌면 같은 일련번호가
    # 다른 음성 구간을 가리킬 수 있어 ID 만으로 text 를 안전하게 이어 붙일 수 없다.
    existing: list[pathlib.Path] = []
    if meta_path.exists():
        existing.append(meta_path)
    for d in (master_dir, train_dir, review_dir):
        if d.is_dir() and any(d.iterdir()):
            existing.append(d)
    if existing and not args.overwrite:
        print(f"오류: 기존 데이터셋이 있어 파일을 쓰지 않고 중단했다: {out_dir}", file=sys.stderr)
        print(
            "힌트: 검수한 전사문(text)을 보존하려면 새 --out-dir 로 다시 실행한다"
            f"(예: --out-dir {out_dir}/rework). 분할점이 바뀌면 같은 일련번호가 다른 음성 구간을 "
            "가리킬 수 있어 기존 text 를 ID 로 이어 붙이지 않는다. 정말 덮어쓰려면 --overwrite 를 명시한다.",
            file=sys.stderr,
        )
        return 2

    try:
        for d in (master_dir, train_dir, review_dir):
            d.mkdir(parents=True, exist_ok=True)

        # 1) 원본 정보 조회 — 원본이 48,000Hz 면 마스터도 48,000Hz 유지, 그 외 44,100Hz
        stream, _ = probe(src)
        src_sr = int(stream.get("sample_rate") or 0)
        sr_master = 48000 if src_sr == 48000 else 44100
        # 목록에 없는 확장자(.mp4·.webm)나 손실 코덱을 담은 .wav 도 잡도록 코덱까지 본다
        codec = stream.get("codec_name") or ""
        lossless = codec in LOSSLESS_CODECS or (codec.startswith("pcm_") and codec not in LOSSY_PCM)
        src_lossy = src.suffix.lower() in LOSSY_EXTS or not lossless

        # 2) 마스터 보관본 (24-bit PCM WAV, 노이즈 제거 미적용)
        master = master_dir / f"{args.speaker}_master.wav"
        make_master(src, master, sr_master)

        # 3) 무음 기준 분할 계획
        # 원본 길이는 추정값일 수 있어(.aac, 헤더 없는 VBR .mp3) 마스터에서 다시 잰다
        _, duration = probe(master)
        silences = detect_silences(master, args.noise_db, args.min_silence, duration)
        cuts = apply_padding(plan_cuts(silences, duration), duration, args.pad_sec)

        # 4) 학습용 16-bit Mono 분할 — 3.0–10.0초는 train/, 범위 밖은 review/
        rows: list[list[str]] = []
        train_count = 0
        review_count = 0
        for idx, (start, end) in enumerate(cuts, start=1):
            start_r = round(start, 3)
            end_r = round(end, 3)
            seg_dur = round(end_r - start_r, 3)
            if seg_dur <= 0:
                continue
            seg_id = f"{args.speaker}_{idx:04d}"
            target_dir = train_dir if args.min_dur <= seg_dur <= args.max_dur else review_dir
            write_segment(master, target_dir / f"{seg_id}.wav", start_r, end_r, args.target_sr)
            if target_dir is train_dir:
                train_count += 1
            else:
                review_count += 1
            rows.append([
                seg_id, args.speaker, args.lang, "",
                "YES" if src_lossy else "NO", f"{seg_dur:.3f}",
                "train" if target_dir is train_dir else "review",
            ])

        # 5) metadata.csv (UTF-8, 단일 형식)
        with open(meta_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(META_FIELDS)
            writer.writerows(rows)
    except ToolError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    print(
        f"done: master={master} ({sr_master}Hz/24bit), train={train_count}, review={review_count}, "
        f"source_lossy={'YES' if src_lossy else 'NO'}, metadata={meta_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
