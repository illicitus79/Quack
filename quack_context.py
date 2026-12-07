"""Find the saved entries that may answer a question, so the chat model can read them."""
import math
import re

from quack_planner import format_when
from quack_wake import words


MAX_ENTRIES = 5
MAX_ENTRY_LENGTH = 200
QUESTION = re.compile(
    r"\?\s*$|^\s*(?:(?:hey )?quack[ ,]+)?(?:what|when|where|who|which|why|how|did|do|does|have|has|is|are|am|was|were|"
    r"tell me|remind me what|remind me when|remind me where)\b", re.IGNORECASE,
)
# Words that say nothing about which entry is meant.
COMMON = frozenset((
    "a an the is are am was were be been do does did have has had i my me mine we our you your it its "
    "this that these those of on in at to for from with about and or not no any some what when where who "
    "which why how there here can could would should will shall may might much many tell show know need "
    "get got go goes going out up due list lists note notes notebook task tasks reminder reminders item items "
    "time day date today tomorrow saved save remember say said please quack hey again supposed"
).split())


def keywords(text):
    found = set()
    for word in words(text):
        word = word.split("'")[0]
        if len(word) > 1 and word not in COMMON:
            found.add(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return found


def _entries(notebook):
    for _, topic, body in notebook.note_entries():
        yield f"Note: {body}", f"{topic} {body}"
    for name in notebook.lists():
        for item in notebook.read_checklist(name)[1]:
            state = " (checked off)" if item.completed else ""
            yield f"On the {name} list: {item.body}{state}", f"{name} {item.body}"
    for task in notebook.planner.tasks():
        due = f", due {format_when(task.due_at)}" if task.due_at is not None else ""
        yield f"Task, {'done' if task.completed else 'open'}{due}: {task.body}", task.body
    for reminder in notebook.planner.reminders():
        yield f"Reminder at {format_when(reminder.due_at)}: {reminder.body}", reminder.body


def relevant_entries(notebook, question):
    """Return up to a few entries sharing most of the question's key words, best first."""
    wanted = keywords(question)
    if not wanted or not QUESTION.search(question):
        return []
    # One shared word out of several is how a model comes to answer about the wrong thing.
    needed = math.ceil(len(wanted) * 2 / 3)
    scored = []
    for position, (line, searchable) in enumerate(_entries(notebook)):
        shared = len(wanted & keywords(searchable))
        if shared >= needed:
            scored.append((-shared, position, line[:MAX_ENTRY_LENGTH]))
    return [line for _, _, line in sorted(scored)[:MAX_ENTRIES]]
