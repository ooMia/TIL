#!/usr/bin/env python3
"""낭독·섀도잉용 한국어 대본 프롬프트 매니페스트를 만든다.

- 입력: Zeroth-Korean 형식의 ``*.trans.txt``(``utt_id 문장``), 헤더가 있거나 없는 TSV,
  JSONL(``{"id": ..., "text": ...}``) 파일을 여러 개 받을 수 있다. 폴더를 주면 그 아래의
  ``*.trans.txt`` 를 모두 읽는다.
- 처리: NFC·공백·따옴표 정규화, 중복 제거, 길이 필터, 한글 음소/받침 다양성 휴리스틱
  기반 층화 샘플링 후 ``prompts.jsonl`` 과 ``prompts.tsv`` 를 만든다.
- ``--verify-manifest``: 사용자가 녹음 결과를 매핑한 매니페스트를 점검해 매핑 누락,
  길이 이탈, 낮은 샘플레이트, 라이선스 허용 목록 위반을 JSON/마크다운 리포트로 출력한다.
  파일이 있으면 매니페스트에 적힌 길이 대신 WAV 를 직접 잰다.

Python 3 표준 라이브러리만 사용한다. 모든 입출력은 UTF-8 이며 Windows 경로
(``\\`` 와 ``/``)를 모두 받는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
import wave
from pathlib import Path

ALLOWED_LICENSES = ("Apache-2.0", "MIT", "CC-BY-4.0", "CC0-1.0")

# 허용 라이선스 별칭. 키는 _license_key() 로 정규화한 형태다.
_LICENSE_ALIASES = {
    "apache-2-0": "Apache-2.0",
    "apache-2": "Apache-2.0",
    "apache2": "Apache-2.0",
    "apache2-0": "Apache-2.0",
    "apache-license-2-0": "Apache-2.0",
    "mit": "MIT",
    "mit-license": "MIT",
    "cc-by-4-0": "CC-BY-4.0",
    "cc-by-4": "CC-BY-4.0",
    "cc-by-4-0-international": "CC-BY-4.0",
    "cc0-1-0": "CC0-1.0",
    "cc0-1": "CC0-1.0",
    "cc0": "CC0-1.0",
    "cc-0": "CC0-1.0",
}

# 배포본 형식(*.trans.txt)에만 붙이는 출처. 다른 입력의 빈칸은 채우지 않아야 라이선스 게이트가 잡는다.
ZEROTH_ORIGIN = {"license": "CC-BY-4.0", "source": "zeroth-korean"}

DURATION_TOLERANCE_SEC = 0.1  # 매니페스트 길이와 실제 WAV 길이의 허용 차이

TEXT_COLUMNS = ("text", "transcript", "sentence")  # sentence: Common Voice TSV
ID_COLUMNS = ("prompt_id", "id", "utt_id", "sentence_id")

_HANGUL_RE = re.compile(r"[가-힣]")
_NOT_SPOKEN_RE = re.compile(r"[\dA-Za-z]")
_WS_RE = re.compile(r"\s+")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_QUOTE_TABLE = str.maketrans(
    {
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u00a0": " ",
        "\u3000": " ",
        "\u200b": "",
        "\u200c": "",
        "\u200d": "",
        "\ufeff": "",
    }
)


def ensure_utf8_stdio() -> None:
    """Windows 콘솔/파이프에서도 한글 출력이 깨지지 않게 UTF-8 로 재설정한다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def normalize_text(text: str) -> str:
    """대본 문장을 NFC·단일 공백·직선 따옴표로 정규화한다."""
    s = unicodedata.normalize("NFC", str(text))
    s = s.translate(_QUOTE_TABLE)
    s = _CTRL_RE.sub(" ", s)
    s = s.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = _WS_RE.sub(" ", s).strip()
    # 문장부호 앞의 어색한 공백을 없앤다. (예: "안녕 , 세계" -> "안녕, 세계")
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    return s


def char_length(text: str) -> int:
    """공백을 뺀 글자 수. 낭독 길이 필터의 기준이다."""
    return len(re.sub(r"\s+", "", text))


def license_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")


def normalize_license(value: str) -> str:
    """허용 목록에 있으면 정식 이름을, 아니면 빈 문자열을 돌려준다."""
    return _LICENSE_ALIASES.get(license_key(value), "")


def license_rejection_reason(value: str) -> str:
    if not str(value or "").strip():
        return "라이선스 미확인"
    tokens = set(license_key(value).split("-"))
    if tokens & {"nc", "nd", "sa"}:
        return "NC/ND/SA 조건은 허용 목록 밖"
    return f"허용 목록 밖 라이선스: {value!r}"


def hangul_features(text: str) -> tuple[set[str], list[str]]:
    """한글 음절을 분해해 음소·받침·연음 특징과 받침 종류 목록을 돌려준다."""
    feats: set[str] = set()
    finals: list[int] = []
    syllables = []
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            off = code - 0xAC00
            cho = off // 588
            jung = (off % 588) // 28
            jong = off % 28
            syllables.append((cho, jung, jong))
            feats.add(f"cho:{cho}")
            feats.add(f"jung:{jung}")
            if jong:
                feats.add(f"jong:{jong}")
                finals.append(jong)
    # 받침 뒤에 모음으로 시작하는 음절(초성 ㅇ=11)이 오면 연음이 일어난다.
    for i in range(len(syllables) - 1):
        cho, _jung, jong = syllables[i]
        next_cho = syllables[i + 1][0]
        if jong and next_cho == 11:
            feats.add("liaison")
            break
    return feats, finals


def sanitize_id(raw: str, fallback: str) -> str:
    s = unicodedata.normalize("NFC", str(raw or "")).strip()
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_.-")
    return s or fallback


def _read_text_rows(path: Path) -> tuple[list[dict], list[dict]]:
    """파일 하나에서 (유효 행, 오류 행) 목록을 읽는다."""
    rows: list[dict] = []
    errors: list[dict] = []
    suffix = path.suffix.lower()
    # utf-8-sig: Windows 메모장이 붙인 BOM 도 읽는다.
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValueError(f"입력을 읽을 수 없다: {path} ({exc})") from exc

    if suffix == ".jsonl":
        for lineno, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append({"file": str(path), "line": lineno, "reason": f"JSON 파싱 오류: {exc.msg}"})
                continue
            if not isinstance(obj, dict):
                errors.append({"file": str(path), "line": lineno, "reason": "JSON 객체가 아니다"})
                continue
            text = obj.get("text")
            if not isinstance(text, str) or not text.strip():
                errors.append({"file": str(path), "line": lineno, "reason": "text 누락"})
                continue
            rows.append(
                {
                    "source_id": obj.get("prompt_id") or obj.get("id") or obj.get("utt_id") or "",
                    "text": text,
                    "license": obj.get("license") or obj.get("dataset_license") or "",
                    "source": obj.get("source") or "",
                    "source_line": lineno,
                }
            )
        return rows, errors

    lines = raw.splitlines()
    if suffix == ".tsv":
        header = None
        id_idx, text_idx = 0, 1
        start = 0
        if lines and ("\t" in lines[0]):
            cols = [c.strip().lower() for c in lines[0].split("\t")]
            if any(name in cols for name in TEXT_COLUMNS + ID_COLUMNS):
                header = cols
                start = 1
                text_idx = next((cols.index(name) for name in TEXT_COLUMNS if name in cols), -1)
                id_idx = next((cols.index(name) for name in ID_COLUMNS if name in cols), 0)
                if text_idx < 0:
                    raise ValueError(f"TSV 헤더에 text 열이 없다: {path}")
        for lineno, line in enumerate(lines[start:], start + 1):
            if not line.strip():
                continue
            cols = line.split("\t")
            if header is None:
                if len(cols) == 1:
                    # 한 열 TSV 는 문장만 있고 id 가 없다.
                    rid, text = "", cols[0]
                else:
                    rid, text = cols[0], cols[1]
            else:
                if max(id_idx, text_idx) >= len(cols):
                    errors.append({"file": str(path), "line": lineno, "reason": "TSV 열 개수가 헤더보다 적다"})
                    continue
                rid, text = cols[id_idx], cols[text_idx]
            if not text.strip():
                errors.append({"file": str(path), "line": lineno, "reason": "text 누락"})
                continue
            named = dict(zip(header or [], cols))
            rows.append(
                {
                    "source_id": rid,
                    "text": text,
                    "license": named.get("license", "").strip(),
                    "source": named.get("source", "").strip(),
                    "source_line": lineno,
                }
            )
        return rows, errors

    if suffix == ".txt":
        for lineno, line in enumerate(lines, 1):
            if not line.strip():
                continue
            parts = line.strip().split(None, 1)
            if len(parts) < 2 or not parts[1].strip():
                errors.append({"file": str(path), "line": lineno, "reason": "utt_id 뒤에 문장이 없다"})
                continue
            rows.append({"source_id": parts[0], "text": parts[1], "license": "", "source": "", "source_line": lineno})
        return rows, errors

    raise ValueError(f"지원하지 않는 입력 확장자다(.trans.txt/.tsv/.jsonl): {path}")


def expand_inputs(values: list[str]) -> list[Path]:
    """폴더는 그 아래 *.trans.txt 로 펼친다. 와일드카드 처리는 셸마다 달라서 기대지 않는다."""
    paths: list[Path] = []
    for value in values:
        path = Path(value)
        if not path.is_dir():
            paths.append(path)
            continue
        found = sorted(path.rglob("*.trans.txt"))
        if not found:
            raise ValueError(f"폴더 아래에 *.trans.txt 가 없다: {path}")
        paths.extend(found)
    return paths


def load_candidates(inputs: list[Path], default_license: str, default_source: str) -> tuple[list[dict], list[dict], int]:
    """모든 입력을 읽어 정규화·중복 제거한 후보 목록을 만든다."""
    errors: list[dict] = []
    seen_text: set[str] = set()
    deduped: list[dict] = []
    duplicate_count = 0
    for path in inputs:
        rows, errs = _read_text_rows(path)
        errors.extend(errs)
        origin = ZEROTH_ORIGIN if path.suffix.lower() == ".txt" else {"license": "", "source": ""}
        for row in rows:
            text = normalize_text(row["text"])
            reason = ""
            if not _HANGUL_RE.search(text):
                reason = "한글이 없는 문장(열이 밀렸는지 확인)"
            elif _NOT_SPOKEN_RE.search(text):
                # 학습기는 글자를 스스로 발음으로 바꾼다(12만 → 일이만). 사람이 읽은 소리와 다르면 틀린 짝으로 학습한다.
                reason = "숫자나 로마자가 있는 문장(읽는 대로 한글로 적는다. 예: 3시 → 세 시, Python → 파이썬)"
            if reason:
                errors.append({"file": str(path), "line": row["source_line"], "reason": reason})
                continue
            if text in seen_text:
                duplicate_count += 1
                continue
            seen_text.add(text)
            # 파일 형식으로 아는 출처가 먼저다. --license 가 앞서면 함께 넣은 Zeroth 문장의 고지 근거가 사라진다.
            raw_license = str(row["license"] or origin["license"] or default_license)
            deduped.append(
                {
                    "source_id": str(row["source_id"] or "").strip(),
                    "text": text,
                    "license": normalize_license(raw_license) or raw_license,
                    "source": str(row["source"] or origin["source"] or default_source).strip(),
                    "char_len": char_length(text),
                }
            )
    return deduped, errors, duplicate_count


def assign_ids(items: list[dict]) -> list[dict]:
    """prompt_id 를 정한다. 원본 id 가 있으면 쓰고 없으면 p0001 부터 매긴다."""
    used: set[str] = set()
    out = []
    seq = 1
    for item in items:
        fallback = f"p{seq:04d}"
        base = sanitize_id(item["source_id"], fallback)
        pid = base
        n = 2
        while pid in used:
            pid = f"{base}_{n}"
            n += 1
        used.add(pid)
        if not item["source_id"]:
            seq += 1
        row = dict(item)
        row["prompt_id"] = pid
        out.append(row)
    return out


def feature_set(text: str) -> set[str]:
    feats, _finals = hangul_features(text)
    return feats


def stratum_of(text: str, min_chars: int, max_chars: int) -> str:
    """길이 3구간 × 받침 다양성 3구간으로 층을 나눈다."""
    n = char_length(text)
    span = max_chars - min_chars
    if span <= 0:
        len_bucket = 0
    else:
        len_bucket = min(2, max(0, (n - min_chars) * 3 // (span + 1)))
    _feats, finals = hangul_features(text)
    distinct_finals = len(set(finals))
    if distinct_finals == 0:
        fin_bucket = 0
    elif distinct_finals <= 2:
        fin_bucket = 1
    else:
        fin_bucket = 2
    return f"len{len_bucket}_fin{fin_bucket}"


def stratified_sample(candidates: list[dict], target: int, min_chars: int, max_chars: int, seed: int) -> list[dict]:
    """음소/받침 특징 이득이 큰 후보를 층별 라운드로빈으로 고른다.

    완전 무작위가 아니라 새 음소 특징을 가장 많이 더하는 후보를 우선하고,
    동점일 때만 seed 기반 해시로 순서를 정해 결정적으로 재현한다.
    """
    if target <= 0:
        return []
    pools: dict[str, list[dict]] = {}
    for item in candidates:
        row = dict(item)
        row["stratum"] = stratum_of(row["text"], min_chars, max_chars)
        row["_features"] = feature_set(row["text"])
        row["_tie"] = hashlib.sha256(f"{seed}:{row['prompt_id']}".encode("utf-8")).hexdigest()
        pools.setdefault(row["stratum"], []).append(row)

    selected: list[dict] = []
    covered: set[str] = set()
    strata = sorted(pools)
    while len(selected) < target and strata:
        progressed = False
        for s in list(strata):
            if len(selected) >= target:
                break
            pool = pools[s]
            if not pool:
                strata.remove(s)
                continue
            best_idx = 0
            best_key = None
            for i, cand in enumerate(pool):
                gain = len(cand["_features"] - covered)
                key = (-gain, cand["_tie"])
                if best_key is None or key < best_key:
                    best_key = key
                    best_idx = i
            chosen = pool.pop(best_idx)
            covered |= chosen["_features"]
            selected.append(chosen)
            progressed = True
            if not pool:
                strata.remove(s)
        if not progressed:
            break
    return selected


def write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def build_prompts_jsonl(rows: list[dict]) -> str:
    lines = []
    for row in sorted(rows, key=lambda r: r["prompt_id"]):
        obj = {
            "prompt_id": row["prompt_id"],
            "text": row["text"],
            "char_len": row["char_len"],
            "source": row["source"],
            "source_id": row["source_id"],
            "license": row["license"],
            "stratum": row["stratum"],
        }
        lines.append(json.dumps(obj, ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")


def build_prompts_tsv(rows: list[dict]) -> str:
    # text 안의 탭/줄바꿈은 normalize_text 가 이미 공백으로 바꿨다.
    lines = ["prompt_id\tchar_len\tstratum\ttext"]
    for row in sorted(rows, key=lambda r: r["prompt_id"]):
        lines.append(f"{row['prompt_id']}\t{row['char_len']}\t{row['stratum']}\t{row['text']}")
    return "\n".join(lines) + "\n"


def parse_tsv_records(path: Path) -> list[dict]:
    """헤더가 있는 녹음 매니페스트 TSV 를 딕셔너리 목록으로 읽는다."""
    raw = path.read_text(encoding="utf-8-sig")
    lines = raw.splitlines()
    if not lines:
        return []
    header = [c.strip().lower() for c in lines[0].split("\t")]
    records = []
    for lineno, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        cols = line.split("\t")
        rec = {}
        for i, name in enumerate(header):
            rec[name] = cols[i] if i < len(cols) else ""
        rec["_line"] = lineno
        records.append(rec)
    return records


def parse_jsonl_records(path: Path) -> list[dict]:
    raw = path.read_text(encoding="utf-8-sig")
    records = []
    for lineno, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno} JSON 파싱 오류: {exc.msg}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"{path}:{lineno} JSON 객체가 아니다")
        obj["_line"] = lineno
        records.append(obj)
    return records


def load_records(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        return parse_jsonl_records(path)
    if suffix == ".tsv":
        return parse_tsv_records(path)
    raise ValueError(f"매니페스트는 .jsonl 또는 .tsv 여야 한다: {path}")


def first_field(rec: dict, names: tuple[str, ...]) -> object:
    for name in names:
        if name in rec and rec[name] not in (None, ""):
            return rec[name]
    return ""


def wav_info(path: Path) -> tuple[float, int] | None:
    """PCM WAV 의 (길이 초, 샘플레이트). 읽지 못하면 None."""
    try:
        with wave.open(str(path), "rb") as wf:
            rate = wf.getframerate()
            return (wf.getnframes() / rate, rate) if rate > 0 else None
    except (OSError, wave.Error, EOFError):
        return None


def is_rejected_take(rec: dict) -> bool:
    """녹음기가 불량으로 표시한 take 인지 본다. TSV 에서는 불리언도 문자열로 온다."""
    accepted = str(rec.get("accepted", "")).strip().lower()
    return accepted == "false" or str(rec.get("status", "")).strip().lower() == "rejected"


def verify_manifest(
    prompts_path: Path,
    manifest_path: Path,
    min_sec: float,
    max_sec: float,
    min_sample_rate: int,
    allowed: tuple[str, ...],
    check_files: bool,
    report_json: Path | None,
    report_md: Path | None,
) -> int:
    if not prompts_path.is_file():
        print(f"오류: 프롬프트 매니페스트가 없다: {prompts_path}", file=sys.stderr)
        return 2
    if not manifest_path.is_file():
        print(f"오류: 녹음 매니페스트가 없다: {manifest_path}", file=sys.stderr)
        return 2

    prompts: dict[str, dict] = {}
    try:
        for line in prompts_path.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            pid = str(obj.get("prompt_id") or "")
            if not pid:
                raise ValueError("prompt_id 누락")
            prompts[pid] = obj
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"오류: 프롬프트 매니페스트를 읽지 못했다: {exc}", file=sys.stderr)
        return 2

    allowed_norm = {normalize_license(x) or x for x in allowed}
    try:
        records = load_records(manifest_path)
    except (OSError, ValueError) as exc:
        print(f"오류: 녹음 매니페스트를 읽지 못했다: {exc}", file=sys.stderr)
        return 2

    issues: list[dict] = []
    mapped: set[str] = set()
    seen_files: set[str] = set()
    base_dir = manifest_path.parent
    takes = [rec for rec in records if not is_rejected_take(rec)]

    def add_issue(code: str, prompt_id: str, detail: str, audio: str = "") -> None:
        issues.append({"code": code, "prompt_id": prompt_id, "audio": audio, "detail": detail})

    # 프롬프트 자체의 라이선스 검사
    for pid, prompt in prompts.items():
        lic = str(prompt.get("license") or "")
        if normalize_license(lic) not in allowed_norm:
            add_issue("license_not_allowed", pid, f"프롬프트 {license_rejection_reason(lic)}")

    items: list[dict] = []
    for rec in takes:
        pid = str(first_field(rec, ("prompt_id", "id", "utt_id")) or "").strip()
        audio_raw = str(first_field(rec, ("audio", "wav", "path", "file")) or "").strip()
        audio = audio_raw.replace("\\", "/")
        dur_raw = first_field(rec, ("duration_sec", "duration"))
        rec_text = str(first_field(rec, ("text", "transcript")) or "")
        rec_license = str(first_field(rec, ("license",)) or "")

        if not pid:
            add_issue("missing_prompt_id", "", f"line {rec.get('_line', '?')}: prompt_id 누락")
            continue
        if pid not in prompts:
            add_issue("unknown_prompt", pid, f"프롬프트 목록에 없는 prompt_id (line {rec.get('_line', '?')})")
            continue
        # 한 문장을 여러 번 녹음할 수 있으므로 문장이 아니라 파일 이름으로 중복을 본다.
        # GPT-SoVITS 전처리는 폴더를 빼고 파일 이름만 쓰기 때문에 이름이 같으면 서로 덮어쓴다.
        file_name = audio.rsplit("/", 1)[-1]
        if audio and file_name in seen_files:
            add_issue("duplicate_recording", pid, f"line {rec.get('_line', '?')}: 파일 이름이 겹친다: {file_name}", audio)
            continue
        seen_files.add(file_name)
        mapped.add(pid)

        prompt = prompts[pid]
        item = {"prompt_id": pid, "audio": audio, "duration_sec": None, "status": "PASS"}

        audio_path: Path | None = None
        if not audio:
            add_issue("missing_audio", pid, "녹음 파일(audio) 필드 누락")
        else:
            # Windows 경로 구분자도 '/' 로 통일해 상대/절대 경로를 푼다.
            audio_path = Path(audio)
            if not audio_path.is_absolute():
                audio_path = base_dir / audio_path
            if check_files and not audio_path.is_file():
                add_issue("missing_file", pid, f"녹음 파일이 없다: {audio}", audio)

        dur: float | None = None
        if dur_raw not in ("", None):
            try:
                dur = float(str(dur_raw).replace(",", "."))
            except ValueError:
                add_issue("duration_invalid", pid, f"duration_sec 를 숫자로 읽지 못했다: {dur_raw!r}", audio)
        measured = wav_info(audio_path) if audio_path is not None else None
        if measured is not None:
            actual, rate = measured
            if dur is not None and abs(dur - actual) > DURATION_TOLERANCE_SEC:
                add_issue("duration_mismatch", pid, f"매니페스트에는 {dur:.2f}s, 실제 파일은 {actual:.2f}s 다", audio)
            if rate < min_sample_rate:
                add_issue("sample_rate_low", pid, f"{rate}Hz 는 최소 {min_sample_rate}Hz 보다 낮다", audio)
            dur = actual
        elif audio_path is not None and audio_path.is_file():
            add_issue("audio_unreadable", pid, "PCM WAV 로 읽을 수 없어 길이와 샘플레이트를 재지 못했다", audio)
        elif dur is None:
            add_issue("duration_missing", pid, "duration_sec 가 없고 WAV 길이도 읽지 못했다", audio)
        if dur is not None:
            item["duration_sec"] = round(dur, 3)
            if dur < min_sec or dur > max_sec:
                add_issue("duration_out_of_range", pid, f"{dur:.2f}s 가 허용 범위 {min_sec:g}–{max_sec:g}s 밖이다", audio)

        if rec_text:
            if normalize_text(rec_text) != normalize_text(str(prompt.get("text") or "")):
                add_issue("text_mismatch", pid, "녹음 매니페스트의 text 가 프롬프트 원문과 다르다", audio)

        effective_license = rec_license or str(prompt.get("license") or "")
        if normalize_license(effective_license) not in allowed_norm:
            add_issue("license_not_allowed", pid, license_rejection_reason(effective_license), audio)

        items.append(item)

    for pid in prompts:
        if pid not in mapped:
            add_issue("missing_recording", pid, "프롬프트에 대응하는 녹음 매핑이 없다")

    # audio 가 빈 문제는 문장 전체의 문제이므로 그 문장의 모든 녹음에 적용한다.
    failed = {(i["prompt_id"], i["audio"]) for i in issues}
    for item in items:
        if (item["prompt_id"], "") in failed or (item["prompt_id"], item["audio"]) in failed:
            item["status"] = "FAIL"

    status = "PASS" if not issues else "FAIL"
    summary = {
        "prompts": len(prompts),
        "records": len(records),
        "rejected_takes": len(records) - len(takes),
        "mapped": len(mapped),
        "missing_recording": sum(1 for i in issues if i["code"] == "missing_recording"),
        "issues": len(issues),
    }
    report = {"status": status, "summary": summary, "issues": issues, "items": sorted(items, key=lambda r: r["prompt_id"])}

    if report_json is not None:
        write_atomic(report_json, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if report_md is not None:
        write_atomic(report_md, render_markdown_report(report, min_sec, max_sec))

    print(f"VERIFY: {status} prompts={summary['prompts']} mapped={summary['mapped']} issues={summary['issues']}")
    for issue in issues:
        print(f"- [{issue['code']}] {issue['prompt_id']}: {issue['detail']}")
    return 0 if status == "PASS" else 1


def _md_escape(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown_report(report: dict, min_sec: float, max_sec: float) -> str:
    s = report["summary"]
    lines = [
        "# 녹음 매니페스트 검증 리포트",
        "",
        f"- 판정: **{report['status']}**",
        f"- 프롬프트 수: {s['prompts']}",
        f"- 녹음 매핑 수: {s['mapped']}",
        f"- 불량 표시로 뺀 take: {s['rejected_takes']}",
        f"- 매핑 누락: {s['missing_recording']}",
        f"- 전체 문제: {s['issues']}",
        f"- 허용 길이: {min_sec:g}–{max_sec:g}초",
        "",
        "## 문제 목록",
        "",
    ]
    if report["issues"]:
        lines += ["| 코드 | prompt_id | 내용 |", "| --- | --- | --- |"]
        for issue in report["issues"]:
            lines.append(
                f"| {_md_escape(issue['code'])} | {_md_escape(issue['prompt_id'])} | {_md_escape(issue['detail'])} |"
            )
    else:
        lines.append("문제 없음.")
    lines += ["", "## 항목별 결과", "", "| prompt_id | 길이(초) | 판정 | 녹음 파일 |", "| --- | --- | --- | --- |"]
    for item in report["items"]:
        dur = "" if item["duration_sec"] is None else f"{item['duration_sec']:.2f}"
        lines.append(
            f"| {_md_escape(item['prompt_id'])} | {dur} | {_md_escape(item['status'])} | {_md_escape(item['audio'])} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_prepare(args: argparse.Namespace) -> int:
    try:
        inputs = expand_inputs(args.input)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    missing = [str(p) for p in inputs if not p.is_file()]
    if missing:
        print(f"오류: 입력 파일이 없다: {', '.join(missing)}", file=sys.stderr)
        return 2
    if args.min_chars > args.max_chars:
        print("오류: --min-chars 가 --max-chars 보다 크다", file=sys.stderr)
        return 2

    try:
        candidates, parse_errors, duplicates = load_candidates(inputs, args.license, args.source)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    for err in parse_errors:
        print(f"경고: 깨진 줄 건너뜀: {err['file']}:{err['line']}: {err['reason']}", file=sys.stderr)

    if not candidates:
        print("오류: 입력에서 유효한 문장을 찾지 못했다", file=sys.stderr)
        return 2

    candidates = assign_ids(candidates)
    filtered = [c for c in candidates if args.min_chars <= c["char_len"] <= args.max_chars]

    out_dir = Path(args.out_dir)
    out_jsonl = out_dir / "prompts.jsonl"
    out_tsv = out_dir / "prompts.tsv"
    if not args.overwrite:
        existing = [str(p) for p in (out_jsonl, out_tsv) if p.exists()]
        if existing:
            print(f"오류: 출력 파일이 이미 있다(덮어쓰려면 --overwrite): {', '.join(existing)}", file=sys.stderr)
            return 2

    if not filtered:
        print(
            f"오류: 길이 필터({args.min_chars}–{args.max_chars}자)를 통과한 문장이 없다",
            file=sys.stderr,
        )
        return 2

    selected = stratified_sample(filtered, args.target_count, args.min_chars, args.max_chars, args.seed)
    write_atomic(out_jsonl, build_prompts_jsonl(selected))
    write_atomic(out_tsv, build_prompts_tsv(selected))

    print(
        f"PREPARE: selected={len(selected)} candidates={len(candidates)} filtered={len(filtered)} "
        f"duplicates={duplicates} parse_errors={len(parse_errors)}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="한국어 낭독·섀도잉 대본 프롬프트 매니페스트 생성/검증")
    p.add_argument("--input", action="append", default=[], help="입력 파일(.trans.txt/.tsv/.jsonl) 또는 *.trans.txt 가 든 폴더, 여러 번 가능")
    p.add_argument("--out-dir", default=".", help="출력 폴더(기본 현재 폴더)")
    p.add_argument("--target-count", type=int, default=50, help="고를 문장 수(기본 50)")
    p.add_argument("--min-chars", type=int, default=12, help="최소 글자 수(공백 제외, 기본 12)")
    p.add_argument("--max-chars", type=int, default=45, help="최대 글자 수(공백 제외, 기본 45)")
    p.add_argument("--seed", type=int, default=42, help="샘플링 시드(기본 42)")
    p.add_argument("--license", default="", help="라이선스가 적혀 있지 않은 문장에 쓸 값(기본 빈칸). *.trans.txt 는 Zeroth-Korean 으로 보고 언제나 CC-BY-4.0 으로 적는다")
    p.add_argument("--source", default="", help="출처가 적혀 있지 않은 문장에 쓸 값(기본 빈칸). *.trans.txt 는 언제나 zeroth-korean 으로 적는다")
    p.add_argument("--overwrite", action="store_true", help="기존 prompts.jsonl/prompts.tsv 덮어쓰기")

    p.add_argument("--verify-manifest", metavar="PATH", help="녹음 매핑 매니페스트를 검사")
    p.add_argument("--prompts", metavar="PATH", help="검사할 prompts.jsonl 경로")
    p.add_argument("--min-sec", type=float, default=3.0, help="허용 최소 길이(초, 기본 3.0)")
    p.add_argument("--max-sec", type=float, default=10.0, help="허용 최대 길이(초, 기본 10.0)")
    p.add_argument("--min-sample-rate", type=int, default=24000, help="허용 최소 샘플레이트(Hz, 기본 24000)")
    p.add_argument(
        "--allow-licenses",
        default=",".join(ALLOWED_LICENSES),
        help="허용 라이선스 목록(쉼표 구분)",
    )
    p.add_argument("--check-files", action="store_true", help="검사 시 녹음 파일 존재 여부도 확인")
    p.add_argument("--report-json", metavar="PATH", help="검증 리포트 JSON 저장 경로")
    p.add_argument("--report-md", metavar="PATH", help="검증 리포트 마크다운 저장 경로")
    return p


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = build_parser().parse_args(argv)

    if args.verify_manifest:
        if not args.prompts:
            print("오류: --verify-manifest 에는 --prompts PATH 가 필요하다", file=sys.stderr)
            return 2
        allowed = tuple(x.strip() for x in args.allow_licenses.split(",") if x.strip())
        return verify_manifest(
            Path(args.prompts),
            Path(args.verify_manifest),
            args.min_sec,
            args.max_sec,
            args.min_sample_rate,
            allowed,
            args.check_files,
            Path(args.report_json) if args.report_json else None,
            Path(args.report_md) if args.report_md else None,
        )

    if not args.input:
        print("오류: --input PATH 가 하나 이상 필요하다", file=sys.stderr)
        return 2
    return run_prepare(args)


if __name__ == "__main__":
    sys.exit(main())
