#!/usr/bin/env python3
"""최종 학습용 데이터셋(train/*.wav + metadata.csv)을 전수 검사해 PASS / REWORK 로 판정한다.

무료 오픈 소스인 ffprobe 와 Python 표준 라이브러리만 사용한다.

검사 항목 (7개)
  1. 확장자·코덱    : .wav, pcm_s16le
  2. 샘플레이트     : --target-sr 과 같아야 한다 (24,000 또는 44,100Hz)
  3. 비트 뎁스      : 16
  4. 채널           : 1 (Mono)
  5. 재생 시간      : --min-dur – --max-dur (기본 3.0–10.0초)
  6. 식별자·대본    : 파일명 ^[a-zA-Z0-9_-]+_[0-9]{4}$ , metadata.csv 행과 id 1:1,
                      text 공란 아님, lang=--expected-lang(기본 ko), 중복 id 없음, split=train
  7. 손실 압축 원본 : metadata.csv source_lossy 가 YES 가 아님

사용 예
  python3 validate_dataset.py --data-dir dataset --target-sr 24000
  python3 validate_dataset.py --data-dir dataset --target-sr 24000 --strict

종료 코드
  0 통과 (--strict 가 아니면 REWORK 가 있어도 요약만 출력하고 0)
  1 --strict 이고 REWORK 항목이 있음
  2 준비 오류 (data-dir·train/·metadata.csv 없음, ffprobe 실패)
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import subprocess
import sys

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+_[0-9]{4}$")
REQUIRED_META_FIELDS = ("id", "speaker_id", "lang", "text", "source_lossy")
DEFAULT_MIN_DUR = 3.0
DEFAULT_MAX_DUR = 10.0


class ToolError(RuntimeError):
    """ffprobe 실행 실패."""


def probe_wav(path: pathlib.Path) -> dict:
    try:
        proc = subprocess.run([
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_streams", "-show_format", str(path),
        ], capture_output=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ToolError(f"ffprobe 를 실행하지 못했다: {exc}") from exc
    if proc.returncode != 0:
        raise ToolError(f"ffprobe 실패: {path}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise ToolError(f"오디오 스트림이 없다: {path}")
    stream = streams[0]
    raw_bits = stream.get("bits_per_sample") or stream.get("bits_per_raw_sample") or 0
    raw_dur = (data.get("format") or {}).get("duration") or stream.get("duration") or 0
    return {
        "codec": stream.get("codec_name"),
        "sample_rate": int(stream.get("sample_rate") or 0),
        "bits": int(raw_bits or 0),
        "channels": int(stream.get("channels") or 0),
        "duration": float(raw_dur),
    }


def load_metadata(meta_path: pathlib.Path) -> tuple[dict[str, dict], set[str]]:
    """metadata.csv 를 id 기준 사전과 중복 id 집합으로 읽는다."""
    rows: dict[str, dict] = {}
    duplicates: set[str] = set()
    with open(meta_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        missing = [name for name in REQUIRED_META_FIELDS if name not in fields]
        if missing:
            raise ToolError(f"metadata.csv 필수 열이 없다: {', '.join(missing)}")
        for row in reader:
            seg_id = (row.get("id") or "").strip()
            if not seg_id:
                continue
            if seg_id in rows:
                duplicates.add(seg_id)
            rows[seg_id] = {k: (v or "") for k, v in row.items()}
    return rows, duplicates


def judge_file(wav: pathlib.Path, info: dict, meta: dict | None, args: argparse.Namespace) -> list[str]:
    issues: list[str] = []
    stem = wav.stem
    if not NAME_RE.match(stem):
        issues.append("파일명규칙")
    if info["codec"] != "pcm_s16le":
        issues.append(f"코덱:{info['codec']}")
    if info["sample_rate"] != args.target_sr:
        issues.append(f"샘플레이트:{info['sample_rate']}")
    if info["bits"] != 16:
        issues.append(f"비트:{info['bits']}")
    if info["channels"] != 1:
        issues.append(f"채널:{info['channels']}")
    if not (args.min_dur <= info["duration"] <= args.max_dur):
        issues.append(f"길이:{info['duration']:.2f}s")
    if meta is None:
        issues.append("메타누락")
    else:
        # 다시 나눈 뒤 남은 이전 파일이 새 전사문과 짝지어지는 것을 막는다
        split = (meta.get("split") or "train").strip()
        if split != "train":
            issues.append(f"분할:{split}")
        if not meta.get("text", "").strip():
            issues.append("대본누락")
        if meta.get("lang", "").strip() != args.expected_lang:
            issues.append(f"언어:{(meta.get('lang') or '(공란)').strip()}")
        if meta.get("source_lossy", "").strip().upper() == "YES":
            issues.append("손실원본(source_lossy=YES)")
    return issues


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="train/*.wav 와 metadata.csv 를 전수 검사해 PASS/REWORK 를 판정한다.")
    parser.add_argument("--data-dir", default=".",
                        help="prepare_and_split.py 의 --out-dir 로 만든 폴더 (기본 현재 폴더)")
    parser.add_argument("--target-sr", type=int, default=24000, choices=(24000, 44100),
                        help="기대하는 학습용 샘플레이트 (기본 24000)")
    parser.add_argument("--min-dur", type=float, default=DEFAULT_MIN_DUR,
                        help="최소 길이 초 (기본 3.0)")
    parser.add_argument("--max-dur", type=float, default=DEFAULT_MAX_DUR,
                        help="최대 길이 초 (기본 10.0)")
    parser.add_argument("--expected-lang", default="ko",
                        help="metadata.csv 의 lang 이 이 값과 같아야 한다 (기본 ko)")
    parser.add_argument("--strict", action="store_true",
                        help="REWORK 항목이 하나라도 있으면 종료 코드 1 로 끝낸다")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    args.expected_lang = args.expected_lang.strip()
    if not args.expected_lang:
        print("오류: --expected-lang 은 비어 있을 수 없다", file=sys.stderr)
        return 2

    data_dir = pathlib.Path(args.data_dir)
    train_dir = data_dir / "train"
    meta_path = data_dir / "metadata.csv"
    if not train_dir.is_dir():
        print(f"오류: train/ 폴더가 없다: {train_dir}", file=sys.stderr)
        return 2
    if not meta_path.is_file():
        print(f"오류: metadata.csv 가 없다: {meta_path}", file=sys.stderr)
        return 2

    try:
        rows, duplicate_ids = load_metadata(meta_path)
    except (ToolError, OSError, csv.Error) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    total = 0
    passed = 0
    rework = 0
    seen_stems: set[str] = set()

    entries = sorted(p for p in train_dir.iterdir() if p.is_file())
    for entry in entries:
        total += 1
        if entry.suffix.lower() != ".wav":
            # WAV 가 아닌 파일은 ffprobe 로 길이를 읽지 않고 형식 위반으로만 판정한다
            print(f"[REWORK] {entry.name} | - | 확장자:{entry.suffix.lower() or '(없음)'}")
            rework += 1
            continue
        seen_stems.add(entry.stem)
        try:
            info = probe_wav(entry)
        except ToolError as exc:
            print(f"오류: {exc}", file=sys.stderr)
            return 2
        meta = rows.get(entry.stem)
        issues = judge_file(entry, info, meta, args)
        if issues:
            rework += 1
            status = "REWORK"
        else:
            passed += 1
            status = "PASS"
        detail = ",".join(issues) if issues else "OK"
        print(f"[{status}] {entry.name} | {info['duration']:.2f}s | {detail}")

    # metadata.csv 쪽 문제: 중복 id, split=train 인데 파일이 없는 행
    for seg_id in sorted(duplicate_ids):
        print(f"[REWORK] {seg_id} | - | 중복ID")
        rework += 1
    for seg_id, meta in sorted(rows.items()):
        if meta.get("split", "").strip() == "train" and seg_id not in seen_stems:
            print(f"[REWORK] {seg_id} | - | 파일없음")
            rework += 1

    if total == 0:
        print("[REWORK] (train) | - | 데이터없음")
        rework += 1

    print(f"SUMMARY: total={total}, pass={passed}, rework={rework}")

    if args.strict and rework > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
