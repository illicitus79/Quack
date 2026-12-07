import math
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from quack_repeat import REPEAT, describe, next_occurrence


PLANNER_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    body TEXT NOT NULL,
    body_key TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    due_at INTEGER
);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    body TEXT NOT NULL,
    body_key TEXT NOT NULL,
    due_at INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'dismissed', 'cancelled'))
);
CREATE INDEX IF NOT EXISTS reminders_state_due ON reminders(state, due_at);
"""

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WEEKDAY = rf"(?:(?:next|this(?: coming)?|(?:the )?coming) )?(?:{'|'.join(WEEKDAYS)})"
MONTHS = ("january", "february", "march", "april", "may", "june",
          "july", "august", "september", "october", "november", "december")
MONTH = rf"(?:{'|'.join(MONTHS)}|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\b\.?"
ORDINAL = r"\d{1,2}(?:st|nd|rd|th)?"
MONTH_DATE = rf"(?:{MONTH} (?:the )?{ORDINAL}|{ORDINAL} (?:of )?{MONTH})(?:,? \d{{4}})?"
DAY = rf"(?:today|tomorrow|next week|{WEEKDAY}|\d{{4}}-\d{{2}}-\d{{2}}|{MONTH_DATE})"
DAY_IN_TEXT = re.compile(rf"(?<![\w'-])(?:on )?(?:the )?(?P<day>{DAY})(?![\w'-])")
PERIOD = re.compile(r"(?<![\w'])(?:tonight|(?:(?P<lead>this|in the|at) )?(?P<period>morning|afternoon|evening|night))(?![\w'])")
PERIOD_HOURS = {"morning": 9, "afternoon": 14, "evening": 18, "night": 20, "tonight": 20}
PERIOD_ENDS = {"morning": 12, "afternoon": 18, "evening": 24, "night": 24, "tonight": 24}
DAY_TIME_SEPARATOR = r"(?:\s*,\s*|\s+)"
SCHEDULE_WORD = re.compile(
    rf"\b(?:due\s+|in\s+|at\s+|(?:(?:on\s+)?(?:the\s+)?{DAY}|tonight|this\s+(?:morning|afternoon|evening))(?=[\s,]|$))",
    re.IGNORECASE,
)
# "The report from Monday" and "tickets for Friday" describe a thing rather than set a deadline.
NOT_BEFORE_A_DEADLINE = re.compile(
    r"(?:\b(?:from|for|about|of|the|last|since|until|till|after|before|with|my|our|every|each|by|"
    r"a|an|and|or|than|like|next|this|coming|on)|['’]s)$", re.IGNORECASE,
)
DEFAULT_TIME = "9 AM"
SNOOZE_SECONDS = 600
SMALL_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(20),
))
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
DURATIONS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800}
DURATION_PART = re.compile(r"(.+?)\s+(seconds?|minutes?|hours?|days?|weeks?)\b")
TIME_HELP = "Give me a time such as ‘in 10 minutes,’ ‘tomorrow at 9 AM,’ or ‘Friday at 17:30.’"
READ_REQUEST = re.compile(
    r"^(?:show(?: me)?|list|read(?: me)?(?: out| back)?|tell me(?: about)?|give me|display|fetch(?: me)?|"
    r"pull (?:up|out)|bring(?: me)?(?: up| out)?|let me (?:see|hear)|(?:can|could|may) i (?:see|hear|have)|"
    r"i(?: want| need|['’]d like| would like) to (?:see|hear))\s+",
    re.IGNORECASE,
)
READ_QUESTION = re.compile(
    r"^(?:what(?: are| is|['’](?:s|re))?|which(?: are)?|do (?:i|we) have|have (?:i|we) got|are there)\s+",
    re.IGNORECASE,
)
PLANNER_LIST = re.compile(
    r"(?:all(?: of)? |any |my |the )*"
    r"(?:(?P<status>open|completed|upcoming|pending|active|saved|scheduled) )?(?P<label>tasks|reminders)"
    r"(?: (?:do (?:i|we) have(?: set| scheduled| coming up)?|have (?:i|we) (?:got|set|scheduled)"
    r"|are|(?:are )?(?:set|scheduled|pending|coming up)))?",
    re.IGNORECASE,
)


def _key(value):
    return " ".join(value.split()).casefold()


def _number(value):
    if value.isascii() and value.isdecimal() and len(value) <= 5:
        return int(value)
    if value in {"a", "an"}:
        return 1
    if value in SMALL_NUMBERS:
        return SMALL_NUMBERS[value]
    tens, _, units = value.replace("-", " ").partition(" ")
    if tens in TENS and (not units or 0 < SMALL_NUMBERS.get(units, 0) < 10):
        return TENS[tens] + SMALL_NUMBERS.get(units, 0)
    raise ValueError(TIME_HELP)


def _duration(source):
    seconds = 0
    end = 0
    for match in DURATION_PART.finditer(source):
        amount, unit = match.groups()
        amount = amount.strip(" ,").removeprefix("and ")
        seconds += _number(amount) * DURATIONS[unit.rstrip("s")]
        end = match.end()
    if end != len(source):
        raise ValueError(TIME_HELP)
    if not seconds:
        raise ValueError("Choose a time in the future.")
    return seconds


def _clock(source):
    if source in {"noon", "midnight"}:
        return time(12 if source == "noon" else 0)
    match = re.fullmatch(r"(.+?)(?:\s*([ap]m))?", source)
    if match is None:
        raise ValueError(TIME_HELP)
    clock, meridiem = match.groups()
    clock = re.sub(r"(?<=\d)\.(?=\d{2}$)", ":", clock.strip())
    hour_source, separator, minute_source = clock.removesuffix(" o'clock").partition(":")
    if separator:
        hour, minute = _number(hour_source.strip()), _number(minute_source.strip())
    else:
        try:
            hour, minute = _number(hour_source), 0
        except ValueError:
            hour_source, _, minute_source = hour_source.partition(" ")
            hour, minute = _number(hour_source), _number(minute_source.removeprefix("oh "))
    if meridiem:
        if not 1 <= hour <= 12:
            raise ValueError(TIME_HELP)
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError(TIME_HELP)
    return time(hour, minute)


def _normalized(source):
    return re.sub(r"(?<![a-z])([ap])\s*\.?\s*m\.?(?=[\s,]|$)", r"\1m", _key(source.strip(" ,.!?")))


def clock_time(value):
    """Read a time of day such as '9 AM' or '17:30'. Raise ValueError if it is not one."""
    return _clock(_normalized(value))


def _whole_fractions(source):
    """Turn 'half an hour' and 'an hour and a half' into amounts the duration reader knows."""
    source = re.sub(r"\b(?:a )?quarter (?:of )?an hour\b", "15 minutes", source)
    source = re.sub(r"\b(?:a )?half (?:an )?hour\b", "30 minutes", source)
    half = {"hour": "30 minutes", "day": "12 hours"}
    for pattern in (r"\b([\w-]+) (hour|day)s? and a half\b", r"\b([\w-]+) and a half (hour|day)s?\b"):
        source = re.sub(pattern, lambda match: f"{match[1]} {match[2]}s {half[match[2]]}", source)
    return source


def _split_when(source):
    """Separate the day, the part of the day and the clock time of a schedule."""
    day = period = None
    if match := PERIOD.search(source):
        period = match["period"] or "tonight"
        if match["lead"] == "this" or period == "tonight":
            day = "today"
        source = f"{source[:match.start()]} {source[match.end():]}"
    if match := DAY_IN_TEXT.search(source):
        day = match["day"]
        source = f"{source[:match.start()]} {source[match.end():]}"
    clock = " ".join(source.replace(",", " ").split()).removeprefix("at ")
    return day, period, clock.removesuffix(" at").removesuffix(" on")


def _month_date(day, today):
    numbers = [int(number) for number in re.findall(r"\d+", day)]
    name = re.search(r"[a-z]{3,}", re.sub(r"\d+(?:st|nd|rd|th)|\bthe\b|\bof\b", " ", day))[0]
    month = next(number for number, full in enumerate(MONTHS, 1) if full.startswith(name[:3]))
    year = numbers[1] if len(numbers) > 1 else today.year
    try:
        target = date(year, month, numbers[0])
        if len(numbers) == 1 and target < today:
            target = target.replace(year=year + 1)
    except ValueError as error:
        raise ValueError("That date doesn’t exist.") from error
    return target


def _target_date(day, today):
    if day is None or day == "today":
        return today
    if day == "tomorrow":
        return today + timedelta(days=1)
    if day == "next week":
        return today + timedelta(days=7)
    weekday = day.split()[-1]
    if weekday in WEEKDAYS:
        offset = (WEEKDAYS.index(weekday) - today.weekday()) % 7
        coming = day.startswith("next ") or "coming " in day
        return today + timedelta(days=offset or (7 if coming else 0))
    if day[0].isdigit() and "-" in day:
        try:
            return date.fromisoformat(day)
        except ValueError as error:
            raise ValueError(TIME_HELP) from error
    return _month_date(day, today)


def parse_when(source, *, now=None, default_time=DEFAULT_TIME):
    """Return a UTC timestamp from a relative duration or a local calendar time.

    A day without a time uses default_time.
    """
    now = datetime.now() if now is None else now
    source = _normalized(source).removeprefix("due ").removeprefix("by ")
    if source.startswith("in ") and not source.startswith("in the "):
        return math.ceil(now.timestamp() + _duration(_whole_fractions(source[3:])))
    if re.search(r"(?<!\d)\d{1,2}/\d{1,2}", source):
        raise ValueError("Say the month by name, such as ‘December 12 at 9 AM.’")

    day, period, clock = _split_when(source)
    if clock:
        local_time = _clock(clock)
        if period not in (None, "morning") and not clock.endswith(("am", "pm")):
            if period in ("night", "tonight") and local_time.hour == 12:
                local_time = local_time.replace(hour=0)
            elif 1 <= local_time.hour <= 11:
                local_time = local_time.replace(hour=local_time.hour + 12)
    elif period:
        local_time = time(PERIOD_HOURS[period])
    elif day:
        try:
            local_time = clock_time(default_time)
        except ValueError:
            local_time = clock_time(DEFAULT_TIME)
    else:
        raise ValueError(TIME_HELP)

    today = now.date()
    target = _target_date(day, today)
    if period in ("night", "tonight") and local_time.hour == 0:
        target += timedelta(days=1)
    candidate = datetime.combine(target, local_time, tzinfo=now.tzinfo)
    if candidate <= now and day == "today" and period and not clock and now.hour < PERIOD_ENDS[period]:
        # "Tonight" said after 8 PM still means later tonight.
        candidate = (now + timedelta(hours=1)).replace(second=0, microsecond=0)
    if candidate <= now and day is None:
        candidate += timedelta(days=1)
    elif candidate <= now and day.split()[-1] in WEEKDAYS:
        candidate += timedelta(days=7)
    if candidate <= now:
        raise ValueError("Choose a time in the future.")
    timestamp = int(candidate.timestamp())
    if datetime.fromtimestamp(timestamp, tz=now.tzinfo).replace(fold=candidate.fold) != candidate:
        raise ValueError("That local time is skipped by the clock change. Choose another time.")
    return timestamp


def parse_repeat(source, *, now=None, default_time=DEFAULT_TIME):
    """Read a schedule such as 'every Monday at 9'. Return (first time, repeat spec)."""
    now = datetime.now() if now is None else now
    source = _normalized(source)
    match = REPEAT.search(source)
    unit = (match["unit"] or match["adverb"] or match["days"]).casefold()
    rest = f"{source[:match.start()]} {source[match.end():]}"
    rest = " ".join(rest.replace(",", " ").split())
    period = None
    if unit.rstrip("s") in PERIOD_HOURS:
        period, unit = unit.rstrip("s"), "day"
    elif found := PERIOD.search(rest):
        period = found["period"] or "tonight"
        rest = f"{rest[:found.start()]} {rest[found.end():]}"

    if match["days"] or unit.startswith("weekday"):
        rule = "weekdays"
    elif unit in ("day", "days", "daily"):
        rule = "daily"
    elif unit.rstrip("s") in WEEKDAYS:
        rule = f"weekly:{WEEKDAYS.index(unit.rstrip('s'))}"
    elif unit.startswith("week"):
        named = re.search(rf"\b(?:on )?({'|'.join(WEEKDAYS)})s?\b", rest)
        rule = f"weekly:{WEEKDAYS.index(named[1]) if named else now.weekday()}"
        if named:
            rest = rest.replace(named[0], " ")
    else:
        numbered = re.search(r"\b(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)\b", rest)
        day = int(numbered[1]) if numbered else now.day
        if not 1 <= day <= 31:
            raise ValueError("That date doesn’t exist.")
        rule = f"monthly:{day}"
        if numbered:
            rest = rest.replace(numbered[0], " ")

    clock = " ".join(rest.split()).removeprefix("at ").removesuffix(" at").removesuffix(" on")
    if clock:
        local_time = _clock(clock)
        if period not in (None, "morning") and not clock.endswith(("am", "pm")) and 1 <= local_time.hour <= 11:
            local_time = local_time.replace(hour=local_time.hour + 12)
    elif period:
        local_time = time(PERIOD_HOURS[period])
    else:
        try:
            local_time = clock_time(default_time)
        except ValueError:
            local_time = clock_time(DEFAULT_TIME)
    spec = f"{rule}@{local_time:%H:%M}"
    return next_occurrence(spec, now), spec


def format_when(timestamp):
    value = datetime.fromtimestamp(timestamp)
    year = f", {value.year}" if value.year != datetime.now().year else ""
    return f"{value:%A, %B} {value.day}{year} at {value.hour % 12 or 12}:{value:%M %p}"


def _scheduled_body(body, default_time=DEFAULT_TIME, *, forgiving=False):
    """Split trailing schedule words from the text. With forgiving, an unusable casual time stays in the text."""
    for match in SCHEDULE_WORD.finditer(body):
        title = body[:match.start()].rstrip(" ,:")
        if not title:
            continue
        schedule = _normalized(body[match.start():])
        timeless = not schedule.startswith(("due ", "in ", "at ")) and not _split_when(schedule)[2]
        if timeless and NOT_BEFORE_A_DEADLINE.search(title):
            continue
        try:
            return title, parse_when(body[match.start():], default_time=default_time)
        except ValueError as error:
            if forgiving and timeless:
                continue
            if match.group().casefold().startswith("due ") or str(error) != TIME_HELP:
                raise
            if re.match(rf"(?:on )?{DAY}{DAY_TIME_SEPARATOR}at\b", _key(body[match.start():])):
                raise
    return body.strip(), None


@dataclass(frozen=True)
class Task:
    id: int
    body: str
    completed: bool
    due_at: int | None


@dataclass(frozen=True)
class Reminder:
    id: int
    body: str
    due_at: int
    repeat: str | None = None


class Planner:
    def __init__(self, connect):
        self.connect = connect
        self.default_time = DEFAULT_TIME
        # Set whenever a reminder changes, so the watcher can sleep until the next one is due.
        self.reminders_changed = threading.Event()

    def tasks(self, completed=None):
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, body, completed, due_at FROM tasks
                WHERE :status IS NULL OR completed = :status
                ORDER BY completed, due_at IS NULL, due_at, id
            """, {"status": completed})
            return [Task(number, body, bool(done), due) for number, body, done, due in rows]

    def add_task(self, body, due_at=None):
        body = body.strip()
        if not body:
            raise ValueError("What is the task?")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM tasks WHERE body_key = ? AND due_at IS ? AND completed = 0", (_key(body), due_at)).fetchone()
            if row is not None:
                return row[0], False
            result = db.execute("INSERT INTO tasks (body, body_key, due_at) VALUES (?, ?, ?)", (body, _key(body), due_at))
            return result.lastrowid, True

    def add_task_from_text(self, text):
        body, due = _scheduled_body(text, self.default_time, forgiving=True)
        number, created = self.add_task(body, due)
        return number, created, body, due

    def set_task_completed(self, reference, completed):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            number, body = self._matching_entry(db, reference, reminder=False)
            db.execute("UPDATE tasks SET completed = ? WHERE id = ?", (completed, number))
            return number, body

    def find_task(self, reference):
        with self.connect() as db:
            return self._matching_entry(db, reference, reminder=False)

    def delete_task(self, number):
        with self.connect() as db:
            if not db.execute("DELETE FROM tasks WHERE id = ?", (number,)).rowcount:
                raise LookupError("That task no longer exists.")

    def reminders(self, *, through=None):
        with self.connect() as db:
            rows = db.execute("""
                SELECT id, body, due_at, repeat FROM reminders
                WHERE state = 'pending' AND (:through IS NULL OR due_at <= :through)
                ORDER BY due_at, id
            """, {"through": through})
            return [Reminder(*row) for row in rows]

    def next_reminder_time(self, after):
        with self.connect() as db:
            return db.execute(
                "SELECT min(due_at) FROM reminders WHERE state = 'pending' AND due_at > ?", (after,),
            ).fetchone()[0]

    def schedule(self, text):
        """Return (due time, repeat spec) for text such as 'tomorrow at 9' or 'every Monday'."""
        if REPEAT.search(text):
            return parse_repeat(text, default_time=self.default_time)
        return parse_when(text, default_time=self.default_time), None

    def add_reminder(self, body, due_at, repeat=None):
        body = body.strip()
        if not body:
            raise ValueError("What should I remind you about?")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id FROM reminders WHERE body_key = ? AND due_at = ? AND repeat IS ? AND state = 'pending'",
                (_key(body), due_at, repeat),
            ).fetchone()
            if row is not None:
                return row[0]
            number = db.execute(
                "INSERT INTO reminders (body, body_key, due_at, repeat) VALUES (?, ?, ?, ?)",
                (body, _key(body), due_at, repeat),
            ).lastrowid
        self.reminders_changed.set()
        return number

    def cancel_reminder(self, reference):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            number, body = self._matching_entry(db, reference, reminder=True)
            db.execute("UPDATE reminders SET state = 'cancelled' WHERE id = ?", (number,))
        self.reminders_changed.set()
        return number, body

    def dismiss_reminders(self, numbers, *, now=None):
        """Finish one-time reminders and move repeating ones to their next time."""
        now = datetime.now() if now is None else now
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for number in numbers:
                row = db.execute(
                    "SELECT due_at, repeat FROM reminders WHERE id = ? AND state = 'pending'", (number,),
                ).fetchone()
                if row is None:
                    continue
                following = next_occurrence(row[1], max(now, datetime.fromtimestamp(row[0], tz=now.tzinfo)))
                if following is None:
                    db.execute("UPDATE reminders SET state = 'dismissed' WHERE id = ?", (number,))
                else:
                    db.execute("UPDATE reminders SET due_at = ? WHERE id = ?", (following, number))
        self.reminders_changed.set()

    def snooze_reminders(self, numbers, seconds, *, now=None):
        due_at = math.ceil((datetime.now() if now is None else now).timestamp() + seconds)
        with self.connect() as db:
            db.executemany("UPDATE reminders SET due_at = ? WHERE id = ? AND state = 'pending'",
                           ((due_at, number) for number in numbers))
        self.reminders_changed.set()
        return due_at

    def _snooze_reply(self, reference, duration):
        seconds = _duration(_whole_fractions(_key(duration))) if duration else SNOOZE_SECONDS
        if reference:
            with self.connect() as db:
                numbers = [self._matching_entry(db, reference, reminder=True)[0]]
        else:
            numbers = [reminder.id for reminder in self.reminders(through=datetime.now().timestamp())]
            if not numbers:
                return "No reminders are due. Say ‘snooze reminder 2’ to postpone a particular one."
        due_at = self.snooze_reminders(numbers, seconds)
        return f"Snoozed until {format_when(due_at)}."

    @staticmethod
    def _matching_entry(db, reference, *, reminder):
        label = "reminder" if reminder else "task"
        query = "SELECT id, body FROM reminders WHERE state = 'pending' AND" if reminder else "SELECT id, body FROM tasks WHERE"
        key = _key(str(reference)).removeprefix("number ").removeprefix("#")
        if key.isdecimal():
            rows = db.execute(f"{query} id = ?", (key,)).fetchall()
        else:
            rows = db.execute(f"{query} body_key = ?", (key,)).fetchall()
            if not rows:
                try:
                    number = _number(key)
                except ValueError:
                    pass
                else:
                    rows = db.execute(f"{query} id = ?", (number,)).fetchall()
        if not rows:
            raise LookupError(f"I couldn’t find that {label}. Say ‘Show my {label}s’ to see their numbers.")
        if len(rows) > 1:
            numbers = ", ".join(str(row[0]) for row in rows)
            raise LookupError(f"That matches {label} numbers {numbers}. Which number did you mean?")
        return rows[0]

    def reply(self, text):
        try:
            return self._reply(text)
        except (ValueError, LookupError) as error:
            return str(error)

    def _reply(self, text):
        snooze = re.fullmatch(r"snooze(?: (?:my |the |that |this )?reminder(?: (?!for )(.+?))?)?(?: (?:for |by )(.+))?",
                              text, re.IGNORECASE)
        if snooze:
            return self._snooze_reply(snooze[1], snooze[2])
        reminder = re.fullmatch(r"(?:remind me|(?:set|add|create) (?:a )?reminder)(?:\s+(.+))?", text, re.IGNORECASE)
        if reminder:
            message = reminder[1] or ""
            timing = re.fullmatch(r"(.+?)\s+(?:to|about)\s+(.+)", message, re.IGNORECASE)
            repeat = None
            if timing and not message.casefold().startswith(("to ", "about ")):
                due, repeat = self.schedule(re.sub(r"^for\s+", "", timing[1], flags=re.IGNORECASE))
                body = timing[2]
            else:
                wanted = re.sub(r"^(?:to|about)\s+", "", message, flags=re.IGNORECASE)
                if recurring := REPEAT.search(wanted):
                    # "Water the plants at 9 every Monday": the clock time belongs to the schedule.
                    start = recurring.start()
                    if clock := re.search(r"\s+at\s+[\d:. apm]+$", wanted[:start].rstrip(), re.IGNORECASE):
                        start = clock.start()
                    body = wanted[:start].strip(" ,")
                    due, repeat = self.schedule(wanted[start:])
                else:
                    body, due = _scheduled_body(wanted, self.default_time)
            if due is None:
                return TIME_HELP
            number = self.add_reminder(body, due, repeat)
            again = f", repeating {describe(repeat)}" if repeat else ""
            return f"Reminder {number} set for {format_when(due)}{again}. {body}."

        task = re.fullmatch(r"(?:(?:add|create|make) (?:a |new )?task(?:[:,]?\s+(?:to\s+)?(.+))?|add (.+?) to (?:my )?tasks)", text, re.IGNORECASE)
        if task:
            number, created, body, due = self.add_task_from_text(task[1] or task[2] or "")
            note = f" Due {format_when(due)}." if due is not None else ""
            return f"Added task {number}. {body}.{note}" if created else f"That’s already task {number}. {body}.{note}"

        change = re.fullmatch(r"(?:(complete|finish|reopen|uncheck|cancel) (?:my |the )?(task|reminder) (.+)|mark (?:my |the )?task (.+?) (?:as )?(done|complete|completed|open|incomplete))", text, re.IGNORECASE)
        if change:
            verb, label, reference, marked, state = change.groups()
            if label and label.casefold() == "reminder" and verb.casefold() == "cancel":
                number, body = self.cancel_reminder(reference)
                return f"Cancelled reminder {number}. {body}."
            if marked or (label and label.casefold() == "task" and verb.casefold() != "cancel"):
                completed = (state or verb).casefold() not in {"open", "incomplete", "reopen", "uncheck"}
                number, body = self.set_task_completed(marked or reference, completed)
                return f"{'Completed' if completed else 'Reopened'} task {number}. {body}."

        query = READ_REQUEST.sub("", _key(text), count=1)
        query = READ_QUESTION.sub("", query, count=1)
        listing = PLANNER_LIST.fullmatch(query)
        if listing:
            label = listing["label"]
            status = listing["status"]
            if label == "reminders":
                rows = self.reminders()
                if not rows:
                    return "You have no pending reminders."
                return "Your reminders.\n" + "\n".join(
                    f"Reminder {r.id}. {r.body}, {format_when(r.due_at)}"
                    f"{f', repeating {describe(r.repeat)}' if r.repeat else ''}."
                    for r in rows
                )
            tasks = self.tasks(completed={"open": False, "pending": False, "active": False, "completed": True}.get(status))
            if not tasks:
                return "No matching tasks."
            lines = []
            for task in tasks:
                due = f", due {format_when(task.due_at)}" if task.due_at is not None else ""
                lines.append(f"Task {task.id}. {task.body}{' (done)' if task.completed else ''}{due}.")
            return "Your tasks.\n" + "\n".join(lines)
        return None
