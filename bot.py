import logging
import sys
import threading
import time
from pathlib import Path

# Before the other imports: some of them fail on other systems with a confusing error.
if __name__ == "__main__" and sys.platform != "win32":
    raise SystemExit("This bot only runs on Windows.")

import cv2
import keyboard
import mss
import numpy as np
import pydirectinput
from ultralytics import YOLO

import config
import logic
from game_input import BUTTON_CODES, DEBUG_TITLE, GameInput, GameWindow, is_key, on_key_press, wait_for_window
from session import Session

# pydirectinput only does the mouse; keys are sent with keyboard. Reduce its default delay for faster ARPG reactions
pydirectinput.PAUSE = 0.01

ROOT = Path(__file__).resolve().parent


class ARPGBot:
    def __init__(self):
        errors = logic.validate_config(config, is_key, BUTTON_CODES)
        if errors:
            raise SystemExit("Fix config.py first:\n  - " + "\n  - ".join(errors))

        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.stop_reason = "finished"
        self.state = "EXPLORE"
        self.frame = None  # the last one, for screenshots; None if another window was seen covering it
        self.last_skill2_time = 0.0
        self.last_skill3_time = 0.0
        self.last_rotation_time = 0.0
        self.last_swap_time = 0.0
        self.last_flask = {}
        self.skill_index = 0
        self.hp_covered = False
        self.debug_pos = None
        self.debug_shown = False

        # Model labels are lowercased too, so capitals in config.py don't matter.
        self.enemy_classes, self.loot_classes, boss_classes = (
            {name.lower() for name in names}
            for names in (config.ENEMY_CLASSES, config.LOOT_CLASSES, config.BOSS_CLASSES))

        self.health = logic.HealthMonitor(config.HEAL_COOLDOWN, config.HEAL_MAX_ATTEMPTS,
                                          config.HEAL_RETRY_DELAY, config.LOW_HP_PAUSE_AFTER)
        self.engagement = logic.Engagement(
            config.CHARACTER_POS,
            {"LOOT": config.LOOT_TIMEOUT, "COMBAT": config.ENEMY_TIMEOUT, "BOSS": config.BOSS_TIMEOUT},
            boss_classes, config.TARGET_RADIUS, config.TARGET_IGNORE_DURATION, config.ESCAPE_DURATION,
            config.ENEMY_LOST_WAIT)
        self.camera = logic.CameraMotion()
        self.explorer = logic.Explorer(config.EXPLORE_HEADING_SECONDS, config.STUCK_CHECK_INTERVAL,
                                       config.STUCK_DIFF_THRESHOLD)
        self.skill_keys, dropped = logic.split_skill_keys(config.KEYS_SKILLS, config.MOVE_MODE, config.KEYS_WASD)

        self.window = GameWindow(config.GAME_WINDOW_TITLE)
        self.input = GameInput(pydirectinput, self.window, self.stop_event, self.pause_event, config.MONITOR)
        self.session = Session(ROOT / "logs")
        self.log = self.session.log
        if dropped:
            self.log.warning("WASD mode: skills on %s are disabled because those keys move the character.", dropped)

        self.model = self.load_model()
        on_key_press(config.HOTKEY_TOGGLE_PAUSE, self.toggle_pause)
        on_key_press(config.HOTKEY_KILL_SWITCH, self.stop)

    def load_model(self):
        path = ROOT / config.MODEL_PATH
        if path.exists():
            self.log.info("Loading custom model: %s", config.MODEL_PATH)
            model = YOLO(str(path))
        else:
            self.log.warning("'%s' not found. Falling back to 'yolo11n.pt', which only tests the pipeline.",
                             config.MODEL_PATH)
            model = YOLO("yolo11n.pt")

        labels = {name.lower() for name in model.names.values()}
        if not labels & self.enemy_classes:
            self.log.warning("This model has no class from ENEMY_CLASSES: COMBAT will never trigger.")
        if not labels & self.loot_classes:
            self.log.warning("This model has no class from LOOT_CLASSES: LOOT will never trigger.")
        unused = sorted(labels - self.enemy_classes - self.loot_classes)
        if unused:
            self.log.warning("Ignoring %d model classes not listed in config.py: %s%s",
                             len(unused), ", ".join(unused[:10]), " ..." if len(unused) > 10 else "")
        return model

    # --- Controls -------------------------------------------------------------
    def toggle_pause(self):
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.log.info("Bot RESUMED")
        else:
            self.pause_event.set()
            self.log.info("Bot PAUSED")

    def stop(self, reason="kill switch"):
        self.stop_reason = reason
        self.stop_event.set()

    def reset_tracking(self):
        """Forget timers after an interruption so old readings aren't compared with new ones."""
        self.health.reset()
        self.engagement.reset()
        self.camera.reset()
        self.explorer.interrupted()

    # --- Perception -----------------------------------------------------------
    def detect(self, frame):
        results = self.model(frame, conf=config.CONF_THRESHOLD, verbose=False)[0]
        enemies, loot = [], []
        for box in results.boxes:
            label = self.model.names[int(box.cls[0])].lower()
            detection = logic.Detection(*box.xyxy[0].tolist(), float(box.conf[0]), label)
            if label in self.enemy_classes:
                enemies.append(detection)
            elif label in self.loot_classes:
                loot.append(detection)
        return results, enemies, loot

    # --- State machine --------------------------------------------------------
    def hp_visible(self):
        """False if another window covers the pixels that health is read from."""
        y, x = config.HP_PIXEL
        return self.input.patch_in_game(x, y)

    def read_health(self, frame, visible):
        """Return whether health is low, or None if it can't be read."""
        if not visible:
            if not self.hp_covered:
                self.session.event("hp_covered", "Another window covers HP_PIXEL: no healing until it is visible "
                                   "again.", level=logging.WARNING)
            self.hp_covered = True
            return None
        if self.hp_covered:
            self.log.info("HP_PIXEL is visible again.")
        self.hp_covered = False
        return logic.is_low_health(frame, config.HP_PIXEL, config.HP_RED_THRESHOLD, config.HP_RED_MARGIN)

    def decide(self, frame, enemies, loot, now, hp_was_visible=True):
        """Return (state, target). hp_was_visible is hp_visible() from before the frame was grabbed."""
        if logic.is_dark(frame, config.DARK_SCREEN_THRESHOLD):
            self.reset_tracking()
            self.explorer.new_area()
            return "WAIT", None

        self.engagement.pan(*self.camera.shift(frame))
        # Checked on both sides of the grab, in case something covered it for only part of that time.
        visible = hp_was_visible and self.hp_visible()
        low = self.read_health(frame, visible)
        shot = frame if visible else None  # never save what another window shows
        action = self.health.update(low, now)
        if action == "give_up":
            self.health.reset()
            self.pause_event.set()
            self.session.event("low_hp_pause", "HP has read low for too long: the character may be dead, or HP_PIXEL "
                               f"is wrong. Paused; press {config.HOTKEY_TOGGLE_PAUSE.upper()} to resume.",
                               shot, logging.WARNING)
            return "WAIT", None
        if action == "heal":
            return "HEAL", None

        choice = self.engagement.choose(enemies, loot, now)
        if choice.gave_up_on:
            self.session.event("target_timeout", f"Gave up on '{choice.gave_up_on.label}' at "
                               f"{choice.gave_up_on.center} after {choice.after}s, moving on", shot, logging.WARNING)
        if choice.state:
            self.explorer.interrupted()
            return choice.state, choice.target

        return ("UNSTUCK" if self.explorer.look(frame, now) else "EXPLORE"), None

    def act(self, state, target, frame, now):
        if state == "HEAL":
            if self.input.press(config.KEY_LIFE_FLASK):
                self.session.event("heal", f"HEAL: used life flask ({config.KEY_LIFE_FLASK})")
        elif state == "COMBAT":
            self.fight(target, now)
        elif state == "LOOT":
            self.pick_up(target)
        elif state == "UNSTUCK":
            self.session.event("stuck", "UNSTUCK: screen not changing, dodging in a new direction",
                               None if self.hp_covered else frame)
            self.explore(dodge=True)
        elif state == "EXPLORE":
            self.explore()
        else:  # HOLD or WAIT
            self.input.wait(0.1)

    def pick_up(self, target):
        key = config.KEY_HIGHLIGHT_ITEMS if config.HOLD_HIGHLIGHT_WHILE_LOOTING else None
        if self.input.click_at(*target.center, config.MOUSE_INTERACT, with_key=key):
            self.session.events["loot_click"] += 1
        self.input.wait(0.2)

    def fight(self, target, now):
        if not self.input.click_at(*target.center, config.MOUSE_SKILL_1):
            return
        if now - self.last_skill2_time > config.SKILL_2_COOLDOWN:
            if self.input.click(config.MOUSE_SKILL_2):
                self.last_skill2_time = now
        if config.MOUSE_SKILL_3 and now - self.last_skill3_time > config.SKILL_3_COOLDOWN:
            if self.input.click(config.MOUSE_SKILL_3):
                self.last_skill3_time = now
        if self.skill_keys and now - self.last_rotation_time > config.SKILL_ROTATION_COOLDOWN:
            if self.input.press(self.skill_keys[self.skill_index % len(self.skill_keys)]):
                self.skill_index += 1
                self.last_rotation_time = now
        for key, cooldown in config.UTILITY_FLASK_COOLDOWNS.items():
            if now - self.last_flask.get(key, 0.0) > cooldown:
                if self.input.press(key):
                    self.last_flask[key] = now
        if config.SKILL_SWAP_INTERVAL and now - self.last_swap_time > config.SKILL_SWAP_INTERVAL:
            if self.input.press(config.KEY_SKILL_SWAP):
                self.last_swap_time = now

    def explore(self, dodge=False, duration=0.35):
        dx, dy = self.explorer.direction()
        radius = config.MONITOR["height"] * config.EXPLORE_RADIUS
        if self.move_character(dx * radius, dy * radius, duration, dodge):
            self.explorer.walked(duration)

    def move_character(self, dx, dy, duration, dodge=False):
        """Move by an offset from the character using the configured MOVE_MODE."""
        if config.MOVE_MODE == "wasd":
            keys = []
            if abs(dx) > 40:
                keys.append(config.KEYS_WASD["right" if dx > 0 else "left"])
            if abs(dy) > 40:
                keys.append(config.KEYS_WASD["down" if dy > 0 else "up"])
            if dodge:
                keys.append(config.KEY_DODGE)
            return self.input.hold(keys, duration)

        button = config.MOUSE_FORCE_MOVE if config.MOVE_MODE == "force_move" else config.MOUSE_MOVE_CLICK
        x, y = config.CHARACTER_POS[0] + dx, config.CHARACTER_POS[1] + dy
        if not self.input.move_to(x, y):
            return False
        if dodge:
            self.input.press(config.KEY_DODGE)
        return self.input.click(button) and self.input.wait(duration)

    # --- Debug window ---------------------------------------------------------
    def setup_debug_window(self, monitors):
        if not config.SHOW_DEBUG_WINDOW:
            return
        self.debug_pos = logic.free_window_position(config.MONITOR, monitors)
        if self.debug_pos is None:
            self.log.warning("Debug window is off: there is no free screen space outside the capture area, and the "
                             "bot would detect and click its own preview. Use a smaller game window or a second "
                             "monitor to see it.")
            return
        cv2.namedWindow(DEBUG_TITLE, cv2.WINDOW_AUTOSIZE)
        cv2.moveWindow(DEBUG_TITLE, *self.debug_pos[:2])

    def pump_debug_window(self):
        """Keeps the window responsive; ESC while it is focused quits, even when paused."""
        if self.debug_pos and cv2.waitKey(1) & 0xFF == 27:
            self.stop("ESC in debug window")

    def draw_debug(self, results):
        if self.debug_pos and self.debug_shown and cv2.getWindowProperty(DEBUG_TITLE, cv2.WND_PROP_VISIBLE) < 1:
            # imshow would reopen it at a default position, maybe over the game.
            self.debug_pos = None
            self.log.info("Debug window closed; it stays off until the next start.")
        if self.debug_pos:
            annotated = results.plot()
            cv2.putText(annotated, f"STATE: {self.state}", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2)
            cv2.imshow(DEBUG_TITLE, cv2.resize(annotated, self.debug_pos[2:]))
            self.debug_shown = True

    # --- Main loop ------------------------------------------------------------
    def wait_for_game(self):
        self.log.info("Move mode: %s | Life flask: %s | Skills: %s",
                      config.MOVE_MODE, config.KEY_LIFE_FLASK, self.skill_keys)
        self.log.info("%s = pause/resume | %s = kill switch | mouse to the top-left screen corner = stop",
                      config.HOTKEY_TOGGLE_PAUSE.upper(), config.HOTKEY_KILL_SWITCH.upper())
        title = wait_for_window(self.window, self.stop_event, self.pause_event, self.log.info)
        if title:
            self.log.info("Locked onto window: '%s'. Input is only sent while it is focused.", title)

    def idle_reason(self):
        """Return (event, message) if the bot must not look at the screen or send input now, else None."""
        if self.input.stuck:
            return "release_failed", f"Waiting, no new input is sent. Still trying to release: {self.input.stuck}"
        if self.pause_event.is_set():
            return "paused", None  # already logged by whatever paused it
        if not self.window.focused():
            return "focus_lost", "Game window lost focus: waiting, no input is sent."
        problem = logic.capture_problem(config.MONITOR, self.window.client_area())
        return ("capture_mismatch", f"Waiting, no input is sent. {problem}") if problem else None

    def step(self, frame, hp_was_visible=True):
        started = time.monotonic()
        hp_was_visible = hp_was_visible and self.hp_visible()
        self.frame = frame if hp_was_visible else None
        results, enemies, loot = self.detect(frame)
        if self.stop_event.is_set():
            return
        enemies, loot = ([d for d in found if self.input.in_game(*d.center)] for found in (enemies, loot))
        now = time.monotonic()
        self.state, target = self.decide(frame, enemies, loot, now, hp_was_visible)
        self.act(self.state, target, frame, now)
        self.draw_debug(results)
        self.session.frame_done(self.state, time.monotonic() - started)

    def loop(self, sct):
        previous = reported = None
        while not self.stop_event.is_set():
            self.pump_debug_window()
            if self.input.stuck:
                self.input.release_all()
            reason = self.idle_reason()
            if reason:
                if not previous:
                    self.reset_tracking()
                if not self.window.exists():
                    self.session.event("game_closed", "The game window has closed.", self.frame, logging.WARNING)
                    self.stop("game window closed")
                elif reason == previous and reason != reported:  # settled, so dragging a window logs once
                    if reason[1]:
                        self.session.event(*reason, level=logging.WARNING)
                    reported = reason
                previous = reason
                self.stop_event.wait(0.1)
                continue
            previous = reported = None
            hp_was_visible = self.hp_visible()
            frame = np.array(sct.grab(config.MONITOR))[:, :, :3].copy()
            # Any of these may have changed during the grab.
            if not self.stop_event.is_set() and not self.idle_reason():
                self.step(frame, hp_was_visible)

    def release_inputs(self):
        """The last chance to release everything, so it tries for about a second."""
        if not self.input.release_all(attempts=20):
            self.session.event("release_failed", f"Could not release: {self.input.stuck}. Press and release it "
                               "yourself.", level=logging.ERROR)

    def run(self):
        try:
            self.wait_for_game()
            with mss.mss() as sct:  # also switches Windows to real pixel coordinates, which loop() relies on
                self.setup_debug_window(sct.monitors[1:])
                self.loop(sct)
        except pydirectinput.FailSafeException:
            self.stop("mouse moved to the top-left corner")
        except KeyboardInterrupt:
            self.stop("Ctrl+C")
        except Exception as error:
            self.stop(f"crash: {error!r}")
            self.session.event("crash", "The bot crashed", self.frame, logging.ERROR)
            self.log.exception("Details:")
            raise
        finally:
            for cleanup in (self.release_inputs, keyboard.unhook_all, cv2.destroyAllWindows):
                try:
                    cleanup()
                except (Exception, KeyboardInterrupt):  # the other steps must still run
                    self.log.exception("Cleanup failed:")
            self.session.close(self.stop_reason)


if __name__ == "__main__":
    ARPGBot().run()
