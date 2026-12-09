"""Read event logs into one pandas DataFrame.

Supported: the Phase 1 JSONL logs, CSV (Phase 1 exports or any CSV with a
timestamp and activity column) and XES.
"""
import io
import os
import json
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd

# PM_LOGS points the app at another folder of Phase 1 logs (run_logs_added.bat).
PHASE1_LOGS = Path(os.environ.get("PM_LOGS") or Path(__file__).resolve().parents[2] / "Phase1" / "logs")


def list_phase1_logs():
    """Daily Phase 1 log files, newest first."""
    if not PHASE1_LOGS.exists():
        return []
    return sorted(PHASE1_LOGS.glob("events_*.jsonl"), reverse=True)


def _read_jsonl(data: bytes):
    rows = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue  # a half-written last line while the logger is running
    return pd.DataFrame(rows)


def _read_xes(data: bytes):
    import pm4py

    with tempfile.NamedTemporaryFile(suffix=".xes", delete=False) as fh:
        fh.write(data)
        path = fh.name
    try:
        df = pm4py.read_xes(path)
    finally:
        Path(path).unlink(missing_ok=True)
    return df.rename(columns={"concept:name": "activity", "time:timestamp": "timestamp",
                              "case:concept:name": "case_id"})


def read_bytes(name: str, data: bytes) -> pd.DataFrame:
    suffix = Path(name).suffix.lower()
    if suffix in (".jsonl", ".json"):
        df = _read_jsonl(data)
    elif suffix == ".csv":
        df = pd.read_csv(io.BytesIO(data), low_memory=False)
    elif suffix == ".xes":
        df = _read_xes(data)
    else:
        raise ValueError(f"Unsupported file type: {suffix}")
    df["source_file"] = name
    return df


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Common columns every later step relies on: timestamp (UTC), activity, event_type, app."""
    df = df.copy()
    if "timestamp" not in df.columns:
        for alt in ("time:timestamp", "time", "Timestamp", "start_time"):
            if alt in df.columns:
                df["timestamp"] = df[alt]
                break
    if "activity" not in df.columns:
        for alt in ("concept:name", "Activity", "activity_name"):
            if alt in df.columns:
                df["activity"] = df[alt]
                break
    missing = [c for c in ("timestamp", "activity") if c not in df.columns]
    if missing:
        raise ValueError(f"The log needs a {' and '.join(missing)} column.")
    # Parse to UTC (logs may mix offsets), then show in this PC's local time zone.
    local_tz = datetime.now().astimezone().tzinfo
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce", format="mixed").dt.tz_convert(local_tz)
    df = df.dropna(subset=["timestamp", "activity"])
    df["activity"] = df["activity"].astype(str)
    for col in ("event_type", "app", "source", "window_title", "session_id"):
        if col not in df.columns:
            df[col] = None
    df = df.sort_values("timestamp", kind="stable").reset_index(drop=True)
    return df


def load_files(files):
    """files: list of (name, bytes). Returns one normalised DataFrame."""
    frames = [read_bytes(name, data) for name, data in files]
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame()
    return normalise(pd.concat(frames, ignore_index=True))
