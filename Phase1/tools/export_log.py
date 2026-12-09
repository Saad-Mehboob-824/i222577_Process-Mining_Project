"""Convert the raw JSONL logs into CSV and/or XES for process-mining tools.

Examples
    python tools/export_log.py                         # all logs -> exports/events.csv + events.xes
    python tools/export_log.py --from 2026-12-01 --to 2026-12-03 --case app
    python tools/export_log.py --case idle --gap 10 --format xes

Case notions (--case), i.e. what one trace is:
    session  one logger run (start until stop/reboot)
    idle     a work episode: a new case starts after an idle period or a gap
             of more than --gap minutes without events (default)
    day      one calendar day
    app      everything done in one application, per session
    tab      one browser tab (desktop events are dropped)

These are starting points. Phase 2 is expected to do smarter process isolation;
the raw JSONL keeps every field needed for that.
"""
import argparse
import csv
import glob
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import quoteattr

ROOT = Path(__file__).resolve().parent.parent
NOISE = {"logger_start", "logger_stop", "logger_pause", "logger_resume", "logger_error",
         "window_present", "heartbeat"}


def load(paths, date_from, date_to):
    events = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    print(f"skipping bad line {path}:{n}", file=sys.stderr)
                    continue
                ts = datetime.fromisoformat(ev["timestamp"])
                if date_from and ts.date() < date_from or date_to and ts.date() > date_to:
                    continue
                ev["_ts"] = ts
                events.append(ev)
    events.sort(key=lambda e: e["_ts"])
    return events


def assign_cases(events, notion, gap_min):
    gap = timedelta(minutes=gap_min)
    out = []
    if notion == "idle":
        n, last_ts, last_session = 0, None, None
        for ev in events:
            new = (last_ts is None or ev["session_id"] != last_session
                   or ev["_ts"] - last_ts > gap or ev["event_type"] == "idle_end")
            if new:
                n += 1
            last_ts, last_session = ev["_ts"], ev["session_id"]
            if ev["event_type"] in ("idle_start", "idle_end"):
                continue  # boundary markers, not activities
            ev["case_id"] = f"episode-{n:05d}"
            out.append(ev)
        return out
    for ev in events:
        if notion == "session":
            case = ev["session_id"]
        elif notion == "day":
            case = ev["_ts"].strftime("%Y-%m-%d")
        elif notion == "app":
            if not ev.get("app"):
                continue
            case = f"{ev['session_id']}:{ev['app']}"
        elif notion == "tab":
            if ev.get("source") != "browser" or ev.get("tab_id") is None:
                continue
            case = f"{ev['session_id']}:tab-{ev['tab_id']}"
        else:
            raise ValueError(notion)
        ev["case_id"] = case
        out.append(ev)
    return out


def columns(events):
    first = ["case_id", "timestamp", "activity", "event_type", "source", "app", "window_title",
             "element_name", "element_type", "url", "domain", "user", "session_id", "event_id"]
    seen = dict.fromkeys(first)
    for ev in events:
        for k in ev:
            if not k.startswith("_"):
                seen.setdefault(k)
    return list(seen)


def write_csv(events, path):
    cols = columns(events)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:  # BOM so Excel reads UTF-8
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for ev in events:
            w.writerow({k: ev.get(k) for k in cols})


def _xes_attr(key, value):
    if isinstance(value, bool):
        return f'<boolean key={quoteattr(key)} value="{str(value).lower()}"/>'
    if isinstance(value, int):
        return f"<int key={quoteattr(key)} value=\"{value}\"/>"
    if isinstance(value, float):
        return f"<float key={quoteattr(key)} value=\"{value}\"/>"
    return f"<string key={quoteattr(key)} value={quoteattr(str(value))}/>"


def write_xes(events, path):
    traces = {}
    for ev in events:
        traces.setdefault(ev["case_id"], []).append(ev)
    skip = {"case_id", "timestamp", "activity", "user"}
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        fh.write('<log xes.version="1.0" xes.features="nested-attributes" xmlns="http://www.xes-standard.org/">\n')
        fh.write('  <extension name="Concept" prefix="concept" uri="http://www.xes-standard.org/concept.xesext"/>\n')
        fh.write('  <extension name="Time" prefix="time" uri="http://www.xes-standard.org/time.xesext"/>\n')
        fh.write('  <extension name="Organizational" prefix="org" uri="http://www.xes-standard.org/org.xesext"/>\n')
        fh.write('  <extension name="Lifecycle" prefix="lifecycle" uri="http://www.xes-standard.org/lifecycle.xesext"/>\n')
        fh.write('  <global scope="trace"><string key="concept:name" value=""/></global>\n')
        fh.write('  <global scope="event"><string key="concept:name" value=""/>'
                 '<date key="time:timestamp" value="1970-01-01T00:00:00.000+00:00"/></global>\n')
        fh.write('  <classifier name="Activity" keys="concept:name"/>\n')
        for case, evs in traces.items():
            fh.write(f"  <trace>\n    {_xes_attr('concept:name', case)}\n")
            for ev in evs:
                fh.write("    <event>\n")
                fh.write(f"      {_xes_attr('concept:name', ev['activity'])}\n")
                fh.write(f"      <date key=\"time:timestamp\" value={quoteattr(ev['timestamp'])}/>\n")
                fh.write(f"      {_xes_attr('org:resource', ev.get('user') or '')}\n")
                fh.write("      <string key=\"lifecycle:transition\" value=\"complete\"/>\n")
                for k, v in ev.items():
                    if k.startswith("_") or k in skip or v is None or v == "":
                        continue
                    fh.write(f"      {_xes_attr(k, v)}\n")
                fh.write("    </event>\n")
            fh.write("  </trace>\n")
        fh.write("</log>\n")
    return len(traces)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", nargs="*", default=[str(ROOT / "logs" / "events_*.jsonl")],
                   help="JSONL files or glob patterns")
    p.add_argument("--from", dest="date_from", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date())
    p.add_argument("--to", dest="date_to", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date())
    p.add_argument("--case", choices=["idle", "session", "day", "app", "tab"], default="idle")
    p.add_argument("--gap", type=float, default=5, help="minutes of silence that end an episode (--case idle)")
    p.add_argument("--format", choices=["csv", "xes", "both"], default="both")
    p.add_argument("--keep-noise", action="store_true", help="keep logger_* and window_present events")
    p.add_argument("--out", default=str(ROOT / "exports"), help="output folder")
    args = p.parse_args()

    paths = sorted({f for pattern in args.input for f in glob.glob(pattern)})
    if not paths:
        sys.exit("No log files found.")
    events = load(paths, args.date_from, args.date_to)
    if not args.keep_noise:
        events = [e for e in events if e["event_type"] not in NOISE]
    events = assign_cases(events, args.case, args.gap)
    if not events:
        sys.exit("No events left after filtering.")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"events_by_{args.case}"
    if args.format in ("csv", "both"):
        write_csv(events, out / f"{stem}.csv")
        print(f"CSV: {out / (stem + '.csv')}")
    if args.format in ("xes", "both"):
        n = write_xes(events, out / f"{stem}.xes")
        print(f"XES: {out / (stem + '.xes')}  ({n} traces)")
    print(f"{len(events)} events from {len(paths)} file(s)")


if __name__ == "__main__":
    main()
