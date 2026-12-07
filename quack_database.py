"""Create and upgrade the notebook database."""
import sqlite3
from contextlib import closing


# Entry n upgrades the database from version n to n + 1. Only ever append to this tuple:
# databases that already ran an entry will not run it again, so an edit never reaches them.
# Keep changes additive so an older Quack can still use an upgraded notebook.
MIGRATIONS = (
    # 1: when each note was saved. Notes from before this have no date.
    ("ALTER TABLE notes ADD COLUMN created_at INTEGER",),
    # 2: the schedule of a repeating reminder, empty for a one-time reminder.
    ("ALTER TABLE reminders ADD COLUMN repeat TEXT",),
)


def _backup(db, path, version):
    target = path.with_name(f"{path.name}.bak-v{version}")
    if not target.exists():
        with closing(sqlite3.connect(target)) as copy:
            db.backup(copy)


def prepare_database(path, baseline, migrations=None):
    """Bring the database up to date. Return True if a newer Quack created it."""
    migrations = MIGRATIONS if migrations is None else migrations
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.is_file() and path.stat().st_size > 0
    with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(migrations):
            return True
        db.executescript(baseline)
        if version < len(migrations) and existed:
            _backup(db, path, version)
        for number, statements in enumerate(migrations, 1):
            db.execute("BEGIN IMMEDIATE")
            try:
                # Read again under the write lock in case another process got here first.
                if db.execute("PRAGMA user_version").fetchone()[0] < number:
                    for statement in statements:
                        db.execute(statement)
                    db.execute(f"PRAGMA user_version = {number}")
                db.execute("COMMIT")
            except sqlite3.Error:
                db.execute("ROLLBACK")
                raise
    return False
