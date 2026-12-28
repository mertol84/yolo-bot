# Configuration for ARPG YOLO State Machine Bot

# ==============================================================================
# SCREEN & MODEL SETTINGS
# ==============================================================================
# Screen capture region (adjust to match your game window / monitor resolution).
# It must lie entirely inside the game's picture, or the bot and capture.py wait and print the right values.
MONITOR = {"top": 0, "left": 0, "width": 2560, "height": 1440}

# Where your character stands in the capture region, as (x, y). In many ARPGs that is above the middle, because
# the camera makes room for the HUD. "Closest" targets and mouse movement are measured from here.
CHARACTER_POS = (MONITOR["width"] // 2, int(MONITOR["height"] * 0.4))

# Part of the game's window title, e.g. "My ARPG". If empty, the bot asks you to
# focus the game and confirm it with HOTKEY_TOGGLE_PAUSE. Set it before leaving the bot unattended.
GAME_WINDOW_TITLE = ""

# Path to your trained YOLO weights (falls back to 'yolo11n.pt' if not found)
MODEL_PATH = "weights/best.pt"

# Confidence threshold for detections
CONF_THRESHOLD = 0.45

# Class names expected from your trained YOLO model
ENEMY_CLASSES = {"enemy", "boss", "monster"}
LOOT_CLASSES = {"loot", "item", "chest"}
BOSS_CLASSES = {"boss"}  # Subset of ENEMY_CLASSES that gets the longer BOSS_TIMEOUT

# Health bar check pixel (y, x) in BGR format -> frame[y, x]
# Adjust to a pixel inside your HP bar/orb (~30-40% mark) that is bright red when full
HP_PIXEL = (1320, 150)
HP_RED_THRESHOLD = 70  # between a full bar (about 116 here) and an emptied one (about 30)
HP_RED_MARGIN = 40  # red must also beat green and blue by this much, or HP counts as low

# Healing limits, so an empty flask or wrong HP_PIXEL can't lock up the bot
HEAL_COOLDOWN = 1.0         # seconds between flask presses
HEAL_MAX_ATTEMPTS = 3       # presses without recovery before backing off
HEAL_RETRY_DELAY = 10.0     # seconds to back off for (the bot keeps fighting/moving)
LOW_HP_PAUSE_AFTER = 45.0   # pause if HP reads low for this long (dead or misconfigured)

# Average brightness (0-255) below which the screen counts as a loading screen.
# Lower it if the bot stands still in very dark areas.
DARK_SCREEN_THRESHOLD = 6

# ==============================================================================
# GAME KEYBINDS (key names are those of the "keyboard" library, e.g. "space", "left alt")
# ==============================================================================

# --- MOVE ---
# Movement style for EXPLORE/UNSTUCK: "click" (MOUSE 1), "force_move" (MOUSE 3), or "wasd"
MOVE_MODE = "wasd"
KEY_DODGE = "space"                              # Dodge roll
KEYS_WASD = {"up": "w", "left": "a", "down": "s", "right": "d"}  # Move (WASD mode)
MOUSE_MOVE_CLICK = "left"                        # Move (click) - MOUSE 1
MOUSE_FORCE_MOVE = "middle"                      # Force move - MOUSE 3

# --- SKILLS ---
MOUSE_SKILL_1 = "left"                           # Skill slot 1 (left mouse) - MOUSE 1
MOUSE_SKILL_2 = "right"                          # Skill slot 2 (right mouse) - MOUSE 2
MOUSE_SKILL_3 = "middle"                         # Skill on the middle mouse button - MOUSE 3 (None = no skill there)
KEYS_SKILLS = ["q", "w", "e", "r", "t"]          # Skill slots 3-7 (Q / W / E / R / T)
KEY_SKILL_SWAP = "x"                             # Secondary skill set (swap)

# Skill rotation cooldowns (seconds)
SKILL_2_COOLDOWN = 1.5                           # Right-click skill interval
SKILL_3_COOLDOWN = 4.0                           # Middle-click skill interval
SKILL_ROTATION_COOLDOWN = 2.0                    # Interval between Q/W/E/R/T casts

SKILL_SWAP_INTERVAL = 0                          # Press KEY_SKILL_SWAP this often in COMBAT (0 = never)

# --- FLASKS ---
KEY_LIFE_FLASK = "1"                             # Primary life flask used in HEAL state
# Other flasks to use during COMBAT, as key: seconds between uses. Example: {"2": 8.0, "3": 12.0}
UTILITY_FLASK_COOLDOWNS = {}

# --- LOOT ---
MOUSE_INTERACT = "left"                          # Interact / pick up (MOUSE 1)
KEY_HIGHLIGHT_ITEMS = "left alt"                 # Highlight items (LEFT ALT)
HOLD_HIGHLIGHT_WHILE_LOOTING = False             # Hold the highlight key while clicking loot

# Other game keys, for reference only (the bot never presses them):
#   Charm / quick item LEFT CTRL + CLICK, interact (secondary) SPACE, inventory I, character C,
#   passive tree P, skills/gems G, map overlay TAB, full map U, atlas TAB, social S, chat ENTER,
#   cursor lock OPTIONS

# ==============================================================================
# BOT CONTROLS & DEBUG
# ==============================================================================
# Global hotkeys (single keys, not combinations)
HOTKEY_TOGGLE_PAUSE = "f8"
HOTKEY_KILL_SWITCH = "f9"

# Stuck detection settings
STUCK_CHECK_INTERVAL = 2.5  # seconds between frame comparisons
STUCK_DIFF_THRESHOLD = 2.5  # mean pixel difference threshold below which bot is considered stuck

# Exploration
EXPLORE_HEADING_SECONDS = 4.0  # how long to walk in one direction before choosing again
EXPLORE_RADIUS = 0.2           # cursor distance from the centre, as a fraction of screen height

# Giving up on targets that can't be reached or killed (seconds spent on the same one)
LOOT_TIMEOUT = 4.0
ENEMY_TIMEOUT = 20.0
BOSS_TIMEOUT = 180.0
TARGET_RADIUS = 60             # pixels; a target that moves further than this gets a fresh timer
TARGET_IGNORE_DURATION = 10.0  # how long to ignore a spot after giving up
ESCAPE_DURATION = 2.0          # how long to walk away before engaging anything again
ENEMY_LOST_WAIT = 0.5          # how long to stand still when the enemy being fought is no longer detected

# Show live debug window with bounding boxes and current state.
# It is only shown if it fits outside the capture area above.
SHOW_DEBUG_WINDOW = True
