# GPT-AUDIT-001 — Code review, third pass

**Project** — ARPG YOLO State Machine Bot

**Review date** — 2026-12-28

**Reviewed commit** — `97f5c6f`

**Verdict** — Keep runs supervised. The bot can still send keys after a stop request or click a point that another window has covered.

## Verification

| Check | First pass | Second pass | Third pass |
|---|---:|---:|---:|
| Passing tests | 21 | 38 | 55 |
| Failing tests | 0 | 0 | 0 |

`python -m pytest -q` passed in 10.20 seconds on macOS. Separate in-memory probes reproduced findings 1–5 using simulated input or synthetic frames. These probes are outside the 55-test suite. Findings 6–8 come from source inspection. Native Windows input, GPU installation and real YOLO inference remain unverified.

The tracked working tree was clean. Git flagged Windows line endings in `install_gpu.bat` across the last two commits. The same check passed with `git -c core.whitespace=cr-at-eol diff --check HEAD~2 HEAD`.

## Review history

| Concern | Second pass | Third pass |
|---|---|---|
| Wrong application selected | Open | Partially mitigated by a one-second focus requirement and shell exclusions |
| Clicks outside the game | Open | Intended point checked before movement, actual cursor unchecked at click time |
| Kill switch during multi-key input | Partial | Still reproducible despite improved hotkey handling |
| Loot inheriting combat timeout | Fixed | Still fixed |
| Ignored targets persisting after reset | Fixed | Still fixed |
| Expired tracks, failed combat actions and exploration history | Open | All three reproduced |
| Model installation and platform check | Open | Both still open |
| Independent test dependencies | Fixed | Still fixed |
| Capture outside the game client | — | Newly documented in finding 8 |

## Findings

### 1. High — Kill switch still permits additional key presses

[game_input.py, lines 162–192](../game_input.py#L162-L192)

The updated `hold()` correctly reports interrupted movement, but it checks readiness only before entering the loop. In a reproduction, the stop event was set immediately after the first key-down.

| Expected key presses | Observed key presses |
|---|---|
| W | W, D, SPACE |

A second reproduction stopped the bot immediately after cursor movement in `click_at()`. The bot still pressed `altleft`.

**Recommendation** — Check `ready()` immediately before every new key-down operation, including the optional loot highlight key. Always allow release operations. Add regression tests for both interruption points.

### 2. High — Window checks leave a gap before mouse-down

[Default title](../config.py#L10-L12) · [Window selection and hit testing](../game_input.py#L68-L105) · [Mouse actions](../game_input.py#L145-L173) · [Secondary attack](../bot.py#L178-L183)

The bot now rejects shell windows and requires a stable foreground window for one second. With the documented empty title default, a browser left focused for that second still qualifies. Set a specific game title before running unattended, or require explicit selection when the title is empty.

The bot checks the client rectangle and window ownership before moving the cursor. A user can move the cursor, or an overlay can appear, before the button goes down. The secondary attack also calls `click()` directly. In a mock that changed `contains()` to false during `moveTo()` while keeping focus, the bot issued one mouse-down and returned success.

**Recommendation** — Check the actual cursor position, window ownership and readiness immediately before every mouse-down. Skip the click if any check fails. Test a newly covered point, cursor drift and a secondary attack after an overlay appears.

### 3. Medium — Expired target tracks can be resurrected

[logic.py, lines 197–203](../logic.py#L197-L203) · [logic.py, lines 221–248](../logic.py#L221-L248)

The third pass reproduced the same early timeout as the second pass. `Engagement.choose()` matches incoming detections before removing expired tracks.

```python
visible = self._follow("COMBAT", enemies, now) + self._follow("LOOT", loot, now)
self._tracks = [t for t in self._tracks if now - t.last_seen <= self.GAP]
```

Because `_follow()` updates `last_seen`, an expired track can become valid again and retain its previous engagement timer.

| Time | Observed behavior |
|---:|---|
| 3.0 s | Loot last detected before disappearing |
| 4.9 s | Loot still absent |
| 5.1 s | Loot returns after exceeding the two-second gap |
| 5.4 s | Bot abandons loot using the old timer |

**Recommendation** — Remove expired tracks before matching new detections. Add a test where the first frame after the gap contains a matching detection.

### 4. Medium — Combat cooldowns advance when actions fail

[bot.py, lines 178–194](../bot.py#L178-L194)

Combat updates cooldowns and rotation indexes regardless of whether the corresponding input succeeded.

```python
self.input.press(self.skill_keys[self.skill_index % len(self.skill_keys)])
self.skill_index += 1
self.last_rotation_time = now
```

If focus is lost during combat, skills can be skipped and utility flasks placed on cooldown without being used. The secondary mouse skill and skill swap follow the same pattern.

In a probe where the opening click succeeded and subsequent inputs returned false, the skill index advanced from 0 to 1 and both skill timestamps advanced from 0 to 10. [GameInput.press()](../game_input.py#L175-L180) can also return true if focus changes between its readiness check and the check inside `hold()`.

**Recommendation** — Update timestamps and indexes only after successful input. Ensure the input helper accurately reports whether it sent the action.

### 5. Medium — Exploration remembers cells it never reached

[logic.py, lines 318–357](../logic.py#L318-L357)

The new `Explorer` rolls back its estimated position when stuck. Visits recorded during that failed movement remain in `self.visits`. Unreachable cells can accumulate artificial visit counts and influence subsequent path selection.

With two identical frames two seconds apart, the explorer returned to `(0, 0)` but retained one visit to cell `(1, 0)`.

**Recommendation** — Commit visits after confirmed movement or roll them back alongside the position. Preserve visits from earlier successful movement.

### 6. Medium — Interrupted model installation can leave incomplete weights

[train.py, lines 23–31](../train.py#L23-L31)

The installer renames the existing weights before copying the replacement. An interrupted copy can leave the active model missing or incomplete.

**Recommendation** — Stage and validate the replacement in the destination directory, preserve a backup of the current model, then atomically replace the active file.

### 7. Low — Windows platform validation happens after imports

[bot.py, lines 7–12](../bot.py#L7-L12)

Windows-specific dependencies load before the platform guard executes. Users on unsupported platforms may encounter an import error before receiving the intended explanatory message.

**Recommendation** — Run the platform check before Windows-specific imports when launching the script. Preserve the ability to import the module in cross-platform tests.

### 8. Medium — A mismatched capture region can save unrelated desktop content and trigger healing

[Capture loop](../capture.py#L39-L50) · [Startup warning and frame processing](../bot.py#L270-L306) · [Health decision](../bot.py#L128-L144) · [Default HP sample](../config.py#L25-L29)

The startup warning says anything outside the game is ignored. Only the detection centers get that filter. Both programs grab the full configured rectangle. The training capture saves it to disk, and the bot uses it for health, brightness, motion and diagnostic screenshots.

For example, with a 1280 × 720 game at the origin and the default 1920 × 1080 capture, the health sample at x=200, y=950 falls on the desktop. A grey background can prompt flask use and eventually pause the bot. Moving the window after startup can create the same mismatch.

**Recommendation** — Check the capture rectangle against the current client area before each grab in both programs. Suspend capture and input on mismatch and report the required coordinates. Test an undersized game and a window moved during a run. Verify that neither case saves a screenshot or sends a flask press.

## Improvements since the first review

- Target tracking maintains individual engagement timers and distinguishes loot from combat.
- Boss recognition tolerates temporary classification errors.
- Exploration combines movement estimation and stuck detection in one component.
- Loading screens reset exploration history.
- Configuration supports case-insensitive detection labels.
- Hotkey handling filters repeat events, and the new window checks reject covered destinations before movement.
- Camera motion updates remembered target positions. Health detection checks red dominance as well as brightness.
- The capture utility now exits when the game closes, including while paused.
- The suite expanded from 21 to 55 passing tests, with independent development dependencies.

## Recommended priority

| Priority | Work |
|---|---|
| P0 | Fix kill-switch handling and window targeting. |
| P1 | Guard capture boundaries, expire tracks before matching and record only successful actions. |
| P2 | Correct exploration visit history and model installation. |
| P3 | Improve startup validation. |

The most important remaining risk at the time of review was unintended input. Recheck both P0 findings on Windows before unattended use.
