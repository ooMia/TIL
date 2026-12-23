#!/usr/bin/env python3
"""녹음 매니페스트를 학습용 데이터 매니페스트로 변환한다.

- 라이선스 게이트: ``Apache-2.0``, ``MIT``, ``CC-BY-4.0``, ``CC0-1.0`` 만 통과시킨다.
  ``NC``/``ND``/``SA`` 또는 미확인 라이선스가 하나라도 있으면 종료 코드 1 로 멈추고
  출력 파일을 쓰지 않는다.
- 통과한 샘플만 GPT-SoVITS 학습 리스트(``wav|speaker|ko|text``)와
  CosyVoice/범용 JSONL 매니페스트로 쓴다. 리스트의 wav 는 GPT-SoVITS 가 자기 폴더에서
  찾지 않도록 절대 경로로, 다른 컴퓨터로 옮겨 쓰는 JSONL 의 audio 는 받은 그대로 쓴다.
- 녹음기가 불량으로 표시한 take 는 빼고, 녹음 파일이 없거나 파일 이름이 겹치면 종료 코드 2 로
  멈춘다. 한 문장(``prompt_id``)에 녹음이 여러 개 있어도 되며 녹음은 파일 이름(``utt``)으로 구분한다.
- 발화 단위 또는 화자 단위 train/val 분할(``--val-ratio``, ``--seed``)을 결정적으로 하고,
  같은 ``prompt_id`` 또는 같은 문장이 train/val 에 동시에 들어가는 데이터 누수가 0건인지
  자동 검증한다.

Python 3 표준 라이브러리만 사용한다. 입력은 UTF-8(BOM 허용)이며 Windows 경로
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
from pathlib import Path

from prepare_prompts import is_rejected_take

ALLOWED_LICENSES = ("Apache-2.0", "MIT", "CC-BY-4.0", "CC0-1.0")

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
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


def normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFC", str(text))
    s = s.translate(_QUOTE_TABLE)
    s = _CTRL_RE.sub(" ", s)
    s = s.replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = _WS_RE.sub(" ", s).strip()
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    return s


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


def normalize_path(value: str) -> str:
    """Windows 경로 구분자를 '/' 로 통일한다. 드라이브 문자는 그대로 둔다."""
    s = str(value or "").strip().replace("\\", "/")
    s = re.sub(r"/{2,}", "/", s) if not s.startswith("//") else "//" + re.sub(r"/{2,}", "/", s[2:])
    return s


def sanitize_id(raw: str, fallback: str) -> str:
    s = unicodedata.normalize("NFC", str(raw or "")).strip()
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_.-")
    return s or fallback


def first_field(rec: dict, names: tuple[str, ...]) -> object:
    for name in names:
        if name in rec and rec[name] not in (None, ""):
            return rec[name]
    return ""


def load_records(path: Path) -> list[dict]:
    """JSONL 또는 헤더가 있는 TSV 를 읽는다. 형식 오류는 ValueError 로 알린다."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ValueError(f"입력을 읽을 수 없다: {path} ({exc})") from exc

    suffix = path.suffix.lower()
    records: list[dict] = []
    if suffix == ".jsonl":
        for lineno, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{lineno}: 깨진 JSON 줄 ({exc.msg})") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"{path.name}:{lineno}: JSON 객체가 아니다")
            obj["_line"] = lineno
            records.append(obj)
        return records

    if suffix == ".tsv":
        lines = raw.splitlines()
        if not lines:
            return []
        header = [c.strip().lower() for c in lines[0].split("\t")]
        if "text" not in header or ("audio" not in header and "wav" not in header and "path" not in header):
            raise ValueError(f"{path.name}: TSV 헤더에 text 와 audio 열이 필요하다")
        for lineno, line in enumerate(lines[1:], 2):
            if not line.strip():
                continue
            cols = line.split("\t")
            obj = {name: (cols[i] if i < len(cols) else "") for i, name in enumerate(header)}
            obj["_line"] = lineno
            records.append(obj)
        return records

    raise ValueError(f"입력은 .jsonl 또는 .tsv 여야 한다: {path}")


def parse_rows(inputs: list[Path], lang: str) -> tuple[list[dict], list[dict], list[dict], int]:
    """레코드를 정리해 (행, 라이선스 거부, 입력 오류, 뺀 take 수) 를 돌려준다."""
    rows: list[dict] = []
    rejected: list[dict] = []
    errors: list[dict] = []
    seen_ids: dict[str, tuple[int, str]] = {}
    seen_utts: set[str] = set()
    skipped_takes = 0
    seq = 0

    for path in inputs:
        records = load_records(path)
        for rec in records:
            seq += 1
            if is_rejected_take(rec):
                skipped_takes += 1
                continue
            line = rec.get("_line", "?")
            audio = normalize_path(str(first_field(rec, ("audio", "wav", "path", "file")) or ""))
            speaker = str(first_field(rec, ("speaker", "speaker_id", "spk")) or "").strip()
            text_raw = str(first_field(rec, ("text", "transcript")) or "")
            text = normalize_text(text_raw)
            raw_id = str(first_field(rec, ("prompt_id", "id", "utt_id")) or "").strip()
            pid = sanitize_id(raw_id, Path(audio).stem if audio else f"p{seq:04d}") if (raw_id or audio) else ""
            lic_raw = str(first_field(rec, ("license", "dataset_license")) or "")
            row_lang = str(first_field(rec, ("language", "lang")) or lang).strip().lower() or lang
            dur_raw = first_field(rec, ("duration_sec", "duration"))

            where = f"{path.name}:{line}"
            if not audio:
                errors.append({"where": where, "reason": "audio 필드 누락"})
                continue
            if not speaker:
                errors.append({"where": where, "reason": "speaker 필드 누락"})
                continue
            if not text:
                errors.append({"where": where, "reason": "text 필드 누락"})
                continue
            if not pid:
                errors.append({"where": where, "reason": "prompt_id 를 만들 수 없다"})
                continue
            if "|" in text or "|" in speaker:
                errors.append({"where": where, "reason": "GPT-SoVITS 리스트 구분자 '|' 가 text/speaker 에 있다"})
                continue
            if any(ch in text or ch in speaker for ch in ("\n", "\r")):
                errors.append({"where": where, "reason": "text/speaker 에 줄바꿈이 있다"})
                continue
            first_seq, first_text = seen_ids.setdefault(pid, (seq, text))
            if text != first_text:
                errors.append({"where": where, "reason": f"prompt_id 중복: {pid} (먼저 {first_seq}번째 행과 문장이 다르다)"})
                continue
            audio_path = (path.resolve().parent / audio).resolve()
            if not audio_path.is_file():
                errors.append({"where": where, "reason": f"녹음 파일이 없다: {audio}"})
                continue
            # GPT-SoVITS 전처리는 폴더를 빼고 파일 이름만 쓰므로 이름이 같으면 서로 덮어쓴다.
            utt = _WS_RE.sub("_", audio_path.stem)
            if utt in seen_utts:
                errors.append({"where": where, "reason": f"파일 이름이 겹친다: {audio}"})
                continue
            seen_utts.add(utt)

            dur: float | None = None
            if dur_raw not in ("", None):
                try:
                    dur = float(str(dur_raw).replace(",", "."))
                except ValueError:
                    errors.append({"where": where, "reason": f"duration_sec 를 숫자로 읽지 못했다: {dur_raw!r}"})
                    continue

            canonical = normalize_license(lic_raw)
            if canonical not in ALLOWED_LICENSES:
                rejected.append(
                    {
                        "where": where,
                        "prompt_id": pid,
                        "audio": audio,
                        "license": lic_raw,
                        "reason": license_rejection_reason(lic_raw),
                    }
                )
                continue

            rows.append(
                {
                    "prompt_id": pid,
                    "utt": utt,
                    "audio": audio,
                    "audio_path": audio_path.as_posix(),
                    "speaker": speaker,
                    "text": text,
                    "language": row_lang,
                    "duration_sec": dur,
                    "license": canonical,
                    "line": line,
                }
            )
    return rows, rejected, errors, skipped_takes


def split_dataset(rows: list[dict], val_ratio: float, seed: int, split_unit: str) -> tuple[list[dict], list[str]]:
    """데이터 누수가 없도록 그룹 단위로 train/val 을 결정적으로 나눈다.

    같은 정규화 문장과(화자 단위 분할이면) 같은 화자를 유니온-파인드로 묶은 뒤,
    seed 기반 해시 순서로 val 쪽 그룹을 고른다. 같은 문장이 train/val 에
    동시에 들어가지 않는다.
    """
    n = len(rows)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    first_by_text: dict[str, int] = {}
    first_by_speaker: dict[str, int] = {}
    for i, row in enumerate(rows):
        if row["text"] in first_by_text:
            union(i, first_by_text[row["text"]])
        else:
            first_by_text[row["text"]] = i
        if split_unit == "speaker":
            if row["speaker"] in first_by_speaker:
                union(i, first_by_speaker[row["speaker"]])
            else:
                first_by_speaker[row["speaker"]] = i

    components: dict[int, list[int]] = {}
    for i in range(n):
        components.setdefault(find(i), []).append(i)

    def comp_key(indices: list[int]) -> str:
        pid = min(rows[i]["prompt_id"] for i in indices)
        return hashlib.sha256(f"{seed}:{pid}".encode("utf-8")).hexdigest()

    ordered = sorted(components.values(), key=comp_key)
    speakers = sorted({r["speaker"] for r in rows})
    val_indices: set[int] = set()

    if len(ordered) >= 2 and val_ratio > 0:
        if split_unit == "utterance":
            total = n
            sizes = [len(comp) for comp in ordered]
        else:
            total = len(speakers)
            sizes = [len({rows[i]["speaker"] for i in comp}) for comp in ordered]
        target = min(max(1, int(round(total * val_ratio))), total - 1)
        taken = 0
        for comp, size in zip(ordered, sizes):
            if taken + size <= target:
                val_indices.update(comp)
                taken += size
        if not val_indices:
            # 목표 안에 들어가는 그룹이 없으면 가장 작은 그룹 하나만 val 로 둔다
            val_indices.update(ordered[sizes.index(min(sizes))])

    out = []
    for i, row in enumerate(rows):
        item = dict(row)
        item["split"] = "val" if i in val_indices else "train"
        out.append(item)
    return out, speakers


def find_leakage(rows: list[dict]) -> list[dict]:
    """같은 prompt_id 또는 같은 문장이 train/val 에 모두 있는지 검사한다."""
    leaks: list[dict] = []
    for field, code in (("prompt_id", "prompt_id_leak"), ("text", "text_leak")):
        seen: dict[str, dict[str, int]] = {}
        for row in rows:
            key = str(row[field])
            bucket = seen.setdefault(key, {"train": 0, "val": 0})
            bucket[row["split"]] = bucket.get(row["split"], 0) + 1
        for key, bucket in sorted(seen.items()):
            if bucket.get("train", 0) and bucket.get("val", 0):
                leaks.append(
                    {"code": code, "value": key, "train": bucket["train"], "val": bucket["val"]}
                )
    return leaks


def gpt_list_line(row: dict) -> str:
    return f"{row['audio_path']}|{row['speaker']}|{row['language']}|{row['text']}"


def cosyvoice_obj(row: dict) -> dict:
    return {
        "utt": row["utt"],
        "prompt_id": row["prompt_id"],
        "audio": row["audio"],
        "text": row["text"],
        "speaker": row["speaker"],
        "language": row["language"],
        "duration_sec": row["duration_sec"],
        "license": row["license"],
        "split": row["split"],
    }


def ordered_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: (0 if r["split"] == "train" else 1, r["prompt_id"]))


def to_jsonl(rows: list[dict]) -> str:
    lines = [json.dumps(cosyvoice_obj(r), ensure_ascii=False) for r in rows]
    return "\n".join(lines) + ("\n" if lines else "")


def to_gpt_list(rows: list[dict]) -> str:
    lines = [gpt_list_line(r) for r in rows]
    return "\n".join(lines) + ("\n" if lines else "")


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


def run_build(args: argparse.Namespace) -> int:
    inputs = [Path(p) for p in args.input]
    missing = [str(p) for p in inputs if not p.is_file()]
    if missing:
        print(f"오류: 입력 파일이 없다: {', '.join(missing)}", file=sys.stderr)
        return 2
    if args.val_ratio < 0 or args.val_ratio >= 1:
        print("오류: --val-ratio 는 0 이상 1 미만이어야 한다", file=sys.stderr)
        return 2
    if not args.gpt_sovits_list and not args.cosyvoice_jsonl and not args.split_dir:
        print("오류: 출력 경로(--gpt-sovits-list, --cosyvoice-jsonl, --split-dir) 중 하나가 필요하다", file=sys.stderr)
        return 2

    try:
        rows, rejected, errors, skipped_takes = parse_rows(inputs, args.lang)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    if errors:
        for err in errors:
            print(f"오류: {err['where']}: {err['reason']}", file=sys.stderr)
        return 2
    if not rows and not rejected:
        print("오류: 입력이 비어 있거나 유효한 샘플이 없다", file=sys.stderr)
        return 2

    if rejected:
        report = {
            "status": "REJECTED",
            "samples_total": len(rows) + len(rejected),
            "accepted": 0,
            "rejected": rejected,
            "errors": errors,
            "train": 0,
            "val": 0,
            "leaks": [],
        }
        if args.report:
            write_atomic(Path(args.report), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(
            f"BUILD: REJECTED rejected={len(rejected)} accepted={len(rows)} reason=license_gate",
            file=sys.stderr,
        )
        for item in rejected:
            print(
                f"- [{item['prompt_id']}] {item['where']}: {item['reason']} (license={item['license']!r})",
                file=sys.stderr,
            )
        return 1

    if args.split_unit == "speaker":
        speakers = {r["speaker"] for r in rows}
        if len(speakers) < 2:
            print("오류: --split-unit speaker 는 화자가 2명 이상이어야 한다", file=sys.stderr)
            return 2

    rows, _speakers = split_dataset(rows, args.val_ratio, args.seed, args.split_unit)
    if args.val_ratio > 0 and not any(row["split"] == "val" for row in rows):
        print(
            "오류: 문장·화자 겹침 없이 검증 세트를 만들 수 없다. 학습 전용이면 --val-ratio 0 을 지정한다.",
            file=sys.stderr,
        )
        return 2
    leaks = find_leakage(rows)
    if leaks:
        report = {
            "status": "LEAK",
            "samples_total": len(rows),
            "accepted": len(rows),
            "rejected": [],
            "errors": [],
            "train": sum(1 for r in rows if r["split"] == "train"),
            "val": sum(1 for r in rows if r["split"] == "val"),
            "leaks": leaks,
        }
        if args.report:
            write_atomic(Path(args.report), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(f"BUILD: LEAK leaks={len(leaks)}", file=sys.stderr)
        for leak in leaks:
            print(f"- [{leak['code']}] {leak['value']} (train={leak['train']}, val={leak['val']})", file=sys.stderr)
        return 1

    rows = ordered_rows(rows)
    targets: list[tuple[Path, str]] = []
    if args.gpt_sovits_list:
        targets.append((Path(args.gpt_sovits_list), to_gpt_list(rows)))
    if args.cosyvoice_jsonl:
        targets.append((Path(args.cosyvoice_jsonl), to_jsonl(rows)))
    if args.split_dir:
        split_dir = Path(args.split_dir)
        train_rows = [r for r in rows if r["split"] == "train"]
        val_rows = [r for r in rows if r["split"] == "val"]
        targets += [
            (split_dir / "gpt_sovits_train.list", to_gpt_list(train_rows)),
            (split_dir / "gpt_sovits_val.list", to_gpt_list(val_rows)),
            (split_dir / "cosyvoice_train.jsonl", to_jsonl(train_rows)),
            (split_dir / "cosyvoice_val.jsonl", to_jsonl(val_rows)),
        ]

    if not args.overwrite:
        existing = [str(p) for p, _ in targets if p.exists()]
        if existing:
            print(f"오류: 출력 파일이 이미 있다(덮어쓰려면 --overwrite): {', '.join(existing)}", file=sys.stderr)
            return 2

    for path, content in targets:
        write_atomic(path, content)

    train_n = sum(1 for r in rows if r["split"] == "train")
    val_n = len(rows) - train_n
    report = {
        "status": "OK",
        "samples_total": len(rows),
        "accepted": len(rows),
        "rejected": [],
        "skipped_takes": skipped_takes,
        "errors": [],
        "train": train_n,
        "val": val_n,
        "leaks": [],
    }
    if args.report:
        write_atomic(Path(args.report), json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    print(f"BUILD: OK samples={len(rows)} train={train_n} val={val_n} rejected=0 leaks=0 skipped_takes={skipped_takes}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="녹음 매니페스트 → GPT-SoVITS/CosyVoice 학습 매니페스트 변환")
    p.add_argument("--input", action="append", default=[], help="녹음 매니페스트(.jsonl/.tsv), 여러 번 가능")
    p.add_argument("--gpt-sovits-list", metavar="PATH", help="GPT-SoVITS 학습 리스트 출력 경로")
    p.add_argument("--cosyvoice-jsonl", metavar="PATH", help="CosyVoice/범용 JSONL 매니페스트 출력 경로")
    p.add_argument("--split-dir", metavar="DIR", help="train/val 별도 파일을 쓸 폴더")
    p.add_argument("--report", metavar="PATH", help="빌드 요약 JSON 리포트 경로")
    p.add_argument("--val-ratio", type=float, default=0.1, help="val 비율(기본 0.1)")
    p.add_argument("--seed", type=int, default=42, help="분할 시드(기본 42)")
    p.add_argument("--split-unit", choices=("utterance", "speaker"), default="utterance", help="분할 단위")
    p.add_argument("--lang", default="ko", help="언어 코드(기본 ko, GPT-SoVITS 공식 사전에 맞춘 소문자)")
    p.add_argument("--overwrite", action="store_true", help="기존 출력 파일 덮어쓰기")
    return p


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    args = build_parser().parse_args(argv)
    if not args.input:
        print("오류: --input PATH 가 하나 이상 필요하다", file=sys.stderr)
        return 2
    return run_build(args)


if __name__ == "__main__":
    sys.exit(main())
