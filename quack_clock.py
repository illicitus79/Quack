"""Answer time and date questions from the PC's clock instead of the chat model."""
import re
from datetime import datetime

from quack_wake import words


LEAD = r"(?:(?:hey )?quack )?(?:(?:can|could|would) you )?(?:please )?(?:(?:tell me|do you know) )?"
TAIL = r"(?: (?:right )?now)?(?: please)?"
TIME = re.compile(
    LEAD + r"(?:what time is it|what time it is|what(?: is|'s)? the (?:current )?time|what is the time|"
    r"what's the time|the time)" + TAIL,
)
DATE = re.compile(
    LEAD + r"(?:what(?: is|'s)? (?:the |today's )date(?: today)?|what date is it(?: today)?|"
    r"what is today's date|today's date|the date(?: today)?)" + TAIL,
)
DAY = re.compile(
    LEAD + r"(?:what day (?:is it|it is)(?: today)?|what day is today|what(?: is|'s) today|"
    r"what day of the week is it)" + TAIL,
)


def spoken_date(now):
    return f"{now:%A, %B} {now.day}, {now.year}"


def clock_reply(text, now=None):
    """Return a reply for a question about the current time or date, otherwise None."""
    query = " ".join(words(text))
    now = now or datetime.now()
    if TIME.fullmatch(query):
        return f"It’s {now.hour % 12 or 12}:{now:%M %p}."
    if DATE.fullmatch(query) or DAY.fullmatch(query):
        return f"Today is {spoken_date(now)}."
    return None
