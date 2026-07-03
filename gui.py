"""
Monitoring dashboard (Tkinter, main thread only).

Shows a LIVE PREVIEW of exactly what the bot sees, live stats (status, runtime,
attacks, totals), all controls, and a scrolling log. Communicates with CocBot
through a thread-safe queue; the bot only ever publishes the latest frame +
messages, the GUI reads them.
"""

import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

try:
    from PIL import Image, ImageTk
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False


class BotGUI:
    PREVIEW_MS = 400          # live-preview refresh interval
    QUEUE_MS = 150            # queue drain interval

    def __init__(self, root: tk.Tk, bot, msg_queue: queue.Queue):
        self.root = root
        self.bot = bot
        self.msg_queue = msg_queue

        self._photo = None            # keep a ref so Tk doesn't GC the image
        self._run_start = None        # epoch when the bot went "running"
        self._running = False

        self.root.title("COC Auto Farm — Monitor")
        self.root.geometry("1000x680")
        self.root.minsize(860, 580)

        self._build_ui()
        self._poll_queue()
        self._refresh_preview()
        self._tick_runtime()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        # Top-level split via pack so the control panel keeps its width and can
        # never be crushed by the preview (which a weight-0 grid column allows).
        left = ttk.Frame(self.root, padding="10 10 6 10", width=300)
        left.pack(side=tk.LEFT, fill=tk.Y)
        left.pack_propagate(False)

        thr = ttk.LabelFrame(left, text="Attack thresholds (min loot)", padding=8)
        thr.pack(fill=tk.X, pady=(0, 8))
        self.min_gold = self._labeled_entry(thr, "Min Gold", 200000, 0)
        self.min_elixir = self._labeled_entry(thr, "Min Elixir", 200000, 1)
        self.min_dark = self._labeled_entry(thr, "Min Dark Elixir", 0, 2)

        goals = ttk.LabelFrame(left, text="Goals (stop when reached)", padding=8)
        goals.pack(fill=tk.X, pady=(0, 8))
        self.goal_gold = self._labeled_entry(goals, "Total Gold", 5000000, 0)
        self.goal_elixir = self._labeled_entry(goals, "Total Elixir", 5000000, 1)
        self.goal_dark = self._labeled_entry(goals, "Total Dark", 0, 2)

        modes = ttk.LabelFrame(left, text="Auto modes (Full Auto)", padding=8)
        modes.pack(fill=tk.X, pady=(0, 8))
        self.mode_farm = tk.BooleanVar(value=True)
        self.mode_collect = tk.BooleanVar(value=True)
        self.mode_upgrade = tk.BooleanVar(value=True)
        self.mode_gems = tk.BooleanVar(value=True)
        for txt, var in (("Farm", self.mode_farm), ("Collect", self.mode_collect),
                         ("Upgrade", self.mode_upgrade), ("Gems", self.mode_gems)):
            ttk.Checkbutton(modes, text=txt, variable=var).pack(anchor=tk.W)

        ctrl = ttk.Frame(left)
        ctrl.pack(fill=tk.X, pady=(2, 0))
        self.start_btn = ttk.Button(ctrl, text="Start Farm", command=self._on_start)
        self.start_btn.pack(fill=tk.X, pady=2)
        self.full_btn = ttk.Button(ctrl, text="Start Full Auto", command=self._on_start_full_auto)
        self.full_btn.pack(fill=tk.X, pady=2)
        self.stop_btn = ttk.Button(ctrl, text="Stop (F12)", command=self._on_stop, state="disabled")
        self.stop_btn.pack(fill=tk.X, pady=2)
        self.preview_btn = ttk.Button(ctrl, text="Preview frame", command=self._on_preview)
        self.preview_btn.pack(fill=tk.X, pady=2)

        # ---- Right: live preview + stats + log ----
        right = ttk.Frame(self.root, padding="6 10 10 10")
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)   # preview
        right.rowconfigure(2, weight=2)   # log

        prev = ttk.LabelFrame(right, text="Live view — what the bot sees", padding=4)
        prev.grid(column=0, row=0, sticky=(tk.N, tk.S, tk.E, tk.W))
        prev.columnconfigure(0, weight=1)
        prev.rowconfigure(0, weight=1)
        self.preview_label = tk.Label(
            prev, bg="#111", fg="#bbb",
            text=("Live view appears here once the bot captures a frame.\n"
                  "Click 'Preview frame' to grab one now."
                  + ("" if _HAS_PIL else "\n\n[Pillow not installed — run: pip install pillow]")),
        )
        self.preview_label.grid(column=0, row=0, sticky=(tk.N, tk.S, tk.E, tk.W))

        # Stats bar
        stats = ttk.Frame(right)
        stats.grid(column=0, row=1, sticky=(tk.W, tk.E), pady=(8, 4))
        self.status_var = tk.StringVar(value="Idle")
        self.runtime_var = tk.StringVar(value="00:00")
        self.attacks_var = tk.StringVar(value="0")
        self.totals_var = tk.StringVar(value="Gold 0 · Elixir 0 · Dark 0")
        self._stat(stats, "Status", self.status_var, 0)
        self._stat(stats, "Runtime", self.runtime_var, 1)
        self._stat(stats, "Attacks", self.attacks_var, 2)
        self._stat(stats, "Loot", self.totals_var, 3)

        # Log
        logf = ttk.LabelFrame(right, text="Activity log", padding=4)
        logf.grid(column=0, row=2, sticky=(tk.N, tk.S, tk.E, tk.W))
        logf.columnconfigure(0, weight=1)
        logf.rowconfigure(0, weight=1)
        self.log_text = tk.Text(logf, height=8, width=40, wrap=tk.WORD, state="disabled")
        vsb = ttk.Scrollbar(logf, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=vsb.set)
        self.log_text.grid(column=0, row=0, sticky=(tk.N, tk.S, tk.E, tk.W))
        vsb.grid(column=1, row=0, sticky=(tk.N, tk.S))

    def _labeled_entry(self, parent, label, default, row):
        ttk.Label(parent, text=label).grid(column=0, row=row, sticky=tk.W, pady=1)
        var = tk.IntVar(value=default)
        ttk.Entry(parent, width=10, textvariable=var).grid(column=1, row=row, sticky=tk.E, pady=1)
        parent.columnconfigure(1, weight=1)
        return var

    def _stat(self, parent, label, var, col):
        cell = ttk.Frame(parent)
        cell.grid(column=col, row=0, padx=(0, 14), sticky=tk.W)
        ttk.Label(cell, text=label, foreground="#888").pack(anchor=tk.W)
        ttk.Label(cell, textvariable=var, font=("TkDefaultFont", 11, "bold")).pack(anchor=tk.W)

    # ------------------------------------------------------------ actions
    def _targets_goals(self):
        targets = (self.min_gold.get(), self.min_elixir.get(), self.min_dark.get())
        goals = (self.goal_gold.get(), self.goal_elixir.get(), self.goal_dark.get())
        return targets, goals

    def _on_start(self):
        targets, goals = self._targets_goals()
        self._set_running_buttons()
        self.status_var.set("starting...")
        self.bot.start(targets, goals)

    def _on_start_full_auto(self):
        modes = {m for m, v in (("farm", self.mode_farm), ("collect", self.mode_collect),
                                ("upgrade", self.mode_upgrade), ("gems", self.mode_gems)) if v.get()}
        if not modes:
            messagebox.showwarning("No modes selected", "Enable at least one auto mode.")
            return
        targets, goals = self._targets_goals()
        self._set_running_buttons()
        self.status_var.set("starting full auto...")
        self.bot.start_full_auto(modes, targets, goals)

    def _on_stop(self):
        self.stop_btn.config(state="disabled")
        self.bot.stop()

    def _on_preview(self):
        """Grab a single frame on demand (idle), off the main thread."""
        self.preview_btn.config(state="disabled")

        def work():
            self.bot.preview_once()
            self.root.after(0, lambda: self.preview_btn.config(
                state="disabled" if self._running else "normal"))

        threading.Thread(target=work, daemon=True).start()

    def _set_running_buttons(self):
        self._running = True
        self.start_btn.config(state="disabled")
        self.full_btn.config(state="disabled")
        self.preview_btn.config(state="disabled")
        self.stop_btn.config(state="normal")

    def _set_idle_buttons(self):
        self._running = False
        self.start_btn.config(state="normal")
        self.full_btn.config(state="normal")
        self.preview_btn.config(state="normal")
        self.stop_btn.config(state="disabled")

    # ------------------------------------------------------------ log
    def _log(self, text: str):
        self.log_text.config(state="normal")
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    # ------------------------------------------------------------ live preview
    def _refresh_preview(self):
        try:
            if _HAS_PIL:
                frame = self.bot.get_last_frame()
                if frame is not None:
                    self._render_frame(frame)
        except Exception:
            pass  # never let preview break the GUI
        finally:
            self.root.after(self.PREVIEW_MS, self._refresh_preview)

    def _render_frame(self, frame):
        # frame is BGR ndarray -> RGB
        rgb = frame[:, :, ::-1]
        img = Image.fromarray(rgb)
        avail_w = max(self.preview_label.winfo_width(), 50)
        avail_h = max(self.preview_label.winfo_height(), 50)
        scale = min(avail_w / img.width, avail_h / img.height)
        if scale <= 0:
            scale = 1.0
        new = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        img = img.resize(new)
        self._photo = ImageTk.PhotoImage(img)
        self.preview_label.config(image=self._photo, text="")

    def _tick_runtime(self):
        if self._running and self._run_start is not None:
            elapsed = int(time.time() - self._run_start)
            self.runtime_var.set(f"{elapsed // 60:02d}:{elapsed % 60:02d}")
        self.root.after(1000, self._tick_runtime)

    # ------------------------------------------------------------ queue
    def _poll_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                mtype = msg.get("type")

                if mtype == "log":
                    self._log(msg.get("text", ""))

                elif mtype == "status":
                    state = msg.get("state", "unknown")
                    self.status_var.set(state)
                    if state == "running":
                        self._run_start = time.time()
                        self._set_running_buttons()
                    elif state in ("stopped", "error"):
                        self._set_idle_buttons()

                elif mtype == "alert":
                    messagebox.showinfo("Bot Alert", msg.get("text", ""))

                elif mtype == "totals":
                    d = msg.get("data", {})
                    self.attacks_var.set(str(d.get("attacks", 0)))
                    self.totals_var.set(
                        f"Gold {d.get('gold', 0):,} · "
                        f"Elixir {d.get('elixir', 0):,} · "
                        f"Dark {d.get('delixir', 0):,}"
                    )
        except queue.Empty:
            pass
        finally:
            self.root.after(self.QUEUE_MS, self._poll_queue)
