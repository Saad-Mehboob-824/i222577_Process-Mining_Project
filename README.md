# Process Mining on Your Own Computer Activity

A two-phase process-mining project:

1. **Phase 1, Logger.** A Windows background logger plus a Chrome extension. They record what you do on the PC (apps, windows, clicks, shortcuts, web pages, form steps) as an event log, one JSONL file per day.
2. **Phase 2, Process Miner.** A local web app that reads those logs and turns them into a process model:
   - it isolates one process (application → website → cases);
   - it discovers a model with **Alpha**, **Alpha+** or the **Inductive Miner**;
   - it checks conformance with **token-based replay**, **causal footprints** and **alignments**, each with a step-by-step walkthrough.

```
Project/
├── Phase1/            Logger (Windows) + Chrome extension → Phase1/logs/events_YYYY-MM-DD.jsonl
│   ├── logger/        recording code (window/input tracking, UI Automation, local event server)
│   ├── chrome_extension/
│   ├── tools/export_log.py   JSONL → CSV / XES for ProM, Disco, pm4py
│   ├── install.ps1 · uninstall.ps1 · logger_ctl.py
│   └── logs/          your recorded days (not committed to git)
└── Phase2/            Process Miner web app (runs on Windows, macOS, Linux)
    ├── server.py      small JSON API + static UI, standard library only
    ├── miner/         loading, case notions, discovery, conformance, walkthroughs
    ├── static/        index.html · app.css · app.js · vendor/viz-standalone.js
    ├── sample_data/   synthetic demo log (expense claims)
    └── run.bat · run.sh · requirements.txt
```

---

## Requirements

| | Phase 1, Logger | Phase 2, Process Miner |
|---|---|---|
| OS | **Windows 10/11** only (Win32 hooks, UI Automation) | Windows, macOS or Linux |
| Python | 3.10+ (add it to PATH when installing) | 3.10+ |
| Packages | `psutil`, `pynput`, `uiautomation` (installed for you) | `pm4py 2.7`, `pandas` (installed for you) |
| Other | Google Chrome, for the extension | A browser. Graphviz is **not** needed, and the app runs offline. |

Get Python from <https://www.python.org/downloads/>. On Windows, tick **"Add python.exe to PATH"** in the installer. Check it with:

```powershell
python --version
```

---

## Quick start: just try the miner (any OS, about 5 minutes)

You don't need to record anything: a synthetic demo log is included.

**Windows:** double-click `Phase2\run.bat`, or run:

```powershell
.\Phase2\run.bat
```

**macOS / Linux:**

```sh
sh Phase2/run.sh
```

The first run creates `Phase2/.venv` and installs pm4py and pandas, which takes a few minutes. Later runs start at once. Open **http://localhost:8520** if it doesn't open by itself. Then:

1. **01 Source:** tick **DEMO · EXPENSE CLAIMS**, then **LOAD >>>**.
2. **02 Application:** pick **All applications**.
3. **04 Discovery:** choose **Inductive**. In the Cases table, tick claims 07, 13, 19, 24 and 28 to leave them out, then click **Discover**.
4. **05 Conformance:** choose **Alignments**. Exactly those 5 claims are flagged as deviating.

Stop the server with **Ctrl+C** in its console window.

---

## Full setup: record your own process (Windows)

### 1. Install the logger

```powershell
cd Phase1
```

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

This creates `Phase1\.venv`, installs the dependencies, adds a shortcut to your Startup folder so the logger runs at every login, and starts it with no console window. To install without autostart, add `-NoAutostart`.

### 2. Load the Chrome extension

1. Open `chrome://extensions`.
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and pick the `Phase1\chrome_extension` folder.
4. The extension's toolbar popup shows **connected** when it reaches the logger on `127.0.0.1:8765`.

### 3. Control the logger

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

For debugging, `.\.venv\Scripts\python.exe -m logger.main` runs it in a visible console (Ctrl+C stops it). `uninstall.ps1` stops the logger and removes the autostart shortcut. Your logs are kept.

### 4. Do the process several times

Process mining needs **repetitions**: do the same task (an order, a form, a file workflow) at least 5–10 times. Logs appear in `Phase1\logs\events_YYYY-MM-DD.jsonl`.

### 5. Mine it

Start Phase 2 (`Phase2\run.bat`). Your log days are listed under **01 Source**. Tick them, click **LOAD**, and continue as in the quick start.

### Using logs from another machine

The miner reads `Phase1/logs/` by default. To read any other folder, for example logs a teammate sent you, set `PM_LOGS` before starting.

Windows (PowerShell):

```powershell
$env:PM_LOGS = "C:\path\to\logs"; .\Phase2\run.bat
```

macOS / Linux:

```sh
PM_LOGS=/path/to/logs sh Phase2/run.sh
```

---

## Features

### Phase 1: Logger

- **Desktop:** app open/close, window open/close/focus and title changes. Every click names the UI element under it (button, menu item, tab), read through Windows UI Automation. Also records shortcuts (Ctrl+S, Alt+Tab…) and typing bursts. It stores the **character count only, never the text**.
- **Chrome extension:** tab open/switch/close, every navigation and how it happened (link, typed, reload, form submit), page clicks (text, id, CSS selector), which form fields changed (**never their values**), form submits, button state changes and page messages.
- **Idle detection:** idle start/end after 5 minutes without input.
- **Repeatable activity labels**, e.g. `Click button 'Save' in WINWORD`. Numbers are masked and long content is dropped, so the same step gets the same label each time.
- **Privacy controls:** password managers and sign-in pages are excluded by default (`logger/config.py`), and there's a pause command. The local port accepts events only from the extension.
- **Crash-safe output:** one JSON line per event, written as it happens.
- **Export** to CSV / XES for ProM, Disco or pm4py: `python tools/export_log.py --case idle --gap 5`.

### Phase 2: Process Miner

| Step | What it does |
|---|---|
| **01 Source** | Load one or more log days, or the demo. Desktop events inside a browser (clicks, file dialogs) are attached to the web page they belong to. |
| **02 Application / Website** | Pick an app (Chrome, Notepad, Explorer, …) and, for browsers, a website. A whole-PC "All applications" mode follows processes that cross apps. |
| **03 Traces** | Builds cases automatically and says whether there is enough data. Case notions: one object id in URLs (`/order/{id}`), rounds that end at the deepest funnel page (e.g. order confirmation), visits split by a pause, tabs, documents, or a regex on titles. **Event abstraction toggle:** HIGH LEVEL (one step per page or module, e.g. "Login", "Cart", "Checkout") or LOW LEVEL (every click). |
| **04 Discovery** | **Alpha**, **Alpha+** (with a fast variant for big logs), and the **Inductive Miner** (AUTO, IM, IMf with a noise slider, IMd). Shows the Petri net, plus the process tree for Inductive (→ sequence, × choice, ∧ parallel, ↺ loop, τ skip), shaded by frequency. Tick cases to leave them out and get a normative model. The same log always draws the same net. |
| **05 Conformance** | **Token-based replay** (p, c, m, r counters and fitness), **causal footprints** (log vs model matrices, differing cells in red), **alignments** (synchronous, log and model moves with costs), and **quality** (fitness, precision, generalization, simplicity). Lists non-conforming cases and gives a table per variant. |
| **Walkthroughs** | Click any variant to step through it (◀ ▶ / PLAY / arrow keys). Tokens move on the drawn net, missing tokens and skipped steps turn red, and the formulas update with your numbers. |
| **Performance** | Alignments on big models run in background worker processes as soon as a model is discovered. Progress shows in the status bar and results are cached. |

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` is not recognized | Reinstall Python with "Add to PATH", or use `py -3` on Windows. |
| `install.ps1` is blocked | Run it as shown, with `-ExecutionPolicy Bypass`. |
| Extension popup says "not connected" | Start the logger (`logger_ctl.py status`). Port 8765 must be free. |
| Clicks in some apps are missing | Apps running as administrator can't be read by a non-admin logger. Run the logger elevated if needed. |
| `Port 8520 is in use` | The miner is already running. Open http://localhost:8520, or start on another port: `python server.py 8530` inside `Phase2` with its `.venv`. |
| First Phase 2 start is slow | pm4py is being installed, or imported for the first time (about 10 s). Later starts are fast. |
| "Too few cases" verdict | Record the task more times, or choose a coarser case notion in 03 Traces. |
| Want a clean Phase 2 environment | Delete `Phase2/.venv` and run the launcher again. |

---

## Privacy note

Recorded logs contain window titles and URLs, which can include email subjects, file names and search terms. `Phase1/logs/` is therefore **git-ignored**. Review logs before sharing them, and pause the logger before doing anything private.

More detail: [Phase1/README.md](Phase1/README.md) (event schema, labels, exclusions) and [Phase2/README.md](Phase2/README.md) (case notions, algorithms, walkthrough maths).
# i222577_Process-Mining_Project
