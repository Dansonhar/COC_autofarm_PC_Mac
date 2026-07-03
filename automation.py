"""
Input automation.

Uses real HID-level cursor events via pyautogui (which posts Quartz CGEvents at
the HID event tap). BlueStacks responds to these like a real mouse/keyboard.

NOTE: we tried CGEventPostToPid (posting events straight to the BlueStacks
process so clicks could land across Spaces) — BlueStacks ignores those, so the
emulator must be the frontmost window on the visible desktop for clicks to
register. window_manager.focus_window() raises it before each capture/click.
"""

import pyautogui


class AutomationController:
    def __init__(self, target_pid=None):
        pyautogui.FAILSAFE = True
        # Kept for API compatibility; CGEventPostToPid proved unreliable for
        # BlueStacks, so clicks go through real HID events instead.
        self.target_pid = target_pid

    def click(self, x, y=None):
        """Click at absolute screen coords (x, y) — or a single (x, y) tuple."""
        if y is None:
            x, y = x
        pyautogui.click(int(x), int(y))

    def send_key(self, key):
        """Press a keyboard key (used for Esc/Back during recovery)."""
        pyautogui.press(key)

    # ---- Press-and-hold (used by the hold-to-deploy attack mechanic) ----

    def mouse_down(self, x, y=None):
        """Press and HOLD the left button at absolute screen coords."""
        if y is None:
            x, y = x
        pyautogui.mouseDown(int(x), int(y))

    def mouse_up(self, x=None, y=None):
        """Release the left button (optionally moving to (x, y) first)."""
        if x is None:
            pyautogui.mouseUp()
        else:
            if y is None:
                x, y = x
            pyautogui.mouseUp(int(x), int(y))

    def move_to(self, x, y=None):
        """Move the cursor (button state unchanged — a drag while held down)."""
        if y is None:
            x, y = x
        pyautogui.moveTo(int(x), int(y))
