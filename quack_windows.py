"""Windows features used by Quack, through ctypes so no extra package is needed."""
import ctypes
import sys
from ctypes import wintypes
from pathlib import Path


ERROR_ALREADY_EXISTS = 183
ANY_PROCESS = 0xFFFFFFFF
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command():
    python = Path(sys.executable).with_name("pythonw.exe")
    app = Path(__file__).resolve().with_name("quack.py")
    return f'"{python if python.is_file() else sys.executable}" "{app}" --background'


def set_start_with_windows(enabled, *, key_path=RUN_KEY):
    """Add or remove Quack from the programs that start when this user signs in."""
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        if enabled:
            winreg.SetValueEx(key, "Quack", 0, winreg.REG_SZ, startup_command())
            return
        try:
            winreg.DeleteValue(key, "Quack")
        except FileNotFoundError:
            pass


def _kernel32():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    return kernel32


class SingleInstance:
    """Let one Quack run per Windows session. A second launch asks the first to show itself."""

    def __init__(self, name="Local\\QuackAssistant"):
        self.kernel32 = _kernel32()
        self.mutex = self.kernel32.CreateMutexW(None, False, name)
        self.first = ctypes.get_last_error() != ERROR_ALREADY_EXISTS
        self.event = self.kernel32.CreateEventW(None, False, False, name + ".show")

    def ask_to_show(self):
        # This process was just launched by the user, so it can pass on the right to take focus.
        ctypes.WinDLL("user32").AllowSetForegroundWindow(ANY_PROCESS)
        self.kernel32.SetEvent(self.event)

    def show_requested(self):
        return bool(self.event) and self.kernel32.WaitForSingleObject(self.event, 0) == 0

    def close(self):
        for handle in (self.event, self.mutex):
            if handle:
                self.kernel32.CloseHandle(handle)
        self.event = self.mutex = None
