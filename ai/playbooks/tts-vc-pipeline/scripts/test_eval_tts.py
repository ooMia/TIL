#!/usr/bin/env python3
"""eval_tts.py 의 회귀 테스트.

실제 faster-whisper 는 쓰지 않는다. 전사는 가짜 모듈로 대신하고 우리 쪽 입출력과 계산만 확인한다.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_pipeline import read_jsonl, run_script, write_wav

SCRIPTS = Path(__file__).resolve().parent
EVAL = SCRIPTS / "eval_tts.py"
SENTENCES = SCRIPTS / "eval_sentences_ko.tsv"


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write_sentences(self, *rows: tuple[str, str, str, str]) -> Path:
        path = self.root / "sentences.tsv"
        lines = ["prompt_id\tcategory\ttext\treading", *("\t".join(r) for r in rows)]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path


class EvalSentencesTests(unittest.TestCase):
    def test_every_digit_or_latin_sentence_has_a_spoken_form(self) -> None:
        # given: ASR 이 숫자와 영어를 한글로도 원래 글자로도 적으므로 두 표기가 모두 필요하다.
        header, *lines = SENTENCES.read_text(encoding="utf-8").splitlines()
        rows = [dict(zip(header.split("\t"), line.split("\t"))) for line in lines]
        # when
        missing = [
            r["prompt_id"]
            for r in rows
            if re.search(r"[0-9A-Za-z]", r["text"]) and (not r["reading"] or re.search(r"[0-9A-Za-z]", r["reading"]))
        ]
        # then
        self.assertEqual(missing, [])
        self.assertEqual(len({r["prompt_id"] for r in rows}), len(rows))


class ReportTests(TempDirTest):
    def write_asr(self, system: str, heard: dict[str, str]) -> Path:
        folder = self.root / system
        folder.mkdir()
        (folder / "asr.jsonl").write_text(
            "".join(json.dumps({"prompt_id": k, "asr_text": v}, ensure_ascii=False) + "\n" for k, v in heard.items()),
            encoding="utf-8",
        )
        return folder

    def report(self, sentences: Path, *systems: Path) -> subprocess.CompletedProcess:
        args: list[object] = ["report", "--sentences", sentences]
        for folder in systems:
            args += ["--system", f"{folder.name}={folder}"]
        return run_script(EVAL, *args, cwd=self.root)

    def test_table_shows_error_rate_per_category(self) -> None:
        # given: 의문문 10자 중 1자를 틀리게 들었다. 띄어쓰기와 문장부호는 틀린 것으로 세지 않는다.
        sentences = self.write_sentences(
            ("s1", "평서", "비가 와서 우산을 챙겼어요.", ""), ("q1", "의문", "어디로 가면 될까요 지금?", "")
        )
        base = self.write_asr("base", {"s1": "비가와서 우산을 챙겼어요", "q1": "어디로 가면 뒬까요, 지금"})
        # when
        res = self.report(sentences, base)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("| 평서 | 1 | 0.0% |", res.stdout)
        self.assertIn("| 의문 | 1 | 10.0% |", res.stdout)

    def test_digits_and_spoken_form_are_both_correct(self) -> None:
        # given: 같은 소리를 한 시스템에서는 숫자로, 다른 시스템에서는 한글로 받아 적었다.
        sentences = self.write_sentences(("n1", "숫자", "3시에 만나요.", "세 시에 만나요."))
        digits = self.write_asr("digits", {"n1": "3시에 만나요"})
        hangul = self.write_asr("hangul", {"n1": "세 시에 만나요"})
        # when
        res = self.report(sentences, digits, hangul)
        # then
        self.assertIn("| 숫자 | 1 | 0.0% | 0.0% |", res.stdout)

    def test_sentences_heard_as_digits_are_listed_for_listening(self) -> None:
        # given: ASR 은 "세 시"도 "삼 시"도 "3시"로 적으므로 0%여도 바르게 읽었는지 알 수 없다.
        sentences = self.write_sentences(("n1", "숫자", "3시에 만나요.", "세 시에 만나요."), ("s1", "평서", "좋아요.", ""))
        base = self.write_asr("base", {"n1": "3시에 만나요", "s1": "좋아요"})
        # when
        res = self.report(sentences, base)
        # then
        self.assertRegex(res.stdout, r"숫자로 적혀.*: n1\n")

    def test_difference_interval_separates_real_change_from_noise(self) -> None:
        # given: good 은 모두 맞고, bad 는 모든 문장에서 한 글자씩 틀리고, lucky 는 한 문장만 틀렸다.
        rows = [(f"s{i:02d}", "평서", "가나다라마바사아자차", "") for i in range(20)]
        sentences = self.write_sentences(*rows)
        good = self.write_asr("good", {r[0]: r[2] for r in rows})
        bad = self.write_asr("bad", {r[0]: "가나다라마바사아자카" for r in rows})
        lucky = self.write_asr("lucky", {r[0]: ("가나다라마바사아자카" if r[0] == "s00" else r[2]) for r in rows})
        # when
        real, noise = self.report(sentences, good, bad), self.report(sentences, good, lucky)
        # then
        self.assertIn("bad − good: +10.0%p (95% 구간 +10.0 ~ +10.0)", real.stdout)
        self.assertIn("구분되지 않는다", noise.stdout)
        self.assertNotIn("구분되지 않는다", real.stdout)

    def test_only_shared_sentences_are_compared(self) -> None:
        # given: 한 시스템에 문장 하나가 빠져 있다.
        sentences = self.write_sentences(("s1", "평서", "좋아요.", ""), ("s2", "평서", "싫어요.", ""))
        full = self.write_asr("full", {"s1": "좋아요", "s2": "전혀 다른 말"})
        part = self.write_asr("part", {"s1": "좋아요"})
        # when
        res = self.report(sentences, full, part)
        # then: 빠진 문장 때문에 full 만 나빠 보이지 않는다.
        self.assertIn("| 전체 | 1 | 0.0% | 0.0% |", res.stdout)
        self.assertIn("s2", res.stderr)

    def test_audio_changed_after_transcription_is_reported(self) -> None:
        # given: old 는 받아 적은 뒤에 음성을 다시 만들었고, new 는 음성을 만든 뒤에 받아 적었다.
        sentences = self.write_sentences(("s1", "평서", "좋아요.", ""))
        old, new = self.write_asr("old", {"s1": "좋아요"}), self.write_asr("new", {"s1": "좋아요"})
        for folder in (old, new):
            write_wav(folder / "s1.wav", 0.1)
        os.utime(old / "asr.jsonl", (0, 0))
        os.utime(new / "s1.wav", (0, 0))
        # when
        res = self.report(sentences, old, new)
        # then
        self.assertIn(f"transcribe 를 다시 실행한다: {old}", res.stderr)
        self.assertNotIn(str(new), res.stderr)

    def test_no_result_file_exits_2(self) -> None:
        sentences = self.write_sentences(("s1", "평서", "좋아요.", ""))
        res = self.report(sentences, self.root / "nothing")
        self.assertEqual(res.returncode, 2)
        self.assertIn("transcribe", res.stderr)


class TranscribeTests(TempDirTest):
    def transcribe(self, folder: Path, sentences: Path) -> subprocess.CompletedProcess:
        # 가짜 faster_whisper: 들은 말 대신 파일 이름을 돌려준다.
        stub = self.root / "stub"
        stub.mkdir()
        (stub / "faster_whisper.py").write_text(
            "import os, types\n"
            "class WhisperModel:\n"
            "    def __init__(self, *a, **k): pass\n"
            "    def transcribe(self, path, **k):\n"
            "        return [types.SimpleNamespace(text=os.path.basename(path))], None\n",
            encoding="utf-8",
        )
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(stub)}):
            return run_script(EVAL, "transcribe", "--wav-dir", folder, "--sentences", sentences, cwd=self.root)

    def test_last_take_of_each_sentence_is_used(self) -> None:
        # given: 녹음기가 만든 이름과 문장 번호만 쓴 이름이 섞여 있고, 문장 번호에 '_' 가 있다.
        sentences = self.write_sentences(("105_003_1", "평서", "좋아요.", ""), ("s1", "평서", "싫어요.", ""))
        for name in ("read_105_003_1_take01", "read_105_003_1_take02", "s1", "unrelated"):
            write_wav(self.root / "me" / f"{name}.wav", 0.1)
        # when
        res = self.transcribe(self.root / "me", sentences)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            read_jsonl(self.root / "me" / "asr.jsonl"),
            [
                {"prompt_id": "105_003_1", "asr_text": "read_105_003_1_take02.wav"},
                {"prompt_id": "s1", "asr_text": "s1.wav"},
            ],
        )

    def test_recording_belongs_to_the_longest_matching_id(self) -> None:
        # given: prepare_prompts.py 는 번호가 겹치면 _2 를 붙이므로 한 번호가 다른 번호를 품을 수 있다.
        sentences = self.write_sentences(("q01", "의문", "좋아요?", ""), ("q01_2", "의문", "싫어요?", ""))
        for name in ("q01", "q01_2"):
            write_wav(self.root / "me" / f"{name}.wav", 0.1)
        # when
        res = self.transcribe(self.root / "me", sentences)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        heard = {r["prompt_id"]: r["asr_text"] for r in read_jsonl(self.root / "me" / "asr.jsonl")}
        self.assertEqual(heard, {"q01": "q01.wav", "q01_2": "q01_2.wav"})

    def test_recordings_left_out_are_named(self) -> None:
        # given: 한 문장을 그냥 읽은 녹음과 따라 읽은 녹음이 함께 있다.
        sentences = self.write_sentences(("s1", "평서", "좋아요.", ""))
        for name in ("read_s1_take01", "shadow_s1_take01"):
            write_wav(self.root / "me" / f"{name}.wav", 0.1)
        # when
        res = self.transcribe(self.root / "me", sentences)
        # then: 받아 적지 않은 녹음이 확인된 것처럼 지나가지 않는다.
        self.assertIn("read_s1_take01.wav", res.stderr)
        self.assertNotIn("shadow_s1_take01.wav", res.stderr)

    def test_folder_without_matching_wav_exits_2(self) -> None:
        sentences = self.write_sentences(("s1", "평서", "좋아요.", ""))
        write_wav(self.root / "me" / "unrelated.wav", 0.1)
        res = self.transcribe(self.root / "me", sentences)
        self.assertEqual(res.returncode, 2)
        self.assertIn("문장 번호", res.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
