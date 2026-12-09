"""Small ctypes wrappers around the Win32 calls the logger needs."""
import ctypes
from ctypes import wintypes

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
GA_ROOT = 2
DWMWA_CLOAKED = 14

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetAncestor.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
kernel32.GetTickCount.restype = wintypes.DWORD

try:
    dwmapi = ctypes.WinDLL("dwmapi")
except OSError:  # pragma: no cover
    dwmapi = None


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_exe_cache = {}


def hwnd_int(hwnd):
    return int(hwnd) if hwnd else 0


def window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _raw_pid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def window_pid(hwnd):
    """Process that owns the window's content.

    Store (UWP) apps such as Calculator, Settings and Photos live inside a frame
    owned by ApplicationFrameHost.exe; the real app process owns a child
    window. Return that child's pid so the app is logged under its own name.
    """
    pid = _raw_pid(hwnd)
    if not pid or exe_name(pid) != "applicationframehost.exe":
        return pid
    found = []

    def callback(child, _):
        cpid = _raw_pid(child)
        if cpid and cpid != pid:
            found.append(cpid)
            return False
        return True

    user32.EnumChildWindows(hwnd, EnumWindowsProc(callback), 0)
    return found[0] if found else pid


def exe_name(pid):
    """Lower-case exe name for a pid, cached (pids are reused rarely enough)."""
    cached = _exe_cache.get(pid)
    if cached:
        return cached
    try:
        name = psutil.Process(pid).name().lower()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        name = "unknown"
    _exe_cache[pid] = name
    return name


def forget_pid(pid):
    _exe_cache.pop(pid, None)


def exe_path(pid):
    try:
        return psutil.Process(pid).exe()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def foreground_window():
    return user32.GetForegroundWindow()


def root_window(hwnd):
    return user32.GetAncestor(hwnd, GA_ROOT) if hwnd else None


def window_at(x, y):
    return user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))


def _is_cloaked(hwnd):
    if not dwmapi:
        return False
    cloaked = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return cloaked.value != 0


def is_app_window(hwnd):
    """True for windows that show up on the taskbar / Alt-Tab (real app windows)."""
    if not user32.IsWindowVisible(hwnd):
        return False
    if user32.GetWindow(hwnd, 4):  # GW_OWNER: owned popups are not top-level apps
        return False
    if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return False
    if _is_cloaked(hwnd):  # hidden UWP windows / other virtual desktops
        return False
    return bool(window_title(hwnd))


def app_windows():
    """{hwnd_int: (pid, title)} for every visible top-level app window."""
    found = {}

    def callback(hwnd, _):
        if is_app_window(hwnd):
            found[hwnd_int(hwnd)] = (window_pid(hwnd), window_title(hwnd))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found


def seconds_since_input():
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    user32.GetLastInputInfo(ctypes.byref(info))
    return ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0
