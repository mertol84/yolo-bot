"""Decision logic with no Windows, screen or model dependencies, so it can be unit tested."""
import math
import random
from typing import NamedTuple

import cv2
import numpy as np


class Detection(NamedTuple):
    x1: float
    y1: float
    x2: float
    y2: float
    conf: float
    label: str

    @property
    def center(self):
        return int((self.x1 + self.x2) / 2), int((self.y1 + self.y2) / 2)


def _overlap(a, b):
    """Intersection over union of two boxes: 1 is identical, 0 is no overlap."""
    w = min(a.x2, b.x2) - max(a.x1, b.x1)
    h = min(a.y2, b.y2) - max(a.y1, b.y1)
    if w <= 0 or h <= 0:
        return 0.0
    both = w * h
    return both / ((a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - both)


def to_screen(x, y, region, margin=5):
    """Convert capture-region coordinates to screen coordinates, kept inside the region."""
    x = min(max(int(x), margin), region["width"] - 1 - margin)
    y = min(max(int(y), margin), region["height"] - 1 - margin)
    return region["left"] + x, region["top"] + y


def capture_problem(region, area):
    """Return what is wrong if the capture region isn't entirely inside the game's picture, else None.

    area is the picture's (left, top, right, bottom) on the screen.
    """
    left, top, right, bottom = area
    if (region["left"] >= left and region["top"] >= top and region["left"] + region["width"] <= right
            and region["top"] + region["height"] <= bottom):
        return None
    return (f"MONITOR covers more than the game, whose picture is at left={left}, top={top}, "
            f"width={right - left}, height={bottom - top}. Set MONITOR in config.py to match, or move the window back.")


def is_low_health(frame, hp_pixel, red_threshold, red_margin):
    """True unless the pixel is bright and clearly red: an emptied bar can be grey or white.

    Uses the median of a 3x3 patch, so one noisy pixel can't trigger a heal. Frame is BGR.
    """
    y, x = hp_pixel
    patch = frame[max(y - 1, 0):y + 2, max(x - 1, 0):x + 2].astype(int)
    red = patch[:, :, 2]
    excess = red - patch[:, :, :2].max(axis=2)
    return bool(np.median(red) < red_threshold or np.median(excess) < red_margin)


def is_dark(frame, threshold):
    return float(frame[::8, ::8].mean()) < threshold


def split_skill_keys(skill_keys, move_mode, wasd):
    """Return (usable, dropped): in WASD mode a movement key can't also be a skill."""
    taken = set(wasd.values()) if move_mode == "wasd" else set()
    return [k for k in skill_keys if k not in taken], [k for k in skill_keys if k in taken]


def free_window_position(region, monitors, sizes=((960, 540), (640, 360))):
    """Find (x, y, w, h) on any monitor that doesn't overlap region, or None."""
    left, top = region["left"], region["top"]
    right, bottom = left + region["width"], top + region["height"]
    frame_px = 40  # title bar and borders
    for w, h in sizes:
        ow, oh = w + frame_px, h + frame_px
        for m in monitors:
            m_right, m_bottom = m["left"] + m["width"], m["top"] + m["height"]
            for x in (m["left"], right, left - ow, m_right - ow):
                for y in (m["top"], bottom, top - oh, m_bottom - oh):
                    on_monitor = (x >= m["left"] and y >= m["top"]
                                  and x + ow <= m_right and y + oh <= m_bottom)
                    overlaps = x < right and x + ow > left and y < bottom and y + oh > top
                    if on_monitor and not overlaps:
                        return x, y, w, h
    return None


def validate_config(cfg, is_key=None, buttons=None):
    """Return a list of problems that would make the bot misbehave.

    is_key tells whether a key name is valid, and buttons are the valid mouse button names.
    """
    errors = []
    region = cfg.MONITOR
    if region["width"] < 100 or region["height"] < 100:
        errors.append("MONITOR width and height must be at least 100.")
    y, x = cfg.HP_PIXEL
    if not (0 <= y < region["height"] and 0 <= x < region["width"]):
        errors.append(f"HP_PIXEL {cfg.HP_PIXEL} is outside the capture region. It is (y, x), not (x, y).")
    x, y = cfg.CHARACTER_POS
    if not (0 <= x < region["width"] and 0 <= y < region["height"]):
        errors.append(f"CHARACTER_POS {cfg.CHARACTER_POS} is outside the capture region. It is (x, y).")
    if cfg.MOVE_MODE == "force_move" and cfg.MOUSE_SKILL_3 == cfg.MOUSE_FORCE_MOVE:
        errors.append(f"MOUSE_FORCE_MOVE and MOUSE_SKILL_3 are both '{cfg.MOUSE_SKILL_3}', so moving would use the "
                      "skill. Rebind one of them, or set MOUSE_SKILL_3 = None if there is no skill on that button.")
    if cfg.MOVE_MODE not in ("click", "force_move", "wasd"):
        errors.append(f"MOVE_MODE '{cfg.MOVE_MODE}' must be 'click', 'force_move' or 'wasd'.")
    for name in ("HOTKEY_TOGGLE_PAUSE", "HOTKEY_KILL_SWITCH"):
        if "+" in getattr(cfg, name) or "," in getattr(cfg, name):
            errors.append(f"{name} '{getattr(cfg, name)}' must be a single key, not a combination.")
    if is_key is not None:
        used = [cfg.KEY_LIFE_FLASK, cfg.KEY_DODGE, cfg.KEY_SKILL_SWAP, cfg.KEY_HIGHLIGHT_ITEMS,
                *cfg.KEYS_SKILLS, *cfg.KEYS_WASD.values(), *cfg.UTILITY_FLASK_COOLDOWNS]
        errors += [f"Unknown key name '{k}'." for k in dict.fromkeys(used) if not is_key(k)]
    if buttons is not None:
        for name in ("MOUSE_MOVE_CLICK", "MOUSE_FORCE_MOVE", "MOUSE_SKILL_1", "MOUSE_SKILL_2", "MOUSE_SKILL_3",
                     "MOUSE_INTERACT"):
            if name == "MOUSE_SKILL_3" and cfg.MOUSE_SKILL_3 is None:
                continue
            if getattr(cfg, name) not in list(buttons):
                errors.append(f"{name} '{getattr(cfg, name)}' must be one of: {', '.join(buttons)}.")
    return errors


class HealthMonitor:
    """Limits healing: cooldown, back-off after repeated failures, then give up."""

    def __init__(self, cooldown, max_attempts, retry_delay, give_up_after):
        self.cooldown = cooldown
        self.max_attempts = max_attempts
        self.retry_delay = retry_delay
        self.give_up_after = give_up_after
        self.last_heal = -math.inf
        self.reset()

    def reset(self):
        self.low_since = None
        self.unknown_since = None
        self.attempts = 0

    def update(self, low, now):
        """Return 'heal', 'give_up' or None (carry on with other states).

        low is None while health can't be read; that time doesn't count towards giving up.
        """
        if low is None:
            if self.unknown_since is None:
                self.unknown_since = now
            return None
        if self.unknown_since is not None:
            if self.low_since is not None:
                self.low_since += now - self.unknown_since
            self.unknown_since = None
        if not low:
            self.reset()
            return None
        if self.low_since is None:
            self.low_since = now
        if now - self.low_since >= self.give_up_after:
            return "give_up"
        since_heal = now - self.last_heal
        if self.attempts >= self.max_attempts:
            if since_heal < self.retry_delay:
                return None
            self.attempts = 0
        if since_heal < self.cooldown:
            return None
        self.attempts += 1
        self.last_heal = now
        return "heal"


class Choice(NamedTuple):
    state: str = None              # "COMBAT", "LOOT", "HOLD" (stay put) or None if there is nothing to engage
    target: Detection = None
    gave_up_on: Detection = None   # set on the frame a target is abandoned
    after: float = 0.0             # the time limit it reached


class _Track:
    """One object followed across frames, with the time spent engaging it."""

    def __init__(self, state, detection, now):
        self.state = state
        self.detection = detection
        self.anchor = detection.center
        self.last_seen = now
        self.engaged = 0.0
        self.is_boss = False


class Engagement:
    """Chooses what to fight or loot, and gives up on targets that can't be killed or reached.

    Call choose() once per frame. Enemies come before loot, then the closest to center wins.
    Each target has its own timer, which only runs while it is the one being engaged and
    restarts if it moves more than radius pixels.

    A detector misses enemies in some frames. So when the last one disappears, the choice is HOLD for
    lost_wait seconds, instead of walking off or looting in the middle of a fight.
    """

    GAP = 2.0          # seconds a target can go undetected before it is forgotten
    MIN_OVERLAP = 0.5  # box overlap needed to be the same object as in the last frame

    def __init__(self, center, timeouts, boss_classes, radius, ignore_duration, escape_duration,
                 lost_wait=0.0):
        self.center = center
        self.timeouts = timeouts  # seconds, for "LOOT", "COMBAT" and "BOSS"
        self.boss_classes = boss_classes
        self.radius = radius
        self.ignore_duration = ignore_duration
        self.escape_duration = escape_duration
        self.lost_wait = lost_wait
        self.reset()

    def reset(self):
        self._tracks = []
        self._current = None
        self._last_now = None
        self._ignored = []  # (state, point, expiry)
        self._escape_until = -math.inf
        self._hold_until = -math.inf
        self._fighting = None  # the last enemy chosen

    def pan(self, dx, dy):
        """Move remembered positions along with the scenery when the camera moves.

        Timer anchors stay in screen coordinates on purpose: getting closer to a target moves it on
        screen, which restarts its timer, so the walk there doesn't count against it.
        """
        if not dx and not dy:
            return
        self._ignored = [(state, (x + dx, y + dy), expiry) for state, (x, y), expiry in self._ignored]
        for track in self._tracks:
            d = track.detection
            track.detection = d._replace(x1=d.x1 + dx, y1=d.y1 + dy, x2=d.x2 + dx, y2=d.y2 + dy)

    def choose(self, enemies, loot, now):
        if self._current and now - self._last_now <= self.GAP:
            self._current.engaged += now - self._last_now
        self._current, self._last_now = None, now
        self._ignored = [i for i in self._ignored if i[2] > now]
        # Before matching, or a detection could revive an expired track along with its old timer.
        self._tracks = [t for t in self._tracks if now - t.last_seen <= self.GAP]
        visible = self._follow("COMBAT", enemies, now) + self._follow("LOOT", loot, now)

        if now < self._escape_until:
            return Choice()
        candidates = [t for t in visible if not self._is_ignored(t)]
        if now < self._hold_until and not any(t.state == "COMBAT" for t in candidates):
            # Its timer keeps running, or flickering would double the time spent on something that isn't an enemy.
            self._current = self._fighting
            return Choice("HOLD")
        if not candidates:
            return Choice()
        track = min(candidates, key=lambda t: (t.state != "COMBAT", math.dist(t.detection.center, self.center)))

        limit = self.timeouts["BOSS" if track.is_boss else track.state]
        if track.engaged >= limit:
            self._tracks.remove(track)
            self._ignored.append((track.state, track.detection.center, now + self.ignore_duration))
            self._escape_until = now + self.escape_duration
            self._hold_until = -math.inf
            return Choice(gave_up_on=track.detection, after=limit)
        self._current = track
        if track.state == "COMBAT":
            self._fighting, self._hold_until = track, now + self.lost_wait
        return Choice(track.state, track.detection)

    def _follow(self, state, detections, now):
        """Match detections to known tracks and return the visible tracks.

        Most recently seen tracks match first, then best overlap. Otherwise a dead enemy's
        track could claim the next enemy that steps into its place, along with its timer.
        """
        pairs = sorted(((t.last_seen, _overlap(t.detection, d), ti, di)
                        for ti, t in enumerate(self._tracks) if t.state == state
                        for di, d in enumerate(detections)), reverse=True)
        matched, used = {}, set()
        for _, overlap, ti, di in pairs:
            if overlap >= self.MIN_OVERLAP and di not in matched and ti not in used:
                matched[di] = self._tracks[ti]
                used.add(ti)

        visible = []
        for di, detection in enumerate(detections):
            track = matched.get(di)
            if track is None:
                track = _Track(state, detection, now)
                self._tracks.append(track)
            track.detection, track.last_seen = detection, now
            # Once seen as a boss, always a boss: one mislabelled frame must not shorten the fight.
            track.is_boss = track.is_boss or (state == "COMBAT" and detection.label in self.boss_classes)
            if math.dist(detection.center, track.anchor) > self.radius:
                track.anchor, track.engaged = detection.center, 0.0
            visible.append(track)
        return visible

    def _is_ignored(self, track):
        return any(state == track.state and math.dist(track.detection.center, point) <= self.radius
                   for state, point, _ in self._ignored)


class CameraMotion:
    """Estimates how far the scenery moved on screen since the previous frame."""

    # Frames are shrunk to this. phaseCorrelate pads other sizes, and padding to an odd size skews every result.
    SIZE = (216, 120)
    MIN_RESPONSE = 0.3  # match quality (about 0-1) below which the estimate is not trusted
    MIN_CONTRAST = 1.0  # a flat picture shows no motion and gives random estimates

    def __init__(self):
        self.window = cv2.createHanningWindow(self.SIZE, cv2.CV_32F)
        self.reset()

    def reset(self):
        self.prev = None

    def shift(self, frame):
        """Return (dx, dy) in frame pixels, or (0, 0) if it can't be told."""
        h, w = frame.shape[:2]
        # Only the middle: the HUD around the edges never moves and would hide the motion.
        view = frame[h // 10:h * 3 // 4, w * 3 // 20:w * 17 // 20]
        small = cv2.resize(cv2.cvtColor(view, cv2.COLOR_BGR2GRAY), self.SIZE, interpolation=cv2.INTER_AREA)
        prev, self.prev = self.prev, small.astype(np.float32)
        if prev is None or min(prev.std(), self.prev.std()) < self.MIN_CONTRAST:
            return 0.0, 0.0
        (dx, dy), response = cv2.phaseCorrelate(prev, self.prev, self.window)
        if response < self.MIN_RESPONSE:
            return 0.0, 0.0
        return dx * view.shape[1] / self.SIZE[0], dy * view.shape[0] / self.SIZE[1]


class Explorer:
    """Walks in one direction at a time, preferring areas not visited yet.

    Position is only estimated from time spent walking; it is a rough guide, not a map.
    While walking, call look() with each frame. If the picture has hardly changed since the last
    comparison, the walk since then is undone and that direction is remembered as blocked.
    """

    HEADINGS = [(math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)) for i in range(8)]

    def __init__(self, heading_seconds, stuck_interval, stuck_threshold, cell_seconds=2.0, rng=random):
        self.heading_seconds = heading_seconds
        self.stuck_interval = stuck_interval
        self.stuck_threshold = stuck_threshold
        self.cell_seconds = cell_seconds
        self.rng = rng
        self.new_area()

    def new_area(self):
        """Forget everything: the map no longer matches where the character is."""
        self.pos = (0.0, 0.0)
        self.heading = None
        self.remaining = 0.0
        self.visits = {}
        self.blocked = set()
        self.interrupted()

    def interrupted(self):
        """Walking stopped for a fight or pause. Keep the distance covered and restart the comparison."""
        self._keep_walk()
        self._picture = None
        self._compared_at = 0.0

    def _keep_walk(self):
        self._checkpoint = self.pos
        self._new_visits = []  # cells counted since the checkpoint

    def _undo_walk(self):
        self.pos = self._checkpoint
        for cell in self._new_visits:
            self.visits[cell] -= 1
            if not self.visits[cell]:
                del self.visits[cell]

    def look(self, frame, now):
        """Returns True if the character is stuck; direction() then gives a new way to go."""
        if self._picture is not None and now - self._compared_at < self.stuck_interval:
            return False
        picture = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (320, 180))
        previous, self._picture, self._compared_at = self._picture, picture, now
        stuck = previous is not None and float(np.mean(cv2.absdiff(previous, picture))) < self.stuck_threshold
        if stuck:
            self._undo_walk()
            if self.heading is not None:
                self.blocked.add((self._cell(self.pos), self.heading))
            self.heading = None
        self._keep_walk()
        return stuck

    def _cell(self, pos):
        return tuple(round(v / self.cell_seconds) for v in pos)

    def _choose(self):
        here = self._cell(self.pos)

        def cost(i):
            dx, dy = self.HEADINGS[i]
            ahead = (self.pos[0] + dx * 1.5 * self.cell_seconds, self.pos[1] + dy * 1.5 * self.cell_seconds)
            return ((here, i) in self.blocked, self.visits.get(self._cell(ahead), 0), self.rng.random())

        self.heading = min(range(8), key=cost)
        self.remaining = self.heading_seconds

    def direction(self):
        if self.heading is None or self.remaining <= 0:
            self._choose()
        return self.HEADINGS[self.heading]

    def walked(self, seconds):
        dx, dy = self.HEADINGS[self.heading]
        self.pos = (self.pos[0] + dx * seconds, self.pos[1] + dy * seconds)
        self.remaining -= seconds
        cell = self._cell(self.pos)
        self.visits[cell] = self.visits.get(cell, 0) + 1
        self._new_visits.append(cell)
