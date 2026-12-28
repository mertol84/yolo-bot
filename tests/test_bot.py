import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import config
import logic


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
    bot.step(np.zeros((1080, 1920, 3), np.uint8))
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


def test_corner_failsafe_stops_cleanly(runnable, pdi, monkeypatch):
    def corner(*args):
        raise pdi.FailSafeException
    monkeypatch.setattr(pdi, "moveTo", corner)
    runnable.run()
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
    world = np.random.default_rng(0).integers(40, 160, (90, 130, 3), np.uint8)
    world = cv2.resize(world, (2600, 1800), interpolation=cv2.INTER_CUBIC)
    y, x = config.HP_PIXEL

    def decide(camera_x, now):
        image = world[300:1380, camera_x:camera_x + 1920].copy()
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


def after(monkeypatch, pdi, name, action):
    """Run action right after the backend's next call to name."""
    original = getattr(pdi, name)

    def wrapper(*args, **kwargs):
        original(*args, **kwargs)
        action()
    monkeypatch.setattr(pdi, name, wrapper)


def test_kill_switch_between_keys_stops_the_rest(bot, pdi, monkeypatch):
    after(monkeypatch, pdi, "keyDown", bot.stop)
    assert not bot.input.hold(["w", "d", "space"], 1)
    assert pdi.keys() == ["w"] and pdi.nothing_held()


def test_kill_switch_after_moving_the_cursor_sends_nothing_more(bot, pdi, monkeypatch):
    after(monkeypatch, pdi, "moveTo", bot.stop)
    assert not bot.input.click_at(500, 500, "left", with_key="altleft")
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
    screen = FakeScreen(np.full((1080, 1920, 3), 130, np.uint8))  # grey desktop: would read as low health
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
    desktop = np.full((1080, 1920, 3), 130, np.uint8)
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
