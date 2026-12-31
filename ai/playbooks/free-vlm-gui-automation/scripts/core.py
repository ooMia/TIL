"""Windows UI automation core — zero LLM vendor dependencies.

Features:
- Multi-monitor virtual desktop bounds (SM_XVIRTUALSCREEN / SM_YVIRTUALSCREEN)
- Taskbar standard window predicate (WS_EX_APPWINDOW / GW_OWNER / WS_EX_TOOLWINDOW / DWM cloaked)
- Diff crop with desktop offset (x0, y0) restoration (supports negative multi-monitor coords)
- Thread-safe monotonic TokenBucket rate limiter
- Multi-step policy.json v2 runner: 2nd run = 0 LLM calls, partial step re-learning on stale step
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import io
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Protocol

from PIL import Image, ImageChops

IS_WINDOWS = sys.platform == "win32"

# Win32 constants
GWL_EXSTYLE = -20
GW_OWNER = 4
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
DWMWA_CLOAKED = 14
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


class VLMClient(Protocol):
    """Minimal vendor-neutral interface required by core.run_sequence()."""

    def ask_click(
        self,
        goal: str,
        crop_img: Image.Image,
        offset: tuple[int, int],
        windows: list[dict[str, Any]],
        enable_thinking: bool = False,
    ) -> dict[str, Any]: ...


class TokenBucket:
    """Thread-safe token bucket limiter using time.monotonic()."""

    def __init__(self, rpm: float = 38.0, capacity: float = 4.0) -> None:
        if rpm <= 0:
            raise ValueError("rpm must be > 0")
        if capacity <= 0:
            raise ValueError("capacity must be > 0")
        self.rate = rpm / 60.0
        self.capacity = float(capacity)
        self.tokens = self.capacity
        self.updated_at = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self.updated_at)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.updated_at = now

    def acquire(self, cost: float = 1.0, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            with self._lock:
                now = time.monotonic()
                self._refill(now)
                if self.tokens >= cost:
                    self.tokens -= cost
                    return True
                wait_sec = (cost - self.tokens) / self.rate
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                wait_sec = min(wait_sec, remaining)
            time.sleep(wait_sec)


def compute_diff_crop(
    prev_img: Image.Image | None,
    curr_img: Image.Image,
    base_origin: tuple[int, int] = (0, 0),
    pad: int = 16,
    threshold: int = 18,
) -> tuple[Image.Image, tuple[int, int]] | None:
    """Return (cropped_image, (desktop_x0, desktop_y0)) for changed pixels, or None if unchanged."""
    w, h = curr_img.size
    ox, oy = base_origin
    if prev_img is None or prev_img.size != curr_img.size:
        return curr_img, (ox, oy)
    diff = ImageChops.difference(prev_img.convert("RGB"), curr_img.convert("RGB")).convert("L")
    mask = diff.point(lambda px: 255 if px > threshold else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return None
    lx0 = max(0, bbox[0] - pad)
    ly0 = max(0, bbox[1] - pad)
    lx1 = min(w, bbox[2] + pad)
    ly1 = min(h, bbox[3] + pad)
    return curr_img.crop((lx0, ly0, lx1, ly1)), (ox + lx0, oy + ly0)


def crop_to_screen_xy(
    crop_xy: list[int] | tuple[int, int],
    offset: tuple[int, int],
    crop_size: tuple[int, int],
    normalized_1000: bool = False,
) -> tuple[int, int]:
    """Map crop-local coordinates back to Win32 virtual desktop coordinates (supports negatives)."""
    x0, y0 = offset
    cw, ch = crop_size
    cx, cy = crop_xy
    if normalized_1000:
        cx = round(cx * cw / 1000)
        cy = round(cy * ch / 1000)
    return int(x0) + int(cx), int(y0) + int(cy)


def encode_jpeg_data_url(img: Image.Image, quality: int = 85) -> str:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def load_policies(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_policies(path: Path, policies: dict[str, Any]) -> None:
    path.write_text(json.dumps(policies, ensure_ascii=False, indent=2), encoding="utf-8")


class Win32Backend:
    """Real Windows 11 Win32 + Pillow desktop backend."""

    def __init__(self) -> None:
        if not IS_WINDOWS:
            raise RuntimeError("Win32Backend requires Windows")
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor V2
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
        self.user32 = ctypes.windll.user32
        self.dwmapi = ctypes.windll.dwmapi
        from PIL import ImageGrab

        self._grab = ImageGrab.grab

    def get_virtual_screen_rect(self) -> tuple[int, int, int, int]:
        vx0 = int(self.user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        vy0 = int(self.user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        vw = int(self.user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        vh = int(self.user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        return vx0, vy0, vw, vh

    def grab_virtual_screen(self) -> tuple[Image.Image, tuple[int, int]]:
        vx0, vy0, vw, vh = self.get_virtual_screen_rect()
        img = self._grab(bbox=(vx0, vy0, vx0 + vw, vy0 + vh), all_screens=True)
        return img, (vx0, vy0)

    def grab_window_region(self, rect: list[int]) -> Image.Image:
        vx0, vy0, vw, vh = self.get_virtual_screen_rect()
        left = max(vx0, int(rect[0]))
        top = max(vy0, int(rect[1]))
        right = min(vx0 + vw, int(rect[2]))
        bottom = min(vy0 + vh, int(rect[3]))
        return self._grab(bbox=(left, top, right, bottom), all_screens=True)

    def list_taskbar_windows(self) -> list[dict[str, Any]]:
        windows: list[dict[str, Any]] = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd: int, _lparam: int) -> bool:
            if not self.user32.IsWindowVisible(hwnd):
                return True
            if self.user32.GetWindow(hwnd, GW_OWNER):
                return True
            cloaked = wintypes.DWORD(0)
            self.dwmapi.DwmGetWindowAttribute(
                hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
            )
            if cloaked.value:
                return True
            ex_style = self.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if (ex_style & WS_EX_TOOLWINDOW) and not (ex_style & WS_EX_APPWINDOW):
                return True
            length = self.user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            self.user32.GetWindowTextW(hwnd, buf, length + 1)
            rect = wintypes.RECT()
            if not self.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            if rect.right <= rect.left or rect.bottom <= rect.top:
                return True
            windows.append(
                {
                    "hwnd": int(hwnd),
                    "title": buf.value,
                    "rect": [rect.left, rect.top, rect.right, rect.bottom],
                }
            )
            return True

        self.user32.EnumWindows(enum_proc(callback), 0)
        return windows

    def click_screen(self, x: int, y: int) -> None:
        self.user32.SetCursorPos(int(x), int(y))
        self.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        self.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def find_window_by_keyword(windows: list[dict[str, Any]], keyword: str) -> dict[str, Any] | None:
    kw = keyword.lower()
    for win in windows:
        if kw in win["title"].lower():
            return win
    return None


def run_sequence(
    backend: Any,
    policy_path: Path,
    task_id: str,
    window_keyword: str,
    step_goals: list[str],
    client_factory: Callable[[], VLMClient],
    wait_sec_default: float = 0.35,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Execute steps with zero LLM calls on cache hits; re-learn only stale/missing steps."""
    policies = load_policies(policy_path)
    entry = policies.setdefault(
        task_id,
        {"version": 2, "window_keyword": window_keyword, "steps": []},
    )
    saved_steps: list[dict[str, Any]] = entry["steps"]
    client: VLMClient | None = None
    prev_full: Image.Image | None = None
    stats = {"cache_hits": 0, "llm_calls": 0, "stale_retries": 0}

    for idx, goal in enumerate(step_goals):
        windows = backend.list_taskbar_windows()
        win = find_window_by_keyword(windows, window_keyword)
        if not win:
            raise RuntimeError(f"step {idx}: window not found for keyword={window_keyword!r}")
        left, top, right, bottom = win["rect"]
        w, h = right - left, bottom - top
        cached = saved_steps[idx] if idx < len(saved_steps) else None

        # 1) Cache hit path — zero LLM calls
        if cached and cached.get("goal") == goal:
            abs_x = left + round(float(cached["rx"]) * w)
            abs_y = top + round(float(cached["ry"]) * h)
            wait_sec = float(cached.get("wait_sec", wait_sec_default))
            expect_diff = bool(cached.get("expect_diff", True))
            before_win = backend.grab_window_region(win["rect"])
            backend.click_screen(abs_x, abs_y)
            time.sleep(wait_sec)
            after_win = backend.grab_window_region(win["rect"])
            changed = compute_diff_crop(before_win, after_win) is not None
            if changed == expect_diff:
                stats["cache_hits"] += 1
                log(f"[CACHE HIT] step {idx} -> ({abs_x}, {abs_y})")
                prev_full, _ = backend.grab_virtual_screen()
                continue
            stats["stale_retries"] += 1
            log(f"[CACHE STALE] step {idx} -> re-learning this step only")

        # 2) Initial discovery (enable_thinking=False) or stale retry (enable_thinking=True)
        # Send target window crop only so coordinates are strictly relative to the window (0..1000 or window px)
        if client is None:
            client = client_factory()
        win_img = backend.grab_window_region(win["rect"])
        crop_img = win_img
        offset = (left, top)
        enable_thinking = bool(cached)
        action = client.ask_click(
            goal=goal,
            crop_img=crop_img,
            offset=offset,
            windows=windows,
            enable_thinking=enable_thinking,
        )
        stats["llm_calls"] += 1
        abs_x, abs_y = crop_to_screen_xy(
            crop_xy=action["xy"],
            offset=offset,
            crop_size=crop_img.size,
            normalized_1000=bool(action.get("normalized", False)),
        )
        rx = round((abs_x - left) / w, 4)
        ry = round((abs_y - top) / h, 4)
        if not (0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0):
            raise RuntimeError(
                f"step {idx}: predicted click ({abs_x}, {abs_y}) is outside target window "
                f"{win['rect']} (rx={rx}, ry={ry}) — aborted click"
            )
        before_win = win_img
        backend.click_screen(abs_x, abs_y)
        time.sleep(wait_sec_default)
        after_win = backend.grab_window_region(win["rect"])
        changed = compute_diff_crop(before_win, after_win) is not None
        if not changed:
            raise RuntimeError(
                f"step {idx}: click ({abs_x}, {abs_y}) produced no window diff — not saved to policy"
            )

        new_step = {
            "id": idx,
            "op": "click",
            "goal": goal,
            "rx": rx,
            "ry": ry,
            "wait_sec": wait_sec_default,
            "expect_diff": True,
        }
        if idx < len(saved_steps):
            saved_steps[idx] = new_step
        else:
            saved_steps.append(new_step)
        save_policies(policy_path, policies)
        prev_full, _ = backend.grab_virtual_screen()
        log(
            f"[LEARNED] step {idx} -> ({abs_x}, {abs_y}) "
            f"thinking={enable_thinking} expect_diff={changed}"
        )

    return stats
