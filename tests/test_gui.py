"""Smoke test of the windows against temporary data. No microphone, models or Ollama."""
import gc
import time
import tkinter as tk
from dataclasses import replace

import pytest

import quack
import quack_config
import quack_history
import quack_notebook_window
import quack_preferences
from quack_notebook import Notebook


def _tk_root():
    # Creating a second Tcl interpreter in one process fails now and then on Windows.
    for attempt in range(5):
        try:
            return tk.Tk()
        except tk.TclError:
            if attempt == 4:
                raise
            time.sleep(0.2)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(quack_config, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(quack.quack_log, "LOG_PATH", tmp_path / "quack.log")
    monkeypatch.setattr(quack_history, "HISTORY_PATH", tmp_path / "chat_history.json")
    monkeypatch.setattr(quack.quack_timing, "TIMING_PATH", tmp_path / "reply_speed.jsonl")
    monkeypatch.setattr(quack, "Notebook", lambda: Notebook(tmp_path / "notebook.sqlite3"))
    root = _tk_root()
    root.withdraw()
    app = quack.Quack(root)
    yield app
    app.close()
    gc.collect()  # Release Tk variables on this thread, not on a later background one.


def test_notebook_views(app):
    app.notebook.save_note("Pack a charger.", "Travel")
    app.notebook.add_items("shopping", ["milk"])
    app.notebook.planner.add_task("book a hotel")
    app.notebook.planner.add_reminder("call", int(time.time()) + 3600)
    app.open_notebook()
    window = app.notebook_window
    for index in range(len(window.entries)):
        window.navigation.selection_clear(0, "end")
        window.navigation.selection_set(index)
        window.show_selection()
        app.root.update()


def test_due_reminder_alert(app):
    app.notebook.planner.add_reminder("stretch", int(time.time()) - 5)
    app.show_due_reminders(app.notebook.planner.reminders(through=time.time()))
    assert app.reminder_alert is not None
    app.dismiss_reminders()
    assert app.reminder_alert is None


def test_reminder_watcher_wakes_for_a_new_reminder(app):
    time.sleep(0.5)  # Let the watcher settle into its long wait.
    app.notebook.planner.add_reminder("tea", int(time.time()) + 2)
    deadline = time.monotonic() + 6
    while app.reminder_alert is None and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.05)
    assert app.reminder_alert is not None


def test_edit_and_delete_from_the_window(app, monkeypatch):
    app.notebook.save_note("Pack a charger.", "Travel")
    app.notebook.save_note("Bins go out.")
    app.notebook.planner.add_task("book a hotel")
    app.open_notebook()
    window = app.notebook_window
    note_id = app.notebook.note_entries("charger")[0][0]
    window.select_note(note_id)
    monkeypatch.setattr(window, "ask_note", lambda value: value.replace("charger", "cable"))
    window.edit_note()
    assert app.notebook.notes("cable") == ["Pack a cable."]
    assert window.selected_note == note_id  # Editing keeps the note selected.
    monkeypatch.setattr(quack_notebook_window.messagebox, "askyesno", lambda *args, **kwargs: True)
    window.delete_note()
    assert app.notebook.notes() == ["Bins go out."]

    window.refresh(("tasks", "Tasks"))
    window.checklist.selection_set(0)
    window.remove_entry()
    assert app.notebook.planner.tasks() == []


def test_settings_window_round_trips_every_option(app, monkeypatch):
    monkeypatch.setattr(quack_preferences.Preferences, "refresh_models", lambda self: None)
    app.open_preferences()
    assert app.preferences.draft() == app.settings
    app.preferences.close()


def test_snooze_from_the_alert(app):
    app.notebook.planner.add_reminder("stretch", int(time.time()) - 5, "daily@09:00")
    app.show_due_reminders(app.notebook.planner.reminders(through=time.time()))
    app.snooze_reminders(3600)
    assert app.reminder_alert is None
    reminder = app.notebook.planner.reminders()[0]
    assert reminder.due_at > time.time() + 3500 and reminder.repeat == "daily@09:00"


def test_closing_to_the_tray_and_back(app, monkeypatch):
    shown = []

    class FakeShell:
        has_icon = True

        def __init__(self, on_event, **options):
            self.options = options

        def notify_user(self, title, body):
            shown.append(title)

        def close(self):
            pass

    monkeypatch.setattr(quack, "DesktopShell", FakeShell)
    app.settings = replace(app.settings, keep_in_tray=True, windows_notifications=True)
    app.start_desktop_shell()
    app.root.deiconify()
    app.close_window()
    app.root.update()
    assert app.root.state() == "withdrawn" and not app.closed.is_set()
    app.notebook.planner.add_reminder("stretch", int(time.time()) - 5)
    app.show_due_reminders(app.notebook.planner.reminders(through=time.time()))
    app.handle_shell_event("show")
    app.root.update()
    assert app.root.state() == "normal"
    assert shown == ["Quack is still running", "Quack reminder"]


def test_hotkey_starts_and_sends_a_recording(app, monkeypatch):
    app.audio_ready = True
    sent = []
    monkeypatch.setattr(app.microphone, "start", lambda: None)
    monkeypatch.setattr(app.microphone, "finish", lambda: "audio")
    monkeypatch.setattr(app, "start_turn", lambda **turn: sent.append(turn))
    app.microphone.peak = 1000
    app.hotkey_pressed()
    assert app.recording and app.click_recording
    app.hotkey_pressed()
    assert not app.recording and sent == [{"audio": "audio"}]


def test_conversation_is_kept_only_when_asked(app):
    app.chat.history = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello."}]
    app.keep_chat()
    assert not quack_history.HISTORY_PATH.exists()
    app.settings = replace(app.settings, remember_chat=True)
    app.keep_chat()
    app.chat.history = []
    app.restore_chat()
    assert app.last_reply == "Hello." and len(app.chat.history) == 2
    assert "Restored your last conversation" in app.transcript.get("1.0", "end")
    app.clear_chat()
    assert not quack_history.HISTORY_PATH.exists()


def test_no_microphone_while_hidden(app):
    closed = []

    class Listener:
        def close(self):
            closed.append(True)

    app.settings = replace(app.settings, keep_in_tray=True)
    app.reply_listener = Listener()
    app.shell = type("Shell", (), {"notify_user": lambda *args: None, "close": lambda self: None, "has_icon": True})()
    app.hide_to_tray()
    assert closed and app.reply_listener is None
    app.audio_ready = True
    playback = quack.ReplyPlayback()
    app.reply_playback = playback
    app.start_reply_listener(playback)
    assert app.reply_listener is None
