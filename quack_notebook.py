import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


DATABASE = Path(__file__).resolve().parent / "data" / "notebook.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS list_items (
    id INTEGER PRIMARY KEY,
    list_id INTEGER NOT NULL REFERENCES lists(id),
    body TEXT NOT NULL,
    body_key TEXT NOT NULL,
    UNIQUE (list_id, body_key)
);
"""

SHOW = r"(?:show(?: me)?|read(?: back| me)?|open|retrieve|list)"
OWNER = r"(?:(?:my|the) )?"
COMMANDS = tuple((action, re.compile(pattern, re.IGNORECASE)) for action, pattern in (
    ("find_notes", rf"(?:{SHOW}|find(?: me)?|search(?: for)?|look up) {OWNER}notes? (?:about|on|for|containing) (.+)"),
    ("last_note", rf"{SHOW} {OWNER}(?:last|latest|most recent) note"),
    ("notes", rf"(?:{SHOW} (?:all )?{OWNER}(?:saved )?notes|what notes do i have)"),
    ("notes_location", r"(?:tell me )?where (?:are|can i find|(?:do|did) you (?:save|store)) (?:(?:my|the|your) )?(?:saved |personal )?notes(?: (?:saved|stored))?"),
    ("save_note", r"(?:take|make|write(?: down)?|save|add|create|record|store) (?:a (?:new )?|new |this )?note(?: for me)?(?:(?:\s*[:,]\s*|\s+(?:(?:that says|saying|that)\s+)?)(.+))?"),
    ("save_note", r"save (?:this as a note|this to my notes)\s*[:,]?\s*(.+)"),
    ("lists", rf"(?:{SHOW} (?:all )?{OWNER}(?:saved )?lists|what lists do i have)"),
    ("create_list", r"(?:create|make|start) (?:me )?(?:a new |a |new |my )?list (?:called|named) (.+)"),
    ("create_list", r"(?:create|make|start) (?:me )?(?:a new |a |new |my )?(\S.*?) list"),
    ("add_items", rf"(?:add|put|append) (.+?) (?:to|on|onto|in) {OWNER}list (?:called|named) (.+)"),
    ("add_items", r"(?:add|put|append) (.+?) (?:to|on|onto|in) (?:(?:my|the|a) )?(.+?) list"),
    ("read_list", rf"(?:{SHOW}|what(?:'s| is) (?:in|on)|what do i have (?:in|on)) {OWNER}list (?:called|named) (.+)"),
    ("read_list", rf"(?:{SHOW}|what(?:'s| is) (?:in|on)|what do i have (?:in|on)) {OWNER}(.+?) list"),
    ("help", r"(?:(?:keep|save|store|manage) (?:my )?(?:notes|lists|notes and lists)|(?:create|make|start) (?:a |a new |new )?list)"),
))
HELP = 'Open Notes & lists, or try “Take a note that the bins go out on Tuesday” or “Add milk to my shopping list.”'


def _key(text):
    return " ".join(text.split()).casefold()


def _spoken_text(text):
    text = re.sub(r"^(?:hey[ ,]+)?quack\b[ ,:]+", "", text.strip(), flags=re.IGNORECASE)
    text = re.sub(r"^(?:(?:can|could|would|will) you )?(?:please )?", "", text, flags=re.IGNORECASE)
    return re.sub(r"[, ]+please[.!?]*$", "", text, flags=re.IGNORECASE).strip()


def _name(text):
    return text.strip().strip('"“”').strip()


def _numbered(items):
    return "\n".join(f"{index}. {item}" for index, item in enumerate(items, 1))


class Notebook:
    def __init__(self, path=DATABASE):
        self.path = Path(path)

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.create_function("casefold", 1, str.casefold)
            db.executescript(SCHEMA)
            with db:
                yield db

    def save_note(self, body):
        with self._connect() as db:
            db.execute("INSERT INTO notes (body) VALUES (?)", (body,))

    def notes(self, text="", limit=None):
        with self._connect() as db:
            return [body for (body,) in db.execute(
                "SELECT body FROM notes WHERE instr(casefold(body), ?) > 0 ORDER BY id DESC LIMIT ?",
                (text.casefold(), -1 if limit is None else limit),
            )]

    def lists(self):
        with self._connect() as db:
            return [name for (name,) in db.execute("SELECT name FROM lists ORDER BY name_key")]

    def create_list(self, name):
        with self._connect() as db:
            created = db.execute(
                "INSERT OR IGNORE INTO lists (name, name_key) VALUES (?, ?)", (name, _key(name)),
            ).rowcount == 1
        return created

    def add_items(self, name, items):
        added = []
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO lists (name, name_key) VALUES (?, ?)", (name, _key(name)))
            list_id, name = db.execute("SELECT id, name FROM lists WHERE name_key = ?", (_key(name),)).fetchone()
            for item in items:
                result = db.execute(
                    "INSERT OR IGNORE INTO list_items (list_id, body, body_key) VALUES (?, ?, ?)",
                    (list_id, item, _key(item)),
                )
                if result.rowcount == 1:
                    added.append(item)
        return name, added

    def read_list(self, name):
        with self._connect() as db:
            match = db.execute("SELECT id, name FROM lists WHERE name_key = ?", (_key(name),)).fetchone()
            if match is None:
                return None
            list_id, title = match
            return title, [body for (body,) in db.execute(
                "SELECT body FROM list_items WHERE list_id = ? ORDER BY id", (list_id,),
            )]

    def reply(self, text):
        original = _spoken_text(text)
        query = original.rstrip(".?!").strip().replace("’", "'")
        for action, pattern in COMMANDS:
            match = pattern.fullmatch(query)
            if match:
                values = tuple(original[start:end] if start >= 0 else None for start, end in match.regs[1:])
                return self._apply(action, values, original)
        return None

    def _apply(self, action, values, original):
        if action == "help":
            return HELP
        if action == "notes_location":
            return "Open Notes & lists to see your saved notes. You can also say ‘Show my notes.’"
        if action == "save_note":
            (body,) = values
            if not body or _key(body) in {"that", "that says", "saying"}:
                return "What would you like the note to say? Start with ‘Take a note that’ and then say the note."
            self.save_note(body.strip() + original[len(original.rstrip(".?!")):])
            return "Saved your note."
        if action in ("notes", "last_note", "find_notes"):
            phrase = _name(values[0]) if values else ""
            notes = self.notes(phrase, limit=1 if action == "last_note" else None)
            if not notes:
                return f"I found no notes about {phrase}." if phrase else "You haven’t saved any notes yet."
            if action == "last_note":
                return f"Your latest note says: {notes[0]}"
            return "Here are your notes.\n" + _numbered(notes)
        if action == "lists":
            lists = self.lists()
            return ("Here are your lists.\n" + _numbered(lists)) if lists else "You haven’t saved any lists yet."

        name = re.sub(r"\s+list$", "", _name(values[-1]), flags=re.IGNORECASE)
        if not name or _key(name) in {"a", "a new", "list", "my", "new", "the", "your"}:
            return 'Say a list name, for example “Create a list called groceries.”'
        if action == "create_list":
            return f"Created your {name} list." if self.create_list(name) else f"You already have a {name} list."
        if action == "add_items":
            items = [item.strip() for item in re.split(r",\s*(?:and\s+)?", values[0], flags=re.IGNORECASE) if item.strip()]
            if not items:
                return "Say the item you’d like to add and the list name."
            title, added = self.add_items(name, items)
            if not added:
                return f"That’s already on your {title} list."
            return f"Added {', '.join(added)} to your {title} list."

        loaded = self.read_list(name)
        if loaded is None and name.casefold().startswith("by "):
            # Whisper can hear "read my" as "read by". Try the existing list first.
            loaded = self.read_list(name[3:])
        if loaded is None:
            return f"I couldn’t find a {name} list. Say ‘Show my lists’ to see what’s saved."
        title, items = loaded
        return (f"Here’s your {title} list.\n" + _numbered(items)) if items else f"Your {title} list is empty."
