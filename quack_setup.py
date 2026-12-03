import io
import logging
import re
import threading
from logging.handlers import RotatingFileHandler

from quack_config import PROJECT


SETUP_LOG = PROJECT / "data" / "setup.log"
_URL = re.compile(r"https?://[^\s<>'\"]+")
_logger = logging.getLogger("quack.setup")
_logger.setLevel(logging.INFO)
_logger.propagate = False
_handler = RotatingFileHandler(SETUP_LOG, maxBytes=256 * 1024, backupCount=1, encoding="utf-8", delay=True)
_handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s"))
_logger.addHandler(_handler)


def safe_detail(message):
    return _URL.sub("[URL]", str(message))


def log_setup(message):
    try:
        SETUP_LOG.parent.mkdir(parents=True, exist_ok=True)
        _logger.info(safe_detail(message))
    except OSError:
        # Diagnostics should never prevent an installation or its error from being shown.
        pass


def download_snapshot(repo, destination, patterns, report):
    from huggingface_hub import snapshot_download
    from tqdm.std import tqdm

    class DownloadProgress(tqdm):
        def __init__(self, *args, name=None, **kwargs):
            self.reconstruction = not (name or "").endswith(".transfer")
            kwargs.update(file=io.StringIO(), disable=report is None)
            super().__init__(*args, **kwargs)

        def display(self, msg=None, pos=None):
            if report is not None and self.reconstruction and self.unit == "B" and self.total:
                report("Saving model files", self.n, self.total)

    DownloadProgress.set_lock(threading.RLock())
    snapshot_download(repo, local_dir=destination, token=False, allow_patterns=patterns,
                      tqdm_class=DownloadProgress)
