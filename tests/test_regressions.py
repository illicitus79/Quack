import time
from datetime import datetime

import pytest


@pytest.mark.parametrize("text, body", [
    ("Remind me to take daily vitamins at 9", "take daily vitamins"),
    ("Remind me to read the weekly report on Friday", "read the weekly report"),
    ("Remind me to send the monthly invoice tomorrow", "send the monthly invoice"),
])
def test_adjectives_are_not_a_repeat(notebook, text, body):
    reply = notebook.reply(text)
    reminder = notebook.planner.reminders()
    assert reminder and (reminder[0].body, reminder[0].repeat) == (body, None), reply


@pytest.mark.parametrize("text, body, spec", [
    ("Remind me to take vitamins daily at 9", "take vitamins", "daily@09:00"),
    ("Remind me to read the weekly report every Friday", "read the weekly report", "weekly:4@09:00"),
])
def test_real_repeats_still_work(notebook, text, body, spec):
    notebook.reply(text)
    reminder = notebook.planner.reminders()[0]
    assert (reminder.body, reminder.repeat) == (body, spec)


def test_a_task_is_never_refused_for_mentioning_a_past_time(notebook, monkeypatch):
    import quack_planner

    class Afternoon(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 7, 15, 0, tzinfo=tz)

    monkeypatch.setattr(quack_planner, "datetime", Afternoon)
    assert notebook.reply("Add a task to finish what I started this morning") == (
        "Added task 1. finish what I started this morning.")
