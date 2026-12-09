"""Settings for the activity logger. Edit these values, then restart the logger."""
from pathlib import Path

# Where event logs are written: one JSONL file per day, e.g. logs/events_2026-11-30.jsonl
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"

# Local HTTP port. The Chrome extension posts to it and logger_ctl.py talks to it.
# Only bound on 127.0.0.1, so nothing outside this PC can reach it.
PORT = 8765

# How often (seconds) the foreground window and the open-window list are sampled.
FOREGROUND_POLL_SEC = 0.3
WINDOW_SCAN_SEC = 2.0

# No mouse/keyboard input for this many seconds produces an idle_start event.
# Phase 2 can use idle gaps as natural case boundaries.
IDLE_THRESHOLD_SEC = 300

# Keystrokes are never stored. Typing is summarised as one "typing" event per burst
# (character count only). A burst ends after this many seconds without a keypress
# or when focus moves to another element.
TYPING_BURST_GAP_SEC = 2.0

# Look up the UI element under every click with Windows UI Automation
# (button name, control type, automation id). Turn off if it feels slow.
RESOLVE_CLICKED_ELEMENT = True

# If an ancestor has a useful name but the clicked leaf does not (e.g. an icon inside
# a button), walk up this many levels looking for one.
ELEMENT_PARENT_WALK = 3

# Nothing at all is logged while one of these apps is in the foreground (lower-case exe names).
EXCLUDED_APPS = {
    "keepass.exe",
    "keepassxc.exe",
    "1password.exe",
    "bitwarden.exe",
}

# The browser extension drops events for these domains (and their subdomains).
EXCLUDED_DOMAINS = {
    "accounts.google.com",
    "login.microsoftonline.com",
}

# Shell/system processes treated as noise: they never produce app/window events.
IGNORED_APPS = {
    "searchhost.exe",
    "searchapp.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "textinputhost.exe",
    "lockapp.exe",
    "systemsettingsbroker.exe",
}

# Individual (exe, window title) pairs treated as noise.
IGNORED_WINDOWS = {
    ("explorer.exe", "Program Manager"),  # the desktop background
    ("explorer.exe", ""),                 # taskbar and other untitled shell windows
}

# Browsers whose page content is covered by the Chrome extension. Clicks inside
# their page area are left to the extension (which knows the DOM element),
# as long as the extension has checked in within EXTENSION_ALIVE_SEC.
BROWSER_APPS = {"chrome.exe", "msedge.exe", "brave.exe"}
EXTENSION_ALIVE_SEC = 90
