import sqlite3
from contextlib import closing

import pytest

from quack_database import prepare_database

BASELINE = "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL);"
ADD_COLUMN = (("ALTER TABLE notes ADD COLUMN created_at INTEGER",),)


def query(path, sql):
    with closing(sqlite3.connect(path)) as db, db:
        return db.execute(sql).fetchall()


def test_upgrade_keeps_data_and_backs_up(tmp_path):
    path = tmp_path / "n.sqlite3"
    prepare_database(path, BASELINE, ())
    query(path, "INSERT INTO notes (body) VALUES ('keep me')")
    assert not prepare_database(path, BASELINE, ADD_COLUMN)
    assert not prepare_database(path, BASELINE, ADD_COLUMN)  # Running again changes nothing.
    assert query(path, "SELECT body, created_at FROM notes") == [("keep me", None)]
    assert query(path, "PRAGMA user_version") == [(1,)]
    assert query(tmp_path / "n.sqlite3.bak-v0", "SELECT * FROM notes") == [(1, "keep me")]


def test_new_database_needs_no_backup(tmp_path):
    prepare_database(tmp_path / "n.sqlite3", BASELINE, ADD_COLUMN)
    assert [path.name for path in tmp_path.iterdir()] == ["n.sqlite3"]


def test_failed_migration_is_rolled_back(tmp_path):
    path = tmp_path / "n.sqlite3"
    broken = (("ALTER TABLE notes ADD COLUMN extra TEXT", "ALTER TABLE missing ADD COLUMN x TEXT"),)
    with pytest.raises(sqlite3.Error):
        prepare_database(path, BASELINE, broken)
    assert query(path, "PRAGMA user_version") == [(0,)]
    assert len(query(path, "PRAGMA table_info(notes)")) == 2


def test_newer_database_is_left_alone(tmp_path):
    path = tmp_path / "n.sqlite3"
    query(path, "PRAGMA user_version = 9")
    assert prepare_database(path, BASELINE, ())
    assert query(path, "SELECT name FROM sqlite_master") == []
