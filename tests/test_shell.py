import time
import uuid

import pytest

from quack_shell import WM_HOTKEY, WM_LBUTTONUP, WM_TRAY, DesktopShell, duck_pixels, parse_hotkey


@pytest.mark.parametrize("text, expected", [
    ("Ctrl+Alt+Space", (0x0003, 0x20)),
    ("ctrl + shift + q", (0x0006, ord("Q"))),
    ("Win+F9", (0x0008, 0x78)),
    ("F8", (0, 0x77)),
])
def test_parse_hotkey(text, expected):
    assert parse_hotkey(text) == expected


@pytest.mark.parametrize("text", ["", "q", "Shift+q", "Space", "Ctrl+Banana", "Hyper+q", "Ctrl+F25", "Ctrl+"])
def test_unusable_hotkeys(text):
    with pytest.raises(ValueError):
        parse_hotkey(text)


def test_icon_pixels():
    pixels = duck_pixels(32)
    assert len(pixels) == 32 * 32 * 4
    assert pixels[3] == 0 and pixels[(16 * 32 + 4) * 4 + 3] == 255  # Clear corner, solid circle.


def wait_for(events, name):
    deadline = time.monotonic() + 3
    while name not in events and time.monotonic() < deadline:
        time.sleep(0.02)
    return name in events


def test_shell_reports_hotkey_and_clicks():
    events = []
    # An unlikely combination, so the test does not collide with the user's own shortcuts.
    shell = DesktopShell(events.append, hotkey="Ctrl+Alt+Shift+F23", name=f"QuackTest-{uuid.uuid4()}")
    try:
        assert shell.window and shell.has_icon and shell.hotkey_registered, events
        shell.user32.PostMessageW(shell.window, WM_HOTKEY, 1, 0)
        shell.user32.PostMessageW(shell.window, WM_TRAY, 1, WM_LBUTTONUP)
        assert wait_for(events, "hotkey") and wait_for(events, "show")
    finally:
        shell.close()
    assert not shell.thread.is_alive()
