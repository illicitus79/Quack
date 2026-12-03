import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from quack_planner import PLANNER_SCHEMA, Planner


DATABASE = Path(__file__).resolve().parent / "data" / "notebook.sqlite3"
UNCATEGORIZED = "Uncategorized"
SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS note_topics (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS note_topic_assignments (
    note_id INTEGER PRIMARY KEY REFERENCES notes(id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES note_topics(id)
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
CREATE TABLE IF NOT EXISTS completed_list_items (
    item_id INTEGER PRIMARY KEY REFERENCES list_items(id) ON DELETE CASCADE
);
"""

SHOW = r"(?:show(?: me)?|read(?: back| me)?|open|retrieve|list)"
OWNER = r"(?:(?:my|the) )?"
NOTE_SHOW = rf"(?:{SHOW}|fetch(?: me)?|get(?: me)?|pull up)"
NOTE_REFERENCE = r"(?:(?:my|the|that|this) )?"
NOTE_SAVE = r"(?:take|make|write(?: down)?|save|add|create|record|store) (?:a (?:new )?|new |this )?note(?: for me)?"
NOTE_COLLECTION = rf"(?:all (?:of )?)?{OWNER}(?:saved )?notes"
TOPIC_PREFIX = r"(?:(?:under|in) (?:(?:the )?topic (?:called |named )?)?|to (?:the )?topic (?:called |named )?)"
TOPIC_NAME = r'(?:"[^"]+"|“[^”]+”|.+?)'
LIST_REFERENCE = rf"{OWNER}(?:list (?:called|named) )?(.+?)(?: list)?"
COMMANDS = tuple((action, re.compile(pattern, re.IGNORECASE)) for action, pattern in (
    ("note_topics", rf"(?:{NOTE_SHOW} {OWNER}note topics|what note topics do i have)"),
    ("topic_notes", rf"(?:{NOTE_SHOW}|find(?: me)?) {NOTE_COLLECTION} in (?:the )?(.+?) topic"),
    ("topic_notes", rf"(?:{NOTE_SHOW}|find(?: me)?) {NOTE_COLLECTION} (?:{TOPIC_PREFIX}|for (?:the )?topic )(.+)"),
    ("find_notes", (
        rf"(?:{NOTE_SHOW}|find(?: me)?|search(?: for)?|look up) "
        rf"{NOTE_REFERENCE}(?:saved )?notes? (?:about|on|for|containing|around|regarding|related to) (.+)"
    )),
    ("last_note", rf"{NOTE_SHOW} {OWNER}(?:last|latest|most recent) note"),
    ("notes", rf"(?:{NOTE_SHOW} {NOTE_COLLECTION}|what notes do i have)(?: (?:grouped )?by topics?)?"),
    ("notes_location", r"(?:tell me )?where (?:are|can i find|(?:do|did) you (?:save|store)) (?:(?:my|the|your) )?(?:saved |personal )?notes(?: (?:saved|stored))?"),
    ("save_topic_note", (
        rf"(?:{NOTE_SAVE}|save(?: this(?: as a note)?)?) {TOPIC_PREFIX}({TOPIC_NAME})"
        r"(?:(?:\s*[:,]\s*|[.!?]\s+|\s+(?:that says|saying|that)\s+)([\s\S]+))?"
    )),
    ("save_note", rf"{NOTE_SAVE}(?:(?:\s*[:,]\s*|\s+(?:(?:that says|saying|that)\s+)?)([\s\S]+))?"),
    ("save_note", r"save (?:this as a note|this to my notes)\s*[:,]?\s*(.+)"),
    ("lists", rf"(?:{SHOW} (?:all )?{OWNER}(?:saved )?lists|what lists do i have)"),
    ("create_list", r"(?:create|make|start) (?:me )?(?:a new |a |new |my )?list (?:called|named) (.+)"),
    ("create_list", r"(?:create|make|start) (?:me )?(?:a new |a |new |my )?(\S.*?) list"),
    ("rename_list", rf"rename {OWNER}(.+?) list to (.+)"),
    ("rename_list", rf"rename {OWNER}list (?:called|named) (.+?) to (.+)"),
    ("add_items", rf"(?:add|put|append) (.+?) (?:to|on|onto|in) {OWNER}list (?:called|named) (.+)"),
    ("add_items", r"(?:add|put|append) (.+?) (?:to|on|onto|in) (?:(?:my|the|a) )?(.+?) list"),
    ("remove_item", rf"(?:remove|delete) (.+?) from {LIST_REFERENCE}"),
    ("rename_item", rf"(?:rename|change) (.+?) to (.+?) (?:on|in) {LIST_REFERENCE}"),
    ("delete_list_help", rf"(?:delete|remove) {OWNER}(.+?) list"),
    ("complete_item", rf"(?:check off|cross off|complete) (.+?) (?:on|in|from) {LIST_REFERENCE}"),
    ("complete_item", rf"mark (.+?) (?:as )?(?:done|complete|completed) (?:on|in) {LIST_REFERENCE}"),
    ("reopen_item", rf"(?:uncheck|reopen) (.+?) (?:on|in|from) {LIST_REFERENCE}"),
    ("reopen_item", rf"mark (.+?) (?:as )?(?:open|incomplete|unchecked) (?:on|in) {LIST_REFERENCE}"),
    ("open_items", rf"what(?:'s| is) (?:left|still open) (?:on|in) {LIST_REFERENCE}"),
    ("read_list", rf"(?:{SHOW}|what(?:'s| is) (?:in|on)|what do i have (?:in|on)) {OWNER}list (?:called|named) (.+)"),
    ("read_list", rf"(?:{SHOW}|what(?:'s| is) (?:in|on)|what do i have (?:in|on)) {OWNER}(.+?) list"),
    ("help", r"(?:(?:keep|save|store|manage) (?:my )?(?:notes|lists|notes and lists)|(?:create|make|start) (?:a |a new |new )?list)"),
))
HELP = 'Try “Show my notes by topic,” “Add milk to my shopping list,” or “Check off milk on my shopping list.”'
NOTE_TOPIC_SUFFIX = re.compile(r"\s+(?:under|in) (?:the )?topic (.+)\Z", re.IGNORECASE)
NOTE_REQUEST_SUFFIX = re.compile(
    r"(?:^|(?P<sentence_end>[.!?])\s+|[,;\n]\s*)"
    r"(?:(?:can|could|would|will) you (?:please )?|please )"
    r"(?:take|make|save|write(?: down)?|record) "
    r"(?:(?:a|the|this|that) note(?: of (?:this|that|it))?|(?:this|that) as a note)"
    r"(?: for me)?(?:,? please)?[.!?]*\s*\Z",
    re.IGNORECASE,
)


def _key(text):
    return " ".join(text.split()).casefold()


def _spoken_text(text):
    text = re.sub(r"^(?:hey[ ,]+)?quack\b[ ,:]+", "", text.strip(), flags=re.IGNORECASE)
    text = re.sub(r"^(?:(?:can|could|would|will) you )?(?:please )?", "", text, flags=re.IGNORECASE)
    return re.sub(r"[, ]+please[.!?]*$", "", text, flags=re.IGNORECASE).strip()


def _note_body(body):
    # Remove a closing request about the note itself, including on older entries.
    while match := NOTE_REQUEST_SUFFIX.search(body):
        body = (body[:match.start()] + (match["sentence_end"] or "")).rstrip()
    return body


def _name(text):
    return text.strip().strip('"“”').strip()


def _numbered(items):
    return "\n".join(f"{index}. {item}" for index, item in enumerate(items, 1))


@dataclass(frozen=True)
class ListItem:
    body: str
    completed: bool


class Notebook:
    def __init__(self, path=DATABASE):
        self.path = Path(path)
        self.planner = Planner(self._connect)

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.create_function("casefold", 1, str.casefold)
            db.create_function("note_body", 1, _note_body)
            db.executescript(SCHEMA + PLANNER_SCHEMA)
            with db:
                yield db

    def save_note(self, body, topic=None):
        topic = " ".join(_name(topic or "").split())
        topic_key = _key(topic)
        with self._connect() as db:
            note_id = db.execute("INSERT INTO notes (body) VALUES (?)", (body,)).lastrowid
            if not topic_key or topic_key == _key(UNCATEGORIZED):
                return None
            db.execute("INSERT OR IGNORE INTO note_topics (name, name_key) VALUES (?, ?)", (topic, topic_key))
            topic_id, title = db.execute(
                "SELECT id, name FROM note_topics WHERE name_key = ?", (topic_key,),
            ).fetchone()
            db.execute(
                "INSERT INTO note_topic_assignments (note_id, topic_id) VALUES (?, ?)", (note_id, topic_id),
            )
            return title

    def notes(self, text="", limit=None):
        return [body for _, body in self._note_rows(text, limit=limit)]

    def note_topics(self):
        with self._connect() as db:
            return [name for (name,) in db.execute("SELECT name FROM note_topics ORDER BY name_key")]

    def notes_by_topic(self, text="", *, topic=None):
        groups = {}
        for name, body in self._note_rows(text, topic=topic):
            groups.setdefault(name, []).append(body)
        return dict(sorted(groups.items(), key=lambda group: (group[0] == UNCATEGORIZED, _key(group[0]))))

    def _note_rows(self, text="", *, topic=None, limit=None):
        topic_key = None if topic is None else _key(topic)
        if topic_key == _key(UNCATEGORIZED):
            topic_key = ""
        parameters = {
            "text": text.casefold(), "topic": topic_key, "limit": -1 if limit is None else limit,
            "uncategorized": UNCATEGORIZED,
        }
        with self._connect() as db:
            return db.execute("""
                SELECT coalesce(t.name, :uncategorized), note_body(n.body) AS content
                FROM notes AS n
                LEFT JOIN note_topic_assignments AS a ON a.note_id = n.id
                LEFT JOIN note_topics AS t ON t.id = a.topic_id
                WHERE content <> ''
                  AND (:topic IS NULL OR coalesce(t.name_key, '') = :topic)
                  AND (instr(casefold(content), :text) > 0
                       OR instr(coalesce(t.name_key, ''), :text) > 0)
                ORDER BY n.id DESC LIMIT :limit
            """, parameters).fetchall()

    def lists(self):
        with self._connect() as db:
            return [name for (name,) in db.execute("SELECT name FROM lists ORDER BY name_key")]

    def create_list(self, name):
        name = _name(name)
        if not name:
            raise ValueError("Give the list a name.")
        with self._connect() as db:
            created = db.execute(
                "INSERT OR IGNORE INTO lists (name, name_key) VALUES (?, ?)", (name, _key(name)),
            ).rowcount == 1
        return created

    def rename_list(self, name, new_name):
        new_name = _name(new_name)
        if not new_name:
            raise ValueError("Give the list a name.")
        with self._connect() as db:
            try:
                result = db.execute("UPDATE lists SET name = ?, name_key = ? WHERE name_key = ?", (new_name, _key(new_name), _key(name)))
            except sqlite3.IntegrityError as error:
                raise ValueError(f"You already have a {new_name} list.") from error
            if not result.rowcount:
                raise LookupError(f"I couldn’t find a {name} list.")
        return new_name

    def delete_list(self, name):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            list_id, _ = self._get_list(db, name)
            db.execute("DELETE FROM list_items WHERE list_id = ?", (list_id,))
            db.execute("DELETE FROM lists WHERE id = ?", (list_id,))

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
        loaded = self.read_checklist(name)
        if loaded is None:
            return None
        title, items = loaded
        return title, [item.body for item in items]

    def read_checklist(self, name):
        with self._connect() as db:
            match = db.execute("SELECT id, name FROM lists WHERE name_key = ?", (_key(name),)).fetchone()
            if match is None:
                return None
            list_id, title = match
            rows = db.execute("""
                SELECT li.body, done.item_id IS NOT NULL
                FROM list_items AS li
                LEFT JOIN completed_list_items AS done ON done.item_id = li.id
                WHERE li.list_id = ? ORDER BY li.id
            """, (list_id,))
            return title, [ListItem(body, bool(completed)) for body, completed in rows]

    def set_list_item_completed(self, name, item, completed):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            title, item_id, body = self._get_list_item(db, name, item)
            if completed:
                result = db.execute("INSERT OR IGNORE INTO completed_list_items (item_id) VALUES (?)", (item_id,))
            else:
                result = db.execute("DELETE FROM completed_list_items WHERE item_id = ?", (item_id,))
            return title, body, bool(result.rowcount)

    def remove_list_item(self, name, item):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            title, item_id, body = self._get_list_item(db, name, item)
            db.execute("DELETE FROM list_items WHERE id = ?", (item_id,))
            return title, body

    def rename_list_item(self, name, item, new_body):
        new_body = _name(new_body)
        if not new_body:
            raise ValueError("Give the item a name.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            title, item_id, body = self._get_list_item(db, name, item)
            try:
                db.execute("UPDATE list_items SET body = ?, body_key = ? WHERE id = ?", (new_body, _key(new_body), item_id))
            except sqlite3.IntegrityError as error:
                raise ValueError(f"‘{new_body}’ is already on your {title} list.") from error
            return title, body, new_body

    @staticmethod
    def _get_list(db, name):
        row = db.execute("SELECT id, name FROM lists WHERE name_key = ?", (_key(name),)).fetchone()
        if row is None:
            raise LookupError(f"I couldn’t find a {name} list.")
        return row

    def _get_list_item(self, db, name, item):
        list_id, title = self._get_list(db, name)
        row = db.execute("SELECT id, body FROM list_items WHERE list_id = ? AND body_key = ?", (list_id, _key(item))).fetchone()
        if row is None:
            raise LookupError(f"I couldn’t find ‘{item}’ on your {title} list.")
        return title, *row

    def reply(self, text, *, suggest_topic=None):
        original = _spoken_text(text)
        query = original.rstrip(".?!").strip().replace("’", "'")
        planned = self.planner.reply(original.rstrip(".?!").strip())
        if planned is not None:
            return planned
        for action, pattern in COMMANDS:
            match = pattern.fullmatch(query)
            if match:
                values = tuple(original[start:end] if start >= 0 else None for start, end in match.regs[1:])
                try:
                    return self._apply(action, values, original, suggest_topic)
                except (LookupError, ValueError) as error:
                    return str(error)
        return None

    def _apply(self, action, values, original, suggest_topic):
        if action == "help":
            return HELP
        if action == "notes_location":
            return "Open Notes & lists to see your saved notes. You can also say ‘Show my notes.’"
        if action in ("save_note", "save_topic_note"):
            topic, body = values if action == "save_topic_note" else (None, values[0])
            content = (body or "").strip()
            if topic is None and (suffix := NOTE_TOPIC_SUFFIX.search(content)):
                topic = suffix[1]
                content = content[:suffix.start()]
            else:
                content += original[len(original.rstrip(".?!")):]
            content = _note_body(content)
            if _key(content.rstrip(".?!")) in {"", "that", "that says", "saying"}:
                return "What would you like the note to say? Try ‘Save a note under Travel: Pack a charger.’"
            if topic is None and suggest_topic is not None:
                topic = suggest_topic(content, self.note_topics())
            title = self.save_note(content, topic)
            return f"Saved your note under {title}." if title else "Saved your note."
        if action == "last_note":
            notes = self.notes(limit=1)
            return f"Your latest note says: {notes[0]}" if notes else "You haven’t saved any notes yet."
        if action == "note_topics":
            groups = self.notes_by_topic()
            return ("Here are your note topics.\n" + _numbered(groups)) if groups else "You haven’t saved any notes yet."
        if action in ("notes", "find_notes", "topic_notes"):
            phrase = _name(values[0]) if values else ""
            groups = self.notes_by_topic(
                text=phrase if action == "find_notes" else "",
                topic=phrase if action == "topic_notes" else None,
            )
            if groups:
                return "Here are your notes.\n" + "\n\n".join(f"{name}\n{_numbered(notes)}" for name, notes in groups.items())
            if action == "topic_notes":
                return f"I found no notes under {phrase}."
            return f"I found no notes about {phrase}." if phrase else "You haven’t saved any notes yet."
        if action == "lists":
            lists = self.lists()
            return ("Here are your lists.\n" + _numbered(lists)) if lists else "You haven’t saved any lists yet."

        if action == "rename_list":
            old, new = (_name(part) for part in values)
            new = re.sub(r"\s+list$", "", new, flags=re.IGNORECASE)
            return f"Renamed your {old} list to {self.rename_list(old, new)}."
        if action == "delete_list_help":
            return "Select the list in Notes & lists, then choose Manage list and Delete list to confirm."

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

        if action == "remove_item":
            title, item = self.remove_list_item(name, _name(values[0]))
            return f"Removed {item} from your {title} list."
        if action == "rename_item":
            title, item, new_body = self.rename_list_item(name, _name(values[0]), _name(values[1]))
            return f"Changed {item} to {new_body} on your {title} list."

        if action in ("complete_item", "reopen_item"):
            completed = action == "complete_item"
            title, item, changed = self.set_list_item_completed(name, _name(values[0]), completed)
            if not changed:
                state = "checked off" if completed else "unchecked"
                return f"{item} is already {state} on your {title} list."
            verb = "Checked off" if completed else "Unchecked"
            return f"{verb} {item} on your {title} list."

        loaded = self.read_checklist(name)
        if loaded is None and name.casefold().startswith("by "):
            # Whisper can hear "read my" as "read by". Try the existing list first.
            loaded = self.read_checklist(name[3:])
        if loaded is None:
            return f"I couldn’t find a {name} list. Say ‘Show my lists’ to see what’s saved."
        title, items = loaded
        if not items:
            return f"Your {title} list is empty."
        if action == "open_items":
            pending = [item.body for item in items if not item.completed]
            return (f"Still on your {title} list.\n" + _numbered(pending)) if pending else f"Everything on your {title} list is checked off."
        return f"Here’s your {title} list.\n" + _numbered(
            f"{item.body} (checked off)" if item.completed else item.body for item in items
        )
