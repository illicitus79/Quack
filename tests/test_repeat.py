from datetime import datetime

import pytest

from quack_planner import parse_repeat
from quack_repeat import next_occurrence

NOW = datetime(2026, 12, 7, 14, 0)  # A Monday afternoon.


@pytest.mark.parametrize("text, spec, first", [
    ("every day at 9", "daily@09:00", datetime(2026, 12, 8, 9, 0)),
    ("daily at 5 pm", "daily@17:00", datetime(2026, 12, 7, 17, 0)),
    ("every morning", "daily@09:00", datetime(2026, 12, 8, 9, 0)),
    ("every evening at 7", "daily@19:00", datetime(2026, 12, 7, 19, 0)),
    ("every weekday at 8:30", "weekdays@08:30", datetime(2026, 12, 8, 8, 30)),
    ("on weekdays at 15:00", "weekdays@15:00", datetime(2026, 12, 7, 15, 0)),
    ("every Monday at 9", "weekly:0@09:00", datetime(2026, 12, 14, 9, 0)),
    ("at 9 every Friday", "weekly:4@09:00", datetime(2026, 12, 11, 9, 0)),
    ("every week on Thursday", "weekly:3@09:00", datetime(2026, 12, 10, 9, 0)),
    ("every month on the 1st", "monthly:1@09:00", datetime(2027, 1, 1, 9, 0)),
    ("monthly on the 31st at noon", "monthly:31@12:00", datetime(2026, 12, 31, 12, 0)),
])
def test_parse_repeat(text, spec, first):
    due, parsed = parse_repeat(text, now=NOW)
    assert (parsed, datetime.fromtimestamp(due)) == (spec, first)


def test_short_months_use_their_last_day():
    due = next_occurrence("monthly:31@09:00", datetime(2027, 1, 31, 10, 0))
    assert datetime.fromtimestamp(due) == datetime(2027, 2, 28, 9, 0)
    due = next_occurrence("monthly:31@09:00", datetime.fromtimestamp(due))
    assert datetime.fromtimestamp(due) == datetime(2027, 3, 31, 9, 0)


def test_unknown_spec_is_not_repeated():
    assert next_occurrence("hourly@09:00", NOW) is None
    assert next_occurrence(None, NOW) is None


def test_dismiss_moves_a_repeating_reminder_on(notebook):
    planner = notebook.planner
    planner.add_reminder("water", int(datetime(2026, 12, 7, 9, 0).timestamp()), "daily@09:00")
    planner.add_reminder("once", int(datetime(2026, 12, 7, 9, 0).timestamp()))
    planner.snooze_reminders([1], 600, now=NOW)
    assert datetime.fromtimestamp(planner.reminders()[1].due_at) == datetime(2026, 12, 7, 14, 10)
    planner.dismiss_reminders([1, 2], now=NOW.replace(minute=15))
    reminders = planner.reminders()
    assert [reminder.body for reminder in reminders] == ["water"]
    # Snoozing did not move the usual time.
    assert datetime.fromtimestamp(reminders[0].due_at) == datetime(2026, 12, 8, 9, 0)


@pytest.mark.parametrize("text", [
    "Remind me every Monday at 9 to water the plants",
    "Remind me to water the plants every Monday at 9",
    "Remind me to water the plants at 9 every Monday",
])
def test_spoken_repeating_reminder(notebook, text):
    reply = notebook.reply(text)
    assert reply.endswith("repeating every Monday. water the plants."), reply
    assert notebook.planner.reminders()[0].repeat == "weekly:0@09:00"
    assert "repeating every Monday" in notebook.reply("Show my reminders")
    assert notebook.reply("Cancel reminder 1").startswith("Cancelled reminder 1")


def test_spoken_snooze(notebook):
    assert notebook.reply("Snooze").startswith("No reminders are due")
    notebook.planner.add_reminder("tea", int(datetime.now().timestamp()) - 5)
    assert notebook.reply("Snooze").startswith("Snoozed until")
    assert notebook.reply("Snooze reminder 1 for half an hour").startswith("Snoozed until")
    assert notebook.reply("Snooze for 15 minutes").startswith("No reminders are due")
    assert notebook.planner.reminders()[0].due_at > datetime.now().timestamp() + 1700
