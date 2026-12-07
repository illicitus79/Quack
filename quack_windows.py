"""Windows features used by Quack, through ctypes so no extra package is needed."""
import ctypes
from ctypes import wintypes


ERROR_ALREADY_EXISTS = 183
ANY_PROCESS = 0xFFFFFFFF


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
