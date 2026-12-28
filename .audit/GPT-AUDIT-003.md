# GPT-AUDIT-003 — ARPG YOLO State Machine Bot

Reviewed 2026-12-28 at `25f591a` with the local [WASD setting](../config.py#L48). Baseline [GPT-AUDIT-002](GPT-AUDIT-002.md) covered `adedc25`.

**Keep runs supervised until mouse releases can be verified.** Keyboard release recovery has improved. A silent mouse-up failure can still leave a button down while the bot continues to issue input. One additional issue affects overlapping model installations. The corner test was fixed during review.

## Verification

| Configuration | Result |
|---|---|
| Final working tree with updated tests and instructions, `wasd` | **102 passed in 12.61 seconds** including all three movement modes in the corner test. |
| Initial working tree, `MOVE_MODE = "wasd"` | 99 passed. The corner test stalled until interrupted with Ctrl+C, then failed its stop-reason assertion. |
| Initial tests with committed setting, `MOVE_MODE = "force_move"` | 100 passed in 12.69 seconds. Only the in-memory setting changed. |
| Source whitespace check | `git diff --check adedc25 -- ':!.audit'` passed. |

The tests ran on macOS with fake Windows input, capture and model dependencies. Separate probes below used simulated failures and temporary files. They establish application behavior under those conditions. Native Windows behavior, real model loading and GPU execution remain unverified. No source or configuration files were changed by this review.

## 003-01 · High · A silent mouse release failure clears the held-button record

[Mouse click](../game_input.py#L246-L256) · [Release verification](../game_input.py#L307-L326) · [Recovery loop](../bot.py#L306-L316)

Keyboard releases are checked against Windows state. For mouse buttons, any return from `mouseUp()` without an exception causes the button to be discarded from the held set. A release that has no effect bypasses retries, the input block and the shutdown warning. A subsequent cursor movement could turn into a drag.

**Reproduction.** Replace the fake backend's `mouseUp` with a no-op returning `None`, then call `click_at(100, 100, "left")`. The backend recorded movement and a button-down only. The click returned true, the held-button set was empty and `ready()` returned true. The probe did not press a physical button.

**Fix and regression test.** Check the appropriate mouse-button state after release. Treat an unavailable reading or a button still down as unresolved. Keep the existing retry and shutdown paths. Test a silent failure followed by recovery and a persistent failure that blocks new input while allowing cleanup to finish.

## 003-02 · Medium · The model staging path becomes available during installation

[Backup and replacement](../train.py#L42-L62) · [Installation tests](../tests/test_train.py)

When an active model exists, the installer reserves a staging path and copies the old model there. Moving that file to the backup at line 49 frees the staging name. At line 55 the installer reuses the name without reserving it again. A second installer can acquire it in between. The existing overlap test starts the second install during validation, after this gap has passed.

**Reproduction.** In a temporary directory, pause install A immediately before it copies the new weights. Reserve the same path for B with the project's `reserve()` function and write B's data. Resume A. It overwrote B's staged data and moved the shared file to the active path. B's reserved file was gone. Sequential same-second backups still passed their test.

**Fix and regression test.** Keep an independent staging file for the new model throughout its lifetime and use a separate temporary file for the backup. Test the interleaving immediately after backup publication. If every intermediate version needs a backup, serialize the complete operation per destination.

## Resolved during review · Corner fail-safe test

The initial corner test mocked only mouse movement. With [WASD movement](../bot.py#L226-L244), the loop never reached that mock. A separate probe raised the simulated corner exception from [the keyboard check](../game_input.py#L236-L244) before any key-down.

The [updated test](../tests/test_bot.py#L146-L157) now exercises click, force-move and WASD, simulates both fail-safe paths and includes a ten-second timeout. All three cases passed in the final working tree.

## Follow-up from GPT-AUDIT-002

| Prior ID | Status | Evidence |
|---|---|---|
| 002-01 | Partial | [Key verification and independent retries](../game_input.py#L286-L326) and [isolated shutdown steps](../bot.py#L354-L361) address keyboard and exception cases. Silent mouse failures remain in 003-01. |
| 002-02 | Resolved in tests | [Health visibility checks](../bot.py#L131-L160) cover the patch around capture. [Unknown readings](../logic.py#L131-L145) suspend the low-health timer. |
| 002-03 | Resolved in tests | [Capture](../capture.py#L58-L64) rechecks stop and pause after the grab and before saving. |
| 002-04 | Sequential collision resolved | [Exclusive name reservation](../train.py#L24-L34) preserves same-second backups. Finding 003-02 covers a separate overlap window. |

## Recommended order

Verify mouse releases first. Protect the model staging path before allowing overlapping installs.
