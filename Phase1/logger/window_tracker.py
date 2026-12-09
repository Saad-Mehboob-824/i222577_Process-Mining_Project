"""Tracks which app/window is in front, which apps are open, and user idle time.

Polling is used instead of WinEvent hooks: it needs no message loop, survives
explorer restarts, and a 300 ms delay is fine for process mining.
"""
import threading
import time

from . import config, win32


def _app_label(exe):
    return exe[:-4] if exe.endswith(".exe") else exe


def is_ignored(exe, title):
    return exe in config.IGNORED_APPS or (exe, title) in config.IGNORED_WINDOWS


class WindowTracker(threading.Thread):
    def __init__(self, writer, stop_event):
        super().__init__(name="window-tracker", daemon=True)
        self.w = writer
        self.stop_event = stop_event
        # Current foreground window, read by the input tracker.
        self.fg_hwnd = 0
        self.fg_pid = 0
        self.fg_app = ""
        self.fg_title = ""
        self._windows = {}      # hwnd -> (pid, exe, title)
        self._open_apps = {}    # exe -> number of open windows
        self._idle = False
        self._idle_since = None
        self._initial_scan_done = False

    # ---- helpers -----------------------------------------------------------
    def foreground_excluded(self):
        return self.fg_app in config.EXCLUDED_APPS

    def _title_for_log(self, exe, title):
        return "[excluded]" if exe in config.EXCLUDED_APPS else title

    def _emit(self, event_type, activity, exe, pid, hwnd, title, **extra):
        self.w.write(
            event_type,
            activity,
            app=exe,
            pid=pid,
            hwnd=hwnd,
            window_title=self._title_for_log(exe, title),
            **extra,
        )

    # ---- checks ------------------------------------------------------------
    def _check_foreground(self):
        hwnd = win32.foreground_window()
        if not hwnd:
            return
        h = win32.hwnd_int(hwnd)
        title = win32.window_title(hwnd)
        if h == self.fg_hwnd and title == self.fg_title:
            return
        pid = win32.window_pid(hwnd)
        exe = win32.exe_name(pid)
        changed_window = h != self.fg_hwnd
        prev_app = self.fg_app
        self.fg_hwnd, self.fg_pid, self.fg_app, self.fg_title = h, pid, exe, title
        if is_ignored(exe, title):
            return
        if changed_window and h not in self._windows and self._initial_scan_done:
            self._scan_windows()  # a brand-new window: log app_open before the focus
        label = _app_label(exe)
        if changed_window:
            self._emit(
                "window_focus",
                f"Switch to {label}",
                exe, pid, h, title,
                previous_app=prev_app or None,
                exe_path=win32.exe_path(pid),
            )
        elif title:
            # Same window, new title: a browser tab switch, a document opened in
            # an editor, a new folder in Explorer, ...
            self._emit("title_change", f"Change view in {label}", exe, pid, h, title)

    def _scan_windows(self):
        current = {}
        for h, (pid, title) in win32.app_windows().items():
            exe = win32.exe_name(pid)
            if not is_ignored(exe, title):
                current[h] = (pid, exe, title)

        for h, (pid, exe, title) in current.items():
            if h in self._windows:
                continue
            first_window = self._open_apps.get(exe, 0) == 0
            self._open_apps[exe] = self._open_apps.get(exe, 0) + 1
            if self._initial_scan_done:
                if first_window:
                    self._emit("app_open", f"Open {_app_label(exe)}", exe, pid, h, title,
                               exe_path=win32.exe_path(pid))
                self._emit("window_open", f"Open window in {_app_label(exe)}", exe, pid, h, title)

        for h, (pid, exe, title) in list(self._windows.items()):
            if h in current:
                continue
            self._emit("window_close", f"Close window in {_app_label(exe)}", exe, pid, h, title)
            self._open_apps[exe] = max(0, self._open_apps.get(exe, 1) - 1)
            if self._open_apps[exe] == 0:
                self._emit("app_close", f"Close {_app_label(exe)}", exe, pid, h, title)
                del self._open_apps[exe]
                win32.forget_pid(pid)

        self._windows = current

    def _check_idle(self):
        idle_for = win32.seconds_since_input()
        if not self._idle and idle_for >= config.IDLE_THRESHOLD_SEC:
            self._idle = True
            self._idle_since = time.time() - idle_for
            self.w.write("idle_start", "Go idle", source="logger",
                         idle_threshold_sec=config.IDLE_THRESHOLD_SEC)
        elif self._idle and idle_for < config.IDLE_THRESHOLD_SEC:
            self._idle = False
            duration = round(time.time() - self._idle_since, 1)
            self.w.write("idle_end", "Return from idle", source="logger",
                         idle_duration_sec=duration)

    # ---- thread loop -------------------------------------------------------
    def snapshot_open_apps(self):
        """Log what was already open when the logger started (initial state)."""
        for h, (pid, exe, title) in self._windows.items():
            self._emit("window_present", f"Window already open in {_app_label(exe)}",
                       exe, pid, h, title)

    def run(self):
        self._initial_scan_done = False
        self._scan_windows()
        self.snapshot_open_apps()
        self._initial_scan_done = True
        last_scan = time.monotonic()
        while not self.stop_event.is_set():
            try:
                self._check_foreground()
                now = time.monotonic()
                if now - last_scan >= config.WINDOW_SCAN_SEC:
                    self._scan_windows()
                    self._check_idle()
                    last_scan = now
            except Exception as exc:  # keep running no matter what one window does
                self.w.write("logger_error", "Logger error", source="logger",
                             where="window_tracker", error=repr(exc))
            self.stop_event.wait(config.FOREGROUND_POLL_SEC)
