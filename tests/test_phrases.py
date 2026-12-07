from datetime import datetime

import pytest

from quack_planner import _scheduled_body, parse_when

NOW = datetime(2026, 12, 7, 14, 0)  # A Monday afternoon.


@pytest.mark.parametrize("text, expected", [
    ("tomorrow", datetime(2026, 12, 8, 9, 0)),
    ("Friday", datetime(2026, 12, 11, 9, 0)),
    ("on Friday", datetime(2026, 12, 11, 9, 0)),
    ("next week", datetime(2026, 12, 14, 9, 0)),
    ("in half an hour", datetime(2026, 12, 7, 14, 30)),
    ("in a quarter of an hour", datetime(2026, 12, 7, 14, 15)),
    ("in an hour and a half", datetime(2026, 12, 7, 15, 30)),
    ("in two and a half hours", datetime(2026, 12, 7, 16, 30)),
    ("tonight", datetime(2026, 12, 7, 20, 0)),
    ("tonight at 8", datetime(2026, 12, 7, 20, 0)),
    ("at 8 tonight", datetime(2026, 12, 7, 20, 0)),
    ("this evening", datetime(2026, 12, 7, 18, 0)),
    ("this afternoon at 3", datetime(2026, 12, 7, 15, 0)),
    ("tomorrow morning", datetime(2026, 12, 8, 9, 0)),
    ("tomorrow morning at 7:30", datetime(2026, 12, 8, 7, 30)),
    ("tomorrow evening at 7", datetime(2026, 12, 8, 19, 0)),
    ("Friday afternoon", datetime(2026, 12, 11, 14, 0)),
    ("in the evening", datetime(2026, 12, 7, 18, 0)),
    ("in the morning", datetime(2026, 12, 8, 9, 0)),
    ("midnight tonight", datetime(2026, 12, 8, 0, 0)),
    ("December 12 at 9 AM", datetime(2026, 12, 12, 9, 0)),
    ("December 12th", datetime(2026, 12, 12, 9, 0)),
    ("on the 12th of December at 5 pm", datetime(2026, 12, 12, 17, 0)),
    ("5 pm on 12 Dec", datetime(2026, 12, 12, 17, 0)),
    ("January 3", datetime(2027, 1, 3, 9, 0)),
    ("March 1 2028 at noon", datetime(2028, 3, 1, 12, 0)),
])
def test_new_phrases(text, expected):
    assert datetime.fromtimestamp(parse_when(text, now=NOW)) == expected


def test_default_time_is_configurable():
    assert datetime.fromtimestamp(parse_when("tomorrow", now=NOW, default_time="7:45 AM")).hour == 7
    assert datetime.fromtimestamp(parse_when("tomorrow", now=NOW, default_time="rubbish")).hour == 9


@pytest.mark.parametrize("text, message", [
    ("12/12 at 9am", "month by name"),
    ("February 30", "doesn’t exist"),
    ("this morning", "in the future"),
    ("sometime", "Give me a time"),
    ("at", "Give me a time"),
])
def test_rejected(text, message):
    with pytest.raises(ValueError, match=message):
        parse_when(text, now=NOW)


@pytest.mark.parametrize("text, title", [
    ("review the report from Monday", None),
    ("buy tickets for Friday", None),
    ("plan the party for next week", None),
    ("summarize last Friday", None),
    ("prepare slides for tonight", None),
    ("water the plants every Monday", None),
    ("read about December 12", None),
    ("book a hotel in Paris", None),
    ("buy half and half", None),
    ("call mum tomorrow", "call mum"),
    ("send the form on Friday", "send the form"),
    ("take the bins out tomorrow night", "take the bins out"),
    ("renew the passport on December 12", "renew the passport"),
    ("send the form due Friday", "send the form"),
    ("pay rent for May at 5 pm", "pay rent for May"),
])
def test_deadline_in_a_task(text, title):
    body, due = _scheduled_body(text)
    assert (body, due is not None) == ((title, True) if title else (text, False))


def test_spoken_reminders(notebook):
    for text, body in (
        ("Remind me tomorrow to call mum", "call mum"),
        ("Remind me to take the bins out tomorrow night", "take the bins out"),
        ("Remind me in half an hour to check the oven", "check the oven"),
    ):
        reply = notebook.reply(text)
        assert reply.startswith("Reminder ") and reply.endswith(f"{body}."), reply


@pytest.mark.parametrize("hour, text, expected", [
    (21, "tonight", datetime(2026, 12, 7, 22, 0)),
    (19, "this evening", datetime(2026, 12, 7, 20, 0)),
    (15, "this afternoon", datetime(2026, 12, 7, 16, 0)),
    (23, "tonight", datetime(2026, 12, 8, 0, 0)),
])
def test_part_of_day_already_started(hour, text, expected):
    assert datetime.fromtimestamp(parse_when(text, now=NOW.replace(hour=hour))) == expected
