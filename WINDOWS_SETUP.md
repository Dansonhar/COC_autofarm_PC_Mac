# Running on Windows

The bot is cross-platform. It auto-detects the OS and loads the matching window
backend — no code changes needed:

| OS      | Backend                  | How it captures / focuses          |
|---------|--------------------------|------------------------------------|
| macOS   | `window_manager_mac.py`  | Quartz + `screencapture`           |
| Windows | `window_manager_win.py`  | Win32 API + `mss` screen capture   |

Everything else (YOLO vision, OCR, clicks, the web dashboard, F6/F7 hotkeys, the
`templates/` images) is identical on both.

## Setup (Windows 10/11)

```powershell
# 1. Install Python 3.9–3.12 from python.org (tick "Add to PATH")

# 2. From the Coc-Auto-Farm folder, create a venv and install deps
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
#   (pip auto-installs pywin32 + mss on Windows and skips the macOS pyobjc dep)

# 3. Start BlueStacks and open Clash of Clans, then run:
python main.py
```

The dashboard opens at <http://127.0.0.1:8000/>. Use the buttons or **F7 = Start /
F6 = Stop**.

## Notes / differences vs macOS

- **No Accessibility/Screen-Recording permission prompts** on Windows — clicks and
  capture work out of the box. Just keep the BlueStacks window visible (not
  minimized), same as on Mac.
- **Templates may need a re-capture.** `upgrade_btn.png`, `confirm_btn.png`, and
  `cancel_btn.png` were cropped from a Mac BlueStacks window. The matcher scales
  them 0.5×–2× so they usually still match, but if upgrades/exit-dialog handling
  miss, re-capture them on your Windows window:
  ```powershell
  .venv\Scripts\activate
  python capture_templates.py
  ```
- **GPU:** on Windows with an NVIDIA card you can install CUDA-enabled PyTorch and
  set `gpu = True` in `config.py` for faster YOLO. CPU works fine otherwise.
- **Emulator:** title regex in `config.py` is `.*BlueStacks.*`. If you use a
  different emulator (LDPlayer, MEmu, Nox), change `window_title_re` to match its
  window title.
