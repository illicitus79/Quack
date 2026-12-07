"""A small local log of errors: where they happened, never what was said or saved."""
import sqlite3
import sys
import threading
import traceback
from datetime import datetime

from quack_config import PROJECT
from quack_setup import safe_detail


LOG_PATH = PROJECT / "data" / "quack.log"
MAX_BYTES = 256 * 1024
# Messages from these describe the system. Others could quote the text being processed.
DESCRIBABLE = (RuntimeError, OSError, ImportError, sqlite3.Error)

enabled = True
_lock = threading.Lock()


def log_error(where, error):
    if not enabled:
        return
    detail = f": {safe_detail(error)[:300]}" if isinstance(error, DESCRIBABLE) else ""
    frames = "".join(traceback.format_tb(error.__traceback__))
    entry = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {where}: {type(error).__name__}{detail}\n{frames}"
    try:
        with _lock:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            if LOG_PATH.is_file() and LOG_PATH.stat().st_size > MAX_BYTES:
                LOG_PATH.replace(LOG_PATH.with_suffix(".log.1"))
            with LOG_PATH.open("a", encoding="utf-8") as log:
                log.write(entry)
    except OSError:
        pass  # Logging must never add a second failure.


def catch_unhandled(root):
    """Record errors that would otherwise vanish, since pythonw has no console."""
    def window_error(_type, error, _traceback):
        log_error("window", error)
        sys.__excepthook__(_type, error, _traceback)

    root.report_callback_exception = window_error
    sys.excepthook = lambda _type, error, _traceback: log_error("startup", error)
    threading.excepthook = lambda failure: log_error("background", failure.exc_value)
