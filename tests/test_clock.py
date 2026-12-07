from datetime import datetime

import pytest

from quack_clock import clock_reply

NOW = datetime(2026, 12, 7, 14, 5)


@pytest.mark.parametrize("text", [
    "What time is it?", "what time is it", "Hey Quack, what's the time?", "Can you tell me the time, please?",
    "Do you know what time it is?", "What is the time now?",
])
def test_time(text):
    assert clock_reply(text, NOW) == "It’s 2:05 PM."


@pytest.mark.parametrize("text", [
    "What's the date?", "What is today's date?", "What date is it today?", "What day is it?",
    "What day is today?", "Tell me the date.", "What’s today?",
])
def test_date(text):
    assert clock_reply(text, NOW) == "Today is Monday, December 7, 2026."


@pytest.mark.parametrize("text", [
    "What time is it in Tokyo?", "What time does the shop open?", "What's the date of the moon landing?",
    "Take a note: what time is it", "What's today's weather?",
])
def test_other_questions_go_to_chat(text):
    assert clock_reply(text, NOW) is None
