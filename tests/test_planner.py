from datetime import datetime

import pytest

from quack_planner import parse_when

NOW = datetime(2026, 12, 7, 14, 0)  # A Monday afternoon.


def when(text):
    return datetime.fromtimestamp(parse_when(text, now=NOW))


@pytest.mark.parametrize("text, expected", [
    ("in 20 minutes", datetime(2026, 12, 7, 14, 20)),
    ("in 1 hour 30 minutes", datetime(2026, 12, 7, 15, 30)),
    ("in twenty five minutes", datetime(2026, 12, 7, 14, 25)),
    ("at 9", datetime(2026, 12, 8, 9, 0)),
    ("9:30pm", datetime(2026, 12, 7, 21, 30)),
    ("noon tomorrow", datetime(2026, 12, 8, 12, 0)),
    ("tomorrow at 9 AM", datetime(2026, 12, 8, 9, 0)),
    ("at 3.45 PM on coming Tuesday", datetime(2026, 12, 8, 15, 45)),
    ("Friday at 17:30", datetime(2026, 12, 11, 17, 30)),
    ("next Monday at 8 am", datetime(2026, 12, 14, 8, 0)),
    ("2027-01-02 at 10:00", datetime(2027, 1, 2, 10, 0)),
])
def test_parse_when(text, expected):
    assert when(text) == expected


@pytest.mark.parametrize("text", ["whenever", "today at 9 am", "at 25:00", "in zero minutes"])
def test_parse_when_rejects(text):
    with pytest.raises(ValueError):
        when(text)
