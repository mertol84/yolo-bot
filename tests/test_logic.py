import random
import types

import cv2
import numpy as np

import config
import logic

REGION = {"top": 100, "left": 300, "width": 1280, "height": 720}


def test_to_screen_adds_offset_and_stays_inside():
    assert logic.to_screen(10, 20, REGION) == (310, 120)
    assert logic.to_screen(-50, 9999, REGION) == (305, 814)


def test_health_limits():
    h = logic.HealthMonitor(cooldown=1, max_attempts=3, retry_delay=10, give_up_after=30)
    results = {t: h.update(True, t) for t in range(0, 31)}
    assert [t for t, r in results.items() if r == "heal"] == [0, 1, 2, 12, 13, 14, 24, 25, 26]
    assert results[30] == "give_up"
    assert h.update(False, 31) is None and h.update(True, 32) == "heal"


def target(x, label="enemy", size=50):
    return logic.Detection(x - size / 2, 500 - size / 2, x + size / 2, 500 + size / 2, 0.9, label)


def engagement():
    return logic.Engagement(center=(960, 540), timeouts={"LOOT": 4, "COMBAT": 20, "BOSS": 180},
                            boss_classes={"boss"}, radius=60, ignore_duration=10, escape_duration=2)


def play(e, start, seconds, scene, step=0.25):
    """Feed scene(i) -> (enemies, loot) every step seconds. Returns [(time, choice)]."""
    return [(start + i * step, e.choose(*scene(i), start + i * step)) for i in range(int(seconds / step))]


def gave_up_at(played):
    return [t for t, choice in played if choice.gave_up_on]


def test_unreachable_target_is_abandoned_then_retried():
    played = play(engagement(), 0, 16, lambda i: ([], [target(900, "loot")]))
    assert gave_up_at(played)[0] == 4
    assert all(c.target is None for t, c in played if 4 <= t < 14)
    assert played[14 * 4][1].state == "LOOT"


def test_loot_dropped_where_an_enemy_died_is_picked_up():
    e = engagement()
    assert not gave_up_at(play(e, 0, 10, lambda i: ([target(900)], [])))
    assert e.choose([], [target(900, "loot")], 10).state == "LOOT"


def test_loot_on_an_abandoned_enemys_spot_is_not_ignored():
    e = engagement()
    assert gave_up_at(play(e, 0, 20.5, lambda i: ([target(900)], []))) == [20]
    assert e.choose([target(900)], [target(900, "loot")], 23).state == "LOOT"


def test_mislabelled_boss_frame_does_not_end_the_fight():
    def scene(i):
        return [target(900, "enemy" if i % 40 == 39 else "boss")], []
    assert gave_up_at(play(engagement(), 0, 200, scene)) == [180]


def test_pack_fight_is_not_abandoned():
    # Each enemy dies after 8 s and the next one, already visible beside it, steps into its place.
    def scene(i):
        since_kill = i % 32
        front = target(895 + min(since_kill * 5, 35))
        return [front, target(895)] if since_kill >= 8 else [front], []
    assert not gave_up_at(play(engagement(), 0, 60, scene))


def test_alternating_unreachable_targets_are_both_abandoned():
    # Both are 100 px away; jitter flips which one is closest every frame.
    def scene(i):
        return [], [target(858 + i % 2 * 4, "loot"), target(1061, "loot")]
    e = engagement()
    played = play(e, 0, 14, scene)
    assert len({c.target.center[0] > 960 for _, c in played[:4]}) == 2  # really alternates
    assert len(gave_up_at(played)) == 2


def test_moving_target_does_not_time_out():
    assert not gave_up_at(play(engagement(), 0, 60, lambda i: ([target(300 + i * 5)], [])))


def test_flickering_detection_still_times_out():
    # Slower than 20 s, because time spent undetected doesn't count as engaged.
    assert gave_up_at(play(engagement(), 0, 40, lambda i: ([target(900)] if i % 3 else [], [])))


def test_reset_forgets_everything():
    e = engagement()
    play(e, 0, 4.25, lambda i: ([], [target(900, "loot")]))
    assert e.choose([], [target(900, "loot")], 4.5).state is None
    e.reset()
    assert e.choose([], [target(900, "loot")], 4.75).state == "LOOT"


def explorer():
    return logic.Explorer(4, stuck_interval=2, stuck_threshold=2.5, rng=random.Random(1))


def picture(brightness):
    return np.full((180, 320, 3), brightness, np.uint8)


def walk(e, start, seconds, moving=True, step=0.25):
    """Walk while the screen changes (moving) or stays the same (against a wall)."""
    stuck = []
    for i in range(int(seconds / step)):
        now = start + i * step
        stuck.append(e.look(picture(50 + i * 5 % 150 if moving else 50), now))
        e.direction()
        e.walked(step)
    return stuck


def test_explorer_reports_stuck_only_when_the_screen_is_still():
    assert not any(walk(explorer(), 0, 10))
    assert walk(explorer(), 0, 4.25, moving=False) == [i in (8, 16) for i in range(17)]


def test_explorer_covers_ground():
    e = explorer()
    walk(e, 0, 100)
    assert len(e.visits) > 25  # random jitter around one point would stay in a few cells


def test_boxed_in_explorer_tries_every_direction():
    e = explorer()
    tried = set()
    for i in range(9):
        assert e.look(picture(50), i * 2) == (i > 0)
        e.direction()
        tried.add(e.heading)
        e.walked(2)
    assert len(tried) == 8


def test_wall_keeps_distance_walked_between_fights():
    e = explorer()
    for burst in range(5):  # each walk is too short for a comparison before the next fight
        walk(e, burst * 10, 1.5)
        e.interrupted()
    before_wall = e.pos
    assert before_wall != (0.0, 0.0)
    e.look(picture(50), 100)
    heading = e.HEADINGS.index(e.direction())
    e.walked(2)
    assert e.look(picture(50), 102)
    assert e.pos == before_wall
    assert e.blocked == {(e._cell(before_wall), heading)}


def test_new_area_forgets_the_map():
    e = explorer()
    walk(e, 0, 10, moving=False)
    assert e.visits and e.blocked
    e.new_area()
    assert (e.pos, e.visits, e.blocked, e.heading) == ((0.0, 0.0), {}, set(), None)
    assert not e.look(picture(50), 10)  # not compared with a picture from the old area


def test_wasd_drops_conflicting_skill():
    assert logic.split_skill_keys(["q", "w"], "wasd", config.KEYS_WASD) == (["q"], ["w"])
    assert logic.split_skill_keys(["q", "w"], "click", config.KEYS_WASD) == (["q", "w"], [])


def test_debug_window_never_overlaps():
    full = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    second = {"left": 1920, "top": 0, "width": 1920, "height": 1080}
    assert logic.free_window_position(full, [full]) is None
    assert logic.free_window_position(full, [full, second])[0] >= 1920
    small = {"left": 0, "top": 0, "width": 1200, "height": 1080}
    assert logic.free_window_position(small, [full]) == (1200, 0, 640, 360)


def test_config_validation():
    assert logic.validate_config(config) == []
    bad = types.SimpleNamespace(**{k: v for k, v in vars(config).items() if k.isupper()})
    bad.HP_PIXEL, bad.MOVE_MODE = (1500, 200), "fly"
    assert len(logic.validate_config(bad)) == 2
    assert logic.validate_config(config, is_key={"space"}.__contains__)


def test_low_health_needs_a_red_pixel():
    def low(bgr):
        return logic.is_low_health(np.full((20, 20, 3), bgr, np.uint8), (10, 10), 100, 40)
    assert not low((0, 0, 220)) and not low((60, 60, 200))
    assert low((0, 0, 40))        # dark
    assert low((130, 130, 130))   # grey background of an emptied bar
    assert low((255, 255, 255)) and low((40, 200, 210))


def scenery():
    """A textured world, and a function returning the 1920x1080 view of it with a fixed HUD."""
    rng = np.random.default_rng(0)
    world = cv2.GaussianBlur(rng.integers(0, 255, (2000, 3000, 3), np.uint8), (0, 0), 12)
    world = cv2.normalize(world, None, 0, 160, cv2.NORM_MINMAX)
    hud = rng.integers(0, 255, (180, 1920, 3), np.uint8)

    def view(x, y):
        image = world[y:y + 1080, x:x + 1920].copy()
        image[900:] = hud
        return image
    return view


def test_camera_motion_is_measured_despite_the_hud():
    view = scenery()
    camera = logic.CameraMotion()
    assert camera.shift(view(500, 400)) == (0, 0)
    for x, y, expected in ((500, 400, (0, 0)), (560, 400, (-60, 0)), (400, 500, (160, -100))):
        np.testing.assert_allclose(camera.shift(view(x, y)), expected, atol=4)
    camera.reset()
    assert camera.shift(view(0, 0)) == (0, 0)


def test_small_camera_steps_add_up():
    view = scenery()
    camera = logic.CameraMotion()
    steps = [camera.shift(view(200 + 20 * i, 400)) for i in range(26)]
    np.testing.assert_allclose(np.sum(steps, axis=0), (-500, 0), atol=20)


def test_flat_frames_report_no_motion():
    camera = logic.CameraMotion()
    assert {camera.shift(np.full((1080, 1920, 3), 90, np.uint8)) for _ in range(3)} == {(0, 0)}


def test_unrelated_frames_report_no_motion():
    rng = np.random.default_rng(0)
    camera = logic.CameraMotion()
    for _ in range(3):
        assert camera.shift(rng.integers(0, 255, (1080, 1920, 3), np.uint8)) == (0, 0)


def test_abandoned_spot_follows_the_camera():
    e = engagement()
    assert gave_up_at(play(e, 0, 4.25, lambda i: ([], [target(1000, "loot")]))) == [4]
    for _ in range(10):
        e.pan(-30, 0)
    assert e.choose([], [target(700, "loot")], 7).state is None     # the same loot, now elsewhere on screen
    assert e.choose([], [target(1000, "loot")], 7.25).state == "LOOT"  # new loot at the old position


def test_hotkeys_must_be_single_keys():
    bad = types.SimpleNamespace(**{k: v for k, v in vars(config).items() if k.isupper()})
    bad.HOTKEY_KILL_SWITCH = "ctrl+f9"
    assert len(logic.validate_config(bad)) == 1


def test_expired_track_is_not_revived_by_a_matching_detection():
    e = engagement()
    play(e, 0, 3.25, lambda i: ([], [target(900, "loot")]))  # last seen at 3.0
    assert e.choose([], [], 4.9).state is None
    assert not gave_up_at(play(e, 5.1, 3.5, lambda i: ([], [target(900, "loot")])))


def test_walk_into_a_wall_leaves_no_visits():
    e = explorer()
    walk(e, 0, 2.25)  # the comparison at 2.0 confirms the first 2 s
    e.interrupted()
    before, pos = dict(e.visits), e.pos
    assert before
    e.look(picture(50), 10)
    e.direction()
    e.walked(2)
    assert e.visits != before
    assert e.look(picture(50), 12)
    assert e.visits == before and e.pos == pos


def test_capture_region_must_be_inside_the_game():
    assert logic.capture_problem(REGION, (300, 100, 1580, 820)) is None
    assert logic.capture_problem(REGION, (0, 0, 2560, 1440)) is None
    for area in ((301, 100, 1581, 820), (300, 100, 1580, 819), (0, 0, 0, 0)):
        assert "MONITOR covers" in logic.capture_problem(REGION, area)


def test_unknown_health_does_not_count_towards_giving_up():
    h = logic.HealthMonitor(cooldown=1, max_attempts=3, retry_delay=10, give_up_after=30)
    for t in range(0, 21):
        h.update(True, t)
    assert {h.update(None, t) for t in range(20, 100)} == {None}
    results = {t: h.update(True, t) for t in range(100, 111)}
    assert [t for t, r in results.items() if r == "give_up"] == [110]  # 20 s before + 10 s after


def holding():
    e = engagement()
    e.lost_wait = 0.5
    return e


def test_lost_enemy_is_waited_for_before_looting_or_leaving():
    e = holding()
    loot = [target(960, "loot")]
    assert e.choose([target(900)], loot, 0).state == "COMBAT"
    assert e.choose([], loot, 0.25) == logic.Choice("HOLD")
    assert e.choose([], [], 0.4).state == "HOLD"
    assert e.choose([], loot, 0.5).state == "LOOT"
    assert e.choose([], [], 0.6).state is None  # only enemies are waited for


def test_flickering_target_is_still_abandoned_on_time():
    played = play(holding(), 0, 25, lambda i: ([] if i % 2 else [target(900)], []))
    assert gave_up_at(played)[0] == 20
    assert all(c.state is None for t, c in played if 20 < t < 22)


def test_reset_ends_the_wait_for_a_lost_enemy():
    e = holding()
    e.choose([target(900)], [], 0)
    e.reset()
    assert e.choose([], [], 0.1).state is None


def test_character_position_and_force_move_are_validated(monkeypatch):
    monkeypatch.setattr(config, "CHARACTER_POS", (config.MONITOR["width"], 10))
    assert "CHARACTER_POS" in logic.validate_config(config)[0]
    monkeypatch.undo()
    monkeypatch.setattr(config, "MOVE_MODE", "force_move")
    assert "MOUSE_SKILL_3" in logic.validate_config(config)[0]
    monkeypatch.setattr(config, "MOUSE_SKILL_3", None)
    assert logic.validate_config(config, buttons=["left", "right", "middle"]) == []
