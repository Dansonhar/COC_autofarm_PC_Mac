"""
Template matcher.

Detects UI elements the YOLO model was never trained on (upgrade button,
confirm dialog, obstacles, resource-collect bubbles, etc.) by matching small
reference screenshots you capture from your own game with capture_templates.py.

Frames coming in are LOGICAL-pixel BGR images from WindowManager.capture_window(),
so the (cx, cy) returned here use the same coordinate convention as the YOLO
detections in bot.py: add window.win_left / win_top to get absolute screen coords.

Design goals:
  - Never raise on a missing template — return None / [] so callers skip the
    feature instead of crashing ("no fails").
  - Multi-scale matching so small resolution differences don't break detection.
"""

import logging
import os

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class TemplateMatcher:
    def __init__(self, config):
        self.config = config
        self.dir = os.path.join(os.path.dirname(__file__), config.template_dir)
        self.threshold = config.match_threshold
        # Wide scale range: the emulator window can be resized, so a template
        # captured at one size must still match at others.
        self.scales = (1.0, 0.9, 1.1, 0.8, 1.2, 0.7, 1.35, 0.6, 1.5, 1.75, 2.0, 0.5)
        self._cache = {}      # name -> grayscale template ndarray
        self._missing = set()  # names we've already warned about

    # ---- loading ----

    def _path(self, name):
        return os.path.join(self.dir, f"{name}.png")

    def _load(self, name):
        """Return a grayscale template ndarray, or None if the file is absent."""
        if name in self._cache:
            return self._cache[name]
        path = self._path(name)
        if not os.path.exists(path):
            if name not in self._missing:
                logger.info(f"Template '{name}.png' not found in {self.dir} — feature using it will be skipped.")
                self._missing.add(name)
            self._cache[name] = None
            return None
        img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if img is None:
            logger.warning(f"Template '{path}' could not be read (corrupt?). Skipping.")
            self._cache[name] = None
            return None
        self._cache[name] = img
        return img

    def exists(self, name):
        return self._load(name) is not None

    # ---- matching ----

    def find(self, frame, name, threshold=None):
        """
        Best single match for `name` in `frame`.
        Returns (cx, cy, score) in frame-logical coords, or None.
        """
        results = self._match_raw(frame, name, threshold, single=True)
        return results[0] if results else None

    def find_all(self, frame, name, threshold=None, max_results=20):
        """
        All non-overlapping matches for `name`.
        Returns list of (cx, cy, score), best first.
        """
        return self._match_raw(frame, name, threshold, single=False, max_results=max_results)

    def _match_raw(self, frame, name, threshold, single, max_results=20):
        tmpl = self._load(name)
        if tmpl is None:
            return []
        if threshold is None:
            threshold = self.threshold

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        fh, fw = gray.shape[:2]

        best_for_single = None
        all_hits = []  # (score, cx, cy, w, h)

        for scale in self.scales:
            th = max(1, int(tmpl.shape[0] * scale))
            tw = max(1, int(tmpl.shape[1] * scale))
            if th > fh or tw > fw:
                continue
            t = cv2.resize(tmpl, (tw, th)) if scale != 1.0 else tmpl

            res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)

            if single:
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                if max_val >= threshold and (best_for_single is None or max_val > best_for_single[0]):
                    cx = max_loc[0] + tw / 2
                    cy = max_loc[1] + th / 2
                    best_for_single = (max_val, cx, cy)
            else:
                ys, xs = np.where(res >= threshold)
                for (x, y) in zip(xs, ys):
                    all_hits.append((float(res[y, x]), x + tw / 2, y + th / 2, tw, th))

        if single:
            return [(best_for_single[1], best_for_single[2], best_for_single[0])] if best_for_single else []

        # Non-max suppression for find_all: keep highest-score hits, drop
        # anything whose center is within ~half a template of an accepted hit.
        all_hits.sort(key=lambda h: h[0], reverse=True)
        kept = []
        for score, cx, cy, w, h in all_hits:
            if all(abs(cx - k[0]) > w / 2 or abs(cy - k[1]) > h / 2 for k in kept):
                kept.append((cx, cy, score))
                if len(kept) >= max_results:
                    break
        return kept
