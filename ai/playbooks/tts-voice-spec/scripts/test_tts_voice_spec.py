#!/usr/bin/env python3
"""prepare_and_split.py → validate_dataset.py 전체 흐름을 합성 오디오로 재현하는 테스트.

ffmpeg 의 lavfi(tone·무음)로 /tmp 아래에 합성 오디오를 만들고, 실제 CLI 를 실행해 확인한다.
  - 무손실 44.1kHz 원본: master 24-bit 44.1kHz, train 16-bit Mono 24kHz 3–10초 분할, 전사 후 PASS
  - 48kHz 원본: master 가 48kHz 를 유지
  - 3초 미만·10초 초과 구간: review/ 로 격리
  - 대본 누락: REWORK (--strict 는 종료 코드 1, 기본은 요약만 0)
  - 손실 원본(.mp3): source_lossy=YES 기록과 REWORK 판정
  - 형식·파일명·길이·메타 위반: 항목별 REWORK 검출
  - 기존 데이터셋 재실행: 검수 전사문이 든 metadata.csv 와 분할 파일을 보존하고 파일 쓰기 전에 거부,
    새 --out-dir 허용, --overwrite 명시 시에만 덮어쓰기
  - 지수 표기 무음 시각(silence_start: 6.80272e-05): ffmpeg 6.1.1 로그를 파서에 넣어 분할 경계 검증
  - 분할 여유(--pad-sec, 기본 0.1초): 앞뒤 확장, 파일 범위·인접 구간 경계 클램핑, 0 으로 끄기
  - --lang 과 검증기 --expected-lang 일치: 다른 언어도 기본 ko 와 명시 지정 모두 검증
  - 길이가 추정값인 원본(.aac, 헤더 없는 VBR .mp3): 마지막 발화가 잘리지 않음
  - 확장자와 무관한 손실 코덱(.webm·.mp4·mu-law .wav): source_lossy=YES
  - UTF-8 이 아닌 태그가 든 원본: 중단 없이 분할
  - --overwrite 뒤 train/ 에 남은 이전 음성: 새 전사문과 짝지어도 REWORK

실행
  python3 ai/playbooks/tts-voice-spec/scripts/test_tts_voice_spec.py -v

준비: ffmpeg · ffprobe(libmp3lame 포함) · Python 3 표준 라이브러리만 있으면 된다.
"""

from __future__ import annotations

import csv
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

# prepare_and_split 을 불러올 때 저장소 안에 __pycache__ 가 생기지 않게 한다
sys.dont_write_bytecode = True

HERE = pathlib.Path(__file__).resolve().parent
PREPARE = HERE / "prepare_and_split.py"
VALIDATE = HERE / "validate_dataset.py"
META_FIELDS = ["id", "speaker_id", "lang", "text", "source_lossy", "duration_sec", "split"]


def run_script(script: pathlib.Path, *args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *[str(a) for a in args]],
        capture_output=True, text=True,
    )


def make_audio(path: pathlib.Path, sr: int, segments: list[tuple[str, float]],
               codec: str = "pcm_s24le", channels: int = 1) -> None:
    """tone·silence·click 구간을 이어 붙여 합성 WAV 를 만든다. 예: [('tone',4),('silence',1)]"""
    inputs: list[str] = []
    labels: list[str] = []
    for i, (kind, dur) in enumerate(segments):
        if kind == "tone":
            inputs += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={sr}:duration={dur}"]
        elif kind == "silence":
            inputs += ["-f", "lavfi", "-i", f"anullsrc=r={sr}:cl=mono:d={dur}"]
        elif kind == "click":
            # 3샘플처럼 아주 짧은 구간은 sine duration 이 지수 표기를 거부하므로 aevalsrc 로 만든다
            inputs += ["-f", "lavfi", "-i", f"aevalsrc=0.9:s={sr}:d={dur:.6f}"]
        else:
            raise ValueError(f"알 수 없는 구간 종류: {kind}")
        labels.append(f"[{i}:a]")
    fc = "".join(labels) + f"concat=n={len(segments)}:v=0:a=1"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc,
         "-ar", str(sr), "-ac", str(channels), "-c:a", codec, str(path)],
        check=True,
    )


def probe(path: pathlib.Path) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_streams", "-show_format", str(path)],
        text=True,
    )
    data = json.loads(out)
    stream = [s for s in data["streams"] if s.get("codec_type") == "audio"][0]
    bits = stream.get("bits_per_sample") or stream.get("bits_per_raw_sample") or 0
    return {
        "codec": stream.get("codec_name"),
        "sr": int(stream.get("sample_rate") or 0),
        "bits": int(bits),
        "channels": int(stream.get("channels") or 0),
        "duration": float(data["format"]["duration"]),
    }


def read_metadata(dataset_dir: pathlib.Path) -> list[dict]:
    with open(dataset_dir / "metadata.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_metadata(dataset_dir: pathlib.Path, rows: list[dict]) -> None:
    with open(dataset_dir / "metadata.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=META_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


class TtsVoiceSpecTest(unittest.TestCase):
    def setUp(self) -> None:
        base = "/tmp" if os.path.isdir("/tmp") else None
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="tts_voice_spec_", dir=base))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def fill_text(self, dataset_dir: pathlib.Path, only_train: bool = True) -> None:
        """사람이 전사해 metadata.csv 의 text 를 채운 상태를 만든다."""
        rows = read_metadata(dataset_dir)
        for row in rows:
            if not only_train or row.get("split") == "train":
                row["text"] = f"{row['id']} 테스트 전사문입니다."
        write_metadata(dataset_dir, rows)

    def test_lossless_44100_full_flow_passes(self) -> None:
        raw = self.tmp / "raw44.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 5),
                                ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds"

        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        master = probe(ds / "master" / "speaker_01_master.wav")
        self.assertEqual((master["codec"], master["sr"], master["bits"]),
                         ("pcm_s24le", 44100, 24))

        train = sorted((ds / "train").glob("*.wav"))
        self.assertEqual([p.name for p in train],
                         ["speaker_01_0001.wav", "speaker_01_0002.wav", "speaker_01_0003.wav"])
        self.assertEqual(list((ds / "review").glob("*.wav")), [])
        # 기본 여유 --pad-sec 0.1초가 양 끝과 구간 경계에 더해진다(파일 시작·끝은 [0, 길이] 로 잘림)
        for path, want in zip(train, (4.1, 5.2, 4.1)):
            info = probe(path)
            self.assertEqual(
                (info["codec"], info["sr"], info["bits"], info["channels"]),
                ("pcm_s16le", 24000, 16, 1), path.name)
            self.assertAlmostEqual(info["duration"], want, delta=0.05, msg=path.name)

        rows = read_metadata(ds)
        self.assertEqual(list(rows[0].keys()), META_FIELDS)
        self.assertEqual([r["id"] for r in rows],
                         ["speaker_01_0001", "speaker_01_0002", "speaker_01_0003"])
        for row in rows:
            self.assertEqual(
                (row["speaker_id"], row["lang"], row["text"], row["source_lossy"], row["split"]),
                ("speaker_01", "ko", "", "NO", "train"))

        # 전사 전: 대본누락으로 REWORK, --strict 는 종료 코드 1
        before = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(before.returncode, 1, before.stdout)
        self.assertIn("대본누락", before.stdout)
        self.assertIn("SUMMARY: total=3, pass=0, rework=3", before.stdout)

        # 전사 후: 전 항목 PASS, --strict 종료 코드 0
        self.fill_text(ds)
        after = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(after.returncode, 0, after.stdout)
        self.assertEqual(after.stdout.count("[PASS]"), 3)
        self.assertIn("SUMMARY: total=3, pass=3, rework=0", after.stdout)

    def test_48000_source_keeps_48k_master(self) -> None:
        raw = self.tmp / "raw48.wav"
        make_audio(raw, 48000, [("tone", 4), ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds48"

        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_48",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        master = probe(ds / "master" / "speaker_48_master.wav")
        self.assertEqual((master["codec"], master["sr"], master["bits"]),
                         ("pcm_s24le", 48000, 24))
        for path in sorted((ds / "train").glob("*.wav")):
            self.assertEqual(probe(path)["sr"], 24000, path.name)

        self.fill_text(ds)
        result = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_target_sr_44100_accepted(self) -> None:
        raw = self.tmp / "raw441.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds441"

        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_41",
                          "--target-sr", 44100, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)
        for path in sorted((ds / "train").glob("*.wav")):
            self.assertEqual(probe(path)["sr"], 44100, path.name)

        self.fill_text(ds)
        wrong_sr = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(wrong_sr.returncode, 1, wrong_sr.stdout)
        self.assertIn("샘플레이트:44100", wrong_sr.stdout)
        right_sr = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 44100, "--strict")
        self.assertEqual(right_sr.returncode, 0, right_sr.stdout)

    def test_short_and_long_segments_quarantined_to_review(self) -> None:
        raw = self.tmp / "raw_range.wav"
        make_audio(raw, 44100, [("tone", 1.5), ("silence", 1.0), ("tone", 4),
                                ("silence", 1.0), ("tone", 11.5)])
        ds = self.tmp / "ds_range"

        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        self.assertEqual([p.name for p in sorted((ds / "train").glob("*.wav"))],
                         ["speaker_01_0002.wav"])
        self.assertEqual([p.name for p in sorted((ds / "review").glob("*.wav"))],
                         ["speaker_01_0001.wav", "speaker_01_0003.wav"])
        rows = read_metadata(ds)
        self.assertEqual([r["split"] for r in rows], ["review", "train", "review"])
        self.assertAlmostEqual(probe(ds / "review" / "speaker_01_0001.wav")["duration"],
                               1.6, delta=0.05)
        self.assertAlmostEqual(probe(ds / "review" / "speaker_01_0003.wav")["duration"],
                               11.6, delta=0.05)

        # review/ 구간은 검증 대상이 아니다: train 1건만 검사한다
        self.fill_text(ds)
        result = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("SUMMARY: total=1, pass=1, rework=0", result.stdout)

    def test_missing_transcript_marks_rework(self) -> None:
        raw = self.tmp / "raw_missing.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds_missing"
        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        # 기본 실행: REWORK 를 출력하지만 종료 코드는 0
        loose = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000)
        self.assertEqual(loose.returncode, 0, loose.stdout)
        self.assertIn("[REWORK]", loose.stdout)
        self.assertIn("대본누락", loose.stdout)
        self.assertIn("SUMMARY: total=2, pass=0, rework=2", loose.stdout)

        # 한 건만 전사: pass=1, rework=1, --strict 종료 코드 1
        rows = read_metadata(ds)
        rows[0]["text"] = "첫 번째 구간 전사문입니다."
        write_metadata(ds, rows)
        partial = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(partial.returncode, 1, partial.stdout)
        self.assertIn("SUMMARY: total=2, pass=1, rework=1", partial.stdout)

    def test_lossy_source_flagged_rework(self) -> None:
        wav = self.tmp / "raw_for_mp3.wav"
        make_audio(wav, 44100, [("tone", 4), ("silence", 1), ("tone", 4)])
        mp3 = self.tmp / "raw.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav),
             "-c:a", "libmp3lame", "-b:a", "128k", str(mp3)],
            check=True,
        )
        ds = self.tmp / "ds_lossy"
        prep = run_script(PREPARE, "--input", mp3, "--speaker", "speaker_02",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)
        self.assertIn("source_lossy=YES", prep.stdout)

        # master 는 손실 원본이라도 무손실 PCM WAV 로 보관한다
        master = probe(ds / "master" / "speaker_02_master.wav")
        self.assertEqual((master["codec"], master["bits"]), ("pcm_s24le", 24))

        rows = read_metadata(ds)
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row["source_lossy"], "YES")
            self.assertEqual(row["speaker_id"], "speaker_02")

        self.fill_text(ds)
        strict = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(strict.returncode, 1, strict.stdout)
        self.assertIn("손실원본(source_lossy=YES)", strict.stdout)
        self.assertEqual(strict.stdout.count("[PASS]"), 0)

    def test_format_name_length_and_meta_violations_detected(self) -> None:
        raw = self.tmp / "raw_bad.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4),
                                ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds_bad"
        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)
        self.fill_text(ds)

        train = ds / "train"
        # 0001: 스테레오 44.1kHz 24-bit → 코덱·샘플레이트·비트·채널 위반
        make_audio(train / "speaker_01_0001.wav", 44100, [("tone", 4)],
                   codec="pcm_s24le", channels=2)
        # 0002: 2초 길이 → 길이 위반
        make_audio(train / "speaker_01_0002.wav", 24000, [("tone", 2.0)],
                   codec="pcm_s16le", channels=1)
        # 0003: 파일명 규칙 위반(일련번호가 4자리가 아님)
        (train / "speaker_01_0003.wav").rename(train / "speaker_01_3.wav")
        # WAV 가 아닌 파일 → 확장자 위반
        (train / "notes.mp3").write_bytes(b"not audio")
        # split=train 인데 파일이 없는 메타 행 → 파일없음
        rows = read_metadata(ds)
        rows.append({"id": "speaker_01_0099", "speaker_id": "speaker_01", "lang": "ko",
                     "text": "테스트", "source_lossy": "NO", "duration_sec": "4.000",
                     "split": "train"})
        write_metadata(ds, rows)

        result = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(result.returncode, 1, result.stdout)
        for token in ("코덱:pcm_s24le", "샘플레이트:44100", "비트:24", "채널:2",
                      "길이:2.00s", "파일명규칙", "확장자:.mp3", "파일없음"):
            self.assertIn(token, result.stdout, token)
        self.assertNotIn("[PASS]", result.stdout)

    def test_rerun_refuses_existing_dataset_and_preserves_transcripts(self) -> None:
        raw = self.tmp / "raw_protect.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds_protect"
        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        # 사람이 검수한 전사문을 metadata.csv 에 넣어 둔다
        self.fill_text(ds)
        meta_path = ds / "metadata.csv"
        before_meta = meta_path.read_bytes()
        self.assertIn("테스트 전사문입니다.", before_meta.decode("utf-8"))
        before_wavs = {p.relative_to(ds): p.read_bytes() for p in ds.rglob("*.wav")}

        # 같은 출력 폴더 재실행: 아무 파일도 쓰지 않고 거부하며 기존 바이트를 보존한다
        rerun = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                           "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(rerun.returncode, 2, rerun.stdout)
        self.assertIn("기존 데이터셋", rerun.stderr)
        self.assertIn("--out-dir", rerun.stderr)
        self.assertEqual(meta_path.read_bytes(), before_meta)
        after_wavs = {p.relative_to(ds): p.read_bytes() for p in ds.rglob("*.wav")}
        self.assertEqual(after_wavs, before_wavs)

        # metadata.csv 없이 분할 파일만 남은 기존 출력도 거부하고 손대지 않는다
        partial = self.tmp / "ds_partial"
        (partial / "train").mkdir(parents=True)
        leftover = partial / "train" / "speaker_01_0001.wav"
        leftover.write_bytes(b"existing")
        blocked = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                             "--target-sr", 24000, "--out-dir", partial)
        self.assertEqual(blocked.returncode, 2, blocked.stdout)
        self.assertEqual(leftover.read_bytes(), b"existing")
        self.assertFalse((partial / "metadata.csv").exists())

        # 새 --out-dir: 성공하고 기존 검수 전사문은 그대로다
        new_ds = self.tmp / "ds_protect_v2"
        fresh = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                           "--target-sr", 24000, "--out-dir", new_ds)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.assertEqual(meta_path.read_bytes(), before_meta)
        for row in read_metadata(new_ds):
            self.assertEqual(row["text"], "")

        # --overwrite 명시 시에만 덮어쓴다 (text 는 새로 비어 있는 상태로 생성)
        forced = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                            "--target-sr", 24000, "--out-dir", ds, "--overwrite")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertNotEqual(meta_path.read_bytes(), before_meta)
        for row in read_metadata(ds):
            self.assertEqual(row["text"], "")

    def test_empty_train_dir_flagged(self) -> None:
        ds = self.tmp / "ds_empty"
        (ds / "train").mkdir(parents=True)
        write_metadata(ds, [])
        result = run_script(VALIDATE, "--data-dir", ds, "--target-sr", 24000, "--strict")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("데이터없음", result.stdout)

    def test_silence_log_exponent_notation_parsed(self) -> None:
        """ffmpeg 6.1.1 은 맨 앞 3샘플 클릭을 silence_start: 6.80272e-05 로 출력한다.

        지수부를 읽지 못해 6.80초로 잘리면 4초 두 구간이 6.803초와 3.197초로 분할된다.
        """
        import prepare_and_split as ps

        stderr = (
            "[Parsed_silencedetect_0 @ 0x1] silence_start: 6.80272e-05\n"
            "[Parsed_silencedetect_0 @ 0x1] silence_end: 1.00006 | silence_duration: 1\n"
            "[Parsed_silencedetect_0 @ 0x1] silence_start: 5.00006\n"
            "[Parsed_silencedetect_0 @ 0x1] silence_end: 6.00006 | silence_duration: 1\n"
        )
        silences = ps.parse_silences(stderr, 10.0)
        self.assertEqual(len(silences), 2)
        self.assertAlmostEqual(silences[0][0], 6.80272e-05, places=6)
        self.assertAlmostEqual(silences[0][1], 1.00006, places=5)
        self.assertAlmostEqual(silences[1][0], 5.00006, places=5)
        self.assertAlmostEqual(silences[1][1], 6.00006, places=5)

        cuts = ps.apply_padding(ps.plan_cuts(silences, 10.0), 10.0, 0.0)
        self.assertEqual(len(cuts), 2)
        self.assertAlmostEqual(cuts[0][0], 1.00006, places=5)
        self.assertAlmostEqual(cuts[0][1], 5.00006, places=5)
        self.assertAlmostEqual(cuts[1][0], 6.00006, places=5)
        self.assertAlmostEqual(cuts[1][1], 10.0, places=5)

    def test_leading_three_sample_click_splits_into_full_segments(self) -> None:
        # claude 재현 입력: 맨 앞 3샘플 0.9 클릭, 1초 무음, 4초 사인, 1초 무음, 4초 사인.
        # ffmpeg 6.1.1 은 이 클릭을 silence_start: 6.80272e-05 로 출력한다.
        raw = self.tmp / "raw_click.wav"
        make_audio(raw, 44100, [("click", 3 / 44100), ("silence", 1), ("tone", 4),
                                ("silence", 1), ("tone", 4)])
        ds = self.tmp / "ds_click"
        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds, "--pad-sec", 0)
        self.assertEqual(prep.returncode, 0, prep.stderr)

        durations = [probe(p)["duration"] for p in sorted((ds / "train").glob("*.wav"))]
        self.assertEqual(len(durations), 2, durations)
        for dur in durations:
            self.assertAlmostEqual(dur, 4.0, delta=0.1)

    def test_apply_padding_clamps_to_file_and_neighbor_boundaries(self) -> None:
        import prepare_and_split as ps

        def assert_cuts(got, want):
            self.assertEqual(len(got), len(want))
            for (gs, ge), (ws, we) in zip(got, want):
                self.assertAlmostEqual(gs, ws, places=6)
                self.assertAlmostEqual(ge, we, places=6)

        self.assertEqual(ps.apply_padding([], 10.0, 0.1), [])
        # 0 이면 무음 경계 그대로
        assert_cuts(ps.apply_padding([(0.0, 4.0), (5.0, 9.0)], 9.0, 0.0),
                    [(0.0, 4.0), (5.0, 9.0)])
        # 파일 시작·끝은 [0, duration] 으로 잘고, 무음 쪽으로 0.1초씩 넓힌다
        assert_cuts(ps.apply_padding([(0.0, 4.0), (5.0, 9.0)], 9.0, 0.1),
                    [(0.0, 4.1), (4.9, 9.0)])
        assert_cuts(ps.apply_padding([(0.2, 4.0)], 4.05, 0.5),
                    [(0.0, 4.05)])
        # 무음 0.1초가 양쪽 여유 0.2초보다 짧으면 무음 중간점(4.05)에서 만난다
        assert_cuts(ps.apply_padding([(0.0, 4.0), (4.1, 8.0)], 8.0, 0.1),
                    [(0.0, 4.05), (4.05, 8.0)])

    def test_pad_sec_cli_default_and_disable(self) -> None:
        raw = self.tmp / "raw_pad.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4)])

        # 기본값 0.1: 첫 구간은 0에서 시작해 4.1초, 둘째 구간은 9초에서 끝나 4.1초
        ds = self.tmp / "ds_pad"
        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds)
        self.assertEqual(prep.returncode, 0, prep.stderr)
        for path in sorted((ds / "train").glob("*.wav")):
            self.assertAlmostEqual(probe(path)["duration"], 4.1, delta=0.05, msg=path.name)
        for row in read_metadata(ds):
            self.assertAlmostEqual(float(row["duration_sec"]), 4.1, delta=0.05)

        # --pad-sec 0: 무음 경계에서 바로 잘라 4.0초
        ds0 = self.tmp / "ds_pad0"
        prep0 = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                           "--target-sr", 24000, "--out-dir", ds0, "--pad-sec", 0)
        self.assertEqual(prep0.returncode, 0, prep0.stderr)
        for path in sorted((ds0 / "train").glob("*.wav")):
            self.assertAlmostEqual(probe(path)["duration"], 4.0, delta=0.05, msg=path.name)

        # 여유 0.5초와 무음 1.0초: 두 구간이 무음 중간점에서 만난다
        ds5 = self.tmp / "ds_pad5"
        prep5 = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                           "--target-sr", 24000, "--out-dir", ds5, "--pad-sec", 0.5)
        self.assertEqual(prep5.returncode, 0, prep5.stderr)
        for path in sorted((ds5 / "train").glob("*.wav")):
            self.assertAlmostEqual(probe(path)["duration"], 4.5, delta=0.05, msg=path.name)

        negative = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                              "--target-sr", 24000, "--out-dir", self.tmp / "ds_neg",
                              "--pad-sec", -0.1)
        self.assertEqual(negative.returncode, 2, negative.stdout)
        self.assertIn("--pad-sec", negative.stderr)

    def test_expected_lang_option_matches_prepared_lang(self) -> None:
        raw = self.tmp / "raw_lang.wav"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4)])

        # prepare --lang en → 기본 기대 언어 ko 와 어긋나 언어:en REWORK
        ds_en = self.tmp / "ds_en"
        prep = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                          "--target-sr", 24000, "--out-dir", ds_en, "--lang", "en")
        self.assertEqual(prep.returncode, 0, prep.stderr)
        self.fill_text(ds_en)
        for row in read_metadata(ds_en):
            self.assertEqual(row["lang"], "en")

        default = run_script(VALIDATE, "--data-dir", ds_en, "--target-sr", 24000, "--strict")
        self.assertEqual(default.returncode, 1, default.stdout)
        self.assertIn("언어:en", default.stdout)
        self.assertEqual(default.stdout.count("[PASS]"), 0)

        matched = run_script(VALIDATE, "--data-dir", ds_en, "--target-sr", 24000,
                             "--expected-lang", "en", "--strict")
        self.assertEqual(matched.returncode, 0, matched.stdout)
        self.assertEqual(matched.stdout.count("[PASS]"), 2)

        # 반대 방향: 기본 ko 데이터셋에 --expected-lang en → 언어:ko REWORK
        ds_ko = self.tmp / "ds_ko"
        prep_ko = run_script(PREPARE, "--input", raw, "--speaker", "speaker_01",
                             "--target-sr", 24000, "--out-dir", ds_ko)
        self.assertEqual(prep_ko.returncode, 0, prep_ko.stderr)
        self.fill_text(ds_ko)
        mismatch = run_script(VALIDATE, "--data-dir", ds_ko, "--target-sr", 24000,
                              "--expected-lang", "en", "--strict")
        self.assertEqual(mismatch.returncode, 1, mismatch.stdout)
        self.assertIn("언어:ko", mismatch.stdout)

        empty = run_script(VALIDATE, "--data-dir", ds_ko, "--target-sr", 24000,
                           "--expected-lang", "  ")
        self.assertEqual(empty.returncode, 2, empty.stdout)
        self.assertIn("--expected-lang", empty.stderr)

    def test_estimated_source_duration_keeps_last_utterance(self) -> None:
        # .aac(ADTS)와 Xing 헤더가 없는 VBR .mp3 는 ffprobe 길이가 비트레이트로 추정한 값이다.
        # 그 값으로 자르면 마지막 발화가 오류 없이 잘리거나 사라진다.
        wav = self.tmp / "raw.wav"
        make_audio(wav, 44100, [("tone", 4), ("silence", 1)] * 3 + [("tone", 4)])
        for name, options in (("raw.mp3", ["-c:a", "libmp3lame", "-q:a", "4", "-write_xing", "0"]),
                              ("raw.aac", ["-c:a", "aac", "-f", "adts"])):
            with self.subTest(name):
                raw, ds = self.tmp / name, self.tmp / f"ds_{name}"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), *options, str(raw)], check=True)
                prep = run_script(PREPARE, "--input", raw, "--speaker", "s", "--out-dir", ds)
                self.assertEqual(prep.returncode, 0, prep.stderr)
                train = sorted((ds / "train").glob("*.wav"))
                self.assertEqual([p.name for p in train], [f"s_{i:04d}.wav" for i in range(1, 5)])
                self.assertAlmostEqual(probe(train[-1])["duration"], 4.1, delta=0.1)

    def test_lossy_codec_is_flagged_whatever_the_extension(self) -> None:
        wav = self.tmp / "raw.wav"
        make_audio(wav, 48000, [("tone", 4)])
        for name, options, want in (("a.webm", ["-c:a", "opus", "-strict", "-2"], "YES"),
                                    ("b.mp4", ["-c:a", "aac"], "YES"),
                                    ("c.wav", ["-c:a", "pcm_mulaw"], "YES"),
                                    ("d.wav", ["-c:a", "pcm_s16le"], "NO"),
                                    ("e.flac", ["-c:a", "flac"], "NO")):
            with self.subTest(name):
                raw, ds = self.tmp / name, self.tmp / f"ds_{name}"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), *options, str(raw)], check=True)
                prep = run_script(PREPARE, "--input", raw, "--speaker", "s", "--out-dir", ds)
                self.assertEqual(prep.returncode, 0, prep.stderr)
                self.assertEqual([row["source_lossy"] for row in read_metadata(ds)], [want])

    def test_source_tag_that_is_not_utf8_does_not_stop_the_run(self) -> None:
        # ffmpeg 는 태그를 stderr 에 그대로 내보낸다. CP949 로 "녹음" 을 넣은 WAV 를 만든다
        raw, ds = self.tmp / "raw.wav", self.tmp / "ds"
        make_audio(raw, 44100, [("tone", 4)], codec="pcm_s16le")
        title = "녹음".encode("cp949") + b"\0\0"
        info = b"INFOINAM" + struct.pack("<I", len(title)) + title
        data = raw.read_bytes() + b"LIST" + struct.pack("<I", len(info)) + info
        raw.write_bytes(data[:4] + struct.pack("<I", len(data) - 8) + data[8:])

        prep = run_script(PREPARE, "--input", raw, "--speaker", "s", "--out-dir", ds)

        self.assertEqual(prep.returncode, 0, prep.stderr)
        self.assertEqual(len(read_metadata(ds)), 1)

    def test_leftover_audio_after_overwrite_is_not_passed(self) -> None:
        # 다시 나누면 s_0001 은 14초짜리 review 가 되지만 train/ 에는 이전 4초 파일이 남는다
        raw, ds = self.tmp / "raw.wav", self.tmp / "ds"
        make_audio(raw, 44100, [("tone", 4), ("silence", 1), ("tone", 4), ("silence", 1), ("tone", 4)])
        for extra in ([], ["--overwrite", "--min-silence", "1.5"]):
            prep = run_script(PREPARE, "--input", raw, "--speaker", "s", "--out-dir", ds, *extra)
            self.assertEqual(prep.returncode, 0, prep.stderr)
        self.fill_text(ds, only_train=False)

        got = run_script(VALIDATE, "--data-dir", ds, "--strict")

        self.assertEqual(got.returncode, 1, got.stdout)
        self.assertRegex(got.stdout, r"\[REWORK\] s_0001\.wav .*분할:review")


if __name__ == "__main__":
    unittest.main()
