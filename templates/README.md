# Templates

These PNGs are how the bot "sees" UI elements the YOLO model was never trained on
(upgrade button, confirm dialog, obstacles, resource-collect bubbles, etc.).

**Create them with the capture tool — don't hand-make them:**

```bash
python capture_templates.py
```

It grabs a screenshot of your live emulator window, you drag a tight box around
the element, and it saves `templates/<name>.png` at the correct (logical) scale.

## What each file is for

| File | Used by | What to capture |
|------|---------|-----------------|
| `return_home.png` | recovery | Home/return button after a battle |
| `close_btn.png` | recovery | Generic dialog close "X" |
| `back_btn.png` | recovery | Back arrow |
| `reconnect_btn.png` | recovery | Button on the disconnect popup |
| `ok_btn.png` | recovery | Generic OK on info popups |
| `collect_gold.png` | collect, gems | Gold bubble above a full collector/mine |
| `collect_elixir.png` | collect | Elixir bubble above a full collector |
| `collect_delixir.png` | collect | Dark elixir bubble above a full drill |
| `upgrade_btn.png` | upgrade | Green "Upgrade" button in a building panel |
| `confirm_btn.png` | upgrade, gems | Green confirm on the cost dialog |
| `cancel_btn.png` | upgrade | Cancel/X on the cost dialog |
| `builder_free.png` | upgrade (optional) | Free-builder indicator |
| `obstacle.png` | gems | A tree/bush/gem box on your village |
| `remove_btn.png` | gems | Green "Remove" button for an obstacle |
| `gem_mine.png` | gems (optional) | Gem Mine collect bubble (Builder Base) |

## Notes

- **Missing templates are fine** — any feature whose template is absent is just
  skipped, the bot won't crash. Capture only the modes you want.
- **Auto-upgrade also needs tap points.** Set `upgrade_tap_points` in `config.py`
  to the buildings you want upgraded, as `(x_fraction, y_fraction)` of the window
  (e.g. `((0.30, 0.55), (0.62, 0.40))`). The bot taps each, then looks for
  `upgrade_btn` → `confirm_btn`.
- Capture **tight** crops with a few px of padding. Avoid including changing
  numbers (costs/levels) inside the crop — match on the button art, not the text.
- If matches are missed, lower `match_threshold` in `config.py` (e.g. 0.75).
  If it clicks wrong things, raise it (e.g. 0.88).
