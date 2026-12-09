"""Entry point: python -m logger.main   (or pythonw for no console window)."""
import ctypes
import signal
import sys
import threading

from . import config
from .input_tracker import InputTracker
from .server import BrowserState, start_server
from .window_tracker import WindowTracker
from .writer import EventWriter


def _crash_log():
    """pythonw has no console: write crashes to logs/logger_errors.txt so a silent stop can be explained."""
    import faulthandler
    import traceback
    from datetime import datetime

    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = config.LOG_DIR / "logger_errors.txt"
    fh = open(path, "a", encoding="utf-8", buffering=1)
    faulthandler.enable(fh)  # hard crashes (access violations in native hooks)

    def write(kind, exc_type, exc, tb):
        fh.write(f"\n--- {datetime.now().isoformat(timespec='seconds')} {kind}\n")
        fh.write("".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = lambda t, e, tb: write("main thread", t, e, tb)
    threading.excepthook = lambda a: write(f"thread {a.thread.name if a.thread else '?'}", a.exc_type, a.exc_value, a.exc_traceback)


def main():
    try:
        _crash_log()
    except Exception:
        pass
    # Report real pixel coordinates on scaled (125%/150%) displays, so click
    # positions match what UI Automation and WindowFromPoint expect.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

    stop_event = threading.Event()
    writer = EventWriter()
    browser_state = BrowserState()

    try:
        server = start_server(writer, browser_state, stop_event)
    except OSError:
        print(f"Port {config.PORT} is busy: the logger is probably already running.")
        sys.exit(1)

    writer.write("logger_start", "Start logging", source="logger",
                 log_dir=str(config.LOG_DIR), python=sys.version.split()[0])

    windows = WindowTracker(writer, stop_event)
    windows.start()
    inputs = InputTracker(writer, windows, browser_state, stop_event)
    inputs.start()

    def request_stop(*_):
        stop_event.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    print(f"Logging to {config.LOG_DIR}  (session {writer.session_id}). Ctrl+C to stop.")

    while not stop_event.wait(0.5):
        pass

    inputs.stop()
    windows.join(timeout=2)
    writer.write("logger_stop", "Stop logging", source="logger", force=True,
                 events_written=writer.count)
    server.shutdown()
    writer.close()


if __name__ == "__main__":
    main()
