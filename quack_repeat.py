"""Repeating schedules, stored as text such as 'daily@09:00' or 'weekly:0@17:30'.

The time of day is part of the text, so snoozing one occurrence never shifts the later ones.
"""
import calendar
import re
from datetime import datetime, time, timedelta


WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_UNIT = rf"(?:day|weekday|week|month|morning|afternoon|evening|night|{'|'.join(WEEKDAY_NAMES)})s?"
# "Daily at 9" repeats. "The daily report" and "take daily vitamins" only describe something.
_ADVERB = r"(?<!\bthe )(?<!\ba )(?<!\bmy )(?<!\bour )(?P<adverb>daily|weekly|monthly)(?=\s*$|\s*,|\s+(?:at|on|in the)\b)"
REPEAT = re.compile(rf"\b(?:(?:every|each) (?P<unit>{_UNIT})|{_ADVERB}|on (?P<days>weekdays))\b", re.IGNORECASE)
SPEC = re.compile(r"(daily|weekdays|weekly:[0-6]|monthly:(?:[1-9]|[12]\d|3[01]))@(\d\d):(\d\d)")


def _matches(rule, day):
    kind, _, number = rule.partition(":")
    if kind == "weekdays":
        return day.weekday() < 5
    if kind == "weekly":
        return day.weekday() == int(number)
    if kind == "monthly":  # The 31st falls on the last day of a shorter month.
        return day.day == min(int(number), calendar.monthrange(day.year, day.month)[1])
    return True


def next_occurrence(spec, after):
    """Return the timestamp of the first occurrence later than the datetime 'after', or None."""
    parsed = SPEC.fullmatch(spec or "")
    if parsed is None:
        return None
    rule, hour, minute = parsed.groups()
    for offset in range(63):
        day = after.date() + timedelta(days=offset)
        candidate = datetime.combine(day, time(int(hour), int(minute)), tzinfo=after.tzinfo)
        if candidate > after and _matches(rule, day):
            return int(candidate.timestamp())
    return None


def describe(spec):
    parsed = SPEC.fullmatch(spec or "")
    if parsed is None:
        return ""
    kind, _, number = parsed[1].partition(":")
    if kind == "daily":
        return "every day"
    if kind == "weekdays":
        return "every weekday"
    if kind == "weekly":
        return f"every {WEEKDAY_NAMES[int(number)].title()}"
    return f"every month on day {number}"
