"""
Windows window manager.

The Windows counterpart to window_manager_mac.py. Finds the emulator window by
title (regex) using the Win32 API, brings it to the front, captures its client
area, and hands back a BGR frame in *logical* pixels so the rest of the bot
(bot.py / vision.py / template_matcher.py) needs zero changes — its public
surface matches the Mac backend exactly:

  - self.win_left / win_top / win_width / win_height
  - self.win_id (HWND)  / self.pid
  - focus_window()
  - get_rect()
  - capture_window()  -> BGR np.ndarray in logical pixels

Capture strategy: grab the screen region of the window's client area with `mss`
(fast, no per-frame allocation churn). Like the Mac backend, this needs the
window to be visible/frontmost — BlueStacks renders with the GPU, so the
offscreen PrintWindow/BitBlt path usually returns black and is not reliable.
focus_window() raises the emulator before each capture/click.

Requires (Windows only):
  - pywin32  (win32gui / win32process / win32con)  -> window discovery + focus
  - mss                                            -> fast screen-region capture
"""

import re
import time

import cv2
import numpy as np

try:
    import win32gui
    import win32con
    import win32process
except ImportError as e:  # pragma: no cover - only hit on Windows w/o pywin32
    raise ImportError(
        "pywin32 is required on Windows. Install it with:\n"
        "    pip install pywin32\n"
        f"Original error: {e}"
    )

try:
    import mss
except ImportError as e:  # pragma: no cover
    raise ImportError(
        "mss is required on Windows for screen capture. Install it with:\n"
        "    pip install mss\n"
        f"Original error: {e}"
    )


class WindowManager:
    """Windows implementation; mirrors window_manager_mac.WindowManager."""

    def __init__(self, config):
        self.config = config
        self.win_left = None
        self.win_top = None
        self.win_width = None
        self.win_height = None

        self._title_re = re.compile(self.config.window_title_re, re.IGNORECASE)
        self.win_id = None   # HWND — the locked target window handle
        self.pid = None      # owning process id
        self._sct = mss.mss()

        hwnd = self._find_window()
        if hwnd is None:
            raise RuntimeError(
                f"Could not find a window matching '{self.config.window_title_re}'. "
                "Make sure your Android emulator (e.g. BlueStacks) is running and "
                "its window is on screen."
            )
        self.win_id = hwnd
        try:
            _, self.pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:
            self.pid = None

    # ---- Window discovery ----

    def _enum_matching(self):
        """Return [(area, hwnd), ...] for visible windows matching the title regex."""
        candidates = []

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd) or ""
            if not self._title_re.search(title):
                return
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            w, h = r - l, b - t
            if w < 100 or h < 200:   # skip tiny strips / tool windows
                return
            candidates.append((w * h, hwnd))

        win32gui.EnumWindows(_cb, None)
        return candidates

    def _find_window(self):
        """Largest visible window whose title matches the regex, or None."""
        candidates = self._enum_matching()
        if not candidates:
            return None
        candidates.sort(key=lambda c: c[0], reverse=True)
        return candidates[0][1]

    def _hwnd_alive(self, hwnd):
        return bool(hwnd) and win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd)

    def focus_window(self):
        """Bring the emulator window to the front (best effort)."""
        hwnd = self.win_id
        if not self._hwnd_alive(hwnd):
            return
        try:
            # Restore if minimized, then raise to foreground.
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            # Foreground activation can fail if another app holds focus lock;
            # the window is usually already visible, so this is non-fatal.
            pass
        time.sleep(0.15)

    def get_rect(self):
        """
        Refresh the window rectangle (logical pixels), locked to the window
        chosen at startup (by HWND) so capture and clicks always target the SAME
        window. Uses the CLIENT area (excludes the title bar/borders) so the
        captured frame matches the coordinates clicks use.
        """
        hwnd = self.win_id
        if not self._hwnd_alive(hwnd):
            hwnd = self._find_window()
            if hwnd is None:
                raise RuntimeError(
                    f"Lost the emulator window matching '{self.config.window_title_re}'. "
                    "Did it get closed or minimized?"
                )
            self.win_id = hwnd
            try:
                _, self.pid = win32process.GetWindowThreadProcessId(hwnd)
            except Exception:
                pass

        # Client area in screen coordinates (no borders / title bar).
        l, t, r, b = win32gui.GetClientRect(hwnd)
        left, top = win32gui.ClientToScreen(hwnd, (l, t))
        right, bottom = win32gui.ClientToScreen(hwnd, (r, b))
        self.win_left = int(left)
        self.win_top = int(top)
        self.win_width = max(1, int(right - left))
        self.win_height = max(1, int(bottom - top))

    def capture_window(self):
        """
        Capture the window's client area as a BGR image (OpenCV format) in
        logical pixels, so detection coords map 1:1 onto click coords.

        Raises the emulator first (clicks are real cursor events and only land
        on the frontmost window), then grabs the client-area region with mss.
        """
        self.focus_window()
        self.get_rect()

        frame = self._capture_by_region()
        if frame is None:
            raise RuntimeError(
                "Screen capture failed. Make sure the emulator window is on "
                "screen and not minimized."
            )

        # Windows is not Retina, but normalize defensively just like the Mac
        # backend in case of DPI scaling differences.
        if frame.shape[1] != self.win_width or frame.shape[0] != self.win_height:
            frame = cv2.resize(frame, (self.win_width, self.win_height))
        return frame

    def _capture_by_region(self):
        """Grab the client-area rectangle off the screen with mss."""
        try:
            region = {
                "left": self.win_left,
                "top": self.win_top,
                "width": self.win_width,
                "height": self.win_height,
            }
            shot = self._sct.grab(region)
            # mss returns BGRA; drop alpha -> BGR for OpenCV.
            img = np.asarray(shot)[:, :, :3]
            return img if img is not None and img.size else None
        except Exception:
            return None
