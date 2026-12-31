# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=10"]
# ///
"""CLI runner wiring core.py + swappable llm_vendor.py.

Usage:
  uv run run.py --demo
  uv run run.py --vendor openrouter --task-id notepad_tabs --window 메모장 --step "Click + button"
  # vendor router: set LLM_BASE_URL and LLM_API_KEY from your PKCE OIDC login helper first
"""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
from typing import Any

from PIL import Image, ImageDraw

from core import (
    TokenBucket,
    Win32Backend,
    compute_diff_crop,
    crop_to_screen_xy,
    run_sequence,
)
from llm_vendor import build_vendor_client


class _MockBackend:
    """Offline mock desktop with a negative secondary monitor origin (-1920, 0)."""

    def __init__(self) -> None:
        self.origin = (-1920, 0)
        self.win_rect = [-1600, 100, -1000, 500]  # 600x400 on left monitor
        self.clicked: list[tuple[int, int]] = []
        self.step_count = 0
        self.stale_step1 = False

    def list_taskbar_windows(self) -> list[dict[str, Any]]:
        return [{"hwnd": 1, "title": "MockNotepad", "rect": list(self.win_rect)}]

    def _frame(self, tag: int) -> Image.Image:
        img = Image.new("RGB", (600, 400), (240, 240, 240))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, 100 + tag * 30, 80], fill=(20 + tag * 60, 120, 200))
        return img

    def grab_virtual_screen(self) -> tuple[Image.Image, tuple[int, int]]:
        img = Image.new("RGB", (1920, 1080), (30, 30, 30))
        draw = ImageDraw.Draw(img)
        draw.rectangle([320, 100, 420, 180], fill=(200, 80, 80))
        return img, self.origin

    def grab_window_region(self, _rect: list[int]) -> Image.Image:
        return self._frame(self.step_count)

    def click_screen(self, x: int, y: int) -> None:
        self.clicked.append((x, y))
        if not (self.stale_step1 and self.step_count == 1):
            self.step_count += 1


class _MockVLM:
    def __init__(self) -> None:
        self.calls: list[bool] = []

    def ask_click(self, goal: str, crop_img: Image.Image, offset: tuple[int, int], windows: list[dict[str, Any]], enable_thinking: bool = False) -> dict[str, Any]:
        self.calls.append(enable_thinking)
        # Return normalized 0..1000 coords inside the cropped target window (600x400)
        return {"xy": [500, 250], "normalized": True}


def run_demo() -> int:
    # 1) TokenBucket sanity
    bucket = TokenBucket(rpm=38.0, capacity=4.0)
    assert bucket.acquire(timeout=0.1) is True

    # 2) Negative virtual desktop diff + offset restoration
    base = Image.new("RGB", (200, 100), (0, 0, 0))
    changed = base.copy()
    ImageDraw.Draw(changed).rectangle([50, 20, 70, 40], fill=(255, 255, 255))
    assert compute_diff_crop(base, base, base_origin=(-1920, 0)) is None
    res = compute_diff_crop(base, changed, base_origin=(-1920, 0), pad=10)
    assert res is not None
    crop_img, offset = res
    assert offset == (-1920 + 40, 10)
    assert crop_to_screen_xy([10, 10], offset, crop_img.size) == (-1870, 20)
    assert crop_to_screen_xy([500, 500], (-1920, 0), (200, 100), normalized_1000=True) == (-1820, 50)

    # 3) Multi-step learn -> 0-LLM cache hit -> partial stale retry (thinking=True)
    with tempfile.TemporaryDirectory() as tmp:
        policy = Path(tmp) / "policy.json"
        mock_vlm = _MockVLM()

        # Run 1: learns 2 steps (thinking=False)
        b1 = _MockBackend()
        s1 = run_sequence(
            b1, policy, "t1", "MockNotepad", ["step A", "step B"], lambda: mock_vlm, wait_sec_default=0.0
        )
        assert s1 == {"cache_hits": 0, "llm_calls": 2, "stale_retries": 0}, s1
        assert mock_vlm.calls == [False, False]

        # Run 2: pure cache hit (0 LLM calls)
        b2 = _MockBackend()
        s2 = run_sequence(
            b2, policy, "t1", "MockNotepad", ["step A", "step B"], lambda: mock_vlm, wait_sec_default=0.0
        )
        assert s2 == {"cache_hits": 2, "llm_calls": 0, "stale_retries": 0}, s2

        # Run 3: step 0 hits cache, step 1 goes stale -> only step 1 re-learns with thinking=True
        # Because stale retry intentionally produces no diff, core.py now aborts instead of saving bad policy!
        b3 = _MockBackend()
        b3.stale_step1 = True
        try:
            run_sequence(
                b3, policy, "t1", "MockNotepad", ["step A", "step B"], lambda: mock_vlm, wait_sec_default=0.0
            )
            raise AssertionError("expected RuntimeError when click produces no window diff")
        except RuntimeError as exc:
            assert "no window diff" in str(exc), exc
        assert mock_vlm.calls == [False, False, True], mock_vlm.calls

    print("[demo] PASS: TokenBucket, negative-origin diff+offset, cache-hit(0 LLM), partial stale retry(thinking=True)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="Run offline self-test")
    parser.add_argument("--vendor", choices=["nim", "router", "openrouter"], default="nim")
    parser.add_argument("--policy", type=Path, default=Path("policy.json"))
    parser.add_argument("--task-id", default="demo_task")
    parser.add_argument("--window", default="메모장")
    parser.add_argument("--step", action="append", default=[])
    args = parser.parse_args()

    if args.demo:
        return run_demo()
    if not args.step:
        parser.error("provide at least one --step goal (or use --demo)")

    backend = Win32Backend()
    stats = run_sequence(
        backend=backend,
        policy_path=args.policy,
        task_id=args.task_id,
        window_keyword=args.window,
        step_goals=args.step,
        client_factory=lambda: build_vendor_client(args.vendor),
    )
    print(f"[done] stats={stats} policy={args.policy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
