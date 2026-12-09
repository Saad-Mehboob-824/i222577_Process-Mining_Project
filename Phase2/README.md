# Phase 2: Process Miner (app → website → traces)

A local web app that reads the Phase 1 logs and isolates one process (application → website → cases). It then discovers a model (Alpha, Alpha+, Inductive Miner) and checks conformance (token-based replay, causal footprints, alignments), with step-by-step walkthroughs.

## Run it

- **Windows:** double-click `run.bat`.
- **macOS / Linux:** `sh run.sh`.

The first run creates `.venv` and installs `requirements.txt` (pm4py, pandas). After that it starts at once and opens http://localhost:8520, which is reachable only from this computer. Graphs are drawn by `static/vendor/viz-standalone.js`, so Graphviz is not needed and the app works offline.

Logs are read from `../Phase1/logs/events_*.jsonl`. To read another folder, set `PM_LOGS` before starting. The bundled demo log (`sample_data/demo_expense_claims.jsonl`) is always listed, so the app can be tried without recording anything.

## How it works

| Step | What you do | What happens |
|---|---|---|
| 01 Source | Tick one or more log days, or the demo | The log is loaded. Desktop events inside a browser (clicks, the file "Open" dialog, shortcuts) get the URL of the page they belong to. |
| 02 Application | Choose from the dropdown: Chrome, Notepad, File Explorer, Claude… | A desktop app is isolated at once. For a browser, a second dropdown lists the websites used in it. |
| 02 Website | Choose a site, e.g. `classroom.google.com` | Every event on that site is kept, including clicks and dialogs in the browser window. |
| 03 Traces | Nothing, or open "Tune the case notion" | Cases and events are made automatically, with a verdict on whether there is enough data to mine. |
| 04 Discovery | Alpha / Alpha+ / Inductive | Two tabs. **Petri net** shows the model for every algorithm. **Process tree** shows the Inductive Miner's tree, with a legend: → sequence, × choice, ∧ parallel, ↺ loop, τ skip. Alpha and Alpha+ build a net directly and have no tree. Tick cases in the Cases table to leave them out (normative model). |
| 05 Conformance | Token-based replay / Causal footprint / Alignments / Quality ×4 | Each method explains how it works in numbered steps, using your numbers. It shows the non-conforming cases, a table per variant, and a step-by-step walkthrough of any variant you click. |

### What one case is (picked automatically, can be changed)

- **Website:** one object in the URLs, such as each `/a/{id}` (assignment) or `/c/{id}` (course). The app finds these segments itself and picks the most specific one with at least 2 cases. Alternatives: each visit (split by a pause) or each tab.
- **Website without ids in the URL** (a shop, a form): **each round ending at a page**. The app finds the deepest page of the funnel that you reach often, e.g. `/checkout-complete.html`. Each case then runs from the shop page to the order confirmation, so 20 checkouts in a row become 20 cases. You can also choose "each round starting at a page".
- **Websites where the extension sees the page:** only in-page events are kept (clicks, fields, page changes, messages, state changes). Window-level Chrome events (tab switches, the Reload button) would be duplicates and noise. File dialogs opened by the page stay.
- **Desktop app:** each usage session (split by a pause), each document or window title, or an id found in titles by a regex.
- **All applications:** a process that spans apps (the demo: Explorer → Notepad → Calculator → WordPad). The id is read from titles. The regex is guessed from recurring tokens like `claim_07`.
- **+ Other apps within N s:** keeps steps in other apps just before or after, e.g. choosing a file in Explorer before uploading it.

Step labels for websites are "step + page type", e.g. `Navigate … [/u/{n}/c/{id}/a/{id}/details]`. Choose "Event type + page type (coarse)" if a site gives too many distinct steps. Inductive variant: AUTO uses exact IM on small logs and IMf (noise 0.2) when there are more than 40 distinct steps. On the saucedemo log, exact IM takes about 16 s with precision 0.06, and IMf takes about 4 s with precision 0.11. IMd (on the directly-follows graph) is instant but gives a loose "flower" model, with precision 0.02. Big models (more than 40 steps) make alignments search the process tree instead of the Petri net. This search starts in 3 worker processes as soon as the model is discovered, longest traces first. The status bar shows "ALIGNED n / N", and results are cached for the walkthroughs. Expect about 30 s for 21 traces of up to 90 steps, versus more than 5 minutes on the net. On some cases the tree search reports a deviation or two more than the true optimum. Only one copy of the server can run, so run.bat just opens the browser if it is already running. All browser tabs share that one server, so a Discover in one tab replaces the model in the others. Footprints of Inductive models always come straight from the tree, which is exact and fast.

## Conformance, step by step

Click a method, then click any variant (the first deviating one opens by itself). The player steps through it with |◀ ◀ ▶ ▶| or PLAY, or the arrow keys.

| Method | What the walkthrough shows |
|---|---|
| **Token-based replay** | The token game on the Petri net: tokens (●) move through the places, the fired transition turns red, and places where a **missing** token had to be created turn red. The counters p, c, m and r update at every step, ending in fitness = ½(1 − m/c) + ½(1 − r/p). Places and transitions have short names (P3, T7, τ2) so the text and the drawing match. |
| **Causal footprint** | The log's and the model's footprint matrices (→ ← ‖ #) side by side, with differing cells in red and footprint fitness = 1 − differing/all cells. The walkthrough checks one case pair by pair against the model. |
| **Alignments** | The optimal alignment move by move: synchronous (cost 0), τ (cost 0), log move `+` (cost 1), model move `−` (cost 1). The current transition is highlighted on the net, and skipped steps are red. Fitness = 1 − cost / (case length + shortest model run). |

On the demo, with claims 07, 13, 19, 24 and 28 left out of discovery:
- **Token replay** and **Alignments** flag all 5.
- **Footprints** flag only 13 and 19 (wrong order). Skipping the calculator inside a parallel part leaves every neighbouring pair legal. This is the known blind spot of footprints, and a good comparison point for a report.

The walkthrough plays the token game itself (in `miner/walk.py`). Its numbers match pm4py's for every fitting case and for Alpha/Alpha+ models. On a few non-fitting cases with many invisible steps, pm4py picks a slightly different τ route, so the per-case numbers can differ by about 0.03. The tables show pm4py's numbers.

## Is the app → website idea practical?

Yes, with two caveats the UI shows as you go:

1. **You need repetitions.** Filtering to a site gives you the traces at once, but a model needs the same task done several times. In the 03/12–04/12 logs, `classroom.google.com` per assignment (`/a/{id}`) gives 2 cases and per course (`/c/{id}`) 4. The verdict bar says when there are too few.
2. **Real processes cross apps.** Uploading a file uses the browser's Open dialog, which is kept, and sometimes Explorer, which is outside the site. Use "+ other apps within N s" or "All applications".

Demo check: All applications, with claims 07, 13, 19, 24 and 28 ticked "out", then Inductive and Alignments. Exactly those 5 claims are flagged (average fitness 0.97, 83.3 % fitting).

## Files

| File | Contents |
|---|---|
| `server.py` | Small JSON API plus static files (Python standard library) |
| `miner/pipeline.py` | The flow: list apps and sites, scope, case notions, verdict |
| `miner/walk.py` | Step-by-step token game, causal footprints, alignment moves |
| `miner/loading.py`, `isolation.py`, `focus.py` | Read the JSONL logs, attach desktop events to browser pages, build cases |
| `miner/discovery.py`, `alpha_plus_fast.py` | Alpha, Alpha+ (fast variant for big logs), Inductive Miner (IM / IMf / IMd) |
| `miner/conformance.py`, `align_pool.py` | Token replay, footprints, alignments, quality; tree alignments in worker processes |
| `miner/viz.py` | Graphviz DOT for Petri nets, DFGs and process trees |
| `requirements.txt`, `run.bat`, `run.sh` | Dependencies and launchers |
| `tools/make_demo_log.py` | Regenerates the synthetic demo log |
| `static/` | `index.html`, `app.css` (brutalist), `app.js` |
