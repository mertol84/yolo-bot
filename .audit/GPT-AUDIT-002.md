# GPT-AUDIT-002 — ARPG YOLO State Machine Bot

Reviewed on 2026-12-28 at commit `adedc25`, compared with `97f5c6f` in [GPT-AUDIT-001](GPT-AUDIT-001.md).

**Keep runs supervised until input release failures are handled.** The current code addresses all eight scenarios from the previous audit. Four additional findings remain, including a failure path that can leave a movement key held after shutdown.

## Verification

- All 79 tests passed in 10.46 seconds on macOS, up from 55 in the previous review.
- `git diff --check 97f5c6f HEAD` passed. The tracked working tree was clean.
- Separate probes used simulated input, screen capture, synthetic frames and temporary model files. The probes below are separate from the 79 tests. The review changed only this report.
- Native Windows input and screen capture, real YOLO weights and GPU installation were not exercised. The input probes establish how the application handles simulated failures. They do not measure how often those failures occur on Windows.

## Open findings

| ID | Severity | Impact |
|---|---|---|
| 002-01 | High | A failed release can leave a key held and prevent the remaining cleanup. |
| 002-02 | Medium | A covered health indicator can trigger a flask press and an automatic pause. |
| 002-03 | Medium | A screenshot can be saved after a pause or stop request. |
| 002-04 | Low | Two model installs in one second can overwrite a rollback copy. |

### 002-01 — Failed releases are forgotten

[Input and release handling](../game_input.py#L195-L253) · [Shutdown sequence](../bot.py#L323-L327)

`release_all()` removes each key or button from its set before the backend confirms release. An exception aborts the loop. The outer shutdown attempt can recover other entries, but the failed entry is already gone. If shutdown itself raises, the remaining cleanup and summary write are skipped.

**Reproduction.** Hold W and D with a fake backend. When the first `keyUp` raised `OSError`, the first cleanup attempted one release and retained only the other key. In a separate run where both releases returned `False`, `hold()` returned `True` and the held-key set was empty. These observations concern application state. No physical keys were pressed.

**Fix and regression test.** Attempt each release independently, preserve failures for a bounded retry and report unresolved inputs. Ensure hook removal, window cleanup and session closure still run if release fails. Test an exception on the first release, an explicit failure response and a successful retry with a key and a mouse button held together.

### 002-02 — An overlay can trigger healing

[Health decision](../bot.py#L130-L164) · [Detection filtering](../bot.py#L274-L283) · [Window ownership check](../game_input.py#L126-L132) · [Health timer](../logic.py#L130-L148)

The new bounds checks correctly reject a capture rectangle outside the game. A non-activating overlay can still obscure the HP patch while the game stays focused. Detection centers undergo an ownership check, but the health sample does not. A grey overlay can consume flasks and eventually trigger the persistent low-health pause.

**Reproduction.** With valid geometry and focus, the fake window reported only the 3 × 3 patch around screen point (200, 950) as covered. A grey frame produced `HEAL` and a recorded press of `1`.

**Fix and regression test.** Convert the HP patch from capture coordinates to actual screen coordinates, accounting for the monitor offset and the configured (y, x) order. Treat covered samples as unknown and suspend health decisions without accruing low-health time. Cover the patch for longer than the pause threshold, then uncover it and verify healing resumes only for a valid low reading.

### 002-03 — Pause and stop during capture still allow a save

[Capture loop](../capture.py#L45-L66)

The loop checks pause and stop before grabbing the screen. After the grab, it checks only focus and geometry. An F8 or F9 event during the grab can therefore leave one extra training image on disk.

**Reproduction.** With `--count 1`, a fake screen invoked the registered F8 callback from inside `grab()`. The save function was called once. Repeating with F9 also produced one save call.

**Fix and regression test.** Recheck both events after the grab and before saving. Discard the frame on pause or stop. Test both callbacks inside `grab()`, require zero saves for the interrupted frame and verify that resuming takes a fresh screenshot.

### 002-04 — Model backups can collide

[Model installation](../train.py#L29-L44)

Backup names have one-second resolution and `os.replace()` overwrites an existing destination. The staging filename is also shared across installations targeting the same model.

**Reproduction.** With the clock fixed to one second and a stub model loader, install v2 over v1, then v3 over v2 in a temporary directory. Only v2 and v3 remained. The second backup replaced v1. Concurrent staging interference is an additional risk identified by inspection.

**Fix and regression test.** Use unique staging paths with the required model suffix and reserve unique backup names. If simultaneous installs are supported, serialize updates per target. Freeze the clock for two installs and assert that both backups survive alongside the active model.

## Follow-up from GPT-AUDIT-001

All eight earlier scenarios are closed within the scope of the automated tests and source review. The new findings above cover different failure conditions.

| Prior ID | Verified change |
|---|---|
| 1 | [Each key-down](../game_input.py#L195-L201) rechecks readiness, including the loot modifier and multi-key movement. |
| 2 | [Window confirmation](../game_input.py#L40-L63) requires F8 when no title is configured. [Mouse-down](../game_input.py#L189-L213) checks the real cursor, drift and ownership. |
| 3 | [Expired tracks](../logic.py#L210-L218) are removed before matching detections. |
| 4 | [Combat cooldowns and rotation](../bot.py#L182-L198) advance only when the input helper reports success. |
| 5 | [Stuck recovery](../logic.py#L331-L355) rolls back visits accumulated since the checkpoint. |
| 6 | [Weight installation](../train.py#L29-L44) stages and validates the copy before replacing the active model. Interrupted single installs preserve the original. |
| 7 | [Bot](../bot.py#L7-L10) and [capture](../capture.py#L9-L12) check the platform before importing Windows dependencies. |
| 8 | [Bot](../bot.py#L263-L306) and [capture](../capture.py#L40-L62) check client boundaries around each grab. Input readiness also checks the current client area. |

## Recommended order

Address release failures first. Then add the overlay and capture-interruption tests, followed by backup collision protection. Before unattended operation, verify stop and pause during movement, overlay handling and focus changes on Windows with a controlled test window.
