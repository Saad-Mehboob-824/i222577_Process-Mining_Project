"""Mouse clicks and keyboard activity, enriched with the UI element involved.

Low-level hooks (pynput) only push raw events onto a queue so the hooks never
block input. One worker thread drains the queue, asks UI Automation which
element was clicked / focused, and writes the events.

Privacy: the characters you type are never stored. Typing becomes one
"typing" event per burst with a character count. Shortcuts (Ctrl+S, Alt+F4...)
and a few navigation keys (Enter, Esc, Delete, F1-F12) are logged by name.
"""
import queue
import threading
import time
from datetime import datetime

from pynput import keyboard, mouse

from . import config, labels, win32
from .window_tracker import _app_label, is_ignored

MODIFIERS = {
    keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r,
    keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr,
    keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r,
    keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r,
}
MOD_NAME = {
    keyboard.Key.ctrl: "Ctrl", keyboard.Key.ctrl_l: "Ctrl", keyboard.Key.ctrl_r: "Ctrl",
    keyboard.Key.alt: "Alt", keyboard.Key.alt_l: "Alt", keyboard.Key.alt_r: "Alt",
    keyboard.Key.alt_gr: "AltGr",
    keyboard.Key.shift: "Shift", keyboard.Key.shift_l: "Shift", keyboard.Key.shift_r: "Shift",
    keyboard.Key.cmd: "Win", keyboard.Key.cmd_l: "Win", keyboard.Key.cmd_r: "Win",
}
NAMED_KEYS = {
    keyboard.Key.enter: "Enter",
    keyboard.Key.esc: "Esc",
    keyboard.Key.delete: "Delete",
    **{getattr(keyboard.Key, f"f{i}"): f"F{i}" for i in range(1, 13)},
}
TYPING_KEYS = {keyboard.Key.space, keyboard.Key.backspace}
DOUBLE_CLICK_SEC = 0.45
DOUBLE_CLICK_PX = 6


def _key_label(key):
    """Readable name for the non-modifier key of a shortcut, from its virtual-key code."""
    if key in NAMED_KEYS:
        return NAMED_KEYS[key]
    if isinstance(key, keyboard.Key):
        return key.name.capitalize()
    vk = getattr(key, "vk", None)
    if vk is not None and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
        return chr(vk)
    return f"VK{vk}" if vk is not None else "?"


class InputTracker:
    def __init__(self, writer, windows, browser_state, stop_event):
        self.w = writer
        self.windows = windows
        self.browser = browser_state
        self.stop_event = stop_event
        self.q = queue.Queue()
        self._mods = set()
        self._last_click = (0.0, 0, 0, None)
        self._burst = None  # dict while the user is typing
        self._pending_click = None  # single click held back in case a double-click follows
        self._pending_mono = 0.0
        self._auto = None
        self.worker = threading.Thread(target=self._work, name="input-worker", daemon=True)
        self.mouse_listener = mouse.Listener(on_click=self._on_click)
        self.key_listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)

    def start(self):
        self.worker.start()
        self.mouse_listener.start()
        self.key_listener.start()

    def stop(self):
        self.mouse_listener.stop()
        self.key_listener.stop()
        self.q.put(("stop",))
        self.worker.join(timeout=3)

    # ---- hook callbacks: must return fast ------------------------------------
    def _on_click(self, x, y, button, pressed):
        if not pressed:
            return
        now = time.monotonic()
        t, lx, ly, lb = self._last_click
        double = (button == lb and now - t < DOUBLE_CLICK_SEC
                  and abs(x - lx) <= DOUBLE_CLICK_PX and abs(y - ly) <= DOUBLE_CLICK_PX)
        self._last_click = (0.0 if double else now, x, y, button)
        self.q.put(("click", datetime.now(), now, x, y, button.name, double))

    def _on_press(self, key):
        if key in MODIFIERS:
            self._mods.add(MOD_NAME[key])
            return
        ts = datetime.now()
        held = self._mods - {"Shift"}
        if held:  # Ctrl/Alt/Win + key
            combo = "+".join(m for m in ("Ctrl", "Alt", "AltGr", "Win", "Shift") if m in self._mods)
            self.q.put(("shortcut", ts, f"{combo}+{_key_label(key)}"))
        elif key in NAMED_KEYS:
            self.q.put(("named_key", ts, NAMED_KEYS[key]))
        elif key in TYPING_KEYS or not isinstance(key, keyboard.Key):
            self.q.put(("char", ts))

    def _on_release(self, key):
        if key in MODIFIERS:
            self._mods.discard(MOD_NAME[key])

    # ---- worker ---------------------------------------------------------------
    def _work(self):
        if config.RESOLVE_CLICKED_ELEMENT:
            import uiautomation as auto
            self._auto = auto
            with auto.UIAutomationInitializerInThread():
                self._loop()
        else:
            self._loop()

    def _loop(self):
        while True:
            try:
                item = self.q.get(timeout=0.15)
            except queue.Empty:
                self._maybe_end_burst()
                self._maybe_flush_click()
                continue
            kind = item[0]
            if kind == "stop":
                self._flush_click()
                self._end_burst()
                return
            try:
                if self.w.paused or self.windows.foreground_excluded():
                    self._burst = None
                    self._pending_click = None
                    continue
                if kind == "click":
                    self._end_burst()
                    self._handle_click(*item[1:])
                    continue
                self._flush_click()
                if kind == "shortcut":
                    self._end_burst()
                    self._write_key("shortcut", item[1], item[2], f"Press {item[2]}")
                elif kind == "named_key":
                    self._end_burst()
                    self._write_key("key_press", item[1], item[2], f"Press {item[2]}")
                elif kind == "char":
                    self._handle_char(item[1])
            except Exception as exc:
                self.w.write("logger_error", "Logger error", source="logger",
                             where="input_tracker", error=repr(exc))

    # ---- element lookup -------------------------------------------------------
    def _describe(self, control):
        """Flatten a UIA control into element_* fields.

        Clicking the text or icon inside a button reports the text/icon; walk up
        to the nearest real control (button, menu item, link...) so the event
        names what was actually operated. Without one, fall back to the nearest
        named element, as context only.
        """
        if control is None:
            return {}
        leaf = control
        chosen = None
        node = control
        for _ in range(config.ELEMENT_PARENT_WALK + 1):
            if node is None:
                break
            if labels.short_type(node.ControlTypeName) in labels.ACTIONABLE:
                chosen = node
                break
            node = node.GetParentControl()
        if chosen is None:
            chosen = leaf
            node = leaf
            for _ in range(config.ELEMENT_PARENT_WALK):
                if node.Name:
                    chosen = node
                    break
                node = node.GetParentControl()
                if node is None:
                    break
        etype = labels.short_type(chosen.ControlTypeName)
        info = {
            "element_name": labels.element_fields(etype, chosen.Name),
            "element_type": chosen.ControlTypeName,
            "element_automation_id": chosen.AutomationId or None,
            "element_class": chosen.ClassName or None,
        }
        if chosen is not leaf:
            info["element_leaf_type"] = leaf.ControlTypeName
        return info

    def _element_at(self, x, y):
        if not self._auto:
            return {}
        try:
            return self._describe(self._auto.ControlFromPoint(int(x), int(y)))
        except Exception:
            return {}

    def _focused_element(self):
        if not self._auto:
            return {}
        try:
            return self._describe(self._auto.GetFocusedControl())
        except Exception:
            return {}

    # ---- event handlers -------------------------------------------------------
    def _handle_click(self, ts, mono, x, y, button, double):
        """Resolve the element right away (the UI may change soon after a click),
        but hold single clicks briefly: if a double-click follows, the single
        click that started it is dropped and only the double-click is logged."""
        record = self._build_click(ts, x, y, button, double)
        pending = self._pending_click
        if double and pending and pending["button"] == button:
            self._pending_click = None  # absorbed into the double-click
        else:
            self._flush_click()
        if record is None:
            return
        if double:
            self._write_click(record)
        else:
            self._pending_click = record
            self._pending_mono = mono

    def _maybe_flush_click(self):
        if self._pending_click and time.monotonic() - self._pending_mono > DOUBLE_CLICK_SEC:
            self._flush_click()

    def _flush_click(self):
        record, self._pending_click = self._pending_click, None
        if record:
            self._write_click(record)

    def _write_click(self, record):
        event_type, activity = record.pop("_event_type"), record.pop("_activity")
        self.w.write(event_type, activity, **record)

    def _build_click(self, ts, x, y, button, double):
        hwnd_at = win32.window_at(x, y)
        cls = win32.window_class(hwnd_at) if hwnd_at else ""
        root = win32.root_window(hwnd_at)
        pid = win32.window_pid(root) if root else 0
        exe = win32.exe_name(pid) if pid else "unknown"
        title = win32.window_title(root) if root else ""
        if exe in config.EXCLUDED_APPS:
            return None

        # Page content of a browser: the extension logs it with the DOM element.
        in_page = cls == "Chrome_RenderWidgetHostHWND"
        if in_page and exe in config.BROWSER_APPS and self.browser.extension_alive():
            return None

        element = self._element_at(x, y)
        etype = labels.short_type(element.get("element_type"))
        what = labels.element_label(etype, element.get("element_name"))
        prefix = {"left": "Click", "right": "Right-click", "middle": "Middle-click"}.get(button, "Click")
        if double:
            prefix = "Double-click"
        return dict(
            _event_type="double_click" if double else "click",
            _activity=f"{prefix} {what} in {_app_label(exe)}",
            timestamp=ts,
            app=exe,
            pid=pid,
            hwnd=win32.hwnd_int(root),
            window_title=title,
            button=button,
            mouse_x=int(x),
            mouse_y=int(y),
            window_class=cls,
            ignored_window=is_ignored(exe, title) or None,
            **element,
        )

    def _fg_fields(self):
        t = self.windows
        return dict(app=t.fg_app, pid=t.fg_pid, hwnd=t.fg_hwnd, window_title=t.fg_title)

    def _write_key(self, event_type, ts, key_name, activity):
        fields = self._fg_fields()
        element = self._focused_element()
        self.w.write(event_type, f"{activity} in {_app_label(fields['app'])}",
                     timestamp=ts, key=key_name, **fields, **element)

    def _handle_char(self, ts):
        now = time.monotonic()
        if self._burst and self._burst["hwnd"] != self.windows.fg_hwnd:
            self._end_burst()
        if self._burst is None:
            self._burst = {
                "start": ts,
                "start_mono": now,
                "last": now,
                "chars": 0,
                "hwnd": self.windows.fg_hwnd,
                "fields": self._fg_fields(),
                "element": self._focused_element(),
            }
        self._burst["chars"] += 1
        self._burst["last"] = now

    def _maybe_end_burst(self):
        if self._burst and time.monotonic() - self._burst["last"] >= config.TYPING_BURST_GAP_SEC:
            self._end_burst()

    def _end_burst(self):
        b, self._burst = self._burst, None
        if not b:
            return
        etype = labels.short_type(b["element"].get("element_type"))
        name = b["element"].get("element_name")
        target = f" into {labels.element_label(etype, name)}" if etype in labels.ACTIONABLE and name else ""
        self.w.write(
            "typing",
            f"Type{target} in {_app_label(b['fields']['app'])}",
            timestamp=b["start"],
            char_count=b["chars"],
            duration_sec=round(b["last"] - b["start_mono"], 1),
            **b["fields"],
            **b["element"],
        )
