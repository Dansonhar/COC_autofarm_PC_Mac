"""
Interactive template capture tool.

The YOLO model only knows farming buttons. Auto-upgrade, auto-collect and free-gem
collection rely on TEMPLATE MATCHING against small screenshots of UI elements that
you crop here from your own live game.

Usage:
    python capture_templates.py

For each template you want:
  1. Make sure the relevant screen is visible in the emulator
     (e.g. open a building's info panel so the green "Upgrade" button shows).
  2. Press ENTER here to grab a fresh screenshot of the emulator window.
  3. Drag a tight box around the element in the popup window, then press ENTER
     (or SPACE). Press 'c' to cancel a selection.
  4. Type the template name when prompted (see the list below).

Templates are saved as templates/<name>.png at LOGICAL resolution, which is what
the bot matches against. Capture tight crops with a little padding.
"""

import os
import sys

import cv2

from config import AppConfig
from window_manager import WindowManager

# Names the bot looks for (matching the T_* fields in config.py).
KNOWN_TEMPLATES = [
    ("return_home",    "Return-home / home button after a battle or screen"),
    ("close_btn",      "Generic close 'X' on dialogs"),
    ("back_btn",       "Back arrow"),
    ("reconnect_btn",  "Reconnect / 'OK' on the disconnect popup"),
    ("ok_btn",         "Generic OK button on info popups"),
    ("collect_gold",   "Gold bubble floating above a full gold collector/mine"),
    ("collect_elixir", "Elixir bubble above a full elixir collector"),
    ("collect_delixir","Dark elixir bubble above a full dark drill"),
    ("upgrade_btn",    "Green 'Upgrade' button in a building's panel"),
    ("confirm_btn",    "Green confirm/checkmark on the upgrade-cost dialog"),
    ("cancel_btn",     "Red cancel/X on the upgrade-cost dialog"),
    ("builder_free",   "Indicator that a builder is free (optional)"),
    ("obstacle",       "A tree / bush / gem box on your village"),
    ("remove_btn",     "Green 'Remove' button for an obstacle"),
    ("gem_mine",       "Gem Mine (Builder Base) collect bubble (optional)"),
]


def main():
    config = AppConfig()
    template_dir = os.path.join(os.path.dirname(__file__), config.template_dir)
    os.makedirs(template_dir, exist_ok=True)

    try:
        window = WindowManager(config)
    except Exception as e:
        print(f"Could not connect to the emulator window: {e}")
        print(f"Make sure it's running and matches '{config.window_title_re}' in config.py.")
        sys.exit(1)

    print("\nTemplates the bot can use (capture the ones you want):")
    for name, desc in KNOWN_TEMPLATES:
        exists = "[saved]" if os.path.exists(os.path.join(template_dir, f"{name}.png")) else "[ -- ]"
        print(f"  {exists} {name:16} {desc}")
    print("\nType a template name to capture it, or 'q' to quit.\n")

    while True:
        name = input("Template name (or 'q'): ").strip()
        if name.lower() in ("q", "quit", "exit", ""):
            break

        input("Position the emulator on the right screen, then press ENTER to grab a screenshot...")
        try:
            frame = window.capture_window()
        except Exception as e:
            print(f"Capture failed: {e}")
            continue

        print("Drag a box around the element; press ENTER/SPACE to confirm, 'c' to cancel.")
        roi = cv2.selectROI("Select template (ENTER=ok, c=cancel)", frame, showCrosshair=True)
        cv2.destroyAllWindows()

        x, y, w, h = (int(v) for v in roi)
        if w == 0 or h == 0:
            print("No selection — skipped.\n")
            continue

        crop = frame[y:y + h, x:x + w]
        out_path = os.path.join(template_dir, f"{name}.png")
        cv2.imwrite(out_path, crop)
        print(f"Saved {out_path}  ({w}x{h} px)\n")

    print("Done.")


if __name__ == "__main__":
    main()
