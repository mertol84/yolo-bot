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


def is_low_health(frame, hp_pixel, red_threshold):
    """Median red of a 3x3 patch, so one noisy pixel can't trigger a heal. Frame is BGR."""
    y, x = hp_pixel
    patch = frame[max(y - 1, 0):y + 2, max(x - 1, 0):x + 2, 2]
    return float(np.median(patch)) < red_threshold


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


def validate_config(cfg, valid_keys=None):
    """Return a list of problems that would make the bot misbehave."""
    errors = []
    region = cfg.MONITOR
    if region["width"] < 100 or region["height"] < 100:
        errors.append("MONITOR width and height must be at least 100.")
    y, x = cfg.HP_PIXEL
    if not (0 <= y < region["height"] and 0 <= x < region["width"]):
        errors.append(f"HP_PIXEL {cfg.HP_PIXEL} is outside the capture region. It is (y, x), not (x, y).")
    if cfg.MOVE_MODE not in ("click", "force_move", "wasd"):
        errors.append(f"MOVE_MODE '{cfg.MOVE_MODE}' must be 'click', 'force_move' or 'wasd'.")
    if valid_keys is not None:
        used = [cfg.KEY_LIFE_FLASK, cfg.KEY_DODGE, cfg.KEY_SKILL_SWAP, cfg.KEY_HIGHLIGHT_ITEMS,
                *cfg.KEYS_SKILLS, *cfg.KEYS_WASD.values(), *cfg.UTILITY_FLASK_COOLDOWNS]
        errors += [f"Unknown key name '{k}'." for k in dict.fromkeys(used) if k not in valid_keys]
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
        self.attempts = 0

    def update(self, low, now):
        """Return 'heal', 'give_up' or None (carry on with other states)."""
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
    state: str = None              # "COMBAT", "LOOT" or None if there is nothing to engage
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
    """

    GAP = 2.0          # seconds a target can go undetected before it is forgotten
    MIN_OVERLAP = 0.5  # box overlap needed to be the same object as in the last frame

    def __init__(self, center, timeouts, boss_classes, radius, ignore_duration, escape_duration):
        self.center = center
        self.timeouts = timeouts  # seconds, for "LOOT", "COMBAT" and "BOSS"
        self.boss_classes = boss_classes
        self.radius = radius
        self.ignore_duration = ignore_duration
        self.escape_duration = escape_duration
        self.reset()

    def reset(self):
        self._tracks = []
        self._current = None
        self._last_now = None
        self._ignored = []  # (state, point, expiry)
        self._escape_until = -math.inf

    def choose(self, enemies, loot, now):
        if self._current and now - self._last_now <= self.GAP:
            self._current.engaged += now - self._last_now
        self._current, self._last_now = None, now
        self._ignored = [i for i in self._ignored if i[2] > now]
        visible = self._follow("COMBAT", enemies, now) + self._follow("LOOT", loot, now)
        self._tracks = [t for t in self._tracks if now - t.last_seen <= self.GAP]

        if now < self._escape_until:
            return Choice()
        candidates = [t for t in visible if not self._is_ignored(t)]
        if not candidates:
            return Choice()
        track = min(candidates, key=lambda t: (t.state != "COMBAT", math.dist(t.detection.center, self.center)))

        limit = self.timeouts["BOSS" if track.is_boss else track.state]
        if track.engaged >= limit:
            self._tracks.remove(track)
            self._ignored.append((track.state, track.detection.center, now + self.ignore_duration))
            self._escape_until = now + self.escape_duration
            return Choice(gave_up_on=track.detection, after=limit)
        self._current = track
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
        self._checkpoint = self.pos
        self._picture = None
        self._compared_at = 0.0

    def look(self, frame, now):
        """Returns True if the character is stuck; direction() then gives a new way to go."""
        if self._picture is not None and now - self._compared_at < self.stuck_interval:
            return False
        picture = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (320, 180))
        previous, self._picture, self._compared_at = self._picture, picture, now
        stuck = previous is not None and float(np.mean(cv2.absdiff(previous, picture))) < self.stuck_threshold
        if stuck:
            self.pos = self._checkpoint
            if self.heading is not None:
                self.blocked.add((self._cell(self.pos), self.heading))
            self.heading = None
        self._checkpoint = self.pos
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
