#!/usr/bin/env python3
"""tts-vc-recorder PoC 테스트 (Python 3 표준 라이브러리 + 선택적 Node.js).

검증 범위:
  - generate_bad_examples.py: 합성 비교 샘플 4종 WAV·합성 메타 생성
  - quality_gate_cli.py: 정상 통과 / 클리핑 / 저볼륨 / 잡음·SNR 부족 / 길이 이탈 / 과도한 앞뒤 침묵 검출,
    JSON·마크다운 리포트와 종료 코드
  - recorder/index.html: CORE_START..CORE_END 구획 존재·필수 함수 선언·외부 CDN 없음(정적 검사),
    Node.js 가 있으면 CORE 구문 검사(node --check)와 순수 함수 단위 검증
    (buildStandardFilename, parsePromptsText, analyzePcmSamples, encodeMono16Wav, evaluateRoomCheck)

실행 (ai/playbooks/tts-vc-recorder 에서):
  python3 -m unittest discover -s scripts -p 'test_*.py' -v
  python3 scripts/test_recorder.py -v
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
const rowOut = process.argv[4];
const code = fs.readFileSync(corePath, 'utf8');
const ctx = { console };
vm.createContext(ctx);
vm.runInContext(
  code +
    "\n;globalThis.__core = { buildStandardFilename, nextTakeNumber, parsePromptsText, analyzePcmSamples, encodeMono16Wav, buildManifestRow, measureLevel, evaluateRoomCheck, evaluateMicSettings, normalizeBaseline, spectralBands };",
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

// 2) parsePromptsText — JSONL (pipeline prompts.jsonl 형식) / TSV (헤더 있음·없음)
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

// 3) analyzePcmSamples — 합성 신호 시나리오 (넓은 대역 목소리 모사: 132Hz + 40배음 1/h^1.2)
const GEN_TABLE_SIZE = 2048;
const GEN_TABLE = (function () {
  const t = new Float64Array(GEN_TABLE_SIZE + 1);
  for (let i = 0; i < GEN_TABLE_SIZE; i++) {
    const ph = 2 * Math.PI * i / GEN_TABLE_SIZE;
    let v = 0;
    for (let h = 1; h <= 40; h++) v += Math.pow(h, -1.2) * Math.sin(h * ph);
    t[i] = v;
  }
  t[GEN_TABLE_SIZE] = t[0];
  return t;
})();
function genSignal(seconds, sr, amp, noiseDb, seed, clip) {
  const n = Math.round(seconds * sr);
  const out = new Float32Array(n);
  let st = seed >>> 0;
  function rand() {
    st = (Math.imul(st, 1664525) + 1013904223) >>> 0;
    return st / 4294967296;
  }
  const noiseAmp = Math.pow(10, noiseDb / 20);
  const lead = 0.3, tail = 0.3, syll = 0.45, gap = 0.10, cycle = syll + gap;
  let phase = 0;
  for (let i = 0; i < n; i++) {
    const t = i / sr;
    let v = 0;
    if (t >= lead && t < seconds - tail) {
      const local = t - lead;
      const pos = local % cycle;
      if (pos < syll) {
        const sylIdx = Math.floor(local / cycle);
        const u = pos / syll;
        const env = Math.pow(Math.sin(Math.PI * u), 0.6);
        const f0 = 132 + 10 * Math.sin(2 * Math.PI * 0.8 * t + sylIdx) + 3 * Math.sin(2 * Math.PI * 5 * t);
        phase += 2 * Math.PI * f0 / sr;
        let turns = (phase / (2 * Math.PI)) % 1;
        if (turns < 0) turns += 1;
        const sc = turns * GEN_TABLE_SIZE;
        const idx = Math.floor(sc);
        const frac = sc - idx;
        v = (GEN_TABLE[idx] + (GEN_TABLE[idx + 1] - GEN_TABLE[idx]) * frac) * env;
      }
    }
    out[i] = v;
  }
  let ss = 0, cnt = 0;
  for (let i = 0; i < n; i++) if (out[i] !== 0) { ss += out[i] * out[i]; cnt++; }
  const targetRms = amp / Math.SQRT2; // 예전 사인파처럼 진폭 amp 의 RMS
  const scale = cnt && ss > 0 ? targetRms / Math.sqrt(ss / cnt) : 1;
  for (let i = 0; i < n; i++) {
    let v = out[i] * scale;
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
assert(okRep.checks.length === 11, '11 checks');
assert(JSON.stringify(okRep.checks.map(function (x) { return x.id; })) === JSON.stringify(['clipping', 'volume', 'duration', 'padding', 'snr', 'peak', 'clarity', 'active_rms', 'bandwidth', 'dc_offset', 'internal_silence']), 'check ids/order');
assert(okRep.peak.status === 'pass' && okRep.bandwidth.status === 'pass' && okRep.dc_offset.status === 'pass' && okRep.internal_silence.status === 'pass', 'new absolute checks pass');
assert(okRep.clarity.status === 'pass' && okRep.clarity_db != null && okRep.bandwidth.high_ratio_db > -35, 'clarity/bandwidth measured ' + okRep.clarity_db + ' ' + okRep.bandwidth.high_ratio_db);
assert(okRep.active_rms.status === 'pass' && okRep.clarity.baseline_db === null, 'no baseline only informs');

// 본인 기준: 10개 이상이면 불량, 10개 미만이면 경고로만
const baseReady = { samples: 10, clarity_db: 0, active_rms_dbfs: okRep.active_rms_dbfs };
const okBaseReady = c.analyzePcmSamples(ok, SR, { baseline: baseReady });
assert(okBaseReady.clarity.status === 'fail', 'clarity fail with ready baseline ' + okBaseReady.clarity.status);
const baseFew = { samples: 5, clarity_db: 0, active_rms_dbfs: okRep.active_rms_dbfs };
const okBaseFew = c.analyzePcmSamples(ok, SR, { baseline: baseFew });
assert(okBaseFew.clarity.status === 'warn' && okBaseFew.status === 'warn', 'clarity warn-only under 10 samples ' + okBaseFew.clarity.status);
const baseLoud = { samples: 10, clarity_db: okRep.clarity_db, active_rms_dbfs: okRep.active_rms_dbfs - 5 };
assert(c.analyzePcmSamples(ok, SR, { baseline: baseLoud }).active_rms.status === 'warn', 'active rms warn at +5 dB');
const baseLouder = { samples: 10, clarity_db: okRep.clarity_db, active_rms_dbfs: okRep.active_rms_dbfs - 7 };
assert(c.analyzePcmSamples(ok, SR, { baseline: baseLouder }).active_rms.status === 'fail', 'active rms fail at +7 dB');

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
assert(warnRoom.hints.some(function (h) { return h.indexOf('-12 ~ -6 dBFS') >= 0; }), 'room target peak guidance');
const badRoom = c.evaluateRoomCheck({ noiseFloorDbfs: -38, speechRmsDbfs: -24, speechPeakDbfs: -2 });
assert(badRoom.verdict === 'bad' && badRoom.label === '재조정 필요' && badRoom.hints.length >= 2, 'room bad hints');

// 4-b) evaluateMicSettings: 하나라도 ON 이면 경고
const micOn = c.evaluateMicSettings({ deviceLabel: 'USB Mic', sampleRate: 48000, echoCancellation: true, noiseSuppression: false, autoGainControl: false });
assert(micOn.any_on === true && micOn.warning.indexOf('에코 제거') >= 0 && micOn.on.length === 1, 'mic on warns');
assert(micOn.items[0].value === 'USB Mic' && micOn.sample_rate === 48000, 'mic device and sample rate');
const micOff = c.evaluateMicSettings({ deviceLabel: 'USB Mic', sampleRate: 44100, echoCancellation: false, noiseSuppression: false, autoGainControl: false });
assert(micOff.any_on === false && micOff.warning === '', 'mic off no warning');
const micUnknown = c.evaluateMicSettings({});
assert(micUnknown.any_on === false && micUnknown.items[0].value === '알 수 없음' && micUnknown.sample_rate === null, 'mic unknown handled');

// 5) buildManifestRow (pipeline 호환 필드)
const row = c.buildManifestRow({
  createdAt: '2026-12-22T00:00:00.000Z', promptId: 'p0001', purpose: 'read', take: 1,
  filename: 'read_p0001_take01.wav', text: '안녕하세요.', speaker: 'speaker1', language: 'ko',
  license: 'CC-BY-4.0', durationSec: 4.1, sampleRate: 48000, channels: 1, accepted: true, qualityGate: okRep
});
assert(row.audio === 'read_p0001_take01.wav' && row.status === 'accepted' && row.accepted === true, 'manifest row fields');
assert(row.quality_gate.status === 'pass' && typeof row.duration_sec === 'number', 'manifest row quality_gate');
assert(row.quality_gate.checks.length === 11 && Array.isArray(row.quality_gate.reasons), 'manifest row quality gate report');
if (rowOut) fs.writeFileSync(rowOut, JSON.stringify(row));
// 대본에 적힌 라이선스가 선택 상자의 값보다 먼저다.
assert(c.buildManifestRow({ promptLicense: 'CC0-1.0', license: 'CC-BY-4.0' }).license === 'CC0-1.0', 'prompt license wins');
assert(c.buildManifestRow({ promptLicense: '', license: 'MIT' }).license === 'MIT', 'chosen license fills the blank');

// 6) encodeMono16Wav — Python 에서 wave 모듈로도 열어 검증할 파일을 쓴다.
const wav = c.encodeMono16Wav(Float32Array.from([0, 0.5, -0.5, 1, -1]), 48000);
fs.writeFileSync(wavOut, Buffer.from(wav));
console.log('JS_CORE_OK');
"""


NODE_PARITY_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const corePath = process.argv[2];
const jobsPath = process.argv[3];
const code = fs.readFileSync(corePath, 'utf8');
const ctx = { console };
vm.createContext(ctx);
vm.runInContext(code + "\n;globalThis.__core = { analyzePcmSamples };", ctx);
const analyze = ctx.__core.analyzePcmSamples;

function readWav16(path) {
  const buf = fs.readFileSync(path);
  if (buf.toString('ascii', 0, 4) !== 'RIFF' || buf.toString('ascii', 8, 12) !== 'WAVE') {
    throw new Error('not a RIFF/WAVE: ' + path);
  }
  let pos = 12, fmt = null, data = null;
  while (pos + 8 <= buf.length) {
    const id = buf.toString('ascii', pos, pos + 4);
    const size = buf.readUInt32LE(pos + 4);
    const body = pos + 8;
    if (id === 'fmt ') fmt = { channels: buf.readUInt16LE(body + 2), rate: buf.readUInt32LE(body + 4), bits: buf.readUInt16LE(body + 14) };
    if (id === 'data') { data = buf.subarray(body, body + size); break; }
    pos = body + size + (size % 2);
  }
  if (!fmt || !data) throw new Error('missing fmt/data: ' + path);
  if (fmt.bits !== 16 || fmt.channels !== 1) throw new Error('only mono 16-bit is supported: ' + path);
  const count = Math.floor(data.length / 2);
  const samples = new Float32Array(count);
  for (let i = 0; i < count; i++) samples[i] = data.readInt16LE(i * 2) / 32768;
  return { samples: samples, rate: fmt.rate };
}

const jobs = JSON.parse(fs.readFileSync(jobsPath, 'utf8'));
const results = jobs.map(function (job) {
  const wav = readWav16(job.wav);
  const report = analyze(wav.samples, wav.rate, job.baseline ? { baseline: job.baseline } : {});
  return {
    name: job.name,
    status: report.status,
    verdict: report.verdict,
    checks: report.checks.map(function (c) { return { id: c.id, status: c.status }; }),
    clarity_db: report.clarity_db,
    active_rms_dbfs: report.active_rms_dbfs,
    high_ratio_db: report.high_ratio_db,
    peak_dbfs: report.peak_dbfs,
    rms_dbfs: report.rms_dbfs,
    duration_sec: report.duration_sec,
    dc_offset: report.dc_offset.dc_offset,
    longest_gap_ms: report.internal_silence.longest_gap_ms,
    snr_db: report.snr.snr_db,
    baseline: report.baseline
  };
});
console.log(JSON.stringify(results));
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
        self.assertEqual(len(rep["checks"]), 11)
        self.assertEqual(
            [c["id"] for c in rep["checks"]],
            ["clipping", "volume", "duration", "padding", "snr", "peak", "clarity", "active_rms", "bandwidth", "dc_offset", "internal_silence"],
        )
        self.assertEqual(rep["clipping"]["count"], 0)
        self.assertEqual(rep["snr"]["status"], "pass")
        self.assertAlmostEqual(rep["duration_sec"], 5.0, delta=0.01)
        # Issue #8 v2: 정상 합성음은 새 절대 기준도 모두 통과한다(오탐 0건)
        self.assertEqual(rep["peak"]["status"], "pass")
        self.assertEqual(rep["bandwidth"]["status"], "pass")
        self.assertEqual(rep["dc_offset"]["status"], "pass")
        self.assertEqual(rep["internal_silence"]["status"], "pass")
        self.assertEqual(rep["clarity"]["status"], "pass")
        self.assertEqual(rep["active_rms"]["status"], "pass")
        self.assertIsNotNone(rep["clarity_db"])
        self.assertGreater(rep["high_ratio_db"], -35.0)
        self.assertIsNone(rep["clarity"]["baseline_db"])
        for check in rep["checks"]:
            self.assertEqual(check["status"], "pass")

    def test_empty_or_truncated_wav_is_a_value_error(self):
        # 내용이 없거나 헤더보다 짧은 파일은 EOFError 가 아니라 ValueError 로 알린다(통합 서버 422 응답)
        for name, data in (("empty.wav", b""), ("short.wav", b"not a wav"), ("riff.wav", b"RIFF")):
            path = self.tmp / name
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                qg.analyze_wav(path)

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
            "실제 적용된 마이크 설정",
            "getSettings",
            "echoCancellation",
            "noiseSuppression",
            "autoGainControl",
            "15~20cm",
            "-12 ~ -6 dBFS",
            "evaluateMicSettings",
            "recorder:baseline",
        ):
            self.assertIn(phrase, self.html)
        core = extract_core(self.html)
        self.assertIn("function evaluateMicSettings(", core)
        self.assertIn("function spectralBands(", core)
        self.assertIn("function normalizeBaseline(", core)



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
        row_out = self.tmp / "row.json"
        proc = subprocess.run(
            [NODE, str(harness), str(self.core_path), str(wav_out), str(row_out)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn("JS_CORE_OK", proc.stdout)
        # 통합 서버(비공개 korean-tts-kit)의 recording-row 스키마 검증은 이 공개 플레이북에
        # 컨트롤러 코드가 없으므로 생략하고, 매니페스트 행의 핵심 계약만 확인한다.
        row = json.loads(row_out.read_text(encoding="utf-8"))
        self.assertEqual(row["channels"], 1)
        self.assertEqual(row["quality_gate"]["status"], "pass")
        self.assertEqual(len(row["quality_gate"]["checks"]), 11)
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


def build_v2_signals(folder: Path) -> tuple[dict[str, Path], dict, dict]:
    """Issue #8 합성 신호 모음(실제 사람 목소리·개인 원자료 0건)과 본인 기준."""
    folder.mkdir(parents=True, exist_ok=True)
    rate = gen.SAMPLE_RATE
    signals = {
        "normal": gen.synth_voice(),
        "low_boost": gen.synth_low_boost(),
        "high_cut": gen.synth_high_cut(),
        "lowpass_34k": gen.synth_lowpass_34k(),
        "peak_m08": gen.synth_with_peak(peak_dbfs=-0.8),
    }
    files: dict[str, Path] = {}
    for name, samples in signals.items():
        path = folder / f"{name}.wav"
        gen.write_mono16_wav(path, samples, rate)
        files[name] = path
    base = signals["normal"]
    extra = {
        "dc_offset": [v + 0.02 for v in base],
        "long_gap": base[: len(base) // 2] + [0.0] * int(1.2 * rate) + base[len(base) // 2 :],
        "loud_plus5": [v * 10 ** (5.0 / 20) for v in base],
        "loud_plus7": [v * 10 ** (7.0 / 20) for v in base],
        "normal_quiet": [v * 0.9 for v in base],
    }
    for name, samples in extra.items():
        path = folder / f"{name}.wav"
        gen.write_mono16_wav(path, samples, rate)
        files[name] = path
    normal_rep = qg.analyze_wav(files["normal"])
    baseline = qg.compute_baseline([normal_rep] * 10)
    baseline_few = {**baseline, "samples": 5, "ready": False}
    return files, baseline, baseline_few


class QualityGateV2Tests(unittest.TestCase):
    """Issue #8 v2: 합성 신호 5종과 본인 기준·보조 검사·CLI 옵션."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="tts-vc-v2-")
        cls.tmp = Path(cls._tmp.name)
        cls.files, cls.baseline, cls.baseline_few = build_v2_signals(cls.tmp / "signals")
        cls.baseline_path = cls.tmp / "voice_baseline.json"
        cls.baseline_path.write_text(json.dumps(cls.baseline), encoding="utf-8")
        cls.baseline_few_path = cls.tmp / "voice_baseline_few.json"
        cls.baseline_few_path.write_text(json.dumps(cls.baseline_few), encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def analyze(self, name: str, baseline: dict | None = None) -> dict:
        return qg.analyze_wav(self.files[name], baseline=baseline)

    def test_normal_signal_passes_every_check(self) -> None:
        for baseline in (None, self.baseline):
            rep = self.analyze("normal", baseline)
            self.assertEqual(rep["status"], "pass", rep["reasons"])
            self.assertEqual([c["status"] for c in rep["checks"]], ["pass"] * 11)
        self.assertEqual(self.baseline["samples"], 10)
        self.assertTrue(self.baseline["ready"])
        # 본인 기준과 같은 음량에서 한 번 더 옮겨도 오탐 0
        self.assertEqual(self.analyze("normal_quiet", self.baseline)["status"], "pass")

    def test_low_boost_is_caught_by_clarity(self) -> None:
        # 기준이 없을 때 절대 검사만으로는 놓친다(먹먹함 사각지대)
        self.assertNotEqual(self.analyze("low_boost")["clarity"]["status"], "fail")
        rep = self.analyze("low_boost", self.baseline)
        self.assertEqual(rep["status"], "fail", rep["reasons"])
        self.assertEqual(rep["clarity"]["status"], "fail")
        self.assertLessEqual(rep["clarity"]["delta_db"], -qg.CLARITY_FAIL_DB)
        self.assertEqual(rep["clipping"]["status"], "pass")

    def test_high_cut_is_caught_by_clarity(self) -> None:
        rep = self.analyze("high_cut", self.baseline)
        self.assertEqual(rep["status"], "fail", rep["reasons"])
        self.assertEqual(rep["clarity"]["status"], "fail")
        self.assertLessEqual(rep["clarity"]["delta_db"], -qg.CLARITY_FAIL_DB)

    def test_lowpass_34k_is_caught_by_bandwidth(self) -> None:
        # 3.4kHz 위만 깎은 녹음은 선명도로는 거의 안 떨어진다 → 대역폭 검사가 잡는다
        rep = self.analyze("lowpass_34k")
        self.assertEqual(rep["status"], "fail", rep["reasons"])
        self.assertEqual(rep["bandwidth"]["status"], "fail")
        self.assertLess(rep["high_ratio_db"], qg.BAND_FAIL_DB)
        self.assertNotEqual(rep["clarity"]["status"], "fail")
        self.assertLess(abs(rep["clarity_db"] - self.baseline["clarity_db"]), qg.CLARITY_WARN_DB)
        self.assertEqual(rep["peak"]["status"], "pass")

    def test_peak_minus_0_8_is_caught_by_peak_not_clipping(self) -> None:
        rep = self.analyze("peak_m08")
        self.assertEqual(rep["status"], "fail", rep["reasons"])
        self.assertEqual(rep["peak"]["status"], "fail")
        self.assertAlmostEqual(rep["peak_dbfs"], -0.8, delta=0.15)
        self.assertEqual(rep["clipping"]["status"], "pass")
        self.assertEqual(rep["clipping"]["count"], 0)

    def test_active_rms_consistency_warns_and_fails_against_baseline(self) -> None:
        self.assertEqual(self.analyze("loud_plus5")["active_rms"]["status"], "pass")  # 기준 없으면 안내만
        warn = self.analyze("loud_plus5", self.baseline)
        self.assertEqual(warn["active_rms"]["status"], "warn")
        self.assertEqual(warn["status"], "warn")
        fail = self.analyze("loud_plus7", self.baseline)
        self.assertEqual(fail["active_rms"]["status"], "fail")
        self.assertEqual(fail["status"], "fail")
        self.assertEqual(fail["peak"]["status"], "pass")

    def test_clarity_under_ten_baseline_samples_only_warns(self) -> None:
        rep = self.analyze("high_cut", self.baseline_few)
        self.assertEqual(rep["clarity"]["status"], "warn")
        self.assertEqual(rep["status"], "warn")
        clarity_check = next(c for c in rep["checks"] if c["id"] == "clarity")
        self.assertIn("10개 미만", clarity_check["detail"])
        # 같은 신호라도 기준이 10개 이상이면 불량이다
        self.assertEqual(self.analyze("high_cut", self.baseline)["clarity"]["status"], "fail")

    def test_dc_offset_and_internal_silence_are_aux_warnings(self) -> None:
        dc = self.analyze("dc_offset")
        self.assertEqual(dc["dc_offset"]["status"], "warn")
        self.assertIn("dc_offset", [r["id"] for r in dc["reasons"]])
        gap = self.analyze("long_gap")
        self.assertEqual(gap["internal_silence"]["status"], "warn")
        self.assertGreater(gap["internal_silence"]["longest_gap_ms"], qg.INTERNAL_SILENCE_WARN_MS)
        self.assertEqual(gap["padding"]["status"], "pass")

    def test_cli_baseline_and_baseline_out(self) -> None:
        cli = str(HERE / "quality_gate_cli.py")
        proc = subprocess.run(
            [sys.executable, cli, str(self.files["high_cut"]), "--baseline", str(self.baseline_path), "--format", "json"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        item = json.loads(proc.stdout)["items"][0]
        self.assertEqual(item["clarity"]["status"], "fail")
        self.assertEqual(item["baseline"]["samples"], 10)

        out = self.tmp / "computed_baseline.json"
        good = self.tmp / "good_only"
        good.mkdir(exist_ok=True)
        for name in ("normal", "normal_quiet"):
            target = good / f"{name}.wav"
            target.write_bytes(self.files[name].read_bytes())
        proc = subprocess.run(
            [sys.executable, cli, str(good), "--baseline-out", str(out), "--format", "json"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        computed = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(computed["samples"], 2)
        self.assertFalse(computed["ready"])
        self.assertAlmostEqual(computed["clarity_db"], self.baseline["clarity_db"], delta=0.2)

        bad_baseline = self.tmp / "broken_baseline.json"
        bad_baseline.write_text("{not json", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, cli, str(self.files["normal"]), "--baseline", str(bad_baseline)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 2)


@unittest.skipUnless(NODE, "Node.js 가 없어 브라우저↔CLI 일치 검증을 건너뜁니다")
class BrowserCliParityTests(unittest.TestCase):
    """같은 WAV 파일을 브라우저 CORE(Node)와 CLI(quality_gate_cli.py)가 같은 판정으로 읽는다."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="tts-vc-parity-")
        cls.tmp = Path(cls._tmp.name)
        cls.files, cls.baseline, cls.baseline_few = build_v2_signals(cls.tmp / "signals")
        cls.baseline_path = cls.tmp / "voice_baseline.json"
        cls.baseline_path.write_text(json.dumps(cls.baseline), encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_browser_and_cli_agree_on_same_files(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        core_path = self.tmp / "core.js"
        core_path.write_text(extract_core(html), encoding="utf-8")
        harness = self.tmp / "parity.js"
        harness.write_text(NODE_PARITY_HARNESS, encoding="utf-8")
        cli = str(HERE / "quality_gate_cli.py")

        names = ["normal", "low_boost", "high_cut", "lowpass_34k", "peak_m08", "dc_offset", "long_gap", "loud_plus7"]
        jobs = []
        for name in names:
            jobs.append({"name": f"{name}__nobase", "wav": str(self.files[name]), "baseline": None})
            jobs.append({"name": f"{name}__base", "wav": str(self.files[name]), "baseline": self.baseline})
        for name in ("high_cut", "loud_plus7"):
            jobs.append({"name": f"{name}__basefew", "wav": str(self.files[name]), "baseline": self.baseline_few})
        jobs_path = self.tmp / "jobs.json"
        jobs_path.write_text(json.dumps(jobs), encoding="utf-8")
        proc = subprocess.run([NODE, str(harness), str(core_path), str(jobs_path)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        js_results = {item["name"]: item for item in json.loads(proc.stdout)}

        # CLI도 같은 파일 묶음을 한 번에 검사한다(기준 없음 / 기준 있음)
        without = subprocess.run(
            [sys.executable, cli, *[str(self.files[n]) for n in names], "--format", "json"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertIn(without.returncode, (0, 1), without.stderr)
        cli_nobase = {Path(item["filename"]).stem: item for item in json.loads(without.stdout)["items"]}
        with_base = subprocess.run(
            [sys.executable, cli, *[str(self.files[n]) for n in names], "--baseline", str(self.baseline_path), "--format", "json"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertIn(with_base.returncode, (0, 1), with_base.stderr)
        cli_base = {Path(item["filename"]).stem: item for item in json.loads(with_base.stdout)["items"]}

        compared = 0
        for job in jobs:
            name, _, kind = job["name"].partition("__")
            if kind == "basefew":
                continue
            cli_item = cli_base[name] if kind == "base" else cli_nobase[name]
            js = js_results[job["name"]]
            self.assertEqual(js["status"], cli_item["status"], f"{job['name']} status")
            self.assertEqual(js["verdict"], cli_item["verdict"], f"{job['name']} verdict")
            self.assertEqual(
                js["checks"],
                [{"id": c["id"], "status": c["status"]} for c in cli_item["checks"]],
                f"{job['name']} check statuses",
            )
            for key, tol in (
                ("clarity_db", 0.2), ("active_rms_dbfs", 0.1), ("high_ratio_db", 0.2), ("peak_dbfs", 0.05),
                ("rms_dbfs", 0.05), ("duration_sec", 0.002),
            ):
                self.assertAlmostEqual(js[key], cli_item[key], delta=tol, msg=f"{job['name']} {key}")
            self.assertAlmostEqual(js["snr_db"], cli_item["snr"]["snr_db"], delta=0.15, msg=f"{job['name']} snr_db")
            self.assertAlmostEqual(
                js["longest_gap_ms"], cli_item["internal_silence"]["longest_gap_ms"], delta=0.1, msg=f"{job['name']} longest_gap_ms"
            )
            self.assertAlmostEqual(js["dc_offset"], cli_item["dc_offset"]["dc_offset"], delta=0.0002, msg=f"{job['name']} dc_offset")
            self.assertEqual(js["baseline"]["samples"], cli_item["baseline"]["samples"])
            self.assertEqual(js["baseline"]["ready"], cli_item["baseline"]["ready"])
            compared += 1
        self.assertEqual(compared, len(names) * 2)

        # 기준 표본 5개: 브라우저도 CLI처럼 경고로만 (불량 아님)
        few_path = self.tmp / "voice_baseline_few.json"
        few_path.write_text(json.dumps(self.baseline_few), encoding="utf-8")
        cli_few = json.loads(subprocess.run(
            [sys.executable, cli, str(self.files["high_cut"]), "--baseline", str(few_path), "--format", "json"],
            capture_output=True, text=True, encoding="utf-8",
        ).stdout)["items"][0]
        js_few = js_results["high_cut__basefew"]
        self.assertEqual(js_few["status"], cli_few["status"])
        self.assertEqual(js_few["status"], "warn")
        self.assertEqual(js_few["checks"][6]["status"], "warn")


if __name__ == "__main__":
    unittest.main(verbosity=2)
