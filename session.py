"""Per-run output: a log file, screenshots of problems and a JSON summary."""
import json
import logging
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import cv2


def save_image(path, frame):
    """cv2.imwrite fails silently on non-ASCII Windows paths, so write the bytes ourselves."""
    ok, data = cv2.imencode(path.suffix, frame)
    if ok:
        path.write_bytes(data.tobytes())
    return ok


ALWAYS_SAVE = {"crash", "low_hp_pause"}  # screenshots exempt from the per-session limit


class Session:
    def __init__(self, root, max_screenshots=100, min_gap=5.0):
        self.dir = Path(root) / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.dir.mkdir(parents=True)
        self.max_screenshots = max_screenshots
        self.min_gap = min_gap
        self.last_shot = {}
        self.shots = 0
        self.events = Counter()
        self.state_seconds = Counter()
        self.frames = 0
        self.active_seconds = 0.0
        self.started = time.time()

        self.log = logging.getLogger("arpg_bot")
        self.log.setLevel(logging.INFO)
        self.log.propagate = False
        self._close_handlers()
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        for handler in (logging.StreamHandler(), logging.FileHandler(self.dir / "bot.log", encoding="utf-8")):
            handler.setFormatter(fmt)
            self.log.addHandler(handler)

    def _close_handlers(self):
        for handler in list(self.log.handlers):
            handler.close()
            self.log.removeHandler(handler)

    def event(self, name, message, frame=None, level=logging.INFO):
        self.events[name] += 1
        self.log.log(level, message)
        now = time.monotonic()
        if frame is None or (self.shots >= self.max_screenshots and name not in ALWAYS_SAVE):
            return
        if name != "crash" and now - self.last_shot.get(name, -1e9) < self.min_gap:
            return
        self.last_shot[name] = now
        self.shots += 1
        save_image(self.dir / f"{self.shots:03d}_{name}.png", frame)

    def frame_done(self, state, seconds):
        self.frames += 1
        self.active_seconds += seconds
        self.state_seconds[state] += seconds

    def close(self, reason):
        summary = {
            "started": datetime.fromtimestamp(self.started).isoformat(timespec="seconds"),
            "stop_reason": reason,
            "total_seconds": round(time.time() - self.started, 1),
            "active_seconds": round(self.active_seconds, 1),
            "frames": self.frames,
            "decisions_per_second": round(self.frames / self.active_seconds, 1) if self.active_seconds else 0,
            "seconds_per_state": {k: round(v, 1) for k, v in self.state_seconds.most_common()},
            "events": dict(self.events),
        }
        (self.dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        self.log.info("Stopped: %s. Session saved in %s", reason, self.dir)
        self._close_handlers()
        return summary
