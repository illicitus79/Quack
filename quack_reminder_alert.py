import tkinter as tk

from quack_planner import format_when
from quack_theme import BODY, DISPLAY, INK, PAPER, WHITE


class ReminderAlert:
    def __init__(self, root, dismiss):
        self.reminders = []
        self.window = tk.Toplevel(root, bg=PAPER, padx=18, pady=16)
        self.window.title("Quack · Reminders")
        self.window.geometry("410x250")
        self.window.minsize(300, 180)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", dismiss)
        tk.Label(self.window, text="Reminders due", font=DISPLAY, bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 8))
        tk.Button(self.window, text="Dismiss", command=dismiss, font=BODY, bg=INK, fg=WHITE).pack(side="bottom", anchor="e", pady=(8, 0))
        scroll = tk.Scrollbar(self.window)
        scroll.pack(side="right", fill="y")
        self.body = tk.Text(self.window, wrap="word", font=BODY, bg=WHITE, fg=INK, padx=10, pady=8, yscrollcommand=scroll.set)
        self.body.pack(fill="both", expand=True)
        scroll.configure(command=self.body.yview)

    def show(self, reminders):
        self.reminders = reminders
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        self.body.insert("end", "\n\n".join(f"{reminder.body}\n{format_when(reminder.due_at)}" for reminder in reminders))
        self.body.configure(state="disabled")
        self.window.deiconify()
        self.window.lift()
