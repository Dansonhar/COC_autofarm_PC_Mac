# COC Auto Farm Bot

A **thread-safe** automation bot for Clash of Clans farming on LDPlayer or any compatible Android emulator/runtime. Uses YOLO object detection and EasyOCR to automatically search for bases, read resource values, and initiate attacks.

## Features

- **Automated Farming**: Searches for bases, reads resource quantities (Gold, Elixir, Dark Elixir), and attacks when thresholds are met
- **Thread-Safe GUI**: Tkinter interface communicates with bot worker via queue (no crashes from threading)
- **Graceful Stop**: Press **F12** to stop farming cleanly at any time
- **Retry Logic**: Up to 4 attempts per detection to handle timing issues
- **Defensive Programming**: Safe `.get()` defaults, OCR error handling, focus fallback tricks
- **Logging**: File + console logs to `logs/bot.log`

## Requirements

### Software
- **Python 3.8+**
- **Android emulator / Android runtime** (configure the window title regex in `config.py`; the default matches LDPlayer but can be changed for any emulator)
- **NVIDIA GPU** (recommended for YOLO inference; CPU mode supported)

### Python Dependencies
See `requirements.txt` for full list:
- `ultralytics` (YOLO)
- `easyocr` (OCR)
- `pywinauto` (Window automation)
- `pyautogui` (Mouse/keyboard)
- `keyboard` (F12 hotkey)
- `opencv-python` (Image processing)
- `numpy` (Arrays)

## Installation

### 1. Clone the Repository
```bash
git clone https://github.com/anugrhaswi/Coc-Auto-Farm.git
cd Coc-Auto-Farm
```

### 2. Create Virtual Environment
```bash
python -m venv venv
venv\Scripts\activate  # Windows
# or
source venv/bin/activate  # macOS/Linux
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Obtain Model
- Place your `best.pt` YOLO model at the root: `cocbot/best.pt`
- Or update `config.py` with the correct path

## macOS Setup (Apple Silicon / Intel)

This project was ported to run on macOS. LDPlayer does not exist on macOS, so
use a Mac-compatible Android emulator and follow these extra steps.

### 1. Install a Mac Android emulator
Run Clash of Clans in one of:
- **BlueStacks Air** (Apple Silicon) — easiest
- **Android Studio** AVD / Emulator
- **Genymotion**

### 2. Point the bot at your emulator window
In `config.py`, set `window_title_re` to match the emulator's window/app name:
```python
window_title_re = ".*BlueStacks.*"   # or ".*Emulator.*", ".*Genymotion.*"
```
The regex is matched (case-insensitive) against both the window title and the
owning app name.

### 3. Grant macOS permissions (required)
System Settings → **Privacy & Security**:
- **Screen Recording** → enable your terminal (or Python) — needed for screenshots
- **Accessibility** → enable your terminal (or Python) — needed for clicks + the F12 hotkey

After enabling, **fully quit and reopen** the terminal so the permissions take effect.

### 4. Run
```bash
python main.py
```

### macOS notes
- **GPU**: there's no CUDA on Mac. `config.gpu` defaults to `False` (EasyOCR has no
  Apple-GPU backend and runs on CPU). YOLO will use CPU/MPS automatically.
- **Retina displays**: handled automatically — captures are downscaled to logical
  pixels so detection coordinates line up with clicks.
- **F12 stop**: provided by `pynput` (no root required). If it can't register,
  the GUI **Stop Farm** button still works.

## Usage

### Start the Bot
```bash
python main.py
```

This launches a **monitoring dashboard** with:
- **Live view**: a real-time preview of exactly what the bot sees (the captured
  emulator frame). The fastest way to confirm it's looking at the game and not
  another window/Space — use the **Preview frame** button to grab one any time.
- **Stats bar**: Status · Runtime · Attacks · Loot (gold/elixir/dark farmed)
- **Thresholds**: Minimum loot to attack (e.g., 200k Gold, 200k Elixir)
- **Goals**: Total resources to farm before stopping (e.g., 5M each)
- **Auto Modes** checkboxes: Farm / Collect / Upgrade / Gems (for Full Auto)
- **Start Farm**: classic farm-only loop
- **Start Full Auto**: cycles every enabled mode unattended
- **Stop (F12)**: emergency stop
- **Activity log**: real-time messages

> The dashboard stays visible while running so you can watch everything. You can
> even open it and click **Preview frame** *before* installing the heavy ML libs,
> to verify your BlueStacks window/Space setup first.

## Full Auto (farm + collect + upgrade + free gems)

Full Auto cycles the modes you tick until your goals are met or you stop it:

| Mode | What it does | Needs |
|------|--------------|-------|
| **Farm** | Search bases, attack when loot ≥ thresholds, collect battle loot | YOLO model (already included) |
| **Collect** | Tap full gold/elixir/dark collector bubbles on your village | `collect_*` templates |
| **Upgrade** | Open each configured building, tap Upgrade → Confirm if affordable | `upgrade_btn`/`confirm_btn` templates + `upgrade_tap_points` |
| **Gems** | Clear obstacles (trees/bushes/gem boxes) + tap the Gem Mine | `obstacle`/`remove_btn` templates |

> **About gems:** this collects *free* gems the game gives out (obstacles, Gem
> Mine). It **cannot generate, inject, or buy** gems — that's server-side and no
> screen bot can do it.

### One-time setup for the new modes

The bundled model only detects farming buttons, so the other modes use
**template matching** against screenshots you capture from your own game:

```bash
python capture_templates.py     # crop the buttons/elements you want
```

Then (for upgrades only) set the buildings to upgrade in `config.py`:

```python
upgrade_tap_points = ((0.30, 0.55), (0.62, 0.40))  # (x_frac, y_frac) of the window
```

Missing a template just disables that one feature — nothing crashes. See
`templates/README.md` for the full list and tips.

### "No fails" — what's actually guaranteed
Every mode runs inside a recovery wrapper: on any error it logs, returns to the
home screen (verified via the YOLO `attack_btn_home` detection), and continues
the next cycle instead of crashing. It also dismisses popups and handles
reconnect prompts. CV-based automation can't be literally 100% reliable, but it
won't hard-fail or get stuck — it self-recovers and keeps going.

### Configuration
Edit `config.py` to adjust:
- `window_title_re`: emulator window/app regex (default: `".*BlueStacks.*"`)
- `conf`: YOLO confidence threshold (default: 0.5)
- `gpu`: Use GPU for inference (default: False — no CUDA on macOS)
- `max_retries`: Retry attempts per detection (default: 4)
- `model_path`: Path to YOLO model (default: `"best.pt"`)
- `match_threshold`: Template-match strictness 0–1 (default: 0.80)
- `cycle_interval_sec`: Pause between Full Auto cycles (default: 5)
- `attacks_per_cycle`: Farm attacks per cycle before other modes (default: 1)
- `upgrade_tap_points`: Buildings to auto-upgrade, as `(x_frac, y_frac)` tuples

## Architecture

### Modules

| Module | Purpose |
|--------|---------|
| `main.py` | Entry point; wires all components together |
| `config.py` | Configuration dataclass |
| `window_manager.py` | `WindowManager`: emulator connection, focus, screenshot capture |
| `vision.py` | `VisionManager`: YOLO detection, EasyOCR reading |
| `template_matcher.py` | `TemplateMatcher`: OpenCV matching for UI the model can't see (collect/upgrade/gems) |
| `automation.py` | `AutomationController`: Thin wrapper around pyautogui |
| `bot.py` | `CocBot`: Farm + collect + upgrade + gems modes, recovery layer, Full Auto orchestrator |
| `gui.py` | `BotGUI`: Tkinter interface on main thread; drains queue every 150ms |
| `capture_templates.py` | Interactive tool to crop template PNGs from your live game |
| `logger.py` | `setup_logging()`: File + console logging |

### Thread Model
- **Main thread**: GUI (Tkinter), queue polling, keyboard hotkey
- **Worker thread**: Farming loop (bot), window automation, vision inference
- **Communication**: Thread-safe `queue.Queue` (no `root.after()` from worker thread)

## Key Design Decisions

### Why Thread-Safe Queue?
The original code crashed with `RuntimeError: main thread is not in main loop` when the worker thread called `root.after()`. The queue-based approach is the official Python solution: worker puts messages, main thread polls and updates GUI.

### Why Retry Loop?
Game timing is unpredictable. Bases load asynchronously, buttons appear on delay. Retrying up to 4x with 0.5–1s waits handles this robustly.

### Why Retry Inside VisionManager Returns Frame-Relative Coords?
`vision.detect()` returns coordinates relative to the screenshot frame (0,0 origin). The bot layer adds `window.win_left` and `window.win_top` to convert to screen coordinates for clicking. This separation keeps vision pure (no window knowledge).

### Why `.get()` Defaults?
If OCR fails or detection misses a resource, using `.get(key, 0)` prevents KeyErrors. Graceful degradation over crashes.

## Known Limitations

- **Windows only**: Uses `pywinauto` (Windows API)
- **Emulator-only**: Designed for LDPlayer; other emulators may have different window titles
- **Single strategy**: Only supports goblin-based farming; dragon/other strategies not yet implemented
- **YOLO model required**: You must provide a trained `best.pt` model with your game's object classes

## Troubleshooting

### "Failed to connect to LDPlayer window"
- Ensure LDPlayer is running
- Window title must contain "LDPlayer" (check in your emulator settings)
- Update `config.window_title_re` if needed

### "Failed to load YOLO model"
- Verify `best.pt` exists at the path in `config.model_path`
- Ensure the model is a valid YOLOv8 `.pt` file

### "Could not find [class_name] after X attempts"
- YOLO may be under-confident; lower `config.conf` (e.g., 0.4)
- Ensure LDPlayer is focused and unobstructed
- Check bot logs in `logs/bot.log`

### High memory usage
- YOLO and EasyOCR are memory-intensive
- Close other applications
- Enable GPU mode for faster inference and lower CPU usage

## Development

### Running Tests
```bash
# No formal test suite yet; run the GUI and test manually
python main.py
```

### Extending
- To add a new farming strategy, subclass `CocBot` or add a new method to `_farm_loop()`
- To add humanization (mouse jitter, random delays), extend `AutomationController`
- To support other emulators, update `window_manager.py` connection logic

## License

MIT License — See `LICENSE` file.

## Author

**Anugrha Bhujel** ([GitHub](https://github.com/anugrhaswi), [LinkedIn](https://www.linkedin.com/in/anugrhaswi/))

---

## Journey

This bot is the result of iterative learning:
1. **Window Management**: Failed with `pygetwindow`, succeeded with `pywinauto` + fallback focus trick
2. **OCR Reliability**: Added safe defaults to handle empty OCR results
3. **Detection Retries**: Built max-4-attempt loop to handle asynchronous game loading
4. **Threading**: Fixed `RuntimeError` by replacing `root.after()` with queue-based messaging
5. **Architecture**: Modularized globals into focused classes for maintainability and testability

This repository contains the production-ready `Coc-Auto-Farm` code. The original notebook and experimental drafts are not included in the public repo.
