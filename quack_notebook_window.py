import sqlite3
import tkinter as tk
from datetime import datetime
from tkinter import font, messagebox, simpledialog

from quack_notebook import UNCATEGORIZED
from quack_planner import format_when
from quack_repeat import describe
from quack_theme import BODY, BORDER, INK, MUTED, PAPER, SOFT, WHITE


class NotebookWindow:
    def __init__(self, owner):
        self.notebook = owner.notebook
        self.entries = []
        self.items = []
        self.view_kind = "notes"
        self.list_title = ""
        self.note_bodies = {}
        self.selected_note = None
        self.window = tk.Toplevel(owner.root, bg=PAPER, padx=18, pady=16)
        self.window.title("Quack · Notes & lists")
        self.window.geometry("620x450")
        self.window.minsize(470, 320)
        self.window.transient(owner.root)
        self.window.bind("<Escape>", owner.cancel_capture)
        tk.Label(self.window, text="Notes & lists", font=("Georgia", 22, "bold"), bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 12))

        search_row = tk.Frame(self.window, bg=PAPER)
        search_row.pack(fill="x", pady=(0, 10))
        self.search = tk.StringVar(self.window)
        tk.Label(search_row, text="Search notes", font=BODY, bg=PAPER, fg=INK).pack(side="left", padx=(0, 8))
        self.search_box = tk.Entry(search_row, textvariable=self.search, font=BODY, bg=WHITE, fg=INK)
        self.search_box.pack(side="left", fill="x", expand=True)
        tk.Button(search_row, text="Clear", command=lambda: self.search.set(""), font=BODY, bg=WHITE, fg=INK).pack(
            side="left", padx=(8, 0),
        )
        self.window.bind("<Control-f>", lambda _event: self.search_box.focus_set())

        panel = tk.Frame(self.window, bg=PAPER)
        panel.pack(fill="both", expand=True)
        sidebar = tk.Frame(panel, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        sidebar.pack(side="left", fill="y", padx=(0, 10))
        tk.Button(sidebar, text="New list", command=self.new_list, font=BODY, bg=SOFT, fg=INK).pack(fill="x", padx=5, pady=(6, 0))
        navigation_panel = tk.Frame(sidebar, bg=WHITE)
        navigation_panel.pack(fill="both", expand=True)
        names_scroll = tk.Scrollbar(navigation_panel)
        names_scroll.pack(side="right", fill="y")
        self.navigation = tk.Listbox(
            navigation_panel, width=18, font=BODY, bg=WHITE, fg=INK, selectbackground=INK,
            selectforeground=WHITE, exportselection=False, relief="flat", borderwidth=0,
            highlightbackground=BORDER, yscrollcommand=names_scroll.set,
        )
        self.navigation.pack(side="left", fill="both", expand=True, padx=5, pady=6)
        self.navigation.bind("<<ListboxSelect>>", self.show_selection)
        names_scroll.configure(command=self.navigation.yview)

        reader = tk.Frame(panel, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
        reader.pack(side="right", fill="both", expand=True)
        caption = tk.Frame(reader, bg=WHITE)
        caption.pack(fill="x", padx=12, pady=(9, 2))
        self.title = tk.Label(caption, font=("Bahnschrift", 15), bg=WHITE, fg=INK)
        self.title.pack(side="left")
        self.manage_button = tk.Menubutton(caption, text="Manage list ▾", font=BODY, bg=SOFT, fg=INK)
        self.manage_menu = tk.Menu(self.manage_button, tearoff=False)
        self.manage_menu.add_command(label="Rename list…", command=self.rename_list)
        self.manage_menu.add_command(label="Edit selected item…", command=self.rename_item)
        self.manage_menu.add_command(label="Clear checked items…", command=self.clear_checked)
        self.manage_menu.add_command(label="Delete list…", command=self.delete_list)
        self.manage_button.configure(menu=self.manage_menu)
        self.reader_scroll = tk.Scrollbar(reader)
        self.reader_scroll.pack(side="right", fill="y")
        self.body = tk.Text(
            reader, wrap="word", bg=WHITE, fg=INK, font=BODY, state="disabled",
            relief="flat", highlightthickness=0, padx=12, pady=9, yscrollcommand=self.reader_scroll.set,
        )
        self.body.pack(side="left", fill="both", expand=True)
        self.body.tag_configure("topic", font=("Bahnschrift", 12, "bold"))
        self.body.tag_configure("selected", background=SOFT)
        self.body.tag_configure("date", foreground=MUTED, font=("Consolas", 9))
        self.note_actions = tk.Frame(reader, bg=WHITE)
        self.edit_note_button = tk.Button(self.note_actions, text="Edit note", command=self.edit_note, font=BODY, bg=SOFT, fg=INK)
        self.edit_note_button.pack(side="left", padx=(0, 5))
        self.delete_note_button = tk.Button(self.note_actions, text="Delete note", command=self.delete_note, font=BODY, bg=WHITE, fg=INK)
        self.delete_note_button.pack(side="left")
        self.checklist = tk.Listbox(
            reader, bg=WHITE, fg=INK, font=BODY, selectbackground=INK, selectforeground=WHITE,
            relief="flat", borderwidth=0, highlightthickness=0, exportselection=False,
            yscrollcommand=self.reader_scroll.set,
        )
        self.checklist.bind("<<ListboxSelect>>", self.update_item_button)
        self.checklist.bind("<space>", self.toggle_item)
        self.checklist.bind("<Button-1>", self.click_checkbox)
        self.checklist.bind("<Double-Button-1>", self.double_click_item)
        self.checkbox_width = font.Font(root=self.window, font=BODY).measure("☑  ")
        self.checklist_scroll = tk.Scrollbar(reader, orient="horizontal", command=self.checklist.xview)
        self.checklist.configure(xscrollcommand=self.checklist_scroll.set)
        self.actions = tk.Frame(reader, bg=WHITE)
        self.add_button = tk.Button(self.actions, command=self.add_entry, font=BODY, bg=SOFT, fg=INK)
        self.add_button.pack(side="left", padx=(0, 5))
        self.check_button = tk.Button(self.actions, text="Check off", command=self.toggle_item, font=BODY, bg=SOFT, fg=INK)
        self.remove_button = tk.Button(self.actions, command=self.remove_entry, font=BODY, bg=WHITE, fg=INK)
        self.search.trace_add("write", self.show_search)

    def show_search(self, *_args):
        selected = self.navigation.curselection()
        if not selected or self.entries[selected[0]][0] not in {"notes", "topic"}:
            self.navigation.selection_clear(0, "end")
            self.navigation.selection_set(0)
            self.navigation.see(0)
        self.show_selection()

    def refresh(self, destination=None):
        selected = self.navigation.curselection()
        previous = destination or (self.entries[selected[0]] if selected else None)
        try:
            self.entries = [("notes", "All notes")]
            self.entries.extend(("topic", name) for name in self.notebook.note_topics())
            self.entries.extend((("tasks", "Tasks"), ("reminders", "Reminders")))
            self.entries.extend(("list", name) for name in self.notebook.lists())
        except (OSError, sqlite3.Error):
            self.show_content("Notebook unavailable", "Quack couldn’t open the local notebook.")
            return
        self.navigation.delete(0, "end")
        self.navigation.insert("end", *(f"  {title}" if view in {"topic", "list"} else title for view, title in self.entries))
        index = self.entries.index(previous) if previous in self.entries else 0
        self.navigation.selection_set(index)
        self.show_selection()

    def show_selection(self, _event=None):
        selected = self.navigation.curselection()
        if not selected:
            return
        view, title = self.entries[selected[0]]
        try:
            if view == "notes":
                phrase = self.search.get().strip()
                entries = self.notebook.note_entries(phrase)
                empty = "No notes match your search." if phrase else "You haven’t saved any notes yet."
                self.show_notes("Search results" if phrase else "All notes", entries, empty, grouped=True)
            elif view == "topic":
                phrase = self.search.get().strip()
                entries = self.notebook.note_entries(phrase, topic=title)
                empty = "No notes in this topic match your search." if phrase else "This topic is empty."
                self.show_notes(title, entries, empty)
            elif view == "tasks":
                self.show_entries(view, title, self.notebook.planner.tasks(), "You have no saved tasks.")
            elif view == "reminders":
                self.show_entries(view, title, self.notebook.planner.reminders(), "You have no pending reminders.")
            else:
                loaded = self.notebook.read_checklist(title)
                items = loaded[1] if loaded is not None else []
                self.show_entries(view, title, items, "This list is empty.")
        except (OSError, sqlite3.Error):
            self.show_content("Notebook unavailable", "Quack couldn’t read the local notebook.")

    def show_notes(self, title, entries, empty, *, grouped=False):
        keep = self.selected_note
        self.show_content(title, "" if entries else empty)
        if not entries:
            return
        self.note_actions.pack(side="bottom", anchor="w", before=self.reader_scroll, padx=10, pady=8)
        groups = {}
        for note_id, topic, body in entries:
            groups.setdefault(topic if grouped else "", []).append((note_id, body))
        saved = self.notebook.note_times()
        self.body.configure(state="normal")
        for topic in sorted(groups, key=lambda name: (name == UNCATEGORIZED, name.casefold())):
            if topic:
                self.body.insert("end", topic + "\n", "topic")
            for note_id, body in groups[topic]:
                tag = f"note-{note_id}"
                self.note_bodies[note_id] = body
                self.body.insert("end", body, tag)
                if note_id in saved:
                    when = datetime.fromtimestamp(saved[note_id])
                    year = "" if when.year == datetime.now().year else f", {when.year}"
                    self.body.insert("end", f"  {when:%b} {when.day}{year}", "date")
                self.body.insert("end", "\n\n")
                self.body.tag_bind(tag, "<Button-1>", lambda _event, number=note_id: self.select_note(number))
        self.body.configure(state="disabled")
        self.select_note(keep if keep in self.note_bodies else None)

    def select_note(self, note_id):
        self.body.tag_remove("selected", "1.0", "end")
        self.selected_note = note_id
        if note_id is not None:
            ranges = self.body.tag_ranges(f"note-{note_id}")
            self.body.tag_add("selected", ranges[0], ranges[1])
        state = "normal" if note_id is not None else "disabled"
        self.edit_note_button.configure(state=state)
        self.delete_note_button.configure(state=state)

    def edit_note(self):
        note_id = self.selected_note
        if note_id is None:
            return
        body = self.ask_note(self.note_bodies[note_id])
        if body is not None:
            self.change(lambda: self.notebook.update_note(note_id, body))

    def delete_note(self):
        note_id = self.selected_note
        if note_id is not None and messagebox.askyesno(
                "Delete note", f"Delete this note?\n\n{self.note_bodies[note_id]}", parent=self.window):
            self.change(lambda: self.notebook.delete_note(note_id))

    def ask_note(self, value):
        """Edit a note in a box large enough to show all of it. Return None if canceled."""
        dialog = tk.Toplevel(self.window, bg=PAPER, padx=12, pady=12)
        dialog.title("Edit note")
        dialog.geometry("460x240")
        dialog.transient(self.window)
        result = []

        def save():
            result.append(text.get("1.0", "end-1c"))
            dialog.destroy()

        buttons = tk.Frame(dialog, bg=PAPER)
        buttons.pack(side="bottom", anchor="e", pady=(8, 0))
        tk.Button(buttons, text="Cancel", command=dialog.destroy, font=BODY, bg=WHITE, fg=INK).pack(side="left", padx=(0, 6))
        tk.Button(buttons, text="Save", command=save, font=BODY, bg=INK, fg=WHITE).pack(side="left")
        text = tk.Text(dialog, wrap="word", font=BODY, bg=WHITE, fg=INK, undo=True)
        text.pack(fill="both", expand=True)
        text.insert("1.0", value)
        text.focus_set()
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        self.window.wait_window(dialog)
        return result[0] if result else None

    def show_content(self, title, text):
        self.note_actions.pack_forget()
        self.note_bodies = {}
        self.selected_note = None
        self.checklist.pack_forget()
        self.checklist.selection_clear(0, "end")
        self.checklist_scroll.pack_forget()
        self.actions.pack_forget()
        self.manage_button.pack_forget()
        self.items = []
        self.view_kind = "notes"
        self.list_title = ""
        self.body.pack(side="left", fill="both", expand=True)
        self.reader_scroll.configure(command=self.body.yview)
        self.title.configure(text=title)
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        self.body.insert("end", text)
        self.body.configure(state="disabled")

    def show_entries(self, view, title, items, empty):
        selected = self.selected_item() if (view, title) == (self.view_kind, self.list_title) else None
        previous = getattr(selected, "id", selected.body) if selected is not None else None
        self.show_content(title, empty if not items else "")
        self.view_kind, self.list_title, self.items = view, title, items
        self.title.configure(text=title)
        self.actions.pack(side="bottom", anchor="w", before=self.reader_scroll, padx=10, pady=8)
        self.add_button.configure(text={"list": "Add item", "tasks": "Add task", "reminders": "Add reminder"}[view])
        self.check_button.pack_forget()
        self.remove_button.pack_forget()
        if view != "reminders":
            self.check_button.pack(side="left", padx=(0, 5))
        self.remove_button.configure(text={"list": "Remove", "tasks": "Delete", "reminders": "Cancel reminder"}[view])
        self.remove_button.pack(side="left")
        if view == "list":
            self.manage_button.pack(side="right")
        if items:
            self.body.pack_forget()
            self.checklist_scroll.pack(side="bottom", fill="x", before=self.reader_scroll)
            self.checklist.pack(side="left", fill="both", expand=True, padx=10, pady=5)
            self.reader_scroll.configure(command=self.checklist.yview)
        self.checklist.delete(0, "end")
        for index, item in enumerate(items):
            completed = getattr(item, "completed", False)
            mark = "☑" if completed else "☐"
            label = f"{mark}  {item.body}" if view == "list" else f"{item.id}. {item.body}"
            if view == "tasks":
                label = f"{mark}  {label}"
            due_at = getattr(item, "due_at", None)
            if due_at is not None:
                label += f" · {format_when(due_at)}"
            if repeat := getattr(item, "repeat", None):
                label += f" · {describe(repeat)}"
            self.checklist.insert("end", label)
            if completed:
                self.checklist.itemconfigure(index, fg=MUTED)
            if getattr(item, "id", item.body) == previous:
                self.checklist.selection_set(index)
                self.checklist.see(index)
        self.update_item_button()

    def update_item_button(self, _event=None):
        item = self.selected_item()
        completed = getattr(item, "completed", False)
        if self.view_kind == "tasks":
            label = "Reopen" if completed else "Complete"
        else:
            label = "Uncheck" if completed else "Check off"
        state = "normal" if item is not None else "disabled"
        self.check_button.configure(text=label, state=state)
        self.remove_button.configure(state=state)
        self.manage_menu.entryconfigure(1, state=state)

    def selected_item(self):
        selected = self.checklist.curselection()
        return self.items[selected[0]] if selected and selected[0] < len(self.items) else None

    def checkbox_index(self, event):
        if self.view_kind not in {"list", "tasks"} or not self.items:
            return None
        index = self.checklist.nearest(event.y)
        bounds = self.checklist.bbox(index)
        if bounds is not None:
            x, y, _, height = bounds
            if x <= event.x < x + self.checkbox_width and y <= event.y < y + height:
                return index
        return None

    def click_checkbox(self, event):
        index = self.checkbox_index(event)
        if index is not None:
            self.checklist.selection_clear(0, "end")
            self.checklist.selection_set(index)
            self.checklist.activate(index)
            return self.toggle_item()
        return None

    def double_click_item(self, event):
        return self.toggle_item() if self.checkbox_index(event) is None else "break"

    def toggle_item(self, _event=None):
        item = self.selected_item()
        if item is not None and self.view_kind == "list":
            self.change(lambda: self.notebook.set_list_item_completed(self.list_title, item.body, not item.completed))
        elif item is not None and self.view_kind == "tasks":
            self.change(lambda: self.notebook.planner.set_task_completed(item.id, not item.completed))
        return "break"

    def change(self, operation, destination=None):
        try:
            operation()
        except (LookupError, ValueError, OSError, sqlite3.Error) as error:
            messagebox.showerror("Notes & lists", str(error), parent=self.window)
            return
        self.refresh(destination)

    def ask(self, title, prompt, value=""):
        return simpledialog.askstring(title, prompt, initialvalue=value, parent=self.window)

    def new_list(self):
        name = self.ask("New list", "List name")
        if name is not None:
            def create():
                if not self.notebook.create_list(name):
                    raise ValueError(f"There’s already a list named ‘{name.strip()}’.")
            self.change(create, ("list", name.strip()))

    def rename_list(self):
        old = self.list_title
        name = self.ask("Rename list", "New list name", old)
        if name is not None:
            self.change(lambda: self.notebook.rename_list(old, name), ("list", name.strip()))

    def delete_list(self):
        title = self.list_title
        if messagebox.askyesno("Delete list", f"Delete ‘{title}’ and all its items?", parent=self.window):
            self.change(lambda: self.notebook.delete_list(title), ("notes", "All notes"))

    def clear_checked(self):
        title = self.list_title
        checked = sum(item.completed for item in self.items)
        if not checked:
            messagebox.showinfo("Clear checked items", "Nothing on this list is checked off.", parent=self.window)
            return
        if messagebox.askyesno("Clear checked items", f"Remove {checked} checked from ‘{title}’?", parent=self.window):
            self.change(lambda: self.notebook.clear_checked_items(title))

    def rename_item(self):
        item = self.selected_item()
        if item is not None:
            name = self.ask("Edit item", "Item name", item.body)
            if name is not None:
                self.change(lambda: self.notebook.rename_list_item(self.list_title, item.body, name))

    def add_entry(self):
        if self.view_kind == "list":
            text = self.ask("Add item", "Item name")
            if text and text.strip():
                self.change(lambda: self.notebook.add_items(self.list_title, [text.strip()]))
        elif self.view_kind == "tasks":
            text = self.ask("Add task", "Task description. You can include a deadline, e.g. ‘Submit the form due Friday at 5 PM’.")
            if text is not None:
                self.change(lambda: self.notebook.planner.add_task_from_text(text))
        elif self.view_kind == "reminders":
            text = self.ask("Add reminder", "What should Quack remind you about?")
            if text and text.strip():
                when = self.ask("Reminder time", "When? For example, ‘in 10 minutes’, ‘tomorrow at 9 AM’ or ‘every Monday’.")
                if when is not None:
                    planner = self.notebook.planner
                    self.change(lambda: planner.add_reminder(text, *planner.schedule(when)))

    def remove_entry(self):
        item = self.selected_item()
        if item is None:
            return
        if self.view_kind == "reminders":
            self.change(lambda: self.notebook.planner.cancel_reminder(item.id))
        elif self.view_kind == "tasks":
            if messagebox.askyesno("Delete task", f"Delete ‘{item.body}’?", parent=self.window):
                self.change(lambda: self.notebook.planner.delete_task(item.id))
        elif self.view_kind == "list" and messagebox.askyesno("Remove item", f"Remove ‘{item.body}’ from your list?", parent=self.window):
            self.change(lambda: self.notebook.remove_list_item(self.list_title, item.body))
