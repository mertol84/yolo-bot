import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import keyboard  # the fake from conftest.py
import numpy as np
import pytest

import config
import logic
from conftest import blank
from game_input import BUTTON_CODES


def test_combat_clicks_enemy_with_window_offset(bot, pdi, frame, monkeypatch):
    monkeypatch.setitem(config.MONITOR, "left", 300)
    monkeypatch.setitem(config.MONITOR, "top", 50)
    bot.model.found = [(0, 1000, 500), (1, 960, 540)]  # loot is closer, enemy still wins
    bot.step(frame)
    assert bot.state == "COMBAT"
    assert pdi.calls[:2] == [("move", 1300, 550), ("mdown", "left")]
    assert pdi.nothing_held()


def test_no_input_without_focus_or_when_paused(bot, pdi, frame):
    bot.model.found = [(0, 1000, 500)]
    bot.window.has_focus = False
    bot.step(frame)
    bot.window.has_focus = True
    bot.pause_event.set()
    bot.step(frame)
    assert pdi.calls == []


def test_low_health_heals_then_keeps_fighting(bot, pdi, frame):
    frame[:, :, 2] = 20
    bot.model.found = [(0, 1000, 500)]
    states = []
    for _ in range(3):
        bot.step(frame)
        states.append(bot.state)
    assert states == ["HEAL", "COMBAT", "COMBAT"]
    assert pdi.keys().count(config.KEY_LIFE_FLASK) == 1


def test_persistent_low_health_pauses(bot, frame):
    frame[:, :, 2] = 20
    for now in range(0, 50):
        bot.decide(frame, [], [], now)
    assert bot.pause_event.is_set()
    assert list(bot.session.dir.glob("*low_hp_pause.png"))


def test_loading_screen_sends_nothing(bot, pdi):
    bot.step(blank(0))
    assert bot.state == "WAIT" and pdi.calls == []


def test_unreachable_loot_is_abandoned(bot, frame):
    loot = [logic.Detection(990, 490, 1010, 510, 0.9, "loot")]
    states = [bot.decide(frame, [], loot, now / 2)[0] for now in range(10)]
    assert states[0] == "LOOT" and states[-1] == "EXPLORE"
    assert bot.session.events["target_timeout"] == 1
    assert list(bot.session.dir.glob("*target_timeout.png"))


def test_loot_is_clicked_after_a_kill(bot, pdi, frame):
    box = (990, 490, 1010, 510, 0.9)
    for now in range(10):
        assert bot.decide(frame, [logic.Detection(*box, "enemy")], [], now)[0] == "COMBAT"
    state, target = bot.decide(frame, [], [logic.Detection(*box, "loot")], 10)
    bot.act(state, target, frame, 10)
    assert pdi.calls[:2] == [("move", 1000, 500), ("mdown", "left")]


def test_still_screen_triggers_unstuck(bot, pdi, frame):
    bot.explorer.stuck_interval = 0.3
    states = []
    for _ in range(3):
        bot.step(frame)
        states.append(bot.state)
    assert "UNSTUCK" in states and config.KEY_DODGE in pdi.keys()


def test_kill_switch_interrupts_held_movement(bot, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")
    threading.Timer(0.1, bot.stop).start()
    started = time.monotonic()
    bot.move_character(200, 200, duration=5)
    assert time.monotonic() - started < 1
    assert set(pdi.keys()) == {"d", "s"} and pdi.nothing_held()


class FakeScreen:
    monitors = [None, {"left": 0, "top": 0, "width": 1920, "height": 1080}]

    def __init__(self, image):
        self.image = image

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def grab(self, region):
        return np.dstack([self.image, np.full(self.image.shape[:2], 255, np.uint8)])


@pytest.fixture
def runnable(bot, frame, monkeypatch):
    import bot as module
    monkeypatch.setattr(module.mss, "mss", lambda: FakeScreen(frame))
    monkeypatch.setattr(module.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(bot, "wait_for_game", lambda: None)
    return bot


def summary(bot):
    return json.loads((bot.session.dir / "summary.json").read_text())


def test_full_run_writes_summary(runnable, pdi):
    threading.Timer(1, runnable.stop).start()
    runnable.run()
    result = summary(runnable)
    assert result["stop_reason"] == "kill switch" and result["frames"] > 0
    assert "EXPLORE" in result["seconds_per_state"] and pdi.nothing_held()


def test_crash_releases_keys_and_saves_screenshot(runnable, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")

    def explode(seconds):
        raise RuntimeError("boom")
    monkeypatch.setattr(runnable.input, "wait", explode)
    with pytest.raises(RuntimeError):
        runnable.run()
    assert pdi.nothing_held() and pdi.keys()
    assert "boom" in summary(runnable)["stop_reason"]
    assert list(runnable.session.dir.glob("*crash.png"))


@pytest.mark.parametrize("mode", ["click", "force_move", "wasd"])
def test_corner_failsafe_stops_cleanly(runnable, pdi, monkeypatch, mode):
    def corner(*args):
        raise pdi.FailSafeException
    monkeypatch.setattr(config, "MOVE_MODE", mode)
    monkeypatch.setattr(pdi, "moveTo", corner)         # checks the corner itself
    monkeypatch.setattr(pdi, "failSafeCheck", corner)  # called before each key press
    timeout = threading.Timer(10, runnable.stop, ["timed out"])
    timeout.start()
    runnable.run()
    timeout.cancel()
    assert "corner" in summary(runnable)["stop_reason"]


def test_closed_game_stops(runnable):
    runnable.window.has_focus = runnable.window.alive = False
    runnable.run()
    assert summary(runnable)["stop_reason"] == "game window closed"


def test_crash_screenshot_saved_past_the_limit(bot, frame):
    bot.session.shots = bot.session.max_screenshots
    for name in ("stuck", "crash", "low_hp_pause"):
        bot.session.event(name, name, frame)
    saved = sorted(p.stem.split("_", 1)[1] for p in bot.session.dir.glob("*.png"))
    assert saved == ["crash", "low_hp_pause"]


def test_interrupted_wasd_walk_is_not_counted(bot, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")
    threading.Timer(0.05, bot.pause_event.set).start()
    bot.explore(duration=2)
    assert pdi.keys() and bot.explorer.pos == (0.0, 0.0)
    bot.pause_event.clear()
    bot.explore(duration=0.05)
    assert bot.explorer.pos != (0.0, 0.0)


def test_heal_only_counted_when_key_was_sent(bot, pdi, frame):
    bot.window.has_focus = False
    bot.act("HEAL", None, frame, 0)
    assert bot.session.events["heal"] == 0 and pdi.calls == []
    bot.window.has_focus = True
    bot.act("HEAL", None, frame, 0)
    assert bot.session.events["heal"] == 1 and pdi.keys() == [config.KEY_LIFE_FLASK]


def test_class_names_in_config_ignore_case(monkeypatch, request, frame):
    monkeypatch.setattr(config, "ENEMY_CLASSES", {"Enemy", "BOSS"})
    monkeypatch.setattr(config, "BOSS_CLASSES", {"BOSS"})
    monkeypatch.setattr(config, "LOOT_CLASSES", {"Loot"})
    bot = request.getfixturevalue("bot")
    bot.model.found = [(0, 100, 100), (1, 300, 300), (2, 500, 500)]
    _, enemies, loot = bot.detect(frame)
    assert [d.label for d in enemies] == ["enemy", "boss"] and [d.label for d in loot] == ["loot"]
    assert bot.engagement.boss_classes == {"boss"}


def explore_for(bot, frame, start, steps):
    for i in range(steps):
        state, target = bot.decide(frame, [], [], start + i * 0.1)
        bot.act(state, target, frame, start + i * 0.1)


def test_fight_does_not_undo_exploration(bot, frame):
    explore_for(bot, frame, 100, 3)
    position = bot.explorer.pos
    assert position != (0.0, 0.0)
    enemy = logic.Detection(990, 490, 1010, 510, 0.9, "enemy")
    assert bot.decide(frame, [enemy], [], 101)[0] == "COMBAT"
    assert bot.decide(frame, [], [], 102)[0] == "EXPLORE"
    assert bot.decide(frame, [], [], 105)[0] == "UNSTUCK"
    assert bot.explorer.pos == position


def test_loading_screen_clears_the_map_but_pausing_does_not(bot, frame):
    explore_for(bot, frame, 100, 3)
    bot.reset_tracking()
    assert bot.explorer.visits
    bot.decide(np.zeros_like(frame), [], [], 101)
    assert not bot.explorer.visits and bot.explorer.pos == (0.0, 0.0)


def test_objects_outside_the_game_window_are_ignored(bot, pdi, frame, monkeypatch):
    monkeypatch.setattr(bot.window, "contains", lambda x, y: x < 1280)  # a browser covers the rest
    bot.model.found = [(1, 1500, 300)]  # an "item" in the browser
    bot.step(frame)
    assert bot.state == "EXPLORE"
    assert not bot.input.click_at(1500, 300, "left") and ("move", 1500, 300) not in pdi.calls


def test_abandoned_loot_is_not_retried_after_the_camera_moves(bot):
    width, height = config.MONITOR["width"], config.MONITOR["height"]
    world = np.random.default_rng(0).integers(40, 160, (height // 20, width // 20 + 40, 3), np.uint8)
    world = cv2.resize(world, None, fx=20, fy=20, interpolation=cv2.INTER_CUBIC)
    y, x = config.HP_PIXEL

    def decide(camera_x, now):
        image = world[:, camera_x:camera_x + width].copy()
        image[y - 5:y + 5, x - 5:x + 5] = (0, 0, 220)
        left = 1200 - camera_x
        return bot.decide(image, [], [logic.Detection(left - 10, 490, left + 10, 510, 0.9, "loot")], now)[0]

    states = [decide(200, now / 2) for now in range(9)]
    assert states[0] == "LOOT" and states[-1] == "EXPLORE"
    assert {decide(200 + 50 * i, 4 + i * 0.4) for i in range(1, 11)} == {"EXPLORE"}


def test_closed_debug_window_stays_closed(bot, frame, monkeypatch):
    import bot as module
    shown, visible = [], [1.0]
    monkeypatch.setattr(module.cv2, "imshow", lambda title, image: shown.append(title))
    monkeypatch.setattr(module.cv2, "getWindowProperty", lambda title, prop: visible[0])
    bot.debug_pos = (1920, 0, 640, 360)
    bot.step(frame)
    bot.step(frame)
    assert len(shown) == 2
    visible[0] = -1.0
    bot.step(frame)
    visible[0] = 1.0
    bot.step(frame)
    assert len(shown) == 2 and bot.debug_pos is None


def after(monkeypatch, module, name, action):
    """Run action right after each call to the module's function."""
    original = getattr(module, name)

    def wrapper(*args, **kwargs):
        original(*args, **kwargs)
        action()
    monkeypatch.setattr(module, name, wrapper)


def test_kill_switch_between_keys_stops_the_rest(bot, pdi, monkeypatch):
    after(monkeypatch, keyboard, "press", bot.stop)
    assert not bot.input.hold(["w", "d", "space"], 1)
    assert pdi.keys() == ["w"] and pdi.nothing_held()


def test_mouse_in_the_corner_stops_keys_too(bot, pdi, monkeypatch):
    def corner():
        raise pdi.FailSafeException
    monkeypatch.setattr(pdi, "failSafeCheck", corner)
    with pytest.raises(pdi.FailSafeException):
        bot.input.hold(["w"], 0.01)
    assert pdi.calls == []


def test_kill_switch_after_moving_the_cursor_sends_nothing_more(bot, pdi, monkeypatch):
    after(monkeypatch, pdi, "moveTo", bot.stop)
    assert not bot.input.click_at(500, 500, "left", with_key="left alt")
    assert pdi.calls == [("move", 500, 500)]


def test_no_click_if_the_point_gets_covered_or_the_cursor_drifts(bot, pdi, monkeypatch):
    def cover():
        monkeypatch.setattr(bot.window, "contains", lambda x, y: False)
    with monkeypatch.context() as patch:
        after(patch, pdi, "moveTo", cover)
        assert not bot.input.click_at(500, 500, "left")
    monkeypatch.undo()
    bot.window.pointer = (700, 500)
    assert not bot.input.click_at(500, 500, "left")
    assert not [c for c in pdi.calls if c[0] == "mdown"]
    bot.window.pointer = (503, 500)
    assert bot.input.click_at(500, 500, "left")


ENEMY = logic.Detection(990, 490, 1010, 510, 0.9, "enemy")


def test_secondary_attack_is_skipped_under_an_overlay(bot, pdi, monkeypatch):
    after(monkeypatch, pdi, "mouseUp", lambda: setattr(bot.window, "contains", lambda x, y: False))
    bot.fight(ENEMY, 10)
    assert [c for c in pdi.calls if c[0] == "mdown"] == [("mdown", config.MOUSE_SKILL_1)]
    assert bot.last_skill2_time == 0


def test_failed_actions_do_not_use_up_cooldowns(bot, pdi, monkeypatch):
    monkeypatch.setattr(config, "UTILITY_FLASK_COOLDOWNS", {"2": 5})
    monkeypatch.setattr(config, "SKILL_SWAP_INTERVAL", 5)

    def lose_focus():
        bot.window.has_focus = False
    with monkeypatch.context() as patch:
        after(patch, pdi, "mouseUp", lose_focus)
        bot.fight(ENEMY, 10)
    assert (bot.last_skill2_time, bot.last_rotation_time, bot.last_swap_time) == (0, 0, 0)
    assert bot.skill_index == 0 and bot.last_flask == {}
    bot.window.has_focus = True
    bot.fight(ENEMY, 11)
    assert (bot.last_skill2_time, bot.last_rotation_time, bot.last_swap_time) == (11, 11, 11)
    assert bot.skill_index == 1 and bot.last_flask == {"2": 11}


def test_press_reports_focus_lost_before_the_key(bot, pdi, monkeypatch):
    answers = iter([True, False])
    monkeypatch.setattr(bot.window, "focused", lambda: next(answers, False))
    assert bot.input.press("q") == (pdi.keys() == ["q"])
    assert not bot.input.press("q")


def test_capture_larger_than_the_game_is_suspended(runnable, pdi, monkeypatch):
    import bot as module
    grabs = []
    screen = FakeScreen(blank(130))  # grey desktop: would read as low health
    screen.grab = lambda region: grabs.append(region)
    monkeypatch.setattr(module.mss, "mss", lambda: screen)
    runnable.window.area = (0, 0, 1280, 720)
    threading.Timer(0.5, runnable.stop).start()
    runnable.run()
    assert not grabs and pdi.calls == [] and not list(runnable.session.dir.glob("*.png"))
    assert summary(runnable)["events"] == {"capture_mismatch": 1}
    assert "width=1280, height=720" in (runnable.session.dir / "bot.log").read_text()


def test_window_moved_during_a_grab_discards_the_frame(runnable, pdi, monkeypatch):
    import bot as module
    desktop = blank(130)
    screen = FakeScreen(desktop)
    original = screen.grab

    def grab(region):
        runnable.window.area = (400, 300, 2320, 1380)
        return original(region)
    screen.grab = grab
    monkeypatch.setattr(module.mss, "mss", lambda: screen)
    threading.Timer(0.5, runnable.stop).start()
    runnable.run()
    assert pdi.calls == [] and summary(runnable)["frames"] == 0
    assert not list(runnable.session.dir.glob("*.png"))


def test_window_moved_while_deciding_sends_no_flask(bot, pdi, frame):
    bot.window.area = (400, 300, 2320, 1380)
    bot.act("HEAL", None, frame, 0)
    assert pdi.calls == [] and bot.session.events["heal"] == 0


@pytest.mark.skipif(sys.platform == "win32", reason="checks the message on other systems")
@pytest.mark.parametrize("script", ["bot.py", "capture.py"])
def test_other_systems_get_a_clear_message(script):
    # -S hides site-packages, so any third-party import before the check would fail.
    path = Path(__file__).resolve().parents[1] / script
    result = subprocess.run([sys.executable, "-S", str(path)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 1 and "only runs on Windows" in result.stderr and "Traceback" not in result.stderr


def fail_releases(monkeypatch, module, name, failures, silent=False):
    """Make the next `failures` calls to the module's function raise an error, or silently do nothing."""
    original, calls = getattr(module, name), []

    def release(*args, **kwargs):
        calls.append(args or tuple(kwargs.values()))
        if len(calls) <= failures:
            if silent:
                return None
            raise OSError("failed")
        return original(*args, **kwargs)
    monkeypatch.setattr(module, name, release)
    return calls


@pytest.mark.parametrize("silent", [False, True])
def test_failed_release_is_retried(bot, pdi, monkeypatch, silent):
    fail_releases(monkeypatch, keyboard, "release", 1, silent)
    assert bot.input.hold(["w", "d"], 0.01)
    assert pdi.nothing_held() and not bot.input.held_keys


@pytest.mark.parametrize("silent", [False, True])
def test_key_and_button_held_together_are_both_retried(bot, pdi, monkeypatch, silent):
    fail_releases(monkeypatch, keyboard, "release", 1, silent)
    fail_releases(monkeypatch, pdi, "mouseUp", 1, silent)
    assert bot.input.click_at(500, 500, "left", with_key="left alt")
    assert pdi.keys() == ["left alt"] and pdi.nothing_held()


def test_unreleased_key_is_remembered_and_blocks_input(bot, pdi, monkeypatch):
    with monkeypatch.context() as patch:
        original = keyboard.release

        def release(key):
            if key == "d":
                raise OSError("failed")
            original(key)
        patch.setattr(keyboard, "release", release)
        assert not bot.input.hold(["d", "w"], 0.01)
        assert bot.input.held_keys == {"d"} and "'d'" in bot.input.stuck
        assert ("kup", "w") in pdi.calls  # the failure didn't stop the other release
        assert bot.idle_reason()[0] == "release_failed"
        assert not bot.input.press("q") and not bot.input.click_at(500, 500, "left")
    assert bot.input.release_all() and pdi.nothing_held()
    assert bot.idle_reason() is None and bot.input.press("q")


def test_release_that_windows_ignores_blocks_input(bot, pdi, monkeypatch):
    with monkeypatch.context() as patch:
        fail_releases(patch, keyboard, "release", 10 ** 9, silent=True)
        assert not bot.input.hold(["w"], 0.01)
        assert bot.input.held_keys == {"w"} and "still down" in bot.input.stuck
        assert not bot.input.press("q")
    assert bot.input.release_all() and bot.input.press("q")


def test_mouse_release_that_windows_ignores_blocks_input(bot, pdi, monkeypatch):
    with monkeypatch.context() as patch:
        fail_releases(patch, pdi, "mouseUp", 10 ** 9, silent=True)
        bot.input.click_at(100, 100, "left")
        assert bot.input.held_buttons == {"left"} and "'left' (still down)" in bot.input.stuck
        sent = list(pdi.calls)
        assert not bot.input.move_to(500, 500) and not bot.input.press("q")  # moving would drag
        assert pdi.calls == sent and bot.idle_reason()[0] == "release_failed"
    assert bot.input.release_all() and pdi.nothing_held()
    assert bot.input.click_at(100, 100, "left") and not bot.input.held_buttons


def test_shutdown_finishes_when_a_mouse_release_never_works(runnable, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "force_move")
    monkeypatch.setattr(runnable.input, "RELEASE_RETRY_DELAY", 0)
    fail_releases(monkeypatch, pdi, "mouseUp", 10 ** 9, silent=True)
    threading.Timer(0.3, runnable.stop).start()
    runnable.run()
    assert summary(runnable)["stop_reason"] == "kill switch"
    assert len([c for c in pdi.calls if c[0] == "mdown"]) == 1
    assert "Could not release: mouse button 'middle'" in (runnable.session.dir / "bot.log").read_text()


def test_release_that_cannot_be_checked_is_kept(bot, pdi, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(bot.window, "key_is_up", lambda key: None)  # e.g. a UAC prompt is showing
        assert not bot.input.hold(["w"], 0.01)
        assert bot.input.held_keys == {"w"} and "can't check" in bot.input.stuck
    assert bot.input.release_all() and not bot.input.held_keys


def test_run_recovers_from_a_failed_release(runnable, pdi, monkeypatch):
    # Always one key, so that 12 failures last for 4 calls to release_all().
    monkeypatch.setattr(runnable, "move_character", lambda *args: runnable.input.hold(["d"], 0.05))
    fail_releases(monkeypatch, keyboard, "release", 12)
    done = runnable.session.frame_done

    def frame_done(*args):
        done(*args)
        if runnable.session.frames == 2:
            runnable.stop()
    monkeypatch.setattr(runnable.session, "frame_done", frame_done)
    timeout = threading.Timer(20, runnable.stop, ["timed out"])
    timeout.start()
    runnable.run()
    timeout.cancel()
    result = summary(runnable)
    assert result["events"]["release_failed"] == 1 and result["frames"] == 2
    assert pdi.nothing_held()


@pytest.mark.parametrize("silent", [False, True])
def test_shutdown_finishes_when_a_release_never_works(runnable, pdi, monkeypatch, silent):
    import bot as module
    cleaned = []

    def unhook():
        cleaned.append("hooks")
        raise RuntimeError("unhook failed")
    monkeypatch.setattr(config, "MOVE_MODE", "wasd")
    monkeypatch.setattr(runnable.input, "RELEASE_RETRY_DELAY", 0)
    monkeypatch.setattr(module.keyboard, "unhook_all", unhook)
    monkeypatch.setattr(module.cv2, "destroyAllWindows", lambda: cleaned.append("windows"))
    fail_releases(monkeypatch, keyboard, "release", 10 ** 9, silent)
    threading.Timer(0.3, runnable.stop).start()
    runnable.run()
    assert cleaned == ["hooks", "windows"]
    assert summary(runnable)["stop_reason"] == "kill switch"
    assert "Could not release: key" in (runnable.session.dir / "bot.log").read_text()


def test_covered_health_bar_is_not_read(bot, pdi, frame, monkeypatch):
    monkeypatch.setitem(config.MONITOR, "left", 300)
    monkeypatch.setitem(config.MONITOR, "top", 50)
    y, x = config.HP_PIXEL
    covered = [True]
    # Only one corner of the 3x3 patch, at its real place on the screen.
    monkeypatch.setattr(bot.window, "contains",
                        lambda sx, sy: not (covered[0] and (sx, sy) == (300 + x + 1, 50 + y + 1)))
    grey = np.full_like(frame, 130)
    for now in range(100, 100 + int(config.LOW_HP_PAUSE_AFTER * 2)):
        assert bot.decide(grey, [], [], now)[0] != "HEAL"
    assert not bot.pause_event.is_set() and bot.session.events["hp_covered"] == 1
    covered[0] = False
    assert bot.decide(frame, [], [], 300)[0] != "HEAL"
    assert bot.decide(grey, [], [], 301)[0] == "HEAL"


def test_health_bar_at_the_edge_uses_its_exact_place(bot, frame, monkeypatch):
    monkeypatch.setitem(config.MONITOR, "width", 1920)
    monkeypatch.setattr(config, "HP_PIXEL", (0, 1919))
    checked = []
    monkeypatch.setattr(bot.window, "contains", lambda x, y: checked.append((x, y)) or True)
    assert bot.hp_visible()
    assert sorted(checked) == [(1918, 0), (1918, 1), (1919, 0), (1919, 1)]


def test_overlay_that_closes_during_the_grab_sends_no_flask(runnable, pdi, monkeypatch):
    import bot as module
    covered = [True]
    screen = FakeScreen(blank(130))
    original = screen.grab

    def grab(region):
        image = original(region)
        covered[0] = False
        return image
    decisions = []
    original_decide = runnable.decide

    def decide(*args):
        decisions.append(original_decide(*args))
        runnable.stop()  # one frame is enough
        return decisions[-1]
    monkeypatch.setattr(runnable, "decide", decide)
    screen.grab = grab
    monkeypatch.setattr(module.mss, "mss", lambda: screen)
    monkeypatch.setattr(runnable.window, "contains", lambda x, y: not covered[0])
    runnable.run()
    assert len(decisions) == 1 and decisions[0][0] != "HEAL"


def test_covered_frame_is_never_saved(bot, frame, monkeypatch):
    covered = [True]
    monkeypatch.setattr(bot.window, "contains", lambda x, y: not covered[0])
    bot.step(frame)
    assert bot.session.events["hp_covered"] == 1 and bot.frame is None
    bot.act("UNSTUCK", None, frame, 0)
    bot.session.event("crash", "The bot crashed", bot.frame)
    assert not list(bot.session.dir.glob("*.png"))
    covered[0] = False
    bot.step(frame)
    assert bot.frame is frame


def test_target_timeout_on_a_covered_frame_saves_no_screenshot(bot, frame):
    enemy = [logic.Detection(990, 490, 1010, 510, 0.9, "enemy")]
    for i in range(int(config.ENEMY_TIMEOUT * 2) + 4):
        bot.decide(frame, enemy, [], i / 2, False)
    assert bot.session.events["target_timeout"] == 1
    assert not list(bot.session.dir.glob("*.png"))


def test_crash_during_inference_does_not_save_a_covered_frame(bot, frame, monkeypatch):
    def crash(image):
        raise RuntimeError("inference failed")
    bot.frame = frame  # from an earlier step
    monkeypatch.setattr(bot, "detect", crash)
    with pytest.raises(RuntimeError):
        bot.step(frame, hp_was_visible=False)
    assert bot.frame is None


@pytest.mark.parametrize("during, inferences", [("grab", 0), ("inference", 1)])
def test_stop_ends_the_frame_at_once(runnable, pdi, frame, monkeypatch, during, inferences):
    import bot as module
    screen = FakeScreen(frame)
    grab, detect, detected, decided = screen.grab, runnable.detect, [], []

    def stopping_grab(region):
        if during == "grab":
            runnable.stop()
        return grab(region)

    def stopping_detect(image):
        detected.append(1)
        runnable.stop()
        return detect(image)
    screen.grab = stopping_grab
    monkeypatch.setattr(module.mss, "mss", lambda: screen)
    monkeypatch.setattr(runnable, "detect", stopping_detect)
    monkeypatch.setattr(runnable, "decide", lambda *args: decided.append(1) or ("WAIT", None))
    runnable.run()
    result = summary(runnable)
    assert result["stop_reason"] == "kill switch" and result["frames"] == 0
    assert len(detected) == inferences and not decided and pdi.calls == []
    assert not list(runnable.session.dir.glob("*.png"))


def test_bot_refuses_an_unknown_mouse_button(bot, monkeypatch):
    monkeypatch.setattr(config, "MOUSE_INTERACT", "lef")
    with pytest.raises(SystemExit, match="MOUSE_INTERACT 'lef'"):
        type(bot)()


@pytest.mark.parametrize("name", ["MOUSE_MOVE_CLICK", "MOUSE_FORCE_MOVE", "MOUSE_SKILL_1", "MOUSE_SKILL_2",
                                  "MOUSE_SKILL_3", "MOUSE_INTERACT"])
def test_mouse_buttons_are_validated(monkeypatch, name):
    for button in BUTTON_CODES:
        monkeypatch.setattr(config, name, button)
        assert logic.validate_config(config, buttons=BUTTON_CODES) == []
    for button in ("lef", "Left", "") + (() if name == "MOUSE_SKILL_3" else (None,)):
        monkeypatch.setattr(config, name, button)
        errors = logic.validate_config(config, buttons=BUTTON_CODES)
        assert len(errors) == 1 and errors[0].startswith(f"{name} '{button}'")


def test_health_is_read_below_row_1080_at_1440p(bot, monkeypatch):
    monkeypatch.setitem(config.MONITOR, "width", 2560)
    monkeypatch.setitem(config.MONITOR, "height", 1440)
    monkeypatch.setattr(config, "HP_PIXEL", (1267, 267))
    y, x = config.HP_PIXEL
    image = blank(90)
    assert image[y - 1:y + 2, x - 1:x + 2].shape == (3, 3, 3)
    image[y - 5:y + 5, x - 5:x + 5] = (0, 0, 220)
    assert bot.decide(image, [], [], 100)[0] != "HEAL"
    assert bot.decide(blank(90), [], [], 101)[0] == "HEAL"


def test_missed_detections_do_not_break_off_a_fight(bot, pdi, frame):
    states = []
    for i in range(6):
        bot.model.found = [] if i % 2 else [(0, 1550, 575)]
        before = len(pdi.calls)
        bot.step(frame)
        states.append(bot.state)
        if i % 2:
            assert len(pdi.calls) == before  # no clicks on the old spot and no walking
    assert states == ["COMBAT", "HOLD"] * 3
    assert not set(pdi.keys()) & set(config.KEYS_WASD.values())


def test_closest_enemy_is_measured_from_the_character(bot, frame):
    x, y = config.CHARACTER_POS
    above, below = [logic.Detection(x - 10, cy - 10, x + 10, cy + 10, 0.9, "enemy") for cy in (y - 200, y + 250)]
    assert bot.decide(frame, [below, above], [], 100)[1] is above


def test_mouse_movement_starts_from_the_character(bot, pdi, monkeypatch):
    monkeypatch.setattr(config, "MOVE_MODE", "force_move")
    assert bot.move_character(100, -50, 0.01)
    assert pdi.calls[0] == ("move", config.CHARACTER_POS[0] + 100, config.CHARACTER_POS[1] - 50)


def test_third_mouse_skill_has_its_own_cooldown(bot, pdi, monkeypatch):
    enemy = logic.Detection(990, 490, 1010, 510, 0.9, "enemy")

    def used(now):
        pdi.calls.clear()
        bot.fight(enemy, now)
        return ("mdown", "middle") in pdi.calls
    start = config.SKILL_3_COOLDOWN + 1
    assert used(start) and not used(start + config.SKILL_3_COOLDOWN / 2) and used(start * 2)
    monkeypatch.setattr(config, "MOUSE_SKILL_3", None)
    assert not used(start * 4)


def test_full_and_emptied_health_orb_colours():
    y, x = config.HP_PIXEL
    # Reds measured in 1440p screenshots; 30% darker must still read as full.
    for bgr, low in (((30, 30, 116), False), ((21, 21, 81), False), ((32, 30, 30), True), ((50, 49, 50), True)):
        image = blank(0)
        image[:] = bgr
        assert logic.is_low_health(image, (y, x), config.HP_RED_THRESHOLD, config.HP_RED_MARGIN) == low
