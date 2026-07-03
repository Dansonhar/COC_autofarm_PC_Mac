"""
Cross-platform window manager dispatcher.

Picks the correct backend automatically by operating system, so the same bot
codebase runs on macOS and Windows with no changes elsewhere:

  - macOS   -> window_manager_mac.py   (Quartz + screencapture)
  - Windows -> window_manager_win.py   (Win32 API + mss)

Every backend exposes an identical `WindowManager` class, so the rest of the
bot just does `from window_manager import WindowManager`.

The heavy backend module (and its OS-only dependencies like pyobjc or pywin32)
is imported lazily, so installing only the deps for your platform is enough.
"""

import sys


def _load_backend():
    if sys.platform == "darwin":
        from window_manager_mac import WindowManager as _WM
        return _WM
    if sys.platform.startswith("win"):
        from window_manager_win import WindowManager as _WM
        return _WM
    # Linux / other: try the Windows-style region capture path via a generic
    # backend is out of scope; fail with a clear message.
    raise RuntimeError(
        f"Unsupported platform '{sys.platform}'. This bot supports macOS and "
        "Windows. (Linux is not implemented.)"
    )


WindowManager = _load_backend()
