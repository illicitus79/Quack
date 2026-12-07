import tkinter as tk

from quack_planner import format_when
from quack_repeat import describe
from quack_theme import BODY, DISPLAY, INK, PAPER, WHITE


SNOOZE_CHOICES = (("10 minutes", 600), ("1 hour", 3600))


class ReminderAlert:
    def __init__(self, root, dismiss, snooze):
        self.reminders = []
        self.window = tk.Toplevel(root, bg=PAPER, padx=18, pady=16)
        self.window.title("Quack · Reminders")
        self.window.geometry("410x250")
        self.window.minsize(340, 180)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", dismiss)
        tk.Label(self.window, text="Reminders due", font=DISPLAY, bg=PAPER, fg=INK).pack(anchor="w", pady=(0, 8))
        buttons = tk.Frame(self.window, bg=PAPER)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        tk.Button(buttons, text="Dismiss", command=dismiss, font=BODY, bg=INK, fg=WHITE).pack(side="right")
        for label, seconds in SNOOZE_CHOICES:
            tk.Button(buttons, text=f"Snooze {label}", command=lambda wait=seconds: snooze(wait),
                      font=BODY, bg=WHITE, fg=INK).pack(side="left", padx=(0, 6))
        scroll = tk.Scrollbar(self.window)
        scroll.pack(side="right", fill="y")
        self.body = tk.Text(self.window, wrap="word", font=BODY, bg=WHITE, fg=INK, padx=10, pady=8, yscrollcommand=scroll.set)
        self.body.pack(fill="both", expand=True)
        scroll.configure(command=self.body.yview)

    def show(self, reminders):
        self.reminders = reminders
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        self.body.insert("end", "\n\n".join(
            f"{reminder.body}\n{format_when(reminder.due_at)}"
            + (f" · repeats {describe(reminder.repeat)}" if reminder.repeat else "")
            for reminder in reminders
        ))
        self.body.configure(state="disabled")
        self.window.deiconify()
        self.window.lift()
