import sqlite3
from contextlib import closing
from datetime import date, datetime

from quack_notebook import Notebook


def run(path, sql, *parameters):
    with closing(sqlite3.connect(path)) as db, db:
        return db.execute(sql, parameters).fetchall()


def test_old_notebook_upgrades_and_keeps_notes(tmp_path):
    path = tmp_path / "notebook.sqlite3"
    run(path, "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
    run(path, "INSERT INTO notes (body) VALUES ('An old note.')")
    notebook = Notebook(path)
    assert notebook.notes() == ["An old note."]
    assert notebook.note_times() == {}
    notebook.save_note("A new note.")
    assert list(notebook.note_times()) == [2]
    assert (tmp_path / "notebook.sqlite3.bak-v0").is_file()
    # The previous Quack inserts without the new column.
    run(path, "INSERT INTO notes (body) VALUES ('From the other PC.')")
    assert len(notebook.notes()) == 3


def test_notes_by_period(notebook):
    notebook.prepare()
    today = date(2026, 12, 9)  # A Wednesday.
    for body, day in (("today", 9), ("yesterday", 8), ("monday", 7), ("sunday", 6), ("november", None)):
        notebook.save_note(body)
        moment = datetime(2026, 12, day, 12) if day else datetime(2026, 11, 30, 12)
        run(notebook.path, "UPDATE notes SET created_at = ? WHERE body = ?", int(moment.timestamp()), body)
    assert notebook.notes_from("today", today) == ["today"]
    assert notebook.notes_from("yesterday", today) == ["yesterday"]
    assert notebook.notes_from("this week", today) == ["monday", "yesterday", "today"]
    assert notebook.notes_from("last week", today) == ["november", "sunday"]
    assert notebook.notes_from("this month", today) == ["sunday", "monday", "yesterday", "today"]


def test_spoken_period(notebook):
    notebook.reply("Take a note: pack a charger")
    assert notebook.reply("Show my notes from today.") == "Here are your notes from today.\n1. Pack a charger"
    assert notebook.reply("Show my notes from yesterday") == "I found no dated notes from yesterday."
