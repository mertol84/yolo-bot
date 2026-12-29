# ARPG YOLO State Machine Bot (Windows)

A Python bot that watches your Windows screen, uses YOLO for real-time object detection, and runs a state machine (`HEAL`, `COMBAT`, `LOOT`, `HOLD`, `UNSTUCK`, `EXPLORE`, `WAIT`) to playtest your ARPG like a real player.

Only use it on a game you own or have permission to automate. Combat and looting need a model trained on your game; none is included.

## Quick Start (Run on the Fly)
1. Make sure **Python 3.10+** is installed on Windows.
2. Double-click **`run.bat`**.
   - On first run it creates a virtual environment, installs dependencies (`ultralytics`, `mss`, `opencv-python`, `pydirectinput`, `keyboard`), and launches `bot.py`.
3. Click into your game window (use **Windowed** or **Borderless** mode), wait a second and press **F8** to confirm it. Set `GAME_WINDOW_TITLE` in `config.py` to skip this.
4. Bot Controls:
   - Input is only sent while the game window is focused.
   - **F8**: Pause / Resume
   - **F9**: Kill Switch (Stop immediately)
   - **Mouse to the top-left corner of the main screen**: Stop
   - **ESC** (while Debug window is focused): Quit

## Pre-Configured Game Keybinds
Set in **`config.py`**:
- **Used by default:** movement, dodge (`SPACE`), skills (`MOUSE 1/2/3`, `Q/W/E/R/T`), life flask (`1`), pick up (`MOUSE 1`).
- **Available but off:** other flasks (`UTILITY_FLASK_COOLDOWNS`), skill swap (`SKILL_SWAP_INTERVAL`), item highlight (`HOLD_HIGHLIGHT_WHILE_LOOTING`).
- **Never pressed:** inventory, map, chat and other UI keys. They are listed as comments for reference.

## Playtest Output
Each run creates a folder in `logs/` with `bot.log`, `summary.json` (time per state, event counts, stop reason) and screenshots of stuck spots, abandoned targets, long low-health periods and crashes.

## Files
| File | Purpose |
| :--- | :--- |
| `bot.py` | Main loop and actions |
| `logic.py` | Decision logic |
| `game_input.py` | Window focus and keyboard/mouse output |
| `session.py` | Logs, screenshots and summary |
| `capture.py` | Collects screenshots for training (double-click `capture.bat`) |
| `train.py` | Trains the model and installs it in `weights/` |
| `install_gpu.bat` | Installs NVIDIA GPU support |

Run the tests on any OS with `pip install -r requirements-dev.txt`, then `python -m pytest`.

## Full Step-by-Step Guide
See **`INSTRUCTIONS.md`** for detailed setup, Roboflow labeling, YOLO training, configuration, and troubleshooting steps.
