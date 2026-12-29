# Step-by-Step Guide: ARPG YOLO Playtester Bot (Windows)

This guide walks you through setting up, configuring, training, and running your automated Windows ARPG playtester from scratch.

---

## Step 1: Prerequisites

1. **Install Python 3.10 or newer** from [python.org](https://www.python.org/downloads/).
   - During installation, check **"Add Python to PATH"**.
   - Verify by opening Command Prompt (`Win + R` -> `cmd`) and running:
     ```bat
     python --version
     ```
2. **Game Display Mode:** Launch your ARPG in **Windowed** or **Borderless Fullscreen** mode. Exclusive fullscreen can block `mss` screen capture or hide the OpenCV debug window.
3. **GPU Check (Optional but Recommended):**
   - If you have an NVIDIA GPU, training and real-time inference will run much faster with CUDA.
   - If you do not have an NVIDIA GPU, everything still runs on CPU, but training is much slower.
   - If you do, run **`install_gpu.bat`** once after Step 2. The standard install on Windows only includes CPU support.

---

## Step 2: First-Time Launch (Verify the Pipeline)

Before training your custom model, make sure the environment and hotkeys work.

1. Unzip the `yolo` folder to a convenient location (e.g., `C:\yolo`).
2. Double-click **`run.bat`**.
   - On the first run, it automatically creates a Python virtual environment (`venv`) and installs all libraries listed in `requirements.txt` (`ultralytics`, `mss`, `opencv-python`, `pydirectinput`, `numpy`, `keyboard`).
   - Because `weights/best.pt` does not exist yet, `bot.py` will automatically download `yolo11n.pt` as a fallback so you can test the loop immediately.
3. Click into your game window, wait a second, then press **`F8`** to confirm it. The bot prints the title of the window it locked onto and only sends input while that window is focused. To skip the confirmation, set `GAME_WINDOW_TITLE` in `config.py`; do this before leaving the bot unattended.
4. Test the safety controls:
   - Press **`F8`** to pause/resume the bot at any time.
   - Press **`F9`** to trigger the immediate kill switch.
   - Push the mouse into the **top-left corner of the main screen** to stop.
   - Press **`ESC`** while the `ARPG Bot Debug` window is focused to quit.

> **Tip:** If your ARPG runs with Administrator privileges, right-click `run.bat` and select **Run as administrator**, otherwise Windows will block simulated mouse clicks and keystrokes.

---

## Step 3: Configure `config.py` for Your ARPG

These are the game's binds. The bot uses the movement, skill, life flask and pick-up binds. Other flasks, skill swap and item highlight are off until you enable them in `config.py`, and the remaining UI keys are for reference only:

| Category | Action | Pre-Configured Bind |
| :--- | :--- | :--- |
| **Move** | Dodge roll | `SPACE` |
| **Move** | Move (WASD mode) | `W` / `A` / `S` / `D` |
| **Move** | Move (click) | `MOUSE 1` (left) |
| **Move** | Force move | `MOUSE 3` (middle) |
| **Skills** | Skill slot 1 | `MOUSE 1` (left) |
| **Skills** | Skill slot 2 | `MOUSE 2` (right) |
| **Skills** | Middle mouse skill | `MOUSE 3` (`MOUSE_SKILL_3`) |
| **Skills** | Skill slots 3–7 | `Q` / `W` / `E` / `R` / `T` |
| **Skills** | Secondary skill set (swap) | `X` |
| **Flasks** | Flasks 1–5 | `1` / `2` / `3` / `4` / `5` (Life flask defaults to `1`) |
| **Flasks** | Charm / quick item | `LEFT CTRL` + `CLICK` |
| **UI** | Inventory | `I` |
| **UI** | Interact / pick up | `MOUSE 1` / `SPACE` |
| **UI** | Highlight items | `LEFT ALT` |
| **UI** | Character / passive tree | `C` / `P` |
| **UI** | Skills / gems | `G` |
| **UI** | Map (overlay / full) | `TAB` / `U` |
| **UI** | Atlas | `TAB` |
| **UI** | Social / party | `S` |
| **UI** | Chat | `ENTER` |
| **UI** | Cursor lock toggle | `OPTIONS` |

### Things You Still Need to Adjust in `config.py`
1. **Screen Resolution:** Set `MONITOR` to the area the game occupies. For a windowed game, `top` and `left` are where its picture starts on the screen. The area must lie entirely inside the game's picture; otherwise the bot and `capture.py` wait and print the values to use. The main monitor is recommended:
   ```python
   MONITOR = {"top": 0, "left": 0, "width": 2560, "height": 1440}
   ```
   Then check `CHARACTER_POS`, the `(x, y)` of your character's body in a screenshot of that area. By default it is the middle, 40% from the top.
2. **Movement Mode:** `MOVE_MODE` defaults to `"wasd"` (`W/A/S/D`). Change it to `"force_move"` (`MOUSE 3`) or `"click"` (`MOUSE 1`) if you want to test those modes. In `"wasd"` mode the `W` skill is turned off, because that key moves the character. For `"force_move"`, `MOUSE 3` must not also have a skill: rebind one of them, or set `MOUSE_SKILL_3 = None`.
3. **Health Bar Pixel (`HP_PIXEL`):**
   - Take a screenshot of your game at full health and open it in **MS Paint**.
   - Hover over the **30%–40% mark** of your red HP bar/orb and note the `(x, y)` coordinates in the bottom-left corner.
   - Enter them in `config.py` in **`(y, x)` order**:
     ```python
     HP_PIXEL = (1320, 150)      # (y, x)
     HP_RED_THRESHOLD = 70       # Triggers HEAL (Flask 1) when Red drops below 70
     HP_RED_MARGIN = 40          # ...or when Red isn't at least 40 above Green and Blue
     ```
   - These values fit a 2560x1440 screen where that pixel's Red is about 116 at full health and about 30 once emptied. For another game or resolution, set the threshold about halfway between your two values.
   - Coordinates are measured from the top-left of the `MONITOR` area, not the whole screen.
4. **Optional:** `UTILITY_FLASK_COOLDOWNS`, `SKILL_SWAP_INTERVAL`, `HOLD_HIGHLIGHT_WHILE_LOOTING`, and the exploration and target timeouts.

---

## Step 4: Collect and Label Gameplay Screenshots

To recognize your game's specific art style, enemies, and loot drops, build a small custom dataset.

### 1. Capture 100–200 Screenshots
- Play through different areas, lighting conditions, enemy types, and combat effects.
- Capture **100–200 PNG or JPG images**. The easiest way is to double-click **`capture.bat`**, which saves one every 5 seconds to `dataset/raw/` while you play, up to 300 (`F8` confirms the game window, then pauses; `F9` stops). To choose the interval and number yourself, run:
  ```bat
  venv\Scripts\python.exe capture.py --interval 3 --count 200
  ```
- Include **10–15 "empty" screenshots** (walking around with no enemies or loot visible). These negative examples prevent false positives on rocks, torches, or UI elements.

### 2. Label with Roboflow (Recommended)
1. Go to [roboflow.com](https://roboflow.com) and create a free account.
2. Click **+ New Project** -> select **Object Detection** -> name your project.
3. Upload your 100–200 screenshots and choose **Label Myself**.
4. Draw tight bounding boxes around every object using the exact lowercase names from `config.py` (e.g., `enemy`, `boss`, `loot`).
   - **Rule of thumb:** Label *every* visible enemy in each screenshot. Unlabeled enemies teach the model to ignore them.
5. Once labeled, go to **Versions** -> **Create New Version**:
   - Keep the default Train/Valid/Test split (e.g., 70% / 20% / 10%).
   - Optional: Add simple augmentations like slight brightness/exposure shifts if your game has dark dungeons.
6. Click **Export Dataset**:
   - Format: **YOLOv11**
   - Choose **Download zip to computer**.

### 3. Place Dataset in the Project Folder
Unzip the Roboflow export and copy its contents into `yolo/dataset/` so your folder structure looks like this:
```text
yolo/
├── dataset/
│   ├── data.yaml
│   ├── train/
│   │   ├── images/
│   │   └── labels/
│   └── valid/
│       ├── images/
│       └── labels/
├── weights/
├── bot.py
├── config.py
├── train.py
├── run.bat
└── ...
```

---

## Step 5: Train Your Custom YOLO Model

### Choosing the Right Base Model
Choose one with `--model`, for example `python train.py --model yolo11s.pt`:
- **`yolo11n.pt`** *(Default / Nano)*: Best all-rounder. Runs at very high FPS alongside your game.
- **`yolo11s.pt`** *(Small)*: Use this if your ARPG is zoomed out with tiny loot labels or dense enemy packs.

### Running Training
1. If you have an NVIDIA GPU, run `install_gpu.bat` once. `train.py` uses the GPU if it finds one, otherwise the CPU.
2. Open Command Prompt inside `yolo` and run:
   ```bat
   venv\Scripts\activate.bat
   python train.py
   ```
3. Watch the terminal output as it trains for 50 epochs.
   - Look for `mAP50` climbing toward `0.75–0.95+`.
4. When finished, the best model is copied to `weights/best.pt` automatically. Any previous model is kept there as a dated backup. If the new model scores worse than the installed one on your validation images, `train.py` asks before replacing it.

---

## Step 6: Run the Playtester

1. Launch your ARPG in Windowed or Borderless mode and load into a playable area.
2. Double-click **`run.bat`**.
3. Verify the console prints:
   ```text
   Loading custom model: weights/best.pt
   ```
   Also check for warnings about class names that don't match `config.py`; the bot ignores those objects.
4. Click into your game window, wait a second and press `F8` (no need for `F8` if `GAME_WINDOW_TITLE` is set).
5. Afterwards, look in the newest folder in `logs/` for the log, summary and screenshots.

### How the State Machine Behaves
On every frame, `bot.py` evaluates priorities in this exact order. If the screen is nearly black (`DARK_SCREEN_THRESHOLD`), it does nothing (`WAIT`):
1. **`HEAL`**: Triggered if `HP_PIXEL` red value drops below `HP_RED_THRESHOLD`, or is less than `HP_RED_MARGIN` above green and blue -> presses Flask `1`. After 3 presses without recovery it backs off for 10 seconds and carries on. If health still reads low after 45 seconds, the bot pauses until you press `F8`. While another window covers `HP_PIXEL`, health is unknown: the bot doesn't heal, and that time doesn't count towards the 45 seconds.
2. **`COMBAT`**: Triggered if any `ENEMY_CLASSES` are detected -> aims at the closest enemy, uses Skill 1 (`MOUSE 1`), Skills 2 and 3 (`MOUSE 2`, `MOUSE 3`) on cooldown, and cycles Skills 3–7 (`Q/W/E/R/T`). It gives up after 20 seconds on the same enemy if that enemy stays in one spot (180 for bosses). If the enemy is no longer detected, the bot stands still for half a second (`HOLD`, set by `ENEMY_LOST_WAIT`) before doing anything else, because the model misses enemies in some frames.
3. **`LOOT`**: Triggered if no enemies are present and `LOOT_CLASSES` are detected -> clicks `MOUSE 1` on the closest loot item. It gives up on an item after 4 seconds.
4. **`UNSTUCK`**: Triggered in `EXPLORE` mode if the screen barely changes over `STUCK_CHECK_INTERVAL` seconds -> dodge rolls (`SPACE`) in a new direction and remembers that the old one was blocked.
5. **`EXPLORE`**: Default fallback -> walks in one direction for about 4 seconds, then picks the least-visited direction, using `MOVE_MODE` (`W/A/S/D` by default). A black loading screen clears its memory of visited areas and walls.

---

## Step 7: Performance Tuning & Troubleshooting

### Boosting FPS
- **Debug Window:** It only appears if it fits outside the `MONITOR` area (a smaller game window or a second monitor), so the bot can't detect or click its own preview.
- **Hide the Debug Window:** Once you confirm detections look accurate, set `SHOW_DEBUG_WINDOW = False` in `config.py`.
- **Export for Faster Inference:** After training `best.pt`, export it to ONNX (CPU/AMD) or TensorRT (NVIDIA):
  ```bat
  venv\Scripts\activate.bat
  yolo export model=weights/best.pt format=onnx
  ```
  Then update `MODEL_PATH = "weights/best.onnx"` in `config.py`.
- **Better Small-Loot Detection:** Training uses `--imgsz 960` by default. If small objects are still missed, try `--imgsz 1280` (uses more VRAM and lowers FPS). If the bot is too slow, train with `--imgsz 640`.

### Common Issues & Fixes
| Issue | Cause | Fix |
| :--- | :--- | :--- |
| Mouse/keyboard clicks do nothing in-game | Game is running as Admin or blocking input | Right-click `run.bat` -> **Run as administrator**, and ensure game is in Borderless/Windowed mode. |
| `No labels found` during training | Wrong paths inside `dataset/data.yaml` | Open `dataset/data.yaml` and make sure `train:` and `val:` point to `train/images` and `valid/images`. |
| Bot constantly triggers `HEAL` | Wrong `HP_PIXEL` coordinates or `(x, y)` swapped | Remember `HP_PIXEL` is `(y, x)`. Verify that the pixel's Red is well above `HP_RED_THRESHOLD` at full health. |
| Bot ignores enemies or clicks random scenery | Low dataset variety or `CONF_THRESHOLD` too high/low | Adjust `CONF_THRESHOLD` in `config.py` (try `0.35` to `0.60`), or add 50 more screenshots of missed cases and retrain. |
| CUDA Out of Memory during training | GPU VRAM limit exceeded | Run `python train.py --batch 4` (or `--batch 2`). |
| Bot does nothing | Game window not focused, or the screen counts as a loading screen | Click into the game. In very dark areas, lower `DARK_SCREEN_THRESHOLD`. |
| Bot pauses itself | Character died, or `HP_PIXEL` is wrong | Check the `low_hp_pause` screenshot in `logs/`, then press `F8`. |
| Bot or `capture.py` waits and says `MONITOR covers more than the game` | `MONITOR` is larger than the game window, or the window was moved | Set `MONITOR` to the values in the message, or move the window back. |
| Bot doesn't heal and the log says `Another window covers HP_PIXEL` | An overlay or window is on top of the health bar | Move or close it. Healing resumes by itself. |
| Bot waits and says `Still trying to release` | Windows refused to release a key or mouse button | It retries by itself. If it lasts, press and release that key or button yourself, then restart the bot. |
| Bot ignores objects or doesn't move in part of the screen | Another window covers that part of the game | Move other windows away. |
| `no kernel image is available` | The PyTorch build doesn't support your graphics card | Run `install_gpu.bat` again; it tests the card and picks a matching build. |
| Training uses the CPU despite an NVIDIA GPU | CPU-only PyTorch is installed | Run `install_gpu.bat`. |
