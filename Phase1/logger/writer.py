"""Thread-safe JSONL event writer with one file per day.

Every event is a flat JSON object on its own line. A flat schema keeps the files
easy to load with pandas / pm4py (pd.read_json(path, lines=True)).
"""
import getpass
import json
import socket
import threading
import uuid
from datetime import datetime

from . import config

# Columns every event has, in this order. Extra keys are allowed and appended.
BASE_FIELDS = [
    "event_id",
    "timestamp",
    "session_id",
    "user",
    "host",
    "source",       # desktop | browser | logger
    "event_type",   # machine-readable type, e.g. click, window_focus, navigate
    "activity",     # human-readable label, e.g. "Click button 'Save'"
    "app",          # exe name, e.g. chrome.exe
    "pid",
    "hwnd",
    "window_title",
]


class EventWriter:
    def __init__(self):
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.session_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.user = getpass.getuser()
        self.host = socket.gethostname()
        self._lock = threading.Lock()
        self._day = None
        self._fh = None
        self.paused = False
        self.count = 0
        self.dropped = 0  # events lost because the log file could not be written

    def _file_for_today(self):
        day = datetime.now().strftime("%Y-%m-%d")
        if day != self._day:
            if self._fh:
                self._fh.close()
            path = config.LOG_DIR / f"events_{day}.jsonl"
            self._fh = open(path, "a", encoding="utf-8", buffering=1)  # line-buffered
            self._day = day
        return self._fh

    def write(self, event_type, activity, source="desktop", timestamp=None, force=False, **fields):
        """Append one event. `timestamp` is a datetime; defaults to now.

        `force` writes even while paused (used for pause/resume markers).
        """
        if self.paused and not force:
            return
        ts = timestamp or datetime.now()
        record = {
            "event_id": uuid.uuid4().hex,
            "timestamp": ts.astimezone().isoformat(timespec="milliseconds"),
            "session_id": self.session_id,
            "user": self.user,
            "host": self.host,
            "source": source,
            "event_type": event_type,
            "activity": activity,
        }
        for key in BASE_FIELDS[8:]:
            record[key] = fields.pop(key, None)
        for key, value in fields.items():
            record[key] = value
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            try:
                self._file_for_today().write(line + "\n")
                self.count += 1
            except OSError:
                # Disk full or log folder unavailable: drop the event rather than
                # crash a tracker thread. Writing resumes once space is freed.
                self.dropped += 1
                if self._fh:
                    try:
                        self._fh.close()
                    except OSError:
                        pass
                self._fh, self._day = None, None

    def close(self):
        with self._lock:
            if self._fh:
                self._fh.close()
                self._fh = None
