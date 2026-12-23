#!/usr/bin/env python3
"""tts-vc-pipeline 스크립트의 회귀 테스트.

Python 3 표준 라이브러리(unittest)만 사용하며, 임시 폴더에서 실제 스크립트를
서브프로세스로 실행해 입출력 파일과 종료 코드를 확인한다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
PREPARE = SCRIPTS / "prepare_prompts.py"
BUILD = SCRIPTS / "build_dataset_manifest.py"

sys.path.insert(0, str(SCRIPTS))
import build_dataset_manifest as bdm  # noqa: E402
import prepare_prompts as pp  # noqa: E402


def run_script(script: Path, *args: object, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, str(script), *[str(a) for a in args]]
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=120,
    )


def write_wav(path: Path, seconds: float, rate: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * frames)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


SAMPLE_TRANS = "\n".join(
    [
        "utt_001 안녕하세요, 오늘 날씨가 정말 좋네요.",
        "utt_002 안녕하세요,   오늘 날씨가 정말 좋네요.",
        "utt_003 짧음",
        "utt_004 한국어 발음 연습을 위해 받침이 있는 문장을 읽습니다.",
        "utt_005 바다가 보이는 언덕 위에서 노래를 불렀습니다.",
        "utt_006 꽃이 피는 봄날에 친구와 함께 공원을 산책했습니다.",
        "utt_007 오늘은 친구들과 함께 도서관에 가서 한국어 발음 연습을 오랫동안 했습니다.",
        "utt_008 가나다라마바사아자차카타파하가나다라마바사아자차카타",
        "",
    ]
)


class PreparePromptsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.trans = self.root / "zeroth.trans.txt"
        self.trans.write_text(SAMPLE_TRANS, encoding="utf-8")
        self.out = self.root / "out"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_normalize_dedupe_and_outputs(self) -> None:
        res = run_script(
            PREPARE,
            "--input", self.trans,
            "--out-dir", self.out,
            "--target-count", "3",
            "--min-chars", "12",
            "--max-chars", "60",
            "--seed", "7",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = read_jsonl(self.out / "prompts.jsonl")
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r["text"] for r in rows}), 3)
        self.assertEqual(len({r["prompt_id"] for r in rows}), 3)
        # 중복(공백만 다른 utt_002)과 짧은 문장(utt_003)은 빠진다.
        ids = {r["prompt_id"] for r in rows}
        self.assertNotIn("utt_003", ids)
        self.assertNotIn("utt_002", ids)
        for r in rows:
            self.assertGreaterEqual(r["char_len"], 12)
            self.assertLessEqual(r["char_len"], 60)
            self.assertEqual(r["license"], "CC-BY-4.0")
            self.assertEqual(r["source"], "zeroth-korean")
            self.assertTrue(r["stratum"].startswith("len"))
        tsv_lines = (self.out / "prompts.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(tsv_lines[0], "prompt_id\tchar_len\tstratum\ttext")
        self.assertEqual(len(tsv_lines), 4)
        self.assertIn("한국어", "\n".join(tsv_lines))

    def test_deterministic_sampling_and_strata(self) -> None:
        out_a = self.root / "a"
        out_b = self.root / "b"
        for out in (out_a, out_b):
            res = run_script(
                PREPARE,
                "--input", self.trans,
                "--out-dir", out,
                "--target-count", "4",
                "--seed", "123",
                cwd=self.root,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            (out_a / "prompts.jsonl").read_bytes(),
            (out_b / "prompts.jsonl").read_bytes(),
        )
        rows = read_jsonl(out_a / "prompts.jsonl")
        self.assertEqual(len(rows), 4)
        self.assertGreaterEqual(len({r["stratum"] for r in rows}), 2)

    def test_overwrite_refused_unless_flag(self) -> None:
        args = ["--input", self.trans, "--out-dir", self.out, "--target-count", "2", "--seed", "1"]
        self.assertEqual(run_script(PREPARE, *args, cwd=self.root).returncode, 0)
        sentinel = '{"sentinel": true}\n'
        (self.out / "prompts.jsonl").write_text(sentinel, encoding="utf-8")
        res = run_script(PREPARE, *args, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        self.assertIn("--overwrite", res.stderr)
        self.assertEqual((self.out / "prompts.jsonl").read_text(encoding="utf-8"), sentinel)
        res = run_script(PREPARE, *args, "--overwrite", cwd=self.root)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotEqual((self.out / "prompts.jsonl").read_text(encoding="utf-8"), sentinel)

    def test_tsv_with_bom_and_jsonl_inputs(self) -> None:
        tsv = self.root / "prompts.tsv"
        tsv.write_text(
            "\ufeffprompt_id\ttext\nkr-1\t받침이 있는 문장을 또박또박 읽습니다.\n",
            encoding="utf-8",
        )
        jsonl = self.root / "extra.jsonl"
        jsonl.write_text(
            json.dumps({"id": "kr-2", "text": "봄날의 바다를 바라보며 노래를 불렀습니다."}, ensure_ascii=False)
            + "\n",
            encoding="utf-8",
        )
        res = run_script(
            PREPARE,
            "--input", tsv,
            "--input", jsonl,
            "--out-dir", self.out,
            "--target-count", "5",
            "--seed", "3",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        ids = {r["prompt_id"] for r in read_jsonl(self.out / "prompts.jsonl")}
        self.assertEqual(ids, {"kr-1", "kr-2"})

    def test_empty_and_broken_inputs(self) -> None:
        empty = self.root / "empty.trans.txt"
        empty.write_text("", encoding="utf-8")
        res = run_script(PREPARE, "--input", empty, "--out-dir", self.out, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        broken = self.root / "broken.trans.txt"
        broken.write_text("only_id_no_text\nutter_1 이 문장은 정상이며 길이도 충분합니다.\n", encoding="utf-8")
        res = run_script(PREPARE, "--input", broken, "--out-dir", self.out, "--seed", "1", cwd=self.root)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("깨진 줄", res.stderr)
        self.assertEqual(len(read_jsonl(self.out / "prompts.jsonl")), 1)
        all_broken = self.root / "allbroken.trans.txt"
        all_broken.write_text("only_id\n", encoding="utf-8")
        res = run_script(PREPARE, "--input", all_broken, "--out-dir", self.root / "x", cwd=self.root)
        self.assertEqual(res.returncode, 2)

    def test_folder_input_reads_nested_zeroth_transcripts(self) -> None:
        # given: 실제 배포본처럼 화자 폴더마다 전사문이 하나씩 있다.
        base = self.root / "zeroth" / "train_data_01" / "003"
        for spk, text in (("104", "우리는 좁은 골목길을 따라 천천히 걸었다"), ("105", "그는 새로운 곳에서 다시 일을 시작했다")):
            (base / spk).mkdir(parents=True)
            (base / spk / f"{spk}_003.trans.txt").write_text(f"{spk}_003_0001 {text}\n", encoding="utf-8")
        # when: 와일드카드 없이 폴더만 넘긴다.
        res = run_script(PREPARE, "--input", self.root / "zeroth" / "train_data_01", "--out-dir", self.out, cwd=self.root)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        ids = {r["prompt_id"] for r in read_jsonl(self.out / "prompts.jsonl")}
        self.assertEqual(ids, {"104_003_0001", "105_003_0001"})

    def test_folder_without_transcripts_exits_2(self) -> None:
        (self.root / "empty_dir").mkdir()
        res = run_script(PREPARE, "--input", self.root / "empty_dir", "--out-dir", self.out, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        self.assertIn("*.trans.txt", res.stderr)

    def _write_common_voice_tsv(self) -> Path:
        tsv = self.root / "validated.tsv"
        tsv.write_text(
            "client_id\tpath\tsentence_id\tsentence\tlocale\n"
            "abc\tcommon_voice_ko_1.mp3\ts1\t저는 오늘 도서관에서 책을 두 권 빌렸어요.\tko\n",
            encoding="utf-8",
        )
        return tsv

    def test_common_voice_tsv_uses_sentence_column(self) -> None:
        # given: Common Voice 의 문장 열 이름은 text 가 아니라 sentence 다.
        tsv = self._write_common_voice_tsv()
        # when
        res = run_script(PREPARE, "--input", tsv, "--out-dir", self.out, cwd=self.root)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = read_jsonl(self.out / "prompts.jsonl")
        self.assertEqual([r["text"] for r in rows], ["저는 오늘 도서관에서 책을 두 권 빌렸어요."])

    def test_unlabelled_tsv_is_not_recorded_as_zeroth(self) -> None:
        # given: 출처와 라이선스를 적지 않은 다른 데이터셋
        tsv = self._write_common_voice_tsv()
        # when
        run_script(PREPARE, "--input", tsv, "--out-dir", self.out, cwd=self.root)
        # then: 모르는 값은 비워 두어 뒤의 라이선스 게이트가 막게 한다.
        rows = read_jsonl(self.out / "prompts.jsonl")
        self.assertEqual([(r["license"], r["source"]) for r in rows], [("", "")])

    def test_license_and_source_columns_of_own_tsv_are_kept(self) -> None:
        # given: 직접 쓴 대본에 라이선스와 출처를 적었다.
        tsv = self.root / "own.tsv"
        tsv.write_text(
            "prompt_id\ttext\tlicense\tsource\nq01\t내일은 비가 온다고 하니 우산을 챙길까요\tCC0-1.0\town\n", encoding="utf-8"
        )
        # when
        res = run_script(PREPARE, "--input", tsv, "--out-dir", self.out, cwd=self.root)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([(r["license"], r["source"]) for r in read_jsonl(self.out / "prompts.jsonl")], [("CC0-1.0", "own")])

    def test_license_option_does_not_relabel_zeroth_sentences(self) -> None:
        # given: 출처를 이미 아는 Zeroth 전사문과 출처가 적혀 있지 않은 Common Voice
        zeroth = self.root / "105_003.trans.txt"
        zeroth.write_text("105_003_0001 그는 새로운 곳에서 다시 일을 시작했다\n", encoding="utf-8")
        # when: Common Voice 의 라이선스와 출처를 주고 한 번에 넣는다.
        res = run_script(
            PREPARE, "--input", zeroth, "--input", self._write_common_voice_tsv(),
            "--license", "CC0-1.0", "--source", "common-voice-ko", "--out-dir", self.out, cwd=self.root,
        )
        # then: Zeroth 문장의 CC BY 고지 근거가 남는다.
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            {r["prompt_id"]: (r["license"], r["source"]) for r in read_jsonl(self.out / "prompts.jsonl")},
            {"105_003_0001": ("CC-BY-4.0", "zeroth-korean"), "s1": ("CC0-1.0", "common-voice-ko")},
        )

    def test_text_without_hangul_is_skipped(self) -> None:
        # given: 열이 밀려 문장 자리에 파일 이름이 들어온 입력
        jsonl = self.root / "shifted.jsonl"
        jsonl.write_text('{"id": "x", "text": "common_voice_ko_36541234.mp3"}\n', encoding="utf-8")
        # when
        res = run_script(PREPARE, "--input", jsonl, "--out-dir", self.out, cwd=self.root)
        # then
        self.assertEqual(res.returncode, 2)
        self.assertIn("한글", res.stderr)

    def test_sentence_not_written_as_spoken_is_skipped(self) -> None:
        # given: 로마자·숫자가 든 문장과 읽는 대로 한글로 적은 문장
        tsv = self.root / "own.tsv"
        tsv.write_text(
            "prompt_id\ttext\n"
            "latin\tPython으로 만든 파일을 저장해 주세요\n"
            "digit\t전체 금액은 12만 8천 원으로 정했어요\n"
            "spoken\t파이썬으로 만든 파일을 저장해 주세요\n",
            encoding="utf-8",
        )
        # when
        res = run_script(PREPARE, "--input", tsv, "--out-dir", self.out, cwd=self.root)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([r["prompt_id"] for r in read_jsonl(self.out / "prompts.jsonl")], ["spoken"])
        self.assertIn("읽는 대로", res.stderr)

    def test_default_length_filter_keeps_readings_under_ten_seconds(self) -> None:
        # given: 공백을 뺀 46자. 실제 Zeroth 낭독에서는 이 길이부터 10초를 넘는 녹음이 늘어난다.
        trans = self.root / "long.trans.txt"
        trans.write_text(f"ok_1 {'가나다라마' * 9}\nlong_1 {'가나다라마' * 9}바\n", encoding="utf-8")
        # when
        res = run_script(PREPARE, "--input", trans, "--out-dir", self.out, cwd=self.root)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([r["prompt_id"] for r in read_jsonl(self.out / "prompts.jsonl")], ["ok_1"])

    def _make_prompts(self, n: int = 3) -> list[dict]:
        res = run_script(
            PREPARE,
            "--input", self.trans,
            "--out-dir", self.out,
            "--target-count", str(n),
            "--seed", "5",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        return read_jsonl(self.out / "prompts.jsonl")

    def test_verify_pass_with_backslash_paths_and_wav_duration(self) -> None:
        prompts = self._make_prompts(2)
        wav_dir = self.root / "clips"
        manifest_lines = []
        for i, p in enumerate(prompts, 1):
            write_wav(wav_dir / f"rec_{i}.wav", 4.0)
            # Windows 스타일 역슬래시 경로를 그대로 넣는다.
            manifest_lines.append(
                json.dumps(
                    {
                        "prompt_id": p["prompt_id"],
                        "audio": f"clips\\rec_{i}.wav",
                        "text": p["text"],
                        "duration_sec": 4.0,
                    },
                    ensure_ascii=False,
                )
            )
        manifest = self.root / "recordings.jsonl"
        manifest.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
        report_json = self.root / "report.json"
        report_md = self.root / "report.md"
        res = run_script(
            PREPARE,
            "--verify-manifest", manifest,
            "--prompts", self.out / "prompts.jsonl",
            "--check-files",
            "--report-json", report_json,
            "--report-md", report_md,
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("VERIFY: PASS", res.stdout)
        report = json.loads(report_json.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["items"][0]["audio"], "clips/rec_1.wav")
        self.assertIn("# 녹음 매니페스트 검증 리포트", report_md.read_text(encoding="utf-8"))

        # duration_sec 를 빼면 wave 모듈이 WAV 길이(4초)를 읽는다.
        manifest_lines = [
            json.dumps({"prompt_id": p["prompt_id"], "audio": f"clips\\rec_{i}.wav"}, ensure_ascii=False)
            for i, p in enumerate(prompts, 1)
        ]
        manifest.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
        res = run_script(
            PREPARE,
            "--verify-manifest", manifest,
            "--prompts", self.out / "prompts.jsonl",
            "--check-files",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("mapped=2", res.stdout)

    def test_verify_detects_mapping_duration_text_and_license_issues(self) -> None:
        prompts = self._make_prompts(4)
        p0, p1, p2 = prompts[:3]  # 4번째 프롬프트는 일부러 매핑하지 않는다.
        manifest = self.root / "recordings.jsonl"
        lines = [
            {"prompt_id": p0["prompt_id"], "audio": "a.wav", "duration_sec": 1.5, "text": p0["text"]},
            {"prompt_id": p1["prompt_id"], "audio": "b.wav", "duration_sec": 4.0, "text": "다른 문장입니다."},
            {"prompt_id": p2["prompt_id"], "audio": "c.wav", "duration_sec": 12.0, "license": "CC BY-NC-SA 4.0"},
            {"prompt_id": "ghost", "audio": "g.wav", "duration_sec": 4.0},
        ]
        manifest.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8"
        )
        report_json = self.root / "report.json"
        report_md = self.root / "report.md"
        res = run_script(
            PREPARE,
            "--verify-manifest", manifest,
            "--prompts", self.out / "prompts.jsonl",
            "--report-json", report_json,
            "--report-md", report_md,
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        report = json.loads(report_json.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "FAIL")
        codes = {i["code"] for i in report["issues"]}
        self.assertTrue(
            {
                "duration_out_of_range",
                "text_mismatch",
                "license_not_allowed",
                "unknown_prompt",
                "missing_recording",
            }.issubset(codes),
            codes,
        )
        self.assertEqual(report["summary"]["missing_recording"], 1)
        md = report_md.read_text(encoding="utf-8")
        self.assertIn("duration_out_of_range", md)
        self.assertIn("license_not_allowed", md)
        # p2 는 길이 이탈 + 라이선스 위반 두 문제로 FAIL 표시
        items = {i["prompt_id"]: i for i in report["items"]}
        self.assertEqual(items[p2["prompt_id"]]["status"], "FAIL")

    def test_verify_wav_duration_out_of_range(self) -> None:
        prompts = self._make_prompts(1)
        write_wav(self.root / "short.wav", 1.2)
        manifest = self.root / "rec.jsonl"
        manifest.write_text(
            json.dumps({"prompt_id": prompts[0]["prompt_id"], "audio": "short.wav"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        report_json = self.root / "r.json"
        res = run_script(
            PREPARE,
            "--verify-manifest", manifest,
            "--prompts", self.out / "prompts.jsonl",
            "--check-files",
            "--report-json", report_json,
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 1)
        codes = {i["code"] for i in json.loads(report_json.read_text(encoding="utf-8"))["issues"]}
        self.assertIn("duration_out_of_range", codes)

    def _verify(self, rows: list[dict]) -> tuple[int, dict]:
        """rows 를 녹음 매니페스트로 써서 검증하고 (종료 코드, JSON 리포트)를 돌려준다."""
        manifest = self.root / "recordings.jsonl"
        manifest.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        report = self.root / "verify.json"
        res = run_script(
            PREPARE,
            "--verify-manifest", manifest,
            "--prompts", self.out / "prompts.jsonl",
            "--check-files",
            "--report-json", report,
            cwd=self.root,
        )
        return res.returncode, json.loads(report.read_text(encoding="utf-8"))

    def _issue_codes(self, report: dict) -> set[str]:
        return {i["code"] for i in report["issues"]}

    def test_verify_measures_wav_instead_of_trusting_manifest(self) -> None:
        # given: 매니페스트에는 5초라고 적혀 있지만 실제 파일은 0.4초다.
        pid = self._make_prompts(1)[0]["prompt_id"]
        write_wav(self.root / "short.wav", 0.4)
        # when
        code, report = self._verify([{"prompt_id": pid, "audio": "short.wav", "duration_sec": 5.0}])
        # then
        self.assertEqual(code, 1)
        self.assertEqual(self._issue_codes(report), {"duration_mismatch", "duration_out_of_range"})

    def test_verify_flags_sample_rate_below_training_rate(self) -> None:
        # given: 전화 음질(8kHz) 녹음
        pid = self._make_prompts(1)[0]["prompt_id"]
        write_wav(self.root / "phone.wav", 5.0, rate=8000)
        # when
        code, report = self._verify([{"prompt_id": pid, "audio": "phone.wav"}])
        # then
        self.assertEqual(code, 1)
        self.assertEqual(self._issue_codes(report), {"sample_rate_low"})

    def test_verify_flags_file_that_is_not_pcm_wav(self) -> None:
        # given: 확장자만 wav 이고 길이는 매니페스트에만 적힌 파일
        pid = self._make_prompts(1)[0]["prompt_id"]
        (self.root / "fake.wav").write_bytes(b"not a wav")
        # when
        code, report = self._verify([{"prompt_id": pid, "audio": "fake.wav", "duration_sec": 5.0}])
        # then
        self.assertEqual(code, 1)
        self.assertEqual(self._issue_codes(report), {"audio_unreadable"})

    def test_verify_ignores_rejected_takes(self) -> None:
        # given: 녹음기가 불량으로 표시한 take01 과 합격한 take02
        pid = self._make_prompts(1)[0]["prompt_id"]
        write_wav(self.root / "read_take01.wav", 0.4)
        write_wav(self.root / "read_take02.wav", 5.0)
        # when
        code, report = self._verify(
            [
                {"prompt_id": pid, "audio": "read_take01.wav", "status": "rejected", "accepted": False},
                {"prompt_id": pid, "audio": "read_take02.wav", "status": "accepted", "accepted": True},
            ]
        )
        # then
        self.assertEqual((code, report["issues"]), (0, []))
        self.assertEqual(report["summary"]["rejected_takes"], 1)

    def test_verify_accepts_reading_and_shadowing_of_one_prompt(self) -> None:
        # given: 같은 문장을 낭독과 섀도잉으로 각각 녹음했다.
        pid = self._make_prompts(1)[0]["prompt_id"]
        rows = []
        for purpose in ("read", "shadow"):
            write_wav(self.root / f"{purpose}_1.wav", 5.0)
            rows.append({"prompt_id": pid, "audio": f"{purpose}_1.wav"})
        # when
        code, report = self._verify(rows)
        # then
        self.assertEqual((code, report["issues"]), (0, []))

    def test_verify_marks_only_the_bad_recording_of_a_prompt(self) -> None:
        # given: 같은 문장의 낭독은 정상이고 섀도잉만 너무 짧다.
        pid = self._make_prompts(1)[0]["prompt_id"]
        write_wav(self.root / "read_1.wav", 5.0)
        write_wav(self.root / "shadow_1.wav", 0.4)
        # when
        _code, report = self._verify([{"prompt_id": pid, "audio": f"{x}_1.wav"} for x in ("read", "shadow")])
        # then
        self.assertEqual({i["audio"]: i["status"] for i in report["items"]}, {"read_1.wav": "PASS", "shadow_1.wav": "FAIL"})

    def test_verify_flags_same_file_mapped_twice(self) -> None:
        pid = self._make_prompts(1)[0]["prompt_id"]
        write_wav(self.root / "a.wav", 5.0)
        code, report = self._verify([{"prompt_id": pid, "audio": "a.wav"}, {"prompt_id": pid, "audio": "a.wav"}])
        self.assertEqual(code, 1)
        self.assertEqual(self._issue_codes(report), {"duplicate_recording"})


class BuildDatasetManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _touch(self, audio: str) -> None:
        path = self.root / audio.replace("\\", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    def _write_manifest(self, rows: list[dict], name: str = "recordings.jsonl", encoding: str = "utf-8") -> Path:
        for row in rows:
            self._touch(row["audio"])
        path = self.root / name
        path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding=encoding
        )
        return path

    def _rows(self, n: int = 8) -> list[dict]:
        licenses = ["Apache-2.0", "apache 2.0", "MIT", "CC BY 4.0", "CC0", "CC0-1.0", "MIT", "Apache-2.0"]
        texts = [
            "봄날의 바다를 바라보며 노래를 불렀습니다.",
            "받침이 있는 문장을 또박또박 읽습니다.",
            "친구와 함께 공원을 산책했습니다.",
            "꽃이 피는 아침에 창문을 열었습니다.",
            "오늘은 날씨가 정말 좋습니다.",
            "한국어 발음 연습을 꾸준히 합니다.",
            "언덕 위에서 바람을 맞았습니다.",
            "저녁 하늘에 별이 반짝입니다.",
        ]
        rows = []
        for i in range(n):
            rows.append(
                {
                    "prompt_id": f"pk_{i+1:03d}",
                    "audio": f"clips\\train\\u{i+1:03d}.wav",
                    "speaker": "speaker_a" if i % 2 == 0 else "speaker_b",
                    "text": texts[i],
                    "license": licenses[i % len(licenses)],
                    "duration_sec": 3.5,
                }
            )
        return rows

    def test_allowed_licenses_and_outputs(self) -> None:
        manifest = self._write_manifest(self._rows(8))
        gpt = self.root / "train.list"
        cosy = self.root / "manifest.jsonl"
        split_dir = self.root / "splits"
        report = self.root / "report.json"
        res = run_script(
            BUILD,
            "--input", manifest,
            "--gpt-sovits-list", gpt,
            "--cosyvoice-jsonl", cosy,
            "--split-dir", split_dir,
            "--report", report,
            "--val-ratio", "0.25",
            "--seed", "42",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("BUILD: OK", res.stdout)
        gpt_lines = gpt.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(gpt_lines), 8)
        for line in gpt_lines:
            parts = line.split("|")
            self.assertEqual(len(parts), 4)
            self.assertRegex(parts[0], r"/clips/train/u\d{3}\.wav$")
            self.assertNotIn("\\", parts[0])
            self.assertIn(parts[1], {"speaker_a", "speaker_b"})
            self.assertEqual(parts[2], "ko")
            self.assertTrue(parts[3])
        rows = read_jsonl(cosy)
        self.assertEqual(len(rows), 8)
        licenses = {r["license"] for r in rows}
        self.assertEqual(licenses, {"Apache-2.0", "MIT", "CC-BY-4.0", "CC0-1.0"})
        self.assertTrue(all(r["split"] in {"train", "val"} for r in rows))
        self.assertEqual(sum(1 for r in rows if r["split"] == "val"), 2)
        # 데이터 누수 0건: 같은 prompt_id/문장이 train/val 에 동시에 없다.
        train_texts = {r["text"] for r in rows if r["split"] == "train"}
        val_texts = {r["text"] for r in rows if r["split"] == "val"}
        self.assertFalse(train_texts & val_texts)
        self.assertEqual(build_leakage(rows), [])
        # split-dir 파일 확인
        tr = read_jsonl(split_dir / "cosyvoice_train.jsonl")
        va = read_jsonl(split_dir / "cosyvoice_val.jsonl")
        self.assertEqual(len(tr), 6)
        self.assertEqual(len(va), 2)
        self.assertEqual((split_dir / "gpt_sovits_train.list").read_text(encoding="utf-8").splitlines()
                         + (split_dir / "gpt_sovits_val.list").read_text(encoding="utf-8").splitlines(),
                         gpt_lines)
        rep = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(rep["status"], "OK")
        self.assertEqual(rep["leaks"], [])

    def test_deterministic_split_same_seed(self) -> None:
        manifest = self._write_manifest(self._rows(8))
        out_a = self.root / "a.jsonl"
        out_b = self.root / "b.jsonl"
        for out in (out_a, out_b):
            res = run_script(
                BUILD,
                "--input", manifest,
                "--cosyvoice-jsonl", out,
                "--val-ratio", "0.25",
                "--seed", "99",
                cwd=self.root,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(out_a.read_bytes(), out_b.read_bytes())

    def test_shared_text_keeps_split_together(self) -> None:
        rows = [
            {"prompt_id": "a1", "audio": "a1.wav", "speaker": "sa", "text": "같은 문장을 두 화자가 읽습니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "b1", "audio": "b1.wav", "speaker": "sb", "text": "같은 문장을 두 화자가 읽습니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "c1", "audio": "c1.wav", "speaker": "sa", "text": "다른 첫 번째 문장입니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "d1", "audio": "d1.wav", "speaker": "sb", "text": "다른 두 번째 문장입니다.", "license": "CC-BY-4.0"},
        ]
        manifest = self._write_manifest(rows)
        out = self.root / "out.jsonl"
        res = run_script(
            BUILD, "--input", manifest, "--cosyvoice-jsonl", out, "--val-ratio", "0.5", "--seed", "1", cwd=self.root
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        got = {r["prompt_id"]: r["split"] for r in read_jsonl(out)}
        self.assertEqual(got["a1"], got["b1"])

    def test_license_gate_rejects_nc_and_unknown(self) -> None:
        rows = [
            {"prompt_id": "ok1", "audio": "ok1.wav", "speaker": "s", "text": "정상 라이선스 문장입니다.", "license": "MIT"},
            {"prompt_id": "kss", "audio": "k.wav", "speaker": "s", "text": "비상업 데이터셋 문장입니다.", "license": "CC BY-NC-SA 4.0"},
            {"prompt_id": "seoul", "audio": "s.wav", "speaker": "s", "text": "서울 코퍼스 문장입니다.", "license": "CC-BY-NC-2.0"},
            {"prompt_id": "unk", "audio": "u.wav", "speaker": "s", "text": "미확인 라이선스 문장입니다.", "license": "custom-proprietary"},
            {"prompt_id": "none", "audio": "n.wav", "speaker": "s", "text": "라이선스가 없는 문장입니다."},
        ]
        manifest = self._write_manifest(rows)
        gpt = self.root / "train.list"
        cosy = self.root / "m.jsonl"
        report = self.root / "report.json"
        res = run_script(
            BUILD,
            "--input", manifest,
            "--gpt-sovits-list", gpt,
            "--cosyvoice-jsonl", cosy,
            "--report", report,
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("REJECTED", res.stderr)
        self.assertFalse(gpt.exists())
        self.assertFalse(cosy.exists())
        rep = json.loads(report.read_text(encoding="utf-8"))
        rejected = {r["prompt_id"]: r for r in rep["rejected"]}
        self.assertEqual(set(rejected), {"kss", "seoul", "unk", "none"})
        self.assertIn("NC/ND/SA", rejected["kss"]["reason"])
        self.assertIn("미확인", rejected["none"]["reason"])

    def test_empty_broken_and_duplicate_inputs(self) -> None:
        empty = self.root / "empty.jsonl"
        empty.write_text("", encoding="utf-8")
        out = self.root / "o.jsonl"
        res = run_script(BUILD, "--input", empty, "--cosyvoice-jsonl", out, cwd=self.root)
        self.assertEqual(res.returncode, 2)

        broken = self.root / "broken.jsonl"
        broken.write_text('{"prompt_id": "x", "audio": "x.wav"\n', encoding="utf-8")
        res = run_script(BUILD, "--input", broken, "--cosyvoice-jsonl", out, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        self.assertIn("깨진 JSON", res.stderr)

        dup = self._write_manifest(
            [
                {"prompt_id": "same", "audio": "a.wav", "speaker": "s", "text": "첫 번째 문장입니다.", "license": "MIT"},
                {"prompt_id": "same", "audio": "b.wav", "speaker": "s", "text": "두 번째 문장입니다.", "license": "MIT"},
            ]
        )
        res = run_script(BUILD, "--input", dup, "--cosyvoice-jsonl", out, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        self.assertIn("중복", res.stderr)

        pipe = self._write_manifest(
            [{"prompt_id": "p", "audio": "a.wav", "speaker": "s", "text": "파이프|가 들어간 문장", "license": "MIT"}]
        )
        res = run_script(BUILD, "--input", pipe, "--cosyvoice-jsonl", out, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        self.assertIn("|", res.stderr)

    def test_speaker_split_and_single_speaker_error(self) -> None:
        rows = self._rows(8)
        manifest = self._write_manifest(rows)
        out = self.root / "out.jsonl"
        res = run_script(
            BUILD,
            "--input", manifest,
            "--cosyvoice-jsonl", out,
            "--split-unit", "speaker",
            "--val-ratio", "0.5",
            "--seed", "3",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        got = read_jsonl(out)
        by_spk: dict[str, set[str]] = {}
        for r in got:
            by_spk.setdefault(r["speaker"], set()).add(r["split"])
        for splits in by_spk.values():
            self.assertEqual(len(splits), 1)
        self.assertEqual({next(iter(v)) for v in by_spk.values()}, {"train", "val"})

        single = self._write_manifest(
            [{"prompt_id": "one", "audio": "a.wav", "speaker": "only", "text": "화자가 하나뿐인 문장입니다.", "license": "MIT"}]
        )
        res = run_script(
            BUILD, "--input", single, "--cosyvoice-jsonl", out, "--split-unit", "speaker", "--overwrite", cwd=self.root
        )
        self.assertEqual(res.returncode, 2)

    def test_split_does_not_give_most_rows_to_validation(self) -> None:
        # 한 묶음이 목표보다 커도 전체보다 작기만 하면 val 로 들어가 train=2 val=18 이 되던 문제
        shared = "우리는 좁은 골목길을 따라 천천히 걸어 내려갔다"
        by_speaker = [row for i in range(9) for row in (
            {"prompt_id": f"a{i}", "speaker": f"s{i}", "text": shared},
            {"prompt_id": f"b{i}", "speaker": f"s{i}", "text": f"혼자 읽은 문장 {'가나다라마바사아자'[i]} 입니다"})]
        by_speaker += [{"prompt_id": f"c{i}", "speaker": "alone", "text": f"따로 읽은 문장 {'차카'[i]} 입니다"} for i in range(2)]
        by_text = [{"prompt_id": f"a{i}", "speaker": f"s{i}", "text": shared} for i in range(18)]
        by_text += [{"prompt_id": f"b{i}", "speaker": "s0", "text": f"따로 읽은 문장 {'차카'[i]} 입니다"} for i in range(2)]
        for unit, rows in (("speaker", by_speaker), ("utterance", by_text)):
            for seed in [*range(1, 31), 42]:
                with self.subTest(unit=unit, seed=seed):
                    out, _ = bdm.split_dataset(rows, 0.1, seed, unit)
                    self.assertEqual(sum(r["split"] == "val" for r in out), 2)

    def test_speaker_split_impossible_val_set_exits_2(self) -> None:
        rows = [
            {"prompt_id": "a1", "audio": "a1.wav", "speaker": "sa", "text": "두 화자가 함께 읽는 문장입니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "b1", "audio": "b1.wav", "speaker": "sb", "text": "두 화자가 함께 읽는 문장입니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "b2", "audio": "b2.wav", "speaker": "sb", "text": "B 화자가 따로 읽은 문장입니다.", "license": "CC-BY-4.0"},
        ]
        manifest = self._write_manifest(rows)
        gpt = self.root / "train.list"
        cosy = self.root / "m.jsonl"
        split_dir = self.root / "splits"
        report = self.root / "report.json"
        res = run_script(
            BUILD,
            "--input", manifest,
            "--gpt-sovits-list", gpt,
            "--cosyvoice-jsonl", cosy,
            "--split-dir", split_dir,
            "--report", report,
            "--split-unit", "speaker",
            "--val-ratio", "0.1",
            "--seed", "42",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertIn("검증 세트를 만들 수 없다", res.stderr)
        self.assertIn("--val-ratio 0", res.stderr)
        self.assertFalse(gpt.exists())
        self.assertFalse(cosy.exists())
        self.assertFalse(split_dir.exists())
        self.assertFalse(report.exists())

    def test_speaker_split_impossible_with_val_ratio_zero_succeeds(self) -> None:
        rows = [
            {"prompt_id": "a1", "audio": "a1.wav", "speaker": "sa", "text": "두 화자가 함께 읽는 문장입니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "b1", "audio": "b1.wav", "speaker": "sb", "text": "두 화자가 함께 읽는 문장입니다.", "license": "CC-BY-4.0"},
            {"prompt_id": "b2", "audio": "b2.wav", "speaker": "sb", "text": "B 화자가 따로 읽은 문장입니다.", "license": "CC-BY-4.0"},
        ]
        manifest = self._write_manifest(rows)
        cosy = self.root / "m.jsonl"
        res = run_script(
            BUILD,
            "--input", manifest,
            "--cosyvoice-jsonl", cosy,
            "--split-unit", "speaker",
            "--val-ratio", "0",
            "--seed", "42",
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("BUILD: OK", res.stdout)
        got = read_jsonl(cosy)
        self.assertEqual(len(got), 3)
        self.assertEqual({r["split"] for r in got}, {"train"})

    def test_bom_tsv_input_and_overwrite(self) -> None:
        for name in ("a", "b"):
            self._touch(f"clips/{name}.wav")
        tsv = self.root / "rec.tsv"
        tsv.write_text(
            "\ufeffprompt_id\taudio\tspeaker\ttext\tlicense\n"
            "t1\tclips\\a.wav\tspk\t봄날의 바다를 바라보며 노래를 불렀습니다.\tCC-BY-4.0\n"
            "t2\tclips\\b.wav\tspk\t꽃이 피는 아침에 창문을 열었습니다.\tMIT\n",
            encoding="utf-8",
        )
        out = self.root / "out.jsonl"
        res = run_script(BUILD, "--input", tsv, "--cosyvoice-jsonl", out, "--val-ratio", "0", cwd=self.root)
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = read_jsonl(out)
        self.assertEqual({r["audio"] for r in rows}, {"clips/a.wav", "clips/b.wav"})
        sentinel = "SENTINEL\n"
        out.write_text(sentinel, encoding="utf-8")
        res = run_script(BUILD, "--input", tsv, "--cosyvoice-jsonl", out, cwd=self.root)
        self.assertEqual(res.returncode, 2)
        self.assertEqual(out.read_text(encoding="utf-8"), sentinel)
        res = run_script(BUILD, "--input", tsv, "--cosyvoice-jsonl", out, "--overwrite", cwd=self.root)
        self.assertEqual(res.returncode, 0, res.stderr)

    def _row(self, audio: str, **extra: object) -> dict:
        return {"prompt_id": "p1", "audio": audio, "speaker": "me", "text": "첫 번째 문장입니다.", "license": "CC-BY-4.0", **extra}

    def _build(self, manifest: Path, cwd: Path | None = None) -> tuple[subprocess.CompletedProcess, list[str], list[dict]]:
        """학습 목록을 만들고 (실행 결과, GPT-SoVITS 목록 줄, JSONL 행)을 돌려준다."""
        gpt, cosy = self.root / "train.list", self.root / "out.jsonl"
        res = run_script(
            BUILD,
            "--input", manifest,
            "--gpt-sovits-list", gpt,
            "--cosyvoice-jsonl", cosy,
            "--report", self.root / "report.json",
            "--val-ratio", "0",
            cwd=cwd or self.root,
        )
        if res.returncode:
            return res, [], []
        return res, gpt.read_text(encoding="utf-8").splitlines(), read_jsonl(cosy)

    def test_rejected_takes_do_not_enter_training(self) -> None:
        # given: 녹음기가 불량으로 표시한 take01 과 합격한 take02
        manifest = self._write_manifest(
            [
                self._row("read_p1_take01.wav", status="rejected", accepted=False),
                self._row("read_p1_take02.wav", status="accepted", accepted=True),
            ]
        )
        # when
        res, _lines, rows = self._build(manifest)
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([r["audio"] for r in rows], ["read_p1_take02.wav"])
        report = json.loads((self.root / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["skipped_takes"], 1)

    def test_missing_audio_file_exits_2(self) -> None:
        # given: 매니페스트를 만든 뒤 녹음 파일이 사라졌다.
        manifest = self._write_manifest([self._row("gone.wav")])
        (self.root / "gone.wav").unlink()
        # when
        res, _lines, _rows = self._build(manifest)
        # then
        self.assertEqual(res.returncode, 2)
        self.assertIn("gone.wav", res.stderr)

    def test_gpt_sovits_list_points_to_real_files_from_any_folder(self) -> None:
        # given: 매니페스트에는 그 폴더 기준 상대 경로가 적혀 있다.
        manifest = self._write_manifest([self._row("clips/read_p1_take01.wav")])
        # when: GPT-SoVITS 처럼 전혀 다른 폴더에서 목록을 읽는다.
        with tempfile.TemporaryDirectory() as elsewhere:
            res, lines, _rows = self._build(manifest, cwd=Path(elsewhere))
        # then
        self.assertEqual(res.returncode, 0, res.stderr)
        audio = Path(lines[0].split("|")[0])
        self.assertTrue(audio.is_absolute() and audio.is_file(), audio)

    def test_one_sentence_read_by_two_speakers_and_shadowed(self) -> None:
        # given: 같은 문장을 두 화자가 읽고, 한 화자는 섀도잉도 했다.
        manifest = self._write_manifest(
            [
                self._row("me_read_p1.wav"),
                self._row("me_shadow_p1.wav"),
                self._row("friend_read_p1.wav", speaker="friend"),
            ]
        )
        # when
        res, _lines, rows = self._build(manifest)
        # then: 세 녹음이 모두 들어가고 서로 다른 utt 로 구분된다.
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual({r["utt"] for r in rows}, {"me_read_p1", "me_shadow_p1", "friend_read_p1"})

    def test_same_file_name_in_two_folders_exits_2(self) -> None:
        # given: 폴더만 다른 같은 이름. GPT-SoVITS 전처리는 파일 이름만 써서 서로 덮어쓴다.
        manifest = self._write_manifest(
            [self._row("me/read_p1_take01.wav"), self._row("friend/read_p1_take01.wav", speaker="friend")]
        )
        # when
        res, _lines, _rows = self._build(manifest)
        # then
        self.assertEqual(res.returncode, 2)
        self.assertIn("파일 이름이 겹친다", res.stderr)


class HelperFunctionTests(unittest.TestCase):
    def test_find_leakage_detects_both_kinds(self) -> None:
        rows = [
            {"prompt_id": "p1", "text": "같은 문장", "split": "train"},
            {"prompt_id": "p1", "text": "다른 문장", "split": "val"},
            {"prompt_id": "p2", "text": "같은 문장", "split": "val"},
        ]
        leaks = bdm.find_leakage(rows)
        codes = {l["code"] for l in leaks}
        self.assertEqual(codes, {"prompt_id_leak", "text_leak"})
        self.assertEqual(len(leaks), 2)

    def test_normalize_path_and_license(self) -> None:
        self.assertEqual(bdm.normalize_path("D:\\data\\clips\\a.wav"), "D:/data/clips/a.wav")
        self.assertEqual(bdm.normalize_path("clips/sub/../a.wav"), "clips/sub/../a.wav")
        for raw, want in (
            ("Apache-2.0", "Apache-2.0"),
            ("apache 2.0", "Apache-2.0"),
            ("MIT", "MIT"),
            ("CC BY 4.0", "CC-BY-4.0"),
            ("CC-BY-4.0", "CC-BY-4.0"),
            ("CC0", "CC0-1.0"),
            ("CC0-1.0", "CC0-1.0"),
        ):
            self.assertEqual(pp.normalize_license(raw), want, raw)
            self.assertEqual(bdm.normalize_license(raw), want, raw)
        for bad in ("CC BY-NC-SA 4.0", "CC-BY-NC-2.0", "UNKNOWN", ""):
            self.assertEqual(pp.normalize_license(bad), "", bad)
            self.assertEqual(bdm.normalize_license(bad), "", bad)

    def test_normalize_text_and_hangul_features(self) -> None:
        self.assertEqual(pp.normalize_text("  “안녕”   하세요 ,  세계!  "), '"안녕" 하세요, 세계!')
        feats, finals = pp.hangul_features("한국어")
        self.assertTrue(finals)
        self.assertIn("cho:18", feats)  # '한'의 초성 ㅎ
        self.assertIn("liaison", pp.hangul_features("음악")[0])  # 받침 ㅁ 뒤 초성 ㅇ → 연음
        self.assertNotIn("liaison", pp.hangul_features("하나가")[0])

    def test_stratified_sample_is_deterministic(self) -> None:
        items = [
            {"prompt_id": f"p{i}", "text": t, "char_len": pp.char_length(t), "source_id": "", "source": "s", "license": "CC-BY-4.0"}
            for i, t in enumerate(
                [
                    "받침이 많은 한국어 문장입니다.",
                    "빠르게 지나가는 기차를 보았습니다.",
                    "꽃이 피었습니다.",
                    "바다가 보이는 언덕 위에서 노래를 불렀습니다.",
                ]
            )
        ]
        a = pp.stratified_sample(items, 3, 12, 60, seed=11)
        b = pp.stratified_sample(items, 3, 12, 60, seed=11)
        self.assertEqual([x["prompt_id"] for x in a], [x["prompt_id"] for x in b])
        self.assertEqual(len(a), 3)


def build_leakage(rows: list[dict]) -> list[dict]:
    return bdm.find_leakage(rows)


if __name__ == "__main__":
    unittest.main(verbosity=2)
