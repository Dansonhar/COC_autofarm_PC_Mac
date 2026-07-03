"""
macOS window manager.

Replaces the Windows/pywinauto implementation. Finds an emulator window by
title (regex) using Quartz, brings it to the front, captures its contents, and
hands back a BGR frame in *logical* coordinates so the rest of the bot
(bot.py / vision.py) needs no changes.

Key macOS difference vs Windows: on Retina displays a screenshot of a logical
W x H region comes back at 2x (or 3x) the pixel size. We resize the capture
back down to logical size so every coordinate the bot computes (cx + win_left,
etc.) lines up with what pyautogui.click() expects.

Requires:
  - pyobjc (Quartz)              -> window discovery + bounds
  - Screen Recording permission  -> screenshots
  - Accessibility permission     -> clicks (used by automation.py)
"""

import re
import os
import subprocess
import tempfile
import time

import cv2
import numpy as np
import pyautogui

try:
    from Quartz import (
        CGWindowListCopyWindowInfo,
        kCGWindowListOptionOnScreenOnly,
        kCGWindowListOptionAll,
        kCGNullWindowID,
    )
except ImportError as e:  # pragma: no cover
    raise ImportError(
        "Quartz (pyobjc) is required on macOS. Install it with:\n"
        "    pip install pyobjc-framework-Quartz\n"
        f"Original error: {e}"
    )


class WindowManager:
    """
    Manages window interaction on macOS: discovery, focus, and capture.

    Mirrors the public surface of the old Windows WindowManager:
      - self.win_left / win_top / win_width / win_height
      - focus_window()
      - get_rect()
      - capture_window()  -> BGR np.ndarray in logical pixels
    """

    def __init__(self, config):
        self.config = config
        self.win_left = None
        self.win_top = None
        self.win_width = None
        self.win_height = None

        self._title_re = re.compile(self.config.window_title_re, re.IGNORECASE)
        self._owner_name = None  # used by AppleScript to focus the app
        self.win_id = None       # CGWindowNumber — lets us capture across Spaces
        self.pid = None          # owning process id — lets us click across Spaces
        self._cap_path = os.path.join(tempfile.gettempdir(), "coc_capture.png")

        # Verify the window exists up front so main.py can show a clean error.
        win = self._find_window()
        if win is None:
            raise RuntimeError(
                f"Could not find a window matching '{self.config.window_title_re}'. "
                "Make sure your Android emulator (e.g. BlueStacks) is running and "
                "its window is on screen."
            )
        self._owner_name = win.get("kCGWindowOwnerName")
        self.win_id = win.get("kCGWindowNumber")
        self.pid = win.get("kCGWindowOwnerPID")

    # ---- Window discovery ----

    def _find_window(self):
        """
        Return the best-matching window dict, or None.

        Matches the regex against both the window title (kCGWindowName) and the
        owning app name (kCGWindowOwnerName), and prefers the largest normal
        (layer-0) window so we pick the emulator's main canvas rather than a
        title strip or keymap overlay.

        Tries on-screen windows first; if none match (e.g. the emulator is on
        another Space or was just activated and hasn't registered as on-screen
        yet) it falls back to the full window list.
        """
        for options in (kCGWindowListOptionOnScreenOnly, kCGWindowListOptionAll):
            windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) or []
            candidates = []
            for w in windows:
                name = w.get("kCGWindowName") or ""
                owner = w.get("kCGWindowOwnerName") or ""
                if not (self._title_re.search(name) or self._title_re.search(owner)):
                    continue
                bounds = w.get("kCGWindowBounds", {})
                width = float(bounds.get("Width", 0))
                height = float(bounds.get("Height", 0))
                area = width * height
                layer = w.get("kCGWindowLayer", 0)
                # Skip tiny title strips / 1px windows and non-normal layers
                # (menus, overlays). The main game canvas is a tall layer-0 window.
                if area < 10000 or height < 200 or layer != 0:
                    continue
                candidates.append((area, w))

            if candidates:
                candidates.sort(key=lambda c: c[0], reverse=True)
                return candidates[0][1]

        return None

    def focus_window(self):
        """Bring the emulator app to the front (best effort)."""
        if not self._owner_name:
            return
        # AppleScript activate is the most reliable cross-emulator approach on macOS.
        try:
            subprocess.run(
                ["osascript", "-e", f'tell application "{self._owner_name}" to activate'],
                check=False,
                capture_output=True,
                timeout=3,
            )
        except Exception:
            # Activation is best-effort; the window is usually already visible.
            pass
        time.sleep(0.15)

    def _window_by_id(self, win_id):
        """Look up a specific window dict by its CGWindowNumber, or None."""
        if not win_id:
            return None
        for options in (kCGWindowListOptionOnScreenOnly, kCGWindowListOptionAll):
            for w in CGWindowListCopyWindowInfo(options, kCGNullWindowID) or []:
                if w.get("kCGWindowNumber") == win_id:
                    b = w.get("kCGWindowBounds", {})
                    if float(b.get("Width", 0)) > 1 and float(b.get("Height", 0)) > 1:
                        return w
        return None

    def get_rect(self):
        """
        Refresh the window rectangle (logical points). Stays locked to the window
        chosen at startup (by id) so capture and clicks always target the SAME
        window — important when several BlueStacks windows/buffers exist. Only
        re-picks if that window disappears.
        """
        win = self._window_by_id(self.win_id)
        if win is None:
            win = self._find_window()
            if win is None:
                raise RuntimeError(
                    f"Lost the emulator window matching '{self.config.window_title_re}'. "
                    "Did it get closed or minimized?"
                )
            self.win_id = win.get("kCGWindowNumber", self.win_id)
        self._owner_name = win.get("kCGWindowOwnerName") or self._owner_name
        self.pid = win.get("kCGWindowOwnerPID", self.pid)
        bounds = win["kCGWindowBounds"]
        self.win_left = int(bounds["X"])
        self.win_top = int(bounds["Y"])
        self.win_width = int(bounds["Width"])
        self.win_height = int(bounds["Height"])

    def capture_window(self):
        """
        Capture the window content as a BGR image (OpenCV format) in LOGICAL
        pixels, so detection coordinates map 1:1 onto click coordinates.

        Primary path: `screencapture -l <windowID>`, which grabs the specific
        window even when it lives on another macOS Space / is not frontmost.
        Falls back to a screen-region grab if that fails.

        We also raise the emulator to the front first, because clicks are real
        HID cursor events and only land on the frontmost window.
        """
        self.focus_window()
        self.get_rect()

        frame = self._capture_by_window_id()
        if frame is None:
            frame = self._capture_by_region()
        if frame is None:
            raise RuntimeError(
                "Screen capture failed. On macOS this usually means Screen "
                "Recording permission is not granted.\n"
                "Grant it in: System Settings > Privacy & Security > Screen "
                "Recording — enable your terminal app (or Python), then fully "
                "quit and reopen it."
            )

        # Normalize to logical window size (handles Retina 2x and letterboxing).
        if frame.shape[1] != self.win_width or frame.shape[0] != self.win_height:
            frame = cv2.resize(frame, (self.win_width, self.win_height))
        return frame

    def _capture_by_window_id(self):
        """Capture the specific window via `screencapture -l` (cross-Space)."""
        if not self.win_id:
            return None
        try:
            r = subprocess.run(
                ["screencapture", "-x", "-o", "-l", str(int(self.win_id)), self._cap_path],
                capture_output=True, timeout=8,
            )
            if r.returncode != 0:
                return None
            img = cv2.imread(self._cap_path)
            return img if img is not None and img.size else None
        except Exception:
            return None

    def _capture_by_region(self):
        """Fallback: grab the screen region (requires the window to be visible)."""
        try:
            self.focus_window()
            self.get_rect()
            shot = pyautogui.screenshot(
                region=(self.win_left, self.win_top, self.win_width, self.win_height)
            )
            return cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
        except Exception:
            return None
