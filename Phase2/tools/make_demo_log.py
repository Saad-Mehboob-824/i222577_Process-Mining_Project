"""Generate a synthetic Phase 1 log of the expense-claim scenario.

Same JSONL format and activity labels the real logger writes, so the whole
Phase 2 pipeline can be tried before real data is recorded. Includes
unrelated activity (browsing, chat) that process isolation has to remove,
a rework loop, an optional step, steps in either order, and deliberate
procedure violations for conformance checking.

    python tools/make_demo_log.py            -> sample_data/demo_expense_claims.jsonl
"""
import json
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "sample_data" / "demo_expense_claims.jsonl"
TZ = timezone(timedelta(hours=5))
SESSION = "20261204-090000-demo01"
rng = random.Random(42)

events = []
clock = datetime(2026, 12, 4, 9, 0, 0, tzinfo=TZ)


def tick(lo=2, hi=12):
    global clock
    clock += timedelta(seconds=rng.uniform(lo, hi))
    return clock


def ev(event_type, activity, app, title, **extra):
    events.append({
        "event_id": uuid.uuid4().hex, "timestamp": tick().isoformat(timespec="milliseconds"),
        "session_id": SESSION, "user": "student", "host": "DEMO-PC", "source": "desktop",
        "event_type": event_type, "activity": activity, "app": app, "pid": 1000,
        "hwnd": 1, "window_title": title, **extra,
    })


def click(app, etype, name, title, double=False):
    label = app.replace(".exe", "")
    shown = re.sub(r"\d+", "#", name) if name else name  # same rule as Phase 1 labels.py
    what = f"{etype} '{shown}'" if name else etype
    ev("double_click" if double else "click", f"{'Double-click' if double else 'Click'} {what} in {label}",
       app, title, element_name=name, element_type=etype.capitalize() + "Control")


def focus(app, title):
    ev("window_focus", f"Switch to {app.replace('.exe', '')}", app, title)


# ---- process steps ------------------------------------------------------------
def open_claim(cid):
    focus("explorer.exe", "Inbox")
    click("explorer.exe", "listitem", f"claim_{cid}.txt", "Inbox", double=True)
    focus("notepad.exe", f"claim_{cid}.txt - Notepad")


def check_total(cid):
    focus("calculatorapp.exe", "Calculator")
    for _ in range(rng.randint(2, 5)):
        click("calculatorapp.exe", "button", "Plus", "Calculator")
    click("calculatorapp.exe", "button", "Equals", "Calculator")
    focus("notepad.exe", f"claim_{cid}.txt - Notepad")


def check_policy():
    focus("wordpad.exe", "policy.rtf - WordPad")
    ev("typing", "Type in wordpad", "wordpad.exe", "policy.rtf - WordPad", char_count=0)  # scroll/read


def write_decision(cid, folder, prefix):
    focus("wordpad.exe", "template.rtf - WordPad")
    ev("typing", "Type in wordpad", "wordpad.exe", "template.rtf - WordPad", char_count=rng.randint(40, 200))
    ev("key_press", "Press F12 in wordpad", "wordpad.exe", "template.rtf - WordPad", key="F12")
    click("wordpad.exe", "listitem", folder, "Save As", double=True)
    ev("typing", "Type into edit 'File name:' in wordpad", "wordpad.exe", "Save As",
       element_name="File name:", char_count=14)
    click("wordpad.exe", "button", "Save", "Save As")
    ev("title_change", "Change view in wordpad", "wordpad.exe", f"{prefix}_{cid}.rtf - WordPad")


def file_claim(cid):
    focus("explorer.exe", "Inbox")
    click("explorer.exe", "listitem", f"claim_{cid}.txt", "Inbox")
    ev("shortcut", "Press Ctrl+X in explorer", "explorer.exe", "Inbox", key="Ctrl+X")
    click("explorer.exe", "listitem", "Processed", "Inbox", double=True)
    ev("shortcut", "Press Ctrl+V in explorer", "explorer.exe", "Processed", key="Ctrl+V")


def distraction():
    """Unrelated activity between claims; isolation should drop it."""
    tick(20, 90)
    focus("chrome.exe", "YouTube - Google Chrome")
    click("chrome.exe", "button", "Play", "YouTube - Google Chrome")
    focus("whatsapp.root.exe", "WhatsApp")
    ev("typing", "Type in whatsapp.root", "whatsapp.root.exe", "WhatsApp", char_count=25)
    tick(400, 600)  # longer than the 5-minute gap: the next claim starts a new episode


def process(cid, amount, outcome, violation=None):
    open_claim(cid)
    checks = []
    if violation != "skip_calculator":
        checks.append(lambda: check_total(cid))
    if amount > 500 and violation != "skip_policy":
        checks.append(check_policy)
    rng.shuffle(checks)  # the two checks happen in either order
    if violation == "decide_first":
        write_decision(cid, "Approved", "decision")
        for c in checks:
            c()
    else:
        for c in checks:
            c()
        if outcome == "approve":
            write_decision(cid, "Approved", "decision")
        elif outcome == "reject":
            write_decision(cid, "Rejected", "decision")
        else:
            write_decision(cid, "Requests", "request")
    if outcome != "request" and violation != "no_filing":
        file_claim(cid)
    tick(10, 40)


# Only violations visible in the log: the claim amount is never logged, so a
# skipped policy check could not be told apart from a small claim.
VIOLATIONS = {"07": "skip_calculator", "13": "decide_first", "19": "decide_first",
              "24": "skip_calculator", "28": "skip_calculator"}

claims = []
for i in range(1, 31):
    cid = f"{i:02d}"
    amount = rng.choice([120, 240, 380, 460, 520, 760, 980, 1500])
    r = rng.random()
    outcome = "approve" if r < 0.6 else ("reject" if r < 0.8 else "request")
    claims.append((cid, amount, outcome))

resubmitted = []
for n, (cid, amount, outcome) in enumerate(claims):
    process(cid, amount, outcome, VIOLATIONS.get(cid))
    if outcome == "request":
        resubmitted.append((cid, amount))
    if n % 4 == 3:
        distraction()
    if n % 6 == 5 and resubmitted:  # receipt arrived: process the claim again
        rcid, ramount = resubmitted.pop(0)
        process(rcid, ramount, "approve")
for rcid, ramount in resubmitted:
    process(rcid, ramount, "approve")

OUT.parent.mkdir(parents=True, exist_ok=True)
with open(OUT, "w", encoding="utf-8") as fh:
    for e in events:
        fh.write(json.dumps(e) + "\n")
print(f"{len(events)} events, {len(claims)} claims -> {OUT}")
print("Deliberate violations:", VIOLATIONS)
