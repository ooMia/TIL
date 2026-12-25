#!/usr/bin/env python3
"""Windows Docker Desktop 설정 파일(settings-store.json + .wslconfig)을 안전하게 패치한다.

Python 표준 라이브러리만 쓴다. 기본은 dry-run(쓰기 없음)이고, --apply 를 줬을 때만 쓴다.

하는 일
  1. settings-store.json(또는 --settings-path 로 지정한 파일):
     - --patch-json 의 최상위 키와 --target-dir 로 지정한 경로 키(기본 CustomWslDistroDir,
       --target-key DataFolder 면 DataFolder)만 병합한다.
     - 기존 키와 기존 값은 보존한다. 키 대소문자는 무시해 비교하므로 구버전 settings.json 의
       camelCase 키(dataFolder 등)와 새 settings-store.json 의 PascalCase 키가 섞여도
       중복 키를 만들지 않고 기존 키 이름을 유지한 채 값만 바꾼다.
     - 쓰기 전에 <파일>.bak.<YYYYMMDD-HHMMSS> 백업을 만든다.
     - UTF-8(BOM 없음)으로 쓴다. Docker Desktop 은 BOM 이 있는 설정 파일에서 시작에 실패한
       사례가 있었고(4.93.0 릴리스 노트에서 수정), PowerShell 5.1 의 UTF8 인코딩은 BOM 을 붙인다.
  2. .wslconfig:
     - [wsl2] memory/swap, [experimental] autoMemoryReclaim 만 갱신한다.
     - 주석·다른 섹션·다른 키는 그대로 둔다. 파일이 없으면 만든다.
     - 값을 바꾸면 Docker Desktop 종료 후 `wsl --shutdown` 이 필요하다(Microsoft Learn).

안전장치
  - --target-dir 는 드라이브 문자가 있는 절대 Windows 경로만 허용한다(예: D:\\Docker).
    상대 경로, 드라이브 없는 경로, UNC(\\\\server\\share), 드라이브 루트(D:\\),
    '..' 경로 요소, <DRIVE> 같은 플레이스홀더, 사용할 수 없는 문자를 거부한다.
  - settings-store.json 이 없으면 만들지 않고 오류로 멈춘다. Docker Desktop 을 한 번 실행해
    파일이 생겼는지, 구버전(4.34 이하)이면 settings.json 인지 --settings-path 로 확인한다.
  - 변경할 항목이 없으면 실행을 거부한다.
  - 2회 실행해도 두 번째에는 변경 없음으로 끝나고 파일·백업을 건드리지 않는다(멱등).

옵션 예
  python apply_docker_config.py --patch-json ../templates/settings-patch.example.json \\
      --target-dir "D:\\Docker" --memory-gb 16 --swap-gb 4 --auto-memory-reclaim gradual
  python apply_docker_config.py ... --apply

지원 OS
  Windows 11(Docker Desktop). 다른 OS 에서는 인자만 확인하고, 파일을 읽거나 쓰기 전에 멈춘다.
  환경변수 DWC_PLATFORM_OVERRIDE(win32·linux·darwin)는 테스트가 OS 판정을 주입하는 경계다.
  실제 설정을 바꿀 때는 쓰지 않는다.

종료 코드
  0 정상(변경 없음 포함)
  2 입력·검증 오류(잘못된 경로, 잘못된 수치, 파일 없음, JSON 오류, 변경 항목 없음)
  3 비지원 OS, 파일 쓰기·백업 오류(stderr 문구로 구분한다)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

EXIT_OK = 0
EXIT_INPUT = 2
EXIT_IO = 3
EXIT_UNSUPPORTED_OS = 3

SUPPORTED_PLATFORM = "win32"
PLATFORM_OVERRIDE_ENV = "DWC_PLATFORM_OVERRIDE"
PLATFORM_OVERRIDE_CHOICES = ("win32", "linux", "darwin")

TARGET_KEY_CHOICES = ("CustomWslDistroDir", "DataFolder")
AUTO_RECLAIM_CHOICES = ("disabled", "gradual", "dropCache")

# settings-store.json 안에서 경로를 담는 키(대소문자 무시). patch JSON 에 들어오면 같은 검증을 한다.
PATH_KEYS_LOWER = {
    "customwsldistrodir": "CustomWslDistroDir",
    "datafolder": "DataFolder",
}

NOTHING_TO_CHANGE = (
    "변경할 항목이 없다: --patch-json, --target-dir, --memory-gb, --swap-gb, "
    "--auto-memory-reclaim 중 하나 이상을 지정한다."
)

DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
BAD_PATH_CHARS_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")


class InputError(Exception):
    """사용자 입력 검증 실패(종료 코드 2)."""


class WriteError(Exception):
    """파일 백업·쓰기 실패(종료 코드 3)."""


def detect_platform() -> str:
    """sys.platform 을 돌려준다. 테스트가 DWC_PLATFORM_OVERRIDE 를 주입했으면 그 값을 쓴다.

    허용하지 않는 값은 무시하지 않고 InputError 로 거부한다.
    """
    override = os.environ.get(PLATFORM_OVERRIDE_ENV)
    if not override:
        return sys.platform
    if override not in PLATFORM_OVERRIDE_CHOICES:
        raise InputError(f"{PLATFORM_OVERRIDE_ENV}: {', '.join(PLATFORM_OVERRIDE_CHOICES)} 중 하나여야 한다")
    return override


def default_settings_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Docker" / "settings-store.json"
    return Path.home() / "AppData" / "Roaming" / "Docker" / "settings-store.json"


def default_wslconfig_path() -> Path:
    profile = os.environ.get("USERPROFILE")
    if profile:
        return Path(profile) / ".wslconfig"
    return Path.home() / ".wslconfig"


def validate_target_dir(value: str, option_name: str = "--target-dir") -> str:
    """드라이브가 있는 절대 Windows 폴더 경로만 통과시키고 D:\\Folder 형태로 정규화한다."""
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{option_name}: 빈 경로는 쓸 수 없다. 예: D:\\Docker")
    raw = value.strip()
    if "<" in raw or ">" in raw:
        raise InputError(f"{option_name}: 플레이스홀더(<DRIVE> 등)는 실제 드라이브로 바꿔야 한다: {value!r}")
    if not DRIVE_RE.match(raw):
        raise InputError(
            f"{option_name}: 드라이브 문자가 있는 절대 Windows 경로여야 한다(예: D:\\Docker): {value!r}"
        )
    drive = raw[0].upper() + ":"
    rest = raw[2:]
    parts = [p for p in re.split(r"[\\/]+", rest) if p]
    if not parts:
        raise InputError(f"{option_name}: 드라이브 루트는 대상으로 쓸 수 없다: {value!r}")
    if any(p in (".", "..") for p in parts):
        raise InputError(f"{option_name}: 상대 경로 요소(. 또는 ..)는 쓸 수 없다: {value!r}")
    for part in parts:
        bad = BAD_PATH_CHARS_RE.search(part)
        if bad:
            raise InputError(f"{option_name}: 경로에 쓸 수 없는 문자가 있다({bad.group(0)!r}): {value!r}")
        if part.endswith((".", " ")):
            raise InputError(f"{option_name}: 폴더 이름은 '.' 이나 공백으로 끝날 수 없다: {value!r}")
    return drive + "\\" + "\\".join(parts)


def parse_gb(value: str, option_name: str, *, allow_zero: bool) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"{option_name}: 숫자가 아니다: {value!r}") from exc
    if not math.isfinite(number):
        raise InputError(f"{option_name}: 유한한 숫자여야 한다: {value!r}")
    if number < 0 or (number == 0 and not allow_zero):
        raise InputError(
            f"{option_name}: {'0 이상' if allow_zero else '0보다 큰'} 값이어야 한다: {value!r}"
        )
    if number > 1024:
        raise InputError(f"{option_name}: 1024GB 이하여야 한다: {value!r}")
    return number


def format_gb(number: float) -> str:
    if number == 0:
        return "0"
    if number == int(number):
        return f"{int(number)}GB"
    return f"{number:g}GB"


def values_equal(a, b) -> bool:
    # JSON true 와 1 을 같다고 보지 않는다.
    if type(a) is not type(b):
        return False
    return a == b


def read_json_object(path: Path, label: str) -> dict:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"{label} 파일을 읽지 못했다: {path}: {exc}") from exc
    try:
        data = json.loads(text) if text.strip() else None
    except json.JSONDecodeError as exc:
        raise InputError(f"{label} 이 JSON 이 아니다: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InputError(f"{label} 의 최상위 값은 JSON 객체여야 한다: {path}")
    return data


def load_patch(path: Path) -> dict:
    data = read_json_object(path, "--patch-json")
    validated: dict = {}
    for key, value in data.items():
        if not isinstance(key, str) or not key:
            raise InputError("--patch-json: 키는 비어 있지 않은 문자열이어야 한다")
        canonical = PATH_KEYS_LOWER.get(key.lower())
        if canonical:
            if not isinstance(value, str):
                raise InputError(f"--patch-json: {key} 값은 문자열이어야 한다")
            if value != "":
                validate_target_dir(value, f"--patch-json[{key}]")
        validated[key] = value
    return validated


def merge_settings(existing: dict, requested: dict) -> tuple[list[tuple[str, object, object, str]], dict]:
    """requested 키만 기존 dict 에 병합한다. 반환: 변경 목록(키, 이전값, 새값, 상태), 병합된 dict.

    상태: 'same' | 'changed' | 'added'. 기존 키와 대소문자만 다른 요청 키는 기존 키 이름을 유지한다.
    """
    merged = dict(existing)
    lower_to_actual = {k.lower(): k for k in existing}
    changes: list[tuple[str, object, object, str]] = []
    for key, value in requested.items():
        actual = lower_to_actual.get(key.lower())
        if actual is not None:
            old = merged[actual]
            if values_equal(old, value):
                changes.append((actual, old, value, "same"))
            else:
                merged[actual] = value
                changes.append((actual, old, value, "changed"))
        else:
            merged[key] = value
            lower_to_actual[key.lower()] = key
            changes.append((key, None, value, "added"))
    return changes, merged


def find_section(lines: list[str], section: str) -> tuple[int, int] | None:
    """[section] 헤더의 (헤더 줄 인덱스, 섹션 끝(다음 헤더 인덱스 또는 len)). 없으면 None."""
    target = section.lower()
    start = None
    for i, line in enumerate(lines):
        m = SECTION_RE.match(line)
        if not m:
            continue
        if start is not None:
            return start, i
        if m.group(1).strip().lower() == target:
            start = i
    if start is not None:
        return start, len(lines)
    return None


def set_ini_value(lines: list[str], section: str, key: str, value: str) -> tuple[str | None, str, bool]:
    """lines 를 제자리에서 바꾼다. 반환: (이전값 또는 None, 새값, 바뀜 여부)."""
    bounds = find_section(lines, section)
    if bounds is None:
        if lines and lines[-1].strip() != "":
            lines.append("")
        lines.append(f"[{section}]")
        lines.append(f"{key}={value}")
        return None, value, True

    start, end = bounds
    for i in range(start + 1, end):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if "=" not in stripped:
            continue
        existing_key, existing_value = stripped.split("=", 1)
        if existing_key.strip().lower() != key.lower():
            continue
        old_value = existing_value.strip()
        if old_value == value:
            return old_value, value, False
        lines[i] = f"{existing_key.strip()}={value}"
        return old_value, value, True

    # 섹션 안에 키가 없다: 섹션 끝의 빈 줄·주석 앞에 끼워 넣는다.
    insert_at = end
    while insert_at - 1 > start:
        prev = lines[insert_at - 1].strip()
        if prev == "":
            insert_at -= 1
        else:
            break
    lines.insert(insert_at, f"{key}={value}")
    return None, value, True


def compute_wslconfig(
    original_text: str,
    updates: list[tuple[str, str, str]],
) -> tuple[list[tuple[str, str, str | None, str, bool]], str]:
    """updates: (섹션, 키, 값). 반환: (변경 목록(섹션, 키, 이전값, 새값, 바뀜), 새 텍스트)."""
    lines = original_text.splitlines() if original_text else []
    results: list[tuple[str, str, str | None, str, bool]] = []
    for section, key, value in updates:
        old, new, changed = set_ini_value(lines, section, key, value)
        results.append((section, key, old, new, changed))
    new_text = "\n".join(lines) + "\n" if lines else ""
    return results, new_text


def timestamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def make_backup(path: Path) -> Path:
    stamp = timestamp()
    candidate = path.with_name(f"{path.name}.bak.{stamp}")
    suffix = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.bak.{stamp}-{suffix}")
        suffix += 1
    try:
        shutil.copy2(path, candidate)
    except OSError as exc:
        raise WriteError(f"백업을 만들지 못했다: {path} -> {candidate}: {exc}") from exc
    return candidate


def write_text_atomic(path: Path, content: str) -> None:
    parent = path.parent
    if not parent.is_dir():
        raise WriteError(f"대상 폴더가 없다: {parent}")
    tmp_path = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=str(parent))
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
        tmp_path = None
    except OSError as exc:
        raise WriteError(f"파일을 쓰지 못했다: {path}: {exc}") from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def format_value(value: object) -> str:
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="apply_docker_config.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Windows Docker Desktop 의 settings-store.json 과 .wslconfig 를 안전하게 패치한다. "
            "기본은 dry-run 이며 --apply 로만 쓴다."
        ),
        epilog=(
            "예:\n"
            "  python apply_docker_config.py --patch-json templates/settings-patch.example.json \\\n"
            "      --target-dir \"D:\\\\Docker\" --memory-gb 16 --swap-gb 4 --auto-memory-reclaim gradual\n"
            "  ... --apply 로 실제 쓰기\n"
            "종료 코드: 0 정상, 2 입력·검증 오류, 3 파일 백업·쓰기 오류"
        ),
    )
    parser.add_argument(
        "--settings-path",
        type=Path,
        default=None,
        help="settings-store.json 경로(기본: %%APPDATA%%\\Docker\\settings-store.json)",
    )
    parser.add_argument(
        "--wslconfig-path",
        type=Path,
        default=None,
        help=".wslconfig 경로(기본: %%USERPROFILE%%\\.wslconfig)",
    )
    parser.add_argument(
        "--patch-json",
        type=Path,
        default=None,
        help="settings-store.json 에 병합할 최상위 키의 JSON 파일(예: templates/settings-patch.example.json)",
    )
    parser.add_argument(
        "--target-dir",
        default=None,
        help="디스크 이미지 루트 폴더(절대 Windows 경로, 예: D:\\Docker). --target-key 로 지정한 키에 쓴다",
    )
    parser.add_argument(
        "--target-key",
        choices=TARGET_KEY_CHOICES,
        default="CustomWslDistroDir",
        help=(
            "--target-dir 를 기록할 키. 기본 CustomWslDistroDir(WSL 2 백엔드), "
            "DataFolder 는 Hyper-V·구형 VM 데이터 폴더"
        ),
    )
    parser.add_argument("--memory-gb", default=None, help=".wslconfig [wsl2] memory 값(GB, 0보다 큼)")
    parser.add_argument(
        "--swap-gb", default=None, help=".wslconfig [wsl2] swap 값(GB, 0 이면 swap 비활성화)"
    )
    parser.add_argument(
        "--auto-memory-reclaim",
        choices=AUTO_RECLAIM_CHOICES,
        default=None,
        help=".wslconfig [experimental] autoMemoryReclaim 값(권장: gradual)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="실제로 백업하고 쓴다(기본은 dry-run)")
    mode.add_argument("--dry-run", action="store_true", help="dry-run(기본값)을 명시한다")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    settings_path: Path = args.settings_path if args.settings_path is not None else default_settings_path()
    wslconfig_path: Path = args.wslconfig_path if args.wslconfig_path is not None else default_wslconfig_path()

    try:
        target_dir = validate_target_dir(args.target_dir) if args.target_dir is not None else None
        memory_gb = parse_gb(args.memory_gb, "--memory-gb", allow_zero=False) if args.memory_gb is not None else None
        swap_gb = parse_gb(args.swap_gb, "--swap-gb", allow_zero=True) if args.swap_gb is not None else None
        # 인자만 보고 알 수 있는 오류(2)는 여기까지다. 아래부터 파일을 읽으므로 그 전에 OS 를 확인한다.
        if (args.patch_json, target_dir, memory_gb, swap_gb, args.auto_memory_reclaim) == (None,) * 5:
            raise InputError(NOTHING_TO_CHANGE)
        platform_name = detect_platform()
        if platform_name != SUPPORTED_PLATFORM:
            print(
                f"오류: 지원하지 않는 OS다: {platform_name}\n"
                "지원 OS: Windows 11(Docker Desktop). Docker Desktop 을 쓰는 Windows PC 의 "
                "PowerShell 7 이나 Windows PowerShell 에서 다시 실행한다.",
                file=sys.stderr,
            )
            return EXIT_UNSUPPORTED_OS
        patch = load_patch(args.patch_json) if args.patch_json is not None else None

        settings_requested: dict = dict(patch) if patch else {}
        if target_dir is not None:
            # patch 에 같은 키(대소문자 무시)가 있으면 --target-dir 로 덮어쓴다.
            for key in list(settings_requested):
                if key.lower() == args.target_key.lower():
                    del settings_requested[key]
            settings_requested[args.target_key] = target_dir

        wsl_updates: list[tuple[str, str, str]] = []
        if memory_gb is not None:
            wsl_updates.append(("wsl2", "memory", format_gb(memory_gb)))
        if swap_gb is not None:
            wsl_updates.append(("wsl2", "swap", format_gb(swap_gb)))
        if args.auto_memory_reclaim is not None:
            wsl_updates.append(("experimental", "autoMemoryReclaim", args.auto_memory_reclaim))

        if not settings_requested and not wsl_updates:
            raise InputError(NOTHING_TO_CHANGE)

        # --- 계획 단계(쓰기 없음) ---
        settings_plan = None
        if settings_requested:
            if not settings_path.is_file():
                raise InputError(
                    f"settings 파일이 없다: {settings_path}\n"
                    "  Docker Desktop 을 한 번 실행해 settings-store.json 이 생겼는지 확인하고, "
                    "4.34 이하 버전이면 --settings-path 로 settings.json 을 지정한다."
                )
            existing = read_json_object(settings_path, "settings 파일")
            changes, merged = merge_settings(existing, settings_requested)
            changed_any = any(state != "same" for _, _, _, state in changes)
            new_text = json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
            settings_plan = {
                "path": settings_path,
                "changes": changes,
                "changed": changed_any,
                "new_text": new_text,
            }

        wsl_plan = None
        if wsl_updates:
            wsl_existed = wslconfig_path.is_file()
            if wsl_existed:
                try:
                    original_text = wslconfig_path.read_text(encoding="utf-8-sig")
                except OSError as exc:
                    raise InputError(f".wslconfig 를 읽지 못했다: {wslconfig_path}: {exc}") from exc
            else:
                original_text = ""
            results, new_wsl_text = compute_wslconfig(original_text, wsl_updates)
            changed_any = any(changed for *_, changed in results)
            wsl_plan = {
                "path": wslconfig_path,
                "existed": wsl_existed,
                "results": results,
                "changed": changed_any,
                "new_text": new_wsl_text,
            }
    except InputError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return EXIT_INPUT

    apply_mode = bool(args.apply)
    print(f"모드: {'APPLY (백업 후 쓰기)' if apply_mode else 'DRY-RUN (쓰기 없음)'}")

    any_change = False
    if settings_plan is not None:
        any_change = any_change or settings_plan["changed"]
        print(f"[settings-store] {settings_plan['path']}")
        for key, old, new, state in settings_plan["changes"]:
            if state == "same":
                print(f"  = {key} = {format_value(new)} (변경 없음)")
            elif state == "added":
                print(f"  + {key} = {format_value(new)} (새 키)")
            else:
                print(f"  ~ {key}: {format_value(old)} -> {format_value(new)}")
        if not settings_plan["changed"]:
            print("  변경 없음")
        else:
            print("  주의: Docker Desktop 이 실행 중이면 종료할 때 설정 파일을 덮어쓸 수 있다. 먼저 완전히 종료한다.")

    if wsl_plan is not None:
        any_change = any_change or wsl_plan["changed"]
        state_label = "기존 파일" if wsl_plan["existed"] else "새로 만듦"
        print(f"[.wslconfig] {wsl_plan['path']} ({state_label})")
        for section, key, old, new, changed in wsl_plan["results"]:
            if not changed:
                print(f"  = [{section}] {key} = {new} (변경 없음)")
            elif old is None:
                print(f"  + [{section}] {key} = {new} (새 키)")
            else:
                print(f"  ~ [{section}] {key}: {old} -> {new}")
        if not wsl_plan["changed"]:
            print("  변경 없음")

    if not any_change:
        print("결과: 변경 없음 (파일과 백업을 건드리지 않았다)")
        return EXIT_OK

    if not apply_mode:
        print("결과: DRY-RUN — 파일을 쓰지 않았다. 실제 적용은 --apply 를 붙여 다시 실행한다.")
        if (settings_plan is not None and settings_plan["changed"]) or (
            wsl_plan is not None and wsl_plan["changed"] and wsl_plan["existed"]
        ):
            print("  변경되는 기존 파일은 <파일>.bak.<YYYYMMDD-HHMMSS> 로 먼저 백업된다.")
        return EXIT_OK

    # --- 쓰기 단계 ---
    try:
        if settings_plan is not None and settings_plan["changed"]:
            backup = make_backup(settings_plan["path"])
            print(f"백업: {backup}")
            write_text_atomic(settings_plan["path"], settings_plan["new_text"])
            print(f"쓰기 완료: {settings_plan['path']}")
        if wsl_plan is not None and wsl_plan["changed"]:
            if wsl_plan["existed"]:
                backup = make_backup(wsl_plan["path"])
                print(f"백업: {backup}")
            write_text_atomic(wsl_plan["path"], wsl_plan["new_text"])
            print(f"쓰기 완료: {wsl_plan['path']}")
    except WriteError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return EXIT_IO

    print(
        "다음: Docker Desktop 을 완전히 종료하고 `wsl --shutdown` 후 다시 시작한다"
        "(.wslconfig 변경 반영에는 WSL VM 재시작이 필요하다)."
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
