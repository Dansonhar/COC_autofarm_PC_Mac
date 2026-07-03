"""
Entry point: composes all modules and starts the web dashboard.

Uses a local web dashboard (webgui.py) instead of Tkinter because macOS ships a
broken Tk 8.5 with the system Python that renders blank windows. The dashboard
opens in your browser at http://127.0.0.1:8000/.
"""

import logging
import os
import queue
import sys

from config import AppConfig
from logger import setup_logging
from window_manager import WindowManager
from vision import VisionManager
from automation import AutomationController
from template_matcher import TemplateMatcher
from bot import CocBot
from webgui import WebGUI

logger = logging.getLogger(__name__)


def main():
    setup_logging()

    config = AppConfig()

    # Optional: ensure models directory exists next to script for PyInstaller friendliness
    model_full_path = os.path.join(os.path.dirname(__file__), config.model_path)
    if os.path.exists(model_full_path):
        config.model_path = model_full_path

    # Connect to the emulator window (BlueStacks Air on macOS).
    try:
        window = WindowManager(config)
    except Exception as e:
        logger.error(f"Failed to connect to emulator window: {e}")
        print(
            "\n*** Could not connect to the emulator window ***\n"
            f"{e}\n\n"
            f"Start BlueStacks Air and make sure its window/app name matches "
            f"'{config.window_title_re}' (set in config.py).\n"
        )
        sys.exit(1)

    vision = VisionManager(config)
    # Target the emulator process directly so clicks land even when BlueStacks
    # is on another Space / not frontmost.
    automation = AutomationController(target_pid=window.pid)
    logger.info(f"Emulator window id={window.win_id} pid={window.pid}")
    matcher = TemplateMatcher(config)

    msg_queue = queue.Queue()
    bot = CocBot(config, window, vision, automation, msg_queue, template_matcher=matcher)

    # Global hotkeys: F7 = start (last-used settings), F6 = stop, F12 = stop
    # (kept as an emergency alias). Uses pynput, which works on macOS with
    # Accessibility permission and no root. If it can't register, the dashboard
    # buttons still work.
    hotkey_listener = _register_hotkeys(start=bot.start_last, stop=bot.stop)
    if hotkey_listener is None:
        logger.warning(
            "F6/F7 hotkeys unavailable — use the dashboard buttons instead. "
            "(Grant Accessibility permission to your terminal/Python to enable them.)"
        )
    else:
        logger.info("Hotkeys ready: F7 = Start, F6 = Stop (F12 also stops).")

    app = WebGUI(bot, msg_queue)
    try:
        app.serve_forever(open_browser=True)
    finally:
        if hotkey_listener is not None:
            hotkey_listener.stop()


def _register_hotkeys(start, stop):
    """
    Register global hotkeys via pynput: F7 starts, F6 stops, F12 also stops.
    Returns the listener (already started) or None if pynput is missing /
    permission was denied.
    """
    try:
        from pynput import keyboard as pkeyboard
    except ImportError:
        logger.warning("pynput not installed; F6/F7 hotkeys disabled.")
        return None

    try:
        listener = pkeyboard.GlobalHotKeys({
            "<f7>": start,
            "<f6>": stop,
            "<f12>": stop,
        })
        listener.start()
        return listener
    except Exception as e:
        logger.warning(f"Could not register F6/F7 hotkeys: {e}")
        return None


if __name__ == "__main__":
    main()
