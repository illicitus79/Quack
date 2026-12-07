"""Notification-area icon, Windows notifications and a global hotkey, through ctypes.

Everything runs on one thread with a hidden window. Events are handed to a callback,
which must only queue them: Tk is not safe to call from this thread.
"""
import ctypes
import queue
import threading
from ctypes import wintypes


WM_DESTROY, WM_CLOSE, WM_HOTKEY, WM_NULL = 0x0002, 0x0010, 0x0312, 0x0000
WM_LBUTTONUP, WM_RBUTTONUP, NIN_BALLOONUSERCLICK = 0x0202, 0x0205, 0x0405
WM_TRAY, WM_NOTIFY_USER = 0x8001, 0x8002
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x01, 0x02, 0x04, 0x10
TPM_RETURNCMD, TPM_NONOTIFY = 0x0100, 0x0080
MODIFIERS = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "insert": 0x2D, "home": 0x24, "end": 0x23, "pause": 0x13}
MENU = ((1, "Open Quack", "show"), (2, "Quit Quack", "quit"))

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON),
    ]


def parse_hotkey(text):
    """Turn 'Ctrl+Alt+Space' into (modifiers, virtual key). Raise ValueError if unusable."""
    *held, key = [part.strip().casefold() for part in text.split("+")]
    help_text = "Enter a hotkey such as Ctrl+Alt+Space or Ctrl+Shift+F9."
    if any(part not in MODIFIERS for part in held):
        raise ValueError(help_text)
    modifiers = 0
    for part in held:
        modifiers |= MODIFIERS[part]
    if key in KEYS:
        code = KEYS[key]
    elif len(key) == 1 and key.isascii() and key.isalnum():
        code = ord(key.upper())
    elif key[:1] == "f" and key[1:].isdecimal() and 1 <= int(key[1:]) <= 24:
        code = 0x6F + int(key[1:])
    else:
        raise ValueError(help_text)
    # A bare letter or Shift+letter would take that key away from every program.
    if not modifiers & ~MODIFIERS["shift"] and not 0x70 <= code <= 0x87:
        raise ValueError("Include Ctrl, Alt or Win in the hotkey.")
    return modifiers, code


def duck_pixels(size=32):
    """The Quack mark as top-down BGRA pixels, so no icon file is needed."""
    def inside(x, y, left, top, right, bottom):
        across, down = (right - left) / 2, (bottom - top) / 2
        return ((x - left - across) / across) ** 2 + ((y - top - down) / down) ** 2 <= 1

    scale = 44 / size  # The mark is drawn on the same 44-unit grid as the window header.
    pixels = bytearray()
    for row in range(size):
        for column in range(size):
            x, y = (column + 0.5) * scale, (row + 0.5) * scale
            color = (0, 0, 0, 0)
            if inside(x, y, 0, 0, 44, 44):
                color = (0x9F, 0xF4, 0xE4, 255)
                beak = 31 <= x <= 39 and abs(y - 20) <= 3 * (39 - x) / 8
                if (inside(x, y, 9, 22, 33, 34) or inside(x, y, 19, 11, 34, 28) or beak) and not inside(x, y, 27, 15, 30, 18):
                    color = (0x29, 0x31, 0x1A, 255)
            pixels += bytes(color)
    return bytes(pixels)


def _libraries():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
    user32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    )
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.UnregisterClassW.argtypes = (wintypes.LPCWSTR, wintypes.HINSTANCE)
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
    user32.TranslateMessage.argtypes = user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
    user32.PostQuitMessage.argtypes = (ctypes.c_int,)
    user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
    user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
    user32.CreateIcon.argtypes = (
        wintypes.HINSTANCE, ctypes.c_int, ctypes.c_int, wintypes.BYTE, wintypes.BYTE,
        ctypes.c_char_p, ctypes.c_char_p,
    )
    user32.CreateIcon.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = (wintypes.HICON,)
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = (wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR)
    user32.TrackPopupMenu.argtypes = (
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPVOID,
    )
    user32.DestroyMenu.argtypes = (wintypes.HMENU,)
    user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
    shell32.Shell_NotifyIconW.argtypes = (wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW))
    return user32, shell32, kernel32


class DesktopShell:
    """Report 'show', 'quit', 'hotkey', 'icon_failed' or 'hotkey_failed' through on_event."""

    def __init__(self, on_event, *, icon=True, hotkey=None, name="QuackShell"):
        self.on_event = on_event
        self.wants_icon = icon
        self.hotkey = parse_hotkey(hotkey) if hotkey else None
        self.class_name = f"{name}-{id(self)}"
        self.window = None
        self.has_icon = False
        self.hotkey_registered = False
        self.notices = queue.Queue()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.ready.wait(5)

    def notify_user(self, title, body):
        if self.window and self.has_icon:
            self.notices.put((title, body))
            self.user32.PostMessageW(self.window, WM_NOTIFY_USER, 0, 0)

    def close(self):
        if self.window and self.thread.is_alive():
            self.user32.PostMessageW(self.window, WM_CLOSE, 0, 0)
            self.thread.join(3)
        self.window = None

    def _data(self, flags):
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(data)
        data.hWnd = self.window
        data.uID = 1
        data.uFlags = flags
        data.uCallbackMessage = WM_TRAY
        data.hIcon = self.icon
        data.szTip = "Quack"
        return data

    def _add_icon(self):
        data = self._data(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        self.has_icon = bool(self.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))

    def _show_menu(self):
        menu = self.user32.CreatePopupMenu()
        for number, label, _ in MENU:
            self.user32.AppendMenuW(menu, 0, number, label)
        point = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(point))
        self.user32.SetForegroundWindow(self.window)  # So the menu closes when clicked away.
        chosen = self.user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, point.x, point.y, 0, self.window, None)
        self.user32.PostMessageW(self.window, WM_NULL, 0, 0)
        self.user32.DestroyMenu(menu)
        for number, _, event in MENU:
            if number == chosen:
                self.on_event(event)

    def _handle(self, window, message, wparam, lparam):
        if message == WM_HOTKEY:
            self.on_event("hotkey")
        elif message == WM_TRAY:
            if lparam in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                self.on_event("show")
            elif lparam == WM_RBUTTONUP:
                self._show_menu()
        elif message == WM_NOTIFY_USER:
            while not self.notices.empty():
                title, body = self.notices.get()
                data = self._data(NIF_INFO)
                data.szInfoTitle = title[:63]
                data.szInfo = body[:255]
                self.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data))
        elif message == self.taskbar_created and self.wants_icon:
            self._add_icon()  # Explorer restarted, so the icon has to be added again.
        elif message == WM_CLOSE:
            self.user32.DestroyWindow(window)
        elif message == WM_DESTROY:
            if self.has_icon:
                self.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data(0)))
                self.has_icon = False
            if self.hotkey_registered:
                self.user32.UnregisterHotKey(window, 1)
            self.user32.PostQuitMessage(0)
        else:
            return self.user32.DefWindowProcW(window, message, wparam, lparam)
        return 0

    def _run(self):
        self.icon = None
        try:
            self.user32, self.shell32, kernel32 = _libraries()
            instance = kernel32.GetModuleHandleW(None)
            procedure = WNDPROC(self._handle)
            window_class = WNDCLASSW(lpfnWndProc=procedure, hInstance=instance, lpszClassName=self.class_name)
            self.taskbar_created = self.user32.RegisterWindowMessageW("TaskbarCreated")
            self.user32.RegisterClassW(ctypes.byref(window_class))
            self.window = self.user32.CreateWindowExW(
                0, self.class_name, "Quack", 0, 0, 0, 0, 0, None, None, instance, None,
            )
            if not self.window:
                self.on_event("icon_failed")
                return
            if self.wants_icon:
                self.icon = self.user32.CreateIcon(instance, 32, 32, 1, 32, bytes(128), duck_pixels(32))
                self._add_icon()
                if not self.has_icon:
                    self.on_event("icon_failed")
            if self.hotkey is not None:
                modifiers, code = self.hotkey
                self.hotkey_registered = bool(self.user32.RegisterHotKey(self.window, 1, modifiers | MOD_NOREPEAT, code))
                if not self.hotkey_registered:
                    self.on_event("hotkey_failed")
            self.ready.set()
            message = wintypes.MSG()
            while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                self.user32.TranslateMessage(ctypes.byref(message))
                self.user32.DispatchMessageW(ctypes.byref(message))
            self.user32.UnregisterClassW(self.class_name, instance)
        finally:
            if self.icon:
                self.user32.DestroyIcon(self.icon)
            self.ready.set()
