# Phase 1: Desktop activity logger

A background program for Windows that records what you do on this PC as an event log for process mining:

- which apps you open, switch to and close
- which windows open and close, and when a window's title changes (a new document, a new folder, another browser tab)
- every mouse click, with the UI element under the cursor (button name, menu item, control type) found through Windows UI Automation
- keyboard shortcuts (Ctrl+S, Alt+Tab...) and Enter, Esc, Delete and F1–F12
- typing, logged as one event per burst with a character count only. Typed text is never stored.
- idle periods (no input for 5 minutes)
- in Chrome, via the extension: tab open/switch/close, every navigation and how it happened (link, typed URL, reload, form submit), clicks on page elements (link/button text, id, CSS selector), which form fields were changed (never their values) and form submits

Phase 2 reads the logs, isolates processes (case notions), and runs discovery (Alpha, Alpha+, Inductive Miner) and conformance checking (token-based replay, alignments).

## Setup

1. Install the logger and make it start at every login:

   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```

   This creates `.venv`, installs `psutil`, `pynput` and `uiautomation`, adds a shortcut to your Startup folder, and starts the logger with no console window. Use `-NoAutostart` to install without the shortcut.

2. Load the Chrome extension: open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, and pick the `chrome_extension` folder. The extension's toolbar popup shows whether it is connected to the logger.

## Controlling it

```powershell
.\.venv\Scripts\python.exe logger_ctl.py status
```
```powershell
.\.venv\Scripts\python.exe logger_ctl.py pause
```
```powershell
.\.venv\Scripts\python.exe logger_ctl.py resume
```
```powershell
.\.venv\Scripts\python.exe logger_ctl.py stop
```

To run it in a visible console while debugging: `.\.venv\Scripts\python.exe -m logger.main` (Ctrl+C stops it).
`uninstall.ps1` stops the logger and removes the autostart shortcut. Your logs are kept.

## Output

Logs go to `logs/events_YYYY-MM-DD.jsonl`, one JSON object per line, one file per day. Lines are written as they happen, so a crash or power cut loses at most the event in progress.

| Field | Meaning |
|---|---|
| `event_id` | unique id |
| `timestamp` | local time with UTC offset, millisecond precision |
| `session_id` | one logger run (login to logout/stop) |
| `user`, `host` | Windows user and PC name (`org:resource` in XES) |
| `source` | `desktop` (Windows hooks), `browser` (extension), `logger` (markers) |
| `event_type` | machine type, see below |
| `activity` | readable label, e.g. `Click button 'Save' in WINWORD`, `Navigate to github.com` |
| `app`, `pid`, `hwnd`, `window_title` | the app and window involved |
| `element_name`, `element_type`, `element_automation_id`, `element_class` | clicked or focused UI element (desktop) |
| `element_tag`, `element_id`, `element_selector`, `element_href` | clicked DOM element (browser) |
| `url`, `domain`, `tab_id`, `browser_window_id`, `transition_type` | browser context |
| `button`, `mouse_x`, `mouse_y` | for clicks |
| `key`, `char_count`, `duration_sec` | for shortcuts and typing bursts |

Event types:

- `desktop`: `app_open`, `app_close`, `window_open`, `window_close`, `window_focus`, `title_change`, `click`, `double_click`, `shortcut`, `key_press`, `typing`, `window_present` (already open at logger start)
- `browser`: `tab_open`, `tab_activate`, `tab_close`, `navigate` (activity names the page, e.g. `Navigate to /inventory.html on www.saucedemo.com`, ids masked), `page_title`, `page_click`, `page_double_click`, `field_change`, `form_submit`, `page_state_change` (a clicked control changed: `Button 'Add to cart' changed to 'Remove'`), `page_message` (an error, alert or confirmation the page shows, 80 chars max)
- `logger`: `logger_start`, `logger_stop`, `logger_pause`, `logger_resume`, `idle_start`, `idle_end`, `logger_error`

Activity labels are kept short and repeatable so discovery algorithms see the same step each time (rules in `logger/labels.py`):

- Only real controls (buttons, menu items, tabs, links, list items, text boxes) are named in the label, e.g. `Click button 'Save' in WINWORD`. Clicks on plain text, panels or empty space become `Click text in claude`, `Click pane in explorer`.
- Numbers become `#` and names are cut to 40 characters, so `Page 3 of 12` and `Page 4 of 12` are the same step.
- Names over 60 characters are treated as content (a chat message, an article title) and are neither labelled nor stored.
- A double-click is logged once, as `double_click`, without the single click that starts it.

When the extension is connected, clicks inside a Chrome page are logged only by the extension, so they aren't recorded twice. Clicks on Chrome's own UI (tab strip, address bar, bookmarks) are still logged by the desktop side.

## Exporting for mining tools

```powershell
.\.venv\Scripts\python.exe tools\export_log.py --case idle --gap 5
```

This writes `exports/events_by_<case>.csv` and `.xes`, ready for pm4py, ProM or Disco. Case notions: `idle` (work episodes split by idle/gaps, the default), `session`, `day`, `app`, `tab`. Filter by date with `--from 2026-12-01 --to 2026-12-07`.

Loading in Phase 2:

```python
import pandas as pd, pm4py
df = pd.read_json("logs/events_2026-12-01.jsonl", lines=True)
df = pm4py.format_dataframe(df, case_id="session_id", activity_key="activity", timestamp_key="timestamp")
```

## Privacy and exclusions (`logger/config.py`)

- Typed characters and form field values are never recorded.
- `EXCLUDED_APPS`: nothing is logged while these apps are in front. Password managers are listed by default.
- `EXCLUDED_DOMAINS`: browser events from these sites are dropped. Google and Microsoft sign-in pages are listed by default.
- Pause before doing anything you don't want in the dataset.
- The local port (8765) listens on 127.0.0.1 only. Websites cannot post fake events or stop the logger: event posts must come from a `chrome-extension://` origin, and control commands must have no browser origin at all.

Review the logs before sharing them with your group: window titles and URLs can contain email subjects, file names and search terms.

## Known limitations

- Clicks in apps running as administrator are not visible to a non-admin logger (Windows blocks it). Run the logger elevated if you need those.
- Firefox has no extension yet. Desktop tracking still sees Firefox windows, titles and clicks through UI Automation, but without URLs or DOM details.
- The extension's buffer lives in memory. If the logger is stopped while Chrome keeps running for a long time, the oldest buffered events beyond 2000 are dropped.
- Some apps expose little through UI Automation (games, some Electron apps, canvas-drawn UIs). Their clicks are logged with an empty or generic `element_name`.
