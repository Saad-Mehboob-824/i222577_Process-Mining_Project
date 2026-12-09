"""Local HTTP endpoint (127.0.0.1 only).

- POST /event            events from the Chrome extension
- GET  /status           logger status (used by logger_ctl.py and the extension popup)
- POST /control/<cmd>    pause | resume | stop (used by logger_ctl.py)

Web pages cannot use this to inject events or stop the logger: browsers always
send an Origin header on cross-site requests, and only chrome-extension://
origins may post events, while control commands must come with no Origin at all
(a local script, not a browser).
"""
import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import config

MAX_BODY = 256 * 1024
MAX_STR = 500
RESERVED = {"event_id", "session_id", "user", "host", "source"}


class BrowserState:
    def __init__(self):
        self.last_seen = 0.0
        self.extension_version = None

    def extension_alive(self):
        return time.time() - self.last_seen < config.EXTENSION_ALIVE_SEC


def _domain_excluded(url):
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in config.EXCLUDED_DOMAINS)


def _clean(value):
    if isinstance(value, str):
        return value[:MAX_STR]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:MAX_STR]


def make_handler(writer, browser_state, stop_event):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep stdout quiet
            pass

        def _send(self, code, payload=None):
            body = json.dumps(payload or {}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            origin = self.headers.get("Origin", "")
            if origin.startswith("chrome-extension://"):
                self.send_header("Access-Control-Allow-Origin", origin)
            self.end_headers()
            self.wfile.write(body)

        def _status(self):
            return {
                "running": True,
                "paused": writer.paused,
                "session_id": writer.session_id,
                "events_written": writer.count,
                "events_dropped_disk_full": writer.dropped,
                "log_dir": str(config.LOG_DIR),
                "extension_alive": browser_state.extension_alive(),
            }

        def do_GET(self):
            if self.path == "/status":
                origin = self.headers.get("Origin")
                if origin and not origin.startswith("chrome-extension://"):
                    return self._send(403, {"error": "forbidden"})
                return self._send(200, self._status())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            origin = self.headers.get("Origin")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._send(413, {"error": "too large"})
            raw = self.rfile.read(length) if length else b""

            if self.path == "/event":
                if not (origin or "").startswith("chrome-extension://"):
                    return self._send(403, {"error": "forbidden"})
                try:
                    data = json.loads(raw or b"[]")
                except ValueError:
                    return self._send(400, {"error": "bad json"})
                events = data if isinstance(data, list) else [data]
                browser_state.last_seen = time.time()
                written = 0
                for ev in events[:200]:
                    if isinstance(ev, dict) and self._write_browser_event(ev):
                        written += 1
                return self._send(200, {"ok": True, "written": written, "paused": writer.paused})

            if self.path.startswith("/control/"):
                if origin:
                    return self._send(403, {"error": "forbidden"})
                cmd = self.path.rsplit("/", 1)[-1]
                if cmd == "pause":
                    writer.write("logger_pause", "Pause logging", source="logger", force=True)
                    writer.paused = True
                elif cmd == "resume":
                    writer.paused = False
                    writer.write("logger_resume", "Resume logging", source="logger", force=True)
                elif cmd == "stop":
                    stop_event.set()
                else:
                    return self._send(404, {"error": "unknown command"})
                return self._send(200, self._status())

            self._send(404, {"error": "not found"})

        def _write_browser_event(self, ev):
            event_type = _clean(ev.pop("event_type", None))
            if not event_type:
                return False
            if event_type == "heartbeat":
                browser_state.extension_version = ev.get("extension_version")
                return False
            if _domain_excluded(ev.get("url")):
                return False
            activity = _clean(ev.pop("activity", event_type))
            ts = None
            ms = ev.pop("timestamp_ms", None)
            if isinstance(ms, (int, float)):
                ts = datetime.fromtimestamp(ms / 1000)
            ev.pop("timestamp", None)
            fields = {k: _clean(v) for k, v in ev.items() if k not in RESERVED and isinstance(k, str)}
            fields.setdefault("app", "chrome.exe")
            writer.write(event_type, activity, source="browser", timestamp=ts, **fields)
            return True

    return Handler


def start_server(writer, browser_state, stop_event):
    """Bind the port. Raises OSError if another logger instance already holds it."""
    server = ThreadingHTTPServer(("127.0.0.1", config.PORT), make_handler(writer, browser_state, stop_event))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name="http-server", daemon=True)
    thread.start()
    return server
