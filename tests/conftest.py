import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def notebook(tmp_path):
    from quack_notebook import Notebook

    return Notebook(tmp_path / "notebook.sqlite3")
