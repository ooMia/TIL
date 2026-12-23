#!/usr/bin/env python3
"""tts-vc-recorder PoC 테스트 (Python 3 표준 라이브러리 + 선택적 Node.js).

검증 범위:
  - generate_bad_examples.py: 합성 비교 샘플 4종 WAV·합성 메타 생성
  - quality_gate_cli.py: 정상 통과 / 클리핑 / 저볼륨 / 잡음·SNR 부족 / 길이 이탈 / 과도한 앞뒤 침묵 검출,
    JSON·마크다운 리포트와 종료 코드
  - recorder/index.html: CORE_START..CORE_END 구획 존재·필수 함수 선언·외부 CDN 없음(정적 검사),
    Node.js 가 있으면 CORE 구문 검사(node --check)와 순수 함수 단위 검증
    (buildStandardFilename, parsePromptsText, analyzePcmSamples, encodeMono16Wav, evaluateRoomCheck)

실행:
  python3 -m unittest discover -s ai/playbooks/tts-vc-recorder/scripts -p 'test_*.py' -v
  python3 test_recorder.py -v
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import generate_bad_examples as gen  # noqa: E402
import quality_gate_cli as qg  # noqa: E402

INDEX_HTML = ROOT / "recorder" / "index.html"
NODE = shutil.which("node")


def extract_core(html: str) -> str:
    start_marker = "/* CORE_START */"
    end_marker = "/* CORE_END */"
    start = html.index(start_marker) + len(start_marker)
    end = html.index(end_marker)
    return html[start:end]


NODE_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const corePath = process.argv[2];
const wavOut = process.argv[3];
const code = fs.readFileSync(corePath, 'utf8');
const ctx = { console };
vm.createContext(ctx);
vm.runInContext(
  code +
    "\n;globalThis.__core = { buildStandardFilename, nextTakeNumber, parsePromptsText, analyzePcmSamples, encodeMono16Wav, buildManifestRow, measureLevel, evaluateRoomCheck };",
  ctx
);
const c = ctx.__core;
function assert(cond, msg) {
  if (!cond) {
    console.error('FAIL: ' + msg);
    process.exit(1);
  }
}

// 1) buildStandardFilename
assert(c.buildStandardFilename('read', 'p0001', 1) === 'read_p0001_take01.wav', 'read take01');
assert(c.buildStandardFilename('shadow', 'p0001', 12) === 'shadow_p0001_take12.wav', 'shadow take12');
assert(c.buildStandardFilename('read', 'p 001/x', 2) === 'read_p_001_x_take02.wav', 'sanitize prompt id');
assert(c.buildStandardFilename('shadow', '..한글 id!!', 3) === 'shadow_id_take03.wav', 'strip punctuation/korean');
let threw = false;
try { c.buildStandardFilename('read', 'p0001', 0); } catch (e) { threw = true; }
assert(threw, 'take 0 must throw');
threw = false;
try { c.buildStandardFilename('other', 'p0001', 1); } catch (e) { threw = true; }
assert(threw, 'invalid purpose must throw');
// '가1'과 '나1'은 둘 다 read_1_takeNN.wav 가 된다. 번호가 겹치면 뒤에 녹음한 것이 저장되지 않는다.
const taken = [{ purpose: 'read', prompt_id: '가1', take: 1 }, { purpose: 'shadow', prompt_id: '나1', take: 4 }];
assert(c.nextTakeNumber(taken, 'read', '나1') === 2, 'next take must not reuse a file name');
assert(c.nextTakeNumber(taken, 'read', '가2') === 1, 'other file name starts at take01');

// 2) parsePromptsText — JSONL (PR #77 prompts.jsonl 형식) / TSV (헤더 있음·없음)
const jsonl = [
  '{"prompt_id":"p0001","text":"안녕하세요.","license":"CC-BY-4.0"}',
  '{"id":"p0002","text":"두 번째 문장입니다."}',
  '',
  '{broken json}'
].join('\n');
const r1 = c.parsePromptsText(jsonl, 'prompts.jsonl');
assert(r1.format === 'jsonl', 'jsonl format');
assert(r1.prompts.length === 2, 'jsonl prompt count ' + r1.prompts.length);
assert(r1.prompts[0].prompt_id === 'p0001' && r1.prompts[0].license === 'CC-BY-4.0', 'jsonl first prompt');
assert(r1.prompts[1].prompt_id === 'p0002' && r1.prompts[1].text === '두 번째 문장입니다.', 'jsonl second prompt');
assert(r1.errors.length === 1 && r1.errors[0].line === 4, 'jsonl parse error line');

const tsv = 'prompt_id\tchar_len\tstratum\ttext\np0001\t6\tA\t안녕하세요.\np0002\t8\tB\t두 번째 문장.\n';
const r2 = c.parsePromptsText(tsv, 'prompts.tsv');
assert(r2.format === 'tsv', 'tsv format');
assert(r2.prompts.length === 2, 'tsv prompt count');
assert(r2.prompts[0].prompt_id === 'p0001' && r2.prompts[0].text === '안녕하세요.', 'tsv header + text column');

const tsvNoHeader = 'p0001\t안녕하세요.\np0002\t반갑습니다.\n';
const r3 = c.parsePromptsText(tsvNoHeader, 'prompts.tsv');
assert(r3.prompts.length === 2 && r3.prompts[1].prompt_id === 'p0002' && r3.prompts[1].text === '반갑습니다.', 'tsv no header');

// 3) analyzePcmSamples — 합성 신호 시나리오
function genSignal(seconds, sr, amp, noiseDb, seed, clip) {
  const n = Math.round(seconds * sr);
  const out = new Float32Array(n);
  let st = seed >>> 0;
  function rand() {
    st = (Math.imul(st, 1664525) + 1013904223) >>> 0;
    return st / 4294967296;
  }
  const noiseAmp = Math.pow(10, noiseDb / 20);
  for (let i = 0; i < n; i++) {
    const t = i / sr;
    let v = 0;
    if (t >= 0.3 && t < seconds - 0.3) {
      const pos = (t - 0.3) % 0.6;
      if (pos < 0.45) v = amp * Math.sin(2 * Math.PI * 180 * t);
    }
    v += (rand() + rand() + rand() + rand() - 2) * noiseAmp * 1.7;
    if (clip) v = Math.max(-1, Math.min(1, v));
    out[i] = v;
  }
  return out;
}
const SR = 48000;
const ok = genSignal(4, SR, 0.18, -68, 1, false);
const okRep = c.analyzePcmSamples(ok, SR, {});
assert(okRep.status === 'pass', 'ok status=' + okRep.status + ' reasons=' + JSON.stringify(okRep.reasons));
assert(okRep.verdict === '통과', 'ok verdict');
assert(okRep.clipping.count === 0 && okRep.snr.status === 'pass' && okRep.snr.noise_floor_source === 'file_estimate', 'ok details');
assert(okRep.checks.length === 5, '5 checks');

const clipped = genSignal(4, SR, 1.4, -68, 2, true);
const clipRep = c.analyzePcmSamples(clipped, SR, {});
assert(clipRep.status === 'fail' && clipRep.clipping.status === 'fail' && clipRep.clipping.count > 0, 'clipping detected');

const quiet = genSignal(4, SR, 0.006, -100, 3, false);
const quietRep = c.analyzePcmSamples(quiet, SR, {});
assert(quietRep.status === 'fail' && quietRep.volume.status === 'fail', 'quiet detected ' + JSON.stringify(quietRep.volume));

const noisy = genSignal(4, SR, 0.18, -15, 4, false);
const noisyRep = c.analyzePcmSamples(noisy, SR, {});
assert(noisyRep.status === 'fail' && noisyRep.snr.status === 'fail', 'noisy snr detected ' + JSON.stringify(noisyRep.snr));
assert(noisyRep.volume.status === 'pass' && noisyRep.clipping.status === 'pass', 'noisy other checks pass');

const short = genSignal(1.5, SR, 0.18, -68, 5, false);
const shortRep = c.analyzePcmSamples(short, SR, {});
assert(shortRep.status === 'fail' && shortRep.duration.status === 'fail', 'short duration detected');

const base = genSignal(4, SR, 0.18, -68, 6, false);
const padded = new Float32Array(base.length + 2 * SR);
padded.set(base, 2 * SR);
const paddedRep = c.analyzePcmSamples(padded, SR, {});
assert(paddedRep.status === 'fail' && paddedRep.padding.status === 'fail', 'padding detected ' + JSON.stringify(paddedRep.padding));

// 방 체크 noiseFloorDbfs 옵션이 SNR 판정에 반영되는지
const roomFloorRep = c.analyzePcmSamples(ok, SR, { noiseFloorDbfs: -5 });
assert(roomFloorRep.snr.status === 'fail' && roomFloorRep.snr.noise_floor_source === 'room_check', 'room noise floor option');

// 4) measureLevel / evaluateRoomCheck
const lvl = c.measureLevel(ok, SR);
assert(Math.abs(lvl.duration_sec - 4) < 0.01 && lvl.rms_dbfs < 0 && lvl.rms_dbfs > -40, 'measureLevel');
const goodRoom = c.evaluateRoomCheck({ noiseFloorDbfs: -62, speechRmsDbfs: -20, speechPeakDbfs: -6 });
assert(goodRoom.verdict === 'good' && goodRoom.label === '좋음' && goodRoom.hints.length === 1, 'room good');
const warnRoom = c.evaluateRoomCheck({ noiseFloorDbfs: -50, speechRmsDbfs: -22, speechPeakDbfs: -4 });
assert(warnRoom.verdict === 'warn' && warnRoom.label === '주의', 'room warn');
const badRoom = c.evaluateRoomCheck({ noiseFloorDbfs: -38, speechRmsDbfs: -24, speechPeakDbfs: -2 });
assert(badRoom.verdict === 'bad' && badRoom.label === '재조정 필요' && badRoom.hints.length >= 2, 'room bad hints');

// 5) buildManifestRow (PR #77 호환 필드)
const row = c.buildManifestRow({
  createdAt: '2026-12-22T00:00:00.000Z', promptId: 'p0001', purpose: 'read', take: 1,
  filename: 'read_p0001_take01.wav', text: '안녕하세요.', speaker: 'speaker1', language: 'ko',
  license: 'CC-BY-4.0', durationSec: 4.1, sampleRate: 48000, channels: 1, accepted: true, qualityGate: okRep
});
assert(row.audio === 'read_p0001_take01.wav' && row.status === 'accepted' && row.accepted === true, 'manifest row fields');
assert(row.quality_gate.status === 'pass' && typeof row.duration_sec === 'number', 'manifest row quality_gate');
// 대본에 적힌 라이선스가 선택 상자의 값보다 먼저다.
assert(c.buildManifestRow({ promptLicense: 'CC0-1.0', license: 'CC-BY-4.0' }).license === 'CC0-1.0', 'prompt license wins');
assert(c.buildManifestRow({ promptLicense: '', license: 'MIT' }).license === 'MIT', 'chosen license fills the blank');

// 6) encodeMono16Wav — Python 에서 wave 모듈로도 열어 검증할 파일을 쓴다.
const wav = c.encodeMono16Wav(Float32Array.from([0, 0.5, -0.5, 1, -1]), 48000);
fs.writeFileSync(wavOut, Buffer.from(wav));
console.log('JS_CORE_OK');
"""


class ExampleGenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="tts-vc-recorder-")
        cls.tmp = Path(cls._tmp.name)
        cls.out = cls.tmp / "examples"
        proc = subprocess.run(
            [sys.executable, str(HERE / "generate_bad_examples.py"), "--out-dir", str(cls.out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert proc.returncode == 0, f"generate_bad_examples.py 실패: {proc.stderr}"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_four_wav_files_and_synthetic_meta(self):
        for name in ("ok_reference.wav", "bad_clipping.wav", "bad_too_quiet.wav", "bad_noisy.wav"):
            path = self.out / name
            self.assertTrue(path.is_file(), f"누락: {name}")
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 1)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), 48000)
                self.assertAlmostEqual(wav.getnframes() / wav.getframerate(), 5.0, delta=0.1)
        meta = json.loads((self.out / "bad_examples_meta.json").read_text(encoding="utf-8"))
        self.assertTrue(meta["synthetic"])
        self.assertIn("합성", meta["notice"])
        self.assertIn("사람 목소리가 아닌", meta["notice"])
        self.assertEqual(len(meta["files"]), 4)
        self.assertTrue(all(f["synthetic"] and f["not_for_training"] for f in meta["files"]))
        self.assertEqual(
            [f["filename"] for f in meta["files"]],
            ["ok_reference.wav", "bad_clipping.wav", "bad_too_quiet.wav", "bad_noisy.wav"],
        )

    def test_existing_files_not_overwritten_without_flag(self):
        with self.assertRaises(FileExistsError):
            gen.make_examples(self.out, overwrite=False)

    def test_synthetic_notice_constant(self):
        self.assertIn("실제 사람 목소리가 아닌", gen.SYNTHETIC_NOTICE)
        self.assertIn("학습 데이터", gen.SYNTHETIC_NOTICE)


class QualityGatePythonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="tts-vc-gate-")
        cls.tmp = Path(cls._tmp.name)
        cls.out = cls.tmp / "examples"
        gen.make_examples(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def analyze(self, name, **kwargs):
        return qg.analyze_wav(self.out / name, **kwargs)

    def test_ok_reference_passes(self):
        rep = self.analyze("ok_reference.wav")
        self.assertEqual(rep["status"], "pass", rep["reasons"])
        self.assertEqual(rep["verdict"], "통과")
        self.assertEqual(len(rep["checks"]), 5)
        self.assertEqual(rep["clipping"]["count"], 0)
        self.assertEqual(rep["snr"]["status"], "pass")
        self.assertAlmostEqual(rep["duration_sec"], 5.0, delta=0.01)

    def test_bad_clipping_detected(self):
        rep = self.analyze("bad_clipping.wav")
        self.assertEqual(rep["status"], "fail")
        self.assertEqual(rep["clipping"]["status"], "fail")
        self.assertGreater(rep["clipping"]["count"], 0)
        self.assertGreater(rep["clipping"]["ratio"], 0.0)
        self.assertIn("클리핑", [r["label"] for r in rep["reasons"]])

    def test_clipping_in_one_stereo_channel_detected(self):
        # 왼쪽은 클리핑됐고 오른쪽은 무음이다. 두 채널을 평균하면 최댓값이 절반이 되어 가려진다.
        with wave.open(str(self.out / "bad_clipping.wav"), "rb") as mono:
            rate, left = mono.getframerate(), mono.readframes(mono.getnframes())
        path = self.tmp / "bad_stereo.wav"
        with wave.open(str(path), "wb") as stereo:
            stereo.setnchannels(2)
            stereo.setsampwidth(2)
            stereo.setframerate(rate)
            stereo.writeframes(b"".join(left[i : i + 2] + b"\x00\x00" for i in range(0, len(left), 2)))
        rep = qg.analyze_wav(path)
        self.assertEqual(rep["clipping"]["status"], "fail")
        self.assertEqual(rep["clipping"]["count"], self.analyze("bad_clipping.wav")["clipping"]["count"])

    def test_bad_too_quiet_detected(self):
        rep = self.analyze("bad_too_quiet.wav")
        self.assertEqual(rep["status"], "fail")
        self.assertEqual(rep["volume"]["status"], "fail")
        self.assertLess(rep["rms_dbfs"], qg.RMS_FAIL_DBFS)
        self.assertNotEqual(rep["clipping"]["status"], "fail")

    def test_bad_noisy_snr_detected(self):
        rep = self.analyze("bad_noisy.wav")
        self.assertEqual(rep["status"], "fail")
        self.assertEqual(rep["snr"]["status"], "fail")
        self.assertLess(rep["snr"]["snr_db"], qg.SNR_FAIL_DB)
        self.assertEqual(rep["volume"]["status"], "pass")
        self.assertEqual(rep["clipping"]["status"], "pass")
        self.assertEqual(rep["duration"]["status"], "pass")

    def test_duration_short_and_long_detected(self):
        short_path = self.tmp / "bad_short.wav"
        gen.write_mono16_wav(short_path, gen.synth_voice(duration=1.5))
        rep_short = qg.analyze_wav(short_path)
        self.assertEqual(rep_short["status"], "fail")
        self.assertEqual(rep_short["duration"]["status"], "fail")

        long_path = self.tmp / "bad_long.wav"
        gen.write_mono16_wav(long_path, gen.synth_voice(duration=11.0))
        rep_long = qg.analyze_wav(long_path)
        self.assertEqual(rep_long["status"], "fail")
        self.assertEqual(rep_long["duration"]["status"], "fail")

    def test_excessive_padding_detected(self):
        base, rate = gen.build_example_samples("ok_reference")
        padded = [0.0] * int(2.0 * rate) + base
        path = self.tmp / "bad_padding.wav"
        gen.write_mono16_wav(path, padded, rate)
        rep = qg.analyze_wav(path)
        self.assertEqual(rep["status"], "fail")
        self.assertEqual(rep["padding"]["status"], "fail")
        self.assertGreater(rep["padding"]["leading_ms"], qg.PAD_FAIL_MS)
        self.assertEqual(rep["volume"]["status"], "pass")

    def test_noise_floor_option_used(self):
        ok_path = self.out / "ok_reference.wav"
        rep = qg.analyze_wav(ok_path, noise_floor_dbfs=-5.0)
        self.assertEqual(rep["snr"]["noise_floor_source"], "room_check")
        self.assertEqual(rep["snr"]["status"], "fail")

    def test_cli_json_markdown_and_exit_codes(self):
        ok_path = self.out / "ok_reference.wav"
        p_ok = subprocess.run(
            [sys.executable, str(HERE / "quality_gate_cli.py"), str(ok_path), "--format", "json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
        data = json.loads(p_ok.stdout)
        self.assertEqual(data["summary"], {"total": 1, "pass": 1, "warn": 0, "fail": 0})
        self.assertEqual(data["items"][0]["filename"], "ok_reference.wav")

        p_dir = subprocess.run(
            [sys.executable, str(HERE / "quality_gate_cli.py"), str(self.out), "--format", "md"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        # examples 폴더에는 meta JSON 도 있지만 *.wav 4개만 검사한다 → 1 pass, 3 fail
        self.assertEqual(p_dir.returncode, 1, p_dir.stderr)
        self.assertIn("통과", p_dir.stdout)
        self.assertIn("불량 - 재녹음 권장", p_dir.stdout)
        self.assertIn("ok_reference.wav", p_dir.stdout)
        self.assertIn("bad_noisy.wav", p_dir.stdout)

        report_json = self.tmp / "reports" / "gate.json"
        report_md = self.tmp / "reports" / "gate.md"
        p_files = subprocess.run(
            [
                sys.executable,
                str(HERE / "quality_gate_cli.py"),
                str(self.out),
                "--json-out",
                str(report_json),
                "--md-out",
                str(report_md),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(p_files.returncode, 1, p_files.stderr)
        saved = json.loads(report_json.read_text(encoding="utf-8"))
        self.assertEqual(saved["summary"]["total"], 4)
        self.assertEqual(saved["summary"]["fail"], 3)
        self.assertIn("|", report_md.read_text(encoding="utf-8"))

    def test_cli_missing_path_exit_2(self):
        proc = subprocess.run(
            [sys.executable, str(HERE / "quality_gate_cli.py"), str(self.tmp / "no_such_file.wav")],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 2)


class RecorderHtmlStaticTests(unittest.TestCase):
    def setUp(self):
        self.html = INDEX_HTML.read_text(encoding="utf-8")

    def test_single_file_and_no_external_assets(self):
        self.assertTrue(INDEX_HTML.is_file())
        self.assertRegex(self.html, r'<meta\s+name="viewport"')
        self.assertNotRegex(self.html, r'(?:src|href)\s*=\s*["\']https?://')
        self.assertNotIn("@import", self.html)
        self.assertNotRegex(self.html, r"new\s+MediaRecorder")
        self.assertNotIn("<script src", self.html)
        self.assertIn("AudioWorkletNode", self.html)
        self.assertIn("createScriptProcessor", self.html)
        self.assertIn("합성 참고 신호", self.html)

    def test_core_markers_and_required_functions(self):
        self.assertEqual(self.html.count("/* CORE_START */"), 1)
        self.assertEqual(self.html.count("/* CORE_END */"), 1)
        core = extract_core(self.html)
        for fn in (
            "function buildStandardFilename(",
            "function nextTakeNumber(",
            "function parsePromptsText(",
            "function analyzePcmSamples(",
            "function encodeMono16Wav(",
            "function buildManifestRow(",
            "function evaluateRoomCheck(",
            "function measureLevel(",
        ):
            self.assertIn(fn, core, f"CORE에 {fn} 없음")
        # CORE 구획에는 DOM 의존 코드가 없어야 한다.
        self.assertNotIn("document.", core)
        self.assertNotIn("window.", core)

    def test_ui_has_four_feature_sections(self):
        for phrase in (
            "녹음 전 방 체크",
            "대본 관리 &amp; 자동 파일명",
            "최악 불량 게이트",
            "나쁜 사례 비교 청취 패널",
            "방 체크를 건너뛰면",
            "recordings.jsonl 다운로드",
        ):
            self.assertIn(phrase, self.html)


@unittest.skipUnless(NODE, "Node.js 가 없어 CORE JS 실행 검증을 건너뜁니다")
class RecorderCoreNodeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="tts-vc-core-")
        self.tmp = Path(self._tmp.name)
        self.html = INDEX_HTML.read_text(encoding="utf-8")
        self.core_path = self.tmp / "core.js"
        self.core_path.write_text(extract_core(self.html), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_core_syntax_node_check(self):
        proc = subprocess.run([NODE, "--check", str(self.core_path)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_core_unit_functions_and_wav_interop(self):
        harness = self.tmp / "harness.js"
        harness.write_text(NODE_HARNESS, encoding="utf-8")
        wav_out = self.tmp / "encoded.wav"
        proc = subprocess.run(
            [NODE, str(harness), str(self.core_path), str(wav_out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn("JS_CORE_OK", proc.stdout)
        # JS 인코더가 만든 WAV 를 Python 표준 wave 모듈로 열어 헤더·샘플 검증
        with wave.open(str(wav_out), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 48000)
            self.assertEqual(wav.getnframes(), 5)
            frames = wav.readframes(5)
        values = [int.from_bytes(frames[i : i + 2], "little", signed=True) for i in range(0, 10, 2)]
        self.assertEqual(values[0], 0)
        self.assertEqual(values[1], 16384)
        self.assertEqual(values[2], -16384)
        self.assertEqual(values[3], 32767)
        self.assertEqual(values[4], -32768)


if __name__ == "__main__":
    unittest.main(verbosity=2)
