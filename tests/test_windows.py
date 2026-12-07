import uuid

from quack_windows import SingleInstance


def test_second_launch_asks_the_first_to_show():
    name = f"Local\\QuackTest-{uuid.uuid4()}"
    first, second = SingleInstance(name), SingleInstance(name)
    try:
        assert first.first and not second.first
        assert not first.show_requested()
        second.ask_to_show()
        assert first.show_requested()
        assert not first.show_requested()
    finally:
        second.close()
        first.close()
    again = SingleInstance(name)
    assert again.first
    again.close()


def test_start_with_windows_uses_the_given_key():
    import winreg

    from quack_windows import set_start_with_windows

    key_path = f"Software\\QuackTest-{uuid.uuid4()}"
    try:
        set_start_with_windows(True, key_path=key_path)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            command, _ = winreg.QueryValueEx(key, "Quack")
        assert command.endswith('quack.py" --background') and "pythonw.exe" in command
        set_start_with_windows(False, key_path=key_path)
        set_start_with_windows(False, key_path=key_path)  # Removing twice is fine.
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            assert winreg.QueryInfoKey(key)[1] == 0
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
