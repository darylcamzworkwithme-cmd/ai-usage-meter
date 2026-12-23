"""Settings for Claude Usage Meter. Edit and restart the app."""

# Which AIs to show. "auto" = every one that is set up on this computer; or a list, e.g. ["claude", "openai"].
# Claude is read by asking Claude Code (`/usage`: free, no model call). OpenAI is read from Codex's own local
# session files. This app never reads or stores a login token for either. See SECURITY.md.
PROVIDERS = "auto"

# Only used for the local estimate (when real limits aren't available): tokens in one 5-hour block
# that count as 100%.
TOKEN_BUDGET = 2_000_000

# Time zone for reset times. None = this computer's time zone; or a fixed UTC offset in hours, e.g. 8.
UTC_OFFSET_HOURS = None

# Keyboard: name (or part of it) of the paired Bluetooth keyboard, used only to read its battery level.
KEYBOARD_NAME = "RK N99"

# RK N99 screen (from RK's config for the N99: 240x240, 512-byte pages).
WIDTH, HEIGHT = 240, 240

# At most one keyboard-screen upload per this many seconds (uploads show the keyboard's loading screen).
UPDATE_EVERY = 1800
# Animation frames on the keyboard screen: 1 = still picture (fastest), 2 = simple movement, 4 = smoother.
# Each frame adds about 4 seconds of loading.
KEYBOARD_FRAMES = 2

# Global hotkeys (modifiers: ctrl, alt, shift, win).
HOTKEY = "ctrl+alt+c"          # show the meter on the keyboard screen
WIDGET_HOTKEY = "ctrl+alt+w"   # show/hide the desktop widget

SWITCH_HOTKEY = "ctrl+alt+s"   # switch between AIs

# Windows notifications when the session crosses these levels, and when it resets.
ALERT_LEVELS = (0.75, 0.90)

# Options for the meter's "Sign in to Claude" button (runs `claude auth login <these>`, which opens your browser).
# "--claudeai" = Claude subscription. Use ["--sso"] to force SSO, or ["--claudeai", "--email", "you@example.com"].
SIGN_IN_ARGS = ["--claudeai"]
