import logging
import queue
import threading
import time

import cv2
import numpy as np

from config import AppConfig

logger = logging.getLogger(__name__)


class CocBot:
    """
    Core farming bot. Preserves the exact notebook logic but wraps it in a
    thread-safe class with graceful stop support and GUI queue messaging.
    """

    def __init__(
        self,
        config: AppConfig,
        window_manager,
        vision_manager,
        automation_controller,
        msg_queue: queue.Queue,
        template_matcher=None,
    ):
        self.config = config
        self.window = window_manager
        self.vision = vision_manager
        self.auto = automation_controller
        self.matcher = template_matcher
        self.msg_queue = msg_queue

        self._stop_event = threading.Event()
        self._thread = None

        # Remembers the last start request so the F7 hotkey can re-launch with
        # the exact settings last used from the dashboard.
        self._last_start = None

        # Latest captured frame, for the GUI live preview (thread-safe).
        self._frame_lock = threading.Lock()
        self._last_frame = None

    # ---- Public lifecycle ----

    def start(self, targets, goals):
        """
        Start the farm loop in a daemon thread.

        Args:
            targets: tuple (gtarget, etarget, detarget) — minimum resources to attack
            goals:   tuple (g_goal, e_goal, de_goal) — total resources to farm before stopping
        """
        if self._thread and self._thread.is_alive():
            self._log("Bot is already running")
            return

        self._last_start = ("farm", None, targets, goals)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._farm_loop,
            args=(targets, goals),
            daemon=True,
        )
        self._thread.start()
        self._set_status("running")
        self._log("Bot started")

    def start_full_auto(self, modes, targets, goals):
        """
        Start the unattended orchestrator: cycles the enabled modes until the
        goals are reached or stop is requested.

        Args:
            modes:   set/list of any of {"farm", "collect", "upgrade", "gems"}
            targets: (gtarget, etarget, detarget) — attack threshold for farming
            goals:   (g_goal, e_goal, de_goal) — total farmed before stopping
        """
        if self._thread and self._thread.is_alive():
            self._log("Bot is already running")
            return

        self._last_start = ("full", set(modes), targets, goals)
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._full_auto_loop,
            args=(set(modes), targets, goals),
            daemon=True,
        )
        self._thread.start()
        self._set_status("running")
        self._log(f"Full-auto started: modes={sorted(modes)}")

    def start_last(self):
        """
        Re-launch using the last settings used from the dashboard (used by the
        F7 hotkey). If nothing has been started yet this session, default to
        full-auto with all modes and sensible thresholds.
        """
        if self._thread and self._thread.is_alive():
            self._log("Bot is already running")
            return
        if self._last_start is None:
            self._log("F7: starting full-auto with default settings (all modes)")
            self.start_full_auto(
                {"farm", "collect", "upgrade", "gems"},
                (200000, 200000, 0),
                (5000000, 5000000, 0),
            )
            return
        kind, modes, targets, goals = self._last_start
        self._log("F7: restarting with last-used settings")
        if kind == "full":
            self.start_full_auto(modes, targets, goals)
        else:
            self.start(targets, goals)

    def stop(self):
        """Request graceful stop."""
        self._log("Stop requested")
        self._stop_event.set()
        self._set_status("stopping")

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ---- GUI communication helpers ----

    def _log(self, text: str):
        logger.info(text)
        if self.msg_queue is not None:
            self.msg_queue.put({"type": "log", "text": text})

    def _alert(self, text: str):
        if self.msg_queue is not None:
            self.msg_queue.put({"type": "alert", "text": text})

    def _set_status(self, state: str):
        if self.msg_queue is not None:
            self.msg_queue.put({"type": "status", "state": state})

    def _show_totals(self, totals: dict):
        if self.msg_queue is not None:
            self.msg_queue.put({"type": "totals", "data": totals})

    # ---- Sleeping with stop awareness ----

    def _sleep(self, seconds: float):
        """
        Sleep in small chunks so we can exit quickly when stop is requested.
        Preserves timing close to the original notebook sleep calls.
        """
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self._stop_event.is_set():
                break
            time.sleep(0.1)

    # ---- Vision helpers that replicate old detect() ----

    def _detect_single(self, class_name: str):
        """
        Replicates listMode=False behaviour:
        - retries up to max_retries
        - returns absolute screen coordinates (x, y)
        """
        max_retries = self.config.max_retries
        for attempt in range(1, max_retries + 1):
            if self._stop_event.is_set():
                raise RuntimeError("Bot stopped")

            if attempt == 1:
                self._sleep(1)
            else:
                self._sleep(0.5)

            frame = self._grab()
            detections = self.vision.detect(frame, [class_name])
            if class_name in detections and detections[class_name]:
                cx, cy = detections[class_name][0]
                # Convert to absolute screen coords exactly like the old notebook
                return cx + self.window.win_left, cy + self.window.win_top

        raise RuntimeError(
            f"detect() could not find '{class_name}' after {max_retries} attempts"
        )

    def _scan_treasures(self):
        """
        Replicates:
        detect(classin=['gold','elixir','d_elixir'], listMode=True, store_value=True)
        Returns dict: {class_name: str_value, ...}
        """
        max_retries = self.config.max_retries
        targets = [self.config.GOLD, self.config.ELIXIR, self.config.D_ELIXIR]

        for attempt in range(1, max_retries + 1):
            if self._stop_event.is_set():
                raise RuntimeError("Bot stopped")

            if attempt == 1:
                self._sleep(1)
            else:
                self._sleep(0.5)

            frame = self._grab()
            details = self.vision.detect_with_details(frame, targets)
            if not details:
                continue

            result = {}
            for cls in targets:
                if cls in details:
                    bbox = details[cls][0]["bbox"]
                    result[cls] = self.vision.read_number(frame, bbox)

            if result:
                return result

        raise RuntimeError(
            f"Could not find treasures {targets} after {max_retries} attempts"
        )

    def _scan_base_layout(self):
        """
        Replicates:
        detect(classin=['end_btn','s_goblin','elixirs','nxt_btn','golds','d_elixirs'], listMode=True)
        Returns dict: {class_name: [(cx_rel, cy_rel), ...], ...}
        """
        max_retries = self.config.max_retries
        targets = [
            self.config.END_BTN,
            self.config.S_GOBLIN,
            self.config.ELIXIRS,
            self.config.NXT_BTN,
            self.config.GOLDS,
            self.config.D_ELIXIRS,
        ]

        for attempt in range(1, max_retries + 1):
            if self._stop_event.is_set():
                raise RuntimeError("Bot stopped")

            if attempt == 1:
                self._sleep(3)
            else:
                self._sleep(2)

            frame = self._grab()
            details = self.vision.detect_with_details(frame, targets)
            if details:
                return {
                    cls: [item["center"] for item in items]
                    for cls, items in details.items()
                }

        raise RuntimeError(
            f"Could not find base layout {targets} after {max_retries} attempts"
        )

    def _scan_post_game(self):
        """
        Replicates:
        detect(classin=['post_gold','post_elixir','post_d_elixir'], listMode=True, store_value=True)
        """
        max_retries = self.config.max_retries
        targets = [self.config.POST_GOLD, self.config.POST_ELIXIR, self.config.POST_D_ELIXIR]

        for attempt in range(1, max_retries + 1):
            if self._stop_event.is_set():
                raise RuntimeError("Bot stopped")

            if attempt == 1:
                self._sleep(1)
            else:
                self._sleep(0.5)

            frame = self._grab()
            details = self.vision.detect_with_details(frame, targets)
            if not details:
                continue

            result = {}
            for cls in targets:
                if cls in details:
                    bbox = details[cls][0]["bbox"]
                    result[cls] = self.vision.read_number(frame, bbox)

            if result:
                return result

        raise RuntimeError(
            f"Could not find post-game resources after {max_retries} attempts"
        )

    # ---- Template-matching helpers (features the YOLO model can't see) ----

    def _grab(self):
        """Capture the window AND stash the frame for the GUI live preview."""
        frame = self.window.capture_window()
        with self._frame_lock:
            self._last_frame = frame
        return frame

    def get_last_frame(self):
        """Return a copy of the most recently captured frame, or None."""
        with self._frame_lock:
            if self._last_frame is None:
                return None
            return self._last_frame.copy()

    def preview_once(self):
        """Capture a single frame on demand (used by the GUI when idle)."""
        try:
            self._grab()
            return True
        except Exception as e:
            self._log(f"preview: {e}")
            return False

    def _to_screen(self, cx, cy):
        """Frame-logical coords -> absolute screen coords (same convention as YOLO)."""
        return cx + self.window.win_left, cy + self.window.win_top

    def _tap_template(self, frame, name, threshold=None):
        """
        Click the best match of template `name` in `frame`.
        Returns True if something was clicked, False if not found / matcher absent.
        """
        if self.matcher is None:
            return False
        hit = self.matcher.find(frame, name, threshold)
        if hit is None:
            return False
        cx, cy, _ = hit
        self.auto.click(self._to_screen(cx, cy))
        return True

    def _tap_all_templates(self, frame, name, threshold=None, pause=0.3):
        """Click every match of `name`. Returns the number clicked."""
        if self.matcher is None:
            return 0
        hits = self.matcher.find_all(frame, name, threshold)
        for cx, cy, _ in hits:
            if self._stop_event.is_set():
                break
            self.auto.click(self._to_screen(cx, cy))
            self._sleep(pause)
        return len(hits)

    def _is_home(self, frame=None):
        """Use the YOLO model as a home-screen oracle (attack_btn_home only shows on home)."""
        if frame is None:
            frame = self._grab()
        det = self.vision.detect(frame, [self.config.ATTACK_BTN_HOME])
        return bool(det.get(self.config.ATTACK_BTN_HOME))

    # ---- Recovery: get back to a known state without ever crashing ----

    def _ensure_home(self, max_attempts=8):
        """
        Try hard to return to the village home screen: dismiss popups, close
        dialogs, handle reconnect prompts, press back. Returns True if home.
        """
        # Templates we tap to back out of dialogs/panels. NOTE: T_OK is omitted
        # on purpose — the only "Okay" we ever see is the Confirm-Exit dialog's
        # QUIT button, which we must never press.
        close_templates = [
            self.config.T_RECONNECT,
            self.config.T_RETURN_HOME,
            self.config.T_CLOSE,
            self.config.T_BACK,
        ]
        for _ in range(max_attempts):
            if self._stop_event.is_set():
                return False
            frame = self._grab()
            # The "Confirm Exit / quit the game?" dialog only appears when Back
            # is pressed on the home screen. If we see it, tap CANCEL (never
            # Okay) — and that proves we were already home, so we're done.
            if self._tap_template(frame, self.config.T_CANCEL):
                self._sleep(0.6)
                return True
            if self._is_home(frame):
                return True
            # Click the first recovery template we can find this frame.
            clicked = False
            for t in close_templates:
                if self._tap_template(frame, t):
                    clicked = True
                    self._sleep(0.6)
                    break
            if not clicked:
                # Nothing matched — BlueStacks maps Esc to Android Back. If this
                # pops the Confirm-Exit dialog, the next loop cancels it (and
                # returns home), so we never actually quit the game.
                self.auto.send_key("esc")
                self._sleep(0.6)
        # Final check: dismiss a lingering exit dialog, else report home state.
        frame = self._grab()
        if self._tap_template(frame, self.config.T_CANCEL):
            return True
        return self._is_home(frame)

    # ---- Attack logic ----

    def _deploy_ring(self):
        """
        Build a ring of deploy points (frame-logical coords) just inside the
        window edges — the green deployable border where troops CAN be placed.
        Tapping the base interior (storages) deploys nothing, which is why the
        old logic never played troops.
        """
        w, h = self.window.win_width, self.window.win_height
        ix = w * self.config.deploy_inset_x
        iy = h * self.config.deploy_inset_y
        n = max(2, self.config.deploy_points_per_side)
        pts = []
        for i in range(n):
            fx = ix + (w - 2 * ix) * i / (n - 1)
            pts.append((fx, iy))          # top edge
            pts.append((fx, h - iy))      # bottom edge
            fy = iy + (h - 2 * iy) * i / (n - 1)
            pts.append((ix, fy))          # left edge
            pts.append((w - ix, fy))      # right edge
        return pts

    def _army_slot_positions(self):
        """Center (frame-coord) of each army-bar slot, left to right."""
        w, h = self.window.win_width, self.window.win_height
        n = max(1, self.config.army_slots)
        x0, x1 = self.config.army_bar_x0 * w, self.config.army_bar_x1 * w
        y = self.config.army_bar_y * h
        if n == 1:
            return [(x0, y)]
        return [(x0 + (x1 - x0) * i / (n - 1), y) for i in range(n)]

    def _initiate_attack(self, base: dict):
        """
        New mechanic: go slot by slot. For EACH army slot, tap it once to select
        the troop/hero, then PRESS-AND-HOLD on the field for `deploy_hold_sec`
        seconds (dragging slowly along the deploy ring so units spread out and
        deploy continuously), release, then move to the next slot and hold again.
        Keeps going until every slot has had its hold — then the battle finishes
        on its own.
        """
        ring = self._deploy_ring()
        slots = self._army_slot_positions()
        hold = max(0.5, self.config.deploy_hold_sec)
        self._log(
            f"Deploying {len(slots)} slots — tap each, then hold {hold:.0f}s on the field"
        )

        n = len(ring)
        for idx, (sx, sy) in enumerate(slots, start=1):
            if self._stop_event.is_set():
                return
            # 1) one tap on the slot (selects this troop/hero)
            self.auto.click(self._to_screen(sx, sy))
            self._sleep(0.3)
            # 2) press and HOLD STILL on one green deploy point for `hold` secs.
            #    Each slot uses a different point so troops spread around the base.
            #    We do NOT drag the cursor: dragging once a troop is exhausted
            #    pans the map ("map kept moving around"). A stationary hold just
            #    rapid-deploys the selected troop and is harmless when empty.
            pt = ring[(idx * 3) % n] if n else (sx, sy)
            self._log(f"slot {idx}/{len(slots)}: holding {hold:.0f}s")
            self._hold_point(pt, hold)

        self._log("All slots deployed via hold — letting the battle finish on its own")

    def _hold_point(self, pt, seconds):
        """
        Press the left button down on a single deploy point and HOLD it still for
        `seconds` (CoC rapid-deploys the selected troop while held). No cursor
        movement, so the map never pans. Stop-aware; always releases the button
        in a finally block so a held button can never get stuck.
        """
        sx, sy = self._to_screen(*pt)
        try:
            self.auto.mouse_down(sx, sy)
            deadline = time.time() + seconds
            while time.time() < deadline and not self._stop_event.is_set():
                time.sleep(0.1)
        finally:
            self.auto.mouse_up()

    # ---- One farm attack (extracted so the orchestrator can reuse it) ----

    def _farm_once(self, targets, totals):
        """
        Perform exactly one farm attack: navigate to a base, scan/skip until a
        base meets the thresholds, attack it, collect loot, return home.
        Updates `totals` in place. Raises RuntimeError on detection failure
        (callers decide whether to recover or abort).
        """
        gtarget, etarget, detarget = targets

        # Phase 1: navigate to attack
        for btn in [
            self.config.ATTACK_BTN_HOME,
            self.config.FIND_BTN,
            self.config.ATTACK_BTN,
        ]:
            if self._stop_event.is_set():
                return
            coord = self._detect_single(btn)
            self.auto.click(coord)
            self._sleep(0.5)

        # Phase 2: search and decide
        search = True
        skips = 0
        while search and not self._stop_event.is_set():
            base = self._scan_base_layout()
            base_treasure = self._scan_treasures()

            current_gold = int(base_treasure.get(self.config.GOLD, 0))
            current_elixir = int(base_treasure.get(self.config.ELIXIR, 0))
            current_delixir = int(base_treasure.get(self.config.D_ELIXIR, 0))

            self._log(
                f"Loot here — gold {current_gold}, elixir {current_elixir}, dark {current_delixir}"
            )

            # Attack if ANY resource we care about (threshold > 0) is satisfied.
            # A threshold of 0 means "don't care" and is ignored — otherwise a
            # base with millions of gold gets skipped just because elixir reads 0.
            checks = []
            if gtarget > 0:
                checks.append(current_gold >= gtarget)
            if etarget > 0:
                checks.append(current_elixir >= etarget)
            if detarget > 0:
                checks.append(current_delixir >= detarget)
            meets = any(checks) if checks else True
            nxt = base.get(self.config.NXT_BTN)

            if not meets and nxt and skips < self.config.max_base_skips:
                # Below thresholds and we have a Next button — skip to a richer base.
                self._log(f"below thresholds — skipping to next base ({skips + 1})")
                self.auto.click(self._to_screen(*nxt[0]))
                self._sleep(1.5)
                skips += 1
                continue

            # Otherwise attack this base: either it meets thresholds, or we can't
            # skip (modern CoC has no Next button) / hit the skip limit.
            if not meets:
                self._log("attacking current base (can't skip / skip limit reached)")
            self._do_attack_and_collect(base, totals)
            search = False

    def _do_attack_and_collect(self, base, totals):
        """Deploy everything, let the battle finish on its own, collect, return home."""
        self._initiate_attack(base)
        self._sleep(self.config.deploy_settle_sec)
        self._wait_for_battle_end(base, totals)

    def _wait_for_battle_end(self, base, totals):
        """
        Poll for the post-battle 'Return Home' button (the battle ends itself
        when troops finish or the timer expires). Only force-surrender as a last
        resort if it's still going after battle_max_wait_sec.
        """
        deadline = time.time() + self.config.battle_max_wait_sec
        surrendered = False
        while not self._stop_event.is_set():
            frame = self._grab()
            det = self.vision.detect(frame, [self.config.RETURN_HOME])
            if det.get(self.config.RETURN_HOME):
                self._collect_post_game(totals)
                self.auto.click(self._to_screen(*det[self.config.RETURN_HOME][0]))
                self._sleep(1.0)
                self._ensure_home()
                return

            if time.time() > deadline and not surrendered:
                self._log("battle running long — surrendering to continue")
                self._force_surrender(base)
                surrendered = True
                deadline = time.time() + 20  # give the results screen time to appear
            elif surrendered and time.time() > deadline:
                self._log("could not find Return Home — recovering to home")
                self._ensure_home()
                return

            self._sleep(3)

    def _force_surrender(self, base):
        """Tap Surrender + confirm to end a battle that won't finish on its own."""
        end = base.get(self.config.END_BTN)
        try:
            if end:
                self.auto.click(self._to_screen(*end[0]))
            else:
                self.auto.click(self._detect_single(self.config.END_BTN))
            self._sleep(0.6)
        except RuntimeError:
            self._log("surrender button not found")
        try:
            self.auto.click(self._detect_single(self.config.SURR_CONF))
            self._sleep(1.0)
        except RuntimeError:
            pass

    def _collect_post_game(self, totals):
        """Read the post-battle loot from the results screen (best effort)."""
        try:
            post_game = self._scan_post_game()
            totals["gold"] += int(post_game.get(self.config.POST_GOLD, 0))
            totals["elixir"] += int(post_game.get(self.config.POST_ELIXIR, 0))
            totals["delixir"] += int(post_game.get(self.config.POST_D_ELIXIR, 0))
        except RuntimeError:
            self._log("post-game loot not read")
        totals["attacks"] = totals.get("attacks", 0) + 1
        self._show_totals(totals)

    # ---- Farm loop (preserved notebook behaviour) ----

    def _farm_loop(self, targets, goals):
        g_goal, e_goal, de_goal = goals

        st_time = time.time()
        totals = {"gold": 0, "elixir": 0, "delixir": 0, "attacks": 0}

        self._set_status("farming")
        try:
            while not self._stop_event.is_set():
                # Check total goals
                if (
                    totals["gold"] > g_goal
                    and totals["elixir"] > e_goal
                    and totals["delixir"] > de_goal
                ):
                    e_time = time.time()
                    mins = (e_time - st_time) // 60
                    msg = f"Completed in {mins} min"
                    self._log(msg)
                    self._alert(msg)
                    break

                self._farm_once(targets, totals)

        except RuntimeError as e:
            if "Bot stopped" in str(e):
                self._log("Bot stopped cleanly")
            else:
                self._log(f"error: {e}")
                mins = (time.time() - st_time) // 60
                self._alert(f"error: {e}, in {mins} min")
            self._set_status("error")
        except Exception as e:
            self._log(f"error: {e}")
            mins = (time.time() - st_time) // 60
            self._alert(f"error: {e}, in {mins} min")
            self._set_status("error")
        finally:
            self._set_status("stopped")
            self._show_totals(totals)

    # ---- New modes (template-matching based) ----

    def _mode_collect(self):
        """
        Tap full gold/elixir collector bubbles on the home village. Uses captured
        templates if present, otherwise detects the bubbles by colour (no setup).
        """
        if not self._ensure_home():
            self._log("collect: not on home screen, skipping")
            return
        frame = self._grab()
        clicked = 0

        # Template path (only if the user captured them).
        if self.matcher is not None:
            for t in (self.config.T_COLLECT_GOLD,
                      self.config.T_COLLECT_ELIXIR,
                      self.config.T_COLLECT_DELIXIR):
                if self.matcher.exists(t):
                    clicked += self._tap_all_templates(frame, t)

        # Template-free colour path.
        if clicked == 0:
            clicked = self._collect_by_color(frame)

        self._log(f"collect: tapped {clicked} resource bubble(s)")

    def _collect_by_color(self, frame):
        """
        Tap gold (yellow) and elixir (pink) collect bubbles by colour — no
        templates needed. Restricted to the village area and small bubble-sized
        blobs to avoid the resource bars / menu rails. Tapping is harmless if a
        guess is wrong (just opens/closes a menu, which recovery handles).
        """
        h, w = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        ranges = {
            "gold":   (np.array([20, 120, 150]), np.array([34, 255, 255])),   # gold coin bubble
            "elixir": (np.array([140, 80, 150]), np.array([175, 255, 255])),  # pink elixir bubble
        }
        taps = []
        for (lo, hi) in ranges.values():
            mask = cv2.inRange(hsv, lo, hi)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
            cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts:
                x, y, cw, ch = cv2.boundingRect(c)
                area = cw * ch
                cx, cy = x + cw / 2, y + ch / 2
                bubble = 250 < area < 4000 and 0.6 < cw / max(ch, 1) < 1.8
                in_village = (0.14 * h < cy < 0.66 * h) and (0.12 * w < cx < 0.88 * w)
                if bubble and in_village:
                    taps.append((cx, cy))

        # De-duplicate nearby blobs.
        uniq = []
        for (cx, cy) in taps:
            if all(abs(cx - ux) > 60 or abs(cy - uy) > 60 for ux, uy in uniq):
                uniq.append((cx, cy))

        for (cx, cy) in uniq[:14]:
            if self._stop_event.is_set():
                break
            self.auto.click(self._to_screen(cx, cy))
            self._sleep(0.2)
        return len(uniq)

    def _find_green_button(self, frame, y_min_frac=0.55, y_max_frac=1.0,
                           x_min_frac=0.0, x_max_frac=1.0):
        """
        Find CoC's green action button (Upgrade / Confirm) by colour, so upgrades
        work WITHOUT any captured templates. Searches the given sub-region and
        returns the frame-coord center of the most button-like green blob, or None.
        """
        h, w = frame.shape[:2]
        y0, y1 = int(h * y_min_frac), int(h * y_max_frac)
        x0, x1 = int(w * x_min_frac), int(w * x_max_frac)
        roi = frame[y0:y1, x0:x1]
        if roi.size == 0:
            return None

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        # CoC's button green (bright, saturated green).
        mask = cv2.inRange(hsv, np.array([38, 90, 90]), np.array([85, 255, 255]))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        best = None
        for c in contours:
            x, y, cw, ch = cv2.boundingRect(c)
            area = cw * ch
            # Button-shaped: wider than tall, reasonable size.
            if area < 1500 or ch == 0:
                continue
            ar = cw / ch
            if ar < 1.3 or ar > 6.0:
                continue
            score = area
            if best is None or score > best[0]:
                best = (score, x0 + x + cw / 2, y0 + y + ch / 2)
        if best is None:
            return None
        return (best[1], best[2])

    def _tap_upgrade_button(self, frame):
        """Tap the Upgrade button: template if present, else green in the info panel."""
        if self.matcher is not None and self.matcher.exists(self.config.T_UPGRADE):
            return self._tap_template(frame, self.config.T_UPGRADE)
        if self.config.upgrade_green_fallback:
            # The Upgrade button sits in the bottom-right of the building info
            # panel (dark wood background) — search there to avoid grass.
            hit = self._find_green_button(frame, y_min_frac=0.78, y_max_frac=0.99,
                                          x_min_frac=0.50, x_max_frac=0.99)
            if hit:
                self.auto.click(self._to_screen(*hit))
                return True
        return False

    def _tap_confirm_button(self, frame):
        """
        Tap the cost-confirm button — TEMPLATE ONLY (no colour guess). This is
        the safety gate: we never blind-tap a green button to confirm, so the
        bot can't accidentally confirm a 'buy with gems' prompt or fire a
        phantom upgrade. Capture confirm_btn.png to enable real confirmations.
        """
        if self.matcher is not None and self.matcher.exists(self.config.T_CONFIRM):
            return self._tap_template(frame, self.config.T_CONFIRM)
        return False

    def _upgrade_scan_points(self):
        """Explicit tap points if configured, else an auto grid over the village."""
        if self.config.upgrade_tap_points:
            return list(self.config.upgrade_tap_points)
        cols, rows = self.config.upgrade_grid_cols, self.config.upgrade_grid_rows
        pts = []
        for r in range(rows):
            for c in range(cols):
                fx = (c + 1) / (cols + 1)
                fy = 0.28 + 0.5 * (r / max(1, rows - 1))  # central band of the base
                pts.append((fx, fy))
        return pts

    def _mode_upgrade(self):
        """
        Autonomously upgrade buildings: tap candidate buildings, and if an Upgrade
        button appears (detected by template OR green colour), confirm it when
        affordable. Needs no templates and no manual tap points — it auto-scans a
        grid over the village. Never blocks the cycle on failure.
        """
        if not self._ensure_home():
            self._log("upgrade: not on home screen, skipping")
            return

        # Need a way to recognise the Upgrade button: either a template or the
        # green-colour fallback. Otherwise skip — don't tap blindly.
        has_template = self.matcher is not None and self.matcher.exists(self.config.T_UPGRADE)
        if not has_template and not self.config.upgrade_green_fallback:
            self._log("upgrade: no upgrade_btn.png template — run capture_templates.py "
                      "(capture 'upgrade_btn' and 'confirm_btn'); skipping upgrades")
            return

        # Town-Hall-focused mode: just keep upgrading the TH (center of base).
        if self.config.upgrade_focus_townhall:
            self._upgrade_townhall()
            return

        points = self._upgrade_scan_points()
        done = 0
        opened = 0
        for (fx, fy) in points:
            if self._stop_event.is_set() or done >= self.config.upgrades_per_cycle:
                break
            if not self._ensure_home():
                return
            self.window.get_rect()
            # Select a building.
            self.auto.click(self._to_screen(fx * self.window.win_width,
                                            fy * self.window.win_height))
            self._sleep(0.8)

            # The green "Upgrade" button (hammer icon) floats above the selected
            # building's info panel. Tap it to open the upgrade confirm dialog.
            frame = self._grab()
            if not self._tap_template(frame, self.config.T_UPGRADE):
                self._ensure_home()
                continue
            opened += 1
            self._log("upgrade: opened a building's Upgrade dialog")
            self._sleep(1.2)

            # Follow the flow to the confirm dialog: tap the green "Confirm"
            # button (gold/elixir cost). It's TEMPLATE-MATCHED, so we only tap a
            # real Confirm — never a 'buy with gems' prompt (that button looks
            # different and won't match). If Confirm isn't there (can't afford /
            # no free builder), back out with Esc and try the next building.
            frame = self._grab()
            if self._tap_confirm_button(frame):
                done += 1
                self._log(f"upgrade: CONFIRMED upgrade ({done}/{self.config.upgrades_per_cycle})")
                self._sleep(1.5)
            else:
                self._log("upgrade: no Confirm (not affordable / no free builder) — backing out")
                self.auto.send_key("esc")
            self._ensure_home()

        if opened == 0:
            self._log("upgrade: no Upgrade button found on scanned buildings "
                      "(all maxed/busy, or the upgrade_btn template doesn't match this window size)")
        elif done == 0:
            self._log("upgrade: opened upgrade dialogs but nothing was affordable yet "
                      "— will retry as loot accumulates")

    def _upgrade_townhall(self):
        """
        Tap the Town Hall (center of the base) and upgrade it if a free builder
        and enough resources are available. If not affordable, it backs out and
        retries next cycle — so as farming accumulates loot, the upgrade will
        eventually go through on its own.
        """
        self.window.get_rect()
        # Tap the Town Hall and give the info panel time to slide up.
        self.auto.click(self._to_screen(self.config.th_tap_x * self.window.win_width,
                                        self.config.th_tap_y * self.window.win_height))
        self._sleep(1.2)

        # Verify an Upgrade button is actually present before doing anything.
        frame = self._grab()
        if not self._tap_upgrade_button(frame):
            self._log("upgrade(TH): no Upgrade button visible — TH not selected, "
                      "maxed, no free builder, or not enough loot. Skipping.")
            self._ensure_home()
            return
        self._sleep(1.2)

        frame = self._grab()
        if self._tap_confirm_button(frame):
            self._log("upgrade(TH): Town Hall upgrade confirmed")
            self._sleep(1.3)
        elif self.matcher is None or not self.matcher.exists(self.config.T_CONFIRM):
            # We opened the upgrade dialog but won't blind-confirm (gem-safety).
            self._log("upgrade(TH): opened upgrade dialog — capture 'confirm_btn' "
                      "template to let it confirm safely; backing out for now")
            self.auto.send_key("esc")
        else:
            # Confirm template exists but didn't match: no free builder / not
            # affordable. Back out and keep farming to fund it.
            self._log("upgrade(TH): can't upgrade yet (no free builder or not enough loot)")
            self.auto.send_key("esc")
        self._ensure_home()

    def _mode_gems(self):
        """Collect free gems: clear obstacles (trees/bushes/gem boxes) and tap the Gem Mine."""
        if self.matcher is None:
            return
        if not self._ensure_home():
            return

        # Gem Mine (if a template is provided and it's on screen)
        frame = self._grab()
        if self._tap_template(frame, self.config.T_GEM_MINE):
            self._sleep(0.8)
            frame = self._grab()
            self._tap_template(frame, self.config.T_COLLECT_GOLD)  # mine collect bubble (reuse)
            self._ensure_home()

        # Clear up to a few obstacles per cycle.
        for _ in range(3):
            if self._stop_event.is_set():
                return
            frame = self._grab()
            obstacle = self.matcher.find(frame, self.config.T_OBSTACLE) if self.matcher else None
            if obstacle is None:
                break
            cx, cy, _ = obstacle
            self.auto.click(self._to_screen(cx, cy))
            self._sleep(0.8)
            frame = self._grab()
            if self._tap_template(frame, self.config.T_REMOVE):
                self._sleep(0.6)
                frame = self._grab()
                self._tap_template(frame, self.config.T_CONFIRM)  # some removals confirm
                self._log("gems: cleared an obstacle")
                self._sleep(1.0)
            self._ensure_home()

    # ---- Full-auto orchestrator ----

    def _run_mode_safely(self, name, fn):
        """Run one mode; on any failure, log it and recover to home rather than dying."""
        if self._stop_event.is_set():
            return
        try:
            fn()
        except RuntimeError as e:
            if "Bot stopped" in str(e):
                raise
            self._log(f"{name}: recoverable error: {e}")
            self._ensure_home()
        except Exception as e:
            self._log(f"{name}: error: {e}")
            self._ensure_home()

    def _full_auto_loop(self, modes, targets, goals):
        g_goal, e_goal, de_goal = goals
        st_time = time.time()
        totals = {"gold": 0, "elixir": 0, "delixir": 0, "attacks": 0}

        self._set_status("farming")
        try:
            while not self._stop_event.is_set():
                if (
                    totals["gold"] > g_goal
                    and totals["elixir"] > e_goal
                    and totals["delixir"] > de_goal
                ):
                    mins = (time.time() - st_time) // 60
                    msg = f"Goals reached in {mins} min"
                    self._log(msg)
                    self._alert(msg)
                    break

                self._ensure_home()

                # Upgrade FIRST (before attacking) so the upgrade mechanism can
                # be watched on the home village while resources are still high.
                if "upgrade" in modes:
                    self._run_mode_safely("upgrade", self._mode_upgrade)
                if "collect" in modes:
                    self._run_mode_safely("collect", self._mode_collect)
                if "gems" in modes:
                    self._run_mode_safely("gems", self._mode_gems)

                if "farm" in modes:
                    for _ in range(max(1, self.config.attacks_per_cycle)):
                        if self._stop_event.is_set():
                            break
                        self._run_mode_safely("farm", lambda: self._farm_once(targets, totals))

                self._sleep(self.config.cycle_interval_sec)

        except RuntimeError as e:
            if "Bot stopped" in str(e):
                self._log("Bot stopped cleanly")
            else:
                self._log(f"fatal error: {e}")
                self._alert(f"fatal error: {e}")
            self._set_status("error")
        except Exception as e:
            self._log(f"fatal error: {e}")
            self._alert(f"fatal error: {e}")
            self._set_status("error")
        finally:
            self._set_status("stopped")
            self._show_totals(totals)
