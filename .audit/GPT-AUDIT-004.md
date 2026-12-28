# GPT-AUDIT-004 — ARPG YOLO State Machine Bot

Re-reviewed 2026-12-28 at `e3df70e` following the first pass at `c29b140`. Earlier baseline [GPT-AUDIT-003](GPT-AUDIT-003.md).

**All 115 tests passed with the current configuration.** Separate probes reproduced all three open findings from the first pass. The switch to 2560 × 1440 also exposed a test fixture that still generates 1920 × 1080 frames. A control run with a full-size frame confirmed that the new failure is in test coverage.

| ID | Severity | Finding |
|---|---|---|
| 004-01 | Medium | A diagnostic screenshot can include content from a window covering the health bar. |
| 004-02 | Medium | F9 during a screen grab can still allow inference and a screenshot. |
| 004-03 | Low | An unsupported mouse binding passes validation and can block further input. |
| 004-04 | Low | A fixed 1080p test frame can produce misleading results for valid 1440p health coordinates. |

## 004-01 · The bot saves a frame it knows is covered

[Health visibility handling](../bot.py#L136-L147) · [Session screenshot writer](../session.py#L51-L61)

When the health patch is obscured, the bot correctly suspends healing. On the first covered reading, it also passes the full frame to the session logger. The resulting PNG can contain a notification or another application's content. Checking that the capture rectangle fits inside the game client does not prevent this.

**Evidence.** A simulated window reported the HP patch as covered. The synthetic frame contained a distinctive BGR value of (10, 20, 30) at the health pixel. Reading the generated `001_hp_covered.png` back from a temporary directory returned the same value. This demonstrates local retention. No external transmission was observed.

**Recommendation.** Keep the warning and event count, but omit the frame from the covered-health event. Suppress other diagnostic screenshots for frames known to contain an overlay, including later reuse of the cached frame. Add a test that verifies a covered frame triggers the warning without writing its pixels to disk.

## 004-02 · A stop during capture still permits a final decision

[Bot loop](../bot.py#L285-L331) · [Input guard](../game_input.py#L207-L209) · [Capture utility](../capture.py#L58-L64) · [Existing overlay test](../tests/test_bot.py#L548-L566)

The bot checks the stop event at the start of the loop. After grabbing a frame, it checks `idle_reason()`, which omits the stop event. F9 during the grab therefore allows another call to `step()`, including model inference, state changes and possible disk writes. The separate capture utility already rechecks stop after its grab.

**Evidence.** In the same probe as 004-01, the fake screen called `bot.stop()` inside `grab()` before returning the frame. The final stop reason was `kill switch`, but the session recorded one processed frame and saved the covered-health PNG. The fake backend recorded zero input events. The observed impact was delayed shutdown and extra processing, with no additional key or mouse presses.

**Recommendation.** Exit immediately after the grab if stopped. Check again after inference before starting a decision or saving diagnostics. Add a regression that stops from inside the grab and expects zero model calls, zero completed frames and no PNG. The existing overlay test sets the stop event during capture and expects a decision. Move that test's termination signal until after its first decision so it continues to exercise overlay timing independently.

## 004-03 · Invalid mouse bindings can cause permanent release retries

[Configuration checks](../logic.py#L94-L112) · [Supported buttons](../game_input.py#L20-L21) · [Button state lookup](../game_input.py#L173-L175) · [Release processing](../game_input.py#L319-L340)

The configuration validator checks key names but skips mouse buttons. The release checker indexes a fixed dictionary by the supplied button name. An unsupported name cannot become valid by retrying, so the bot can remain idle until stopped.

**Evidence.** With `MOUSE_INTERACT = "lef"` set in memory, validation returned no errors. Using the project's fake mouse backend and the production button lookup, `click_at()` returned true, the release recorded `KeyError('lef')`, and `ready()` returned false. Calling `release_all()` again failed identically. The exact native backend response to an invalid button was not tested.

**Recommendation.** Validate all mouse bindings against the supported names before installing hooks or sending input. Report the configuration field and invalid value. Test misspellings and each accepted alias. Keep retries for genuine release failures.

## 004-04 · The shared test frame does not match the capture resolution

[Capture dimensions](../config.py#L6-L9) · [Health sample](../config.py#L26-L30) · [Test frame](../tests/conftest.py#L119-L126) · [Health test](../tests/test_bot.py#L37-L45)

The capture default changed to 2560 × 1440. The fixture still allocates a 1920 × 1080 image and paints the simulated health bar at the configured position. A coordinate in the bottom 360 rows or rightmost 640 columns is valid in the game configuration but can fall outside the test image. NumPy then computes a median over an empty patch.

**Evidence.** Set `HP_PIXEL = (1267, 267)` in memory only. The low-health test produced three COMBAT decisions and missed the expected initial HEAL. The combat-offset test passed with empty-slice warnings. Repeating the low-health scenario with a 2560 × 1440 frame restored HEAL, COMBAT, COMBAT. The probe coordinate is a boundary test, not a recommended calibration.

**Recommendation.** Build shared test frames from the configured width and height. For fixed-resolution tests, set matching dimensions and coordinates explicitly. Add a 1440p case with a health patch below row 1080 and assert that the sampled patch contains pixels.

**Calibration note.** The default health coordinate remains (950, 200). It is within bounds. Its placement on the actual 1440p HUD could not be verified without a gameplay frame.

## Follow-up from GPT-AUDIT-003

| Prior ID | Status | Verification |
|---|---|---|
| 003-01 | Resolved in tests | [Release handling](../game_input.py#L319-L340) verifies button state and retains unresolved buttons. [Regression tests](../tests/test_bot.py#L451-L473) cover blocking further input, recovery and shutdown after silent failure. |
| 003-02 | Resolved in tests | [Backup and installation](../train.py#L37-L78) use independent temporary paths. [Overlap tests](../tests/test_train.py#L104-L156) exercise interruptions around copies and replacements, including a second installation still loading when the first ends. |

The installer still documents that overlapping installs may skip a backup of an intermediate model. The reviewed fix addresses shared staging files. It does not serialize all installations.

## Verification and limits

- `python -m pytest -q` passed all 115 tests in 13.21 seconds at `e3df70e` with the default settings. The alternate-coordinate run is reported separately in 004-04.
- `git diff --check c29b140 HEAD` passed.
- Separate probes used simulated input, a synthetic frame and temporary files. They are outside the 115-test suite.
- Native Windows input, actual desktop overlays, real model inference and GPU execution remain unverified on this macOS host.
- This review changed only the audit report.
