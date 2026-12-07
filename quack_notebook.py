import re
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from quack_confirm import Confirmation
from quack_database import prepare_database
from quack_items import checked_split, may_hold_several, split_items as split_phrase
from quack_planner import PLANNER_SCHEMA, Planner
from quack_wake import words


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
# Other ways of asking to see something. Used only where "notes" or "my … list" follows.
BRING = (r"(?:bring(?: me)?(?: up| out)?|pull (?:up|out)|display|let me (?:see|hear)|(?:can|could|may) i (?:see|hear|have)|"
         r"i(?: want| need|'d like| would like) to (?:see|hear))")
NOTES_ASK = rf"(?:{NOTE_SHOW}|{BRING}|give me)"
NOTE_REFERENCE = r"(?:(?:my|the|that|this) )?"
NOTE_SEARCH_REFERENCE = r"(?:(?:a|any|some|my|our|the|that|this) )?(?:saved )?notes?"
NOTE_RELATION = r"(?:about|on|for|containing|around|regarding|related to)"
NOTE_SAVE = r"(?:take|make|write(?: down)?|save|add|create|record|store) (?:a (?:new )?|new |this )?note(?: for me)?"
NOTE_COLLECTION = rf"(?:all (?:of )?)?{OWNER}(?:saved )?notes"
TOPIC_PREFIX = r"(?:(?:under|in) (?:(?:the )?topic (?:called |named )?)?|to (?:the )?topic (?:called |named )?)"
TOPIC_NAME = r'(?:"[^"]+"|“[^”]+”|.+?)'
LIST_REFERENCE = rf"{OWNER}(?:list (?:called|named) )?(.+?)(?: list)?"
DELETE = r"(?:delete|remove|erase)"
COMMANDS = tuple((action, re.compile(pattern, re.IGNORECASE)) for action, pattern in (
    ("clear_checked", rf"(?:clear|remove|delete) (?:all )?{OWNER}(?:checked(?: off)?|completed|done|ticked)(?: items)? (?:from|on|in|off) {LIST_REFERENCE}"),
    ("delete_last_note", rf"{DELETE} {OWNER}(?:last|latest|most recent) note"),
    ("delete_note", rf"{DELETE} {NOTE_SEARCH_REFERENCE} {NOTE_RELATION} (.+)"),
    ("edit_note", rf"(?:edit|change|update) {NOTE_REFERENCE}note {NOTE_RELATION} (.+?) to(?: say)?(?:\s*[:,]\s*|\s+)([\s\S]+)"),
    ("delete_task", rf"{DELETE} {OWNER}task (?!.*\blist\b)(.+)"),
    ("delete_reminder", rf"{DELETE} {OWNER}reminder (?!.*\blist\b)(.+)"),
    ("dated_notes", rf"(?:{NOTES_ASK}|find(?: me)?) {NOTE_COLLECTION} (?:from )?(today|yesterday|this week|last week|this month)"),
    ("note_topics", rf"(?:{NOTES_ASK} {OWNER}note topics|what note topics do i have)"),
    ("topic_notes", rf"(?:{NOTES_ASK}|find(?: me)?) {NOTE_COLLECTION} in (?:the )?(.+?) topic"),
    ("topic_notes", rf"(?:{NOTES_ASK}|find(?: me)?) {NOTE_COLLECTION} (?:{TOPIC_PREFIX}|for (?:the )?topic )(.+)"),
    ("find_notes", (
        rf"(?:{NOTE_SHOW}|find(?: me)?|search(?: for)?|look up|tell me(?: about)?|share(?: with me)?|"
        r"is there|are there|do (?:i|we|you) have|have (?:i|we|you) saved) "
        rf"{NOTE_SEARCH_REFERENCE} (?:that (?:is|are) )?{NOTE_RELATION} (.+)"
    )),
    ("find_notes", rf"what (?:does|do) {NOTE_SEARCH_REFERENCE} {NOTE_RELATION} (.+?) say"),
    ("file_note", rf"(?:file|move) {NOTE_REFERENCE}note {NOTE_RELATION} (.+?) (?:under|into) (.+)"),
    ("last_note", rf"{NOTES_ASK} {OWNER}(?:last|latest|most recent) note"),
    ("notes", (
        rf"(?:{NOTES_ASK} {NOTE_COLLECTION}|what notes (?:do i have|have i (?:got|saved))|"
        r"what are (?:all (?:of )?)?(?:my|the) (?:saved )?notes|do i have (?:any )?(?:saved )?notes)"
        r"(?: (?:grouped )?by topics?)?"
    )),
    ("notes_location", r"(?:tell me )?where (?:are|can i find|(?:do|did) you (?:save|store)) (?:(?:my|the|your) )?(?:saved |personal )?notes(?: (?:saved|stored))?"),
    ("save_topic_note", (
        rf"(?:{NOTE_SAVE}|save(?: this(?: as a note)?)?) {TOPIC_PREFIX}({TOPIC_NAME})"
        r"(?:(?:\s*[:,]\s*|[.!?]\s+|\s+(?:that says|saying|that)\s+)([\s\S]+))?"
    )),
    ("save_note", rf"{NOTE_SAVE}(?:(?:\s*[:,]\s*|[.!?]\s+|\s+(?:(?:that says|saying|that)\s+)?)([\s\S]+))?"),
    ("save_note", r"save (?:this as a note|this to my notes)(?:\s*[:,]\s*|[.!?]\s+|\s+)([\s\S]+)"),
    ("lists", rf"(?:(?:{SHOW}|{BRING}) (?:all )?{OWNER}(?:saved )?lists|what lists do i have)"),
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
    ("read_list", rf"{BRING} (?:my|the) (.+?) list"),
    ("help", r"(?:(?:keep|save|store|manage) (?:my )?(?:notes|lists|notes and lists)|(?:create|make|start) (?:a |a new |new )?list)"),
))
HELP = 'Try “Show my notes by topic,” “Add milk to my shopping list,” or “Check off milk on my shopping list.”'
NOTE_TOPIC_SUFFIX = re.compile(r"\s+(?:under|in) (?:the )?topic (.+)\Z", re.IGNORECASE)
POINT_OF_SALE = re.compile(r"\b(?:points? of sales?|p o s)\b")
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


def _note_search_text(text):
    return " " + POINT_OF_SALE.sub("pos", " ".join(words(text))) + " "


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


def _capitalized(text):
    """Start a note with a capital, leaving names such as iPhone or eBay as written."""
    first = re.match(r"[^\W\d_]+", text)
    if first and first[0].islower():
        return text[0].upper() + text[1:]
    return text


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
        self.newer_schema = False
        self.confirmation = Confirmation()
        self._prepared = False
        self._prepare_lock = threading.Lock()

    def prepare(self):
        with self._prepare_lock:
            if not self._prepared or not self.path.is_file():
                self.newer_schema = prepare_database(self.path, SCHEMA + PLANNER_SCHEMA)
                self._prepared = True

    @contextmanager
    def _connect(self):
        self.prepare()
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.create_function("casefold", 1, str.casefold)
            db.create_function("note_body", 1, _note_body)
            db.create_function("note_search_text", 1, _note_search_text)
            with db:
                yield db

    def save_note(self, body, topic=None):
        with self._connect() as db:
            note_id = db.execute(
                "INSERT INTO notes (body, created_at) VALUES (?, ?)", (body, int(time.time())),
            ).lastrowid
            return self._set_note_topic(db, note_id, topic) if topic else None

    @staticmethod
    def _set_note_topic(db, note_id, topic):
        topic = " ".join(_name(topic).split())
        topic_key = _key(topic)
        if not topic_key or topic_key == _key(UNCATEGORIZED):
            db.execute("DELETE FROM note_topic_assignments WHERE note_id = ?", (note_id,))
            return None
        db.execute("INSERT OR IGNORE INTO note_topics (name, name_key) VALUES (?, ?)", (topic, topic_key))
        topic_id, title = db.execute("SELECT id, name FROM note_topics WHERE name_key = ?", (topic_key,)).fetchone()
        db.execute("""
            INSERT INTO note_topic_assignments (note_id, topic_id) VALUES (?, ?)
            ON CONFLICT(note_id) DO UPDATE SET topic_id = excluded.topic_id
        """, (note_id, topic_id))
        return title

    def note_entries(self, text="", *, topic=None):
        """Return (id, topic, body) for each matching note, newest first."""
        return self._note_rows(text, topic=topic)

    def note_times(self):
        """Return {note id: time saved} for the notes that have a date."""
        with self._connect() as db:
            return dict(db.execute("SELECT id, created_at FROM notes WHERE created_at IS NOT NULL"))

    def notes_from(self, period, today=None):
        today = today or date.today()
        monday = today - timedelta(days=today.weekday())
        first, last = {
            "today": (today, today),
            "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
            "this week": (monday, today),
            "last week": (monday - timedelta(days=7), monday - timedelta(days=1)),
            "this month": (today.replace(day=1), today),
        }[period]
        saved = self.note_times()
        return [body for note_id, _, body in self.note_entries()
                if note_id in saved and first <= datetime.fromtimestamp(saved[note_id]).date() <= last]

    def update_note(self, note_id, body):
        body = body.strip()
        if not body:
            raise ValueError("A note needs some text. Delete it instead.")
        with self._connect() as db:
            if not db.execute("UPDATE notes SET body = ? WHERE id = ?", (body, note_id)).rowcount:
                raise LookupError("That note no longer exists.")

    def delete_note(self, note_id):
        with self._connect() as db:
            if not db.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount:
                raise LookupError("That note no longer exists.")

    def _one_note(self, phrase):
        with self._connect() as db:
            matches = self._select_notes(db, phrase, limit=2, whole_phrase=True)
        if not matches:
            raise LookupError(f"I found no notes about {phrase}.")
        if len(matches) > 1:
            raise ValueError(f"I found more than one note about {phrase}. Try a more specific phrase.")
        note_id, _, body = matches[0]
        return note_id, body

    def _confirm(self, question, change, done):
        def apply():
            try:
                change()
            except (LookupError, ValueError) as error:
                return str(error)
            return done

        return self.confirmation.ask(question, apply)

    def notes(self, text="", limit=None):
        return [body for _, _, body in self._note_rows(text, limit=limit)]

    def note_topics(self):
        with self._connect() as db:
            return [name for (name,) in db.execute("""
                SELECT name FROM note_topics AS t
                WHERE EXISTS (SELECT 1 FROM note_topic_assignments WHERE topic_id = t.id)
                ORDER BY name_key
            """)]

    def notes_by_topic(self, text="", *, topic=None):
        groups = {}
        for _, name, body in self._note_rows(text, topic=topic):
            groups.setdefault(name, []).append(body)
        return dict(sorted(groups.items(), key=lambda group: (group[0] == UNCATEGORIZED, _key(group[0]))))

    def _note_rows(self, text="", *, topic=None, limit=None):
        with self._connect() as db:
            return self._select_notes(db, text, topic=topic, limit=limit)

    @staticmethod
    def _select_notes(db, text, *, topic=None, limit=None, whole_phrase=False):
        search = _note_search_text(text).strip()
        topic_key = None if topic is None else _key(topic)
        if topic_key == _key(UNCATEGORIZED):
            topic_key = ""
        exact = whole_phrase or search == "pos"
        parameters = {
            "text": f" {search} " if exact and search else search or None,
            "literal": None if exact else text.casefold(),
            "has_search": bool(text.strip()),
            "topic": topic_key, "limit": -1 if limit is None else limit,
            "uncategorized": UNCATEGORIZED,
        }
        return db.execute("""
            SELECT n.id, coalesce(t.name, :uncategorized) AS topic_title, note_body(n.body) AS content
            FROM notes AS n
            LEFT JOIN note_topic_assignments AS a ON a.note_id = n.id
            LEFT JOIN note_topics AS t ON t.id = a.topic_id
            WHERE content <> ''
              AND (:topic IS NULL OR coalesce(t.name_key, '') = :topic)
              AND (NOT :has_search OR instr(note_search_text(content), :text) > 0
                   OR instr(note_search_text(topic_title), :text) > 0
                   OR instr(casefold(content), :literal) > 0 OR instr(casefold(topic_title), :literal) > 0)
            ORDER BY n.id DESC LIMIT :limit
        """, parameters).fetchall()

    def file_note(self, phrase, topic):
        if not phrase or not topic:
            raise ValueError("Say what the note is about and which topic to file it under.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            matches = self._select_notes(db, phrase, limit=2, whole_phrase=True)
            if not matches:
                raise LookupError(f"I found no notes about {phrase}.")
            if len(matches) > 1:
                raise ValueError(f"I found more than one note about {phrase}. Try a more specific phrase.")
            return self._set_note_topic(db, matches[0][0], topic) or UNCATEGORIZED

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

    def clear_checked_items(self, name):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            list_id, title = self._get_list(db, name)
            removed = db.execute("""
                DELETE FROM list_items
                WHERE list_id = ? AND id IN (SELECT item_id FROM completed_list_items)
            """, (list_id,)).rowcount
            return title, removed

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

    def reply(self, text, *, suggest_topic=None, prepare_note=None, split_items=None):
        answered = self.confirmation.answer(text)
        if answered is not None:
            return answered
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
                    return self._apply(action, values, original, suggest_topic, prepare_note, split_items)
                except (LookupError, ValueError) as error:
                    return str(error)
        return None

    def _apply(self, action, values, original, suggest_topic, prepare_note, split_items):
        if action == "help":
            return HELP
        if action == "dated_notes":
            period = " ".join(values[0].casefold().split())
            notes = self.notes_from(period)
            if not notes:
                return f"I found no dated notes from {period}."
            return f"Here are your notes from {period}.\n{_numbered(notes)}"
        if action in ("delete_note", "delete_last_note"):
            if action == "delete_note":
                note_id, body = self._one_note(_name(values[0]))
            else:
                latest = self._note_rows(limit=1)
                if not latest:
                    return "You haven’t saved any notes yet."
                note_id, _, body = latest[0]
            return self._confirm(f"Delete this note? {body}\nSay yes to delete it.",
                                 lambda: self.delete_note(note_id), "Deleted the note.")
        if action == "edit_note":
            note_id, body = self._one_note(_name(values[0]))
            new_body = _capitalized(_name(values[1] + original[len(original.rstrip(".?!")):]))
            return self._confirm(f"Change this note? {body}\nIt will say: {new_body}\nSay yes to save it.",
                                 lambda: self.update_note(note_id, new_body), "Updated the note.")
        if action == "delete_task":
            number, body = self.planner.find_task(values[0])
            return self._confirm(f"Delete task {number}, {body}? Say yes to delete it.",
                                 lambda: self.planner.delete_task(number), f"Deleted task {number}.")
        if action == "delete_reminder":
            number, body = self.planner.cancel_reminder(values[0])
            return f"Cancelled reminder {number}. {body}."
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
            if prepare_note is not None:
                content, suggested_topic = prepare_note(content, self.note_topics() if topic is None else None)
                if topic is None:
                    topic = suggested_topic
            elif topic is None and suggest_topic is not None:
                topic = suggest_topic(content, self.note_topics())
            content = _capitalized(content)
            title = self.save_note(content, topic)
            confirmation = f"Saved your note under {title}." if title else "Saved your note."
            return f"{confirmation} {content}"
        if action == "last_note":
            notes = self.notes(limit=1)
            return f"Your latest note says: {notes[0]}" if notes else "You haven’t saved any notes yet."
        if action == "file_note":
            title = self.file_note(*(_name(value) for value in values))
            return f"Filed your note under {title}."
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
                if action == "find_notes" and len(groups) == 1:
                    name, notes = next(iter(groups.items()))
                    if len(notes) == 1:
                        scope = "" if name == UNCATEGORIZED else f" under {name}"
                        return f"I found one saved note{scope}. {notes[0]}"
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
            items = split_phrase(values[0])
            if split_items is not None and len(items) == 1 and may_hold_several(items[0]):
                items = checked_split(items[0], split_items(items[0]) or ()) or items
            if not items:
                return "Say the item you’d like to add and the list name."
            title, added = self.add_items(name, items)
            if not added:
                return f"That’s already on your {title} list."
            return f"Added {', '.join(added)} to your {title} list."

        if action == "clear_checked":
            loaded = self.read_checklist(name)
            if loaded is None:
                return f"I couldn’t find a {name} list."
            title, items = loaded
            checked = sum(item.completed for item in items)
            if not checked:
                return f"Nothing is checked off on your {title} list."
            noun = "item" if checked == 1 else "items"
            return self._confirm(f"Remove {checked} checked {noun} from your {title} list? Say yes to remove.",
                                 lambda: self.clear_checked_items(title), f"Cleared your {title} list.")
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
